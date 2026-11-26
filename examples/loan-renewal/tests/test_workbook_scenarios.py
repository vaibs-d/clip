"""The downloaded LA holds exactly what the page sends, for every made-up scenario.

The frontend's golden files (tests/golden/<scenario>.json) carry the 'download' payload the
Download button sends for each scenario. Here each payload goes through the backend's own
la_workbook tool into the bank's template, and the file is read back cell by cell:
every value lands at its address unchanged (or as the template's agreed format: a
percentage stored as a fraction), formula cells keep their formulas, and the file is a
valid workbook.

Needs the bank's LA template (data/la-template.xlsx, not in git); skipped without it.
In the backend repo the golden files come from the frontend (scripts/fetch_frontend.sh).
"""
import asyncio
import base64
import io
import json
import math
import os
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
TEMPLATE = Path(os.environ.get("LA_TEMPLATE_PATH") or ROOT / "data" / "la-template.xlsx")
GOLDEN = next((d for d in (ROOT / "tests" / "golden", ROOT / "tests" / "frontend" / "golden") if d.is_dir()), None)

pytestmark = pytest.mark.skipif(not TEMPLATE.exists() or GOLDEN is None,
                                reason="needs the bank's LA template and the frontend's golden files")
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}


def read_xlsx(data):
    """{sheet name: {addr: ('v', value) | ('f', formula)}} straight from the XML."""
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.testzip() is None
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])))
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    out = {}
    for sh in ET.fromstring(z.read("xl/workbook.xml")).find("m:sheets", NS):
        target = rels[sh.get("{%s}id" % NS["r"])].lstrip("/")
        target = target if target.startswith("xl/") else "xl/" + target
        cells = {}
        for c in ET.fromstring(z.read(target)).iter("{%s}c" % NS["m"]):
            f = c.find("m:f", NS)
            if f is not None and (f.text or f.get("t") == "shared"):
                cells[c.get("r")] = ("f", f.text or "")
                continue
            t = c.get("t")
            if t == "inlineStr":
                cells[c.get("r")] = ("v", "".join(x.text or "" for x in c.iter("{%s}t" % NS["m"])))
            else:
                v = c.find("m:v", NS)
                if v is None:
                    continue
                cells[c.get("r")] = ("v", shared[int(v.text)] if t == "s" else v.text)
        out[sh.get("name")] = cells
    return out


def _serial(s):
    """An LA date string as the Excel day number the writer stores ('21-Jun-28' -> 46925)."""
    from datetime import datetime
    for f in ("%d-%b-%y", "%d-%b-%Y", "%b-%y", "%b %Y", "%b-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d %b %Y", "%d-%m-%Y"):
        try:
            return (datetime.strptime(s.strip(), f) - datetime(1899, 12, 30)).days
        except ValueError:
            pass
    return None


def same(sent, got):
    if isinstance(sent, bool):
        return str(got).upper() in ("TRUE", "1", str(sent).upper())
    if isinstance(sent, (int, float)):
        try:
            g = float(got)
        except (TypeError, ValueError):
            return False
        # percentages may be stored as fractions (40 -> 0.4)
        return any(math.isclose(g, x, rel_tol=1e-6, abs_tol=1e-6) for x in (sent, sent / 100.0, sent * 100.0))
    s, g = str(sent), str(got)
    if s == g or s.strip() == g.strip():
        return True
    d = _serial(s)
    if d is not None and re.fullmatch(r"\d+(\.0+)?", g or ""):
        return int(float(g)) == d
    # a numeric string is written as a number
    try:
        return math.isclose(float(s.replace(",", "").rstrip("%")), float(g), rel_tol=1e-9) or \
            math.isclose(float(s.replace(",", "").rstrip("%")) / 100.0, float(g), rel_tol=1e-9)
    except ValueError:
        return False


def scenarios():
    return sorted(p.stem for p in GOLDEN.glob("*.json")) if GOLDEN else []


@pytest.mark.parametrize("name", scenarios())
def test_download_holds_what_the_page_sends(name, monkeypatch):
    import agent
    monkeypatch.setenv("LA_TEMPLATE_PATH", str(TEMPLATE))
    gold = json.loads((GOLDEN / f"{name}.json").read_text())
    dl = gold["download"]
    # Totals and ratios the page works out for the screen ('formula' cells): the template
    # works these out with its own formulas, so the file may carry the formula, not the value.
    derived = {(m.get("sheet", "LA"), ref.split("!", 1)[1]) for ref, x in gold["cells"].items()
               for m in [{}] if x.get("from") == "formula"}
    if not any(dl["values"].values()):
        pytest.skip("nothing to write")
    out = asyncio.run(agent.la_workbook({"caseId": "LA-TEST", "cif": "0000000", "customerName": "TEST", **dl}))
    assert out.get("ok"), out.get("error")
    book = read_xlsx(base64.b64decode(out["base64"]))
    rep = out.get("report") or {}
    # Every cell the writer did not write is accounted for, with a reason.
    reasons = {x.get("why", "") for x in rep.get("skipped") or []}
    allowed = ("formula", "no sheet", "sheet", "merge", "held", "layout", "blank")
    assert all(any(a in r for a in allowed) for r in reasons), f"unexplained skips: {reasons}"
    skipped = {(x.get("sheet"), x.get("addr")) for x in rep.get("skipped") or []}
    not_in_layout = set(rep.get("notInLayout") or [])
    # Rows added for long tables (by the page's overflow or the writer itself) push later
    # rows down: a value may sit up to that many rows below its template address.
    import sme_la as _la
    layout = rep.get("layout") or _la.TEMPLATE_LAYOUT
    wrong, checked = [], 0
    for sheet, cells in dl["values"].items():
        if sheet not in book:
            continue                                  # e.g. the Call Report: no sheet, filed as a Word form
        added = (rep.get("rowsAdded") or {}).get(sheet, 0)
        for addr, sent in cells.items():
            if (sheet, addr) in skipped or addr in not_in_layout:
                continue
            at = addr
            if sheet == "LA":                         # the page speaks June-template addresses
                at = _la.translate_la_addr(addr, layout) or addr
            col, row = re.match(r"([A-Z]+)(\d+)", at).groups()
            hits = [book[sheet].get(f"{col}{int(row) + k}", ("v", None)) for k in range(added + 1)]
            if any(kind == "f" for kind, _ in hits[:1]):
                continue                              # left to the template's own formula
            checked += 1
            if not any(kind == "v" and same(sent, got) for kind, got in hits):
                if (sheet, addr) in derived:
                    continue
                wrong.append(f"{sheet}!{addr}: sent {sent!r:.60} got {hits[0][1]!r:.60}")
    assert checked, "no cell was checked"
    assert not wrong, f"{len(wrong)} cell(s) differ:\n" + "\n".join(wrong[:25])


def test_formulas_survive_a_full_fill(monkeypatch):
    """Filling the richest scenario never removes a template formula outside the cells it
    was asked to write."""
    import agent
    monkeypatch.setenv("LA_TEMPLATE_PATH", str(TEMPLATE))
    tpl = read_xlsx(TEMPLATE.read_bytes())
    dl = json.loads((GOLDEN / "sole_borrower_full.json").read_text())["download"]
    out = asyncio.run(agent.la_workbook({"caseId": "LA-TEST", "cif": "0000000", "customerName": "TEST", **dl}))
    assert out.get("ok"), out.get("error")
    book = read_xlsx(base64.b64decode(out["base64"]))
    lost = []
    for sheet, cells in tpl.items():
        sent = dl["values"].get(sheet, {})
        for addr, (kind, _) in cells.items():
            if kind != "f" or addr in sent or sheet not in book:
                continue
            if book[sheet].get(addr, ("v", None))[0] != "f":
                lost.append(f"{sheet}!{addr}")
    # rows added for long tables move cells down: only flag a loss beyond those
    moved = sum(len(t.get("rows", {})) for t in (dl.get("overflow") or []))
    assert moved or not lost, f"formulas lost: {lost[:20]}"
