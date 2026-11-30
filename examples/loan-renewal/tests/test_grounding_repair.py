"""A report the grounding gate blocks is repaired everywhere the figure is printed
(UAT 10 Nov, Le Prisme 9745040: the prior year's CBRB limits, stated in AED '000,
were scaled to dirhams in a table row and in its remark)."""
import ast, asyncio, json, os, re, types

HERE = os.path.dirname(os.path.abspath(__file__))
_tree = ast.parse(open(os.path.join(HERE, "..", "src", "agent.py"), encoding="utf8").read())
NS = {"re": re, "json": json}
for n in _tree.body:
    if isinstance(n, ast.AsyncFunctionDef) and n.name == "repair_grounding" or \
            isinstance(n, ast.FunctionDef) and n.name in ("locate_figures", "unscale_thousands",
                                                          "keep_thousands_unit", "_warn",
                                                          "_grounded_numbers", "_fmt_exact",
                                                          "restore_exact", "mask_unsourced",
                                                          "settle_grounding") or \
            isinstance(n, ast.Assign) and any(getattr(t, "id", "") in ("_MN_UNIT", "GROUNDING_MASK")
                                              for t in n.targets):
        exec(compile(ast.Module([n], []), "agent", "exec"), NS)

REPORT = ("| CBRB as per PY LA | FL: AED 2,294,000 / FO: AED 1,943,000 / Banks: 2 |\n"
          "| Remarks on CBRB | Funded limit increased from AED 2,294,000 (PY) to AED 2,422,000 (CY) |\n")
# The runtime's own gate, read from its source: a stand-in would decide what passes.
# In the repo that is src/rya/guard.py; in the deployed image only the installed rya
# package is there (the Testing status suite runs this file in the image).
_gp = os.path.join(HERE, "..", "..", "..", "src", "rya", "guard.py")
if not os.path.exists(_gp):
    import importlib.util
    _gp = os.path.join(importlib.util.find_spec("rya").submodule_search_locations[0], "guard.py")
_g = open(_gp, encoding="utf8").read()
_G = {"re": re}
exec(_g[_g.index("_MONEY_RE = re.compile("):_g.index("def grounding_check")], _G)
exec(_g[_g.index("def grounding_check"):].split("\n\n\n")[0], _G)
DATA = [{"cbrb_prior": [{"summary": "FL :2,294 / FO :1,943 / Banks :2 / Normal"}], "cy": 2422000}]


def gate(text):
    return _G["grounding_check"](text, DATA)


class Ctx:
    def __init__(self, edits):
        self.logs = types.SimpleNamespace(info=lambda *a, **k: None, error=lambda *a, **k: None)
        self.guard = types.SimpleNamespace(check_grounding=gate, _tool_outputs=lambda: DATA)
        self.seen = []

        async def respond(**kw):
            self.seen.append(kw["input"])
            return types.SimpleNamespace(json={"edits": edits})
        self.llm = types.SimpleNamespace(respond=respond)


def test_every_line_is_named():
    where = NS["locate_figures"](REPORT, [2294000.0, 1943000.0, 2294000.0])
    assert len(where) == 2
    assert "CBRB as per PY LA" in where[0] and "Remarks on CBRB" in where[0]


def test_unscale_only_whole_thousands():
    out = NS["unscale_thousands"](REPORT, [2294000.0, 1943000.0])
    assert "AED 2,294 ('000)" in out and "AED 1,943 ('000)" in out
    assert "2,422,000" in out
    assert NS["unscale_thousands"]("AED 1,234,567", [1234567.0]) == "AED 1,234,567"


def test_thousands_restored_without_the_model():
    ctx = Ctx([])
    out, verdict = asyncio.run(NS["repair_grounding"](ctx, REPORT, gate(REPORT), {}))
    assert verdict["ok"], verdict
    assert ctx.seen == []
    assert "2,294,000" not in out
    assert "FL: AED 2,294 ('000) / FO: AED 1,943 ('000)" in out
    assert "from AED 2,294 ('000) (PY) to AED 2,422,000 (CY)" in out


def test_no_op_edit_then_thousands_restored():
    # Padded so deleting the total row stays under the repair's 10% removal limit.
    bad = REPORT + "| Note | Limits reviewed against the CBRB report. |\n" * 6 + "| Total | AED 4,237,000 |\n"
    ctx = Ctx([{"find": "Remarks on CBRB", "replace": "Remarks on CBRB"},
               {"find": "| Total | AED 4,237,000 |\n", "replace": ""}])
    out, verdict = asyncio.run(NS["repair_grounding"](ctx, bad, gate(bad), {}))
    assert verdict["ok"], verdict
    assert "2,294,000" not in out and "AED 2,294 ('000)" in out and "Total" not in out
    assert "|| " in json.dumps(ctx.seen[0]["printedOn"])


def test_model_edit_keeps_the_unit():
    # The Le Prisme edit, 11 Nov: the digits came back, the currency and unit did not.
    find = "Funded limit increased from AED 2,294,000 (PY) to AED 2,422,000 (CY)"
    repl = "Funded limit increased from 2,294 (PY) to AED 2,422,000 (CY)"
    out = NS["keep_thousands_unit"](find, repl, [2294000.0, 1943000.0])
    assert out == "Funded limit increased from AED 2,294 ('000) (PY) to AED 2,422,000 (CY)"
    assert NS["keep_thousands_unit"](find, out, [2294000.0]) == out
    # An edit that left the blocked figure in, or never had it, is not touched.
    assert NS["keep_thousands_unit"](find, find, [2294000.0]) == find
    assert NS["keep_thousands_unit"]("FO 1,943", "FO 1,943", [2294000.0]) == "FO 1,943"


def test_an_invented_figure_still_fails():
    bad = "| Sales | AED 9,999,000 |\n"
    out, verdict = asyncio.run(NS["repair_grounding"](Ctx([]), bad, gate(bad), {}))
    assert not verdict["ok"] and out == bad


# ---- Nebula 9377818-c2, UAT 13 Nov: six composes, every one blocked, no report ----
GX_DATA = [{"vat_returns": [{"period": "Q4 FY25", "sales": 2586198.43, "output": 2786884.06},
                            {"period": "Q2 FY25", "sales": 2946822.48}],
            "questionnaire": {"sales_fye2024_mn": 7.9},
            "statement": {"avg_monthly_credits": 764321.18},
            "fol": [{"limit": 25000}, {"limit": 400000}]}]


def gx_gate(text):
    return _G["grounding_check"](text, GX_DATA)


def test_rounded_prose_figure_is_put_back_exactly():
    rep = ("| Q4 FY25 | AED 2,586,198.43 | AED 2,786,884.06 |\n"
           "Quarterly sales of AED 2,586,198 and output of AED 2,786,884; average monthly "
           "credits approximately AED 764,321.\n")
    v = gx_gate(rep)
    assert not v["ok"]
    g = set(map(float, re.findall(r"\d+(?:\.\d+)?", json.dumps(GX_DATA))))
    out = NS["restore_exact"](rep, v["violations"], g)
    assert gx_gate(out)["ok"], gx_gate(out)
    assert "sales of AED 2,586,198.43 and output of AED 2,786,884.06" in out
    assert "approximately AED 764,321.18" in out
    assert out.count("| AED 2,586,198.43 | AED 2,786,884.06 |") == 1


def test_millions_shorthand_and_rescaled_millions():
    g = set(map(float, re.findall(r"\d+(?:\.\d+)?", json.dumps(GX_DATA))))
    rep = "VAT output from AED 2.6 Mn per quarter. In-house FYE 2024 sales AED 7,900,000.\n"
    v = gx_gate(rep)
    out = NS["restore_exact"](rep, v["violations"], g)
    assert "AED 2,586,198.43 per quarter" in out and "AED 7.9 Mn" in out
    assert gx_gate(out)["ok"], gx_gate(out)


def test_ambiguous_rounding_is_left_alone():
    g = {2586198.43, 2612000.5}
    rep = "about AED 2.6 Mn\n"
    assert NS["restore_exact"](rep, [2.6], g) == rep


def test_a_few_stray_figures_are_removed_visibly_not_the_report():
    rep = ("| Q4 FY25 | AED 2,586,198.43 |\n" + "| Note | Reviewed. |\n" * 10 +
           "Sales consistently above AED 2.5 million per quarter. CBD FOL (AED 425,000 combined).\n")
    ctx = Ctx([])
    ctx.guard = types.SimpleNamespace(check_grounding=gx_gate, _tool_outputs=lambda: GX_DATA)
    out, verdict = NS["settle_grounding"](ctx, rep, gx_gate(rep))
    assert verdict["ok"], verdict
    assert "2.5" not in out and "425,000" not in out
    assert out.count(NS["GROUNDING_MASK"]) == 2
    assert "above " + NS["GROUNDING_MASK"] + " per quarter" in out
    assert "| AED 2,586,198.43 |" in out


def test_too_many_unsourced_figures_still_fail():
    rep = "".join(f"AED {i},111,111 " for i in range(1, 9))
    ctx = Ctx([])
    ctx.guard = types.SimpleNamespace(check_grounding=gx_gate, _tool_outputs=lambda: GX_DATA)
    out, verdict = NS["settle_grounding"](ctx, rep, gx_gate(rep))
    assert not verdict["ok"] and out == rep
