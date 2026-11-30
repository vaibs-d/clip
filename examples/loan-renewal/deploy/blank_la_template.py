"""Derive a blank LA template from a filled one, and report what survives.

la.workbook fills the bank's own workbook, and there is no blank copy of it in
circulation - every LA anyone can hand over is a completed one carrying a real
customer's limits, turnover and shareholders. So a blank has to be derived, and
the deriving is the easy part. The hard part is being sure the result is clean
before it goes into a repository or a container image, which is why this script
refuses to write an output file while any identifier it was told to look for is
still in there, and prints everything else it left behind for a human to read.

Usage:
    python deploy/blank_la_template.py FILLED.xlsx -o data/la-template.xlsx \\
        --identifier "Alaa Building Materials" --identifier 2625789

What it clears:
  * every cell src/sme_la.py declares as extract, manual or fetch - the data
    cells of the format, on all four declared sheets
  * every cell anywhere in the workbook that holds a number and no formula. A
    number is a figure; the template's own labels are text. This is what reaches
    the sheets the section map says nothing about - CAM, ROA, the term loan
    schedule and the hidden ones - and those hold figures too.
  * the document properties that carry an author and a title

What it deliberately does NOT clear:
  * formulas. They are the template.
  * text outside the declared data cells. Most of it is the template's own
    labels, headings and dropdown lists, and a script cannot tell a heading from
    a customer's trade name. Every one of those cells is printed in the report
    instead, grouped by sheet, so the decision stays with a person.

So the output of a clean run is a file plus a list to read. It is not a
certificate that the file is clean.
"""

import argparse
import io
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src'))
import la_workbook as W  # noqa: E402
import sme_la as m  # noqa: E402


def declared_cells():
    """{sheet: {addr}} for every cell the section map calls a data cell. Formula
    cells are left out by definition: they are what makes it a template."""
    out = {}
    for sec in m.SECTIONS:
        sheet = sec.get('sheet', m.SHEET_LA)
        if sheet == m.SHEET_CR:
            continue                       # our own sheet, not in the workbook
        if sec['shape'] == 'table':
            items = [(c['col'] + str(r), c)
                     for r in range(sec['first_row'], sec['last_row'] + 1)
                     for c in sec['columns']]
        else:
            items = [(f['cell'], f) for f in sec['fields']]
        for addr, spec in items:
            if spec.get('kind') == 'derive' and spec.get('source') == 'formula':
                continue
            col, row = W.split_addr(addr)
            out.setdefault(sheet, set()).add(col + str(row))
    return out


def blank_sheet(xml, keep_text_at=None, clear_at=None):
    """Clear cell values in one sheet's XML.

    A cleared cell keeps its r and its s, so the formatting, the column width and
    the conditional format all survive - only the value goes. Returns the new XML
    plus the text values it left behind and the ones it removed.
    """
    keep_text_at = keep_text_at or set()
    clear_at = clear_at or set()
    left, removed = [], []

    def cell(mo):
        attrs, inner = mo.group(1), mo.group(2) or ''
        a = re.search(r'\br="([A-Z]+\d+)"', attrs)
        if not a:
            return mo.group(0)
        addr = a.group(1)
        if '<f' in inner:
            return mo.group(0)                            # a formula stays
        has_v = '<v' in inner or '<is>' in inner
        if not has_v:
            return mo.group(0)
        ty = re.search(r'\bt="([^"]+)"', attrs)
        ty = ty.group(1) if ty else 'n'
        is_text = ty in ('s', 'str', 'inlineStr')
        if is_text and addr not in clear_at:
            left.append(addr)
            return mo.group(0)
        removed.append(addr)
        keep = re.sub(r'\s*t="[^"]*"', '', attrs).rstrip('/ ')
        return '<c' + keep + '/>'

    return (re.sub(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', cell, xml, flags=re.S),
            left, removed)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('filled', help='a completed LA workbook')
    ap.add_argument('-o', '--out', help='where to write the blank (omit for a dry run)')
    ap.add_argument('--identifier', action='append', default=[],
                    help='a string that must NOT survive - the customer name, the '
                         'CIF, a licence number. Repeatable. Matched case-insensitively '
                         'against every cell and every part of the file.')
    ap.add_argument('--show', type=int, default=12,
                    help='text cells to print per sheet (default 12)')
    a = ap.parse_args()

    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    wb = W.Workbook(io.open(a.filled, 'rb').read())
    want = declared_cells()

    print('sheets in the workbook: %d' % len(wb.sheet_names()))
    for sheet, spec in sorted(want.items()):
        print('  %-26s %d declared data cells' % (sheet, len(spec)))
    print('')

    surviving = {}
    n_removed = 0
    for sheet in wb.sheet_names():
        part = wb._sheets[sheet]
        xml = wb._parts[part].decode('utf-8', 'replace')
        new, left, removed = blank_sheet(xml, clear_at=want.get(sheet, set()))
        wb._parts[part] = new.encode('utf-8')
        n_removed += len(removed)
        if left:
            surviving[sheet] = left
        print('  %-26s cleared %4d, %4d text cells left' % (sheet, len(removed), len(left)))

    # sharedStrings is left alone on purpose: an orphaned string is unreachable
    # from any cell, but it IS still bytes in the file, so the identifier scan
    # below reads the whole zip and not just the sheets.
    for prop, blank in (('docProps/core.xml', True), ('docProps/app.xml', False)):
        if prop in wb._parts and blank:
            s = wb._parts[prop].decode('utf-8', 'replace')
            for tag in ('dc:creator', 'cp:lastModifiedBy', 'dc:title', 'dc:subject'):
                s = re.sub(r'<%s>.*?</%s>' % (tag, tag), '<%s></%s>' % (tag, tag), s, flags=re.S)
            wb._parts[prop] = s.encode('utf-8')

    out = wb.to_bytes()
    print('\ncleared %d value cells in total, %d bytes out' % (n_removed, len(out)))

    print('\n--- text left behind, for a person to read ---')
    print('Most of this is the template. Any of it could be a customer.')
    la = {}
    for sheet, addrs in sorted(surviving.items(), key=lambda kv: -len(kv[1])):
        part = wb._sheets[sheet]
        vals = _text_values(wb, part, addrs)
        la[sheet] = vals
        print('  %s (%d)' % (sheet, len(addrs)))
        for addr, v in vals[:a.show]:
            print('      %-8s %s' % (addr, str(v)[:96].replace('\n', ' ')))
        if len(vals) > a.show:
            print('      ... and %d more' % (len(vals) - a.show))

    print('\n--- the identifiers it was told to look for ---')
    hits = []
    if not a.identifier:
        print('  none given. Pass --identifier for every name, CIF and licence '
              'number on the source file, or this check proves nothing.')
    for ident in a.identifier:
        needle = ident.strip().lower()
        if not needle:
            continue
        where = []
        for name, data in wb._parts.items():
            if needle.encode('utf-8') in data.lower():
                where.append(name)
        if where:
            hits.append((ident, where))
            print('  STILL PRESENT  %r in %s' % (ident, ', '.join(where[:5])))
        else:
            print('  gone           %r' % (ident,))

    if not a.out:
        print('\nDry run: no file written. Pass -o to write it.')
        return 0
    if hits:
        print('\nNOT WRITING %s: %d identifier(s) survived. This file is not a '
              'blank template, it is a customer record with the numbers taken '
              'out.' % (a.out, len(hits)))
        return 1
    io.open(a.out, 'wb').write(out)
    print('\nwrote %s (%d bytes). Read the text list above before committing it.'
          % (a.out, len(out)))
    return 0


def _text_values(wb, part, addrs):
    """The text still in the given cells, resolved through sharedStrings."""
    shared = []
    ss = wb._parts.get('xl/sharedStrings.xml', b'').decode('utf-8', 'replace')
    for si in re.findall(r'<si>(.*?)</si>', ss, re.S):
        shared.append(''.join(re.findall(r'<t[^>]*>(.*?)</t>', si, re.S)))
    xml = wb._parts[part].decode('utf-8', 'replace')
    want = set(addrs)
    out = []
    for mo in re.finditer(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', xml, re.S):
        a = re.search(r'\br="([A-Z]+\d+)"', mo.group(1))
        if not a or a.group(1) not in want:
            continue
        inner = mo.group(2) or ''
        ty = re.search(r'\bt="([^"]+)"', mo.group(1))
        v = re.search(r'<v[^>]*>(.*?)</v>', inner, re.S)
        if ty and ty.group(1) == 's' and v:
            try:
                out.append((a.group(1), shared[int(v.group(1))]))
                continue
            except (ValueError, IndexError):
                pass
        t = re.findall(r'<t[^>]*>(.*?)</t>', inner, re.S)
        out.append((a.group(1), (t[0] if t else (v.group(1) if v else ''))))
    return out


if __name__ == '__main__':
    sys.exit(main())
