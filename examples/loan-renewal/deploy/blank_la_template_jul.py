"""Derive a blank Jul 2026 LA template from a filled one.

Runs the repo's blank_sheet() over every sheet (declared data cells cleared, labels
and formulas kept), then closes the leaks that pass leaves open:
  * cached formula results (<v> under an <f>) - they carry the customer's name and
    figures; the writer forces full recalculation on open anyway
  * any remaining text cell containing an identifier
  * orphaned sharedStrings entries - rebuilt from the strings still referenced
  * the absolute path Excel records in workbook.xml, calcChain.xml, doc properties
Adds the NPM / EBITDA-margin formulas the co-borrower block lacks (B157, B159).
Refuses to write if any identifier survives anywhere in the package.

usage: python deploy/blank_la_template_jul.py . FILLED.xlsx data/la-template.xlsx --identifier X [...]
"""
import argparse, io, re, sys, zipfile

ap = argparse.ArgumentParser()
ap.add_argument('project'); ap.add_argument('filled'); ap.add_argument('out')
ap.add_argument('--identifier', action='append', default=[])
ap.add_argument('--formulas-from', help='a blank JUNE template: template formulas the filled LA typed over are restored from it, row-shifted to the July layout')
a = ap.parse_args()
sys.path.insert(0, a.project + '/src'); sys.path.insert(0, a.project + '/deploy')
import la_workbook as W            # noqa: E402
import blank_la_template as B      # noqa: E402

wb = W.Workbook(open(a.filled, 'rb').read())
idents = [i.lower() for i in a.identifier if i.strip()]
want = B.declared_cells()
# Case-specific labels the June blank carries empty: the period captions of
# Financial Highlights and the CBRB heading's report date.
want.setdefault('LA', set()).update({'A87', 'A88', 'A89', 'A90', 'A91', 'D181'})
sst = wb._shared_strings()


def has_ident(text):
    t = (text or '').lower()
    return any(i in t for i in idents)


def strip_cell(mo):
    attrs, inner = mo.group(1), mo.group(2) or ''
    if '<f' in inner:
        # keep the formula, drop its cached value and cached type
        f = re.search(r'<f\b.*?(?:/>|</f>)', inner, re.S).group(0)
        keep = re.sub(r'\s*t="[^"]*"', '', attrs).rstrip('/ ')
        return '<c' + keep + '>' + f + '</c>'
    ty = re.search(r'\bt="([^"]+)"', attrs)
    ty = ty.group(1) if ty else 'n'
    txt = None
    if ty == 's':
        v = re.search(r'<v>(\d+)</v>', inner)
        txt = sst[int(v.group(1))] if v else None
    elif ty in ('inlineStr', 'str'):
        txt = W._unesc(''.join(re.findall(r'<t\b[^>]*>([^<]*)</t>', inner)))
    if txt is not None and has_ident(txt):
        keep = re.sub(r'\s*t="[^"]*"', '', attrs).rstrip('/ ')
        return '<c' + keep + '/>'
    return mo.group(0)


def _jul_row(r):
    return r if r <= 152 else r + 10


def _june_formulas(path):
    """Template formulas of the June blank that reference cells, row-shifted to
    July. Formulas that are only arithmetic on typed numbers ('=100+86.3+25') are
    a previous customer's figures entered as formulas, not template - skipped."""
    jw = W.Workbook(open(path, 'rb').read())
    xml = jw._parts[jw._sheets['LA']].decode('utf-8')
    out = []
    for m in re.finditer(r'<c\b[^>]*\br="([A-Z]+)(\d+)"[^>]*>\s*<f>([^<]*)</f>', xml):
        col, row, fx = m.group(1), int(m.group(2)), W._unesc(m.group(3))
        if not re.search(r'[A-Z]+\$?\d', fx):
            continue
        fx2 = re.sub(r'(?<![A-Za-z!])(\$?[A-Z]{1,2}\$?)(\d+)', lambda mm: mm.group(1) + str(_jul_row(int(mm.group(2)))), fx)
        out.append((col + str(_jul_row(row)), fx2))
    return out


cleared = 0
for sheet in wb.sheet_names():
    part = wb._sheets[sheet]
    xml = wb._parts[part].decode('utf-8', 'replace')
    xml, left, removed = B.blank_sheet(xml, clear_at=want.get(sheet, set()))
    cleared += len(removed)
    xml = re.sub(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', strip_cell, xml, flags=re.S)
    if sheet == 'LA':
        fixes = [('B157', 'B156/B155'), ('B159', 'B158/B155')]
        if a.formulas_from:
            fixes += _june_formulas(a.formulas_from)
        for addr, fx in fixes:
            pat = r'<c r="%s"([^>]*?)(?:/>|>.*?</c>)' % addr
            cur = re.search(pat, xml, re.S)
            if cur and '<f' in cur.group(0):
                continue                      # the July sheet already has its formula
            if cur:
                xml = re.sub(pat, lambda m: '<c r="%s"%s><f>%s</f></c>' % (
                    addr, re.sub(r'\s*t="[^"]*"', '', m.group(1)).rstrip('/ '), fx),
                    xml, count=1, flags=re.S)
            else:
                print('WARN: %s not present as a cell; formula not added' % addr)
    wb._parts[part] = xml.encode('utf-8')

# rebuild sharedStrings from what the sheets still reference
used = set()
for sheet in wb.sheet_names():
    xml = wb._parts[wb._sheets[sheet]].decode('utf-8')
    for m in re.finditer(r'<c\b[^>]*\bt="s"[^>]*>\s*<v>(\d+)</v>', xml):
        used.add(int(m.group(1)))
raw = wb._parts['xl/sharedStrings.xml'].decode('utf-8')
sis = re.findall(r'<si\b[^>]*>.*?</si>', raw, re.S)
order = sorted(used)
remap = {old: new for new, old in enumerate(order)}
head = raw[:raw.find('<si')] if '<si' in raw else raw
head = re.sub(r'count="\d+"', 'count="%d"' % len(order), head)
head = re.sub(r'uniqueCount="\d+"', 'uniqueCount="%d"' % len(order), head)
wb._parts['xl/sharedStrings.xml'] = (head + ''.join(sis[i] for i in order) + '</sst>').encode('utf-8')
for sheet in wb.sheet_names():
    part = wb._sheets[sheet]
    xml = wb._parts[part].decode('utf-8')
    xml = re.sub(r'(<c\b[^>]*\bt="s"[^>]*>\s*<v>)(\d+)(</v>)',
                 lambda m: m.group(1) + str(remap[int(m.group(2))]) + m.group(3), xml)
    wb._parts[part] = xml.encode('utf-8')

wbx = wb._parts['xl/workbook.xml'].decode('utf-8')
wbx = re.sub(r'<mc:AlternateContent\b(?:(?!</mc:AlternateContent>).)*?absPath.*?</mc:AlternateContent>', '', wbx, flags=re.S)
wbx = re.sub(r'<x15ac:absPath\b[^>]*/>', '', wbx)
wb._parts['xl/workbook.xml'] = wbx.encode('utf-8')
for n in ('xl/calcChain.xml',):
    if n in wb._parts:
        del wb._parts[n]
        ct = wb._parts['[Content_Types].xml'].decode('utf-8')
        wb._parts['[Content_Types].xml'] = re.sub(r'<Override[^>]*calcChain[^>]*/>', '', ct).encode('utf-8')
        rel = wb._parts['xl/_rels/workbook.xml.rels'].decode('utf-8')
        wb._parts['xl/_rels/workbook.xml.rels'] = re.sub(r'<Relationship[^>]*calcChain[^>]*/>', '', rel).encode('utf-8')
if 'docProps/core.xml' in wb._parts:
    s = wb._parts['docProps/core.xml'].decode('utf-8')
    for tag in ('dc:creator', 'cp:lastModifiedBy', 'dc:title', 'dc:subject'):
        s = re.sub(r'<%s>.*?</%s>' % (tag, tag), '<%s></%s>' % (tag, tag), s, flags=re.S)
    wb._parts['docProps/core.xml'] = s.encode('utf-8')
wb._force_recalc()

out = wb.to_bytes()
hits = []
with zipfile.ZipFile(io.BytesIO(out)) as z:
    for n in z.namelist():
        d = z.read(n).lower()
        for i in idents:
            if i.encode('utf-8') in d:
                hits.append((i, n))
print('cleared %d declared cells; sharedStrings %d -> %d' % (cleared, len(sis), len(order)))
if hits:
    for i, n in hits:
        print('  STILL PRESENT %r in %s' % (i, n))
    print('NOT WRITING'); sys.exit(1)
open(a.out, 'wb').write(out)
print('written', a.out, len(out), 'bytes; no identifier survived')
