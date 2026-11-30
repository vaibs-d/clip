"""An office file over the document limit is read from its pictures: all of them, not the
first batch. Al Noor's 7 MB RB5 deck held Sayed Mohammed's print past picture 15 (UAT 4 Nov,
Pradeep 25). Run: python3 -I tests/test_fat_office_images.py
"""
import ast
import io
import pathlib
import zipfile

SRC = (pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py").read_text(encoding="utf-8")


def _lifted():
    keep = [n for n in ast.parse(SRC).body
            if (isinstance(n, ast.FunctionDef) and n.name == "_office_image_docs")
            or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "OFFICE_IMAGE_CAP")]
    ns = {}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns


def _deck(n):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", "<x/>")
        for i in range(n):
            z.writestr(f"word/media/image{i}.png", b"\x89PNG" + bytes([i]) * 9000)
    return b.getvalue()


def test_a_fat_deck_hands_over_every_picture_up_to_the_cap():
    ns = _lifted()
    blocks, note = ns["_office_image_docs"](_deck(40), cap=ns["OFFICE_IMAGE_CAP"])
    assert len(blocks) == 40 and not note
    blocks, note = ns["_office_image_docs"](_deck(63), cap=ns["OFFICE_IMAGE_CAP"])
    assert len(blocks) == 60 and "3 of the file's 63" in note


def test_the_fat_file_path_uses_that_cap_and_keeps_the_note():
    i = SRC.index("A fat docx/xlsx is nearly always fat")
    part = SRC[i:i + 1600]
    assert '_office_image_docs(prepped["bytes"], cap=OFFICE_IMAGE_CAP)' in part
    assert "prep_note, img_note," in part


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
