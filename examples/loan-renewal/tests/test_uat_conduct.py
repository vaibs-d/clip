"""UAT 27 Oct, theme 5 (banking conduct): the save-time window fix and the 6-month
rows composed from a 12-month SAS's M-O-M sheet (Lalitha 11). The agent.py helpers
are lifted out by name, as in test_uat_batch1.py.
"""
import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _agent_funcs(*names):
    tree = ast.parse((ROOT / "src" / "agent.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    ns = {"re": re}
    src = ROOT / "src" / "agent.py"
    for n in tree.body:   # _PERIOD_DATE_RE / _MONTHS_ABBR are module constants
        if isinstance(n, ast.Assign) and any(getattr(t, "id", "") in ("_PERIOD_DATE_RE", "_MONTHS_ABBR")
                                             for t in n.targets):
            keep.insert(0, n)
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(src), "exec"), ns)
    return ns


F = _agent_funcs("_period_ym", "_num_or_none", "_month_days", "_is_month_end",
                 "_fix_conduct_months", "_fill_conduct_6m_from_mom")


def test_opening_balance_date_is_not_a_seventh_month():
    d = {"conduct_by_bank": [{"bank_name": "AAIB", "months_covered": 6,
                              "period_from": "2026-02-28", "period_to": "2026-08-31"},
                             {"bank_name": "NBF", "months_covered": 6,
                              "period_from": "31/03/2026", "period_to": "30/09/2026"},
                             {"bank_name": "RAK", "months_covered": 11,
                              "period_from": "2025-10-07", "period_to": "2026-09-30"}]}
    F["_fix_conduct_months"](d)
    assert [r["months_covered"] for r in d["conduct_by_bank"]] == [6, 6, 12]
    assert F["_is_month_end"]("29-Feb-2028") and not F["_is_month_end"]("Feb-26")


def _mom(label, start_ym, n, cto, ab):
    y, m = start_ym
    out = []
    for i in range(n):
        yy, mm = divmod(y * 12 + m - 1 + i, 12)
        out.append({"account": label, "month": f"{['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][mm]} {yy}",
                    "credit_turnover_aed": cto, "average_balance_aed": ab,
                    "inward_returns_count": 0, "inward_returns_amount_aed": 0})
    return out


def test_six_month_rows_come_from_the_mom_sheet_per_account():
    d = {"conduct_by_bank": [
            {"bank_name": "Borrower RAKBANK, AED", "months_covered": 12,
             "period_from": "2025-07-01", "period_to": "2026-06-30", "credit_turnover_aed": 999},
            {"bank_name": "Borrower RAKBANK, USD", "months_covered": 12,
             "period_from": "2025-07-01", "period_to": "2026-06-30"}],
         "monthly_by_account": _mom("Borrower RAKBANK, AED", (2025, 7), 12, 100, 10)
                               + _mom("Borrower RAKBANK, USD", (2025, 7), 4, 5, 1)}
    # the last six of the AED account's months carry different figures
    for i, r in enumerate(d["monthly_by_account"][6:12]):
        r["credit_turnover_aed"] = 1000 + i
        r["average_balance_aed"] = 60 + i
    F["_fill_conduct_6m_from_mom"](d)
    six = [r for r in d["conduct_by_bank"] if r["months_covered"] == 6]
    assert len(six) == 1          # the USD account prints only 4 months: no row
    r = six[0]
    assert r["bank_name"] == "Borrower RAKBANK, AED"
    assert (r["period_from"], r["period_to"]) == ("2026-01-01", "2026-06-30")
    assert r["credit_turnover_aed"] == sum(1000 + i for i in range(6))
    assert r["average_balance_aed"] == sum(60 + i for i in range(6)) / 6
    assert r["inward_returns_count"] == 0 and "M-O-M" in r["_mom_basis"]
    F["_fix_conduct_months"](d)   # the save path runs both; the window stays 6
    assert r["months_covered"] == 6


def test_a_printed_six_month_row_is_never_overridden():
    d = {"conduct_by_bank": [{"bank_name": "RAK", "months_covered": 12, "period_to": "2026-06-30"},
                             {"bank_name": "RAK", "months_covered": 6}],
         "monthly_by_account": _mom("RAK", (2025, 7), 12, 1, 1)}
    F["_fill_conduct_6m_from_mom"](d)
    assert len(d["conduct_by_bank"]) == 2


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
    print("ok test_uat_conduct")
