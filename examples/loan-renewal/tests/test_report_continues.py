"""A report that stops at the output cap is continued, not cut (UAT 16-17 Nov: all
nine reports ended mid-sentence at ~50k characters and lost their closing sections)."""
import ast, asyncio, os, types

HERE = os.path.dirname(os.path.abspath(__file__))
_tree = ast.parse(open(os.path.join(HERE, "..", "src", "agent.py"), encoding="utf8").read())
import json, re
NS = {"types": types, "json": json, "re": re}
for n in _tree.body:
    if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef)) and n.name in (
            "_respond_whole", "_warn", "aecb_by_party", "render_aecb_by_party", "_aecb_badness", "_aecb_num",
            "_part_subject", "_party_groups", "screening_alerts", "place_screening_alerts") or \
            isinstance(n, ast.Assign) and any(getattr(t, "id", "") in ("_AECB_WORST_ORDER", "_PARTY_SCOPED", "_ROLE_ORDER", "_CLEAR_RE")
                                              for t in n.targets):
        exec(compile(ast.Module([n], []), "agent", "exec"), NS)


class Ctx:
    def __init__(self, replies):
        self.replies, self.calls, self.warned = list(replies), [], []
        self.logs = types.SimpleNamespace(info=lambda m, **k: self.warned.append(m))

        async def respond(**kw):
            self.calls.append(kw)
            text, stop = self.replies.pop(0)
            return types.SimpleNamespace(text=text, model="m", stop_reason=stop)
        self.llm = types.SimpleNamespace(respond=respond)


def test_cut_report_is_continued_from_its_last_whole_line():
    ctx = Ctx([("## A\n| row 1 |\n| row 2 |\n## Scre", "max_tokens"),
               ("## Screening\nNo hits on the borrower.\n", "end_turn")])
    out = asyncio.run(NS["_respond_whole"](ctx, route="compose", system="S", input={"data": 1}))
    assert out.text == "## A\n| row 1 |\n| row 2 |\n## Screening\nNo hits on the borrower.\n"
    assert ctx.calls[1]["input"]["data"] == 1 and ctx.calls[1]["input"]["reportSoFar"].endswith("| row 2 |\n")
    assert "CONTINUATION" in ctx.calls[1]["system"] and ctx.calls[1]["route"] == "compose"


def test_an_echoed_line_is_not_doubled():
    ctx = Ctx([("## A\n| row 2 |\npart", "max_tokens"), ("| row 2 |\n## B\n", "end_turn")])
    out = asyncio.run(NS["_respond_whole"](ctx, route="compose", system="S", input={}))
    assert out.text == "## A\n| row 2 |\n## B\n"


def test_a_whole_report_is_one_call_and_a_stubborn_one_stops_after_two_more():
    ctx = Ctx([("done\n", "end_turn")])
    assert asyncio.run(NS["_respond_whole"](ctx, system="S", input={})).text == "done\n" and len(ctx.calls) == 1
    ctx = Ctx([("a\nb", "max_tokens"), ("c\nd", "max_tokens"), ("e\nf", "max_tokens")])
    out = asyncio.run(NS["_respond_whole"](ctx, system="S", input={}))
    assert len(ctx.calls) == 3 and out.text.startswith("a\nc\ne") and ctx.warned


def test_aecb_summary_is_one_row_per_party_with_its_own_worst_status():
    # Lumora, 17 Nov: the summary said "1 party, 0 adverse, Active Payments".
    ex = {"aecb#part0": {"_party": "borrower", "_fileId": "a", "parties": [{"name": "LUMORA LIGHTING L L C"}],
                         "credit_score": 728, "active_facilities": 48, "worst_delinquency_bucket": "Active Payments"},
          "aecb#part1": {"_party": "borrower", "_fileId": "b", "parties": [{"name": "Lumora Lighting LLC"}],
                         "active_facilities": "0"},
          "aecb#part2": {"_party": "coborrower", "_fileId": "c", "parties": [{"name": "Lavorini"}],
                         "worst_delinquency_bucket": "Suspended", "adverse_indicators": [{"type": "Suspended"}]},
          "aecb#part3": {"_party": "guarantor", "_fileId": "d", "parties": [{"name": "Mohd Asam"}],
                         "credit_score": 733, "worst_delinquency_bucket": "120"},
          "cbrb#part0": {"_party": "borrower", "funded_limits_aed": 1}}
    rows = NS["aecb_by_party"](ex)
    assert [(r["party"], r["worst"]) for r in rows] == [
        ("LUMORA LIGHTING L L C", "Active Payments"), ("Lavorini", "Suspended"), ("Mohd Asam", "120")]
    assert rows[0]["active"] == "48" and rows[0]["score"] == "728" and rows[1]["adverse"] == "1"
    md = NS["render_aecb_by_party"](rows)
    assert "**Suspended**" in md and "| Co-borrower |" in md and "AED" not in md


def test_each_partys_report_merges_on_its_own():
    # Nebula, 17 Nov: four parties' scores printed as one CONFLICT; the company's alerts dropped.
    pt = lambda role, name, **f: {"party": role, "subject": name, "source": "p1", "data": f}
    parts = [pt("guarantor", "THOMAS DELUOH", credit_score=748),
             pt("borrower", "NEBULA MIDDLE EAST TR", credit_score=626, alerts=["NG01320206"]),
             pt("borrower", "Nebula Middle East TR LLC", active_facilities=9),
             pt("borrower", "", worst="Active Payments")]
    g = NS["_party_groups"]("cbrb", parts)
    assert [k for k, _ in g] == [("borrower", "NEBULA MIDDLE EAST TR"), ("guarantor", "THOMAS DELUOH")]
    assert len(g[0][1]) == 3            # 'LLC' variant and the unnamed part join the borrower
    assert NS["_party_groups"]("vat_returns", parts) == []          # not a party-scoped type
    assert NS["_party_groups"]("aecb", parts[1:3]) == []             # one party: merge as before
    assert NS["_part_subject"]({"parties": [{"name": "X"}], "customer_name": "Y"}) == "X"


def test_every_partys_alert_lands_under_the_screening_table():
    # Nebula, 17 Nov: "FIRCO / Sanctions: Not available" over three pending alerts on the company.
    ex = {"cbrb#part4": {"_party": "borrower", "subject_name": "NEBULA MIDDLE EAST TR LLC",
                         "ofac_status_description": "Pending", "ofac_match_details": "INTERNAL_LIST: X (NG01320206)"},
          "cbrb#part2": {"_party": "guarantor", "subject_name": "THOMAS DELUOH",
                         "ofac_status_description": "Pending", "ofac_match_details": "WCO list (W0054XZ50)"},
          "cbrb#part9": {"_party": "related", "subject_name": "EXTRUPLAST", "ofac_status_description": "No Hit"},
          "screening#part1": {"_party": "borrower", "parties": [{"name": "A", "blacklist": "N"},
                                                               {"name": "B", "blacklist": "No Data Found"},
                                                               {"name": "C", "blacklist": "BLACKLISTED",
                                                                "negation_reason": "Negated - different DOB"}]}}
    rows = NS["screening_alerts"](ex)
    assert [(r["party"], r["open"]) for r in rows] == [
        ("NEBULA MIDDLE EAST TR LLC", True), ("THOMAS DELUOH", True), ("C", False)]
    rep = ("## Dedupe / Screening Checks\n\n| Check | Result |\n|---|---|\n| FIRCO / Sanctions | Not available |\n"
           "| Overall Result | Not available |\n\n**Dedupe Status:** No record found\n\n## Next\n")
    out = NS["place_screening_alerts"](rep, rows)
    assert "| FIRCO / Sanctions | 2 open alert(s) on NEBULA MIDDLE EAST TR LLC, THOMAS DELUOH" in out
    assert "| Overall Result | Open alerts on NEBULA MIDDLE EAST TR LLC, THOMAS DELUOH" in out
    i = out.index("### Sanctions / Blacklist Alerts by Party")
    assert out.index("| Overall Result") < i < out.index("**Dedupe Status:**") and "NG01320206" in out
    assert NS["place_screening_alerts"](rep, []) == rep


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
    print("continue-ok")
