"""UAT 7 Nov (Lily Oilfield Supplies, 9954357): the RM declared the borrower's Abu
Dhabi branch as a corporate guarantor. Its name is the borrower's plus "Branch of
Abu Dhabi", and the borrower's own AECB, CMR, CT return and facility letter were
filed under the branch. A paper whose subject is exactly the borrower's name, and
no guarantor's, is the borrower's.

The helpers are lifted out of src/agent.py by name so this runs without the rya
runtime installed (agent.py imports it at module level).
"""
import ast
import pathlib
import re

AGENT = pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py"
WANT = {"_roster_names", "_CIF_ONLY", "_CORP_WORDS", "_ent_tokens", "_looks_corporate", "_tok_same",
        "_same_entity", "_cif_key", "_declared_cifs", "_roster_cifs", "_roster_party"}


def _load():
    tree = ast.parse(AGENT.read_text(encoding="utf-8"))
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in WANT)
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in WANT for t in n.targets))]
    ns = {"re": re}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(AGENT), "exec"), ns)
    return ns


party = _load()["_roster_party"]
ROSTER = {"borrower": "Acme Oilfield Supplies LLC", "corpGuarantorNames": "Acme Oilfield Supplies LLC Branch of Abu Dhabi",
          "guarantorNames": "John Doe"}


def test_borrower_paper_under_its_branch_goes_to_the_borrower():
    assert party(ROSTER, "ACME OILFIELD SUPPLIES L.L.C", None, "corp_guarantor") == "borrower"


def test_the_branch_paper_stays_with_the_branch():
    assert party(ROSTER, "ACME OILFIELD SUPPLIES LLC BRANCH OF ABU DHABI", None, "corp_guarantor") == "corp_guarantor"


def test_a_guarantor_declared_under_the_borrower_name_is_left_alone():
    r = {**ROSTER, "corpGuarantorNames": "Acme Oilfield Supplies LLC"}
    assert party(r, "Acme Oilfield Supplies LLC", None, "corp_guarantor") == "corp_guarantor"


def test_another_company_is_untouched():
    assert party(ROSTER, "Beta Holdings LLC", None, "corp_guarantor") == "corp_guarantor"


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("ok test_branch_guarantor_party")
