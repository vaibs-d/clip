"""A person's passport, Emirates ID or visa is read as an id, never as a trade licence.

UAT call 10 Nov (Pradeep, 9095276): through the id <-> trade_licence alias, 'AASIM-PP
2035.pdf' and 'AASIM-EID 2033.pdf' also got a licence read under the guarantor, and the
classify screen showed an individual with a trade licence. The helpers are lifted out of
src/agent.py by name, as in test_theme7.py.
"""
import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")


def _agent_funcs(*names):
    tree = ast.parse(SRC)
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    alias = next(n for n in tree.body if isinstance(n, ast.Assign)
                 and any(getattr(t, "id", "") == "_DOC_ALIAS_EQUIV" for t in n.targets))
    ns = {"re": re, "_CUSTOM_DOC_PREFIX": "custom__"}
    exec(compile(ast.Module(body=[alias] + keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns


F = _agent_funcs("_commit_doc_types", "_equiv_doc_types", "_is_custom_doc_type", "_looks_like")


def test_personal_ids_are_not_licences():
    for name in ("Constitutional Documents(2026_09_23_22_38_29)(1 AASIM-PP 2035.pdf).pdf",
                 "1.1 AASIM-EID 2033.pdf", "Mr. Said Al Sabir_Visa 2026.pdf",
                 "Mr. Mohannad Ghazaleh_Passport 2027.pdf", "Mohannad Ghazaleh-Residence Visa- 2024-2034.pdf",
                 "Emirates ID - Kamal.jpg"):
        for dt in ("id", "trade_licence"):
            assert F["_commit_doc_types"](dt, name) == ["id"], (dt, name)


def test_licences_keep_both_reads():
    for name in ("2 LE PRISME SOCIETE MARKETING LLC-TL 05-2027.pdf", "2.1 MOA-LPS.pdf",
                 "CME DXB - TRADE LICENSE (31.10.2026).pdf", "Partners PP and TL set.pdf"):
        assert "trade_licence" in F["_commit_doc_types"]("trade_licence", name), name
    assert "trade_licence" in F["_commit_doc_types"]("id", "KYC pack.pdf")
