"""UAT 3 Nov (Mustufa 1, case 9874995): an MOA filed under a personal guarantor.

The handwritten MOA's one page is the notary attestation, naming only the partner
who signed, so the model tagged it to him. A licence / MOA / AOA is a company's
paper: tagged to a person, it goes to the declared borrower.

The helpers are lifted out of src/agent.py by name so this runs without the rya
runtime installed (agent.py imports it at module level).
"""
import ast
import pathlib
import re

AGENT = pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py"
WANT = {"_roster_names", "_CIF_ONLY", "_constitution_party"}


def _load():
    tree = ast.parse(AGENT.read_text(encoding="utf-8"))
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in WANT)
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in WANT for t in n.targets))]
    ns = {"re": re}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(AGENT), "exec"), ns)
    return ns


fix = _load()["_constitution_party"]
ROSTER = {"borrower": "P Q R S DIGITAL SOLUTIONS TRADING LLC", "coBorrowerNames": "CMYK PRINT SOLUTIONS",
          "guarantorNames": "KAMAL MOHAMED ABDALLAH ALI; Mohamed Ahmed Wael Aly Shalaby"}


def test_moa_under_a_person_goes_to_the_borrower():
    assert fix("trade_licence", "guarantor", "KAMAL MOHAMED ABDALLAH ALI", ROSTER) == \
        ("borrower", "P Q R S DIGITAL SOLUTIONS TRADING LLC")


def test_company_tags_and_other_types_are_untouched():
    assert fix("trade_licence", "coborrower", "CMYK PRINT SOLUTIONS", ROSTER) == ("coborrower", "CMYK PRINT SOLUTIONS")
    assert fix("trade_licence", "corp_guarantor", "X LLC", ROSTER) == ("corp_guarantor", "X LLC")
    assert fix("id", "guarantor", "KAMAL MOHAMED ABDALLAH ALI", ROSTER) == ("guarantor", "KAMAL MOHAMED ABDALLAH ALI")


def test_borrower_declared_by_cif_only_keeps_the_subject():
    assert fix("trade_licence", "guarantor", "A PERSON", {"borrower": "CIF 9874995"}) == ("borrower", "A PERSON")
    assert fix("trade_licence", "guarantor", "A PERSON", None) == ("borrower", "A PERSON")


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
    print("constitution_party: ok")
