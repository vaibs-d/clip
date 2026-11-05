"""Deleting a case from the Applications list: the rows go, an approved case is refused,
queued jobs stop, and the CIF can be renewed again. agent.py helpers are lifted out by
name and run against a real SQL engine.
Run: python3 -I tests/test_case_delete.py
"""
import ast
import asyncio
import pathlib
import sqlite3
from datetime import datetime, timezone
from types import SimpleNamespace as NS

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")
NAMES = ("_CASE_TABLES", "_case_deleted", "handle_cases_delete", "_ensure_case_rows",
         "extraction_watchdog", "plan_extraction", "extract_unit", "compose_report")


class Memory:
    def __init__(self):
        self.d = {}

    async def get(self, k, scope=None):
        return self.d.get(k)

    async def set(self, k, v, scope=None):
        self.d[k] = v


def _setup():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE la_deleted_cases (case_id TEXT PRIMARY KEY, deleted_by TEXT, deleted_at TEXT)")
    db.execute("CREATE TABLE la_cases (case_id TEXT PRIMARY KEY, cif TEXT, cycle INT, active INT, created_at TEXT)")
    db.execute("CREATE TABLE la_renewals (case_id TEXT PRIMARY KEY, cif TEXT, product TEXT, status TEXT, final_report TEXT)")
    db.execute("CREATE TABLE la_extractions (case_id TEXT, doc_type TEXT)")

    def _exec(sql, params=(), fetch=True):
        cur = db.execute(sql.replace("%s", "?"), params)
        return cur.fetchall() if fetch else None
    tree = ast.parse(SRC)
    keep = [n for n in tree.body
            if (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in NAMES)
            or (isinstance(n, ast.Assign) and any(getattr(t, "id", None) in NAMES for t in n.targets))]
    ns = {"_exec": _exec, "datetime": datetime, "timezone": timezone,
          "agent": NS(job=lambda name: (lambda f: f))}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns, db, NS(memory=Memory())


def _case(db, cid, cif, status="draft", report=None):
    db.execute("INSERT INTO la_cases VALUES (?,?,1,1,'t')", (cid, cif))
    db.execute("INSERT INTO la_renewals VALUES (?,?,'LA',?,?)", (cid, cif, status, report))
    db.execute("INSERT INTO la_extractions VALUES (?,'id')", (cid,))


def _delete(ns, ctx, *ids, by="tester@x"):
    return asyncio.run(ns["handle_cases_delete"](ctx, NS(payload={"caseIds": list(ids), "by": by})))


def test_delete_removes_rows_and_records_who():
    ns, db, ctx = _setup()
    _case(db, "LA-1", "1")
    _case(db, "LA-2", "2")
    out = _delete(ns, ctx, "LA-1")
    assert out["deleted"] == ["LA-1"] and out["refused"] == []
    assert db.execute("SELECT case_id FROM la_cases").fetchall() == [("LA-2",)]
    assert db.execute("SELECT COUNT(*) FROM la_extractions WHERE case_id='LA-1'").fetchone() == (0,)
    assert db.execute("SELECT deleted_by FROM la_deleted_cases WHERE case_id='LA-1'").fetchone() == ("tester@x",)


def test_approved_case_is_refused_and_untouched():
    ns, db, ctx = _setup()
    _case(db, "LA-3", "3", "submitted", "# report")
    out = _delete(ns, ctx, "LA-3")
    assert out["deleted"] == [] and out["refused"] == ["LA-3"]
    assert db.execute("SELECT COUNT(*) FROM la_cases").fetchone() == (1,)
    assert db.execute("SELECT COUNT(*) FROM la_deleted_cases").fetchone() == (0,)


def test_live_record_cleared_only_for_this_case():
    ns, db, ctx = _setup()
    _case(db, "LA-4-c2", "4")
    ctx.memory.d["case:4"] = {"caseId": "LA-4-c3"}
    _delete(ns, ctx, "LA-4-c2")
    assert ctx.memory.d["case:4"] == {"caseId": "LA-4-c3"}
    _case(db, "LA-4", "4")
    ctx.memory.d["case:4"] = {"caseId": "LA-4"}
    _delete(ns, ctx, "LA-4")
    assert ctx.memory.d["case:4"] == {}


def test_queued_jobs_stop_on_a_deleted_case():
    ns, db, ctx = _setup()
    _case(db, "LA-5", "5")
    _delete(ns, ctx, "LA-5")
    job = NS(id="j", payload={"caseId": "LA-5", "cif": "5", "received": ["id"]})
    for name in ("extraction_watchdog", "plan_extraction", "extract_unit", "compose_report"):
        assert asyncio.run(ns[name](ctx, job))["skipped"] == "case deleted", name


def test_renewing_again_clears_the_marker():
    ns, db, ctx = _setup()
    _case(db, "LA-6", "6")
    _delete(ns, ctx, "LA-6")
    assert ns["_case_deleted"]("LA-6")
    asyncio.run(ns["_ensure_case_rows"]("LA-6", "6", "LA", cycle=1))
    assert not ns["_case_deleted"]("LA-6")


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
