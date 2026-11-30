"""UAT 11 Nov (Lumora Lighting, 9011441): a co-borrower was also declared as a
related party and a corporate guarantor, as the bank's forms list every sister
concern. The classifier split its papers across the three roles, and its bank
statements, VAT returns, tenancy and MOL were filed as a related party's. A paper
whose subject is exactly a declared co-borrower's name is the co-borrower's.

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
# The borrower and one co-borrower share a legal name (two emirates, two CIFs).
ROSTER = {"borrower": "Acme Lighting Trading L.L.C",
          "coBorrowerNames": "Acme Lighting Trading L.L.C; Beta Lighting Trading L.L.C",
          "cifs": {"coBorrowerNames": {"Acme Lighting Trading L.L.C": "2700001"}},
          "caseCif": "2500001",
          "relatedPartyNames": "Gamma Contracting LLC; Beta Lighting Trading LLC; Acme Lighting Trading LLC Branch of Abu Dhabi 1",
          "corpGuarantorNames": "Acme Lighting Trading LLC - Branch of Abu Dhabi 1; Beta Lighting Trading LLC",
          "guarantorNames": "John Doe"}


def test_a_co_borrower_also_listed_as_related_keeps_its_papers():
    assert party(ROSTER, "Beta Lighting Trading LLC", None, "related") == "coborrower"
    assert party(ROSTER, "BETA LIGHTING TRADING L.L.C", None, "related") == "coborrower"


def test_a_co_borrower_also_listed_as_corporate_guarantor_keeps_its_papers():
    assert party(ROSTER, "Beta Lighting Trading LLC", None, "corp_guarantor") == "coborrower"


def test_the_branch_guarantor_stays_a_guarantor():
    assert party(ROSTER, "Acme Lighting Trading LLC - Branch of Abu Dhabi 1", None, "corp_guarantor") == "corp_guarantor"


def test_a_plain_related_party_stays_related():
    assert party(ROSTER, "Gamma Contracting LLC", None, "related") == "related"


def test_the_same_name_co_borrower_is_told_apart_by_its_cif():
    assert party(ROSTER, "Acme Lighting Trading L.L.C", "2700001", "borrower") == "coborrower"
    assert party(ROSTER, "Acme Lighting Trading L.L.C", "2500001", "borrower") == "borrower"


def test_the_borrower_name_is_never_moved_to_the_co_borrower_without_a_cif():
    assert party(ROSTER, "Acme Lighting Trading L.L.C", None, "related") == "related"


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
    print("ok test_coborrower_also_related")
