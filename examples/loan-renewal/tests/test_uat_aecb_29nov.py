"""UAT 29 Nov, AECB theme: the bureau read asks for each party's overdue amount and its
telecom / utility outstanding, and each contract's overdue amount. Needs a re-read of the
AECB files; the C237 rendering is covered by tests/uat_aecb_29nov.test.js."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import agent  # noqa: E402


def _schema():
    return agent.EXTRACTION_SCHEMAS["aecb"]["properties"]


def test_party_schema_has_overdue_and_telecom():
    party = _schema()["parties"]["items"]["properties"]
    assert "overdue_amount_aed" in party
    assert "telecom_outstanding_aed" in party


def test_contract_schema_has_overdue():
    assert "overdue_amount_aed" in _schema()["providers"]["items"]["properties"]


def test_prompt_asks_for_both_and_keeps_telecom_out_of_providers():
    p = agent.EXTRACTION_PROMPTS["aecb"]
    assert "`overdue_amount_aed`" in p
    assert "`telecom_outstanding_aed`" in p
    low = p.lower()
    assert "not credit providers" in low and "never sum" in low
