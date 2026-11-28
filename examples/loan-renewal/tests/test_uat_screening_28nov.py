"""UAT 28 Nov, screening theme.

- CBRB exposure: a borrower row nothing was read for is coloured by its confidence in the
  downloaded workbook too, though the cell stays empty (UAT 25 Nov: "if the data cannot be
  captured or validated, the field should be marked as low or medium confidence").
- RB5 classification: one pack's ENC (FIRCO / OFAC) prints in the CBRB Checks folder
  were typed 'RB5 Checklist' and 'RB5 Checks' by the read alone. Every ENC page in that
  folder is the RB5 check (`rb5`), whether the read said screening or cbrb.

The helpers are lifted out of src/agent.py by name (as tests/test_uat_theme8.py does) so
this runs without the rya runtime installed.
"""
import ast
import io
import pathlib
import re
import sys
import zipfile

import pytest

AGENT = pathlib.Path(__file__).resolve().parents[1] / "src" / "agent.py"
WANT = {"_rb5_folder_type", "_looks_like", "_commit_doc_types", "_DOC_ALIAS_EQUIV", "_equiv_doc_types"}


def _load():
    tree = ast.parse(AGENT.read_text(encoding="utf-8"))
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in WANT)
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in WANT for t in n.targets))]
    ns = {"re": re, "_is_custom_doc_type": lambda d: str(d).startswith("custom__")}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(AGENT), "exec"), ns)
    return ns


NS = _load()
folder = NS["_rb5_folder_type"]
commit = NS["_commit_doc_types"]

ENC_A = "CBRB Checks(2026_11_09_10_19_32)(ENC1700000000001.pdf).pdf"
ENC_B = "CBRB Checks(2026_11_09_10_19_32)(ENC1700000000002.pdf).pdf"


def test_enc_pages_in_the_folder_are_one_type():
    # The read typed one ENC page screening and the next cbrb: both are the RB5 check.
    assert folder("screening", ENC_A) == "rb5"
    assert folder("cbrb", ENC_B) == "rb5"
    # The folder spelt with an underscore is the same folder.
    assert folder("cbrb", "CBRB_Checks(2025_07_22_10_42_44)(ENC1700000000003.pdf).pdf") == "rb5"


def test_the_checklist_and_its_screens_stay_cbrb():
    assert folder("cbrb", "CBRB Checklist(2026_11_09_10_19_32)(TWC_0000000001.pdf).pdf") == "cbrb"
    assert folder("cbrb", "CBRB Checks(2026_11_09_10_19_33)(TWC_0000000001_ss.docx).docx") == "cbrb"
    assert folder("screening", "CBRB Checks(2026_11_09_10_19_33)(TWC_0000000001_ss.docx).docx") == "cbrb"
    # An ENC page outside the folder, and a cbrb read of any other file, are left alone.
    assert folder("cbrb", "AECB Report Alpha.pdf") == "cbrb"
    assert folder("screening", "DEDUPE(2026_10_12_10_11_12)(ENC1700000000006).pdf") == "screening"


def test_an_enc_page_typed_rb5_still_feeds_cbrb_and_screening():
    out = commit(folder("cbrb", ENC_B), ENC_B)
    assert out[0] == "rb5" and "cbrb" in out and "screening" in out


ROOT = AGENT.parents[1]
TPL_PATH = ROOT / "data" / "la-template.xlsx"


def _fill_of(out, addr):
    z = zipfile.ZipFile(io.BytesIO(out))
    st = z.read("xl/styles.xml").decode()
    fills = re.findall(r"<fill>.*?</fill>|<fill/>", re.search(r"<fills[^>]*>(.*?)</fills>", st, re.S).group(1), re.S)
    xfs = re.findall(r"<xf\b[^>]*?(?:/>|>.*?</xf>)", re.search(r"<cellXfs[^>]*>(.*?)</cellXfs>", st, re.S).group(1), re.S)
    for n in z.namelist():
        if not n.startswith("xl/worksheets/sheet"):
            continue
        m = re.search(r'<c r="%s"[^>]*?\bs="(\d+)"[^>]*?(/>|>(.*?)</c>)' % addr, z.read(n).decode(), re.S)
        if m:
            fid = int(re.search(r'fillId="(\d+)"', xfs[int(m.group(1))]).group(1))
            rgb = re.search(r'fgColor rgb="([0-9A-F]+)"', fills[fid])
            return (rgb.group(1) if rgb else None), bool(m.group(3) and re.search(r"<(v|is)\b", m.group(3)))
    return None, False


@pytest.mark.skipif(not TPL_PATH.exists(), reason="the bank's LA template is not in git")
def test_a_flagged_blank_cell_is_coloured_and_stays_empty():
    sys.path.insert(0, str(ROOT / "src"))
    import la_workbook as W
    out, rep = W.fill_template(TPL_PATH.read_bytes(), {"LA": {"A173": "Alpha Widgets Trading LLC"}}, highlight=True,
                               confidence={"LA": {"D173": "low", "E173": "medium"}})
    assert rep["written"] == 1
    # The bank template here is the June layout: its borrower CBRB row is 173.
    assert _fill_of(out, "D173") == (W.Workbook.CONFIDENCE_RGB["low"], False)
    assert _fill_of(out, "E173") == (W.Workbook.CONFIDENCE_RGB["medium"], False)
    # Without highlighting nothing is painted.
    out2, _ = W.fill_template(TPL_PATH.read_bytes(), {"LA": {"A173": "x"}}, highlight=False, confidence={"LA": {"D173": "low"}})
    assert _fill_of(out2, "D173")[0] != W.Workbook.CONFIDENCE_RGB["low"]


if __name__ == "__main__":
    test_enc_pages_in_the_folder_are_one_type()
    test_the_checklist_and_its_screens_stay_cbrb()
    test_an_enc_page_typed_rb5_still_feeds_cbrb_and_screening()
    if TPL_PATH.exists():
        test_a_flagged_blank_cell_is_coloured_and_stays_empty()
    print("ok test_uat_screening_28nov")
