"""English-only LA text (UAT 16 and 27 Nov): a related party's Nature of Activity came
through in Arabic where its licence prints the activity only in Arabic, and generated
text such as related-party business descriptions could be Arabic too. Every read is now
asked for English, and a descriptive value that still comes back in Arabic script alone
is translated before it is stored, the original kept under `_arabic`. Names are not
translated: the page matches them across documents by spelling.

The helpers are lifted out of the source so this runs without the runtime."""
import ast
import asyncio
import json
import pathlib
import re
import types

AGENT = pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py"
SRC = AGENT.read_text(encoding="utf-8")

WANT = {"_AR_CHARS", "_LATIN_CHARS", "_NO_TRANSLATE", "_arabic_only_values", "_set_path",
        "_english_values", "_ENGLISH_ONLY", "_EVIDENCE_TAIL", "_ENGLISH_WRITE", "_CREDIT_CITE_RULES"}


def _ns():
    keep = []
    for n in ast.parse(SRC).body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in WANT:
            keep.append(n)
        elif isinstance(n, (ast.Assign, ast.AugAssign)):
            ts = n.targets if isinstance(n, ast.Assign) else [n.target]
            if any(isinstance(t, ast.Name) and t.id in WANT for t in ts):
                keep.append(n)
    ns = {"re": re, "json": json}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(AGENT), "exec"), ns)
    return ns


ACT_AR = "تجارة معدات"      # made-up licensed activity
NAME_AR = "شركة المثال"     # made-up company name


def _read():
    return {"entities": [{"name": "SAMPLE TRADING LLC", "name_ar": NAME_AR, "activity_detail": ACT_AR,
                          "emirate": "دبي (Dubai)", "address": NAME_AR},
                         {"name": NAME_AR, "activity_detail": "General Trading"}],
            "partners": [{"name": NAME_AR, "entity_name": NAME_AR, "nationality": "UAE"}],
            "legal_name_arabic": NAME_AR,
            "_quotes": {"entities[0].activity_detail": ACT_AR}}


def _run(data, reply):
    calls = []

    class LLM:
        async def respond(self, **kw):
            calls.append(kw)
            return types.SimpleNamespace(json=reply(kw), model="m")

    out = asyncio.run(_ns()["_english_values"](types.SimpleNamespace(llm=LLM()), data))
    return out, calls


def test_arabic_only_activity_is_translated_and_the_original_kept():
    out, calls = _run(_read(), lambda kw: {"values": [{"id": v["id"], "english": "Equipment Trading"}
                                                      for v in kw["input"]["values"]]})
    assert len(calls) == 1
    asked = calls[0]["input"]["values"]
    assert [v["text"] for v in asked] == [ACT_AR]
    assert out["entities"][0]["activity_detail"] == "Equipment Trading"
    assert out["_arabic"] == {"entities.0.activity_detail": ACT_AR}
    # Names, the Arabic name field, addresses, bilingual text and quotes are left as read.
    assert out["entities"][0]["name_ar"] == NAME_AR and out["entities"][1]["name"] == NAME_AR
    assert out["partners"][0]["name"] == NAME_AR and out["partners"][0]["entity_name"] == NAME_AR
    assert out["entities"][0]["address"] == NAME_AR and out["legal_name_arabic"] == NAME_AR
    assert out["entities"][0]["emirate"] == "دبي (Dubai)"
    assert out["_quotes"]["entities[0].activity_detail"] == ACT_AR
    assert "transliterated" in calls[0]["system"]


def test_nothing_in_arabic_costs_no_call():
    data = {"entities": [{"name": "SAMPLE TRADING LLC", "activity_detail": "General Trading"}]}
    out, calls = _run(data, lambda kw: {})
    assert calls == [] and out == {"entities": [{"name": "SAMPLE TRADING LLC", "activity_detail": "General Trading"}]}


def test_a_reply_still_in_arabic_or_blank_keeps_the_read():
    out, _ = _run(_read(), lambda kw: {"values": [{"id": 0, "english": ACT_AR}]})
    assert out["entities"][0]["activity_detail"] == ACT_AR and "_arabic" not in out
    out, _ = _run({"related_parties": [{"name": "X", "activity": ACT_AR}]}, lambda kw: {"values": []})
    assert out["related_parties"][0]["activity"] == ACT_AR


def test_related_party_business_description_is_translated():
    out, _ = _run({"related_parties": [{"name": "SAMPLE HOLDING LLC", "activity": ACT_AR}]},
                  lambda kw: {"values": [{"id": 0, "english": "Equipment Trading"}]})
    assert out["related_parties"][0]["activity"] == "Equipment Trading"


def test_every_read_and_every_draft_asks_for_english():
    ns = _ns()
    assert "LANGUAGE:" in ns["_EVIDENCE_TAIL"] and "translate it into plain English" in ns["_EVIDENCE_TAIL"]
    assert "transliterated" in ns["_EVIDENCE_TAIL"]
    assert ns["_CREDIT_CITE_RULES"].endswith(ns["_ENGLISH_WRITE"])
    assert SRC.count("+ _ENGLISH_WRITE") >= 2           # credit rules and the credit view
    assert 'system=_ENGLISH_WRITE.strip() + " "' in SRC   # the report compose


def test_extraction_translates_before_it_stores():
    body = SRC[SRC.index("async def _extract_unit_impl"):]
    body = body[:body.index("\nasync def ", 10) if "\nasync def " in body[10:] else len(body)]
    i = body.index("await _english_values(ctx, data)")
    assert i < body.index('ctx.tools.call("case.save_extraction",\n                         {"caseId": p["caseId"],')
