"""UAT Nov 2026 (Almadar, CIF 9329494): a CBRB deck filed under the borrower held
Almadar Rest's own sheets. The reader named the borrower as its subject (from
the file's party tag) and took Rest's single-bank FACILITIES block (4,144) for
Rest's row where its CONSOLIDATED FACILITIES print 6,794 / 6,356.

The CBRB reading instruction now says the printed subject wins over the tag,
that a party's totals are its consolidated ones, and that the top-level totals
belong to the subject alone. Read out of src/agent.py by name so this runs
without the rya runtime installed.
"""
import ast
import pathlib

AGENT = pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py"


def _strings(node):
    """Every string constant in an expression, in order - the prompt text with
    the shared suffixes (_AED_UNITS and the like) left out."""
    return "".join(n.value for n in ast.walk(node)
                   if isinstance(n, ast.Constant) and isinstance(n.value, str))


def _cbrb_prompt():
    tree = ast.parse(AGENT.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "EXTRACTION_PROMPTS" for t in node.targets):
            d = node.value
            for k, v in zip(d.keys, d.values):
                if isinstance(k, ast.Constant) and k.value == "cbrb":
                    return " ".join(_strings(v).split())
    raise AssertionError("no cbrb extraction prompt")


def test_cbrb_subject_is_the_printed_one():
    p = _cbrb_prompt()
    assert "as the report itself prints it" in p
    assert "never the party this file was labelled with" in p


def test_cbrb_party_totals_are_consolidated():
    p = _cbrb_prompt()
    assert "come from CONSOLIDATED FACILITIES, never from the single-bank block" in p


def test_cbrb_top_level_totals_are_the_subjects():
    p = _cbrb_prompt()
    assert "are `subject_name`'s own" in p
    assert "never pair one party's name with another party's figures" in p


def test_cbrb_party_hint_defers_to_the_print():
    src = " ".join(AGENT.read_text(encoding="utf-8").split())
    assert 'if p["docType"] == "cbrb": scan_tail += (" A CBRB / RB5 print names the party' in src
