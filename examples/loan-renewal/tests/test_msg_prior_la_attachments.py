"""UAT 7 Nov (Lily): last year's approval email carried the LA workbook and the
approved structure sheet as attachments. Read only as part of the email, the
structure sheet's covenants went unread (one of three). The LA-like and structure
workbooks attached to a prior-LA email are now read tab by tab as well.

Helpers are lifted out of src/agent.py by name, as in test_prior_exact.py.
"""
import ast
import io
import pathlib
import re
import zipfile
from datetime import datetime, timezone

SRC = (pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py").read_text(encoding="utf-8")
NAMES = {"_pla_txt", "_pla_num", "_pla_date", "_pla_day", "_is_current_cycle_la", "read_prior_la_workbook",
         "_msg_prior_la_attachments", "_approval_email_prior_la", "_xl_open", "_xl_read_xlsx", "_XlCell", "_XlSheet", "_XlBook",
         "_xl_col_letter", "_xl_col_index"}


class _Docprep:
    def __init__(self, atts):
        self.atts = atts

    def msg_attachments(self, blob, max_files=60):
        return self.atts


def _agent(atts):
    keep = [n for n in ast.parse(SRC).body
            if (isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in NAMES)
            or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "_PRIOR_LA_SHEETS")]
    ns = {"re": re, "datetime": datetime, "timezone": timezone, "_sibling": lambda name: _Docprep(atts)}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "agent.py", "exec"), ns)
    return ns


def _pick(atts):
    return _agent(atts)["_msg_prior_la_attachments"]


def _xlsx():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("xl/workbook.xml", "<workbook/>")
    return out.getvalue()


def test_la_and_structure_workbooks_are_picked():
    wb = _xlsx()
    atts = [("image001.png", b"x"), ("CALL REPORT.docx", wb), ("LA.xlsm", wb), ("Structure_Sheet.xlsx", wb),
            ("CLR.pdf", b"%PDF"), ("TWC Renewal Questionnaire.xlsx", wb)]
    assert [fn for fn, _ in _pick(atts)(b"msg")] == ["LA.xlsm", "Structure_Sheet.xlsx"]


def test_no_workbook_attached():
    assert _pick([("CLR.pdf", b"%PDF")])(b"msg") == []


def test_last_years_approval_email_is_the_prior_la():
    typ = _agent([("LA.xlsm", _xlsx())])["_approval_email_prior_la"]
    name = "Limit Application Form(2026_07_20_09_01_07)(Approval 2025.msg).msg"
    assert typ("correspondence", name, b"msg") == "la_prior"
    # This year's approval trail, or an email with no LA attached, stays correspondence.
    assert typ("correspondence", "Approval %d.msg" % datetime.now(timezone.utc).year, b"msg") == "correspondence"
    assert _agent([("CLR.pdf", b"%PDF")])["_approval_email_prior_la"]("correspondence", name, b"msg") == "correspondence"
    assert typ("cmr", name, b"msg") == "cmr"


if __name__ == "__main__":
    test_la_and_structure_workbooks_are_picked()
    test_no_workbook_attached()
    test_last_years_approval_email_is_the_prior_la()
    print("ok test_msg_prior_la_attachments")
