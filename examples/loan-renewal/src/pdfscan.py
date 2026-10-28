"""Read the SCANNED pages of a pdf - the ones that are photographs of paper.

A credit file is half paper. In the Glazier pack the FY2024 audited financial
statements arrived as 24 scanned pages and nothing else in the pack restates them.
Bedrock Converse answers a document block from a server-side text parser, that
file's text layer is letterhead on 10 of its 24 pages and nothing on the rest, so
it came back effectively empty, was classified `unknown`, and was never extracted.
The LA it produced carried FY2023 and FY2022 as the customer's position - two years
stale, presented as current, with nothing on the page saying the newest statements
had been dropped. That is the failure this module exists to stop, and it is worse
than a blank cell.

The fix does not need a rasteriser, and could not use one: PyMuPDF is AGPL, which
rules it out for a bank deployment, and no renderer wheel installs in this
environment (the same constraint `pdfbox` documents). None is needed. A scanner
does not draw a page, it embeds a picture of it, so the pages are already in the
file and only have to be lifted out and handed over as Converse image blocks.

What a scanner writes is mixed raster content, not one picture per page: a JPEG
holding the page's background and colour, and bitonal CCITT G4 MASKS holding the
text. On the FY2024 statements the JPEG layers are blank letterhead and every
figure lives in a mask, so taking only the JPEGs would have looked like it worked
and read an empty page. Both layers are returned, masks decoded to PNG by `ccitt`.

Deliberately NOT a judgement call. The caller sends the page images IN ADDITION to
the document, whenever the document has page-sized rasters at all - it does not try
to decide whether the text layer is good enough. Every threshold for that was
fragile: FY2024 and FY2023 (whose OCR layer is complete and extracted correctly)
look nearly identical on any character count, and getting it wrong loses a whole
document silently. Sending both costs tokens on a scan that did not need it, and
that is the cheaper mistake.

Two limits, stated rather than hidden:

- A page image in a filter this cannot hand over is counted in `unread`. The
  caller reports that count; silence is never passed off as an empty page.
  JBIG2 and JPX ARE handed over when the decoders are present: JBIG2 through the
  `jbig2dec` command (Debian package of the same name, installed in the runtime
  image), JPX through Pillow's bundled OpenJPEG. Both are optional at import -
  without them those pages go back to being counted, never silently dropped.
  The Winter Crescent pack's CBD offer letter was a JBIG2 scan; its EMI, security
  and outstanding lines sat on the four pages this could not read, and the LA's
  other-bank term-loan block was blank for it.
- Raw Flate samples ARE decoded when Pillow is present: zlib-inflated, any PNG
  predictor undone, and rebuilt from raw pixels via the stated or inferred colour
  space. The Ali Baba pack's FY2023 audited statements are 32 pages of exactly
  this - a lossless scanner writes zlib pixels, not JPEG - and every page was
  counted unread until this path existed. An exotic colour space (Indexed with an
  unresolvable palette) still counts in `unread`, never silently dropped.
- Selecting by pixel area means a large photograph inside an otherwise digital
  document reads as a page. That costs one extra image on a call, which is cheap.
  Missing a page is not.
"""
import io
import os
import re
import shutil
import subprocess
import tempfile
import zlib

import ccitt

try:  # optional: JPX (JPEG 2000) decode + PBM->PNG for jbig2dec output
    from PIL import Image as _PILImage
except Exception:  # pragma: no cover - environment without Pillow
    _PILImage = None

try:  # optional: rasterizer of last resort (pypdfium2 - Apache-2.0/BSD-3, PDFium)
    import pypdfium2 as _pdfium
except Exception:  # pragma: no cover - environment without pypdfium2
    _pdfium = None

#: Path of the jbig2dec command, or None when it is not installed.
JBIG2DEC = shutil.which("jbig2dec")

#: Converse takes at most 20 images in one message; 18 leaves room and is the cap
#: `page_images` applies.
IMAGE_CAP = 18

#: Fallback pages-per-unit for a page-imaged PDF whose page count is unknown.
#: `pages_per_unit` computes the real figure; this is only what it returns when it
#: cannot. Text-only PDFs are unaffected and still chunk at 25.
PAGES_PER_UNIT = 4

#: How much of a request's image allowance a unit is sized to fill. The counts
#: `pages_per_unit` divides by are document averages and a scanned document is not
#: uniform - a page of dense tables carries three masks where a signature page
#: carries one - so sizing to the exact limit would overshoot on the dense pages
#: and drop them. Two thirds leaves room for that.
FILL = 0.66

#: Byte budget for the images of one request. Converse caps the whole request body,
#: and the document block travels in the same message, so a unit of six scanned
#: pages from a 300 KB-per-page colour scan can push a call over and lose the unit
#: outright. Pages past the budget are counted in `dropped` and reported, which is
#: the difference between a page a reviewer knows was skipped and a failed job.
MAX_BYTES = 3_500_000

#: Pixel-area floor for "this is page content, not decoration". A logo is a few
#: thousand pixels, a signature stamp around 140k, a band of table text about
#: 245k, a whole page two million. The floor sits between the stamp and the band.
MIN_AREA = 150_000

#: Pixel-area floor for "this IS a page" - A4 at 140dpi is about 1.4 megapixels.
#: No digitally generated business document embeds a raster this size; a scanner
#: does it once per page.
PAGE_AREA = 1_200_000

_OBJ = re.compile(rb"(?:\d+)\s+(?:\d+)\s+obj\b")
_OBJ_NUM = re.compile(rb"(\d+)\s+(?:\d+)\s+obj\b")
_STREAM = re.compile(rb"stream\r?\n")
_JPEG_SOI = b"\xff\xd8\xff"
_FILTERS = re.compile(rb"/(DCTDecode|CCITTFaxDecode|JBIG2Decode|JPXDecode"
                      rb"|FlateDecode|ASCII85Decode|LZWDecode|RunLengthDecode)")


def _inflate(raw):
    """Flate-decompress, tolerating a stream whose declared length ran long or
    short - real PDF writers get that wrong often enough to matter."""
    try:
        return zlib.decompress(raw)
    except zlib.error:
        try:
            return zlib.decompressobj().decompress(raw)
        except zlib.error:
            return None


def _streams(pdf, with_num=False):
    """Yield (dict_bytes, stream_bytes) for every stream object, in file order.
    With ``with_num`` the object number is yielded first, so a stream that
    another stream points at (a /JBIG2Globals table) can be found again.

    The object's dictionary is everything between `obj` and `stream`, which
    handles the nested dictionaries (/DecodeParms, /ColorSpace) that a
    balanced-brackets regex would not.
    """
    for m in _OBJ_NUM.finditer(pdf):
        head_end = min(len(pdf), m.end() + 4096)
        sm = _STREAM.search(pdf, m.end(), head_end)
        if sm is None:
            continue
        head = pdf[m.end():sm.start()]
        start = sm.end()
        n = None
        # /Length 40 0 R is an indirect reference, not a length; resolving it
        # means walking the xref, so those fall back to scanning for endstream.
        if not re.search(rb"/Length\s+\d+\s+\d+\s+R", head):
            lm = re.search(rb"/Length\s+(\d+)", head)
            if lm:
                n = int(lm.group(1))
        if n is not None and pdf[start + n:start + n + 20].strip()[:9] == b"endstream":
            body = pdf[start:start + n]
        else:
            end = pdf.find(b"endstream", start)
            if end < 0:
                continue
            body = pdf[start:end].rstrip(b"\r\n")
        if with_num:
            yield int(m.group(1)), head, body
        else:
            yield head, body


def _globals_table(pdf):
    """Object number -> raw stream bytes for every stream a /JBIG2Globals entry
    in this file points at. Built lazily by `page_images`, once per document."""
    wanted = {int(x) for x in re.findall(rb"/JBIG2Globals\s+(\d+)\s+\d+\s+R", pdf)}
    if not wanted:
        return {}
    out = {}
    for num, head, body in _streams(pdf, with_num=True):
        if num in wanted:
            # Globals are usually stored raw; a Flate wrapper is undone here.
            out[num] = _inflate(body) if b"/FlateDecode" in head else body
    return out


def _int(head, key, default=0):
    m = re.search(rb"/" + key + rb"\s+(-?\d+)", head)
    return int(m.group(1)) if m else default


def _images(pdf):
    """Yield (dict_bytes, stream_bytes, width, height, filters) per image XObject
    above the decoration floor, in file order."""
    for head, data in _streams(pdf):
        if b"/Image" not in head:
            continue
        w, h = _int(head, b"Width"), _int(head, b"Height")
        if w * h < MIN_AREA:
            continue
        filters = _FILTERS.findall(head)
        if filters:
            yield head, data, w, h, filters


def page_count_imaged(pdf):
    """How many page-sized rasters this PDF holds. Non-zero means scanned paper
    is present, whatever the text layer says."""
    return sum(1 for _h, _d, w, h, _f in _images(pdf) if w * h >= PAGE_AREA)


def image_stats(pdf):
    """(count, compressed bytes) of the images `page_images` would consider.
    Cheap - dictionaries are read, nothing is decoded. Used by the extraction
    planner to catch a chunk whose measured image load would overflow one
    request's allowance, which the average-based `pages_per_unit` sizing cannot
    see: scan density is a property of the page, not the document."""
    count = size = 0
    for _head, data, _w, _h, _f in _images(pdf):
        count += 1
        size += len(data)
    return count, size


def pages_per_unit(pdf, n_pages, cap=IMAGE_CAP, max_bytes=MAX_BYTES):
    """How many pages of this scanned PDF fit in one request's image allowance.

    A fixed page count cannot do this job, because the number of images per page
    is a property of the scanner and varies by an order of magnitude across one
    credit file: the Glazier FY2024 statements carry 45 images over 14 pages while
    the premises photographs carry 5 over 11. Size a unit off a constant and one
    document sends four images per call while another silently drops half its
    pages.

    Both limits are measured, and cheaply - image dictionaries are read, nothing is
    decoded. Decoding the whole document to count exactly would cost fifteen
    seconds on the FY2024 statements alone, per document, before any model is
    called. The byte figure is the images' compressed size, which understates a fax
    mask's PNG a little; `page_images` still enforces `max_bytes` as a hard cap, so
    the error costs a reported page rather than a failed request.
    """
    if n_pages <= 1:
        return PAGES_PER_UNIT
    count = size = 0
    for _head, data, _w, _h, _f in _images(pdf):
        count += 1
        size += len(data)
    if not count:
        return PAGES_PER_UNIT
    by_count = int(cap * FILL / (count / n_pages))
    by_bytes = int(max_bytes * FILL / max(1, size // n_pages))
    return max(1, min(25, by_count, by_bytes))


def _jpeg(data, filters):
    """The JPEG bytes of a DCTDecode image, undoing any wrapper filters."""
    raw = _unwrap(data, filters)
    return raw if raw and raw.startswith(_JPEG_SOI) else None


def _unwrap(data, filters):
    """Undo any wrapper filters ahead of the final image codec."""
    raw = data
    for f in filters[:-1]:
        if f in (b"FlateDecode", b"LZWDecode"):
            raw = _inflate(raw)
        elif f == b"ASCII85Decode":
            try:
                import base64
                raw = base64.a85decode(raw.rstrip(b"\r\n\t >"), adobe=True)
            except Exception:
                raw = None
        else:
            raw = None
        if raw is None:
            return None
    return raw


def _to_jpeg(img):
    """A PIL image as JPEG bytes (bitonal stays PNG - it is smaller and exact)."""
    buf = io.BytesIO()
    if img.mode == "1":
        img.save(buf, format="PNG", optimize=True)
        return "png", buf.getvalue()
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    img.save(buf, format="JPEG", quality=85, optimize=True)
    return "jpeg", buf.getvalue()


def _jpx(data, filters):
    """Decode a JPXDecode (JPEG 2000) image through Pillow's OpenJPEG."""
    if _PILImage is None:
        return None
    raw = _unwrap(data, filters)
    if not raw:
        return None
    try:
        img = _PILImage.open(io.BytesIO(raw))
        img.load()
        fmt, b = _to_jpeg(img)
        return {"format": fmt, "bytes": b}
    except Exception:
        return None


def _jbig2(head, data, filters, globals_table):
    """Decode a JBIG2Decode image with the jbig2dec command.

    PDF embeds JBIG2 as the *embedded stream* organisation: the page's segments
    in the image stream, with the shared symbol dictionary in a separate
    /JBIG2Globals stream. jbig2dec's two-file form takes exactly that pair.
    """
    if not JBIG2DEC or _PILImage is None:
        return None
    raw = _unwrap(data, filters)
    if not raw:
        return None
    gm = re.search(rb"/JBIG2Globals\s+(\d+)\s+\d+\s+R", head)
    glob = globals_table.get(int(gm.group(1))) if gm else None
    tmp = tempfile.mkdtemp(prefix="jb2")
    try:
        page = os.path.join(tmp, "page.jb2")
        out = os.path.join(tmp, "out.pbm")
        with open(page, "wb") as f:
            f.write(raw)
        args = [JBIG2DEC, "-q", "-e", "-t", "pbm", "-o", out]
        if glob:
            gpath = os.path.join(tmp, "globals.jb2")
            with open(gpath, "wb") as f:
                f.write(glob)
            args += [gpath, page]
        else:
            args.append(page)
        subprocess.run(args, check=True, timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        img = _PILImage.open(out)
        img.load()
        # jbig2dec writes 1 = black; a PDF /Decode [1 0] flips that.
        if re.search(rb"/Decode\s*\[\s*1\s+0\s*\]", head):
            from PIL import ImageOps
            img = ImageOps.invert(img.convert("L")).convert("1")
        fmt, b = _to_jpeg(img.convert("1"))
        return {"format": fmt, "bytes": b}
    except Exception:
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _undo_png_predictor(raw, rowbytes, bpp):
    """Undo PNG row predictors (types 0-4) on inflated image data. PDF Flate
    images may declare /Predictor >= 10, which prefixes every row with a filter
    byte exactly as PNG does."""
    out = bytearray()
    prev = bytearray(rowbytes)
    i, n = 0, len(raw)
    while i + 1 + rowbytes <= n:
        ft = raw[i]
        row = bytearray(raw[i + 1:i + 1 + rowbytes])
        i += 1 + rowbytes
        if ft == 1:
            for j in range(bpp, rowbytes):
                row[j] = (row[j] + row[j - bpp]) & 255
        elif ft == 2:
            for j in range(rowbytes):
                row[j] = (row[j] + prev[j]) & 255
        elif ft == 3:
            for j in range(rowbytes):
                left = row[j - bpp] if j >= bpp else 0
                row[j] = (row[j] + ((left + prev[j]) >> 1)) & 255
        elif ft == 4:
            for j in range(rowbytes):
                a = row[j - bpp] if j >= bpp else 0
                b = prev[j]
                c = prev[j - bpp] if j >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                row[j] = (row[j] + (a if pa <= pb and pa <= pc else
                                    b if pb <= pc else c)) & 255
        out += row
        prev = row
    return bytes(out)


def _flate_img(head, data, w, h, filters):
    """Decode a raw Flate/LZW image sample stream into a JPEG/PNG block.

    A lossless scanner embeds a page as zlib-compressed raw pixels with a colour
    space, not as a JPEG - the Ali Baba FY2023 audit is 32 pages of it. The mode
    is taken from the stated Device colour space when present; otherwise it is
    INFERRED from the byte count per pixel, which also covers /ICCBased streams
    whose component count sits behind an indirect reference this parser does not
    chase. Anything that fits no known layout returns None and stays a counted,
    reported unread page."""
    if _PILImage is None or not w or not h:
        return None
    raw = _unwrap(data, filters)  # undo wrapper filters ahead of the final one
    if raw is None:
        return None
    raw = _inflate(raw)
    if not raw:
        return None
    bpc = _int(head, b"BitsPerComponent", 8)
    pred = _int(head, b"Predictor", 1)
    if bpc == 1:
        rowbytes = (w + 7) // 8
        if pred >= 10:
            raw = _undo_png_predictor(raw, rowbytes, 1)
        if len(raw) < rowbytes * h:
            return None
        mode, ncomp = "1", 1
    elif bpc == 8:
        if pred >= 10:
            # Predictor rows carry one extra byte; infer components from that.
            ncomp = max(1, round((len(raw) / h - 1) / w))
            raw = _undo_png_predictor(raw, w * ncomp, ncomp)
        else:
            ncomp = max(1, round(len(raw) / (w * h)))
        if b"/DeviceRGB" in head:
            ncomp = 3
        elif b"/DeviceCMYK" in head:
            ncomp = 4
        elif b"/DeviceGray" in head:
            ncomp = 1
        mode = {1: "L", 3: "RGB", 4: "CMYK"}.get(ncomp)
        rowbytes = w * ncomp
        if mode is None or len(raw) < rowbytes * h:
            return None
    else:
        return None  # 2/4/16-bit samples - unseen in scanner output so far
    try:
        img = _PILImage.frombytes(mode, (w, h), bytes(raw[:rowbytes * h]))
        if re.search(rb"/Decode\s*\[\s*1\s+0", head):
            from PIL import ImageOps
            img = ImageOps.invert(img.convert("L")).convert(mode if mode != "CMYK" else "L")
        fmt, b = _to_jpeg(img)
        return {"format": fmt, "bytes": b}
    except Exception:
        return None


def _png(head, data, h):
    try:
        return ccitt.fax_to_png(
            data, _int(head, b"Columns", 1728), rows=h,
            k=_int(head, b"K", 0),
            byte_align=b"/EncodedByteAlign true" in head,
            invert=bool(re.search(rb"/Decode\s*\[\s*1\s+0\s*\]", head)))
    except Exception:
        # A malformed mask is one unread page, never a dead extraction unit.
        return None


def _raster_pages(pdf, cap=IMAGE_CAP, max_bytes=MAX_BYTES):
    """Render whole pages to JPEG through pypdfium2 - the fallback of last resort.

    Lifting the scanner's own embedded images out is still the first choice: it
    is exact, cheap, and keeps the text masks crisp. This exists for the pages
    that path cannot hand over - an image filter with no decoder here, a
    malformed mask, an exotic colour space. Rendering reproduces what a human
    would see, which is strictly better than counting the page unread.

    140 dpi matches the PAGE_AREA assumption used to recognise page-sized
    rasters. Returns the same shape as `page_images`, or None when pypdfium2 or
    Pillow is absent or the file does not open - the caller falls back to the
    lift-out result it already has.
    """
    if _pdfium is None or _PILImage is None:
        return None
    try:
        doc = _pdfium.PdfDocument(pdf)
    except Exception:
        return None
    try:
        n = len(doc)
        kept, spent, dropped = [], 0, 0
        for i in range(n):
            if len(kept) >= cap:
                dropped = n - i
                break
            try:
                page = doc[i]
                pil = page.render(scale=140 / 72).to_pil()
                page.close()
            except Exception:
                dropped += 1
                continue
            fmt, b = _to_jpeg(pil)
            if spent + len(b) > max_bytes:
                dropped = n - i
                break
            kept.append({"format": fmt, "bytes": b})
            spent += len(b)
        if not kept:
            return None
        return {"images": kept, "unread": 0, "dropped": dropped}
    finally:
        try:
            doc.close()
        except Exception:
            pass


def page_images(pdf, cap=IMAGE_CAP, max_bytes=MAX_BYTES):
    """The page pictures inside a scanned PDF, in the order they appear.

    Returns ``{"images": [{"format": "jpeg"|"png", "bytes": ...}], "unread": int,
    "dropped": int}``. ``unread`` counts page-sized images in a filter this cannot
    hand over; ``dropped`` counts readable ones past ``cap`` or past ``max_bytes``.
    Both are for the caller to report - a page nobody could read is a fact about
    the document.
    """
    # Two passes, because decoding is the expensive half and most of it is waste.
    # The first pass reads dictionaries only and de-duplicates on the RAW stream
    # bytes - a letterhead band repeated down a document, or one scan referenced
    # from several pages, is the same stream either way, and comparing raw is both
    # cheaper and no weaker than comparing decoded output.
    cands, seen = [], set()
    for head, data, w, h, filters in _images(pdf):
        key = (len(data), data[:64], data[-64:])
        if key in seen:
            continue
        seen.add(key)
        cands.append((head, data, w, h, filters))

    # Second pass decodes, and stops at the first limit it hits. Decoding past
    # `cap` used to happen and then get thrown away by a slice: on the FY2024
    # statements that is 29 masks decoded to send 3, seven seconds spent to
    # produce nothing. A page past a limit is counted, not decoded.
    kept, spent, unread, dropped = [], 0, 0, 0
    globals_table = None
    for i, (head, data, w, h, filters) in enumerate(cands):
        if len(kept) >= cap:
            dropped = len(cands) - i
            break
        img = None
        if filters[-1] == b"DCTDecode":
            raw = _jpeg(data, filters)
            if raw:
                img = {"format": "jpeg", "bytes": raw}
        elif filters[-1] == b"CCITTFaxDecode" and len(filters) == 1:
            raw = _png(head, data, h)
            if raw:
                img = {"format": "png", "bytes": raw}
        elif filters[-1] == b"JPXDecode":
            img = _jpx(data, filters)
        elif filters[-1] == b"JBIG2Decode":
            if globals_table is None:
                globals_table = _globals_table(pdf)
            img = _jbig2(head, data, filters, globals_table)
        elif filters[-1] == b"FlateDecode":
            img = _flate_img(head, data, w, h, filters)
        if img is None:
            unread += 1
            continue
        n = len(img["bytes"])
        # No first-image exemption: Converse caps a single image below this budget
        # anyway, so keeping an oversized one would fail the whole call instead of
        # costing one reported page. Everything after it is reported unsent rather
        # than reordered - the images are pages, and pages travel in order.
        if spent + n > max_bytes:
            dropped = len(cands) - i
            break
        kept.append(img)
        spent += n
    # Rasterize as a last resort. `unread` pages are scans in a filter no decoder
    # here handles - before this fallback they reached no model at all and the
    # reviewer was told so in a note. Rendering the whole document reproduces
    # every page, including the unread ones, so prefer it whenever it recovers at
    # least as many pages as lifting did. (Rendered pages replace lifted ones
    # rather than mixing: the two cannot be interleaved in page order.)
    if unread:
        ras = _raster_pages(pdf, cap=cap, max_bytes=max_bytes)
        if ras is not None and len(ras["images"]) >= len(kept):
            return ras
    return {"images": kept, "unread": unread, "dropped": dropped}
