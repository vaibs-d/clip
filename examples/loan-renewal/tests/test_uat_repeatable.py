"""UAT 6 Nov (Nuwan, Ruwani): one pack gives one LA, and the workbook's own cells."""
import ast, hashlib, json, os, pathlib, re, zipfile, io

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")
_tree = ast.parse(open(os.path.join(SRC, "agent.py"), encoding="utf8").read())
WANT = {"_ent_tokens", "_tok_same", "_same_entity", "_filename_party", "_read_memo_version", "_read_memo_key",
        "_memo_get", "_memo_put", "_memo_claim", "_read_fingerprint"}
NS = {"re": re, "json": json, "hashlib": hashlib, "__file__": os.path.join(SRC, "agent.py"), "ast": ast, "Path": pathlib.Path, "_READ_ROOTS": ("_extract_unit_impl",), "_READ_SIBLINGS": (), "_READ_MEMO_VERSION": ""}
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



# ---- stored reads survive a release that does not change how a document is read ----

_FP_SRC = '''
PROMPTS = {"a": "read this"}
PROMPTS["a"] += " carefully"
_UNUSED = 1
def _helper(x):
    return x + 1
def _extract_unit_impl(p):
    # how a unit is read
    return _helper(PROMPTS["a"])
def _classify_one(p):
    return 1
def _classify_read(p):
    return 2
def _narrative():
    return "composed after the read"
'''


def _fp(src, sibs=()):
    tree = ast.parse(open(os.path.join(SRC, "agent.py"), encoding="utf8").read())
    keep = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name == "_read_fingerprint")
            or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "_READ_ROOTS")]
    ns = {"ast": ast, "hashlib": hashlib}
    exec(compile(ast.Module(keep, []), "agent", "exec"), ns)
    return ns["_read_fingerprint"](src, sibs)


def test_comments_and_unrelated_code_keep_the_stored_reads():
    base = _fp(_FP_SRC)
    assert _fp(_FP_SRC.replace("# how a unit is read", "# reworded")) == base
    assert _fp(_FP_SRC.replace("composed after the read", "reworded narrative")) == base
    assert _fp(_FP_SRC.replace("_UNUSED = 1", "_UNUSED = 2")) == base
    assert _fp(_FP_SRC + "\ndef _new_feature():\n    return 3\n") == base


def test_anything_a_read_reaches_reads_afresh():
    base = _fp(_FP_SRC)
    assert _fp(_FP_SRC.replace("read this", "read that")) != base              # a prompt
    assert _fp(_FP_SRC.replace('" carefully"', '" closely"')) != base          # a later += to it
    assert _fp(_FP_SRC.replace("x + 1", "x + 2")) != base                      # a helper on the answer
    assert _fp(_FP_SRC.replace("return 2", "return 9")) != base                # the classifier
    assert _fp(_FP_SRC, ["module beside it"]) != _fp(_FP_SRC, ["changed"])     # what prepares a document


def test_the_live_read_code_is_reached_by_the_fingerprint():
    # The steps that shape a stored read must stay inside what is fingerprinted.
    source = open(os.path.join(SRC, "agent.py"), encoding="utf8").read()
    for name in ("_overlay_prior_exact", "_prior_exact_figures", "read_prior_la_workbook", "read_portfolio_la",
                 "read_account_performance", "_xl_read_xlsx", "EXTRACTION_PROMPTS", "EXTRACTION_SCHEMAS"):
        base = _fp(source)
        if name.isupper():
            assert _fp(source + f'\n{name}["__probe__"] = "x"\n') != base, name
        else:
            assert _fp(source + f"\ndef {name}(*a):\n    return None\n") != base, name


# ---- two lines of a BBG CMR, read from its text ------------------------------------

def _cmr(text):
    tree = ast.parse(open(os.path.join(SRC, "agent.py"), encoding="utf8").read())
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_cmr_exact_fields"]
    ns = {"re": re}
    exec(compile(ast.Module(keep, []), "agent", "exec"), ns)
    return ns["_cmr_exact_fields"](text)


def test_cmr_sector_and_margin_are_read_as_printed():
    got = _cmr("Industry Subsegment: CONSTN-GEN CONTRACTORS-\nCOMMERC\nCIF Opened Date: 21-09-2011\n"
               "Fixed Deposit/Margin/DSRA: 82,982.45 Outward Cheque Return")
    assert got == {"sector": "CONSTN-GEN CONTRACTORS-COMMERC", "cmr_cash_margin_aed": 82982.45}


def test_cmr_keeps_a_spaced_dash_and_a_zero_margin():
    got = _cmr("Industry Subsegment: SERVICES - BUSINESS CIF Opened Date: 1\nFixed Deposit/Margin/DSRA: 0.00")
    assert got == {"sector": "SERVICES - BUSINESS", "cmr_cash_margin_aed": 0.0}


def test_cmr_blank_or_other_documents_say_nothing():
    assert _cmr("Industry Subsegment:  CIF Opened Date: 1") == {}
    assert _cmr("Customer Exposure Report for: 9814593") == {}
    assert _cmr("") == {} and _cmr(None) == {}
