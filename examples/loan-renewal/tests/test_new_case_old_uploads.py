"""UAT 12 Nov, Lumora Lighting (9011441): the case was deleted and started again with
205 files, and the new case showed 206. Uploads are filed under the CIF and outlive a
deleted case, so a file sent the day before joined the new case's tray. The case
snapshot leaves out an uncommitted file uploaded before the case was opened.

The helpers are lifted out of src/agent.py by name so this runs without the rya
runtime installed.
"""
import ast
import pathlib
from datetime import datetime, timezone

AGENT = pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py"
SRC = AGENT.read_text(encoding="utf-8")


def _load():
    tree = ast.parse(SRC)
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in {"_before"}]
    ns = {"datetime": datetime, "timezone": timezone}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(AGENT), "exec"), ns)
    return ns


before = _load()["_before"]
OPENED = datetime(2026, 11, 12, 12, 19, 30, tzinfo=timezone.utc)


def test_yesterdays_upload_is_before_the_new_case():
    assert before("2026-11-11T08:57:28Z", OPENED)
    assert before("2026-11-11T08:57:28+00:00", "2026-11-12T12:19:30.322606+00:00")


def test_todays_upload_is_not():
    assert not before("2026-11-12T12:19:33Z", OPENED)


def test_an_unreadable_date_never_drops_a_file():
    assert not before("", OPENED)
    assert not before(None, OPENED)
    assert not before("2026-11-11T08:57:28Z", None)


def test_the_snapshot_skips_only_uncommitted_files():
    i = SRC.index("opened = _case_opened_at(")
    block = SRC[i:i + 1200]
    assert "not committed_dt.get(fid) and _before(f.get(\"createdAt\"), opened)" in block


def test_committed_files_from_before_the_case_leave_the_list():
    i = SRC.index("if old_files:")
    block = SRC[i:i + 600]
    assert 'received = [it for it in received if str(it.get("fileId") or "") not in old_files]' in block
    assert "not_this_case" in block
    j = SRC.index("opened = _case_opened_at(")
    assert 'get("cif") or "") == str(cif)' in SRC[j:j + 900], "only files filed under the CIF are dropped"
    assert '"notThisCase": not_this_case' in SRC


def test_the_page_lets_go_of_them():
    html = (AGENT.parents[1] / "web" / "index.html").read_text(encoding="utf-8")
    assert "const notHere = new Set(out.notThisCase || []);" in html


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("ok test_new_case_old_uploads")
