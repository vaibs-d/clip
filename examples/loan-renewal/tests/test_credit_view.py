"""Credit view (15 Nov): credit.view writes the case's profile and ranked concerns
from the LA cells, the LA's reds and the extracted fields, keeps it per case, and
tidies what the model wrote - a thousands cell reads AED '000, a reference appears
once, a fact reference carries its source so the page can open it.

The handler is lifted out of the source so this runs without the runtime."""
import ast
import asyncio
import json
import pathlib
import re
import types

HERE = pathlib.Path(__file__).resolve()
AGENT = HERE.parents[1] / "src" / "agent.py"


def _ns():
    tree = ast.parse(AGENT.read_text(encoding="utf-8"))
    want = {"handle_credit_view", "_fix_citations", "CREDIT_VIEW_TERMS", "CREDIT_VIEW_SCHEMA"}
    keep = [n for n in tree.body
            if (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in want)
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in want for t in n.targets))]
    ns = {"json": json, "re": re}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(AGENT), "exec"), ns)
    return ns


CELLS = [{"a": "D284", "l": "FATR limit", "v": "6,500", "u": "AED '000"},
         {"a": "B107", "l": "12M CTO", "v": "41,448", "u": "AED '000"},
         {"a": "A25", "l": "Approved limit", "v": "7,000,000", "u": "AED"}]
FACTS = [{"chunk": "aecb#part1", "field": "max_days_delay", "value": 120, "doc": "AECB", "file": "aecb.pdf",
          "fileId": "file_1", "pages": "p3"}]
REPLY = {"profile": {"business": "Trades lighting.", "ownership": "Two brothers.",
                     "request": "Limit of 7,000,000 AED [A25], FATR up to 6,500 AED [D284].",
                     "banking": "CTO 41,448 AED [B107] [B107]."},
         "concerns": [{"severity": "high", "title": "Co-borrower payment delay",
                       "detail": "AECB shows a 120 day delay [F:1]."},
                      {"severity": "severe", "title": "Odd severity", "detail": "x"},
                      {"severity": "low", "title": "", "detail": "dropped: no title"}],
         "gaps": ["Audited accounts for the co-borrower", ""]}


def _run(payload, store):
    ns = _ns()
    calls = []

    async def kv_get(ctx, k):
        return store.get(k)

    async def kv_set(ctx, k, v):
        store[k] = v
        return v

    class LLM:
        async def respond(self, **kw):
            calls.append(kw)
            return types.SimpleNamespace(json=json.loads(json.dumps(REPLY)), model="m")

    ns.update(_kv_get=kv_get, _kv_set=kv_set, _case_facts=lambda cid, terms, limit=0: FACTS)
    out = asyncio.run(ns["handle_credit_view"](types.SimpleNamespace(llm=LLM()),
                                               types.SimpleNamespace(payload=payload)))
    return out, calls


def test_written_tidied_and_kept():
    store = {}
    out, calls = _run({"caseId": "LA-1", "refresh": True, "cells": CELLS,
                       "reds": [{"severity": "high", "text": "VAT gap", "cell": "F150"}], "by": "a@b"}, store)
    assert out["ok"] and not out["kept"] and calls[0]["route"] == "credit"
    assert calls[0]["input"]["reds"][0]["cell"] == "F150" and calls[0]["input"]["facts"][0]["id"] == "F:1"
    p = out["view"]["profile"]
    assert "6,500 AED '000 [D284]" in p["request"] and "7,000,000 AED [A25]" in p["request"]
    assert p["banking"] == "CTO 41,448 AED '000 [B107]."
    sev = [c["severity"] for c in out["view"]["concerns"]]
    assert sev == ["high", "medium"]                         # unknown severity -> medium, untitled dropped
    assert out["view"]["gaps"] == ["Audited accounts for the co-borrower"]
    assert out["refs"]["F:1"]["fileId"] == "file_1" and out["refs"]["F:1"]["pages"] == "p3"
    assert store["creditview:LA-1"]["view"] == out["view"] and store["creditview:LA-1"]["by"] == "a@b"


def test_the_kept_view_comes_back_without_a_model_call():
    store = {"creditview:LA-1": {"view": {"profile": {}, "concerns": [], "gaps": []}, "refs": {}, "ts": "t"}}
    out, calls = _run({"caseId": "LA-1", "keptOnly": True}, store)
    assert out["ok"] and out["kept"] and not calls
    out, calls = _run({"caseId": "LA-2", "keptOnly": True}, store)
    assert not out["ok"] and out["reason"] == "not written yet" and not calls


def test_cells_are_needed_to_write():
    out, calls = _run({"caseId": "LA-1", "refresh": True, "cells": []}, {})
    assert not out["ok"] and not calls


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("ok test_credit_view")
