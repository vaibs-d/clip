"""Make a file readable before anything tries to read it.

An extension is a claim, not evidence, and in a real credit file the claim is
often false. Measured across the Glazier pack:

  - `BA_Letter.doc` begins `<!-- saved from url` - it is HTML. Sent as MS_WORD
    because of its name, Converse answers "The detected filetype is HTML, but the
    provided filetype was MS_WORD" and the file is lost.
  - `Limit Application-Renewal_Glazier-2026.xlsm` is a macro-enabled workbook of
    24 sheets. `.xlsm` is not a format Converse takes, so it was labelled `pdf`
    and answered "the document source bytes could not be parsed". That file is
    the customer's PRIOR LIMIT APPLICATION - the single most useful document in
    the pack for renewing one - and it was being dropped over a file suffix.
  - `AECB(...).TIF` is a 60-strip CCITT G4 fax - the AECB consent and request
    checklist, scanned sideways. Same story: not a document format, so it was
    labelled `pdf` and hit the same parse error.

None of that is a model problem and none of it should reach a model. This module
sniffs what a file actually is and hands back something Converse accepts, or says
plainly that it cannot - which is the other half of the job. Ten `.msg` files in
the same pack cannot be converted here, and a caller that is told so can record
"format not readable" instead of dying with a parse error and leaving a file
looking unclassifiable.

Nothing here guesses. Every conversion is byte-driven and reversible in meaning:
a macro workbook loses only its macros, a fax becomes a picture of itself.
"""
import io
import re
import struct
import zipfile

try:
    import ccitt
except ImportError:                            # loaded by path; see agent._pdfscan
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ccitt

#: Formats Converse accepts as a document block.
DOC_FORMATS = ("pdf", "csv", "doc", "docx", "xls", "xlsx", "html", "txt", "md")

#: Formats Converse accepts as an image block.
IMAGE_FORMATS = ("png", "jpeg", "gif", "webp")

#: OOXML content types, and what a macro-enabled one becomes once the macros are
#: gone. Excel and Word both refuse to open a file whose main part content type
#: does not match its container, so this substitution is the whole conversion.
_MACRO_MAIN = {
    "application/vnd.ms-excel.sheet.macroEnabled.main+xml":
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
    "application/vnd.ms-word.document.macroEnabled.main+xml":
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
}
_VBA = re.compile(r"vbaproject|vbadata|vbaprojectsignature")
_VBA_CT = re.compile(
    r"<(?:Override|Default)\b[^>]*(?:vbaProject|vbaData|ms-office\.vbaProject)[^>]*/>",
    re.I)
_VBA_REL = re.compile(r"<Relationship\b[^>]*vbaProject[^>]*/>", re.I)

# ---- TIFF -----------------------------------------------------------------
_T_WIDTH, _T_LENGTH, _T_BITS, _T_COMPRESSION, _T_PHOTOMETRIC = 256, 257, 258, 259, 262
_T_FILLORDER, _T_STRIPOFFSETS, _T_ROWSPERSTRIP, _T_STRIPBYTES = 266, 273, 278, 279
_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}
_TYPE_FMT = {1: "B", 3: "H", 4: "I", 6: "b", 8: "h", 9: "i"}
#: Bit-reversal table for FillOrder 2, where each byte is stored least
#: significant bit first. Rare, but a fax gateway that does it produces a file
#: that decodes to noise rather than failing, which is the dangerous kind.
_REVERSE = bytes(int("{:08b}".format(i)[::-1], 2) for i in range(256))


def sniff(data):
    """What these bytes actually are: one of `DOC_FORMATS`, an image format,
    "tiff", "ole", "zip", or None when nothing recognises it.

    "ole" and "zip" are containers rather than formats - a caller wanting a
    format calls `prepare`, which resolves them.
    """
    if not data:
        return None
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "ole"
    if data[:2] == b"PK":
        return "zip"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    head = data[:1024].lstrip().lower()
    if (head.startswith(b"<!doctype html") or head.startswith(b"<html")
            or head.startswith(b"<!-- saved from url") or b"<meta http-equiv" in head
            or head.startswith(b"<?xml") and b"<html" in head):
        return "html"
    try:
        data[:4096].decode("utf-8")
        return "txt"
    except UnicodeDecodeError:
        return None


def zip_kind(data):
    """The OOXML flavour of a zip, read from `[Content_Types].xml`.

    Returns "xlsx", "docx", "xlsm", "docm", "pptx" or None. The macro-enabled
    content types are `application/vnd.ms-excel...` - NOT `spreadsheetml...` -
    which is worth stating because checking for the wrong string reports a macro
    workbook as a plain one, and the conversion below then does nothing while
    appearing to succeed.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            ct = z.read("[Content_Types].xml").decode("utf-8", "replace")
    except Exception:
        return None
    if "ms-excel.sheet.macroEnabled" in ct:
        return "xlsm"
    if "ms-word.document.macroEnabled" in ct:
        return "docm"
    if "spreadsheetml.sheet.main" in ct or "spreadsheetml" in ct:
        return "xlsx"
    if "wordprocessingml" in ct:
        return "docx"
    if "presentationml" in ct:
        return "pptx"
    return None


def demacro(data):
    """A macro-enabled workbook or document as its plain equivalent, or None.

    Three edits, all of them required together - Excel opens the result only if
    the container, the main part's content type and the relationships agree:
    drop the VBA parts, retype the main part, and drop the relationship that
    pointed at the VBA. Everything else is copied through byte for byte, so no
    cell value passes through a parser on the way.
    """
    try:
        src = zipfile.ZipFile(io.BytesIO(data))
    except Exception:
        return None
    out = io.BytesIO()
    try:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for item in src.infolist():
                low = item.filename.lower()
                if _VBA.search(low.rsplit("/", 1)[-1]):
                    continue
                body = src.read(item.filename)
                if low == "[content_types].xml":
                    text = body.decode("utf-8", "replace")
                    text = _VBA_CT.sub("", text)
                    for macro, plain in _MACRO_MAIN.items():
                        text = text.replace(macro, plain)
                    body = text.encode("utf-8")
                elif low.endswith(".rels"):
                    body = _VBA_REL.sub("", body.decode("utf-8", "replace")).encode("utf-8")
                # compress_type is set explicitly: an entry copied from a STORED
                # source would otherwise keep STORED and inflate the result.
                dst.writestr(item.filename, body, zipfile.ZIP_DEFLATED)
    except Exception:
        return None
    finally:
        src.close()
    return out.getvalue()


# ---- OOXML workbooks ------------------------------------------------------
_SHEET_TAG = re.compile(r"<sheet\b[^>]*?/>|<sheet\b[^>]*?>.*?</sheet>", re.S)
_REL_TAG = re.compile(r"<Relationship\b[^>]*?/>", re.S)
_OVERRIDE = re.compile(r"<Override\b[^>]*?/>", re.S)
_ROW = re.compile(rb"<row\b[^>]*?/>|<row\b[^>]*?>.*?</row>", re.S)
_SHEETDATA = re.compile(rb"<sheetData\b[^>]*?>(.*?)</sheetData>", re.S)
#: A cell that holds a SHARED string, and the index it holds. Matched without a
#: `<c>...</c>` body pattern on purpose: a lazy body match over a worksheet row
#: backtracks catastrophically - one 507 KB tab of the prior LA took 41 seconds
#: and mis-measured itself by a factor of two, because a cell with no closing tag
#: sends the scan across every cell after it.
_SREF = re.compile(rb'<c\b[^>]*t="s"[^>]*>\s*<v>(\d+)</v>')
_SI = re.compile(r"<si\b.*?</si>", re.S)
_TAGS = re.compile(rb"<[^>]+>")

#: How a sheet's size turns into tokens, measured against a real rejection: the
#: prior LA is 2,708,508 bytes of worksheet XML and Converse charged 213,650
#: tokens for it - 12.7 bytes per token. That the grid, not the writing, is what
#: costs is the whole point: the same workbook holds only 87,090 characters of
#: cell text, a quarter of the tokens, because an Excel sheet is mostly styled
#: empty cells and the parser renders them.
_XML_BYTES_PER_TOKEN = 12.7
#: The other direction, and the reason two measures are kept rather than one. A
#: tab of long sentences inverts the ratio - the SICR checklist in that same
#: workbook is 1.9 bytes of XML per character - so sizing on XML alone would
#: under-read a text-heavy tab by the factor that matters. Whichever measure says
#: "bigger" is the one used.
_CHARS_PER_TOKEN = 3.5


def _attr(tag, name):
    m = re.search(r'\b%s="([^"]*)"' % re.escape(name), tag)
    return m.group(1) if m else ""


def _resolve(base, target):
    """A relationship target as a zip entry path. Targets are relative to the
    directory of the part that declares them, unless they start with "/", which
    roots them at the container."""
    if target.startswith("/"):
        return target[1:]
    out = []
    for seg in (base + target).split("/"):
        if seg == "..":
            if out:
                out.pop()
        elif seg not in ("", "."):
            out.append(seg)
    return "/".join(out)


def xlsx_sheets(data):
    """Every worksheet of a workbook in TAB order: `[{"name", "part", "bytes"}]`.

    `bytes` is the UNCOMPRESSED size of the sheet's XML, taken from the zip
    directory. It is the only measure of how much text a sheet will become that
    costs nothing to read, and it is a proxy rather than a count - a sheet heavy
    with styling weighs more here than it does in tokens, which errs the safe way.

    Read through `xl/workbook.xml` and its relationships rather than off the zip
    listing, because `sheet1.xml` is not necessarily the first tab and a workbook
    can carry worksheet parts that no tab points at.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            wb = z.read("xl/workbook.xml").decode("utf-8", "replace")
            rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8", "replace")
            sizes = {i.filename: i.file_size for i in z.infolist()}
    except Exception:
        return []
    target = {}
    for tag in _REL_TAG.findall(rels):
        target[_attr(tag, "Id")] = _resolve("xl/", _attr(tag, "Target"))
    out = []
    for tag in _SHEET_TAG.findall(wb):
        part = target.get(_attr(tag, "r:id")) or target.get(_attr(tag, "id"))
        if not part or part not in sizes:
            continue
        out.append({"name": _attr(tag, "name"), "part": part, "bytes": sizes[part]})
    return out


def _row_tokens(row, ss):
    """The tokens one row of worksheet XML is worth, by both measures.

    The character count comes from stripping the tags out of the row, which picks
    up every number and every inline string in one linear pass, and then adding
    what each shared-string reference expands to. Stripping leaves the reference
    index behind as digits, so a string is over-counted by two or three
    characters - the safe direction, and cheaper than being exact.
    """
    chars = len(_TAGS.sub(b"", row))
    for m in _SREF.finditer(row):
        try:
            chars += len(ss[int(m.group(1))])
        except (ValueError, IndexError):
            pass
    return max(len(row) / _XML_BYTES_PER_TOKEN, chars / _CHARS_PER_TOKEN)


def _shared_strings(z):
    """The workbook's shared string table as plain text, or [] if it has none."""
    try:
        body = z.read("xl/sharedStrings.xml").decode("utf-8", "replace")
    except Exception:
        return []
    return [re.sub(r"<[^>]+>", "", m) for m in _SI.findall(body)]


def xlsx_weigh(data):
    """`xlsx_sheets` with a `tokens` estimate added to each sheet.

    Costs one inflate of the workbook, which is the price of not guessing: sizing
    a tab by its XML alone under-reads one full of sentences, and sizing it by its
    text alone under-reads one that is mostly empty grid. Falls back to the XML
    measure alone if the sheets cannot be read.
    """
    sheets = xlsx_sheets(data)
    if not sheets:
        return []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            ss = _shared_strings(z)
            for s in sheets:
                rows = _ROW.findall(z.read(s["part"]))
                s["tokens"] = int(max(s["bytes"] / _XML_BYTES_PER_TOKEN,
                                      sum(_row_tokens(r, ss) for r in rows))) + 1
    except Exception:
        for s in sheets:
            s["tokens"] = int(s["bytes"] / _XML_BYTES_PER_TOKEN) + 1
    return sheets


def _row_windows(rows, head, max_tokens, ss):
    """A sheet's rows cut into consecutive windows that each fit `max_tokens`.

    Windows are 1-based inclusive ordinal positions among the `<row>` elements,
    which is a position and not the `r=` number Excel shows - a sheet may skip row
    numbers, and slicing has to be exact. `head` is what the part costs before any
    row (dimension, column widths, merges), charged to every window because it is
    sent with every one.
    """
    out, start, spent = [], 0, head
    for i, r in enumerate(rows):
        t = _row_tokens(r, ss)
        if i > start and spent + t > max_tokens:
            out.append((start + 1, i))
            start, spent = i, head
        spent += t
    out.append((start + 1, len(rows)))
    return out


def xlsx_plan(data, max_tokens):
    """A workbook cut into units that each fit `max_tokens`.

    Returns `[{"sheets": [name, ...], "rows": None | (first, last)}]` in tab
    order, or `[]` for anything that is not a workbook. This is the page-range
    split of a spreadsheet: the customer's prior LA is 12 tabs and 2.7 MB of
    worksheet XML, it reached Converse as one document, and the answer was "prompt
    is too long: 213650 tokens > 200000 maximum" - the whole file lost for want of
    any unit smaller than itself.

    Small tabs travel together; a tab too big for a unit on its own is split by
    ROWS across consecutive units, and `rows` says which ones. Nothing is dropped
    at any size, which is the difference between chunking and truncating: the
    facility offer letter tab of that same workbook is 467 rows and would lose its
    last 167 to a size cap, and those rows are the conditions.
    """
    sheets = xlsx_weigh(data)
    if not sheets:
        return []
    big = {s["name"] for s in sheets if s["tokens"] > max_tokens}
    windows = {}
    if big:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                ss = _shared_strings(z)
                for s in sheets:
                    if s["name"] not in big:
                        continue
                    xml = z.read(s["part"])
                    m = _SHEETDATA.search(xml)
                    rows = _ROW.findall(m.group(1)) if m else []
                    head = (len(xml) - len(m.group(1)) if m else len(xml)) \
                        / _XML_BYTES_PER_TOKEN
                    windows[s["name"]] = (_row_windows(rows, head, max_tokens, ss)
                                          if rows else [None])
        except Exception:
            windows = {}
    units, cur, spent = [], [], 0
    for s in sheets:
        if s["name"] in windows:
            if cur:
                units.append({"sheets": cur, "rows": None})
                cur, spent = [], 0
            for w in windows[s["name"]]:
                units.append({"sheets": [s["name"]], "rows": w})
            continue
        if cur and spent + s["tokens"] > max_tokens:
            units.append({"sheets": cur, "rows": None})
            cur, spent = [], 0
        cur.append(s["name"])
        spent += s["tokens"]
    if cur:
        units.append({"sheets": cur, "rows": None})
    return units


def xlsx_subset(data, unit):
    """The workbook as one unit of `xlsx_plan`: those tabs, those rows. Bytes, or
    None if the unit names nothing this workbook has.

    Four edits, and the file opens only with all four: drop the worksheet parts
    that go, drop their relationship parts with them, drop the `<sheet>` tabs and
    the relationships that pointed at them, and drop the calculation chain, which
    indexes cells by sheet and is the one part that cannot survive a sheet
    leaving. Everything else - shared strings, styles, the surviving rows - is
    copied byte for byte, so no cell value passes through a parser on the way.

    `unit` may also be a plain list of tab names, meaning all of their rows.
    """
    if isinstance(unit, dict):
        names, rows = unit.get("sheets") or [], unit.get("rows")
    else:
        names, rows = unit or [], None
    sheets = xlsx_sheets(data)
    if not sheets:
        return None
    keep_names = set(names)
    keep = {s["part"] for s in sheets if s["name"] in keep_names}
    if not keep:
        return None
    drop = {s["part"] for s in sheets if s["name"] not in keep_names}
    for p in list(drop):
        head, _, tail = p.rpartition("/")
        drop.add("%s/_rels/%s.rels" % (head, tail) if head else "_rels/%s.rels" % tail)

    def _kept_override(tag):
        part = _attr(tag, "PartName").lstrip("/")
        return not (part in drop or part.endswith("calcChain.xml"))

    def _kept_rel(tag):
        t = _attr(tag, "Target")
        return not (_resolve("xl/", t) in drop or t.endswith("calcChain.xml"))

    out = io.BytesIO()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as src, \
                zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for item in src.infolist():
                name = item.filename
                if name in drop or name.endswith("calcChain.xml"):
                    continue
                body = src.read(name)
                low = name.lower()
                if low == "[content_types].xml":
                    text = body.decode("utf-8", "replace")
                    body = _OVERRIDE.sub(
                        lambda m: m.group(0) if _kept_override(m.group(0)) else "",
                        text).encode("utf-8")
                elif low == "xl/workbook.xml":
                    text = body.decode("utf-8", "replace")
                    body = _SHEET_TAG.sub(
                        lambda m: m.group(0)
                        if _attr(m.group(0), "name") in keep_names else "",
                        text).encode("utf-8")
                elif low == "xl/_rels/workbook.xml.rels":
                    text = body.decode("utf-8", "replace")
                    body = _REL_TAG.sub(
                        lambda m: m.group(0) if _kept_rel(m.group(0)) else "",
                        text).encode("utf-8")
                elif rows and name in keep:
                    body = _keep_rows(body, rows)
                dst.writestr(name, body, zipfile.ZIP_DEFLATED)
    except Exception:
        return None
    return out.getvalue()


def _keep_rows(xml, window):
    """A worksheet's XML holding only rows `window` - a 1-based inclusive ordinal
    range. Cutting at row boundaries keeps the part well formed; the `dimension`
    tag is left describing the whole sheet, which nothing reading these bytes
    depends on, and which keeps a row's own number honest."""
    m = _SHEETDATA.search(xml)
    if not m:
        return xml
    rows = _ROW.findall(m.group(1))
    if not rows:
        return xml
    a, b = window
    kept = rows[max(0, a - 1):b]
    return xml[:m.start(1)] + b"".join(kept) + xml[m.end(1):]


def _tiff_tags(data, off, bo):
    """One IFD as {tag: [values]}, plus the offset of the next IFD."""
    (count,) = struct.unpack_from(bo + "H", data, off)
    tags = {}
    for i in range(count):
        e = off + 2 + i * 12
        tag, typ, n = struct.unpack_from(bo + "HHI", data, e)
        size = _TYPE_SIZE.get(typ, 0) * n
        if not size:
            continue
        pos = e + 8 if size <= 4 else struct.unpack_from(bo + "I", data, e + 8)[0]
        fmt = _TYPE_FMT.get(typ)
        if fmt and pos + size <= len(data):
            tags[tag] = list(struct.unpack_from(bo + str(n) + fmt, data, pos))
        elif typ == 2 and pos + size <= len(data):
            tags[tag] = [data[pos:pos + size].rstrip(b"\x00")]
    (nxt,) = struct.unpack_from(bo + "I", data, off + 2 + count * 12)
    return tags, nxt


def tiff_pages(data, max_pages=18):
    """Every page of a bitonal TIFF as PNG bytes, plus a count it could not read.

    Returns `(pngs, unread)`. Scope is deliberate: CCITT Group 4 (compression 4)
    and uncompressed 1-bit (compression 1), which is what a fax gateway and a
    bureau print-to-file produce - the AECB checklist in the Glazier pack is 60 G4
    strips of 39 rows at 1653 columns. LZW, JPEG-in-TIFF and PackBits are counted
    as unread rather than half-decoded, because a plausible-looking wrong page in
    a credit file is worse than a page reported as unreadable.

    Strips are decoded independently and their rows concatenated, which is
    correct for G4 in TIFF: each strip restarts coding from an imaginary white
    reference line, so decoding the concatenated bytes as one stream would
    desynchronise at the first strip boundary.

    The page is returned exactly as it was scanned. That AECB checklist comes out
    sideways, and its Orientation tag says 1 - upright - so the paper itself went
    through the scanner rotated and there is nothing in the file to correct it
    from. Rotating on a shape heuristic would be a guess about content, so the
    prompt tells the model a page image may be sideways instead.
    """
    bo = "<" if data[:2] == b"II" else ">"
    try:
        (off,) = struct.unpack_from(bo + "I", data, 4)
    except struct.error:
        return [], 1
    pngs, unread, seen = [], 0, set()
    while off and len(pngs) + unread < max_pages and off not in seen:
        seen.add(off)                          # a ring of IFDs is a malformed file
        try:
            tags, off = _tiff_tags(data, off, bo)
        except (struct.error, IndexError):
            unread += 1
            break
        png = _tiff_page(data, tags)
        if png is None:
            unread += 1
        else:
            pngs.append(png)
    return pngs, unread


def _tiff_page(data, tags):
    def one(tag, default=0):
        v = tags.get(tag)
        return v[0] if v else default

    w, h = one(_T_WIDTH), one(_T_LENGTH)
    comp, bits = one(_T_COMPRESSION, 1), one(_T_BITS, 1)
    if not w or not h or bits != 1 or comp not in (1, 4):
        return None
    offs, counts = tags.get(_T_STRIPOFFSETS) or [], tags.get(_T_STRIPBYTES) or []
    if not offs or len(counts) != len(offs):
        return None
    rps = one(_T_ROWSPERSTRIP, h) or h
    # Photometric 0 is WhiteIsZero, so a set sample is ink and the decoder's own
    # sense of "black run" is already right. Photometric 1 is BlackIsZero, where
    # it is the white runs that were coded, and the page has to be flipped.
    invert = one(_T_PHOTOMETRIC, 0) == 1
    lsb_first = one(_T_FILLORDER, 1) == 2
    stride = (w + 7) // 8
    rows = []
    for i, (o, n) in enumerate(zip(offs, counts)):
        raw = data[o:o + n]
        if lsb_first:
            raw = raw.translate(_REVERSE)
        want = min(rps, h - i * rps)
        if want <= 0:
            break
        if comp == 4:
            try:
                rows.extend(ccitt.decode_g4(raw, w, rows=want))
            except (ValueError, EOFError):
                return None
        else:
            # Uncompressed: the strip already IS packed rows, 1 = black under
            # WhiteIsZero. Turn each row into the change list to_png wants rather
            # than teaching to_png a second input shape.
            for r in range(want):
                line = raw[r * stride:(r + 1) * stride]
                if len(line) < stride:
                    break
                rows.append(_changes(line, w))
    if not rows:
        return None
    return ccitt.to_png(rows, w, invert=invert)


def _changes(line, columns):
    """A packed 1-bit row -> its changing elements, starting from white."""
    out, cur = [], 0
    for x in range(columns):
        bit = (line[x >> 3] >> (7 - (x & 7))) & 1
        if bit != cur:
            out.append(x)
            cur = bit
    return out


# ---- Outlook .msg (OLE2 / MS-CFB compound file) ---------------------------
# A .msg is not a document format Converse reads, but it is not opaque either: it
# is a compound file whose MAPI property streams hold the subject, the
# correspondents and the message body as plain text. The credit files carry them
# as the approval trail - "LM Approval", "RE: <customer> facility" - and dropping
# them lost the one record of who signed off and on what terms. This reads the
# compound-file directory with the standard library only (no dependency), pulls
# the header and body streams, and hands back text a model can read. Attachments
# are left unread: an embedded PDF or image in a .msg is better uploaded on its
# own than smuggled through here, and the body is what the correspondence adds.
_CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ENDOFCHAIN = 0xFFFFFFFE
_FREESECT = 0xFFFFFFFF


def _ole_streams(data):
    """Map of stream name -> bytes for an OLE2 / MS-CFB compound file.

    A tolerant, minimal reader: it follows the FAT, mini-FAT and directory only
    as far as needed to enumerate streams, and returns `{}` on anything it cannot
    parse rather than raising - a malformed .msg is a "not readable" note, not a
    crash.

    Names are top-level only. That is exactly right for a .msg's header and body
    properties, which live at the root; attachment streams live one storage down
    and are reached through `_cfb_parse`, which keeps the tree.
    """
    parsed = _cfb_parse(data)
    if not parsed:
        return {}
    entries, read_entry, _children = parsed
    top = _children(_root_index(entries))
    return {entries[i][0]: read_entry(i) for i in top if entries[i][1] == 2}


def _root_index(entries):
    for i, e in enumerate(entries):
        if e[1] == 5:                            # root storage
            return i
    return 0


def _cfb_parse(data):
    """Low-level MS-CFB access: `(entries, read_entry, children)` or None.

    - `entries[i]` is `(name, type, child, left, right, start, size)` for
      directory index `i` (type 1 = storage, 2 = stream, 5 = root);
    - `read_entry(i)` returns the bytes of stream / root entry `i`;
    - `children(i)` returns the directory indices directly under storage `i`,
      walking the red-black sibling tree.

    Kept separate from `_ole_streams` because attachments need the hierarchy the
    flat name map throws away - two attachments each carry a stream named
    `__substg1.0_37010102`, and only their parent storage tells them apart.
    """
    try:
        if data[:8] != _CFB_MAGIC:
            return None
        sect = 1 << struct.unpack_from("<H", data, 30)[0]        # 512 or 4096
        mini_sz = 1 << struct.unpack_from("<H", data, 32)[0]     # usually 64
        first_dir = struct.unpack_from("<I", data, 48)[0]
        mini_cutoff = struct.unpack_from("<I", data, 56)[0]
        first_minifat = struct.unpack_from("<I", data, 60)[0]
        per = sect // 4

        def read_sector(sid):
            o = 512 + sid * sect
            return data[o:o + sect]

        # DIFAT: first 109 entries inline, then a chain of DIFAT sectors.
        difat = list(struct.unpack_from("<109I", data, 76))
        nxt = struct.unpack_from("<I", data, 68)[0]
        guard = 0
        while nxt < 0xFFFFFFFA and guard < 100000:
            vals = struct.unpack_from("<%dI" % per, read_sector(nxt))
            difat.extend(vals[:-1])
            nxt = vals[-1]
            guard += 1
        fat = []
        for fs in difat:
            if fs < 0xFFFFFFFA:
                fat.extend(struct.unpack_from("<%dI" % per, read_sector(fs)))

        def chain(start, arr):
            out, sid, seen = [], start, set()
            while sid < 0xFFFFFFFA and sid < len(arr) and sid not in seen:
                seen.add(sid)
                out.append(sid)
                sid = arr[sid]
            return out

        def read_big(start, size):
            return b"".join(read_sector(s) for s in chain(start, fat))[:size]

        dir_bytes = read_big(first_dir, 10 ** 9)
        entries = []
        for i in range(0, len(dir_bytes) - 127, 128):
            e = dir_bytes[i:i + 128]
            nlen = struct.unpack_from("<H", e, 64)[0]
            if not 0 < nlen <= 64:
                entries.append(("", 0, _FREESECT, _FREESECT, _FREESECT, 0, 0))
                continue
            name = e[:max(0, nlen - 2)].decode("utf-16-le", "replace")
            entries.append((
                name, e[66],
                struct.unpack_from("<I", e, 76)[0],     # child
                struct.unpack_from("<I", e, 68)[0],     # left sibling
                struct.unpack_from("<I", e, 72)[0],     # right sibling
                struct.unpack_from("<I", e, 116)[0],    # start sector
                struct.unpack_from("<Q", e, 120)[0]))   # size

        root = entries[_root_index(entries)]
        mini_stream = read_big(root[5], root[6]) if root else b""
        minifat = []
        if first_minifat < 0xFFFFFFFA:
            mf = b"".join(read_sector(s) for s in chain(first_minifat, fat))
            minifat = list(struct.unpack_from("<%dI" % (len(mf) // 4), mf))

        def read_mini(start, size):
            return b"".join(mini_stream[s * mini_sz:(s + 1) * mini_sz]
                            for s in chain(start, minifat))[:size]

        def read_entry(i):
            _n, _t, _c, _l, _r, start, size = entries[i]
            return (read_mini(start, size) if size < mini_cutoff
                    else read_big(start, size))

        def children(i):
            if not (0 <= i < len(entries)):
                return []
            out, stack, seen = [], [entries[i][2]], set()   # start at the child
            while stack:
                idx = stack.pop()
                if idx >= len(entries) or idx in seen or idx >= 0xFFFFFFFA:
                    continue
                seen.add(idx)
                out.append(idx)
                stack.append(entries[idx][3])                # left sibling
                stack.append(entries[idx][4])                # right sibling
            return out

        return entries, read_entry, children
    except Exception:
        return None


def msg_attachments(data, max_files=12, max_bytes=25_000_000, _depth=0):
    """Embedded file attachments of an Outlook .msg as `[(filename, bytes)]`.

    Reads each `__attach_version1.0_*` storage's data stream and its display
    name. Bounded so a mail with a hundred inline signature images cannot fan a
    case out into a hundred extraction units; the body already carries the
    decision, and attachments are a bonus. Returns `[]` for a non-.msg or on any
    parse trouble.

    EMAILS INSIDE EMAILS are followed one level: a prior-year LA often arrives
    as last year's approval email forwarded inside this year's - Outlook stores
    that either as an embedded message STORAGE (drag-and-dropped mail,
    PidTagAttachDataObject 3701000D) or as a binary .msg FILE attachment.
    Neither is readable by the model as-is, but both contain real documents, so
    their inner attachments are surfaced with a breadcrumb name
    ("RE Approval.msg / Prior LA.pdf"). Depth-capped at 2 so a crafted
    matryoshka cannot recurse forever.
    """
    parsed = _cfb_parse(data)
    if not parsed:
        return []
    entries, read_entry, children = parsed
    out = []

    def walk(storage_idx, prefix, depth):
        for idx in children(storage_idx):
            if len(out) >= max_files:
                return
            name, otype = entries[idx][0], entries[idx][1]
            if otype != 1 or not name.startswith("__attach_version1.0"):
                continue
            kids = {entries[c][0]: c for c in children(idx)}

            def _prop(pid_type):
                c = kids.get("__substg1.0_" + pid_type)
                return read_entry(c) if c is not None else None

            fn = None
            for pid in ("3707001F", "3704001F", "3707001E", "3704001E"):
                raw = _prop(pid)
                if raw:
                    fn = (raw.decode("utf-16-le", "replace") if pid.endswith("001F")
                          else raw.decode("cp1252", "replace")).rstrip("\x00").strip()
                    if fn:
                        break
            label = (prefix + " / " if prefix else "") \
                + (fn or ("attachment_%d" % len(out)))
            blob = _prop("37010102")                 # PR_ATTACH_DATA_BIN
            if blob and len(blob) <= max_bytes:
                # An attached FILE that is itself a .msg: surface what is
                # inside it instead - the model cannot read the .msg blob.
                if depth < 2 and blob[:8] == _CFB_MAGIC:
                    inner = msg_attachments(blob, max_files - len(out),
                                            max_bytes, depth + 1)
                    if inner:
                        for ifn, iblob in inner:
                            out.append((label + " / " + ifn, iblob))
                        continue
                out.append((label, blob))
                continue
            # Drag-and-dropped email: an embedded message STORAGE whose own
            # subtree is a full message, attach storages included.
            emb = kids.get("__substg1.0_3701000D")
            if emb is not None and entries[emb][1] == 1 and depth < 2:
                walk(emb, label, depth + 1)

    walk(_root_index(entries), "", _depth)
    return out[:max_files]


_HTML_TAG = re.compile(r"(?s)<(script|style)\b.*?</\1>|<[^>]+>")
_WS = re.compile(r"[ \t]*\n\s*\n\s*")


def _html_to_text(s):
    """Rough text of an HTML body - tags dropped, a handful of entities decoded.
    Enough to make an HTML-only email readable; not a renderer."""
    s = _HTML_TAG.sub(" ", s)
    for a, b in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"),
                 ("&quot;", '"'), ("&#39;", "'"), ("&apos;", "'")):
        s = s.replace(a, b)
    return _WS.sub("\n\n", s).strip()


def msg_text(data):
    """Header lines and body of an Outlook .msg as plain text, or "" if the file
    is not a readable .msg. Body prefers the plain-text property, falling back to
    the HTML body stripped to text."""
    streams = _ole_streams(data)
    if not streams:
        return ""

    def prop(pid):
        # Unicode (001F) first, then string8 (001E) tried as UTF-16, UTF-8, latin-1.
        u = streams.get("__substg1.0_%s001F" % pid)
        if u is not None:
            return u.decode("utf-16-le", "replace").rstrip("\x00").strip()
        a = streams.get("__substg1.0_%s001E" % pid)
        if a is not None:
            for enc in ("utf-8", "cp1252", "latin-1"):
                try:
                    return a.decode(enc).rstrip("\x00").strip()
                except UnicodeDecodeError:
                    continue
        return ""

    subject = prop("0037")
    sender = prop("0C1A") or prop("0042") or prop("5D01")
    sender_email = prop("0C1F") or prop("5D01")
    to = prop("0E04")
    date = prop("0039") or prop("0E06")
    body = prop("1000")
    if not body:
        html = prop("1013")
        if html:
            body = _html_to_text(html)
    if not (subject or body):
        return ""
    head = []
    if subject:
        head.append("Subject: " + subject)
    frm = sender + ((" <%s>" % sender_email) if sender_email and sender_email != sender
                    else "")
    if frm.strip():
        head.append("From: " + frm)
    if to:
        head.append("To: " + to)
    if date:
        head.append("Date: " + date)
    return ("\n".join(head) + "\n\n" + body).strip()


def office_encrypted(data):
    """True for an encrypted Office file: a compound file holding the
    `EncryptedPackage` stream (MS-OFFCRYPTO), which Excel and Word write for a
    file with a password to open, or with a sensitivity label that encrypts it."""
    if data[:8] != _CFB_MAGIC:
        return False
    return "EncryptedPackage" in _ole_streams(data)


def is_xlsb(data):
    """True for an Excel Binary workbook (.xlsb): a zip whose workbook part is
    `xl/workbook.bin`."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return "xl/workbook.bin" in z.namelist()
    except Exception:
        return False


def pdf_unlock(data):
    """`(bytes, locked)` for a PDF that may be encrypted.

    Bedrock Converse rejects ANY encrypted PDF outright ("The PDF specified is
    password protected"), including the common bank e-statement case where the
    user password is EMPTY and any viewer opens it without asking - the Emirates
    Islamic statements in the Glazier pack are exactly that. Those are decrypted
    here with the empty password and re-written without encryption, so they read
    like any other PDF. A PDF locked with a real password cannot be read at all:
    `(original bytes, True)` comes back and the caller must say so rather than
    send it and fail the whole Converse call.

    Never raises; anything unexpected returns the bytes untouched, which is the
    behaviour the pipeline had before this existed.
    """
    if b"/Encrypt" not in data:
        return data, False          # the cheap test; trailers spell it literally
    try:
        from pypdf import PdfReader, PdfWriter
        r = PdfReader(io.BytesIO(data))
        if not r.is_encrypted:
            return data, False      # /Encrypt appeared in a content stream only
        try:
            if not r.decrypt(""):
                return data, True
        except Exception:
            return data, True       # AES without its crypto dep, or a real password
        w = PdfWriter()
        for pg in r.pages:
            w.add_page(pg)
        buf = io.BytesIO()
        w.write(buf)
        return buf.getvalue(), False
    except Exception:
        return data, True           # encrypted and unparseable: do not send it


def prepare(name, fmt, data):
    """A version of this file Converse can read, and what was lost saying so.

    Returns `(doc, images, note)`:

      - `doc` is `{"name", "format", "bytes"}` for the document block, or None
        when the file cannot be handed over at all;
      - `images` are extra image blocks, non-empty only for a multi-page fax;
      - `note` is reviewer-facing text, empty when nothing needed saying.

    `fmt` is the caller's guess, normally derived from the file name. It is
    honoured only where the bytes do not contradict it: an extension is the
    weakest evidence available and the one that produced every parse failure in
    this pack.
    """
    if not data:
        return None, [], "%s is empty (0 bytes) and was not read." % name
    kind = sniff(data)
    ext = (name.rsplit(".", 1)[-1].lower() if "." in (name or "") else "")

    if kind == "tiff":
        pngs, unread = tiff_pages(data)
        if not pngs:
            return None, [], ("%s is a TIFF in a compression this reader does not "
                              "decode (only CCITT G4 and uncompressed 1-bit), and was "
                              "NOT read." % name)
        blocks = [{"name": name, "format": "png", "bytes": p} for p in pngs]
        note = ""
        if unread:
            note = ("%d page(s) of %s are in a TIFF compression this reader does not "
                    "decode and were NOT read." % (unread, name))
        return blocks[0], blocks[1:], note

    if kind == "zip":
        flavour = zip_kind(data)
        if flavour is None and is_xlsb(data):
            return None, [], ("%s is saved in Excel Binary format (.xlsb), which CLIP "
                              "cannot open, and was NOT read. Open it in Excel, save it as "
                              "an Excel Workbook (.xlsx) and add it again." % name)
        if flavour in ("xlsm", "docm"):
            plain = demacro(data)
            if plain:
                return ({"name": name, "format": "xlsx" if flavour == "xlsm" else "docx",
                         "bytes": plain}, [], "")
            return None, [], ("%s is a macro-enabled Office file whose macros could not "
                              "be stripped, and was NOT read." % name)
        if flavour in ("xlsx", "docx"):
            return {"name": name, "format": flavour, "bytes": data}, [], ""
        return None, [], ("%s is a zip container this reader does not recognise as an "
                          "Office document, and was NOT read." % name)

    if kind == "ole":
        # A protected Excel or Word file (a password to open it, or a sensitivity
        # label that encrypts it) is NOT a zip any more: Office wraps the encrypted
        # package in a compound file, whatever the extension says. It was read as an
        # Outlook .msg and came back unclassified, with a reason that named the
        # wrong thing (UAT 16-18 Nov: SAS Excel files not taken).
        if office_encrypted(data):
            return None, [], (
                "%s is a protected Excel / Word file (a password to open it, or a "
                "sensitivity label that encrypts it). CLIP cannot open it, so NOTHING "
                "in it was read. Remove the protection in Excel (File > Info), save it "
                "again and add it again." % name)
        # A legacy Office binary. Which one is not in the header - the stream
        # names inside say, but the extension is right here and is reliable for
        # this narrow case, because nothing renames a .doc to .xls.
        if ext in ("xls", "xlt", "xlsb"):
            return {"name": name, "format": "xls", "bytes": data}, [], ""
        if ext in ("doc", "dot"):
            return {"name": name, "format": "doc", "bytes": data}, [], ""
        text = msg_text(data)
        if text:
            base = name.rsplit(".", 1)[0] if "." in (name or "") else (name or "email")
            # The email's own attachments. An image (or a fax) rides alongside the
            # body in the same call, so the model reads a signed approval scan as
            # part of the message it arrived on. A PDF or Office attachment cannot
            # be inlined here - it is a document in its own right - so it is named
            # in the note for the reviewer to upload on its own rather than
            # silently dropped.
            imgs, unread = [], []
            for fn, blob in msg_attachments(data):
                akind = sniff(blob)
                if akind in IMAGE_FORMATS:
                    imgs.append({"name": fn or (base + "-attach"),
                                 "format": akind, "bytes": blob})
                elif akind == "tiff":
                    pages, _ = tiff_pages(blob)
                    imgs.extend({"name": fn or (base + "-attach"),
                                 "format": "png", "bytes": p} for p in pages)
                    if not pages:
                        unread.append(fn or "attachment")
                else:
                    unread.append(fn or "attachment")
            note = ("%s is an Outlook .msg; its headers and message body were read as "
                    "text" % name)
            note += (", and %d image attachment(s) were read alongside it" % len(imgs)
                     if imgs else "")
            note += ("." if not unread else
                     ". Non-image attachment(s) were NOT read - upload separately: "
                     + ", ".join(unread[:8]) + ".")
            return ({"name": base + ".txt", "format": "txt",
                     "bytes": text.encode("utf-8")}, imgs, note)
        return None, [], (
            "%s is a legacy OLE compound file (an Outlook .msg or similar), which "
            "cannot be read as a document. Nothing in it was read." % name)

    if kind == "pdf":
        unlocked, locked = pdf_unlock(data)
        if locked:
            return None, [], (
                "%s is a password-protected PDF. The password is not available to "
                "this system, so NOTHING in it was read. Remove the password (open "
                "it with the password and re-save, or print to PDF) and re-upload."
                % name)
        return {"name": name, "format": "pdf", "bytes": unlocked}, [], ""

    if kind in IMAGE_FORMATS:
        return {"name": name, "format": kind, "bytes": data}, [], ""
    if kind in DOC_FORMATS:
        # The bytes win over the extension. This is the BA_Letter case: named
        # .doc, actually HTML, and rejected outright when sent as MS_WORD.
        if kind == "txt" and ext in ("csv", "md", "txt", "html"):
            kind = ext                          # a text file's flavour IS its name
        return {"name": name, "format": kind, "bytes": data}, [], ""

    # Unrecognised bytes. Keep the caller's guess and let the model try, which is
    # the old behaviour and is right for a PDF with a broken header.
    return {"name": name, "format": fmt or "pdf", "bytes": data}, [], ""
