"""UAT 25-26 Nov: bold and colour a reviewer puts on part of a comment reach the downloaded
LA as rich text in the cell's own font, and the text itself never changes. Runs that do not
spell the cell's value are ignored (the cell is written plain).
A small hand-made workbook stands in for the bank's template."""
import io
import pathlib
import re
import sys
import zipfile
import xml.dom.minidom

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import la_workbook as W  # noqa: E402

PARTS = {
    "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
    "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
    "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="LA" sheetId="1" r:id="rId1"/></sheets></workbook>',
    "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
    "xl/styles.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="2"><font><sz val="11"/><name val="Arial"/></font><font><b/><sz val="11"/><name val="Arial"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment horizontal="center" vertical="top"/><protection locked="0"/></xf></cellXfs></styleSheet>',
    "xl/worksheets/sheet1.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Remarks</t></is></c></row><row r="2"><c r="B2" s="1"/></row><row r="3"><c r="B3" s="2"/></row><row r="4"><c r="B4" s="1"/></row></sheetData></worksheet>',
}


def _tiny():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, x in PARTS.items():
            z.writestr(n, x)
    return buf.getvalue()


def _fill(values, rich=None, **kw):
    out, _ = W.fill_template(_tiny(), {"LA": values}, rich=rich, **kw)
    z = zipfile.ZipFile(io.BytesIO(out))
    for n in z.namelist():
        if n.endswith(".xml"):
            xml.dom.minidom.parseString(z.read(n))       # every part stays well-formed
    sheet = z.read("xl/worksheets/sheet1.xml").decode()
    xfs = re.findall(r'<xf\b[^>]*?(?:/>|>.*?</xf>)',
                     re.search(r"<cellXfs[^>]*>(.*?)</cellXfs>", z.read("xl/styles.xml").decode(), re.S).group(1), re.S)

    def style(addr):
        m = re.search(r'<c r="%s"(?: s="(\d+)")?' % addr, sheet)
        return xfs[int(m.group(1) or 0)]
    return sheet, style



def _runs(sheet, addr):
    m = re.search(r'<c r="%s"[^>]*>(.*?)</c>' % addr, sheet, re.S)
    return re.findall(r"<r><rPr>(.*?)</rPr><t[^>]*>(.*?)</t></r>", m.group(1), re.S) if m else []


def test_bold_and_colour_runs_in_the_cells_font():
    text = "Alpha LLC - no hits\nBeta FZE - one match"
    runs = [{"t": "Alpha LLC", "b": True}, {"t": " - no hits\n"},
            {"t": "Beta FZE", "b": True, "c": "c00000"}, {"t": " - one match", "c": "0070C0"}]
    sheet, style = _fill({"B2": text, "B4": "Plain remark"}, rich={"LA": {"B2": runs, "B4": [{"t": "Plain remark"}]}})
    got = _runs(sheet, "B2")
    assert "".join(t for _, t in got) == text
    assert [("<b/>" in p, re.search(r'rgb="FF([0-9A-F]{6})"', p).group(1) if "rgb=" in p else None) for p, _ in got] == [
        (True, None), (False, None), (True, "C00000"), (False, "0070C0")]
    for p, _ in got:                         # each run keeps the cell's own face and size
        assert '<rFont val="Arial"/>' in p and '<sz val="11"/>' in p
    assert 'wrapText="1"' in style("B2")       # two lines still wrap
    assert not _runs(sheet, "B4")              # runs with no bold or colour: plain text
    assert "<t xml:space=\"preserve\">Plain remark</t>" in sheet


def test_runs_that_do_not_spell_the_value_are_ignored():
    sheet, _ = _fill({"B2": "Changed text"}, rich={"LA": {"B2": [{"t": "Old text", "b": True}]}})
    assert not _runs(sheet, "B2")
    assert "Changed text" in sheet


def test_rich_runs_win_over_the_bold_lead():
    text = "Alpha LLC - no hits"
    sheet, _ = _fill({"B2": text}, rich={"LA": {"B2": [{"t": "Alpha"}, {"t": " LLC - no hits", "c": "00B050"}]}},
                     bold_lead={"LA": ["B2"]})
    got = _runs(sheet, "B2")
    assert [t for _, t in got] == ["Alpha", " LLC - no hits"]
    assert "<b/>" not in got[0][0] and 'rgb="FF00B050"' in got[1][0]


def test_a_bad_colour_is_dropped_not_written():
    sheet, _ = _fill({"B2": "Alpha"}, rich={"LA": {"B2": [{"t": "Alpha", "b": True, "c": "red\"/><x"}]}})
    p = _runs(sheet, "B2")[0][0]
    assert "<b/>" in p and "rgb=" not in p and "<x" not in sheet
