"""Document names handed to Bedrock Converse must be unique as Bedrock sees them.

Three classify jobs failed every attempt on 27 Oct 2026 with ValidationException
"Messages can't contain duplicate document names". The provider cuts names to 60
characters, so names that were unique before the cut collided after it.

The helpers are lifted out of src/agent.py by name so this runs without the rya
runtime installed (agent.py imports it at module level).
"""
import ast
import pathlib
import re

AGENT = pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py"
WANT = {"_DOC_NAME_MAX", "_IMG_FMTS", "_converse_doc", "_uniq_doc_blocks"}


def _load():
    tree = ast.parse(AGENT.read_text(encoding="utf-8"))
    keep = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in WANT:
            keep.append(node)
        elif isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id in WANT for t in node.targets):
            keep.append(node)
    ns = {"re": re}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(AGENT), "exec"), ns)
    return ns


NS = _load()
uniq = NS["_uniq_doc_blocks"]
MAX = NS["_DOC_NAME_MAX"]


def _wire(name):
    # What rya.providers.llm._doc_blocks sends.
    return re.sub(r"[^A-Za-z0-9 \-\(\)\[\]]", "-", name)[:60] or "document"


def _doc(name, fmt="pdf"):
    return {"name": name, "format": fmt, "bytes": b"x"}


def _assert_unique_on_wire(blocks):
    names = [_wire(b["name"]) for b in blocks
             if isinstance(b, dict) and "name" in b and b.get("format") not in NS["_IMG_FMTS"]]
    assert len({n.casefold() for n in names}) == len(names), names
    assert all(len(b["name"]) <= MAX for b in blocks if "name" in b
               and b.get("format") not in NS["_IMG_FMTS"])


def test_plain_duplicates_get_suffixes():
    out = uniq([_doc("attachment"), _doc("attachment"), _doc("attachment")])
    assert [b["name"] for b in out] == ["attachment", "attachment (2)", "attachment (3)"]


def test_long_names_sharing_first_60_chars():
    stem = "Constitutional Documents 2026 08 11 11 21 09 ppa mahboubah pdf"
    out = uniq([_doc(stem + " part one"), _doc(stem + " part two")])
    _assert_unique_on_wire(out)


def test_suffix_is_not_cut_off_by_the_limit():
    long = "L" * 80
    out = uniq([_doc(long), _doc(long)])
    _assert_unique_on_wire(out)
    assert out[1]["name"].endswith(" (2)")


def test_renamed_block_cannot_collide_with_existing_name():
    out = uniq([_doc("X"), _doc("X (2)"), _doc("X")])
    _assert_unique_on_wire(out)


def test_names_equal_after_sanitising_or_case():
    out = uniq([_doc("Trade_Licence.pdf"), _doc("Trade Licence pdf"), _doc("TRADE LICENCE PDF")])
    _assert_unique_on_wire(out)


def test_images_and_non_dicts_pass_through_untouched():
    img = {"name": "page", "format": "png", "bytes": b"x"}
    out = uniq([_doc("page"), img, "text", img])
    assert out[1] is img and out[2] == "text" and out[3] is img
    assert out[0]["name"] == "page"


def test_input_blocks_are_not_mutated():
    a, b = _doc("same"), _doc("same")
    uniq([a, b])
    assert b["name"] == "same"


if __name__ == "__main__":
    for k, fn in list(globals().items()):
        if k.startswith("test_"):
            fn()
            print("ok", k)
