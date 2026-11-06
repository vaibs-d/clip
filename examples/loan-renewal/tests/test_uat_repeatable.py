"""UAT 6 Nov (Nuwan, Ruwani): one pack gives one LA, and the workbook's own cells."""
import ast, hashlib, json, os, re, zipfile, io

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")
_tree = ast.parse(open(os.path.join(SRC, "agent.py"), encoding="utf8").read())
WANT = {"_ent_tokens", "_tok_same", "_same_entity", "_filename_party", "_read_memo_version", "_read_memo_key",
        "_memo_get", "_memo_put", "_memo_claim"}
NS = {"re": re, "json": json, "hashlib": hashlib, "__file__": os.path.join(SRC, "agent.py"), "_READ_MEMO_VERSION": ""}
for n in _tree.body:
    if isinstance(n, ast.FunctionDef) and n.name in WANT:
        exec(compile(ast.Module([n], []), "agent", "exec"), NS)


def test_sister_company_is_not_the_borrower():
    same = NS["_same_entity"]
    assert not same("ALPHA GENERAL TRADING - L.L.C", "ALPHA CONTRACTING - L L C")
    assert same("ALPHA GENERAL TRADING LLC", "ALPHA LLC")
    assert same("ALPHA CONTRACTING LLC", "ALPHA CONTRACTING - L L C")
    assert same("ALPHA GENERAL TRADING LLC", "ALPHA GENERAL TRADING LLC Branch 1")


def test_file_name_states_the_party():
    fp = NS["_filename_party"]
    assert fp("d. TL_Borrower_Alpha.pdf") == "borrower"
    assert fp("BBGCMR_Co-Borrower.pdf") == "coborrower"
    assert fp("EMCR BORROWER.pdf") == "borrower"
    assert fp("VAT Return.pdf") == ""


def test_memo_key_follows_bytes_and_question():
    key = NS["_read_memo_key"]
    assert key("x", b"a", p=1) == key("x", b"a", p=1)
    assert key("x", b"a", p=1) != key("x", b"b", p=1)
    assert key("x", b"a", p=1) != key("x", b"a", p=2)


def test_nil_row_totals():
    import sys
    sys.path.insert(0, SRC)
    import sme_la as la
    out = la.nil_row_totals({"D183": 380, "F183": 0, "D184": "Nil", "F184": "Nil", "E184": "Nil", "G184": "Nil",
                             "D185": 100, "F185": "Nil"})
    assert "H183" not in out
    assert out["H184"] == "Nil" and out["I184"] == "Nil"
    assert out["H185"] == 100


def test_leading_zero_stays_text():
    import sys
    sys.path.insert(0, SRC)
    import la_workbook as wb
    w = wb.Workbook.__new__(wb.Workbook)
    w._date_styles = set()
    xml = w._cell_xml("D343", None, "0824526")
    assert "inlineStr" in xml and "0824526" in xml
    assert 't="inlineStr"' not in w._cell_xml("D344", None, "824526")


def test_first_stored_read_wins():
    """Two reads of the same bytes: both get the first answer, so run 1 and run 2 match."""
    store = {}

    def fake_exec(sql, params=(), fetch=False):
        if sql.startswith("SELECT"):
            return [(store[params[0]],)] if params[0] in store else []
        if "DO NOTHING" in sql:
            store.setdefault(params[0], params[1])
        else:
            store[params[0]] = params[1]
        return None
    from datetime import datetime, timezone
    NS.update(_exec=fake_exec, datetime=datetime, timezone=timezone)
    claim = NS["_memo_claim"]
    assert claim("k", {"data": {"a": 1}})["data"] == {"a": 1}
    assert claim("k", {"data": {"a": 2}})["data"] == {"a": 1}
    # The RM's Retry is a new answer.
    assert claim("k", {"data": {"a": 3}}, force=True)["data"] == {"a": 3}
    assert claim("k", {"data": {"a": 4}})["data"] == {"a": 3}

