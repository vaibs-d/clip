"""UAT 13 / 16 Nov: a partner's or guarantor's document filed under the borrower, and
the borrower's own papers (AECB, CMR, statements, licence) filed under its guarantor,
with the owner name on the page plainly the other party's. The classify step now
follows the name when it clearly matches one declared party, and leaves anything less
clear to the model's call and the page's 'check party' flag. Made-up names.

The helpers are lifted out of src/agent.py by name so this runs without the rya runtime.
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
ROSTER = {"borrower": "Falcon Ridge Medical Supplies", "guarantorNames": "Omar Khalid Haddad; Sara Lee Tan",
          "relatedPartyNames": "Falcon Ridge Pharmacy Store"}


def test_borrower_paper_filed_under_the_guarantor_goes_to_the_borrower():
    assert party(ROSTER, "Falcon Ridge Medical Supplies", None, "guarantor") == "borrower"
    assert party(ROSTER, "FALCON RIDGE MEDICAL SUPPLIES L.L.C", None, "guarantor") == "borrower"


def test_guarantor_paper_filed_under_the_borrower_goes_to_the_guarantor():
    assert party(ROSTER, "OMAR KHALID HADDAD", None, "borrower") == "guarantor"
    assert party(ROSTER, "Sara Lee Tan", None, "borrower") == "guarantor"


def test_unclear_names_keep_the_model_call():
    # Not a declared party: stays where the model put it (the page flags it).
    assert party(ROSTER, "Ravi Menon", None, "borrower") == "borrower"
    # Part of a guarantor's name only: not a clear match.
    assert party(ROSTER, "Omar Haddad", None, "borrower") == "borrower"
    # The guarantor's own paper stays the guarantor's.
    assert party(ROSTER, "Omar Khalid Haddad", None, "guarantor") == "guarantor"


def test_a_name_declared_twice_is_left_alone():
    # The borrower's name is also a declared co-borrower / corporate guarantor's.
    r = {**ROSTER, "coBorrowerNames": "Falcon Ridge Medical Supplies"}
    assert party(r, "Falcon Ridge Medical Supplies", None, "coborrower") == "coborrower"
    r = {**ROSTER, "corpGuarantorNames": "Omar Khalid Haddad"}
    assert party(r, "Omar Khalid Haddad", None, "borrower") == "borrower"
