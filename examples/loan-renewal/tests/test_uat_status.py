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
    ns = {"re": re, "json": json}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns


F = _agent_funcs("_uat_cif", "_uat_cells", "_uat_judge")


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
    # Not fixed, or no stored case: nothing to retest.
    assert j({"status": "Leave as manual", "cells": ["A29"]}, base, now)["r"] == "na"
    assert j({"status": "Fixed", "cells": ["A29"]}, None, now)["r"] == "nocase"
    assert j({"status": "Fixed", "cells": ["A29"]}, base, {"error": "boom"})["r"] == "error"
