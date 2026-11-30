"""Testing status: which LA cells a UAT point names, and how a retest judges it.

The page's retest compares each fixed point's cells on the release now running against
the accepted baseline (handle_uat). The helpers are lifted out of src/agent.py by name, as
in test_theme7.py.
"""
import ast
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")


def _agent_funcs(*names):
    tree = ast.parse(SRC)
    keep = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in names)
            or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "_UAT_CELL" for t in n.targets))]
    import os
    ns = {"re": re, "json": json, "os": os}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns


F = _agent_funcs("_uat_cif", "_uat_cells", "_uat_judge", "_uat_ws", "_uat_admin", "_uat_code_ok")


def test_cif_and_cells_from_the_wording():
    assert F["_uat_cif"]("9581067  Test Dravon 27-10-2026") == "9581067"
    assert F["_uat_cif"]("9626856 / 2980146") == "9626856"
    assert F["_uat_cif"]("0913698") == "0913698"
    # The point's own number (A7, B8) is not a cell; the wording's references are.
    i = {"point": "A7", "obs": "OD limit 0 in A29; F59 blank", "remark": "C45 lists cards (release 99)"}
    assert F["_uat_cells"](i) == ["A29", "F59", "C45"]
    assert F["_uat_cells"]({"obs": "Real Estate Code from PY LAF", "remark": "Trade Licence / MOA"}) == []


def test_judge():
    j = F["_uat_judge"]
    base, now = {"values": {"A29": 400000, "F59": "NA"}}, {"values": {"A29": 400000, "F59": "NA"}}
    assert j({"status": "Fixed", "cells": ["A29"]}, base, now)["r"] == "pass"
    moved = {"values": {"A29": 0, "F59": "NA"}}
    r = j({"status": "Fixed", "cells": ["A29"]}, base, moved)
    assert r["r"] == "changed" and r["diffs"] == [{"cell": "A29", "was": 400000, "now": 0}]
    # No cell named: the whole case is compared.
    assert j({"status": "Fixed", "cells": []}, base, now)["r"] == "pass_case"
    r = j({"status": "Fixed", "cells": []}, base, moved)
    assert r["r"] == "review" and r["changed"] == 1
    # A point still open is replayed too, and says whether its case moved - never pass / fail.
    assert j({"status": "Leave as manual", "cells": ["A29"]}, base, now)["r"] == "open_same"
    assert j({"status": "Please check", "cells": []}, base, moved)["r"] == "open_moved"
    assert j({"status": "Fixed", "cells": ["A29"]}, None, now)["r"] == "nocase"
    assert j({"status": "Fixed", "cells": ["A29"]}, base, {"error": "boom"})["r"] == "error"
    # The cover Date (A5) is today's: a new day is not a change, a lost or misprinted date is.
    b5, n5 = {"values": {"A5": "10-Nov-26", "A29": 1}}, {"values": {"A5": "11-Nov-26", "A29": 1}}
    assert j({"status": "Fixed", "cells": []}, b5, n5)["r"] == "pass_case"
    assert j({"status": "Fixed", "cells": ["A5"]}, b5, n5)["r"] == "pass"
    assert j({"status": "Fixed", "cells": ["A5"]}, b5, {"values": {"A5": "", "A29": 1}})["r"] == "changed"
    assert j({"status": "Fixed", "cells": []}, b5, {"values": {"A5": "2026-11-11", "A29": 1}})["r"] == "review"


def test_admin_by_workspace_or_user():
    import os
    from types import SimpleNamespace as NS
    os.environ["CLIP_UAT_ADMINS"] = "ws_admin, Boss@Bank.ae"
    try:
        # A multi-workspace deployment: no user identity, the workspace key is who asks.
        assert F["_uat_admin"](NS(identity=None, store=NS(_ws="ws_admin"), run={}))
        assert not F["_uat_admin"](NS(identity=None, store=NS(_ws="ws_tester"), run={}))
        assert F["_uat_admin"](NS(identity=None, store=None, run={"workspaceId": "ws_admin"}))
        # Where users are verified, their email or id counts too.
        assert F["_uat_admin"](NS(identity=NS(sub="u9", email="boss@bank.ae"), store=NS(_ws="ws_x"), run={}))
        os.environ["CLIP_UAT_ADMINS"] = ""
        assert not F["_uat_admin"](NS(identity=None, store=NS(_ws="ws_admin"), run={}))
    finally:
        os.environ.pop("CLIP_UAT_ADMINS", None)


def test_access_code():
    import os
    from types import SimpleNamespace as NS
    ctx = NS(identity=None, store=NS(_ws="ws_anyone"), run={})
    os.environ["CLIP_UAT_CODE"] = "s3cret-code"
    os.environ["CLIP_UAT_ADMINS"] = "ws_admin"
    try:
        # With a code set, the code opens the page - from any workspace - and nothing else does.
        assert F["_uat_admin"](ctx, {"code": "s3cret-code"})
        assert not F["_uat_admin"](ctx, {"code": "wrong"})
        assert not F["_uat_admin"](ctx, {})
        assert not F["_uat_admin"](NS(identity=None, store=NS(_ws="ws_admin"), run={}), {})
    finally:
        os.environ.pop("CLIP_UAT_CODE", None); os.environ.pop("CLIP_UAT_ADMINS", None)
