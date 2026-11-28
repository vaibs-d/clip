"""UAT 25 Nov: an email was classified 'CLR - Credit Rating' at 92%. An email that only
talks about the rating ('CLR 5 approved') is correspondence; it is the rating only when
something it carries is the rating report. The type is corrected and the score drops
to Low so the analyst checks it. Made-up text.

The helpers are lifted out of src/agent.py by name so this runs without the rya runtime.
"""
import ast
import pathlib
import re

AGENT = pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py"
WANT = {"_RATING_REPORT", "_EMAIL_HEAD", "_email_not_rating"}


def _load():
    tree = ast.parse(AGENT.read_text(encoding="utf-8"))
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in WANT)
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in WANT for t in n.targets))]
    ns = {"re": re}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(AGENT), "exec"), ns)
    return ns


NS = _load()
no = NS["_email_not_rating"]
BODY = "Subject: Renewal - Desert Lark Labels LLC\nFrom: RM\n\nDear team, the CLR 5 rating is approved. Regards"


def test_email_about_the_rating_is_not_the_rating():
    assert no(BODY, [])
    assert no(BODY, [("Call notes.pdf", "Site visit on 3 Oct. Stock levels fine.")])


def test_email_carrying_the_rating_report_stays_rating():
    assert not no(BODY, [("CLR 5 - Desert Lark MRA 2026.pdf", "Obligor details")])
    assert not no(BODY, [("report.pdf", "Moody's Risk Analyst - Obligor Risk Rating 5")])


def test_unreadable_attachment_leaves_the_model_call():
    assert not no(BODY, [("scan001.pdf", None)])


def test_not_an_email_is_left_alone():
    assert not no(None, [])


def test_pdf_print_of_an_email_is_recognised():
    head = NS["_EMAIL_HEAD"]
    assert head.search("From: A Person\nSent: Monday, 3 November 2026 10:02\nTo: Credit\nSubject: CLR 5\n\nHi")
    assert not head.search("MOODY'S RISK ANALYST\nObligor: Desert Lark Labels LLC\nRating: 5")
