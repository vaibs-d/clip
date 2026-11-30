"""Fill RAKBANK's own LA workbook with resolved cell values.

This writes INTO the bank's template rather than generating a workbook from
scratch. The template carries a year of committee-approved formatting, ~250
merged ranges, print areas, data validation lists and - most of all - the
formulas behind every derived figure in the LA. Regenerating that would mean
reimplementing the bank's arithmetic in Python, and the first time a formula
changed in the template our copy would silently disagree with it.

Injecting also happens to be what the grounding gate requires. We write only
what a document said or a reviewer typed, we refuse to write over a cell that
holds a formula, and we set fullCalcOnLoad so Excel computes the derived cells
itself on open. Nothing in this file computes an LA figure.

openpyxl is not installed in this runtime (and pulling it in for one writer is
not worth the dependency), so this is direct OOXML: unzip, edit the sheet XML,
re-zip. It is the write-side counterpart of .tmptest/readxlsx.py.
"""

import datetime
import re
import zipfile
from io import BytesIO

# Excel's day zero. 1899-12-30 rather than 1900-01-01 because the 1900 system
# carries a deliberate leap-year bug (it believes 1900-02-29 existed) that this
# offset absorbs for every date after 1900-03-01. Nothing on an LA predates that.
_EPOCH = datetime.date(1899, 12, 30)

# The built-in number format ids that mean "this cell is a date or a time".
# 14-22 are the date and time formats, 45-47 the elapsed-time ones. A value
# written into one of these as a string would render as left-aligned text and
# every date filter in the sheet would skip it.
_BUILTIN_DATE_FMTS = set(range(14, 23)) | {45, 46, 47}

_A1 = re.compile(r'^([A-Z]+)([0-9]+)$')
_ISO_DATE = re.compile(r'^(\d{4})-(\d{2})-(\d{2})$')


def col_to_num(col):
    """'A' -> 1, 'AA' -> 27. Used to keep inserted cells in column order,
    which Excel requires and does not repair."""
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch) - 64)
    return n


def split_addr(addr):
    """'B12' -> ('B', 12). Accepts a merged range and returns its anchor, so a
    caller can hand over the address exactly as the section map declares it -
    'A258:A262' is one cell in the LA's own terms and A258 is where its value
    goes."""
    a = str(addr).strip().upper().replace('$', '')
    if ':' in a:
        a = a.split(':', 1)[0]
    m = _A1.match(a)
    if not m:
        raise ValueError('not an A1 address: %r' % (addr,))
    return m.group(1), int(m.group(2))


def _esc(s):
    return (str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;'))


def _to_serial(v):
    """An ISO date (or a date/datetime) as an Excel serial day number, or None
    if this is not a date at all."""
    if isinstance(v, datetime.datetime):
        d = v.date()
        frac = (v.hour * 3600 + v.minute * 60 + v.second) / 86400.0
        return (d - _EPOCH).days + frac
    if isinstance(v, datetime.date):
        return (v - _EPOCH).days
    m = _ISO_DATE.match(str(v).strip())
    if not m:
        # The UI's excel_date cells arrive as the bank's display form, D-MMM-YY
        # (e.g. 8-Aug-26) - parse it back so a template cell whose style IS a
        # date still receives a proper serial.
        dm = re.match(r'^(\d{1,2})-([A-Za-z]{3})-(\d{2,4})$', str(v).strip())
        mons = {'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6,
                'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12}
        if dm:
            mo = mons.get(dm.group(2).lower())
            yr = int(dm.group(3))
            if yr < 100:
                yr += 2000
            if mo:
                try:
                    return (datetime.date(yr, mo, int(dm.group(1))) - _EPOCH).days
                except ValueError:
                    return None
        # DD-MM-YYYY / DD/MM/YYYY, the form most extracted dates arrive in. Day
        # first: these are bank documents, not US ones. An ambiguous reading
        # where both fields could be the day is still day-first for that reason.
        dn = re.match(r'^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$', str(v).strip())
        if dn:
            try:
                return (datetime.date(int(dn.group(3)), int(dn.group(2)),
                                      int(dn.group(1))) - _EPOCH).days
            except ValueError:
                return None
        # MMM-YY ("Oct-18"), the month-vintage form the relationship-since cells
        # carry. The analyst's sheet stores these as first-of-month serials with
        # a mmm-yy display format, so that is what a date-styled cell receives.
        mv = re.match(r"^([A-Za-z]{3})[-' ](\d{2,4})$", str(v).strip())
        if mv:
            mo = mons.get(mv.group(1).lower())
            yr = int(mv.group(2))
            if yr < 100:
                yr += 2000
            if mo:
                return (datetime.date(yr, mo, 1) - _EPOCH).days
        return None
    try:
        d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    return (d - _EPOCH).days


def _bare_year(v):
    """True for a year on its own (2013 or '2013'), which is not a date to serialise."""
    if isinstance(v, bool):
        return False
    if isinstance(v, int) or (isinstance(v, float) and v.is_integer()):
        return 1900 <= int(v) <= 2100
    return isinstance(v, str) and re.match(r'^(19|20)\d{2}$', v.strip()) is not None


def _num(v):
    """The value as a float if it is unambiguously a number, else None.

    Deliberately narrow. '2,450,000' is a number and is accepted because the
    extractors return figures with separators; '2.5x' and '15%' are not, and are
    left as text rather than guessed at - a percentage written as 15 into a cell
    formatted as a percentage would display as 1500%, and silently multiplying a
    covenant by a hundred is worse than showing the reviewer a string.
    """
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    s = s.replace(',', '')
    if re.match(r'^-?\d+(\.\d+)?$', s) or re.match(r'^\(\d+(\.\d+)?\)$', s):
        neg = s.startswith('(')
        return -float(s.strip('()')) if neg else float(s)
    return None


class Workbook(object):
    """A template xlsx opened for filling. Read the parts once, edit sheet XML
    in memory, hand back the bytes."""

    # The fill painted onto every cell this writer populates, so a reviewer
    # opening the workbook sees at a glance which figures came from the tool
    # and which are the template's own. A soft yellow: visible on white, does
    # not fight the template's own header fills, prints legibly in greyscale.
    HIGHLIGHT_RGB = 'FFFFF2CC'
    # Cells the review screen colours by read confidence (bank call 20 Nov) keep the
    # same colours in the file: red for low, orange for medium. High stays yellow.
    # Strong enough to stand apart from HIGHLIGHT_RGB's pale yellow (the first pair,
    # FDD7D3 / FDE6CC, was hard to tell from it - bank, 22 Nov).
    CONFIDENCE_RGB = {'low': 'FFF4A7A0', 'medium': 'FFFFD194'}

    def __init__(self, data):
        self._zin = zipfile.ZipFile(BytesIO(data))
        self._parts = {n: self._zin.read(n) for n in self._zin.namelist()}
        self._order = list(self._zin.namelist())
        self._sheets = self._read_sheet_index()
        self._date_styles = self._read_date_styles()
        # Per sheet part: {(col_num, row): True} for every cell that is the
        # anchor of a merged range, and every cell that is swallowed by one.
        self._merge_cache = {}

    # ---- reading the workbook's own index ---------------------------------

    def _read_sheet_index(self):
        """{sheet name: part path}. The name in workbook.xml is what a human
        sees on the tab; the part it lives in is only reachable through the
        rels file, and the numbering is not the tab order - 'Call Report
        Scheduler' is sheet11.xml on the eleventh tab only by coincidence."""
        wb = self._parts.get('xl/workbook.xml', b'').decode('utf-8', 'replace')
        rels = self._parts.get('xl/_rels/workbook.xml.rels', b'').decode('utf-8', 'replace')
        rmap = {}
        for m in re.finditer(r'<Relationship\b([^>]*)/>', rels):
            attrs = m.group(1)
            rid = re.search(r'Id="([^"]*)"', attrs)
            tgt = re.search(r'Target="([^"]*)"', attrs)
            if rid and tgt:
                t = tgt.group(1).lstrip('/')
                if not t.startswith('xl/'):
                    t = 'xl/' + t
                rmap[rid.group(1)] = t
        out = {}
        for m in re.finditer(r'<sheet\b([^>]*)/>', wb):
            attrs = m.group(1)
            nm = re.search(r'name="([^"]*)"', attrs)
            rid = re.search(r'r:id="([^"]*)"', attrs)
            if nm and rid and rid.group(1) in rmap:
                out[_unesc(nm.group(1))] = rmap[rid.group(1)]
        return out

    def _read_date_styles(self):
        """The set of cell-format indices (the s="N" on a cell) whose number
        format is a date or a time. Needed because a date has to be written as
        a serial number, and whether a cell wants one is a property of its
        style, not of the value we happen to be holding."""
        st = self._parts.get('xl/styles.xml', b'').decode('utf-8', 'replace')
        custom = {}
        for m in re.finditer(r'<numFmt\b([^>]*)/>', st):
            a = m.group(1)
            i = re.search(r'numFmtId="(\d+)"', a)
            c = re.search(r'formatCode="([^"]*)"', a)
            if i and c:
                custom[int(i.group(1))] = _unesc(c.group(1))
        date_fmt_ids = set(_BUILTIN_DATE_FMTS)
        for fid, code in custom.items():
            # Strip quoted literals and colour/condition brackets before
            # looking for date tokens, so a format like "0.0\"m/d\"" is not
            # mistaken for a date and [Red]0.00 is not mistaken for anything.
            bare = re.sub(r'"[^"]*"', '', code)
            bare = re.sub(r'\[[^\]]*\]', '', bare)
            if re.search(r'[ymdhs]', bare, re.I) and not re.search(r'[#?]', bare):
                date_fmt_ids.add(fid)
        # cellXfs is the array the s="N" on a cell indexes into.
        body = re.search(r'<cellXfs\b[^>]*>(.*?)</cellXfs>', st, re.S)
        out = set()
        if body:
            for i, m in enumerate(re.finditer(r'<xf\b([^>]*?)(?:/>|>)', body.group(1))):
                fid = re.search(r'numFmtId="(\d+)"', m.group(1))
                if fid and int(fid.group(1)) in date_fmt_ids:
                    out.add(i)
        return out

    def sheet_names(self):
        return list(self._sheets.keys())

    # ---- merged ranges ----------------------------------------------------

    def _merges(self, part):
        """For one sheet: the set of cells swallowed by a merge (everything in
        a merged range except its top-left anchor). Writing into one of those
        is not an error Excel reports, it simply never shows the value - so the
        filler refuses and says so instead."""
        if part in self._merge_cache:
            return self._merge_cache[part]
        xml = self._parts.get(part, b'').decode('utf-8', 'replace')
        swallowed = set()
        for m in re.finditer(r'<mergeCell\b[^>]*ref="([^"]+)"', xml):
            ref = m.group(1)
            if ':' not in ref:
                continue
            try:
                (c0, r0), (c1, r1) = split_addr(ref.split(':')[0]), split_addr(ref.split(':')[1])
            except ValueError:
                continue
            n0, n1 = col_to_num(c0), col_to_num(c1)
            for cn in range(min(n0, n1), max(n0, n1) + 1):
                for rw in range(min(r0, r1), max(r0, r1) + 1):
                    if not (cn == n0 and rw == r0):
                        swallowed.add((cn, rw))
        self._merge_cache[part] = swallowed
        return swallowed

    # ---- writing ---------------------------------------------------------

    def fill(self, values, allow_overwrite_formula=False, highlight=True,
             percent=None, grow_sheets=None, overwrite=None, confidence=None, style_as=None,
             bold_lead=None, plain=None, rich=None):
        """values: {sheet name: {address: value}}. Addresses may be merged
        ranges as the section map declares them.

        highlight paints every written cell with HIGHLIGHT_RGB (keeping the
        rest of its format - font, borders, number format) so the reviewer can
        see exactly what was populated.

        percent names cells ({sheet: [addr]}) whose numeric value is a fraction
        to be shown as 0% even where the template row has no percent format.

        grow_sheets names sheets whose table runs below the last row the
        template stores (see _fill_sheet); everywhere else a missing row is
        reported, never created.

        overwrite names the few cells ({sheet: [addr]}) whose template formula
        cannot work on the value being written, and is replaced by that value.

        style_as gives a cell another cell's format ({sheet: {addr: cellXfs index}}):
        an added row's cells look like the template block they repeat.

        plain names cells ({sheet: [addr]}) whose number is a count, not a date, where
        the template formats the cell as a date (LA!C301 No of EMI Serviced is dd/mm/yy,
        so 36 printed as 05/02/00 - UAT 20 Nov): written as a plain number.
        rich gives a text cell the bold and colour a reviewer put on parts of it
        ({sheet: {addr: [{'t': text, 'b': bool, 'c': 'RRGGBB'}]}}). The runs must
        spell the cell's value exactly, or the cell is written as plain text.

        Returns a report - never a bare success. Every address that did not
        get written says why, because a filler that quietly drops a third of
        the pack is indistinguishable from one that worked.
        """
        self._highlight = bool(highlight)
        rep = {'written': 0, 'sheets': {}, 'skipped': [], 'no_such_sheet': [],
               'formula_cells': [], 'merge_swallowed': []}
        for name, cells in (values or {}).items():
            part = self._sheets.get(name)
            if not part:
                rep['no_such_sheet'].append(name)
                for a in cells:
                    rep['skipped'].append({'sheet': name, 'addr': a,
                                           'why': 'no sheet by that name in the template'})
                continue
            self._percent = set((percent or {}).get(name) or ())
            self._plain = set((plain or {}).get(name) or ())
            self._conf = {str(a).split(':')[0]: lv for a, lv in ((confidence or {}).get(name) or {}).items()
                          if lv in self.CONFIDENCE_RGB}
            self._formula_ok = set((overwrite or {}).get(name) or ())
            self._style_as = dict((style_as or {}).get(name) or {})
            self._bold_lead = set((bold_lead or {}).get(name) or ())
            self._rich = dict((rich or {}).get(name) or {})
            n, notes = self._fill_sheet(part, cells, allow_overwrite_formula,
                                        grow=name in (grow_sheets or ()))
            if self._highlight and self._conf:
                given = {str(a).split(':')[0] for a in cells}
                self._paint_blank(part, [a for a in self._conf if a not in given])
            rep['written'] += n
            rep['sheets'][name] = n
            for note in notes:
                note['sheet'] = name
                rep['skipped'].append(note)
                if note['why'] == 'the template cell holds a formula':
                    rep['formula_cells'].append(name + '!' + note['addr'])
                elif note['why'] == 'address is inside a merged range, not its anchor':
                    rep['merge_swallowed'].append(name + '!' + note['addr'])
        if rep['written']:
            self._force_recalc()
        return rep

    def blank_cells(self, targets):
        """targets: {sheet name: [addresses]}. Empty the stored value of each
        named cell, keeping the cell and its style. For template cells that ship
        with a default the bank wants BLANK in the output - the SICR and UTP
        checklists arrive pre-filled with 'N', and Credit requires the Criteria
        Met column empty so the RM's assessment is a real entry, not a default
        nobody looked at."""
        cleared = 0
        for name, addrs in (targets or {}).items():
            part = self._sheets.get(name)
            if not part:
                continue
            xml = self._parts[part].decode('utf-8', 'replace')
            for addr in addrs:
                def _blank(m):
                    attrs = re.sub(r'\s+t="[^"]*"', '', m.group(1))
                    return '<c' + attrs + '/>'
                xml, n = re.subn(
                    r'<c\b([^>]*\br="' + re.escape(addr) + r'"[^>]*?)(?:/>|>.*?</c>)',
                    _blank, xml, count=1, flags=re.S)
                cleared += n
            self._parts[part] = xml.encode('utf-8')
        if cleared:
            self._force_recalc()
        return cleared

    @staticmethod
    def _col_styles(xml):
        """{column number: cellXfs index} from the sheet's <cols> - the format a
        cell in an unstored row shows in Excel."""
        out = {}
        for m in re.finditer(r'<col\b([^>]*)/?>', xml):
            a = m.group(1)
            lo, hi, st = (re.search(r'\bmin="(\d+)"', a), re.search(r'\bmax="(\d+)"', a),
                          re.search(r'\bstyle="(\d+)"', a))
            if lo and hi and st:
                for c in range(int(lo.group(1)), int(hi.group(1)) + 1):
                    out[c] = int(st.group(1))
        return out

    def add_list_column(self, sheet, col, items):
        """Store `items` down one column of a (hidden) list sheet, from row 1, and
        return the absolute range a validation can point at - or None when the
        sheet is missing or the column is already used. A literal dropdown is
        capped at 255 characters, so a roster like the 150 RM names (LA!L4-L6,
        UAT 29 Oct) needs its list stored in the workbook. Never highlighted:
        nobody reads this column, it only feeds the dropdown."""
        part = self._sheets.get(sheet)
        items = [str(i).strip() for i in (items or []) if str(i).strip()]
        if not part or not items:
            return None
        xml = self._parts[part].decode('utf-8', 'replace')
        if re.search(r'<c\b[^>]*\br="' + re.escape(col) + r'\d+"', xml):
            return None
        keep = (getattr(self, '_highlight', False), getattr(self, '_percent', set()))
        self._highlight, self._percent = False, set()
        try:
            n, _ = self._fill_sheet(part, {'%s%d' % (col, i + 1): v
                                           for i, v in enumerate(items)}, False,
                                    grow=True)
        finally:
            self._highlight, self._percent = keep
        if n != len(items):
            return None
        return "'%s'!$%s$1:$%s$%d" % (sheet.replace("'", "''"), col, col, len(items))

    def add_list_validation(self, sheet, addr, items, formula=None):
        """Give one cell an in-cell dropdown of `items` when the template has none
        there (LA!L8 'Appraised By' is a dropdown in CLIP but plain in the bank's
        template - UAT 26 Oct). Returns True when one was added. Never touches a
        cell the template already validates, and never writes a list Excel would
        reject (a literal list is at most 255 characters and cannot hold commas).
        formula, when given, is the list source instead of `items` - a range or
        an IF over ranges, as the template's own B8:D8 dropdowns use."""
        part = self._sheets.get(sheet)
        items = [str(i).strip() for i in (items or []) if str(i).strip()]
        literal = ','.join(items)
        if formula:
            if not part or len(formula) > 255:
                return False
            source = _esc(formula)
        elif not part or not items or any(',' in i or '"' in i for i in items) \
                or len(literal) > 255:
            return False
        else:
            source = '"%s"' % _esc(literal)
        xml = self._parts[part].decode('utf-8', 'replace')
        col, row = split_addr(addr)
        c = col_to_num(col)
        for sq in re.findall(r'<dataValidation\b[^>]*\bsqref="([^"]+)"', xml):
            for rng in sq.split():
                a, _, b = rng.partition(':')
                c1, r1 = split_addr(a)
                c2, r2 = split_addr(b) if b else (c1, r1)
                if col_to_num(c1) <= c <= col_to_num(c2) and r1 <= row <= r2:
                    return False
        dv = ('<dataValidation type="list" allowBlank="1" showInputMessage="1" '
              'showErrorMessage="1" sqref="%s%d"><formula1>%s</formula1>'
              '</dataValidation>' % (col, row, source))
        m = re.search(r'<dataValidations count="(\d+)"([^>]*)>', xml)
        if m:
            xml = xml.replace(m.group(0), '<dataValidations count="%d"%s>'
                              % (int(m.group(1)) + 1, m.group(2)), 1)
            xml = xml.replace('</dataValidations>', dv + '</dataValidations>', 1)
        else:
            # Schema order: dataValidations sits before hyperlinks / print setup.
            anchor = re.search(r'<(hyperlinks|printOptions|pageMargins|pageSetup)\b', xml)
            if not anchor:
                return False
            xml = (xml[:anchor.start()] + '<dataValidations count="1">' + dv
                   + '</dataValidations>' + xml[anchor.start():])
        self._parts[part] = xml.encode('utf-8')
        return True

    def insert_rows(self, sheet, inserts):
        """Add blank rows to a sheet: inserts is [(after_row, count)], in the sheet's
        current numbering. Every reference follows as Excel's own Insert would move it:
        rows, merges, dropdowns, conditional formats, links, page breaks, this sheet's
        formulas, other sheets' formulas that name it, and defined names. A new row
        copies the row above it: its styles, its merges, and its formulas pointed at
        itself. A range that ends below the insert grows, so a table's total keeps
        summing every row. Stored results are dropped; the file recalculates on open."""
        part = self._sheets.get(sheet)
        inserts = sorted((a, c) for a, c in inserts if c > 0)
        if not part or not inserts:
            return
        rowmap = row_map(inserts)
        counts = dict(inserts)
        fx = lambda t, here, rm=rowmap: shift_formula(t, sheet, here, rm)

        def tagged(xml, here):
            # Formula text in cells, dropdowns and conditional formats.
            return re.sub(r'(<(f|formula|formula1|formula2)\b[^>]*>)([^<]*)(</\2>)',
                          lambda m: m.group(1) + fx(m.group(3), here) + m.group(4), xml)

        def span(ref, widen=True):
            # One A1 range with its end pulled past rows added directly under it.
            a, _, b = ref.partition(':')
            ra, rb = _ONE.match(a), _ONE.match(b or a)
            end = rowmap(int(rb.group(2))) + (counts.get(int(rb.group(2)), 0) if widen else 0)
            start = rowmap(int(ra.group(2)))
            first = ra.group(1) + str(start)
            last = rb.group(1) + str(end)
            return first if (not b and first == last) else first + ':' + last

        xml = self._parts[part].decode('utf-8', 'replace')
        # Merges first: those on a copied row are copied with it.
        def merges(m):
            refs = re.findall(r'<mergeCell ref="([^"]+)"\s*/>', m.group(0))
            out = []
            for ref in refs:
                a, _, b = ref.partition(':')
                ra, rb = _ONE.match(a), _ONE.match(b)
                out.append(a[:len(ra.group(1))] + str(rowmap(int(ra.group(2)))) + ':'
                           + b[:len(rb.group(1))] + str(rowmap(int(rb.group(2)))))
                r = int(ra.group(2))
                if r == int(rb.group(2)) and r in counts:
                    for i in range(1, counts[r] + 1):
                        n = rowmap(r) + i
                        out.append(ra.group(1) + str(n) + ':' + rb.group(1) + str(n))
            return ('<mergeCells count="%d">' % len(out)
                    + ''.join('<mergeCell ref="%s"/>' % x for x in out) + '</mergeCells>')
        xml = re.sub(r'<mergeCells\b[^>]*>.*?</mergeCells>', merges, xml, flags=re.S)
        xml = re.sub(r'(<(?:dataValidation|conditionalFormatting)\b[^>]*?\bsqref=")([^"]+)(")',
                     lambda m: m.group(1) + ' '.join(span(x) for x in m.group(2).split()) + m.group(3), xml)
        xml = re.sub(r'(<hyperlink\b[^>]*?\bref=")([^"]+)(")',
                     lambda m: m.group(1) + span(m.group(2), False) + m.group(3), xml)
        xml = re.sub(r'(<selection\b[^>]*?\b(?:activeCell|sqref)=")([^"]+)(")',
                     lambda m: m.group(1) + ' '.join(span(x, False) for x in m.group(2).split()) + m.group(3), xml)
        xml = re.sub(r'(<dimension ref=")([^"]+)(")',
                     lambda m: m.group(1) + span(m.group(2), False) + m.group(3), xml)
        xml = re.sub(r'(<brk\b[^>]*?\bid=")(\d+)(")',
                     lambda m: m.group(1) + str(rowmap(int(m.group(2)))) + m.group(3), xml)
        # Dropdowns and conditional formats; cell formulas are moved with their rows.
        xml = re.sub(r'(<(formula|formula1|formula2)\b[^>]*>)([^<]*)(</\2>)',
                     lambda m: m.group(1) + fx(m.group(3), True) + m.group(4), xml)

        def moved(attrs, inner, old, new, rm):
            attrs = re.sub(r'\br="\d+"', 'r="%d"' % new, attrs, count=1)
            attrs = re.sub(r'\s+spans="[^"]*"', '', attrs)
            if inner is None:
                return '<row%s/>' % attrs
            def cell(m):
                ca = re.sub(r'\br="([A-Z]+)\d+"', lambda c: 'r="%s%d"' % (c.group(1), new), m.group(1), count=1)
                ci = m.group(2)
                if ci is None:
                    return '<c%s/>' % ca
                f = re.search(r'<f\b[^>]*>[^<]*</f>|<f\b[^>]*/>', ci)
                if f:
                    ft = re.sub(r'>([^<]*)</f>', lambda t: '>' + fx(t.group(1), True, rm) + '</f>', f.group(0))
                    ca = re.sub(r'\s+t="[^"]*"', '', ca)
                    return '<c%s>%s</c>' % (ca, ft)
                return '<c%s>%s</c>' % (ca, ci)
            return '<row%s>%s</row>' % (attrs, re.sub(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', cell, inner, flags=re.S))

        def blank_copy(attrs, inner, old, new):
            def only_style(m):
                if m.group(2) and '<f' in m.group(2):
                    return m.group(0)
                return '<c%s/>' % re.sub(r'\s+t="[^"]*"', '', m.group(1))
            kept = re.sub(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', only_style, inner or '', flags=re.S)
            rm = lambda r: new if r == old else rowmap(r)
            return moved(attrs, kept, old, new, rm)

        out, pos = [], 0
        for m in re.finditer(r'<row\b([^>]*?)(?:/>|>(.*?)</row>)', xml, re.S):
            rn = re.search(r'\br="(\d+)"', m.group(1))
            if not rn:
                continue
            old = int(rn.group(1))
            out.append(xml[pos:m.start()])
            pos = m.end()
            new = rowmap(old)
            out.append(moved(m.group(1), m.group(2), old, new, rowmap))
            for i in range(1, counts.get(old, 0) + 1):
                out.append(blank_copy(m.group(1), m.group(2), old, new + i))
        out.append(xml[pos:])
        self._parts[part] = ''.join(out).encode('utf-8')
        # The other sheets' formulas, and the workbook's defined names.
        for name, other in self._sheets.items():
            if other != part:
                self._parts[other] = tagged(self._parts[other].decode('utf-8', 'replace'), False).encode('utf-8')
        wb = 'xl/workbook.xml'
        self._merge_cache = {}
        self._parts[wb] = re.sub(r'(<definedName\b[^>]*>)([^<]*)(</definedName>)',
                                 lambda m: m.group(1) + fx(m.group(2), False) + m.group(3),
                                 self._parts[wb].decode('utf-8', 'replace')).encode('utf-8')

    def strip_formulas(self, sheet, rows):
        """Empty every formula cell on these rows, keeping its style."""
        part = self._sheets.get(sheet)
        if not part:
            return
        xml = self._parts[part].decode('utf-8', 'replace')
        wanted = set(rows)

        def row(m):
            rn = re.search(r'\br="(\d+)"', m.group(1))
            if not rn or int(rn.group(1)) not in wanted or not m.group(2):
                return m.group(0)
            # A self-closing cell (<c r="A173" s="290" />) is one cell: read as an open
            # tag it ran on into the next cell's formula and broke the sheet's XML.
            inner = re.sub(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)',
                           lambda c: '<c%s/>' % re.sub(r'\s+t="[^"]*"', '', c.group(1)) if c.group(2) and '<f' in c.group(2) else c.group(0),
                           m.group(2), flags=re.S)
            return '<row%s>%s</row>' % (m.group(1), inner)
        self._parts[part] = re.sub(r'<row\b([^>]*?)(?:/>|>(.*?)</row>)', row, xml, flags=re.S).encode('utf-8')

    def _fill_sheet(self, part, cells, allow_formula, grow=False):
        xml = self._parts[part].decode('utf-8', 'replace')
        swallowed = self._merges(part)
        # Group the wanted values by row, so each row's XML is rewritten once
        # however many of its cells are being filled.
        by_row = {}
        notes = []
        for addr, val in cells.items():
            if val is None or val == '':
                notes.append({'addr': str(addr), 'why': 'no value resolved for it'})
                continue
            try:
                col, row = split_addr(addr)
            except ValueError:
                notes.append({'addr': str(addr), 'why': 'not an A1 address'})
                continue
            if (col_to_num(col), row) in swallowed:
                notes.append({'addr': str(addr),
                              'why': 'address is inside a merged range, not its anchor'})
                continue
            by_row.setdefault(row, {})[col] = val

        written = 0
        out = []
        pos = 0
        seen_rows = set()
        for m in re.finditer(r'<row\b([^>]*?)(?:/>|>(.*?)</row>)', xml, re.S):
            rattrs, inner = m.group(1), m.group(2)
            rn = re.search(r'\br="(\d+)"', rattrs)
            if not rn:
                continue
            rnum = int(rn.group(1))
            if rnum not in by_row:
                continue
            seen_rows.add(rnum)
            new_inner, n, rnotes = self._fill_row(inner or '', rnum, by_row[rnum],
                                                 allow_formula)
            written += n
            notes.extend(rnotes)
            out.append(xml[pos:m.start()])
            # A row written as <row .../> has no children yet; reopen it.
            attrs = rattrs.rstrip('/ ')
            out.append('<row' + attrs + '>' + new_inner + '</row>')
            pos = m.end()
        out.append(xml[pos:])
        xml = ''.join(out)

        # Rows the template does not have at all. On the LA every address in the
        # section map points at a row the sheet already prints, so a missing row
        # is reported rather than silently created: a value landing on a row the
        # bank's layout lacks is a mapping bug, and inventing the row would hide
        # it. A grow sheet is different - its table runs on below the template's
        # header with nothing stored (the System checklist stops at row 12 and
        # every party's checks were dropped, UAT 28 Oct) - so its rows are made,
        # in order, each cell styled from its column like Excel would.
        missing = sorted(set(by_row) - seen_rows)
        if grow and missing:
            col_styles = self._col_styles(xml)
            for rnum in missing:
                cells_xml = []
                for col in sorted(by_row[rnum], key=col_to_num):
                    cells_xml.append(self._cell_xml(col + str(rnum),
                                                    col_styles.get(col_to_num(col)),
                                                    by_row[rnum][col]))
                    written += 1
                row_xml = '<row r="%d">%s</row>' % (rnum, ''.join(cells_xml))
                later = None
                for m in re.finditer(r'<row\b[^>]*\br="(\d+)"', xml):
                    if int(m.group(1)) > rnum:
                        later = m
                        break
                if later:
                    xml = xml[:later.start()] + row_xml + xml[later.start():]
                elif '<sheetData/>' in xml:
                    xml = xml.replace('<sheetData/>', '<sheetData>' + row_xml + '</sheetData>', 1)
                else:
                    xml = xml.replace('</sheetData>', row_xml + '</sheetData>', 1)
            missing = []
        for rnum in missing:
            for col in sorted(by_row[rnum], key=col_to_num):
                notes.append({'addr': col + str(rnum),
                              'why': 'the template has no row ' + str(rnum)})

        self._parts[part] = xml.encode('utf-8')
        return written, notes

    def _paint_blank(self, part, addrs):
        """Colour, by its confidence, a cell the review flags with nothing read into it:
        the borrower's CBRB row when no figure for the borrower was read (UAT 25 Nov,
        'if the data cannot be captured, mark it low or medium confidence'). The cell
        stays empty; only its fill changes. A cell holding a value or a formula, a cell
        inside a merge, and a cell the template does not store are left alone."""
        if not addrs:
            return
        xml = self._parts[part].decode('utf-8', 'replace')
        swallowed = self._merges(part)
        for addr in addrs:
            try:
                col, row = split_addr(addr)
            except ValueError:
                continue
            rgb = self.CONFIDENCE_RGB.get(self._conf.get(addr))
            if not rgb or (col_to_num(col), row) in swallowed:
                continue
            m = re.search(r'<c\b[^>]*?\br="%s"[^>]*?(/>|>(.*?)</c>)' % re.escape(addr), xml, re.S)
            if not m or (m.group(2) and re.search(r'<(v|f|is)\b', m.group(2))):
                continue
            st = re.search(r'\bs="(\d+)"', m.group(0)[:m.start(1) - m.start()])
            new = '<c r="%s" s="%d"/>' % (addr, self._hl_style(int(st.group(1)) if st else None, rgb))
            xml = xml[:m.start()] + new + xml[m.end():]
        self._parts[part] = xml.encode('utf-8')

    def _fill_row(self, inner, rnum, wanted, allow_formula):
        """Rewrite one row's cells. Existing cells keep their style; a cell the
        row does not have yet is inserted in column order with no style, which
        inherits the row's and the column's formatting."""
        notes = []
        written = 0
        existing = {}
        pieces = []
        for m in re.finditer(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', inner, re.S):
            a = re.search(r'\br="([A-Z]+)\d+"', m.group(1))
            pieces.append([a.group(1) if a else None, m.group(0), m.group(1), m.group(2)])
            if a:
                existing[a.group(1)] = len(pieces) - 1

        for col, val in wanted.items():
            if col in existing:
                idx = existing[col]
                _, whole, cattrs, cinner = pieces[idx]
                if cinner and '<f' in cinner and not allow_formula \
                        and col + str(rnum) not in getattr(self, '_formula_ok', ()):
                    notes.append({'addr': col + str(rnum),
                                  'why': 'the template cell holds a formula'})
                    continue
                style = re.search(r'\bs="(\d+)"', cattrs)
                sidx = int(style.group(1)) if style else None
                pieces[idx][1] = self._cell_xml(col + str(rnum), sidx, val)
                written += 1
            else:
                pieces.append([col, self._cell_xml(col + str(rnum), None, val), '', ''])
                written += 1

        pieces.sort(key=lambda p: col_to_num(p[0]) if p[0] else 0)
        return ''.join(p[1] for p in pieces), written, notes

    def cell_style(self, sheet, addr):
        """The cellXfs index cell addr of sheet carries, or None."""
        part = self._sheets.get(sheet)
        if not part:
            return None
        xml = self._parts[part].decode('utf-8', 'replace')
        m = re.search(r'<c\b[^>]*\br="%s"[^>]*?(?:/>|>)' % re.escape(addr), xml)
        st = m and re.search(r'\bs="(\d+)"', m.group(0))
        return int(st.group(1)) if st else None

    # ---- rich text: a party's name in bold at the head of each line -----------

    _LEAD = re.compile(r'^([^;:\n]{2,160}?)(\s-\s|;\s)')

    def _font_rpr(self, sidx, bold, color=None):
        """<rPr> carrying the cell's own font (so a run keeps its size and face), bold or not,
        in the cell's own colour or in `color` (RRGGBB)."""
        st = self._parts.get('xl/styles.xml', b'').decode('utf-8', 'replace')
        xfs = re.search(r'<cellXfs[^>]*>(.*?)</cellXfs>', st, re.S)
        fonts = re.search(r'<fonts[^>]*>(.*?)</fonts>', st, re.S)
        font = ''
        if xfs and fonts:
            elems = re.findall(r'<xf\b[^>]*?(?:/>|>.*?</xf>)', xfs.group(1), re.S)
            fl = re.findall(r'<font\b[^>]*?(?:/>|>.*?</font>)', fonts.group(1), re.S)
            xf = elems[sidx] if sidx is not None and sidx < len(elems) else (elems[0] if elems else '')
            m = re.search(r'\bfontId="(\d+)"', xf)
            if m and int(m.group(1)) < len(fl):
                font = fl[int(m.group(1))]
        get = lambda tag: (re.search(r'<%s\b[^>]*/>' % tag, font) or [None])[0] if font else None
        parts = []
        name = re.search(r'<name val="([^"]*)"', font or '')
        if name:
            parts.append('<rFont val="%s"/>' % name.group(1))
        for tag in ('family',):
            if get(tag):
                parts.append(get(tag))
        if bold:
            parts.append('<b/>')
        if get('i'):
            parts.append('<i/>')
        if color:
            parts.append('<color rgb="FF%s"/>' % color)
        elif get('color'):
            parts.append(get('color'))
        if get('sz'):
            parts.append(get('sz'))
        if get('scheme'):
            parts.append(get('scheme'))
        return '<rPr>%s</rPr>' % ''.join(parts)

    def _bold_lead_xml(self, addr, s, sidx):
        lines = str(val_text(s)).split('\n')
        runs = []
        for i, line in enumerate(lines):
            tail = '\n' if i < len(lines) - 1 else ''
            m = self._LEAD.match(line)
            if m:
                runs.append((m.group(1), True))
                runs.append((line[len(m.group(1)):] + tail, False))
            else:
                runs.append((line + tail, False))
        if not any(b for _, b in runs):
            return None
        rp = {True: self._font_rpr(sidx, True), False: self._font_rpr(sidx, False)}
        body = ''.join('<r>%s<t xml:space="preserve">%s</t></r>' % (rp[b], _esc(t)) for t, b in runs if t)
        st = ' s="%d"' % sidx if sidx is not None else ''
        return '<c r="%s"%s t="inlineStr"><is>%s</is></c>' % (addr, st, body)

    _RGB = re.compile(r'^[0-9A-Fa-f]{6}$')

    def _rich_xml(self, addr, s, sidx, runs):
        """A reviewer's own bold and colour (UAT 25-26 Nov): one run per stretch of text,
        each in the cell's own font. None unless the runs spell the value exactly."""
        if not isinstance(runs, list) or not runs:
            return None
        clean = []
        for r in runs:
            if not isinstance(r, dict) or not isinstance(r.get('t'), str):
                return None
            c = r.get('c')
            c = c.upper() if isinstance(c, str) and self._RGB.match(c) else None
            clean.append((r['t'], bool(r.get('b')), c))
        if ''.join(t for t, _, _ in clean) != s or not any(b or c for _, b, c in clean):
            return None
        rp = {}
        body = ''
        for t, b, c in clean:
            if not t:
                continue
            if (b, c) not in rp:
                rp[(b, c)] = self._font_rpr(sidx, b, c)
            body += '<r>%s<t xml:space="preserve">%s</t></r>' % (rp[(b, c)], _esc(t))
        st = ' s="%d"' % sidx if sidx is not None else ''
        return '<c r="%s"%s t="inlineStr"><is>%s</is></c>' % (addr, st, body)

    def _cell_xml(self, addr, sidx, val):
        if addr in getattr(self, '_style_as', {}):
            sidx = self._style_as[addr]
        if isinstance(val, dict) and val.get('f'):
            # A formula the caller wrote: no cached result, Excel (or the calculator) works it.
            s = ' s="%d"' % sidx if sidx is not None else ''
            return '<c r="%s"%s><f>%s</f></c>' % (addr, s, _esc(val['f']))
        if addr in getattr(self, '_percent', ()) and _num(val) is not None:
            sidx = self._pct_style(sidx)
        if addr in getattr(self, '_plain', ()) and _num(val) is not None and sidx in self._date_styles:
            sidx = self._plain_style(sidx)
        if getattr(self, '_highlight', False):
            sidx = self._hl_style(sidx, self.CONFIDENCE_RGB.get(getattr(self, '_conf', {}).get(addr)))
        if isinstance(val, str) and '\n' in val:
            # A cell typed over several lines (Shift+Enter, UAT 26 Nov) shows them as lines.
            sidx = self._wrap_style(sidx)
        s = ' s="%d"' % sidx if sidx is not None else ''
        if isinstance(val, bool):
            # Excel's boolean, not the words - so a Yes/No cell the template
            # tests with an IF still tests true.
            return '<c r="%s"%s t="b"><v>%d</v></c>' % (addr, s, 1 if val else 0)
        if sidx is not None and sidx in self._date_styles:
            ser = _to_serial(val)
            if ser is not None:
                return '<c r="%s"%s><v>%s</v></c>' % (addr, s, _fmt_num(ser))
            if _bare_year(val):
                # A year alone (Effective LOB '2013', as the PY LA prints it) is not a
                # day: as the number 2013 a date format shows it as Jul-05 (serial 2013
                # is 5 Jul 1905). It goes in as the text the reviewer sees (UAT 19 Nov).
                return '<c r="%s"%s t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (
                    addr, s, _esc(str(val).strip()))
        # A CIF or a mobile number keeps its leading zero (UAT 6 Nov, Nuwan D343).
        n = None if isinstance(val, str) and re.match(r'^0\d+$', val.strip()) else _num(val)
        if n is not None:
            return '<c r="%s"%s><v>%s</v></c>' % (addr, s, _fmt_num(n))
        if addr in getattr(self, '_rich', {}) and isinstance(val, str):
            rich = self._rich_xml(addr, val, sidx, self._rich[addr])
            if rich:
                return rich
        if addr in getattr(self, '_bold_lead', ()) and isinstance(val, str):
            rich = self._bold_lead_xml(addr, val, sidx)
            if rich:
                return rich
        # inlineStr rather than a sharedStrings index: it keeps this writer from
        # having to rewrite sharedStrings.xml and its count/uniqueCount, which is
        # the part of a hand-rolled xlsx edit that most often produces the
        # "we found a problem with some content" repair prompt.
        return '<c r="%s"%s t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (
            addr, s, _esc(val))

    # ---- wrap styles -------------------------------------------------------

    def _wrap_style(self, sidx):
        """The cellXfs index of 'this cell's own format, with wrap text on', so a
        value holding line breaks shows them as lines in Excel. Cloned once per
        source style; font, borders, fill and number format survive."""
        if not hasattr(self, '_wrap_map'):
            self._wrap_map = {}
        key = -1 if sidx is None else sidx
        if key in self._wrap_map:
            return self._wrap_map[key]
        st = self._parts.get('xl/styles.xml', b'').decode('utf-8', 'replace')
        xfs = re.search(r'<cellXfs count="(\d+)">(.*?)</cellXfs>', st, re.S)
        if not xfs:
            self._wrap_map[key] = sidx
            return sidx
        count, body = int(xfs.group(1)), xfs.group(2)
        elems = re.findall(r'<xf\b[^>]*?(?:/>|>.*?</xf>)', body, re.S)
        src = elems[sidx] if (sidx is not None and sidx < len(elems)) \
            else (elems[0] if elems else '<xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>')
        if re.search(r'<alignment\b[^>]*\bwrapText="(1|true)"', src):
            self._wrap_map[key] = sidx
            return sidx
        head = re.match(r'<xf\b([^>]*?)(/?)>', src)
        attrs, selfclose = head.group(1), head.group(2)
        attrs = re.sub(r'\s*applyAlignment="[^"]*"', '', attrs) + ' applyAlignment="1"'
        inner = '' if selfclose else src[head.end():src.rfind('</xf>')]
        if re.search(r'<alignment\b', inner):
            inner = re.sub(r'<alignment\b([^>]*?)(/?)>',
                           lambda m: '<alignment%s wrapText="1"%s>' % (
                               re.sub(r'\s*wrapText="[^"]*"', '', m.group(1)), m.group(2)),
                           inner, count=1)
        else:
            inner = '<alignment wrapText="1"/>' + inner    # alignment comes before protection
        clone = '<xf' + attrs + '>' + inner + '</xf>'
        st = st.replace(xfs.group(0), '<cellXfs count="%d">%s%s</cellXfs>'
                        % (count + 1, body, clone), 1)
        self._parts['xl/styles.xml'] = st.encode('utf-8')
        self._wrap_map[key] = count
        return count

    # ---- percent styles ----------------------------------------------------

    def _pct_style(self, sidx):
        """The cellXfs index of 'this cell's own format, shown as 0%'. The
        template gives only the first row of some % columns a percent format
        (LA!E77 is 0%, E78:E84 are General), so a share written as 0.4 printed
        as 0.4 below the first row (UAT 26 Oct: "E78 should show 40%")."""
        if not hasattr(self, '_pct_map'):
            self._pct_map = {}
        key = -1 if sidx is None else sidx
        if key in self._pct_map:
            return self._pct_map[key]
        st = self._parts.get('xl/styles.xml', b'').decode('utf-8', 'replace')
        xfs = re.search(r'<cellXfs count="(\d+)">(.*?)</cellXfs>', st, re.S)
        if not xfs:
            self._pct_map[key] = sidx
            return sidx
        count, body = int(xfs.group(1)), xfs.group(2)
        elems = re.findall(r'<xf\b[^>]*?(?:/>|>.*?</xf>)', body, re.S)
        src = elems[sidx] if (sidx is not None and sidx < len(elems)) \
            else (elems[0] if elems else '<xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>')
        if re.search(r'\bnumFmtId="(9|10)"', src):     # already a built-in percent
            self._pct_map[key] = sidx
            return sidx
        head = re.match(r'<xf\b([^>]*?)(/?)>', src)
        attrs, selfclose = head.group(1), head.group(2)
        attrs = re.sub(r'\s*numFmtId="[^"]*"', '', attrs)
        attrs = re.sub(r'\s*applyNumberFormat="[^"]*"', '', attrs)
        attrs += ' numFmtId="9" applyNumberFormat="1"'
        clone = '<xf' + attrs + ('/>' if selfclose else
                                 '>' + src[head.end():src.rfind('</xf>')] + '</xf>')
        st = st.replace(xfs.group(0), '<cellXfs count="%d">%s%s</cellXfs>'
                        % (count + 1, body, clone), 1)
        self._parts['xl/styles.xml'] = st.encode('utf-8')
        self._pct_map[key] = count
        return count

    def _plain_style(self, sidx):
        """The cellXfs index of 'this cell's own format, as a General number' - for a
        count written into a cell the template formats as a date."""
        if not hasattr(self, '_plain_map'):
            self._plain_map = {}
        if sidx in self._plain_map:
            return self._plain_map[sidx]
        st = self._parts.get('xl/styles.xml', b'').decode('utf-8', 'replace')
        xfs = re.search(r'<cellXfs count="(\d+)">(.*?)</cellXfs>', st, re.S)
        elems = re.findall(r'<xf\b[^>]*?(?:/>|>.*?</xf>)', xfs.group(2), re.S) if xfs else []
        if not xfs or sidx is None or sidx >= len(elems):
            self._plain_map[sidx] = sidx
            return sidx
        count, body, src = int(xfs.group(1)), xfs.group(2), elems[sidx]
        head = re.match(r'<xf\b([^>]*?)(/?)>', src)
        attrs, selfclose = head.group(1), head.group(2)
        attrs = re.sub(r'\s*numFmtId="[^"]*"', '', attrs)
        attrs = re.sub(r'\s*applyNumberFormat="[^"]*"', '', attrs)
        attrs += ' numFmtId="0" applyNumberFormat="1"'
        clone = '<xf' + attrs + ('/>' if selfclose else
                                 '>' + src[head.end():src.rfind('</xf>')] + '</xf>')
        st = st.replace(xfs.group(0), '<cellXfs count="%d">%s%s</cellXfs>'
                        % (count + 1, body, clone), 1)
        self._parts['xl/styles.xml'] = st.encode('utf-8')
        self._plain_map[sidx] = count
        return count

    # ---- highlight styles --------------------------------------------------

    def _hl_style(self, sidx, rgb=None):
        """The cellXfs index of 'this cell's own format, plus the highlight
        fill'. Cloned lazily per source style and cached, so a workbook with
        forty distinct formats grows forty highlighted twins, not one per cell.

        Everything else about the format survives - number format (a date cell
        stays a date), font, borders, alignment, protection - because the clone
        is the original xf element with only its fill changed.
        """
        if not hasattr(self, '_hl_map'):
            self._hl_map = {}
            self._hl_fill_ids = {}
        rgb = rgb or self.HIGHLIGHT_RGB
        key = (-1 if sidx is None else sidx, rgb)
        if key in self._hl_map:
            return self._hl_map[key]

        st = self._parts.get('xl/styles.xml', b'').decode('utf-8', 'replace')

        # 1. the fill itself, added once per colour
        if rgb not in self._hl_fill_ids:
            fills = re.search(r'<fills count="(\d+)">(.*?)</fills>', st, re.S)
            if not fills:
                # A styles part with no fills element would be malformed; skip
                # highlighting rather than corrupting the workbook.
                self._hl_map[key] = sidx
                return sidx
            self._hl_fill_ids[rgb] = int(fills.group(1))
            new_fill = ('<fill><patternFill patternType="solid">'
                        '<fgColor rgb="%s"/><bgColor indexed="64"/>'
                        '</patternFill></fill>' % rgb)
            st = st.replace(fills.group(0),
                            '<fills count="%d">%s%s</fills>'
                            % (self._hl_fill_ids[rgb] + 1, fills.group(2), new_fill), 1)

        # 2. a clone of the source xf pointing at that fill
        xfs = re.search(r'<cellXfs count="(\d+)">(.*?)</cellXfs>', st, re.S)
        if not xfs:
            self._hl_map[key] = sidx
            return sidx
        count, body = int(xfs.group(1)), xfs.group(2)
        elems = re.findall(r'<xf\b[^>]*?(?:/>|>.*?</xf>)', body, re.S)
        src = elems[sidx] if (sidx is not None and sidx < len(elems)) \
            else (elems[0] if elems else '<xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>')
        head = re.match(r'<xf\b([^>]*?)(/?)>', src)
        attrs, selfclose = head.group(1), head.group(2)
        attrs = re.sub(r'\s*fillId="[^"]*"', '', attrs)
        attrs = re.sub(r'\s*applyFill="[^"]*"', '', attrs)
        attrs += ' fillId="%d" applyFill="1"' % self._hl_fill_ids[rgb]
        if selfclose:
            clone = '<xf' + attrs + '/>'
        else:
            inner = src[head.end():src.rfind('</xf>')]
            clone = '<xf' + attrs + '>' + inner + '</xf>'
        st = st.replace(xfs.group(0),
                        '<cellXfs count="%d">%s%s</cellXfs>'
                        % (count + 1, body, clone), 1)
        self._parts['xl/styles.xml'] = st.encode('utf-8')

        new_idx = count            # zero-based index of the appended xf
        self._hl_map[key] = new_idx
        # A date style stays a date style for the serial-vs-text decision.
        if sidx is not None and sidx in self._date_styles:
            self._date_styles.add(new_idx)
        return new_idx

    def _force_recalc(self):
        """Make Excel recompute on open, and drop the cached dependency chain.

        This is the grounding gate at the file level: the 248 derive cells are
        left as the formulas the bank wrote, with no cached result of ours, so
        the numbers a reviewer sees are Excel's own from our inputs. calcChain
        is removed because it is a cache keyed by cell position and a stale one
        against newly-written cells is what triggers a repair prompt; Excel
        rebuilds it on the first save.
        """
        wb = self._parts.get('xl/workbook.xml', b'').decode('utf-8', 'replace')
        if '<calcPr' in wb:
            def _fix(m):
                a = m.group(1)
                a = re.sub(r'\s*fullCalcOnLoad="[^"]*"', '', a)
                return '<calcPr' + a.rstrip('/ ') + ' fullCalcOnLoad="1"/>'
            wb = re.sub(r'<calcPr\b([^>]*?)/?>', _fix, wb, count=1)
        else:
            wb = wb.replace('</workbook>', '<calcPr fullCalcOnLoad="1"/></workbook>')
        self._parts['xl/workbook.xml'] = wb.encode('utf-8')

        if 'xl/calcChain.xml' in self._parts:
            del self._parts['xl/calcChain.xml']
            self._order = [n for n in self._order if n != 'xl/calcChain.xml']
            ct = self._parts.get('[Content_Types].xml', b'').decode('utf-8', 'replace')
            ct = re.sub(r'<Override[^>]*calcChain\.xml"[^>]*/>', '', ct)
            self._parts['[Content_Types].xml'] = ct.encode('utf-8')
            rels = self._parts.get('xl/_rels/workbook.xml.rels', b'').decode('utf-8', 'replace')
            rels = re.sub(r'<Relationship[^>]*Target="calcChain\.xml"[^>]*/>', '', rels)
            self._parts['xl/_rels/workbook.xml.rels'] = rels.encode('utf-8')

    # ---- reading cell text (layout check) ---------------------------------

    def _shared_strings(self):
        if getattr(self, '_sst', None) is None:
            xml = self._parts.get('xl/sharedStrings.xml', b'').decode('utf-8', 'replace')
            self._sst = [_unesc(''.join(re.findall(r'<t\b[^>]*>([^<]*)</t>', si)))
                         for si in re.findall(r'<si\b[^>]*>(.*?)</si>', xml, re.S)]
        return self._sst

    def cell_text(self, sheet, addr):
        """The cell's displayed text for a string cell (shared or inline), the raw
        value for anything else, None when the cell is absent or empty. Read-only;
        used to prove the template's layout before any cell is written."""
        part = self._sheets.get(sheet)
        if part is None:
            return None
        xml = self._parts.get(part, b'').decode('utf-8', 'replace')
        m = re.search(r'<c\b[^>]*\br="%s"[^>]*?(?:/>|>(.*?)</c>)' % re.escape(addr), xml, re.S)
        if not m or not m.group(1):
            return None
        tag = m.group(0)[:m.group(0).find('>') + 1]
        inner = m.group(1)
        if 't="s"' in tag:
            v = re.search(r'<v>([^<]*)</v>', inner)
            sst = self._shared_strings()
            return sst[int(v.group(1))] if v and int(v.group(1)) < len(sst) else None
        if 't="inlineStr"' in tag:
            return _unesc(''.join(re.findall(r'<t\b[^>]*>([^<]*)</t>', inner))) or None
        v = re.search(r'<v>([^<]*)</v>', inner)
        return _unesc(v.group(1)) if v else None

    def check_layout(self, anchors):
        """anchors: [(sheet, addr, expected prefix)]. Returns the list of anchors
        the workbook does not satisfy, each with what the cell actually holds."""
        bad = []
        for sheet, addr, want in anchors or []:
            got = self.cell_text(sheet, addr)
            norm = ' '.join(str(got or '').split()).lower()
            if not norm.startswith(' '.join(want.split()).lower()):
                bad.append({'sheet': sheet, 'addr': addr, 'expected': want,
                            'found': got})
        return bad

    def to_bytes(self):
        buf = BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zo:
            for n in self._order:
                if n in self._parts:
                    zo.writestr(n, self._parts[n])
        return buf.getvalue()


_REF = re.compile(r"(?<![A-Za-z0-9_.$'!])((?:'(?:[^']|'')+'|[A-Za-z_][A-Za-z0-9_.]*)!)?"
                  r"(\$?[A-Z]{1,3}\$?[0-9]+)(:\$?[A-Z]{1,3}\$?[0-9]+)?(?![A-Za-z0-9_(!.])")
_ONE = re.compile(r'^(\$?[A-Z]{1,3}\$?)([0-9]+)$')


def _map_cell(ref, rowmap):
    m = _ONE.match(ref)
    return m.group(1) + str(rowmap(int(m.group(2))))


def shift_formula(text, target, here, rowmap):
    """A formula's references to sheet `target` after its rows moved. `here` says
    whether an unqualified reference means that sheet. String literals are left
    alone, and so is anything naming another sheet."""
    def one(m):
        pre = m.group(1)
        if pre:
            if pre[:-1].strip("'").replace("''", "'") != target:
                return m.group(0)
        elif not here:
            return m.group(0)
        tail = ':' + _map_cell(m.group(3)[1:], rowmap) if m.group(3) else ''
        return (pre or '') + _map_cell(m.group(2), rowmap) + tail
    parts = re.split(r'("(?:[^"]|"")*")', text)
    return ''.join(p if i % 2 else _REF.sub(one, p) for i, p in enumerate(parts))


def row_map(inserts):
    """Where an old row lands once `count` rows are added after each `after`."""
    ins = sorted(inserts)
    return lambda r: r + sum(c for a, c in ins if r > a)


def _fmt_num(n):
    """Shortest faithful decimal. Excel stores 26 not 26.0, and a whole number
    written with a trailing .0 shows up in a text-formatted cell as '26.0'."""
    if float(n) == int(n) and abs(n) < 1e15:
        return str(int(n))
    return repr(float(n))


def val_text(v):
    return v if isinstance(v, str) else str(v)


def _unesc(s):
    return (s.replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"')
             .replace('&apos;', "'").replace('&amp;', '&'))


class LayoutMismatch(ValueError):
    """The template is not the layout the section map was transcribed from."""

    def __init__(self, bad, layout=None):
        self.bad = bad
        where = ', '.join('%s!%s (expected %r, found %r)' % (b['sheet'], b['addr'],
                          b['expected'], b['found']) for b in bad[:4])
        super(LayoutMismatch, self).__init__(
            'the LA template does not have the %s layout the cell map expects: %s'
            % (layout or 'expected', where))


def fill_template(template_bytes, values, allow_overwrite_formula=False,
                  highlight=True, blank=None, anchors=None, layout=None,
                  percent=None, lists=None, grow_sheets=None, list_columns=None,
                  overwrite=None, overflow=None, confidence=None, formulas=None, bold_lead=None,
                  plain=None, rich=None):
    """One-shot: template bytes plus {sheet: {addr: value}} -> (bytes, report).
    highlight paints every cell this writer fills so the reviewer can see what
    was populated versus what the template already carried. blank names cells
    whose template default must be emptied ({sheet: [addr]}); a cell also named
    in values is written, not blanked. percent, plain: see Workbook.fill. lists adds a
    dropdown the template lacks ({sheet: {addr: [items]}}) - never replacing one
    the template already has. A lists entry may instead be a formula string; any
    {name} in it is replaced by the range list_columns stored for that name
    (list_columns: {name: (sheet, column, [items])}). A formula naming a column
    that could not be stored is skipped, never written half-resolved.
    overflow adds rows to tables that hold more than the template has room for:
    {sheet: [{'r1': last template row, 'rows': {extra row number: {col: value}}}]},
    the extra rows numbered on from r1. They go in above r1, so the table's total
    keeps its range, or under it with 'below': True where r1 is a labelled row that
    must stay in place; everything else in these arguments is moved to match. A row
    added under a total takes 'plain': True, keeping the styles and not its formulas.
    A value sent for an added row replaces the formula that row copied. A table's
    'like' ({extra row number: {col: template addr}}) gives an added cell that template
    cell's format: a block repeated for another company looks like the template's own
    (bold heading, money, 0.00%) instead of like the row it was inserted under.
    formulas ({sheet: {addr: '=...'}}) replaces a template cell's formula. Addresses and
    references are the template's own rows, moved with any rows added; '{{r1:row}}' names
    row `row` of the rows an overflow table adds under template row r1, so a template cell
    can point at an added row (the variance cells at the group total, UAT 24 Nov)."""
    wb = Workbook(template_bytes)
    # Layout first. A template from another LA release accepts every write and
    # puts each value in the wrong row, so nothing is written unless every anchor
    # label sits where the section map says it does.
    if anchors:
        bad = wb.check_layout(anchors)
        if bad:
            raise LayoutMismatch(bad, layout)
    grown = {}
    style_as = {}
    for sheet, tables in (overflow or {}).items():
        if sheet not in wb.sheet_names():
            continue
        tables = [t for t in tables if t.get('rows')]
        ins = [(t['r1'] if t.get('below') else t['r1'] - 1, max(int(r) for r in t['rows']) - t['r1'])
               for t in tables]
        if not ins:
            continue
        wb.insert_rows(sheet, ins)
        move = row_map(ins)
        lasts = {t['r1']: t for t in tables if not t.get('below')}

        def place(addr, move=move, lasts=lasts):
            # A table's rows run on contiguously: its old last row is the first new one.
            col, row = split_addr(addr)
            return '%s%d' % (col, move(row - 1) + 1 if row in lasts else move(row))
        vals = {place(a): v for a, v in ((values or {}).get(sheet) or {}).items()}
        if confidence and sheet in confidence:
            confidence = {**confidence, sheet: {place(str(a).split(':')[0]): lv for a, lv in confidence[sheet].items()}}
        pct = set((percent or {}).get(sheet) or ())
        new_pct = {place(a) for a in pct}
        if plain and sheet in plain:
            plain = {**plain, sheet: [place(a) for a in plain[sheet]]}
        for t in tables:
            base = move(t['r1']) if t.get('below') else move(t['r1'] - 1) + 1
            for r, row in t['rows'].items():
                at = base + int(r) - t['r1']
                for col, v in row.items():
                    vals['%s%d' % (col, at)] = v
                    if '%s%d' % (col, t['r1']) in pct:
                        new_pct.add('%s%d' % (col, at))
        values = {**values, sheet: vals}
        if percent and sheet in percent:
            percent = {**percent, sheet: sorted(new_pct)}
        if blank and sheet in blank:
            blank = {**blank, sheet: [place(a) for a in blank[sheet]]}
        if overwrite and sheet in overwrite:
            overwrite = {**overwrite, sheet: [place(a) for a in overwrite[sheet] if a]}
        if lists and sheet in lists:
            lists = {**lists, sheet: {place(a): v for a, v in lists[sheet].items()}}
        if bold_lead and sheet in bold_lead:
            bold_lead = {**bold_lead, sheet: [place(a) for a in bold_lead[sheet]]}
        if rich and sheet in rich:
            rich = {**rich, sheet: {place(a): v for a, v in rich[sheet].items()}}
        grown[sheet] = sum(c for _, c in ins)
        # What is written to an added row wins over the formula it copied.
        added = ['%s%d' % (col, (move(t['r1']) if t.get('below') else move(t['r1'] - 1) + 1) + int(r) - t['r1'])
                 for t in tables for r, row in t['rows'].items() for col in row]
        overwrite = {**(overwrite or {}), sheet: list((overwrite or {}).get(sheet) or []) + added}
        for t in tables:
            if t.get('plain'):
                base = move(t['r1'])
                wb.strip_formulas(sheet, [base + int(r) - t['r1'] for r in t['rows']])
        bases = {int(t['r1']): (move(t['r1']) if t.get('below') else move(t['r1'] - 1) + 1) for t in tables}
        for addr, text in ((formulas or {}).get(sheet) or {}).items():
            def tok(m, bases=bases):
                r1, r = int(m.group(1)), int(m.group(2))
                return str(bases[r1] + r - r1) if r1 in bases else m.group(0)
            f = re.sub(r'\{\{(\d+):(\d+)\}\}', tok, shift_formula(str(text), sheet, True, move))
            if '{{' in f:
                continue                    # names rows that were not added: the template's stays
            at = place(addr)
            vals[at] = {'f': f.lstrip('=')}
            overwrite = {**(overwrite or {}), sheet: list((overwrite or {}).get(sheet) or []) + [at]}
        values = {**values, sheet: vals}
        for t in tables:
            base = move(t['r1']) if t.get('below') else move(t['r1'] - 1) + 1
            for r, cols in (t.get('like') or {}).items():
                for col, a in (cols or {}).items():
                    try:
                        rc, rr = split_addr(a)
                    except ValueError:
                        continue
                    sidx = wb.cell_style(sheet, '%s%d' % (rc, move(rr)))
                    if sidx is not None:
                        style_as.setdefault(sheet, {})['%s%d' % (col, base + int(r) - t['r1'])] = sidx
    if blank:
        pruned = {}
        for sheet, addrs in blank.items():
            keep = [a for a in addrs if a not in (values or {}).get(sheet, {})]
            if keep:
                pruned[sheet] = keep
        cleared = wb.blank_cells(pruned)
    else:
        cleared = 0
    rep = wb.fill(values, allow_overwrite_formula=allow_overwrite_formula, overwrite=overwrite,
                  highlight=highlight, percent=percent, grow_sheets=grow_sheets, confidence=confidence,
                  style_as=style_as, bold_lead=bold_lead, plain=plain, rich=rich)
    rep['blanked'] = cleared
    rep['rowsAdded'] = grown
    ranges = {}
    for name, (lsheet, lcol, litems) in (list_columns or {}).items():
        rng = wb.add_list_column(lsheet, lcol, litems)
        if rng:
            ranges[name] = rng
    rep['dropdowns'] = []
    for s, cells in (lists or {}).items():
        for a, items in cells.items():
            if isinstance(items, str):
                try:
                    f = items.format(**ranges)
                except (KeyError, IndexError, ValueError):
                    continue
                ok = wb.add_list_validation(s, a, None, formula=f)
            else:
                ok = wb.add_list_validation(s, a, items)
            if ok:
                rep['dropdowns'].append(s + '!' + a)
    return wb.to_bytes(), rep
