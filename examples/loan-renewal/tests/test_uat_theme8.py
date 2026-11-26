"""UAT theme 8 (classification), 27 Oct 2026.

- Lalitha, case 9316628: co-borrower and PG documents were not identified when
  the parties were declared by CIF instead of by name.
- Lalitha: borrower documents (its own AECB among them) filed as a related
  entity's - the related-party rule ran with no borrower declared by name, and
  an abbreviated company name read as a different company.
- Lalitha: RB5 checks classified under Dedupe; a re-run moved 'CBRB Checks(...)'
  files from cbrb to screening.
- Lalitha: a corporate tax payment classified under VAT.
- Mustufa, case 9306450: Outstanding Reports belong to the "Outstanding /
  Turnover Report" type.

The helpers are lifted out of src/agent.py by name so this runs without the rya
runtime installed (agent.py imports it at module level).
"""
import ast
import pathlib
import re

AGENT = pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py"
WANT = {"_CORP_WORDS", "_ent_tokens", "_looks_corporate", "_tok_same", "_same_entity",
        "_cif_key", "_roster_names", "_CIF_ONLY", "_declared_cifs", "_roster_cifs", "_roster_party",
        "_rb5_folder_type", "_DOC_ALIAS_EQUIV", "_equiv_doc_types", "_looks_like",
        "_commit_doc_types", "CLASSIFY_DOC_HINTS"}


def _load():
    tree = ast.parse(AGENT.read_text(encoding="utf-8"))
    keep = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in WANT:
            keep.append(node)
        elif isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id in WANT for t in node.targets):
            keep.append(node)
    ns = {"re": re, "_is_custom_doc_type": lambda d: str(d).startswith("custom__")}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(AGENT), "exec"), ns)
    return ns


NS = _load()
party = NS["_roster_party"]
same = NS["_same_entity"]
folder = NS["_rb5_folder_type"]
commit = NS["_commit_doc_types"]


def test_declared_cif_names_the_party():
    roster = {"borrower": "Alpha Trading LLC", "coBorrowerNames": "CIF 0933531",
              "guarantorNames": "CIF 9953804"}
    # The co-borrower's licence, printing the declared CIF with a leading zero dropped.
    assert party(roster, "Beta Contracting LLC", "933531", "related") == "coborrower"
    # A guarantor's personal AECB printing the declared CIF.
    assert party(roster, "John Smith", "9953804", "borrower") == "guarantor"
    # CIFs the browser attached to names arrive in roster['cifs'].
    roster2 = {"borrower": "Alpha Trading LLC", "coBorrowerNames": "Beta Contracting LLC",
               "cifs": {"coBorrowerNames": {"Beta Contracting LLC": "0933531"}}}
    assert party(roster2, "BETA CONTG", "933531", "related") == "coborrower"


def test_borrower_paper_printing_a_coborrower_cif_stays_borrower():
    roster = {"borrower": "Alpha Trading LLC", "coBorrowerNames": "CIF 204455"}
    assert party(roster, "Alpha Trading L.L.C", "933531", "borrower") == "borrower"


def test_case_cif_on_a_person_does_not_make_them_borrower():
    roster = {"borrower": "Alpha Trading LLC", "caseCif": "123456"}
    assert party(roster, "John Smith", "123456", "guarantor") == "guarantor"
    # A company printing the case CIF is the borrower, whatever spelling it uses.
    assert party(roster, "ATL Enterprises LLC", "123456", "related") == "borrower"


def test_no_borrower_name_never_forces_related():
    # Only a co-borrower named: the borrower's own CMR used to become 'related'.
    roster = {"coBorrowerNames": "Beta Contracting LLC"}
    assert party(roster, "Alpha Trading LLC", "", "borrower") == "borrower"
    # Borrower declared by CIF only: same.
    roster = {"borrower": "CIF 123456", "coBorrowerNames": "Beta Contracting LLC"}
    assert party(roster, "Alpha Trading LLC", "", "borrower") == "borrower"


def test_cif_only_coborrower_leaves_unprinted_cif_documents_alone():
    roster = {"borrower": "Alpha Trading LLC", "coBorrowerNames": "CIF 204455"}
    assert party(roster, "Beta Contracting LLC", "", "borrower") == "borrower"


def test_sister_company_still_related():
    roster = {"borrower": "Al Qamari Metal Industries LLC"}
    assert party(roster, "Al Qamari Electromechanical LLC", "", "borrower") == "related"
    roster["corpGuarantorNames"] = "Al Qamari Electromechanical LLC"
    assert party(roster, "Al Qamari Electromechanical L.L.C", "", "related") == "corp_guarantor"


def test_abbreviated_name_is_the_same_company():
    assert same("Al Qamari Metal Industries LLC", "AL QAMARI METAL IND. L.L.C")
    assert same("Winter Crescent Trading LLC", "Winter Crescent General Trading L.L.C.")
    assert same("Alpha & Sons Trading", "Alpha and Sons Trading LLC")
    # Sister companies that differ by one word, and near-spellings, stay apart.
    assert not same("Star Building Contracting LLC", "Star Steel Contracting LLC")
    assert not same("Al Muna Trading", "Al Mas Trading")
    assert not same("Al Qamari Metal Industries", "Al Qamari Electromechanical")
    roster = {"borrower": "Al Qamari Metal Industries LLC"}
    assert party(roster, "AL QAMARI METAL IND. L.L.C", "", "borrower") == "borrower"


def test_cbrb_checks_folder_is_not_dedupe():
    ss = "CBRB Checks(2026_10_12_10_11_12)(TWC-0123456 SS.docx)"
    bo = "CBRB Checks(2026_10_12_10_11_12)(BO-ALMADAR GENERAL TRADING FZE.pdf)"
    enc = "CBRB Checks(2026_10_12_10_11_12)(ENC1778175115808).pdf"
    assert folder("screening", ss) == "cbrb"
    assert folder("screening", bo) == "cbrb"
    assert folder("screening", enc) == "rb5"
    assert folder("screening", "RB5 Checks - Alpha.pdf") == "cbrb"
    # Other types, and named system checks / ALOC / EMCR in that folder, are kept.
    assert folder("cbrb", ss) == "cbrb"
    assert folder("bank_exposure", bo) == "bank_exposure"
    assert folder("screening", "CBRB Checks(2026_10_12_10_11_12)(123456_SystemCheck.docx)") == "screening"
    assert folder("screening", "CBRB Checks(2026_10_12_10_11_12)(ALOC clearance.pdf)") == "screening"
    assert folder("screening", "DEDUPE(2026_10_12_10_11_12)(ENC1778175115808).pdf") == "screening"
    # The commit rule agrees: every CBRB Checks file feeds the CBRB extractor.
    for n in (ss, bo, enc):
        assert "cbrb" in commit("screening", n)


def test_hints_agree_on_the_cbrb_checks_folder():
    h = NS["CLASSIFY_DOC_HINTS"]
    assert "CBRB Checks" in h["cbrb"] and "CBRB Checks" in h["screening"]
    assert "CHECKLIST" in h["aecb_consent"] and "`screening`" in h["aecb_consent"]
    assert "Corporate Tax" in h["vat_returns"] and "`corporate_tax`" in h["vat_returns"]


def test_corporate_tax_payment_is_not_vat():
    assert "vat_returns" not in commit("corporate_tax", "FTA CT Payment receipt.pdf")
    assert "vat_returns" not in commit("corporate_tax", "FTA Corporate Tax payment.pdf")
    assert "corporate_tax" in commit("vat_returns", "CT Payment LLC.pdf")
    # A VAT file from the FTA still feeds the VAT extractor.
    assert "vat_returns" in commit("financials", "FTA VAT 201 Q2.pdf")
    assert "vat_returns" in commit("financials", "fta export.xlsx")


def test_outstanding_report_feeds_the_outstanding_turnover_type():
    assert "turnover_report" in commit("bank_exposure", "Outstanding Report TWC.pdf")
    assert "turnover_report" in commit("bank_exposure", "OS REPORT LC.pdf")
    assert "turnover_report" not in commit("bank_exposure", "CER_Alpha.pdf")


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
    print(f"ok test_uat_theme8: {n} tests")
