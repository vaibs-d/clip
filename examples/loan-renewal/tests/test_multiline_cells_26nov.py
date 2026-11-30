"""UAT 26 Nov: a cell typed over several lines (Shift+Enter in CLIP) shows them as
lines in the downloaded LA - the cell's own format gains wrap text, nothing else.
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


def _fill(values):
    out, _ = W.fill_template(_tiny(), {"LA": values})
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


def test_line_breaks_wrap_and_keep_the_cells_format():
    sheet, style = _fill({"B2": "Line one\nLine two", "B3": "First\nSecond", "B4": "One line"})
    assert "Line one\nLine two" in sheet
    assert 'wrapText="1"' in style("B2") and 'fontId="1"' in style("B2")
    b3 = style("B3")
    assert 'wrapText="1"' in b3 and 'horizontal="center"' in b3 and 'vertical="top"' in b3
    assert b3.index("<alignment") < b3.index("<protection") and 'locked="0"' in b3
    assert "wrapText" not in style("B4")                   # a one-line value is left as it was


def test_one_wrapped_twin_per_format():
    sheet, style = _fill({"B2": "a\nb", "B4": "c\nd"})
    s2 = re.search(r'<c r="B2" s="(\d+)"', sheet).group(1)
    s4 = re.search(r'<c r="B4" s="(\d+)"', sheet).group(1)
    assert s2 == s4
