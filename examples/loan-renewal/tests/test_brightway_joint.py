"""UAT 29 Oct 2026, Brightway / Bluedot (item 143): the bank's June LA template has no
rows for the co-borrower Corporate Tax block (Jul B155:B161), so a June download
dropped the co-borrower's figures. They now go into June's Corporate Tax comment
(Jun A153 = Jul A163), under anything the reviewer wrote there; no row is inserted.
"""
import io
import pathlib
import re
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import la_workbook as W  # noqa: E402
import sme_la as L  # noqa: E402

JUL = {"A60": "CLEARSPOT CLEANING LLC", "A154": "FYE'2024", "B155": 12356226, "B156": 860682,
       "B158": 1526000, "B160": 4234567, "B161": "Unqualified"}


def test_the_line_carries_the_printed_figures_and_the_block_formulas():
    s = L.jun_coborrower_ct_comment(JUL)
    assert s == ("Co-borrower CLEARSPOT CLEANING LLC Corporate Tax FYE'2024: Sales AED 12,356,226; "
                 "Net Profit AED 860,682 (NPM 6.97%); EBITDA AED 1,526,000 (EBITDA margin 12.35%); "
                 "Equity AED 4,234,567; Audit Opinion Unqualified."), s


def test_no_co_borrower_figures_no_line():
    assert L.jun_coborrower_ct_comment({"A60": "X", "B161": "Unqualified"}) is None
    assert L.jun_coborrower_ct_comment({}) is None


def test_the_block_has_no_june_row_and_the_comment_does():
    assert all(L.translate_la_addr(a, "Jun_2026") is None for a in ("A154", "B155", "B161"))
    assert L.translate_la_addr("A163", "Jun_2026") == "A153"


def test_the_june_template_takes_the_line_in_a153():
    tpl = (ROOT / "data" / "la-template.xlsx").read_bytes()
    line = L.jun_coborrower_ct_comment(JUL)
    out, rep = W.fill_template(tpl, {"LA": {"A153": "Reviewer note.\n" + line}},
                               anchors=L.LAYOUTS["Jun_2026"]["anchors"], layout="Jun_2026")
    z = zipfile.ZipFile(io.BytesIO(out))
    blob = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml"))
    assert "Co-borrower CLEARSPOT CLEANING LLC Corporate Tax" in blob
    assert not [s for s in rep.get("skipped", []) if s.get("addr") == "A153"], rep.get("skipped")


def test_la_workbook_folds_the_block_on_a_june_template():
    src = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")
    assert re.search(r'jun_coborrower_ct_comment\(values\["LA"\]\) if layout == "Jun_2026"', src)


if __name__ == "__main__":
    for k, fn in list(globals().items()):
        if k.startswith("test_"):
            fn()
    print("test_brightway_joint: ok")
