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
                                                          "keep_thousands_unit", "_warn"):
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
        self.guard = types.SimpleNamespace(check_grounding=gate)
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
