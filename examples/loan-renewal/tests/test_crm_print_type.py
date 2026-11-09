"""A Finacle CRM print saved per party is an exposure print, not a system check.

UAT 9 Nov (Nithyalakshmi B8, 0913698): four of the pack's six "Finacle CRM - <party>.pdf"
files were classified `screening`, so the owners' cards never reached Group Exposure.
The classifier's name override sits inline in a long async function; its two patterns
are lifted out of src/agent.py by the comment that introduces them.
"""
import pathlib
import re

AGENT = pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py"


def _patterns():
    src = AGENT.read_text(encoding="utf-8")
    at = src.index("The bank's Finacle CRM print saved per party")
    block = src[at:src.index('dt = "bank_exposure"', at)]
    pats = re.findall(r're\.search\(r"([^"]+)"', block)
    assert len(pats) == 2, pats
    return pats


def _to_exposure(name):
    crm, syscheck = _patterns()
    return bool(re.search(crm, name, re.IGNORECASE)) and not re.search(syscheck, name, re.IGNORECASE)


def test_finacle_crm_prints_are_exposure():
    for n in ("Finacle CRM - Mosina Begum.pdf", "Finacle CRM - M Three Building Materials.pdf",
              "CRM_Report_2058969_04082026.pdf", "Cxm Exp report Odbiif.pdf"):
        assert _to_exposure(n), n


def test_system_checks_and_other_names_stay():
    for n in ("0913698_SystemCheck.docx", "System Checks - Finacle CRM.docx", "Certificate of Incorporation.pdf",
              "CBRB Checks(2026_11_04_10_26_13)(TWC-0001015570-SS).docx", "Trade Licence.pdf"):
        assert not _to_exposure(n), n
