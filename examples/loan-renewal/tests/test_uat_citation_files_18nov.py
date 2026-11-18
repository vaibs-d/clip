"""UAT 18 Nov review: a citation the model wrote with a stand-in for the file name
('(aecb docType)') names the real file, so the source opens."""
import ast, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
_tree = ast.parse(open(os.path.join(HERE, "..", "src", "agent.py"), encoding="utf8").read())
NS = {"re": re}
for n in _tree.body:
    name = getattr(n, "name", None) or (n.targets[0].id if isinstance(n, ast.Assign)
                                         and isinstance(n.targets[0], ast.Name) else None)
    if name in {"_DOCTYPE_STANDIN", "fix_standin_sources"}:
        exec(compile(ast.Module([n], []), "agent", "exec"), NS)
fix = NS["fix_standin_sources"]

BY_DOC = {
    "aecb": [{"file": "AECB NEBULA.pdf", "data": {"credit_score": 626}},
             {"file": "AECB NEBULA.pdf", "data": {"by_party": []}}],
    "screening": [{"file": "SystemCheck.docx", "data": {"blacklist_status": "Not listed"}},
                  {"file": "Optional.pdf", "data": {"firco_status": "Clear"}}],
}


def test_one_file_of_the_type_is_named():
    out = fix("626 [source: AECB Credit Report (aecb docType).credit_score @ p1-19]", BY_DOC)
    assert out == "626 [source: AECB Credit Report (AECB NEBULA.pdf).credit_score @ p1-19]"
    # The underscore spelling the model also writes.
    assert "(AECB NEBULA.pdf).by_party" in fix("[source: AECB (aecb_docType).by_party]", BY_DOC)


def test_several_files_take_the_one_that_holds_the_field():
    out = fix("[source: Dedupe (screening docType).firco_status @ p1-1]", BY_DOC)
    assert "(Optional.pdf).firco_status" in out


def test_a_field_several_files_hold_is_not_guessed():
    by = {"cbrb": [{"file": "CBRB A.pdf", "data": {"ofac_status": "Clear"}},
                   {"file": "CBRB B.pdf", "data": {"ofac_status": "Clear"}}]}
    s = "[source: CBRB (cbrb docType).ofac_status]"
    assert fix(s, by) == s


def test_the_cited_pages_settle_which_file():
    by = {"cbrb": [{"file": "CBRB A.pdf", "source": "p1-1", "data": {"ofac_status": "Clear"}},
                   {"file": "CBRB B.pdf", "source": "p1-2", "data": {"ofac_status": "Pending"}},
                   {"file": "CBRB C.pdf", "source": "p1-1", "data": {"other": 1}}]}
    out = fix("Pending [source: CBRB (cbrb docType).ofac_status @ p1-2 - Match table]", by)
    assert out == "Pending [source: CBRB (CBRB B.pdf).ofac_status @ p1-2 - Match table]"
    # Two files hold the field at the same pages: not guessed.
    by["cbrb"][2]["data"] = {"ofac_status": "Clear"}
    s = "[source: CBRB (cbrb docType).ofac_status @ p1-1]"
    assert fix(s, by) == s


def test_unsettled_stays_as_written():
    for s in ("[source: Dedupe (screening docType).probe_status @ p1-1]",   # no file holds it
              "[source: Dedupe (screening docType)]",                       # no field, two files
              "[source: WPS (wps_docType).employee_count]",                 # no such file read
              "[source: AECB (AECB NEBULA.pdf).credit_score]"):             # already a file
        assert fix(s, BY_DOC) == s


if __name__ == "__main__":
    for _k, _f in list(globals().items()):
        if _k.startswith("test_"):
            _f()
    print("citation-files-ok")
