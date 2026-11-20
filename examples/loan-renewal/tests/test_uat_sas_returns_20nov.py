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


if __name__ == "__main__":
    test_returns_marked_no_are_not_counted()
    print("ok test_uat_sas_returns_20nov")
