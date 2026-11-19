"""Calculate a filled LA workbook with the bank's own formulas.

la_workbook writes values and leaves every formula to Excel (fullCalcOnLoad).
That reads fine in desktop Excel, but a file preview, a phone, or a system that
imports the workbook sees no stored result, so CAM, ROA, Credit Tracker, Call
Report Scheduler and the Simplified Questionnaire - sheets whose numbers are
formulas over the LA - came out blank (UAT 12 Nov). Rewriting 15,000 bank
formulas in Python would be a second copy of the bank's arithmetic that drifts,
so a headless LibreOffice calculates them instead:

- cache_values: recalculates and stores each formula's result next to the
  formula in OUR file, so the bank's formatting, dropdowns and formulas are the
  template's exactly; only the stored results are new.
- sheets_html: the linked sheets rendered as the bank laid them out (merges,
  borders, fills, number formats), for the review screen.

Both are best-effort: no LibreOffice, or a failed run, leaves the workbook as
it was and says why.
"""
import html
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from html.parser import HTMLParser
from io import BytesIO

# The sheets whose figures are formulas over the LA (UAT 12 Nov).
# The template's checklist and schedule sheets show on the LA screen as laid out too
# (UAT 19 Nov, Pradeep: they were in the template but missing from the UI).
LINKED_SHEETS = ["CAM", "ROA", "Credit Tracker", "Call Report Scheduler", "Simplified Questionnaire",
                 "List Sheet", "New Term Loan Schedule", "Document checklist for referenc", "Counterparty 1",
                 "Credit Checklist", "Rescheduled BRF", "Restructuring Proposals | Check"]

# Recalculate every formula when the file loads, whatever the file says it holds.
_PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Calc/Formula/Load"><prop oor:name="OOXMLRecalcMode" oor:op="fuse"><value>0</value></prop></item>
<item oor:path="/org.openoffice.Office.Calc/Formula/Load"><prop oor:name="ODFRecalcMode" oor:op="fuse"><value>0</value></prop></item>
</oor:items>
"""


def soffice():
    """The LibreOffice binary, or None when this runtime has none."""
    for name in ("soffice", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    return None


def _convert(xlsx, fmt, timeout=180):
    """Run one headless conversion of `xlsx` bytes to `fmt`; returns the output bytes."""
    exe = soffice()
    if not exe:
        raise RuntimeError("LibreOffice is not installed on this runtime")
    with tempfile.TemporaryDirectory(prefix="lacalc") as tmp:
        prof = os.path.join(tmp, "profile", "user")
        os.makedirs(prof)
        with open(os.path.join(prof, "registrymodifications.xcu"), "w", encoding="utf-8") as fh:
            fh.write(_PROFILE)
        src = os.path.join(tmp, "la.xlsx")
        with open(src, "wb") as fh:
            fh.write(xlsx)
        out_dir = os.path.join(tmp, "out")
        run = subprocess.run(
            [exe, "--headless", "--norestore", "--nolockcheck",
             "-env:UserInstallation=file://" + os.path.join(tmp, "profile"),
             "--convert-to", fmt, "--outdir", out_dir, src],
            capture_output=True, timeout=timeout)
        ext = fmt.split(":")[0]
        dst = os.path.join(out_dir, "la." + ext)
        if not os.path.exists(dst):
            raise RuntimeError("LibreOffice produced no output: "
                               + (run.stderr or run.stdout or b"").decode("utf-8", "replace")[-300:])
        with open(dst, "rb") as fh:
            return fh.read()


def _sheet_paths(z):
    """{sheet name: 'xl/worksheets/sheetN.xml'} from a workbook zip."""
    wb = z.read("xl/workbook.xml").decode("utf-8")
    rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    target = {}
    for m in re.finditer(r"<Relationship\b([^>]*)/?>", rels):
        a = m.group(1)
        i = re.search(r'\bId="([^"]+)"', a)
        t = re.search(r'\bTarget="([^"]+)"', a)
        if i and t:
            p = t.group(1).lstrip("/")
            target[i.group(1)] = p if p.startswith("xl/") else "xl/" + p
    out = {}
    for m in re.finditer(r"<sheet\b([^>]*)/>", wb):
        a = m.group(1)
        n = re.search(r'\bname="([^"]*)"', a)
        r = re.search(r'\br:id="([^"]+)"', a)
        if n and r and r.group(1) in target:
            out[html.unescape(n.group(1))] = target[r.group(1)]
    return out


_CELL = re.compile(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', re.S)
_REF = re.compile(r'\br="([A-Z]+\d+)"')
_TYPE = re.compile(r'\s+t="[^"]*"')
_F = re.compile(r'(<f\b[^>]*/>|<f\b[^>]*>.*?</f>)', re.S)


def _formula_results(sheet_xml):
    """{addr: (type, raw <v> text)} for every formula cell LibreOffice wrote."""
    out = {}
    for m in _CELL.finditer(sheet_xml):
        attrs, inner = m.group(1), m.group(2) or ""
        if "<f" not in inner:
            continue
        r = _REF.search(attrs)
        if not r:
            continue
        t = re.search(r'\bt="([^"]*)"', attrs)
        v = re.search(r"<v>(.*?)</v>", inner, re.S)
        out[r.group(1)] = ((t.group(1) if t else "n"), v.group(1) if v else None)
    return out


def _store_results(sheet_xml, results):
    """Put each formula cell's result next to its formula; returns (xml, count)."""
    n = 0

    def fix(m):
        nonlocal n
        attrs, inner = m.group(1), m.group(2)
        if inner is None or "<f" not in inner:
            return m.group(0)
        r = _REF.search(attrs)
        got = results.get(r.group(1)) if r else None
        if not got or got[1] is None:
            return m.group(0)
        typ, raw = got
        # Our writer emits an empty `<v />`; a second <v> makes Excel refuse the file.
        inner = re.sub(r"<v\b[^>]*?/>|<v\b[^>]*>.*?</v>", "", inner, flags=re.S)
        f = _F.search(inner)
        if not f:
            return m.group(0)
        inner = inner[:f.end()] + "<v>" + raw + "</v>" + inner[f.end():]
        attrs = _TYPE.sub("", attrs)
        if typ in ("str", "b", "e"):
            attrs += ' t="%s"' % typ
        n += 1
        return "<c" + attrs + ">" + inner + "</c>"

    return _CELL.sub(fix, sheet_xml), n


def cache_values(xlsx):
    """`xlsx` with every formula's calculated result stored beside it.

    Returns (bytes, {sheet: cells stored}). The workbook itself - styles,
    formulas, dropdowns, merges - is ours, untouched; LibreOffice's own re-save
    is read for its results only and never shipped."""
    calc = zipfile.ZipFile(BytesIO(_convert(xlsx, "xlsx")))
    mine = zipfile.ZipFile(BytesIO(xlsx))
    theirs = _sheet_paths(calc)
    ours = _sheet_paths(mine)
    replaced, counts = {}, {}
    for name, path in ours.items():
        if name not in theirs:
            continue
        res = _formula_results(calc.read(theirs[name]).decode("utf-8"))
        if not res:
            continue
        xml, n = _store_results(mine.read(path).decode("utf-8"), res)
        if n:
            replaced[path] = xml.encode("utf-8")
            counts[name] = n
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for item in mine.infolist():
            out.writestr(item, replaced.get(item.filename, mine.read(item.filename)))
    return buf.getvalue(), counts


def _unhide(xlsx, names):
    """The workbook with these sheets visible (LibreOffice's HTML skips hidden ones)."""
    z = zipfile.ZipFile(BytesIO(xlsx))
    wb = z.read("xl/workbook.xml").decode("utf-8")

    def show(m):
        a = m.group(1)
        n = re.search(r'\bname="([^"]*)"', a)
        if n and html.unescape(n.group(1)) in names:
            a = re.sub(r'\s+state="[^"]*"', "", a)
        return "<sheet" + a + "/>"

    wb = re.sub(r"<sheet\b([^>]*)/>", show, wb)
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for item in z.infolist():
            out.writestr(item, wb.encode("utf-8") if item.filename == "xl/workbook.xml"
                         else z.read(item.filename))
    return buf.getvalue()


_TAGS = {"table", "colgroup", "col", "tbody", "thead", "tr", "td", "th", "font", "br",
         "b", "i", "u", "s", "sup", "sub", "span", "p"}
_ATTRS = {"style", "colspan", "rowspan", "align", "valign", "bgcolor", "width", "height",
          "face", "size", "color", "cellspacing", "border"}
_VOID = {"br", "col"}


class _Clean(HTMLParser):
    """Keep only table markup and its presentational attributes."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.skip = 0                       # inside <script> / <style>: drop the text too

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        if tag not in _TAGS:
            return
        keep = []
        for k, v in attrs:
            if k not in _ATTRS or v is None:
                continue
            if k == "style" and re.search(r"url\s*\(|expression|javascript|@import", v, re.I):
                continue
            keep.append(' %s="%s"' % (k, html.escape(v, quote=True)))
        self.out.append("<%s%s>" % (tag, "".join(keep)))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        if tag in _TAGS and tag not in _VOID:
            self.out.append("</%s>" % tag)

    def handle_data(self, data):
        if self.skip:
            return
        self.out.append(html.escape(data, quote=False))


def _clean(fragment):
    p = _Clean()
    p.feed(fragment)
    p.close()
    return "".join(p.out).strip()


def sheets_html(xlsx, names=None):
    """{sheet: table HTML} for `names` (default LINKED_SHEETS), calculated and laid
    out as the bank's template lays them out. Markup is reduced to tables and their
    presentational attributes before it leaves the runtime."""
    names = list(names or LINKED_SHEETS)
    page = _convert(_unhide(xlsx, set(names)), "html").decode("utf-8", "replace")
    parts = re.split(r"<h1>Sheet \d+: <em>(.*?)</em></h1>", page)
    out = {}
    for i in range(1, len(parts) - 1, 2):
        name = html.unescape(parts[i])
        if name not in names:
            continue
        body = parts[i + 1]
        t0, t1 = body.find("<table"), body.rfind("</table>")
        if t0 >= 0 and t1 > t0:
            out[name] = _clean(body[t0:t1 + len("</table>")])
    return out
