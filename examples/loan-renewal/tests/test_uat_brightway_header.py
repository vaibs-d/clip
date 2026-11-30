"""Cover Summary header, UAT 29 Oct (Brightway / Bluedot): K4:K6 and K8:K10 are on
the platform, L4:L6 are dropdowns in the downloaded file with sorted names, and
the template's own B8:D8 dropdowns drop 'NA' when A8 is Yes.
Run: python3 -I tests/test_uat_brightway_header.py"""
import ast
import io
import pathlib
import re
import sys
import xml.dom.minidom
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import la_workbook as W  # noqa: E402
import sme_la as LA  # noqa: E402

TPL = (ROOT / "data" / "la-template.xlsx").read_bytes()


def _part(out, name):
    z = zipfile.ZipFile(io.BytesIO(out))
    for n in z.namelist():
        if n.endswith(".xml"):
            xml.dom.minidom.parseString(z.read(n))
    wb = z.read("xl/workbook.xml").decode()
    rels = {re.search(r'Id="([^"]+)"', r).group(1): re.search(r'Target="([^"]+)"', r).group(1)
            for r in re.findall(r"<Relationship\b[^>]*>", z.read("xl/_rels/workbook.xml.rels").decode())}
    tag = next(t for t in re.findall(r"<sheet\b[^>]*>", wb) if 'name="%s"' % name in t)
    return z.read("xl/" + rels[re.search(r'r:id="([^"]+)"', tag).group(1)].replace("/xl/", "").lstrip("/")).decode()


def _header():
    sec = next(s for s in LA.SECTIONS if s["key"] == "header")
    return {f["cell"]: f for f in sec["fields"]}


def _expand_range(rng):
    """agent._expand_range, lifted with its helper (the runtime is not imported)."""
    src = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")
    ns = {"re": re}
    for n in ast.parse(src).body:
        if isinstance(n, ast.FunctionDef) and n.name in ("_expand_range", "_num_to_col"):
            exec(compile(ast.get_source_segment(src, n), "agent", "exec"), ns)
    return ns["_expand_range"](rng)


def _agent_lists():
    """The lists / list_columns la.workbook builds, lifted from agent.py so the
    test exercises the real wiring without importing the runtime."""
    src = (ROOT / "src" / "agent.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.AsyncFunctionDef) and n.name == "la_workbook")
    seg = ast.get_source_segment(src, fn)
    start = seg.index("    lists = {")
    end = seg.index("    # Which LA release is this template?")
    ns = {"_la": LA, "_expand_range": _expand_range}
    exec(compile("\n".join(l[4:] for l in seg[start:end].splitlines()), "agent", "exec"), ns)
    return ns["lists"], ns["list_columns"]


def test_k_cells_are_on_the_platform():
    h = _header()
    for a in ("K4", "K5", "K6", "K8", "K9", "K10"):
        assert a in h and h[a]["kind"] == "manual", a
    assert h["K4"]["enum"] == "rm_designation" and h["K6"]["enum"] == "vp_designation"
    assert LA.LISTS["credit_designation"] == ["Assistant Manager", "Credit Analyst", "Sr. Credit Analyst"]
    assert "Executive Vice President & Head" in LA.LISTS["vp_designation"]
    assert h["K9"]["enum"] == "approving_authority" == h["K10"]["enum"]


def test_name_rosters_are_sorted():
    for k in ("rm_names", "vp_names", "evp_names"):
        names = LA.LISTS[k]
        assert names == sorted(names, key=str.casefold), k
    h = _header()
    assert h["L4"]["enum"] == "rm_names" and h["L5"]["enum"] == "vp_names" == h["L6"]["enum"]


def test_output_l4_l6_dropdowns_point_at_sorted_list_sheet_columns():
    lists, cols = _agent_lists()
    out, rep = W.fill_template(TPL, {"LA": {"L4": "Abhishek Kumar"}}, lists=lists, list_columns=cols)
    assert {"LA!L4", "LA!L5", "LA!L6", "LA!L8"} <= set(rep["dropdowns"]), rep["dropdowns"]
    la = _part(out, "LA")
    for r in (4, 5, 6):
        dv = re.search(r'<dataValidation [^>]*sqref="L%d"[^>]*><formula1>(.*?)</formula1>' % r, la)
        assert dv, r
        f = dv.group(1)
        assert len(f) <= 255 and "$K$%d" % r in f and "&apos;List Sheet&apos;!$BR$1:$BR$" in f.replace("'", "&apos;"), f
    ls = _part(out, "List Sheet")
    col = [re.sub(r"<[^>]+>", "", m) for m in
           (re.search(r'<c r="BR%d"[^>]*>(.*?)</c>' % i, ls).group(1) for i in range(1, len(LA.LISTS["rm_names"]) + 1))]
    assert col == LA.LISTS["rm_names"]
    # nothing highlighted in the list column: it only feeds the dropdown
    assert not re.search(r'<c r="BR1" s=', ls)


def test_long_list_cannot_go_literal_but_formula_can():
    wb = W.Workbook(TPL)
    assert not wb.add_list_validation("LA", "L4", LA.LISTS["rm_names"])   # > 255 chars
    rng = wb.add_list_column("List Sheet", "BR", ["B", "A"])
    assert rng == "'List Sheet'!$BR$1:$BR$2"
    assert wb.add_list_column("List Sheet", "Z", ["x"]) is None            # column in use
    assert wb.add_list_validation("LA", "L4", None, formula=rng)
    assert not wb.add_list_validation("LA", "L4", None, formula=rng)       # already validated


def test_template_b8_d8_drop_na_when_a8_is_yes():
    out, _ = W.fill_template(TPL, {"LA": {"A8": "Yes"}})
    la = _part(out, "LA")
    for a, yes in (("B8", "ListYes"), ("C8", "List1Yes"), ("D8", "List2Yes")):
        assert re.search(r'sqref="%s"[^>]*><formula1>IF\(\$A\$8="Yes", %s,' % (a, yes), la), a
    wbx = zipfile.ZipFile(io.BytesIO(out)).read("xl/workbook.xml").decode()
    for name, rng in (("ListYes", "AK$3:$AK$6"), ("List1Yes", "AL$3:$AL$4"), ("List2Yes", "AM$3:$AM$5")):
        assert re.search(r'name="%s">\'List Sheet\'!\$%s<' % (name, re.escape(rng)), wbx), name
    ls = _part(out, "List Sheet")
    for c, r1, r2 in (("AK", 3, 6), ("AL", 3, 4), ("AM", 3, 5)):
        for r in range(r1, r2 + 1):
            v = re.sub(r"<[^>]+>", "", re.search(r'<c r="%s%d"[^>]*>(.*?)</c>' % (c, r), ls).group(1))
            assert v.strip() and v.strip() != "NA", (c, r, v)


if __name__ == "__main__":
    for k, fn in list(globals().items()):
        if k.startswith("test_"):
            fn()
            print("ok", k)


def test_list_sheet_dropdowns_lost_by_the_relabelled_template_are_restored():
    # UAT 9 Nov (Nuwan 2c3/2d) and 7 Nov (Lily 1, 4b): the bank's own LAs validate
    # these cells against the List Sheet; the relabelled template lost them.
    lists, cols = _agent_lists()
    out, rep = W.fill_template(TPL, {"LA": {"E59": "Dubai", "F59": "NA"}}, lists=lists, list_columns=cols)
    want = {"C55": "$AJ$2:$AJ$27", "E59": "$U$1:$U$7", "F63": "$V$1:$V$41", "J59": "$AI$2:$AI$26",
            "C66": "$A$1:$A$396", "E70": "$B$1:$B$396", "D77": "$T$1:$T$219", "B15": "$L$2:$L$17",
            "H19": "$K$2:$K$54", "G15": "$K$2:$K$54"}
    la = _part(out, "LA")
    for a, rng in want.items():
        assert "LA!" + a in rep["dropdowns"], a
        dv = re.search(r'<dataValidation [^>]*sqref="%s"[^>]*><formula1>(.*?)</formula1>' % a, la)
        assert dv and rng in dv.group(1) and "List Sheet" in dv.group(1), (a, dv and dv.group(1))
    # The value written stays.
    assert "Dubai" in _part(out, "LA") or "Dubai" in str(out)
