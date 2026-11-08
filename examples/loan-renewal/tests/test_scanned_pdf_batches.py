"""A scanned PDF is read from all its page images, up to OFFICE_IMAGE_CAP, in batches one
request can carry - not cut at one request's 18 images / 3.5 MB, which dropped the tail
of a scanned MOA or tenancy contract (UAT 6 Nov, Mustufa MOA; CMYK tenancy).
Run: python3 -I tests/test_scanned_pdf_batches.py
"""
import ast
import io
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")
sys.path.insert(0, str(ROOT / "src"))


def _lifted():
    names = {"_page_image_docs", "_img_batches", "_office_image_docs"}
    keep = [n for n in ast.parse(SRC).body
            if (isinstance(n, ast.FunctionDef) and n.name in names)
            or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in ("OFFICE_IMAGE_CAP", "IMG_BATCH"))]
    import pdfscan

    def _cpu_call(*a):
        raise RuntimeError("no pool here")
    ns = {"_pdfscan": lambda: pdfscan, "_cpu_call": _cpu_call}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns, pdfscan


def _scan(pages, size=60_000):
    """A scanned-paper PDF built by hand: one page-sized DCT (JPEG) image per page.
    pdfscan hands JPEG streams over as they are, so no image library is needed."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None]
    kids, streams = [], {}
    for i in range(pages):
        img, pg = 3 + 2 * i, 4 + 2 * i
        body = b"\xff\xd8\xff\xe0" + bytes([i % 251]) * size + b"\xff\xd9"
        streams[img] = (b"<< /Type /XObject /Subtype /Image /Width 1200 /Height 1600 /ColorSpace "
                        b"/DeviceGray /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>" % len(body), body)
        objs += [None, "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /XObject "
                 "<< /Im0 %d 0 R >> >> >>" % img]
        kids.append("%d 0 R" % pg)
    objs[1] = "<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join(kids), pages)
    out, offs = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for n, o in enumerate(objs, 1):
        offs.append(out.tell())
        out.write(b"%d 0 obj\n" % n)
        if o is None:
            head, body = streams[n]
            out.write(head + b"\nstream\n" + body + b"\nendstream")
        else:
            out.write(o.encode())
        out.write(b"\nendobj\n")
    x = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for o in offs:
        out.write(b"%010d 00000 n \n" % o)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x))
    return out.getvalue()


def test_batches_respect_count_and_bytes():
    ns, ps = _lifted()
    small = [{"format": "png", "bytes": b"x" * 10}] * 40
    assert [len(b) for b in ns["_img_batches"](small)] == [15, 15, 10]
    big = [{"format": "jpeg", "bytes": b"x" * (ps.MAX_BYTES // 3 + 1)}] * 7
    assert [len(b) for b in ns["_img_batches"](big)] == [2, 2, 2, 1]
    assert ns["_img_batches"]([]) == []


def test_extraction_reads_every_scanned_page():
    pdf = _scan(25)
    ns, ps = _lifted()
    assert ps.page_count_imaged(pdf)
    # one request's limits alone left pages out
    assert len(ps.page_images(pdf)["images"]) == ps.IMAGE_CAP
    blocks, note = ns["_page_image_docs"]({"format": "pdf", "bytes": pdf})
    assert len(blocks) == 25 and not note, note
    assert len(ns["_img_batches"](blocks)) >= 2
    # a caller's own small cap (classification) is kept
    blocks, note = ns["_page_image_docs"]({"format": "pdf", "bytes": pdf}, cap=8)
    assert len(blocks) == 8 and "17 scanned page(s)" in note


def test_the_fat_pdf_path_no_longer_stops_at_15():
    i = SRC.index("An oversized PDF that split_pdf could not cut")
    part = SRC[i:i + 1400]
    assert "cap=15" not in part and "[:15]" not in part
    assert "_page_image_docs(prepped)" in part


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
