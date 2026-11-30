"""An image over Bedrock's 8000 px side limit is shrunk before it is sent, not
rejected three times (UAT 9 Nov, F N Equipment Rental 9791577: a file never classified)."""
import io, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (os.path.join(HERE, "..", "..", "..", "src"),):
    if os.path.isdir(p):
        sys.path.insert(0, p)


def _png(w, h):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (255, 255, 255)).save(buf, "PNG")
    return buf.getvalue()


def test_tall_image_is_shrunk_under_the_limit():
    try:
        from PIL import Image
    except ImportError:
        print("skip: no Pillow here"); return
    from rya.providers.llm import _doc_blocks
    b = _doc_blocks([{"format": "png", "bytes": _png(1200, 12000)}])[0]["image"]
    w, h = Image.open(io.BytesIO(b["source"]["bytes"])).size
    assert max(w, h) <= 8000 and h > w and len(b["source"]["bytes"]) <= 3_750_000


def test_image_within_limits_is_untouched():
    try:
        import PIL  # noqa
    except ImportError:
        print("skip: no Pillow here"); return
    from rya.providers.llm import _doc_blocks
    raw = _png(800, 1000)
    assert _doc_blocks([{"format": "png", "bytes": raw}])[0]["image"]["source"]["bytes"] == raw


def test_heavy_photo_is_brought_under_the_byte_limit():
    try:
        from PIL import Image
    except ImportError:
        print("skip: no Pillow here"); return
    import random
    from rya.providers.llm import _doc_blocks
    im = Image.frombytes("RGB", (3000, 3000), bytes(random.getrandbits(8) for _ in range(3000 * 3000 * 3)))
    buf = io.BytesIO(); im.save(buf, "PNG")
    assert len(buf.getvalue()) > 3_750_000
    b = _doc_blocks([{"format": "png", "bytes": buf.getvalue()}])[0]["image"]
    assert len(b["source"]["bytes"]) <= 3_750_000


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
    print("image-fit-ok")
