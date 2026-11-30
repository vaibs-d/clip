"""A VAT payment receipt that prints no tax period is still read: one row with the
amount paid and the payment date, so the page can date the return with that tax.
Before, such receipts came back empty and only their TRN was kept."""
import os, re

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = open(os.path.join(HERE, "..", "src", "agent.py"), encoding="utf8").read()


def _vat_prompt():
    i = SRC.index('EXTRACTION_PROMPTS = {')
    j = SRC.index('"vat_returns": "', i)
    k = SRC.index('_AED_UNITS,', j)
    return re.sub(r'"\s*\n\s*"', '', SRC[j:k])


def test_receipt_without_period_is_a_row():
    p = _vat_prompt()
    assert "does not print the tax period is still one row" in p
    assert "`period` null" in p and "`paid_on` = the payment date" in p
    assert "never an empty array for a receipt" in p


def test_receipt_is_not_told_to_return_empty():
    p = _vat_prompt()
    assert "neither a VAT return nor a VAT payment receipt, return an empty array" in p
    assert "If this document is not a VAT return, return an empty array" not in p
