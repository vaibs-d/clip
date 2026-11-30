"""UAT 23 Nov call, item 8 (Pradeep): corporate tax and VAT for any number of co-borrowers,
then totals. Each co-borrower's block is added under the tax blocks, shaped and formatted
like the borrower's own, and on the bank's June template the first co-borrower gets a block
too instead of a line in the Corporate Tax comment. Made-up figures throughout."""
import asyncio
import base64
import io
import pathlib
import re
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import la_workbook as W  # noqa: E402
import sme_la as L  # noqa: E402

TPL = (ROOT / "data" / "la-template.xlsx").read_bytes()
ROWS = {"162": {"A": "FYE'2025 - Co-borrower: Luce Trading LLC", "D": "B. Value Added Tax - Co-borrower: Luce Trading LLC", "_cob1": True},
        "163": {"A": "Sales", "B": 1000000, "E": "Period", "F": "Sales", "G": "Payable Tax", "_cob1": True},
        "164": {"A": "Net Profit ", "B": 50000, "D": "1st Quarter", "E": "01/01/2026 - 31/03/2026", "F": 250000.5, "G": 12500, "_cob1": True},
        "165": {"A": "NPM", "B": 0.05, "_cob1": True},
        "166": {},
        "167": {"A": "Total - all borrowing entities (Nova LLC + Luce Trading LLC)"}}
LIKE = {"162": {"A": "A144", "D": "D144"}, "163": {"A": "A145", "B": "B145", "E": "E145"},
        "164": {"A": "A146", "B": "B146", "D": "D146", "F": "F146"}, "165": {"A": "A147", "B": "B147"},
        "167": {"A": "A144"}}


def _sheet(xlsx):
    z = zipfile.ZipFile(io.BytesIO(xlsx))
    wb = z.read("xl/workbook.xml").decode()
    rels = z.read("xl/_rels/workbook.xml.rels").decode()
    rid = re.search(r'<sheet [^>]*name="LA"[^>]*r:id="([^"]+)"', wb).group(1)
    target = re.search(r'Id="%s"[^>]*Target="([^"]+)"' % rid, rels) or re.search(r'Target="([^"]+)"[^>]*Id="%s"' % rid, rels)
    return z.read("xl/" + target.group(1).lstrip("/").replace("xl/", "")).decode("utf-8", "replace")


def _style(xml, addr):
    m = re.search(r'<c r="%s"[^>]*?\bs="(\d+)"' % addr, xml)
    return int(m.group(1)) if m else None


def _xf(xlsx, xml, addr, key):
    """An attribute (fontId, numFmtId) of the format cell addr carries."""
    st = zipfile.ZipFile(io.BytesIO(xlsx)).read("xl/styles.xml").decode()
    xfs = re.findall(r'<xf\b[^>]*?(?:/>|>.*?</xf>)', re.search(r'<cellXfs[^>]*>(.*?)</cellXfs>', st, re.S).group(1), re.S)
    m = re.search(r'\b%s="(\d+)"' % key, xfs[_style(xml, addr)])
    return m and m.group(1)


def _fill(payload):
    import agent
    out = asyncio.run(agent.la_workbook(payload))
    assert out.get("ok"), out
    return base64.b64decode(out["base64"]), out.get("report") or {}


def test_june_download_gives_the_first_co_borrower_a_block_not_a_comment_line():
    la = {"A60": "Luce Trading LLC", "A144": "FYE'2025 - Borrower: Nova LLC", "B145": 900000,
          "A154": "FYE'2025", "B155": 1000000, "B156": 50000, "B161": "Unqualified"}
    xlsx, rep = _fill({"caseId": "LA-0000001", "values": {"LA": la},
                       "overflow": [{"sheet": "LA", "r1": 161, "below": True, "plain": True, "rows": ROWS, "like": LIKE}]})
    xml = _sheet(xlsx)
    assert "Co-borrower Luce Trading LLC Corporate Tax" not in xml        # no comment line
    assert "FYE'2025 - Co-borrower: Luce Trading LLC" in xml               # the block's heading
    assert "_cob1" not in xml
    # June: the block goes under row 152; its heading looks like the borrower's (A144),
    # its NPM like B147 (0.00%), its money like B145.
    assert _xf(xlsx, xml, "A153", "fontId") == _xf(xlsx, xml, "A144", "fontId")
    assert _xf(xlsx, xml, "B156", "numFmtId") == _xf(xlsx, xml, "B147", "numFmtId")
    assert _xf(xlsx, xml, "B154", "numFmtId") == _xf(xlsx, xml, "B145", "numFmtId")
    assert re.search(r'<c r="B154"[^>]*><v>1000000</v>', xml)


def test_the_writer_reads_a_self_closing_cell_as_one_cell():
    # An added row written with nothing in column A kept A as <c .../>; read as an open
    # tag it swallowed the next cell's formula and the sheet would not open.
    out, _ = W.fill_template(TPL, {"LA": {}}, anchors=L.LAYOUTS["Jun_2026"]["anchors"], layout="Jun_2026",
                             overflow={"LA": [{"r1": 152, "below": True, "plain": True,
                                               "rows": {153: {"D": "x"}, 154: {}}}]})
    xml = _sheet(out)
    assert "//>" not in xml
    import xml.dom.minidom as md
    md.parseString(xml.encode("utf-8"))


def test_like_copies_the_template_cells_format():
    out, _ = W.fill_template(TPL, {"LA": {}}, anchors=L.LAYOUTS["Jun_2026"]["anchors"], layout="Jun_2026",
                             overflow={"LA": [{"r1": 152, "below": True, "plain": True,
                                               "rows": {153: {"A": "Heading"}, 154: {"B": 0.25}},
                                               "like": {153: {"A": "A144"}, 154: {"B": "B147"}}}]})
    xml = _sheet(out)
    # Highlighting clones the style, so compare font and number format, not the index.
    assert _xf(out, xml, "A153", "fontId") == _xf(out, xml, "A144", "fontId")
    assert _xf(out, xml, "B154", "numFmtId") == _xf(out, xml, "B147", "numFmtId")


def _cell_xml(xlsx, sheet, addr):
    z = zipfile.ZipFile(io.BytesIO(xlsx))
    wb = z.read("xl/workbook.xml").decode()
    rels = z.read("xl/_rels/workbook.xml.rels").decode()
    rid = re.search(r'<sheet [^>]*name="%s"[^>]*r:id="([^"]+)"' % re.escape(sheet), wb).group(1)
    target = re.search(r'Id="%s"[^>]*Target="([^"]+)"' % rid, rels) or re.search(r'Target="([^"]+)"[^>]*Id="%s"' % rid, rels)
    xml = z.read("xl/" + target.group(1).lstrip("/").replace("xl/", "")).decode("utf-8", "replace")
    m = re.search(r'<c r="%s"[^>]*?(?:/>|>.*?</c>)' % addr, xml, re.S)
    return m.group(0) if m else ""


def test_a_cell_typed_on_a_bank_sheet_replaces_its_formula_24nov():
    # UAT 24 Nov: every sheet editable. CAM!B84 is =SUM(B74:B83) in the template; a value typed
    # there is written as typed. An LA formula cell is never in the list.
    payload = {"caseId": "LA-0000001", "_noCalc": True,
               "values": {"LA": {"A59": "Nova Trading LLC"}, "CAM": {"B84": "12,500", "C3": "Renewal note"}},
               "overwrite": {"CAM": ["B84", "C3"], "LA": ["B147"]}}
    xlsx, rep = _fill(payload)
    b84 = _cell_xml(xlsx, "CAM", "B84")
    assert "<v>12500</v>" in b84 and "<f" not in b84, b84
    assert "Renewal note" in _cell_xml(xlsx, "CAM", "C3")
    assert "CAM!B84" not in rep.get("formula_cells", []), rep.get("formula_cells")
    # Without the overwrite list the template's formula stays (the old behaviour).
    xlsx2, rep2 = _fill({**payload, "overwrite": {}})
    assert "<f" in _cell_xml(xlsx2, "CAM", "B84")
    assert "CAM!B84" in rep2.get("formula_cells", [])


def test_the_variance_cells_point_at_the_group_total_rows_24nov():
    # UAT call 24 Nov (Rowan, Pradeep): with borrower, co-borrower and group total rows, the CTO
    # Sales Variance (I152) and CTO VAT Variance (I151) take the group total. The page names an
    # added row as {{r1:row}}; on the June template the server moves it with the rows added.
    fh = {str(r): {"A": "x%d" % r} for r in range(92, 104)}
    fh["101"] = {"A": "FYE'25 (Last year)", "B": 188287}
    vt = {str(r): {"D": "y"} for r in range(162, 177)}
    vt["176"] = {"D": "Last 2 Quarter Sales - all entities", "F": 48973242.8}
    payload = {"caseId": "LA-0000001", "_noCalc": True, "values": {"LA": {"A59": "Nova Trading LLC"}},
               "overflow": [{"sheet": "LA", "r1": 91, "below": True, "rows": fh},
                            {"sheet": "LA", "r1": 161, "below": True, "plain": True, "rows": vt}],
               "formulas": {"LA": {"I152": "=((B126/6)*12-B{{91:101}})/B{{91:101}}",
                                   "I151": '=IFERROR((F{{161:176}}/1000)/(B126)-1,"")'}}}
    xlsx, rep = _fill(payload)
    # 12 rows go in under 91, so I151/I152 are I163/I164, B126 is B138 and the group's FYE'25 is
    # row 101; the VAT rows go in under June's 152 (now 164), the 2-quarter total at 164 + 15.
    i152, i151 = _cell_xml(xlsx, "LA", "I164"), _cell_xml(xlsx, "LA", "I163")
    assert "<f>((B138/6)*12-B101)/B101</f>" in i152, i152
    assert "<f>IFERROR((F179/1000)/(B138)-1,&quot;&quot;)</f>" in i151 or 'IFERROR((F179/1000)/(B138)-1,"")' in i151, i151
    assert "Last 2 Quarter Sales - all entities" in _cell_xml(xlsx, "LA", "D179")
    assert "188287" in _cell_xml(xlsx, "LA", "B101")


def test_screening_remarks_bold_each_party_name_24nov():
    # UAT call 24 Nov: one line per party, the party's name in bold, the comment in normal font.
    # Rich text runs in the cell's own font; the heading line stays plain. June: C237 -> C256.
    text = "NOVA FZE; Role: borrower; AECB score: 700\nSAM LEE; Role: guarantor\nno party here"
    xlsx, _ = _fill({"caseId": "LA-0000001", "_noCalc": True, "values": {"LA": {"A59": "Nova FZE", "C237": text}},
                     "boldLead": {"LA": ["C237"]}})
    c = _cell_xml(xlsx, "LA", L.translate_la_addr("C237", "Jun_2026"))
    runs = re.findall(r"<r><rPr>(.*?)</rPr><t[^>]*>(.*?)</t></r>", c, re.S)
    assert [(("<b/>" in p), t) for p, t in runs] == [
        (True, "NOVA FZE"), (False, "; Role: borrower; AECB score: 700\n"),
        (True, "SAM LEE"), (False, "; Role: guarantor\n"), (False, "no party here")], runs
    assert all("<sz " in p for p, _ in runs), "each run keeps the cell's font size"


if __name__ == "__main__":
    test_screening_remarks_bold_each_party_name_24nov()
    test_the_variance_cells_point_at_the_group_total_rows_24nov()
    test_a_cell_typed_on_a_bank_sheet_replaces_its_formula_24nov()
    for k, fn in list(globals().items()):
        if k.startswith("test_"):
            fn()
    print("test_uat_coborrower_rows_23nov: ok")


def test_a_total_typed_over_on_the_la_replaces_its_formula_24nov():
    # UAT 24 Nov: every cell of every sheet editable, the LA's total rows too. Group Exposure's
    # B44 is =SUM(B34:B43); Structure Proposed's total (D294 on screen) is the June D284
    # =SUMIF(...). A total typed over is written as typed, at its June address.
    payload = {"caseId": "LA-0000001", "_noCalc": True,
               "values": {"LA": {"A59": "Nova Trading LLC", "B44": "4,321", "D294": "999"}},
               "overwrite": {"LA": ["B44", "D294"]}}
    xlsx, rep = _fill(payload)
    b44 = _cell_xml(xlsx, "LA", "B44")
    assert "<v>4321</v>" in b44 and "<f" not in b44, b44
    d284 = _cell_xml(xlsx, "LA", "D284")
    assert "<v>999</v>" in d284 and "<f" not in d284, d284
    # Not typed over: the template's own total stays.
    xlsx2, _ = _fill({**payload, "values": {"LA": {"A59": "Nova Trading LLC"}}, "overwrite": {}})
    assert "<f>SUM(B34:B43)</f>" in _cell_xml(xlsx2, "LA", "B44")
