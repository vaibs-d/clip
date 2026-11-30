"""Account Performance Summary (revised instructions, 30 Oct): the Perfios and SAS
workbooks are read cell by cell for the summary - Perfios' per-account Analysis
blocks and Interaccount Credits sheet, the SAS Summary, M-O-M and account sheets.
Synthetic cells in the layouts of the real packs (Brightway, Silver Bay, Panavex).
agent.py helpers are lifted out by name, as in test_portfolio_la.py.
Run: python3 -I tests/test_account_performance.py
"""
import ast
import pathlib
import re
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")


def _agent(*names):
    tree = ast.parse(SRC)
    keep = [n for n in tree.body
            if (isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names)
            or (isinstance(n, ast.Assign) and any(getattr(t, "id", None) in names for t in n.targets))]
    ns = {"re": re, "datetime": datetime, "timezone": timezone}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns


A = _agent("_pla_txt", "_pla_num", "_pla_date", "_XlCell", "_XlSheet", "_XlBook", "_ap_month", "_ap_book",
           "_ap_grid", "_AP_PERFIOS_ROWS", "_ap_acct_key", "_ap_perfios", "_ap_sas", "_sas_returns",
           "read_account_performance")


def _read(sheets, name="pack.xlsx"):
    book = A["_XlBook"]([A["_XlSheet"](n, c) for n, c in sheets.items()])
    A["_ap_book"] = lambda blob: book       # the cells, not a real file
    return A["read_account_performance"](b"PK", name)


def _perfios_block(top, holder, bank, acct, rows):
    c = {(top, 2): "Name of the Account Holder", (top, 3): holder, (top + 5, 2): "Name of the Bank",
         (top + 5, 3): bank, (top + 6, 2): "Account Number", (top + 6, 3): acct,
         (top + 8, 2): "Currency", (top + 8, 3): "AED", (top + 18, 1): "Monthwise Details"}
    for i, m in enumerate([datetime(2026, 7, 1), datetime(2026, 8, 1)]):
        c[(top + 19, 3 + i)] = m
    c[(top + 19, 5)] = "TOTAL"
    for j, (label, vals) in enumerate(rows):
        c[(top + 20 + j, 2)] = label
        for i, v in enumerate(vals):
            c[(top + 20 + j, 3 + i)] = v
        c[(top + 20 + j, 5)] = 0          # Perfios' TOTAL column is an uncomputed formula
    return c


PERFIOS = {"Index Page": {(1, 1): "Index"}, "Analysis": {
    **_perfios_block(2, "BRIGHTWAY", "Arab Bank, UAE", "AE070331234567890123456", [
        ("Total Amount of Credit Transactions (as per statement)", [1000, 2000]),
        ("Average EOD Balance without OD", ["NA", 300]),
        ("Total No. of Inward Cheque Bounces", [0, 1]),
        ("Related party credits (with 100% Fuzzy match)", [0, 100]),
        ("Related party credits (with <100% Fuzzy match)", [50, 0]),
        ("Net Business credits", [1000, 1900])]),
    **_perfios_block(60, None, "RAKBANK, UAE", "0299626856001", [
        ("Total Amount of Credit Transactions (as per statement)", [500, 600]),
        ("Related party credits (with <100% Fuzzy match)", [0, 0])]),
}, "Derived Analysis": {(5, 3): 0}, "Interaccount Credits": {
    (2, 3): "Bank", (2, 4): "Account No", (2, 5): "Date", (2, 9): "Credit Amount",
    (3, 4): "AE070331234567890123456", (3, 5): datetime(2026, 8, 3), (3, 9): 40,
    (4, 4): "0299626856001", (4, 5): datetime(2026, 7, 9), (4, 9): 25,
    (5, 4): "AE070331234567890123456", (5, 5): datetime(2026, 7, 2), (5, 9): 50},
    # the 50 on 2 Jul is also Perfios' below-100% related-party credit for account 1
    "Related party Credit<100%Fuzzy1": {(1, 2): "Date", (1, 6): "Credit Amount", (1, 7): "Category",
                                        (2, 2): datetime(2026, 7, 2), (2, 6): 50, (2, 7): "Transfer from Sister Concern"}}


def test_perfios_reads_each_account_block():
    out = _read(PERFIOS)
    assert out["source"] == "perfios" and len(out["accounts"]) == 2
    a, b = out["accounts"]
    assert (a["holder"], a["bank"], a["account_no"]) == ("BRIGHTWAY", "Arab Bank, UAE", "AE070331234567890123456")
    assert b["account_no"] == "0299626856001" and "holder" not in b
    jul, aug = a["months"]
    assert (jul["month"], aug["month"]) == ("2026-07", "2026-08")
    assert jul["gross"] == 1000 and aug["related_100"] == 100 and jul["related_lt100"] == 50
    assert jul["avg_balance"] is None and aug["avg_balance"] == 300    # 'NA' is nothing
    assert aug["net_business_credits"] == 1900


def test_interaccount_credits_by_account_and_month_counted_once():
    a, b = _read(PERFIOS)["accounts"]
    assert [m["interaccount"] for m in a["months"]] == [0.0, 40.0]
    assert a["months"][0]["interaccount_also_related"] == 50.0   # already a related-party credit
    assert [m["interaccount"] for m in b["months"]] == [25.0, 0.0]
    assert a["interaccount_sheet"] and b["interaccount_sheet"]


def _sas(window_cells=6, name_months=None):
    summary = {(2, 1): "Name of the Company", (2, 3): "Brightway", (5, 1): "Turnover",
               (7, 1): "Name of the Bank", (7, 3): "AED",
               (8, 1): "RAK AED CMG", (8, 3): 2286240.28, (8, 6): "RAK AED CMG", (8, 7): 0,
               (9, 1): "ARAB AED CMG", (9, 3): 12601812.45, (9, 6): "ARAB AED CMG", (9, 7): 1,
               (10, 2): 1,                                                    # unused template row
               (19, 1): "Total Turnover", (19, 3): 14888052.73, (19, 7): 1,
               (19, 10): "Whether Breach of policy", (19, 11): "No",
               (21, 1): "Average Balance", (23, 1): "Name of the Bank",
               (24, 1): "RAK AED CMG", (24, 3): 120637.15, (24, 6): "RAK AED CMG", (24, 7): 10000,
               (25, 1): "ARAB AED CMG", (25, 3): 350701.67, (25, 6): "ARAB AED CMG", (25, 7): 0,
               (35, 1): "Total Average Balance", (35, 3): 471338.82, (35, 7): 10000,
               (35, 10): "Whether Breach of policy", (35, 11): 0.00067}
    mom = {(6, 1): "Month", (6, 2): "RAK AED CMG", (6, 3): "ARAB AED CMG", (6, 4): 0, (6, 12): "Turnover - AED",
           (7, 1): 46113.0, (7, 2): 100, (7, 3): 200, (7, 12): 300,     # a legacy .xls month: a serial
           (8, 1): datetime(2025, 3, 1), (8, 2): 0, (8, 3): 0, (8, 12): 0,
           (20, 1): "Total",
           (25, 1): "Month", (25, 2): "RAK AED CMG", (25, 3): "ARAB AED CMG", (25, 12): "Average Balance - AED",
           (26, 1): 46113.0, (26, 2): 10, (26, 3): 20, (26, 12): 30,
           (27, 1): datetime(2025, 3, 1), (27, 2): "#DIV/0!", (27, 12): "#DIV/0!"}

    def acct(bank, no):
        return {(5, 3): "No of months to be analysed", (5, 4): window_cells,
                (7, 1): "Name of the Company        :", (7, 3): "Brightway",
                (8, 1): "Name of the Bank             ", (8, 3): bank,
                (9, 1): "Account No                   ", (9, 3): "`" + no, (10, 1): "Currency", (10, 3): "AED"}
    return {"Summary": summary, "M-O-M": mom, "RAK AED CMG": acct("RAK AED CMG", "0299626856001"),
            "ARAB AED CMG": acct("ARAB AED CMG", "AE070331234567890123456"),
            "Bank3": {(5, 3): "No of months to be analysed", (5, 4): window_cells, (8, 1): "Name of the Bank"}}


def test_sas_summary_accounts_returns_and_breach():
    out = _read(_sas(), "BANK STATEMENT ANALYSIS Format - 06M.xlsx")
    assert out["source"] == "sas" and out["window"] == 6 and out["company"] == "Brightway"
    rak, arab = out["accounts"]
    assert (rak["label"], rak["account_no"], rak["currency"]) == ("RAK AED CMG", "0299626856001", "AED")
    assert rak["turnover"] == 2286240.28 and rak["avg_balance"] == 120637.15
    assert arab["inward_returns"] == 1 and rak["outward_returns_amount"] == 10000
    assert out["total_turnover"] == 14888052.73 and out["total_avg_balance"] == 471338.82
    assert out["policy_breach"] == "No" and out["outward_return_ratio"] == 0.00067
    assert len(out["accounts"]) == 2                 # the blank Bank3 template sheet is not an account


def test_sas_months_and_window():
    out = _read(_sas(), "SAS.xls")
    assert out["window"] == 6                        # from the sheets when the name says nothing
    assert _read(_sas(), "Standard Account Statement_12 MONTHS.xls")["window"] == 12
    assert _read(_sas(), "SAS 12M BASEs.xls")["window"] == 12
    mom = {m["month"]: m for m in out["mom"]}
    assert set(mom) == {"2025-03", "2026-04"}        # serial 46113 is Apr 2026
    assert mom["2026-04"]["by_account"]["ARAB AED CMG"] == {"turnover": 200, "avg_balance": 20}
    assert mom["2026-04"]["total_turnover"] == 300 and mom["2025-03"]["total_avg_balance"] is None


def test_locked_sheet_names_and_other_workbooks():
    sas = _sas()
    sas["Summary (Locked)"] = sas.pop("Summary")
    sas["M-O-M (Locked)"] = sas.pop("M-O-M")
    assert _read(sas, "SAS 12M BASEs.xls")["source"] == "sas"
    assert _read({"StatementReaderReport": {(1, 1): "x"}}) is None
    A["_ap_book"] = lambda blob: None
    assert A["read_account_performance"](b"%PDF", "x.pdf") is None


def test_unit_save_keeps_the_figures_on_the_workbook_unit():
    i = SRC.index('ap = read_account_performance(raw["bytes"], p.get("fileName") or "")')
    head = SRC[i - 500:i]
    assert 'p["docType"] == "bank_statement"' in head and '"Analysis" in sheets' in head
    assert 'not sheets and p["pages"][0] == 1' in head       # a legacy .xls is one unit
    assert 'data["_account_performance"] = ap' in SRC[i:i + 200]
    assert SRC.index('note = "; ".join(n for n in (scan_note, gate_note) if n)') > i


if __name__ == "__main__":
    for k, fn in list(globals().items()):
        if k.startswith("test_"):
            fn()
            print("ok", k)


def test_perfios_inward_returns_for_lack_of_funds_only():
    """Bounced Inward Analysis N, for account N: non-technical cheques, not a charge or a
    returned transfer. LA-9329494's '4 bounces' were four AED 25 charges (UAT 4 Nov, Lalitha)."""
    head = {(1, 2): "Date", (1, 5): "Amount", (1, 6): "Category", (1, 8): "Reason"}
    def row(r, m, amt, cat, why):
        return {(r, 2): m, (r, 5): amt, (r, 6): cat, (r, 8): why}
    sheet = {**head, **row(2, datetime(2026, 8, 3), -5000, "Bounced I/W Cheque", "Non-Technical"),
             **row(3, datetime(2026, 8, 9), -25, "Bounced I/W Cheque Charges", "Non-Technical"),
             **row(4, datetime(2026, 8, 12), -900, "Bounced I/W Cheque", "Technical"),
             **row(5, datetime(2026, 7, 2), 130, "Bounced I/W Payment", "Non-Technical")}
    out = _read({**PERFIOS, "Bounced Inward Analysis1": sheet})
    a = out["accounts"][0]
    assert a["inward_nontech_read"] is True
    aug = next(m for m in a["months"] if "08" in str(m["month"]))
    assert aug["inward_nontech_count"] == 1 and aug["inward_nontech_amount"] == 5000
    assert not next(m for m in a["months"] if "07" in str(m["month"])).get("inward_nontech_count")
    assert out["accounts"][1]["inward_nontech_read"] is True

