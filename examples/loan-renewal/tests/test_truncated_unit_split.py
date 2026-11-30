"""A chunk whose answer runs past max_tokens is split and read in halves, not
stubbed after three identical 32k-token attempts (UAT 13 and 16 Nov, Orbit IT
9152726: BO_Checks rows 5348-6330 failed on both runs; the screening section lost them)."""
import ast, asyncio, os, re, types

HERE = os.path.dirname(os.path.abspath(__file__))
_tree = ast.parse(open(os.path.join(HERE, "..", "src", "agent.py"), encoding="utf8").read())
NS = {"re": re, "types": types}
for n in _tree.body:
    if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef)) and n.name in ("extract_unit", "_split_unit_payloads"):
        n.decorator_list = []
        exec(compile(ast.Module([n], []), "agent", "exec"), NS)

TRUNC = "RyaError: [E_LLM_TRUNCATED] structured output hit max_tokens (32000) and was cut off after 428 characters."


def run(rows, limit, tries=0):
    read, saved = [], []

    async def impl(ctx, job):
        r = job.payload["rows"]
        if r[1] - r[0] + 1 > limit:
            raise RuntimeError(TRUNC)
        read.append((job.payload["part"], tuple(r)))
        return {"ok": True}

    async def call(tool, args):
        saved.append(args)
    NS.update(_extract_unit_impl=impl, _case_deleted=lambda c: False,
              _exec=lambda *a, **k: [[str(tries)]])
    ctx = types.SimpleNamespace(tools=types.SimpleNamespace(call=call))
    p = {"caseId": "LA-1", "docType": "screening", "part": 16, "rows": list(rows), "sheets": ["Sheet1"],
         "pages": [1, 1], "fileName": "BO_Checks.xlsx", "fileId": "f"}
    out = asyncio.run(NS["extract_unit"](ctx, types.SimpleNamespace(id="j", payload=p)))
    return out, read, saved


def test_truncated_chunk_is_split_on_first_attempt_and_fully_read():
    out, read, saved = run((5348, 6330), 300)
    assert out.get("salvaged") and not saved, (out, saved)
    covered = sorted(r for _, r in read)
    assert covered[0][0] == 5348 and covered[-1][1] == 6330
    assert all(b[0] == a[1] + 1 for a, b in zip(covered, covered[1:]))
    parts = [p for p, _ in read]
    assert len(parts) == len(set(parts))


def test_a_half_too_dense_after_three_levels_is_stubbed_not_raised():
    out, read, saved = run((1, 1000), 50)
    assert saved and all("not retried further" in s["data"]["_scan_note"] for s in saved)


def test_other_errors_still_get_retries():
    async def boom(ctx, job):
        raise RuntimeError("ThrottlingException")
    NS.update(_extract_unit_impl=boom, _case_deleted=lambda c: False, _exec=lambda *a, **k: [["0"]])
    p = {"caseId": "LA-1", "docType": "x", "part": 1, "pages": [1, 1]}
    try:
        asyncio.run(NS["extract_unit"](types.SimpleNamespace(), types.SimpleNamespace(id="j", payload=p)))
        assert False, "should raise for a retry"
    except RuntimeError:
        pass
