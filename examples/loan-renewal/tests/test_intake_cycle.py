"""Opening a new cycle keeps the declared answers of the case it replaces. A case opened
before answers were kept under the case holds them only on the CIF's record, which the new
cycle overwrites. handle_message is lifted out of agent.py and run with stubbed tools.
Run: python3 -I tests/test_intake_cycle.py
"""
import ast
import asyncio
import pathlib
from types import SimpleNamespace as NS

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")


class Memory:
    def __init__(self, d):
        self.d = d

    async def get(self, k, scope=None):
        return self.d.get(k)

    async def set(self, k, v, scope=None):
        self.d[k] = v


class Tools:
    async def call(self, name, input):
        if name == "archive.lookup_cif":
            return {"found": True, "customer": {"customerName": "ALPHA LLC"}}
        return {"caseId": "LA-123456-c2"}


class Llm:
    async def respond(self, **kw):
        return NS(json={"action": "start_renewal", "cif": "123456", "product": "LA"})


def _open(mem, intake=None):
    keep = [n for n in ast.parse(SRC).body
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "handle_message"]
    ns = {"INTENT_SCHEMA": {}, "_extract_cif": lambda t: "", "route_required_docs": lambda p, i: ["id"],
          "optional_docs_for": lambda p: [], "_report_history": lambda c: []}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    ctx = NS(memory=Memory(mem), tools=Tools(), llm=Llm(), logs=NS(info=lambda *a, **k: None),
             emit_ui=lambda *a, **k: None)
    payload = {"text": "renew 123456", **({"intake": intake} if intake else {})}
    return asyncio.run(ns["handle_message"](ctx, NS(payload=payload)))


def test_older_case_keeps_answers_only_on_the_cif_record():
    mem = {"case:123456": {"caseId": "LA-123456", "intake": {"relatedParties": "yes"}}}
    _open(mem, {"relatedParties": "no"})
    assert mem["intake:LA-123456"] == {"relatedParties": "yes"}
    assert mem["intake:LA-123456-c2"] == {"relatedParties": "no"}
    assert mem["case:123456"]["caseId"] == "LA-123456-c2"


def test_answers_kept_under_the_case_are_not_overwritten():
    mem = {"case:123456": {"caseId": "LA-123456", "intake": {"a": "live"}},
           "intake:LA-123456": {"a": "own"}}
    _open(mem)
    assert mem["intake:LA-123456"] == {"a": "own"}


def test_no_earlier_case_writes_nothing_extra():
    mem = {}
    _open(mem, {"a": 1})
    assert [k for k in mem if k.startswith("intake:")] == ["intake:LA-123456-c2"]


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
