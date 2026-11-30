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
    want = {"handle_credit_view", "handle_credit_draft", "_fix_citations", "_cv_cleaner", "_cv_refs",
            "CREDIT_VIEW_TERMS", "CREDIT_VIEW_SCHEMA", "CREDIT_FIN_TERMS", "CREDIT_COMMENT_SCHEMA",
            "CREDIT_COVENANT_SCHEMA", "_ENGLISH_WRITE", "_CREDIT_CITE_RULES", "CREDIT_QUESTIONS_SCHEMA", "_cv_plain",
            "_this_case", "_before", "handle_case_flags", "handle_copilot_history"}
    keep = [n for n in tree.body
            if (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in want)
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in want for t in n.targets))]
    from datetime import datetime, timezone
    ns = {"json": json, "re": re, "datetime": datetime, "timezone": timezone, "_case_opened_at": lambda cid: None}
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


def _run(payload, store, reply=None, handler="handle_credit_view", opened=None):
    ns = _ns()
    if opened:
        ns["_case_opened_at"] = lambda cid: opened
    calls = []

    async def kv_get(ctx, k):
        return store.get(k)

    async def kv_set(ctx, k, v):
        store[k] = v
        return v

    class LLM:
        async def respond(self, **kw):
            calls.append(kw)
            return types.SimpleNamespace(json=json.loads(json.dumps(reply or REPLY)), model="m")

    ns.update(_kv_get=kv_get, _kv_set=kv_set, _case_facts=lambda cid, terms, limit=0: FACTS,
              _ask_terms=lambda q: q.lower().split())
    out = asyncio.run(ns[handler](types.SimpleNamespace(llm=LLM()),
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


def test_a_comment_is_drafted_for_one_box_from_its_reds():
    reply = {"comment": "12-month CTO is 41,448 AED [B107] against audited sales; the AECB notes [F:1]. "
                        "The explanation is to be confirmed with the RM."}
    out, calls = _run({"caseId": "LA-1", "kind": "comment", "cells": CELLS,
                       "box": {"addr": "A164", "label": "Comment on VAT and CTO"},
                       "reds": [{"severity": "high", "text": "Credit turnover below audited sales by 53%", "cell": "B107"}]},
                      {}, reply, "handle_credit_draft")
    assert out["ok"] and out["addr"] == "A164" and calls[0]["route"] == "credit"
    assert "41,448 AED '000 [B107]" in out["comment"] and out["refs"]["F:1"]["fileId"] == "file_1"
    out, calls = _run({"caseId": "LA-1", "kind": "comment", "cells": CELLS, "box": {"addr": "A164"}, "reds": []},
                      {}, reply, "handle_credit_draft")
    assert not out["ok"] and not calls


def test_covenants_are_checked_row_by_row():
    reply = {"covenants": [
        {"row": 257, "status": "met", "evidence": "RAKBANK CTO is 41,448 AED [B107] (calculation: 87%)."},
        {"row": 259, "status": "not_met", "evidence": "TNW below the floor [F:1].", "reason": "TNW below AED 63m [F:1]."},
        {"row": 260, "status": "maybe", "evidence": "x", "reason": "dropped: not a not_met"},
        {"row": 999, "status": "met", "evidence": "not one of ours"}]}
    covs = [{"row": 257, "text": "45% of CTO through RAKBANK", "met": ""},
            {"row": 259, "text": "Adjusted TNW at least AED 63m", "met": "Yes"},
            {"row": 260, "text": "Liabilities to TNW at most 1.5", "met": ""}]
    out, calls = _run({"caseId": "LA-1", "kind": "covenants", "cells": CELLS, "covenants": covs}, {}, reply, "handle_credit_draft")
    assert out["ok"] and [c["row"] for c in out["covenants"]] == [257, 259, 260]
    assert [c["status"] for c in out["covenants"]] == ["met", "not_met", "unknown"]
    assert "41,448 AED '000 [B107]" in out["covenants"][0]["evidence"]
    assert out["covenants"][1]["reason"] and out["covenants"][2]["reason"] == ""
    assert [c["row"] for c in calls[0]["input"]["covenants"]] == [257, 259, 260]
    out, calls = _run({"caseId": "LA-1", "kind": "covenants", "cells": CELLS, "covenants": []}, {}, reply, "handle_credit_draft")
    assert not out["ok"] and not calls


def test_open_items_become_questions_for_the_rm():
    reply = {"questions": [
        {"kind": "confirmation", "ask": "Please confirm the blacklist entry on the guarantor is cleared [C238].", "why": "Blacklist [C238]."},
        {"kind": "document", "ask": "Please send the co-borrower's FY25 audited accounts.", "why": "Gap [F:1]."},
        {"kind": "odd", "ask": "Please explain the 53% gap between CTO 41,448 AED [B107] and sales.", "why": "Red at A164."},
        {"kind": "document", "ask": "  ", "why": "dropped: empty"}]}
    out, calls = _run({"caseId": "LA-1", "kind": "questions", "cells": CELLS, "gaps": ["Co-borrower FY25 accounts"],
                       "reds": ["Credit turnover below audited sales by 53% (comment needed at A164)"],
                       "concerns": [], "covenants": [], "missingDocs": []}, {}, reply, "handle_credit_draft")
    assert out["ok"] and calls[0]["route"] == "credit"
    assert calls[0]["input"]["open"]["gaps"] == ["Co-borrower FY25 accounts"]
    assert [q["kind"] for q in out["questions"]] == ["document", "confirmation", "confirmation"]   # documents first
    assert all("[" not in q["ask"] for q in out["questions"])                                     # no links for the RM
    assert out["questions"][2]["ask"] == "Please explain the 53% gap between CTO 41,448 AED '000 and sales."
    out, calls = _run({"caseId": "LA-1", "kind": "questions", "cells": CELLS}, {}, reply, "handle_credit_draft")
    assert not out["ok"] and out["reason"] == "nothing is open on this case" and not calls


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("ok test_credit_view")


def test_a_case_opened_again_does_not_show_the_deleted_packs_view():
    # Lumora, 17 Nov: deleted and re-uploaded; the credit view from the old pack came back.
    store = {"creditview:LA-1": {"view": {"profile": {}, "concerns": [], "gaps": []}, "refs": {},
                                 "ts": "2026-11-16T02:07:05+00:00"},
             "flags:LA-1": [{"id": "a", "at": "2026-11-15T10:00:00+00:00", "note": "old"},
                            {"id": "b", "at": "2026-11-17T09:00:00+00:00", "note": "new"}],
             "copilot:LA-1": [{"at": "2026-11-16T10:00:00+00:00", "q": "old"}]}
    opened = "2026-11-17T07:40:15.939159+00:00"
    out, calls = _run({"caseId": "LA-1", "keptOnly": True}, store, opened=opened)
    assert not out["ok"] and out["reason"] == "not written yet" and not calls
    out, _ = _run({"caseId": "LA-1"}, store, handler="handle_case_flags", opened=opened)
    assert [f["id"] for f in out["flags"]] == ["b"]
    out, _ = _run({"caseId": "LA-1"}, store, handler="handle_copilot_history", opened=opened)
    assert out["turns"] == []
    # The same case, never deleted: its view is still its own.
    out, _ = _run({"caseId": "LA-1", "keptOnly": True}, store, opened="2026-11-12T12:19:30+00:00")
    assert out["ok"] and out["kept"]
