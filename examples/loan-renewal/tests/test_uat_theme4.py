"""UAT theme 4 (co-borrowers and parties, 27 Oct 2026): last year's LA workbook
yields one row per party of its Profile and Industry blocks, so a co-borrower's
relation dates and LOB carry over from ITS row (Nuwan 3g/3h).

openpyxl is not needed: the reader is lifted out of agent.py by name and handed a
stand-in workbook with the template's labels, the way the bank's file lays them out.
"""
import ast
import datetime
import pathlib
import re
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _agent_funcs(*names):
    tree = ast.parse((ROOT / "src" / "agent.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    ns = {"re": re, "_PRIOR_LA_SHEETS": ("LA", "AU Checklist", "LAF", "LA Summary")}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns


class _Cell:
    def __init__(self, r, c, v):
        self.row, self.column, self.value = r, c, v


class _Sheet:
    def __init__(self, title, cells):
        self.title, self.cells = title, cells
        self.max_row = max(r for r, _ in cells)

    def iter_rows(self, min_row=1, max_row=None, max_col=None):
        for r in range(min_row, (max_row or self.max_row) + 1):
            yield [_Cell(r, c, self.cells.get((r, c))) for c in range(1, (max_col or 24) + 1)]


def _fake_openpyxl(sheet):
    mod = types.ModuleType("openpyxl")
    wb = type("WB", (), {"sheetnames": [sheet.title], "__getitem__": lambda self, k: sheet})()
    mod.load_workbook = lambda *a, **k: wb
    utils = types.ModuleType("openpyxl.utils")
    utils.get_column_letter = lambda c: "ABCDEFGHIJKLMNOPQRSTUVWX"[c - 1]
    mod.utils = utils
    sys.modules["openpyxl"] = mod
    sys.modules["openpyxl.utils"] = utils


def _prior_la():
    C = {(2, 1): "LA Ref No.", (3, 1): "ER/SME/2025/100",
         (57, 1): "PROFILE:",
         (58, 1): "Customer Name", (58, 3): "CIF#", (58, 4): "Constitution", (58, 5): "Emirate",
         (58, 8): "Banking Relation since\n(DD-MMM-YY)", (58, 9): "Borrowing/Financing\nRelation since (MMM-YY)",
         (58, 10): "CL rating", (58, 12): "Borrower /\nCo-borrower",
         (59, 1): "ALPHA TRADING LLC", (59, 3): 1111111, (59, 4): "LLC",
         (59, 8): datetime.datetime(2023, 1, 12), (59, 9): "Nov-23", (59, 12): "Borrower",
         (60, 1): "BETA MOTORS FZCO", (60, 3): 2222222, (60, 4): "FZCO",
         (60, 8): datetime.datetime(2023, 11, 27), (60, 9): "Dec-23", (60, 12): "Co-borrower",
         (65, 1): "Customer Name", (65, 3): "Industry", (65, 5): "Sector", (65, 7): "Activity ",
         (65, 9): "Activity in Detail", (65, 12): "Effective LOB since \n(Signatory/Shareholder)",
         (66, 1): "ALPHA TRADING LLC", (66, 3): "TRADE - TRADE", (66, 9): "Used cars", (66, 12): "May-11",
         (67, 1): "BETA MOTORS FZCO", (67, 3): "TRADE - TRADE", (67, 9): "New cars", (67, 12): "Nov-10",
         (85, 1): "FINANCIAL HIGHLIGHTS [AED in '000]", (86, 1): "Period", (86, 2): "Sales",
         (86, 3): "NP Margin % (before Tax)", (87, 1): "FYE'24", (87, 2): 1000, (87, 3): 0.05}
    return _Sheet("LA", C)


def test_prior_la_reader_returns_a_row_per_party():
    _fake_openpyxl(_prior_la())
    ns = _agent_funcs("read_prior_la_workbook", "_pla_txt", "_pla_num", "_pla_date", "_xl_open", "_xl_col_letter")
    out = ns["read_prior_la_workbook"](b"PK")
    rows = out["party_profiles"]
    assert [r["name"] for r in rows] == ["ALPHA TRADING LLC", "BETA MOTORS FZCO"]
    co = rows[1]
    assert co["cif"] == "2222222" and co["role"] == "Co-borrower" and co["constitution"] == "FZCO"
    assert co["banking_relation_since"] == "2023-11-27"
    assert co["borrowing_relation_since"] == "Dec-23"
    # The Industry block's row for the SAME party, joined by position.
    assert co["activity_in_detail"] == "New cars" and co["effective_lob_since"] == "Nov-10"
    assert rows[0]["effective_lob_since"] == "May-11"
    assert out["_evidence"]["party_profiles"] == "LA!A59"


def test_la_prior_schema_and_prompt_ask_for_party_profiles():
    src = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")
    assert '"party_profiles": {"type": "array"' in src
    assert "Return `party_profiles` as an array with ONE OBJECT PER PARTY ROW" in src


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
