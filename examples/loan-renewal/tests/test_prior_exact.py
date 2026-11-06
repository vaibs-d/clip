"""UAT 6 Nov (Tecbuild): the prior LA's facility figures come from the workbook's cells on
the runtime image, which has no openpyxl, and over every part the model read.
agent.py helpers are lifted out by name, as in test_brightway_r2.py.
"""
import ast
import io
import pathlib
import re
import sys
import zipfile
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")
NAMES = {"_pla_txt", "_pla_num", "_pla_date", "_pla_day", "_is_current_cycle_la", "read_prior_la_workbook",
         "_prior_la_from_file", "read_portfolio_la", "_prior_exact_figures", "_overlay_prior_exact",
         "_xl_open", "_xl_read_xlsx", "_XlCell", "_XlSheet", "_XlBook", "_xl_col_letter", "_xl_col_index"}
CONST = {"_PRIOR_LA_SHEETS", "_PRIOR_EXACT_FIELDS"}


def _agent():
    keep = [n for n in ast.parse(SRC).body
            if (isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in NAMES)
            or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) in CONST)]
    ns = {"re": re, "datetime": datetime, "timezone": timezone, "_sibling": lambda name: None}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns


A = _agent()


def _col(n):
    return chr(64 + n)


def _xlsx(cells, sheet="LA"):
    rows = {}
    for (r, c), v in sorted(cells.items()):
        body = f'<c r="{_col(c)}{r}"><v>{v}</v></c>' if isinstance(v, (int, float)) else \
            f'<c r="{_col(c)}{r}" t="inlineStr"><is><t>{v}</t></is></c>'
        rows.setdefault(r, []).append(body)
    data = "".join(f'<row r="{r}">{"".join(cs)}</row>' for r, cs in rows.items())
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
                                      f'<sheet name="{sheet}" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                                 f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{main}"><sheetData>{data}</sheetData></worksheet>')
    return out.getvalue()


PRIOR = {(1, 1): "LA Ref No.", (1, 2): "ER/SME/2025/100",
         (10, 1): "FACILITY SNAPSHOT:",
         (11, 1): "Proposed Limit", (11, 2): "Proposed Security", (11, 3): "Proposed Clean Exp",
         (12, 1): 2000000, (12, 2): 500000, (12, 3): 1500000}


def _without_openpyxl(fn):
    was = sys.modules.get("openpyxl", "absent")
    sys.modules["openpyxl"] = None
    try:
        return fn()
    finally:
        if was == "absent":
            del sys.modules["openpyxl"]
        else:
            sys.modules["openpyxl"] = was


def test_figures_read_on_a_runtime_without_openpyxl():
    ex = _without_openpyxl(lambda: A["_prior_exact_figures"](_xlsx(PRIOR), "PY LA.xlsx", "1"))
    assert ex["sheet"] == "LA"
    assert ex["figures"]["approved_security_aed"] == 500000
    assert ex["figures"]["approved_clean_exposure_aed"] == 1500000
    assert ex["figures"]["approved_total_aed"] == 2000000


def test_a_misread_that_adds_up_is_replaced_on_every_part_that_read_it():
    ex = {"sheet": "LA", "figures": {"approved_security_aed": 500000, "approved_clean_exposure_aed": 1500000}, "evidence": {}}
    misread = {"approved_security_aed": 1000000, "approved_clean_exposure_aed": 1000000, "covenants": "kept"}
    A["_overlay_prior_exact"](misread, ex, ["Notes"])
    assert misread == {"approved_security_aed": 500000, "approved_clean_exposure_aed": 1500000, "covenants": "kept"}


def test_the_part_holding_the_sheet_takes_them_and_other_parts_stay_empty():
    ex = {"sheet": "LA", "figures": {"approved_security_aed": 500000}, "evidence": {"approved_security_aed": "LA!B12"}}
    own, other = {}, {"approved_security_aed": None}
    A["_overlay_prior_exact"](own, ex, ["LA", "ROA"])
    A["_overlay_prior_exact"](other, ex, ["Notes"])
    assert own["approved_security_aed"] == 500000 and own["_evidence"] == {"approved_security_aed": "LA!B12"}
    assert other == {"approved_security_aed": None}


def test_a_workbook_it_cannot_follow_keeps_the_models_read():
    assert A["_prior_exact_figures"](b"not a workbook", "PY LA.xlsx", "1") is None
    assert A["_prior_exact_figures"](_xlsx({(1, 1): "Something else"}, "Sheet1"), "PY LA.xlsx", "1") is None
    assert A["_prior_exact_figures"](b"%PDF", "PY LA.pdf", "1") is None
    data = {"approved_security_aed": 7}
    A["_overlay_prior_exact"](data, None, ["LA"])
    assert data == {"approved_security_aed": 7}


def test_no_cell_reader_needs_openpyxl_directly():
    tree = ast.parse(SRC)
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and n.name in ("read_prior_la_workbook", "read_portfolio_la"):
            assert "openpyxl." not in ast.get_source_segment(SRC, n) and "import openpyxl" not in ast.get_source_segment(SRC, n)
