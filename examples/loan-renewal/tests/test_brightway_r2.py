"""UAT 29 Oct (Brightway / Bluedot): prior-LA carry-overs - the PY conduct Totals and
the existing-covenant prompt. agent.py helpers are lifted out by name so the rya
runtime need not be installed. Run: python3 -I tests/test_brightway_r2.py
"""
import ast
import pathlib
import re
import sys
import types
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import sme_la as S  # noqa: E402

SRC = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")


def _agent(*names):
    tree = ast.parse(SRC)
    keep = [n for n in tree.body
            if (isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names)
            or (isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                and n.targets[0].id in names)]
    ns = {"re": re, "datetime": datetime, "timezone": timezone}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns


A = _agent("_pla_txt", "_pla_num", "_pla_date", "_PRIOR_LA_SHEETS", "read_prior_la_workbook", "_xl_open",
           "_XlCell", "_XlSheet", "_XlBook", "_xl_col_letter")


def _segment(name):
    tree = ast.parse(SRC)
    for n in tree.body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == name:
            return ast.get_source_segment(SRC, n)
    raise AssertionError(name)


def _read(cells):
    book = A["_XlBook"]([A["_XlSheet"]("LA", cells)])
    fake = types.ModuleType("openpyxl")
    fake.load_workbook = lambda *a, **k: book
    utils = types.ModuleType("openpyxl.utils")
    utils.get_column_letter = A["_xl_col_letter"]
    fake.utils = utils
    sys.modules.update({"openpyxl": fake, "openpyxl.utils": utils})
    try:
        return A["read_prior_la_workbook"](b"PK")
    finally:
        del sys.modules["openpyxl"], sys.modules["openpyxl.utils"]


# ---- 5: the prior LA's own conduct Totals, read off its LA sheet ------------------

def test_reader_takes_both_conduct_totals_in_dirhams():
    cells = {(1, 1): "LA Ref No.", (2, 1): "ER/SME/2025/100",
             (95, 1): "BANKING CONDUCT 12 Months Performance [AED in '000]",
             (96, 1): "Bank Name", (96, 2): "CTO ", (96, 3): "Avg Balance ",
             (97, 1): "RAK AED", (97, 2): 5401, (97, 3): 117,
             (107, 1): "Total", (107, 2): 5929, (107, 3): 157,
             (109, 1): "BANKING CONDUCT 06 Months Performance [AED in '000]",
             (110, 1): "Bank Name", (110, 2): "CTO ", (110, 3): "Avg Balance ",
             (126, 1): "Total", (126, 2): 3010, (126, 3): 0}
    out = _read(cells)
    assert out["conduct_12m_cto_aed"] == 5929000
    assert out["conduct_12m_avg_balance_aed"] == 157000
    assert out["conduct_6m_cto_aed"] == 3010000
    # An empty block sums to 0 - no figure, so nothing is carried.
    assert "conduct_6m_avg_balance_aed" not in out
    assert out["_evidence"]["conduct_12m_cto_aed"] == "LA!B107"


def test_la_prior_schema_and_prompt_ask_for_the_conduct_totals():
    s, p = _segment("EXTRACTION_SCHEMAS"), _segment("EXTRACTION_PROMPTS")
    for k in ("conduct_12m_cto_aed", "conduct_12m_avg_balance_aed",
              "conduct_6m_cto_aed", "conduct_6m_avg_balance_aed"):
        assert '"%s"' % k in s and "`%s`" % k in p, k


def test_py_figures_row_is_the_spacer_row_outside_the_12m_sum():
    sec = next(x for x in S.SECTIONS if x["key"] == "py_conduct")
    cells = {f["cell"]: f for f in sec["fields"]}
    assert set(cells) == {"A108", "B108", "C108"}
    assert all(f["source"] == "la_prior" for f in cells.values())
    tot = next(x for x in S.SECTIONS if x["key"] == "la_conduct_totals")
    b107 = next(f for f in tot["fields"] if f["cell"] == "B107")
    assert b107["formula"] == "=SUM(LA!B97:B106)"
    # Row 127 stays the bank's own comment row; nothing new is seated on it.
    taken = [f["cell"] for x in S.SECTIONS if x["shape"] == "fields" for f in x["fields"]
             if re.fullmatch(r"[A-L]127", f["cell"])]
    assert taken == ["A127"], taken


# ---- 7a: a filled-in routing covenant is not a placeholder ------------------------

def test_covenant_prompt_keeps_a_filled_routing_covenant():
    p = _segment("EXTRACTION_PROMPTS")
    i = p.index('"la_prior":')
    seg = p[i:i + 9000]
    assert "To route minimum 35%" in seg and "return it" in seg
    assert "______" in seg   # the blank placeholder is still excluded


if __name__ == "__main__":
    for k, fn in list(globals().items()):
        if k.startswith("test_"):
            fn()
            print("ok", k)
