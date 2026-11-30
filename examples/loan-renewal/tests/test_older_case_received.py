"""An older cycle's snapshot lists the files its own extractions name, and not the newest
cycle's. handle_case_snapshot is lifted out of agent.py and run with stubbed tools.
Run: python3 -I tests/test_older_case_received.py
"""
import ast
import asyncio
import json
import pathlib
import re
from types import SimpleNamespace as NS

SRC = (pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py").read_text(encoding="utf-8")


class Memory:
    def __init__(self, d):
        self.d = d

    async def get(self, k, scope=None):
        return self.d.get(k)


class Files:
    async def list(self, tags):
        return [{"id": "file_new", "name": "new.pdf", "tags": {"docType": "cbrb"}}]


def _snap(case_id, live):
    keep = [n for n in ast.parse(SRC).body
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "handle_case_snapshot"]

    async def case_load(q):
        return {"found": True, "case": {"caseId": case_id, "extractions": {
            "cbrb#part0": {"_file": "old.docx", "_fileId": "file_old"},
            "cbrb#part1": {"_file": "old.docx", "_fileId": "file_old"},
            "id#part0": {"_file": "pp.pdf", "_fileId": "file_pp"}}}}
    ns = {"re": re, "json": json, "case_load": case_load, "_cif_from_case_id": lambda c: "123456",
          "_exec": lambda *a, **k: [], "_file_ids": lambda got, dt: got.get(dt) or []}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    ctx = NS(memory=Memory({"case:123456": live}), files=Files(), logs=NS(error=lambda *a, **k: None))
    return asyncio.run(ns["handle_case_snapshot"](ctx, NS(payload={"caseId": case_id})))


def test_an_older_cycle_lists_what_its_extractions_name():
    out = _snap("LA-123456", {"caseId": "LA-123456-c2", "received": {}})
    got = sorted((r["docType"], r["fileId"]) for r in out["received"])
    assert got == [("cbrb", "file_old"), ("id", "file_pp")], got


def test_the_live_cycle_still_lists_its_files():
    out = _snap("LA-123456-c2", {"caseId": "LA-123456-c2", "received": {}})
    assert ("cbrb", "file_new") in [(r["docType"], r["fileId"]) for r in out["received"]]


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
