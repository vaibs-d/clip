"""UAT 20 Nov: an SAS account sheet's return lists, counted as the analyst marked them.
An outward return marked 'To be considered: No' is not counted; the inward list counts
every dated row; the list ends at 'Total Count'."""
import ast, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = open(os.path.join(HERE, "..", "src", "agent.py"), encoding="utf8").read()
NS = {"re": re}
for n in ast.parse(SRC).body:
    name = getattr(n, "name", None) or (n.targets[0].id if isinstance(n, ast.Assign)
                                         and isinstance(n.targets[0], ast.Name) else None)
    if name in {"_pla_txt", "_pla_num", "_sas_returns", "_custom_known_type", "_is_custom_doc_type", "_CUSTOM_DOC_PREFIX"}:
        exec(compile(ast.Module([n], []), "agent", "exec"), NS)


def _grid(rows):
    return {(r, c): v for r, cols in rows.items() for c, v in cols.items()}


def test_returns_marked_no_are_not_counted():
    g = _grid({
        58: {1: "Inward Cheque Return"},
        59: {1: "Date (DD/MM/YY)", 3: "Amount"},
        60: {1: "2026-03-01", 3: 1000},
        61: {3: "Total Count", 4: 1},
        166: {1: "Outward Cheque Return"},
        167: {1: "Date (DD/MM/YY)", 3: "Amount", 6: "To be considered"},
        168: {1: "2026-06-24", 3: 3603, 6: "No"},
        169: {1: "2026-06-30", 3: 3273, 6: "No"},
        170: {1: "2026-07-02", 3: 5000, 6: "Yes"},
        172: {3: "Total Count", 4: 1},
    })
    out = NS["_sas_returns"](g)
    assert out["inward_returns_count"] == 1 and out["inward_returns_listed_amount"] == 1000
    assert out["outward_returns_count"] == 1 and out["outward_returns_listed_amount"] == 5000


def test_reason_and_cleared_columns_23nov():
    # UAT 23 Nov rows 259 / 271 / 272: a technical return is left out; a 'Cleared On' date
    # makes a counted return re-presented.
    g = _grid({
        10: {1: "Inward Cheque Return"},
        11: {1: "Date", 3: "Amount", 4: "Reason"},
        12: {1: "2026-03-01", 3: 1000, 4: "Insufficient Funds"},
        13: {1: "2026-03-05", 3: 700, 4: "Signature Mismatch"},
        14: {3: "Total Count", 4: 2},
        20: {1: "Outward Cheque Return"},
        21: {1: "Date", 3: "Amount", 4: "Reason", 5: "Cleared On"},
        22: {1: "2026-06-01", 3: 5000, 4: "Insufficient Funds", 5: "2026-06-04"},
        23: {1: "2026-06-02", 3: 2000, 4: "Account Closed"},
        24: {1: "2026-06-03", 3: 900, 4: "Stale Cheque", 5: "2026-06-05"},
        25: {3: "Total Count", 4: 3},
    })
    out = NS["_sas_returns"](g)
    assert out["inward_returns_count"] == 1 and out["inward_returns_listed_amount"] == 1000
    assert out["outward_returns_count"] == 2 and out["outward_returns_listed_amount"] == 7000
    assert out["outward_returns_represented_count"] == 1 and out["outward_returns_represented_amount"] == 5000



def test_represented_rows_marked_no_still_count_23nov():
    # Live check 23 Nov: the analyst marks re-presented returns 'To be considered: No'. With a
    # reason and a 'Cleared On' column, they are returns all the same and the re-presented ones.
    g = _grid({
        20: {1: "Outward Cheque Return"},
        21: {1: "Date", 3: "Amount", 4: "Cleared On", 5: "Reasons for Return", 6: "To be considered"},
        22: {1: "2026-02-01", 3: 1000, 4: "2026-02-10", 5: "Insufficient Funds", 6: "No"},
        23: {1: "2026-03-01", 3: 400, 5: "Insufficient Funds", 6: "Yes"},
        24: {1: "2026-04-01", 3: 600, 4: "2026-04-03", 5: "Closed Account", 6: "No"},
        25: {1: "2026-05-01", 3: 50, 5: "Technical Reasons", 6: "No"},
        26: {3: "Total Count", 4: 4},
    })
    out = NS["_sas_returns"](g)
    assert out["outward_returns_count"] == 3 and out["outward_returns_listed_amount"] == 2000
    assert out["outward_returns_represented_count"] == 2 and out["outward_returns_represented_amount"] == 1600

def test_only_technical_returns_are_left_out_24nov():
    # UAT call 24 Nov, Pradeep: "in both the cases, ignore the technical reasons and other thing
    # else you should be counted" - the SAS dropdown's four reasons, and a blank one.
    g = _grid({
        10: {1: "Inward Cheque Return"},
        11: {1: "Date", 3: "Amount", 4: "Reasons for Return", 5: "Cleared On"},
        12: {1: "2026-03-01", 3: 1000, 4: "Insufficient Funds", 5: "2026-03-09"},
        13: {1: "2026-03-02", 3: 200, 4: "Technical Reasons"},
        14: {1: "2026-03-03", 3: 30, 4: "Closed Account"},
        15: {3: "Total Count", 4: 3},
        20: {1: "Outward Cheque Return"},
        21: {1: "Date", 3: "Amount", 4: "Reasons for Return", 5: "Cleared On"},
        22: {1: "2026-06-01", 3: 5000, 4: "Insufficient Funds"},
        23: {1: "2026-06-02", 3: 2000, 4: "Closed Account", 5: "2026-06-08"},
        24: {1: "2026-06-03", 3: 900, 4: "Cannot be determined"},
        25: {1: "2026-06-04", 3: 80, 4: "Technical Reasons", 5: "2026-06-05"},
        26: {1: "2026-06-05", 3: 7},
        27: {3: "Total Count", 4: 5},
    })
    out = NS["_sas_returns"](g)
    assert (out["inward_returns_count"], out["inward_returns_listed_amount"]) == (2, 1030)
    assert (out["inward_returns_represented_count"], out["inward_returns_represented_amount"]) == (1, 1000)
    assert (out["outward_returns_count"], out["outward_returns_listed_amount"]) == (4, 7907)
    assert (out["outward_returns_represented_count"], out["outward_returns_represented_amount"]) == (1, 2000)


if __name__ == "__main__":
    test_only_technical_returns_are_left_out_24nov()
    test_returns_marked_no_are_not_counted()
    test_reason_and_cleared_columns_23nov()
    test_represented_rows_marked_no_still_count_23nov()
    print("ok test_uat_sas_returns_20nov")
