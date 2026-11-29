"""UAT 19 Nov: an Effective LOB the PY LA gives as a year alone ('2013') is right on
screen but showed as 'Jul-05' in the download - the number 2013 in a mmm-yy cell is
serial day 2013, 5 Jul 1905. A year alone goes in as text; a full date stays a date.
A small hand-made workbook stands in for the bank's template. Made-up values."""
import io
import pathlib
import re
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import la_workbook as W  # noqa: E402

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PARTS = {
    "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
    "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
    "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="%s" xmlns:r="%s"><sheets><sheet name="LA" sheetId="1" r:id="rId1"/></sheets></workbook>' % (_NS, _R),
    "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
    # Style 1 is mmm-yy (numFmtId 17), as the template's Effective LOB cells are.
    "xl/styles.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="%s"><fonts count="1"><font><sz val="11"/><name val="Arial"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="17" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs></styleSheet>' % _NS,
    "xl/worksheets/sheet1.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="%s"><sheetData><row r="66"><c r="L66" s="1"/></row><row r="67"><c r="L67" s="1"/></row><row r="68"><c r="L68" s="1"/></row><row r="69"><c r="L69" s="1"/></row></sheetData></worksheet>' % _NS,
}


def _sheet(values):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, x in PARTS.items():
            z.writestr(n, x)
    out, _ = W.fill_template(buf.getvalue(), {"LA": values}, highlight=False)
    return zipfile.ZipFile(io.BytesIO(out)).read("xl/worksheets/sheet1.xml").decode()


def _cell(sheet, addr):
    return re.search(r'<c r="%s"[^>]*?(?:/>|>.*?</c>)' % addr, sheet, re.S).group(0)


def test_a_year_alone_is_written_as_text_not_a_1905_date():
    sheet = _sheet({"L66": "2013", "L67": 2009})
    for addr, year in (("L66", "2013"), ("L67", "2009")):
        c = _cell(sheet, addr)
        assert 't="inlineStr"' in c and ">%s</t>" % year in c, c
        assert "<v>" not in c, c


def test_full_dates_and_month_vintages_stay_dates():
    sheet = _sheet({"L68": "2013-03-15", "L69": "Oct-18"})
    assert re.search(r'<c r="L68" s="1"><v>41348</v></c>', sheet), _cell(sheet, "L68")
    assert re.search(r'<c r="L69" s="1"><v>43374</v></c>', sheet), _cell(sheet, "L69")
