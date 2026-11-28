"""UAT 17-23 Nov, workbook UI (made-up data, a small hand-built template).

- No of EMI Serviced: the template formats the cell dd/mm/yy, so a count of 36 printed
  as 05/02/00. A cell named in `plain` is written as a plain number.
- Ownership rows past the template's last table row are added under it (below=True),
  each a copy of that row: its styles, its A:B merge and its row height.
"""
import io
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import la_workbook as wb  # noqa: E402

# cellXfs: 0 General, 1 dd/mm/yy (custom 164), 2 #,##0 (built-in 3), 3 a bordered table cell.
STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
          '<numFmts count="1"><numFmt numFmtId="164" formatCode="dd/mm/yy"/></numFmts>'
          '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
          '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
          '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>'
          '<border><left style="thin"/><right style="thin"/><top style="thin"/><bottom style="thin"/><diagonal/></border></borders>'
          '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
          '<cellXfs count="4"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
          '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
          '<xf numFmtId="3" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
          '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1"/></cellXfs>'
          '</styleSheet>')


def _template():
    rows = []
    for r in range(77, 83):
        rows.append('<row r="%d" ht="25.05" customHeight="1">%s</row>'
                    % (r, ''.join('<c r="%s%d" s="3"/>' % (c, r) for c in "ABCDE")))
    rows.append('<row r="83"><c r="A83"/></row>')
    rows.append('<row r="85"><c r="A85" t="inlineStr"><is><t>FINANCIAL HIGHLIGHTS</t></is></c></row>')
    rows.append('<row r="301"><c r="C301" s="1"/><c r="D301" s="2"/></row>')
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
             + ''.join(rows) + '</sheetData><mergeCells count="6">'
             + ''.join('<mergeCell ref="A%d:B%d"/>' % (r, r) for r in range(77, 83))
             + '</mergeCells></worksheet>')
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="LA" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": STYLES,
        "xl/worksheets/sheet1.xml": sheet,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, x in parts.items():
            z.writestr(n, x)
    return buf.getvalue()


def _parts(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    return z.read("xl/worksheets/sheet1.xml").decode(), z.read("xl/styles.xml").decode()


def _cell(sheet, addr):
    m = re.search(r'<c\b[^>]*\br="%s"[^>]*?(?:/>|>.*?</c>)' % addr, sheet, re.S)
    return m and m.group(0)


def _numfmt(styles, cell_xml):
    s = int(re.search(r'\bs="(\d+)"', cell_xml).group(1))
    xfs = re.findall(r'<xf\b[^>]*?(?:/>|>.*?</xf>)', re.search(r'<cellXfs\b[^>]*>(.*?)</cellXfs>', styles, re.S).group(1), re.S)
    return int(re.search(r'numFmtId="(\d+)"', xfs[s]).group(1))


def test_emi_count_is_a_number_not_a_date():
    tpl = _template()
    out, _ = wb.fill_template(tpl, {"LA": {"C301": "36", "D301": "120000"}}, plain={"LA": ["C301"]})
    sheet, styles = _parts(out)
    c = _cell(sheet, "C301")
    assert "<v>36</v>" in c
    assert _numfmt(styles, c) == 0, c                 # General, not dd/mm/yy
    assert _numfmt(styles, _cell(sheet, "D301")) == 3  # other cells keep theirs
    # Not named: the template's date format stays, so a real date still reads as one.
    out, _ = wb.fill_template(tpl, {"LA": {"C301": "2026-01-31"}})
    sheet, styles = _parts(out)
    assert _numfmt(styles, _cell(sheet, "C301")) == 164


def test_ownership_rows_past_the_table_copy_its_last_row():
    tpl = _template()
    values = {"LA": {"A%d" % r: "Holder %d" % r for r in range(77, 83)}}
    overflow = {"LA": [{"r1": 82, "below": True, "rows": {83: {"A": "Holder 83"}, 84: {"A": "Holder 84"}}}]}
    out, rep = wb.fill_template(tpl, values, overflow=overflow, highlight=False)
    sheet, _ = _parts(out)
    for r in range(77, 85):
        assert "Holder %d" % r in (_cell(sheet, "A%d" % r) or ""), r
    for r in (83, 84):
        assert 's="3"' in _cell(sheet, "C%d" % r), _cell(sheet, "C%d" % r)     # the table's border
        assert re.search(r'<row r="%d"[^>]*ht="25.05"' % r, sheet)
        assert '<mergeCell ref="A%d:B%d"/>' % (r, r) in sheet
    # The spacer and the next section moved down under the added rows.
    assert "FINANCIAL HIGHLIGHTS" in _cell(sheet, "A87")
    assert rep["rowsAdded"] == {"LA": 2}
