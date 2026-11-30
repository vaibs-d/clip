"""What the 9 Nov UAT points need the extractor to read.

A blacklist report's reasons are read per party and shown with the flag.

UAT 9 Nov (Nuwan 2i, 9883896): the report printed 'BlackList Desc' (a delinquent card) and
'Negated Desc' (cancelled per a court letter), but the screening schema had only the flag,
so the reasons lived in quotes and never reached the LA's dedupe cell (C238).
"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_schema_and_instruction_carry_the_reasons():
    src = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")
    assert '"blacklist_reason": {}' in src and '"negation_reason": {}' in src
    assert "'BlackList Desc' and 'Negated Desc'" in src


def test_dedupe_cell_prints_the_reasons():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    at = html.index("'pre_screening!C238':")
    rule = html[at:html.index("xf:'dedupe_text'", at)]
    assert "p:'blacklist_reason'" in rule and "p:'negation_reason'" in rule


def test_cbrb_sheet_figures_belong_to_the_named_party():
    # UAT 9 Nov (Nithyalakshmi A12, 0913698): Mohammed Dofiig Tombo's own sheet (430 / 430,
    # one bank) was read onto an entity named 'Personal Loan', leaving his row blank.
    src = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")
    assert "an entity is never named after a product or facility type" in src
