"""UAT theme 7 (bug tracker, 26-27 Oct 2026): extraction-side fixes that only
apply to documents classified / extracted after deploy. The browser-side fixes
are in group_exposure.test.js.

The agent.py helpers under test are lifted out by name, as in test_doc_names.py.
"""
import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")


def _agent_funcs(*names):
    tree = ast.parse(SRC)
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    ns = {"re": re, "_DOC_ALIAS_EQUIV": {}, "_CUSTOM_DOC_PREFIX": "custom__"}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns


F = _agent_funcs("_commit_doc_types", "_equiv_doc_types", "_is_custom_doc_type", "_looks_like")


def test_top_five_lists_feed_the_buyer_supplier_extractor():
    # Nuwan 3p: 'TOP 5 CUSTOMERS - LOCAL.pdf' classified as an invoice.
    for name in ["TOP 5 CUSTOMERS - LOCAL.pdf", "TOP 5 SUPPLIERS - OVERSEAS.pdf",
                 "Top 5 customers and suppliers.pdf",
                 "Buyer Supplier list.pdf"]:
        assert "buyer_supplier" in F["_commit_doc_types"]("invoice", name), name


def test_invoices_stay_invoices():
    assert "buyer_supplier" not in F["_commit_doc_types"]("invoice", "1. Order for 45 Sealion 06.pdf")
    assert "buyer_supplier" not in F["_commit_doc_types"]("invoice", "Tax Invoice 2231.pdf")


def test_cbrb_prompt_asks_each_partys_own_classification():
    # Pradeep 18: a partner's own consolidated page prints his classification.
    assert "Lowest F.Classification" in SRC


def test_id_prompt_reads_the_sponsor_off_the_emirates_id():
    # Lalitha 9: the EID's employer / sponsor line.
    assert "employer / sponsor line" in SRC


if __name__ == "__main__":
    for k, fn in list(globals().items()):
        if k.startswith("test_"):
            fn()
            print("ok", k)
