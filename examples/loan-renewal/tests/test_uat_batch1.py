"""UAT batch 1 (bug tracker, 26-27 Oct 2026): template dropdowns and defaults,
percent display, the receivables total and the VAT sales rule.

la_workbook and sme_la import without the rya runtime; the one agent.py helper
under test is lifted out by name, as in test_doc_names.py.
"""
import ast
import io
import pathlib
import re
import sys
import zipfile
import xml.dom.minidom

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import la_workbook as W  # noqa: E402
import sme_la as S  # noqa: E402

TEMPLATE = ROOT / "data" / "la-template.xlsx"


def _agent_funcs(*names):
    tree = ast.parse((ROOT / "src" / "agent.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    ns = {"re": re}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns


# ---- dropdown vocabularies match the template ---------------------------------

def test_request_type_has_the_templates_eleven():
    assert len(S.LISTS["request_type"]) == 11
    assert S.LISTS["request_type"][-2:] == ["Renewal/Reschedule", "Reschedule"]


def test_product_type_is_the_d5_dropdown():
    assert S.LISTS["product_type"] == ["FIGP", "CREI", "POS", "TWC", "ABF", "TERM LOAN",
                                       "TWC/CREI", "TWC/CREI/ABF", "TWC/ABF", "CREI/ABF"]


def test_header_lists_follow_the_template():
    assert S.LISTS["type_of_la"] == ["Non-Financial LA", "Financial LA", "Restructure"]
    assert S.LISTS["strategy"] == ["New", "Hold", "Grow", "Exit"]
    assert S.LISTS["credit_grade"] == ["R1", "R2", "R3", "R4", "R5", "R6", "S7", "S8", "S9"]


# ---- the filled workbook --------------------------------------------------------

def _fill(values):
    tpl = TEMPLATE.read_bytes()
    layout = next(n for n, sp in S.LAYOUTS.items() if not W.Workbook(tpl).check_layout(sp["anchors"]))
    la = {S.translate_la_addr(a, layout): v for a, v in values.items()}
    out, rep = W.fill_template(
        tpl, {"LA": la},
        blank={"UTP checklist": [f"D{r}" for r in range(8, 35) if r != 20], "LA": ["I13", "E14"]},
        anchors=S.LAYOUTS[layout]["anchors"], layout=layout,
        percent={"LA": [f"E{r}" for r in range(77, 85)]},
        lists={"LA": {"L8": S.LISTS["appraised_by"]}})
    z = zipfile.ZipFile(io.BytesIO(out))
    for n in z.namelist():
        if n.endswith(".xml"):
            xml.dom.minidom.parseString(z.read(n))       # every part stays well-formed
    return z, rep, layout


def _sheet(z, name):
    wb = z.read("xl/workbook.xml").decode()
    rels = {re.search(r'Id="([^"]+)"', r).group(1): re.search(r'Target="([^"]+)"', r).group(1)
            for r in re.findall(r"<Relationship\b[^>]*>", z.read("xl/_rels/workbook.xml.rels").decode())}
    tag = next(x for x in re.findall(r"<sheet\b[^>]*>", wb) if 'name="%s"' % name in x)
    rid = re.search(r'r:id="([^"]+)"', tag).group(1)
    return z.read("xl/" + rels[rid].replace("/xl/", "").lstrip("/")).decode()


def _numfmt(z, sheet_xml, addr):
    st = z.read("xl/styles.xml").decode()
    xfs = re.findall(r"<xf\b[^>]*?(?:/>|>.*?</xf>)",
                     re.search(r'<cellXfs count="\d+">(.*?)</cellXfs>', st, re.S).group(1), re.S)
    m = re.search(r'<c r="%s"([^>]*?)(?:/>|>)' % addr, sheet_xml)
    s = re.search(r's="(\d+)"', m.group(1))
    return re.search(r'numFmtId="(\d+)"', xfs[int(s.group(1))]).group(1)


def _text(sheet_xml, addr):
    m = re.search(r'<c r="%s"[^>]*?(?:/>|>(.*?)</c>)' % addr, sheet_xml, re.S)
    return "".join(re.findall(r"<[tv][^>]*>(.*?)</[tv]>", (m.group(1) or "") if m else ""))


def test_shareholding_below_first_row_shows_as_percent():
    z, _, _ = _fill({"E77": 0.5, "E78": 0.4})
    la = _sheet(z, "LA")
    assert _numfmt(z, la, "E78") == "9" and _numfmt(z, la, "E77") == "9"


def test_breach_and_risk_approval_are_not_defaulted_to_no():
    z, _, _ = _fill({"A77": "x"})
    la = _sheet(z, "LA")
    assert _text(la, "I13") == "" and _text(la, "E14") == ""


def test_an_answered_breach_is_still_written():
    z, _, _ = _fill({"I13": "Yes"})
    assert _text(_sheet(z, "LA"), "I13") == "Yes"


def test_appraised_by_gets_a_dropdown():
    z, rep, _ = _fill({"A77": "x"})
    la = _sheet(z, "LA")
    assert rep["dropdowns"] == ["LA!L8"]
    assert re.search(r'<dataValidation [^>]*sqref="L8"', la)
    assert int(re.search(r'<dataValidations count="(\d+)"', la).group(1)) == len(re.findall(r"<dataValidation ", la))


def test_utp_header_row_is_not_blanked():
    z, _, _ = _fill({"A77": "x"})
    assert "Criteria Met" in _text(_sheet(z, "UTP checklist"), "D20")


def test_receivables_total_lands_on_the_current_receivables_line():
    z, _, layout = _fill({"C167": 1234})
    assert _text(_sheet(z, "LA"), S.translate_la_addr("C167", layout)) == "1234"


# ---- VAT sales = 1a-1g + 4 + 5 -----------------------------------------------------

VAT = _agent_funcs("_num_or_none", "_fix_vat_sales")


def test_vat_sales_is_boxes_1a_to_1g_plus_4_plus_5_not_box_8():
    d = {"quarters": [{"period": "Q1",
                       "standard_rated_lines": [{"box": "1a", "amount_aed": "1,000"},
                                                {"box": "1b", "amount_aed": 2000},
                                                {"box": "1c", "amount_aed": 0}],
                       "zero_rated_supplies_aed": 500, "exempt_supplies_aed": "250",
                       "total_outputs_aed": 99999, "sales_aed": 99999}]}
    VAT["_fix_vat_sales"](d)
    q = d["quarters"][0]
    assert q["standard_rated_sales_aed"] == 3000
    assert q["sales_aed"] == 3750


def test_vat_quarter_without_box_1_lines_gets_no_sales_figure():
    d = {"quarters": [{"period": "Q1", "total_outputs_aed": 5000, "sales_aed": 5000}]}
    VAT["_fix_vat_sales"](d)
    assert "sales_aed" not in d["quarters"][0]


def test_vat_bracketed_negative_is_read_as_negative():
    d = {"quarters": [{"standard_rated_lines": [{"amount_aed": "(100)"}, {"amount_aed": 300}]}]}
    VAT["_fix_vat_sales"](d)
    assert d["quarters"][0]["sales_aed"] == 200


if __name__ == "__main__":
    for k, fn in list(globals().items()):
        if k.startswith("test_"):
            fn()
            print("ok", k)
