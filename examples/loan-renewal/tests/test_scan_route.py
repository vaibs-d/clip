"""Scanned and handwritten pages extract on Opus 5 (A/B on LA-9377818, 12 Nov:
Sonnet 4.6 misread a hand-filled net worth statement); typed documents stay on
Sonnet 4.6. Opus 5 refuses an explicit temperature and sometimes nests its tool
input under `result`, so the Bedrock call drops the one and unwraps the other.

Helpers are lifted out of the source by name so this runs without the runtime
installed.
"""
import ast
import json
import pathlib
import re
from typing import Optional

HERE = pathlib.Path(__file__).resolve()
AGENT = HERE.parents[1] / "src" / "agent.py"
YAML = HERE.parents[1] / "rya.agent.yaml"
LLM = HERE.parents[min(3, len(HERE.parents) - 1)] / "src" / "rya" / "providers" / "llm.py"
if not LLM.exists():  # inside the image the runtime is installed, not beside the project
    import importlib.util
    LLM = pathlib.Path(importlib.util.find_spec("rya").origin).parent / "providers" / "llm.py"


def _lift(path, names, ns):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in names)
            or (isinstance(n, (ast.Assign, ast.AnnAssign)) and any(
                isinstance(t, ast.Name) and t.id in names
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target])))]
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(path), "exec"), ns)
    return ns


def test_the_scan_route_is_opus_without_a_temperature():
    text = YAML.read_text(encoding="utf-8")
    line = next(l for l in text.splitlines() if l.strip().startswith("extract_scan:"))
    assert "claude-opus-5" in line and "temperature" not in line
    plain = next(l for l in text.splitlines() if l.strip().startswith("extract:"))
    assert "claude-sonnet-4-6" in plain


def test_imaged_pages_take_the_scan_route_and_typed_pages_do_not():
    src = AGENT.read_text(encoding="utf-8")
    assert 'ext_route = "extract_scan" if scan_tail else "extract"' in src
    body = src[src.index("async def _extract_unit_impl"):src.index("# ---- step 6-8")]
    assert 'route="extract"' not in body
    assert body.count("route=ext_route") == 4


class _Refuses(Exception):
    pass


def _bedrock_ns(replies):
    calls = []

    class Client:
        def converse(self, **kw):
            calls.append(json.loads(json.dumps(kw["inferenceConfig"])))
            r = replies.pop(0)
            if isinstance(r, Exception):
                raise r
            return r

    ns = {"json": json, "Optional": Optional, "re": re, "RyaError": type("RyaError", (Exception,), {}),
          "_EMIT_TOOL": "emit_result", "_bedrock_client": lambda: Client(),
          "_bedrock_model": lambda n: n, "_doc_blocks": lambda d: [],
          "_bedrock_error": lambda e: e}
    _lift(LLM, {"_NO_TEMPERATURE", "_temperature_refused", "_unwrap_result", "_bedrock"}, ns)
    return ns, calls


def _tool_reply(payload):
    return {"output": {"message": {"content": [{"toolUse": {"name": "emit_result", "input": payload}}]}},
            "stopReason": "tool_use", "usage": {"inputTokens": 1, "outputTokens": 1}}


SCHEMA = {"type": "object", "properties": {"total_assets_aed": {"type": "number"}}}


def test_a_refused_temperature_is_dropped_and_remembered():
    refusal = _Refuses("ValidationException: `temperature` is deprecated for this model.")
    ns, calls = _bedrock_ns([refusal, _tool_reply({"total_assets_aed": 962000}),
                             _tool_reply({"total_assets_aed": 962000})])
    out = ns["_bedrock"]("opus", "sys", "x", 0.2, 100, schema=SCHEMA)
    assert out["json"] == {"total_assets_aed": 962000}
    assert "temperature" in calls[0] and "temperature" not in calls[1]
    ns["_bedrock"]("opus", "sys", "x", 0.2, 100, schema=SCHEMA)
    assert "temperature" not in calls[2]


def test_a_model_that_takes_temperature_keeps_it():
    ns, calls = _bedrock_ns([_tool_reply({"total_assets_aed": 1})])
    ns["_bedrock"]("sonnet", "sys", "x", 0.0, 100, schema=SCHEMA)
    assert calls[0]["temperature"] == 0.0


def test_other_errors_are_not_retried():
    ns, calls = _bedrock_ns([_Refuses("ThrottlingException"), _tool_reply({})])
    try:
        ns["_bedrock"]("sonnet", "sys", "x", 0.0, 100, schema=SCHEMA)
        raise AssertionError("expected the error to surface")
    except _Refuses:
        pass
    assert len(calls) == 1


def test_a_result_wrapper_is_unwrapped_only_when_the_schema_has_no_result():
    ns, _ = _bedrock_ns([_tool_reply({"result": {"total_assets_aed": 962000}})])
    out = ns["_bedrock"]("opus", "sys", "x", None, 100, schema=SCHEMA)
    assert out["json"] == {"total_assets_aed": 962000}
    keep = {"type": "object", "properties": {"result": {"type": "object"}}}
    assert ns["_unwrap_result"]({"result": {"a": 1}}, keep) == {"result": {"a": 1}}


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("ok test_scan_route")
