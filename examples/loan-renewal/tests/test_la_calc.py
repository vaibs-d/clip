"""UAT 12 Nov: the sheets whose figures are formulas over the LA (CAM, ROA, Credit
Tracker, Call Report Scheduler, Simplified Questionnaire) came out of the download
with no stored results, so anything that did not recalculate saw them blank. The
download now carries each formula's result, calculated by the bank's own formulas,
and the review screen shows those sheets as the template lays them out.

The XML helpers run anywhere; the end-to-end check runs where LibreOffice is
installed (the runtime image) and is skipped elsewhere.
"""
import pathlib
import sys
import zipfile
from io import BytesIO

HERE = pathlib.Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "src"))
import la_calc  # noqa: E402

TEMPLATE = HERE.parents[1] / "data" / "la-template.xlsx"


def test_a_result_is_stored_beside_its_formula_and_the_formula_kept():
    sheet = ('<sheetData><row r="4"><c r="A4" s="3"><f>LA!C5</f></c>'
             '<c r="E4" s="3" t="str"><f>LA!B5</f><v>old</v></c>'
             '<c r="F4" s="2"><v>7</v></c>'
             '<c r="G4"><f t="shared" si="0"/></c></row></sheetData>')
    res = {"A4": ("n", "0"), "E4": ("str", "ER/SME/2026/825"), "G4": ("b", "1")}
    out, n = la_calc._store_results(sheet, res)
    assert n == 3
    assert '<c r="A4" s="3"><f>LA!C5</f><v>0</v></c>' in out
    assert '<c r="E4" s="3" t="str"><f>LA!B5</f><v>ER/SME/2026/825</v></c>' in out
    assert '<c r="F4" s="2"><v>7</v></c>' in out            # a plain value is left alone
    assert '<c r="G4" t="b"><f t="shared" si="0"/><v>1</v></c>' in out


def test_the_empty_value_our_writer_emits_is_replaced_not_kept():
    # 13 Nov: `<v />` (with a space) survived beside the new result, so every
    # calculated cell had two <v> and Excel would not open the download.
    sheet = '<c r="A4" s="744"><f>LA!C5</f><v /></c><c r="B4" s="1706" t="n" />'
    out, n = la_calc._store_results(sheet, {"A4": ("n", "0")})
    assert n == 1
    assert out == '<c r="A4" s="744"><f>LA!C5</f><v>0</v></c><c r="B4" s="1706" t="n" />'


def _one_value_per_cell(xlsx):
    import xml.etree.ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    z = zipfile.ZipFile(BytesIO(xlsx))
    for name in z.namelist():
        if name.startswith("xl/worksheets/sheet"):
            for c in ET.fromstring(z.read(name)).iter(ns + "c"):
                assert len(c.findall(ns + "v")) <= 1, (name, c.get("r"))


def test_results_are_read_only_from_formula_cells():
    sheet = ('<c r="B84" s="9"><f>SUM(B74:B83)</f><v>41448</v></c>'
             '<c r="C84" s="9"><v>5</v></c><c r="D84" t="str"><f>A1</f><v></v></c>')
    assert la_calc._formula_results(sheet) == {"B84": ("n", "41448"), "D84": ("str", "")}


def _book(sheets):
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", '<workbook><sheets>' + "".join(
            '<sheet name="%s" sheetId="%d"%s r:id="rId%d"/>' % (n, i + 1, ' state="hidden"' if h else "", i + 1)
            for i, (n, h) in enumerate(sheets)) + '</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships>' + "".join(
            '<Relationship Id="rId%d" Target="worksheets/sheet%d.xml"/>' % (i + 1, i + 1)
            for i in range(len(sheets))) + '</Relationships>')
        for i in range(len(sheets)):
            z.writestr("xl/worksheets/sheet%d.xml" % (i + 1), "<worksheet/>")
    return buf.getvalue()


def test_sheets_are_found_by_name_and_hidden_ones_shown_for_the_screen():
    x = _book([("LA", False), ("CAM", True), ("List Sheet", True)])
    assert la_calc._sheet_paths(zipfile.ZipFile(BytesIO(x))) == {
        "LA": "xl/worksheets/sheet1.xml", "CAM": "xl/worksheets/sheet2.xml",
        "List Sheet": "xl/worksheets/sheet3.xml"}
    wb = zipfile.ZipFile(BytesIO(la_calc._unhide(x, {"CAM"}))).read("xl/workbook.xml").decode()
    assert '<sheet name="CAM" sheetId="2" r:id="rId2"/>' in wb
    assert '<sheet name="List Sheet" sheetId="3" state="hidden" r:id="rId3"/>' in wb


def test_screen_markup_keeps_the_table_and_drops_anything_active():
    raw = ('<table cellspacing="0" border="0"><colgroup width="298"></colgroup>'
           '<tr><td style="border-top: 1px solid #000000" colspan=6 bgcolor="#000000" '
           'data-sheets-value="x" onclick="alert(1)"><font face="Verdana" color="#FFFFFF">'
           'Call Report &amp; <b>Scheduler</b></font></td></tr>'
           '<tr><td style="background:url(http://x/y)"><a href="http://x">link</a>'
           '<img src="x"><script>alert(2)</script></td></tr></table>')
    out = la_calc._clean(raw)
    assert '<td style="border-top: 1px solid #000000" colspan="6" bgcolor="#000000">' in out
    assert "Call Report &amp; <b>Scheduler</b>" in out
    for bad in ("onclick", "data-sheets", "url(", "<a", "<img", "<script", "href"):
        assert bad not in out, bad
    assert "alert(2)" not in out


def test_the_template_calculates_end_to_end():
    if not la_calc.soffice() or not TEMPLATE.exists():
        print("skip: no LibreOffice or no template here")
        return
    x = TEMPLATE.read_bytes()
    out, counts = la_calc.cache_values(x)
    assert counts.get("CAM", 0) >= 500 and counts.get("ROA", 0) >= 200, counts
    assert counts.get("Credit Tracker", 0) >= 30, counts
    # The workbook is ours: every part but the calculated sheets is byte-identical.
    a, b = zipfile.ZipFile(BytesIO(x)), zipfile.ZipFile(BytesIO(out))
    assert a.namelist() == b.namelist()
    assert a.read("xl/styles.xml") == b.read("xl/styles.xml")
    _one_value_per_cell(out)
    sheets = la_calc.sheets_html(x)
    assert set(sheets) == set(la_calc.LINKED_SHEETS), sorted(sheets)
    assert "CREDIT ASSESSMENT MEMO" in sheets["CAM"]
    assert "Call Report Scheduler" in sheets["Call Report Scheduler"]


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("ok test_la_calc")
