"""UAT theme 6 (bug tracker, 26-27 Oct 2026): carry-overs from the prior-year LA.

agent.py helpers are lifted out by name, as in test_doc_names.py, so the rya runtime
need not be installed. Run: python3 -I tests/test_uat_theme6.py
"""
import ast
import pathlib
import re
import sys
import types
from datetime import datetime, timedelta, timezone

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


A = _agent("_pla_txt", "_pla_num", "_pla_date", "_pla_day", "_is_current_cycle_la",
           "_fix_la_prior_cbrb", "_PRIOR_LA_SHEETS", "read_prior_la_workbook", "_xl_open",
           "_XlCell", "_XlSheet", "_XlBook", "_xl_col_letter")


def _schema(name):
    tree = ast.parse(SRC)
    for n in tree.body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == name:
            return ast.get_source_segment(SRC, n)
    raise AssertionError(name)


# ---- Pradeep 17: CBRB as per PY LA is the prior LA's own CBRB figures -----------

def test_cbrb_prior_summary_is_joined_from_the_rows_own_figures():
    d = {"cbrb_prior": [{"entity_name": "A LLC", "funded_limit": "6,052",
                         "funded_outstanding": "5,968", "number_of_banks": "3",
                         "classification": "Normal", "summary": "2- 3.2MIO"}]}
    A["_fix_la_prior_cbrb"](d)
    r = d["cbrb_prior"][0]
    assert r["summary"] == "FL :6,052 / FO :5,968 / Banks :3 / Normal", r
    assert "_summary_basis" in r


def test_cbrb_prior_non_funded_only_when_printed():
    d = {"cbrb_prior": [{"funded_limit": "100", "funded_outstanding": "-",
                         "non_funded_limit": "40", "non_funded_outstanding": "10",
                         "number_of_banks": 1},
                        {"funded_limit": "100", "non_funded_limit": "0", "non_funded_outstanding": "Nil"}]}
    A["_fix_la_prior_cbrb"](d)
    assert d["cbrb_prior"][0]["summary"] == "FL :100 / FO :- / NFL :40 / NFO :10 / Banks :1"
    assert d["cbrb_prior"][1]["summary"] == "FL :100 / FO :-"


def test_cbrb_prior_text_row_keeps_its_verbatim_summary():
    d = {"cbrb_prior": [{"entity_name": "B", "summary": "FL :2,200 / FO :- / Banks :2 / Normal"}]}
    A["_fix_la_prior_cbrb"](d)
    assert d["cbrb_prior"][0]["summary"] == "FL :2,200 / FO :- / Banks :2 / Normal"
    assert "_summary_basis" not in d["cbrb_prior"][0]


def test_cbrb_prompt_excludes_the_py_column():
    p = _schema("EXTRACTION_PROMPTS")
    assert "'CBRB as per PY LA', is " in p and "never return it" in p


# ---- Nuwan 3e: an LA expiring now is the approval being renewed -----------------

def test_la_expiring_this_quarter_is_not_this_cycles_la():
    yr = datetime.now(timezone.utc).year
    soon = (datetime.now(timezone.utc) + timedelta(days=20)).strftime("%d-%b-%y")
    later = (datetime.now(timezone.utc) + timedelta(days=330)).strftime("%d-%b-%y")
    cur = A["_is_current_cycle_la"]
    assert cur({"la_reference_no": f"ER/SME/{yr}/735", "current_expiry_date": soon}) is False
    assert cur({"la_reference_no": f"PM/JULY/{yr}/0916", "current_expiry_date": later}) is True
    assert cur({"la_reference_no": f"ER/SME/{yr}/735"}) is True
    assert cur({"la_reference_no": f"ER/SME/{yr - 1}/523", "current_expiry_date": later}) is False


def test_prior_la_dates_read_as_printed():
    day = A["_pla_day"]
    assert str(day("30-Sep-26")) == "2026-09-30"
    assert str(day("9/30/26")) == "2026-09-30"          # month-first only when day-first is impossible
    assert str(day("03/04/2026")) == "2026-04-03"
    assert str(day("2026-09-30")) == "2026-09-30"
    assert day("150 days") is None


# ---- the workbook reader: no Sales row, no FINANCIAL HIGHLIGHTS block ------------

def test_reader_survives_a_workbook_without_financial_highlights():
    cells = {(1, 1): "LA Ref No.", (2, 1): "ER/SME/2025/100",
             (10, 1): "FACILITY SNAPSHOT:", (11, 2): "Proposed Security", (12, 2): 600000}
    book = A["_XlBook"]([A["_XlSheet"]("LA", cells)])
    fake = types.ModuleType("openpyxl")
    fake.load_workbook = lambda *a, **k: book
    utils = types.ModuleType("openpyxl.utils")
    utils.get_column_letter = A["_xl_col_letter"]
    fake.utils = utils
    sys.modules.update({"openpyxl": fake, "openpyxl.utils": utils})
    try:
        out = A["read_prior_la_workbook"](b"PK")
    finally:
        del sys.modules["openpyxl"], sys.modules["openpyxl.utils"]
    assert out["la_reference_no"] == "ER/SME/2025/100"
    assert out["approved_security_aed"] == 600000
    assert "financial_highlights" not in out and "financial_projections" not in out


# ---- schema and template map -----------------------------------------------------

def test_la_prior_schema_carries_keyman_sections_and_snapshot_columns():
    s = _schema("EXTRACTION_SCHEMAS")
    for k in ('"keyman"', '"section"', '"snapshot_approved_security_aed"',
              '"snapshot_pricing_current"', '"funded_limit"'):
        assert k in s, k


def test_pricing_current_and_keyman_read_the_prior_la():
    src = (ROOT / "src" / "sme_la.py").read_text(encoding="utf-8")
    assert re.search(r'_f\("I25", "Pricing Current", "text", "extract", "la_prior"', src)
    for col in ("C", "G", "I"):
        assert re.search(r'_col\("%s", "[^"]+", "\w+", "extract", "la_prior"\)' % col,
                         src[src.index('_table("keyman"'):src.index('_table("guarantors"')]), col


if __name__ == "__main__":
    for k, fn in list(globals().items()):
        if k.startswith("test_"):
            fn()
            print("ok", k)
