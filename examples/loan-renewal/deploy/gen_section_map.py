"""Generate the browser-side LA section map from src/sme_la.py.

src/sme_la.py is the single source of truth for the 43 LA sections and their
cell declarations. The UI needs the same map to render the per-section review
screen, but web/index.html is deliberately one self-contained file with no
build step, so we inject a compact JS literal between markers instead of
shipping a second asset.

Usage:
    python deploy/gen_section_map.py            # rewrite web/index.html in place
    python deploy/gen_section_map.py --print    # dump the JS block to stdout

Re-run this whenever SECTIONS, LISTS or DOC_LABELS change. (PRODUCT_TYPES and
POLICY_GATES are server-side only; the page never read them, so they are not emitted.)
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import sme_la as m  # noqa: E402

INDEX = os.path.join(ROOT, "web", "index.html")
BEGIN = "/* GEN:LA_SECTIONS begin - produced by deploy/gen_section_map.py, do not edit by hand */"
END = "/* GEN:LA_SECTIONS end */"

# Short keys keep the injected block readable at ~1 line per declaration.
# a=address (cell for fields, column letter for tables), l=label, ty=type,
# kd=kind, sr=source, sr2=alternate source, u=units, fx=formula, e=enum list
# name, n=note.
_ITEM_KEYS = [
    ("l", "label"), ("ty", "type"), ("kd", "kind"), ("sr", "source"),
    ("sr2", "alt_source"), ("u", "units"), ("fx", "formula"), ("e", "enum"),
    ("n", "note"),
]


def _item(raw, addr_key):
    out = {"a": raw[addr_key]}
    for short, long in _ITEM_KEYS:
        v = raw.get(long)
        if v not in (None, ""):
            out[short] = v
    # rs = per-row source override for a table column, {row: [source, alt]}:
    # one row of a column reads a different document from the rest (the
    # Financial Highlights FY'25 row reads the prior LA where the earlier rows
    # read the corporate tax return). JSON keys are strings.
    rs = raw.get("row_sources")
    if rs:
        out["rs"] = {str(k): [x for x in v if x] for k, v in rs.items()}
    return out


def _section(s):
    out = {"k": s["key"], "t": s["title"], "sh": "t" if s["shape"] == "table" else "f"}
    # Only non-LA sheets are emitted. The LA sheet is the default everywhere in
    # the UI, and stamping "LA" onto 43 of 51 sections would add a kilobyte to
    # say nothing.
    if s.get("sheet") and s["sheet"] != m.SHEET_LA:
        out["s"] = s["sheet"]
    if s.get("rows"):
        out["rows"] = s["rows"]
    if s["shape"] == "table":
        out["hdr"] = s["header_row"]
        out["r0"] = s["first_row"]
        out["r1"] = s["last_row"]
        if s.get("total_row"):
            out["tr"] = s["total_row"]
        out["it"] = [_item(c, "col") for c in s["columns"]]
    else:
        out["it"] = [_item(f, "cell") for f in s["fields"]]
    if s.get("note"):
        out["n"] = s["note"]
    return out


def build_js():
    sections = [_section(s) for s in m.SECTIONS]
    # The List Sheet's sector -> activity lookup (the template's own VLOOKUP
    # data), extracted from the bank's LA workbook. The UI cannot evaluate
    # VLOOKUP, so the pairs ship as a literal; absent file means no lookup,
    # never a crash.
    sector_map = {}
    sa_path = os.path.join(ROOT, "deploy", "sector_activity.json")
    if os.path.exists(sa_path):
        with open(sa_path, "r", encoding="utf-8") as fh:
            sector_map = json.load(fh)
    lines = [BEGIN]
    lines.append("const LA_TEMPLATE_VERSION = %s;" % json.dumps(m.TEMPLATE_VERSION))
    lines.append("const LA_DOC_LABELS = %s;" % json.dumps(m.DOC_LABELS))
    lines.append("const LA_REQUIRED_DOCS = %s;" % json.dumps(m.REQUIRED_DOCS))
    lines.append("const LA_OPTIONAL_DOCS = %s;" % json.dumps(m.OPTIONAL_DOCS))
    lines.append("const LA_LISTS = %s;" % json.dumps(m.LISTS))
    lines.append("const LA_SECTOR_ACTIVITY = %s;" % json.dumps(sector_map, separators=(",", ":")))
    lines.append("const LA_SECTIONS = [")
    for s in sections:
        lines.append("  %s," % json.dumps(s, separators=(",", ":")))
    lines.append("];")
    lines.append(END)
    return "\n".join(lines)


def main():
    js = build_js()
    if "--print" in sys.argv:
        print(js)
        return
    with open(INDEX, "r", encoding="utf-8") as fh:
        html = fh.read()
    if BEGIN not in html or END not in html:
        raise SystemExit(
            "markers not found in web/index.html - add the BEGIN/END pair inside a "
            "<script> block first")
    head, rest = html.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    with open(INDEX, "w", encoding="utf-8") as fh:
        fh.write(head + js + tail)
    n_cells = sum(
        len(s["columns"]) * (s["last_row"] - s["first_row"] + 1) if s["shape"] == "table"
        else len(s["fields"]) for s in m.SECTIONS)
    print("injected %d sections / %d physical cells (%d KB) into web/index.html"
          % (len(m.SECTIONS), n_cells, len(js) // 1024))


if __name__ == "__main__":
    main()
