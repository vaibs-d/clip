"""UAT 29 Oct (Brightway re-read): an older-format prior LA - the 'SME - PORTFOLIO
MANAGED ACCOUNTS' sheet, no LA sheet - has its snapshot row, own reference,
relation dates and other-bank limits read cell by cell, over the model's answer.
agent.py helpers are lifted out by name, as in test_brightway_r2.py.
Run: python3 -I tests/test_portfolio_la.py
"""
import ast
import pathlib
import re
import sys
import types
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")


def _agent(*names):
    tree = ast.parse(SRC)
    keep = [n for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names]
    ns = {"re": re, "datetime": datetime, "timezone": timezone}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns


A = _agent("_pla_txt", "_pla_num", "_pla_date", "read_portfolio_la", "_xl_open",
           "_XlCell", "_XlSheet", "_XlBook", "_xl_col_letter")

CELLS = {
    (1, 1): "Date:", (1, 3): "18/07/2025", (1, 4): "SME - PORTFOLIO MANAGED ACCOUNTS AUTOMATION",
    (1, 10): "Ref No. ", (1, 11): "PM/JUL/2025/100",
    (5, 1): "Sr #", (5, 2): "CIF #", (5, 6): "Total Limits\nIn AED",
    (5, 7): "Cash Securities\nIn AED", (5, 8): "Approved Clean Exposure",
    (5, 9): "Limit Expiry Date", (5, 10): "Total Proposed Limits\nIn AED",
    (5, 11): "Proposed Cash Securities\nIn AED", (5, 12): "Proposed Clean Exposure",
    (5, 13): "Proposed Limit Expiry Date",
    (7, 1): 1, (7, 2): "1234567", (7, 6): 3500000, (7, 7): 600000, (7, 8): 2900000,
    (7, 9): datetime(2025, 5, 31), (7, 10): 2500000, (7, 11): 400000, (7, 12): 2100000,
    (7, 13): datetime(2026, 7, 31),
    (8, 1): 2, (8, 2): "7654321", (8, 10): 900000, (8, 11): 0,
    (50, 1): "Customer Name", (50, 13): "Date of \nest.",
    (50, 15): "Banking \nRelation \nsince", (50, 16): "Borrowing \nRelation \nsince",
    (51, 1): "Borrower LLC", (51, 10): "1234567", (51, 13): datetime(2011, 11, 1),
    (51, 15): " 22-Mar-22", (51, 16): " 22-Mar-22",
    (110, 1): "Other Bank Borrowings",
    (111, 1): "Facilities", (111, 10): "Limit as per PY LA",
    (112, 1): "Bank Name", (112, 5): "Aggregate Limits", (112, 6): "Clean",
    (112, 7): "Security", (112, 10): "Total", (112, 11): "Clean",
    (113, 1): "Other Bank ", (113, 5): 4500, (113, 6): 4500, (113, 10): 4000, (113, 11): 4000,
    (114, 1): "Other Bank ", (114, 5): 70, (114, 6): 70, (114, 10): 70, (114, 11): 70,
    (123, 1): "Total", (123, 5): 4570, (123, 10): 4070,
}


def _read(cells, cif, sheet="Portfolio"):
    book = A["_XlBook"]([A["_XlSheet"](sheet, cells)])
    fake = types.ModuleType("openpyxl")
    fake.load_workbook = lambda *a, **k: book
    utils = types.ModuleType("openpyxl.utils")
    utils.get_column_letter = A["_xl_col_letter"]
    fake.utils = utils
    sys.modules.update({"openpyxl": fake, "openpyxl.utils": utils})
    try:
        return A["read_portfolio_la"](b"PK", cif)
    finally:
        del sys.modules["openpyxl"], sys.modules["openpyxl.utils"]


def test_snapshot_takes_the_proposed_columns_as_last_years_approval():
    out = _read(CELLS, "1234567")
    assert out["approved_security_aed"] == 400000
    assert out["approved_clean_exposure_aed"] == 2100000
    assert out["approved_total_aed"] == 2500000
    assert out["current_expiry_date"] == "2026-07-31"
    assert out["_evidence"]["approved_security_aed"] == "Portfolio!K7"


def test_approved_columns_are_kept_apart_as_the_snapshot():
    out = _read(CELLS, "1234567")
    assert out["snapshot_approved_security_aed"] == 600000
    assert out["snapshot_approved_clean_exposure_aed"] == 2900000
    assert out["snapshot_current_expiry_date"] == "2025-05-31"


def test_own_reference_and_relation_dates():
    out = _read(CELLS, "1234567")
    assert out["la_reference_no"] == "PM/JUL/2025/100"
    # The Banking Relation column, not the Date of est. beside it.
    assert out["banking_relation_since"] == "22-Mar-22"
    assert out["borrowing_relation_since"] == "22-Mar-22"


def test_other_bank_limits_are_that_las_own_not_the_py_columns():
    out = _read(CELLS, "1234567")
    assert out["other_bank_facilities"] == [
        {"bank_name": "Other Bank", "total_aed": 4570000, "clean_aed": 4570000}]


def test_the_row_is_the_cases_cif():
    out = _read(CELLS, "7654321")
    assert out["approved_total_aed"] == 900000 and out["approved_security_aed"] == 0
    assert "banking_relation_since" not in out


def test_no_row_for_the_cif_or_no_portfolio_sheet_reads_nothing():
    assert _read(CELLS, "999") is None
    assert _read(CELLS, "1234567", sheet="LA") is None


def test_reader_does_not_need_openpyxl():
    # The runtime image has no openpyxl (a re-read on release 54 left the model's
    # answer in place): the workbook is opened through _xl_open, whose own .xlsx
    # reader stands in.
    i = SRC.index("def read_portfolio_la(")
    body = SRC[i:SRC.index("\ndef ", i + 10)]
    assert "_xl_open(blob)" in body and "import openpyxl" not in body


def test_overlay_is_wired_into_the_unit_save():
    i = SRC.index("read_portfolio_la(raw[\"bytes\"], p.get(\"cif\"))")
    assert '"Portfolio" in (p.get("sheets") or [])' in SRC[i - 300:i]
    assert SRC.index('note = "; ".join(n for n in (scan_note, gate_note) if n)') > i


if __name__ == "__main__":
    for k, fn in list(globals().items()):
        if k.startswith("test_"):
            fn()
            print("ok", k)
