"""An invoice list's lines are read so the page can age them (UAT 10 Nov, Pradeep 23).

The reader still returns no buckets for a list - it does not invent an ageing - but it
returns each line's date, due date, printed age and amount; the page ages them against
the list's own as-at date and only when they add up to its total.
"""
import pathlib
import re

SRC = (pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py").read_text(encoding="utf-8")


def test_schema_has_invoice_lines():
    block = SRC[SRC.index('"receivables_ageing": {'):SRC.index('"stock_statement": {')]
    assert '"invoices"' in block
    for f in ("date", "due_date", "age_days", "amount_aed"):
        assert re.search(r'"%s": \{\}' % f, block), f


def test_prompt_asks_for_lines_not_buckets():
    i = SRC.index("INVOICE LISTS:")
    tail = SRC[i:i + 900]
    assert "return `buckets` empty" in tail
    assert "do not invent buckets from the dates" in tail
    assert "`invoices`" in tail and "`age_days`" in tail
