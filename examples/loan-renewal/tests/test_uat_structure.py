"""UAT theme 3 (bug tracker, 26-27 Oct 2026): the Facility Snapshot's limit /
security / clean mapping, the CROPS fee column and which structure-sheet version
the server reads. The browser side is tests/structure_snapshot.test.js.

la_workbook and sme_la import without the rya runtime; the agent.py helper under
test is lifted out by name, as in test_doc_names.py.
"""
import ast
import io
import pathlib
import re
import sys
import zipfile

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


# ---- the snapshot follows the template's own arithmetic -------------------------

def _snapshot():
    out = {}
    for sec in S.SECTIONS:
        if sec["key"] == "facility_snapshot":
            for c in sec["fields"]:
                out[c["cell"]] = c
    return out


def test_proposed_limit_is_the_templates_formula():
    fs = _snapshot()
    assert fs["E25"]["kind"] == "derive" and fs["E25"]["formula"] == "=F25+G25"
    assert fs["F25"]["kind"] == "extract" and fs["G25"]["kind"] == "extract"


def test_crops_fee_is_not_a_made_up_rate():
    crops = next(s for s in S.SECTIONS if s["key"] == "crops")
    fee = next(c for c in crops["columns"] if c["col"] == "F")
    assert fee["kind"] == "extract"
    assert "1.1%" not in str(fee.get("formula") or "")


def test_security_and_clean_land_and_the_limit_is_left_to_excel():
    tpl = TEMPLATE.read_bytes()
    layout = next(n for n, sp in S.LAYOUTS.items() if not W.Workbook(tpl).check_layout(sp["anchors"]))
    out, rep = W.fill_template(tpl, {"LA": {"E25": 2150000, "F25": 400000, "G25": 1750000}},
                               anchors=S.LAYOUTS[layout]["anchors"], layout=layout)
    z = zipfile.ZipFile(io.BytesIO(out))
    la = z.read("xl/worksheets/sheet1.xml").decode()
    val = lambda a: (re.search(r'<c r="%s"[^>]*>(.*?)</c>' % a, la, re.S) or [None, ""])[1]
    assert "<v>400000</v>" in val("F25") and "<v>1750000</v>" in val("G25")
    assert "<f>F25+G25</f>" in val("E25")             # the template's formula, untouched
    assert "LA!E25" in rep["formula_cells"]


# ---- the server reads the newest structure-sheet version ------------------------

STAMP = _agent_funcs("_file_stamp")["_file_stamp"]


def test_file_stamp_carries_the_time_of_day():
    a = STAMP("Structure_Sheet(2026_10_22_10_30_47)(Structure_Sheet.xlsx).xlsx")
    b = STAMP("Structure_Sheet(2026_10_22_17_50_10)(Structure_Sheet.xlsx).xlsx")
    assert a == "20261022103047" and b == "20261022175010" and b > a
    assert STAMP("no stamp.xlsx") == ""
    assert STAMP("Sheet 2026-10-21.xlsx") < a


def test_latest_upload_wins_orders_by_the_stamp_not_the_part_number():
    src = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")
    block = src[src.index("_LATEST_UPLOAD_WINS = "):src.index("provenance: dict = {}")]
    assert "_file_stamp(fn)" in block


if __name__ == "__main__":
    for k, fn in list(globals().items()):
        if k.startswith("test_"):
            fn()
            print("ok", k)
