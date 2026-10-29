"""The System checklist's party grid runs below the template's last stored row
(row 12), and every party's checks were dropped from the downloaded workbook
with "the template has no row 13" (UAT 28 Oct). Rows are created on that sheet
only; on the LA a missing row is still reported, never invented."""
import io
import pathlib
import re
import sys
import xml.dom.minidom
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import la_workbook as W  # noqa: E402

TPL = (ROOT / "data" / "la-template.xlsx").read_bytes()
SHEET = "System checklist_BU"


def _sheet_xml(out, name):
    z = zipfile.ZipFile(io.BytesIO(out))
    for n in z.namelist():
        if n.endswith(".xml"):
            xml.dom.minidom.parseString(z.read(n))
    wb = z.read("xl/workbook.xml").decode()
    rels = {re.search(r'Id="([^"]+)"', r).group(1): re.search(r'Target="([^"]+)"', r).group(1)
            for r in re.findall(r"<Relationship\b[^>]*>", z.read("xl/_rels/workbook.xml.rels").decode())}
    tag = next(t for t in re.findall(r"<sheet\b[^>]*>", wb) if 'name="%s"' % name in t)
    return z.read("xl/" + rels[re.search(r'r:id="([^"]+)"', tag).group(1)].replace("/xl/", "").lstrip("/")).decode()


def test_checklist_rows_below_the_template_are_written_in_order():
    out, rep = W.fill_template(TPL, {SHEET: {"B13": "Party A", "I13": "Clear", "B15": "Party C", "B14": "Party B"}},
                               highlight=True, grow_sheets={SHEET})
    assert not [s for s in rep["skipped"] if s["sheet"] == SHEET], rep["skipped"]
    x = _sheet_xml(out, SHEET)
    rows = [int(r) for r in re.findall(r'<row r="(\d+)"', x)]
    assert rows == sorted(rows) and {13, 14, 15} <= set(rows)
    assert "Party A" in x and "Party B" in x and "Clear" in x


def test_a_missing_la_row_is_still_reported_not_created():
    out, rep = W.fill_template(TPL, {"LA": {"A999": "x"}}, grow_sheets={SHEET})
    assert any(s["addr"] == "A999" and "no row" in s["why"] for s in rep["skipped"])


if __name__ == "__main__":
    for k, fn in list(globals().items()):
        if k.startswith("test_"):
            fn()
            print("ok", k)
