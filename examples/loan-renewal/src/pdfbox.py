"""Locate an extracted figure on the page it was read from.

The reviewer's question is "where on the page does this number come from?", and
it has to be answerable without leaving the review screen. This module answers it
from the PDF's own text layer: it lays the cited page out as fixed-width text -
pypdf's layout mode preserves each glyph's relative position, so table columns and
rows land where they were printed - then finds the value in that layout and
returns the line and the character span it occupies. The UI draws the box around
that span.

What this is NOT: a picture of the page. Rasterising a PDF needs a renderer, and
neither option is available here - PyMuPDF is AGPL, which rules it out for a bank
deployment, and no binary wheel can be installed in the environment this repo is
developed in. The text layer is what the extraction itself read, so it is the
honest thing to show a reviewer checking an extraction; ruling lines and logos
carry no part of the answer. If a raster is added later it slots in behind the
same hit contract - `mode` says which produced the answer.

Two needles are tried, not one: the value, and the `_evidence` locator label the
extractor recorded. When the locator matches but the value does not, that is not
a failure to report as "not found" - it means we are on the right line of the
right page and the figure as printed differs from what was recorded, which is a
unit-conversion or extraction error the reviewer needs to see.

A scanned page has no text layer at all. That is reported as such, never as an
absent or a guessed box.
"""
import hashlib
import io
import re

MODE = "layout"
MAX_LINES = 400          # a page of layout text; a runaway stream is not a page
MAX_LINE_CHARS = 400

# A needle with a letter in it is text, and text and numbers are searched for
# under different rules - see _find_in_lines and the guard in value_needles.
_WORDY = re.compile(r"[A-Za-z]")


def _round_half_up(x):
    """A printed figure is rounded half up, not to even. Python's round() sends
    412.5 to 412, so an AED'000 column holding 412,500 would be searched for as
    '412' and never found - the statement prints '413'."""
    return int(abs(x) + 0.5) * (-1 if x < 0 else 1)


def _fmt_group(n):
    """1234567.0 -> '1,234,567'. Kept local: the point is to reproduce how a
    document prints a figure, which is not what any general formatter does."""
    neg = n < 0
    s = f"{abs(_round_half_up(n)):,}"
    return "-" + s if neg else s


def date_readings(value):
    """The calendar dates a recorded value can mean: none for a non-date, one for
    an unambiguous form, both for a slash date whose day and month could swap
    (3/4/26). Month-first is only ever a second reading, or the only one when the
    day-first reading is impossible (9/30/26)."""
    from datetime import date, datetime
    s = re.sub(r"\s+", " ", str(value or "")).strip()
    if not s or len(s) > 24:
        return []
    out = []

    def keep(d):
        if d and date(1950, 1, 1) <= d <= date(2100, 12, 31) and d not in out:
            out.append(d)

    m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})", s)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y += 2000 if y < 100 else 0
        for dd, mm in ((a, b), (b, a)):
            try:
                keep(date(y, mm, dd))
            except ValueError:
                pass
        return out
    for fmt in ("%Y-%m-%d", "%d-%b-%y", "%d-%b-%Y", "%d %b %Y", "%d %B %Y", "%d-%B-%Y",
                "%b %d, %Y", "%B %d, %Y", "%d %b %y"):
        try:
            keep(datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt).date())
        except ValueError:
            continue
    return out


def value_needles(value, k1000=False):
    """Every plausible way the source document could have printed this value,
    most specific first, each with a label so the answer can say which form
    actually matched. A statement prints 41,250,000 as '41,250,000', as
    '41,250' under an AED'000 heading, as '41.25' under AED millions, and a
    negative as '(1,120,000)' - a single rendering finds almost nothing."""
    out = []
    seen = set()

    def add(label, s, min_digits=1):
        """`min_digits` is the guard against a needle too weak to mean anything.
        Rescaling 4,200 into an AED'000 column gives '4', and the first stray 4
        on the page is not where the figure came from - a wrong box is worse than
        no box, so a speculative rescaling is dropped rather than searched for.
        The forms of the recorded value itself are always kept."""
        s = str(s).strip()
        if not s or s in seen:
            return
        # The guard is about numeric needles only. A word is distinctive however
        # short it is, and 'Stage1' or 'Overdraft' must not be dropped for having
        # too few digits in it.
        if not _WORDY.search(s) and len(re.sub(r"\D", "", s)) < min_digits:
            return
        seen.add(s)
        out.append((label, s))

    raw = str(value).strip()
    if raw == "":
        return out
    num = None
    cleaned = raw.replace(",", "").replace("AED", "").strip()
    if re.fullmatch(r"-?\(?\d+(?:\.\d+)?\)?", cleaned):
        try:
            num = float(cleaned.strip("()"))
            if cleaned.startswith("(") or raw.startswith("-"):
                num = -abs(num)
        except ValueError:
            num = None

    if num is None:                       # a label, a date, a rating grade
        add("as recorded", raw)
        # A date is printed in whichever house style the source uses: an LA cell
        # holding 9/30/26 is "30-Sep-2026" on the statement and "30/09/2026" on the
        # CBRB print. Every common rendering of each reading of the date is tried.
        for d in date_readings(raw):
            for label, fmt in (("day/month/year", "%d/%m/%Y"), ("day-month-year", "%d-%m-%Y"),
                               ("day.month.year", "%d.%m.%Y"), ("ISO date", "%Y-%m-%d"),
                               ("day-Mon-year", "%d-%b-%Y"), ("day-Mon-yy", "%d-%b-%y"),
                               ("day Mon year", "%d %b %Y"), ("day Month year", "%d %B %Y"),
                               ("Mon day, year", "%b %d, %Y")):
                txt = d.strftime(fmt)
                add(label, txt)
                if txt[0] == "0":
                    add(label + ", no leading zero", txt[1:])
        return out

    add("as recorded", raw)
    is_neg = num < 0
    mag = abs(num)

    def add_form(label, text, min_digits=1):
        """One rendering of the magnitude, in both the signs a document might
        print it with. A negative is bracketed at least as often as it is given a
        minus sign, and it is bracketed at whatever scale the column heading
        declares - a P&L shows a 1,120,000 finance cost as '(1,120)' under
        AED'000. Generating the bracket only at full scale misses that."""
        if is_neg:
            add(label + ", in parentheses", "(" + text + ")", min_digits)
            add(label + ", with a minus sign", "-" + text, min_digits)
        else:
            add(label, text, min_digits)

    add_form("comma-grouped", _fmt_group(mag))
    add_form("plain digits", str(_round_half_up(mag)))
    add_form("two decimals", f"{mag:,.2f}")
    if k1000 or mag >= 100_000:
        add_form("in thousands", _fmt_group(mag / 1000.0), 3)
        add_form("in thousands, one decimal", f"{mag / 1000.0:,.1f}", 3)
    if mag >= 1_000_000:
        add_form("in millions", f"{mag / 1_000_000.0:,.2f}", 3)
        add_form("in millions, one decimal", f"{mag / 1_000_000.0:,.1f}", 3)
    return out


def _page_lines(page):
    """One page as fixed-width lines, and whether layout mode produced them.

    Layout mode is what preserves the column positions; plain extraction collapses
    a table into prose, so a box drawn on it sits at the right characters but not
    at the place on the page they were printed. Which of the two ran is returned
    rather than assumed, because an answer that claims a laid-out page and shows a
    collapsed one is a box the reviewer cannot trust and cannot tell apart.
    """
    laid_out = True
    try:
        txt = page.extract_text(extraction_mode="layout")
    except Exception:
        # Older pypdf, or a page layout mode cannot walk: the value can still be
        # found on its line, and the answer says the columns were lost.
        laid_out = False
        txt = page.extract_text() or ""
    lines = (txt or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return [ln[:MAX_LINE_CHARS] for ln in lines[:MAX_LINES]], laid_out


def _find_in_lines(lines, needle):
    """Character spans of `needle` in `lines`. A numeric needle must not match
    inside a longer number - '250' is in '41250000' and boxing that would point
    the reviewer at the wrong figure - so digit runs are required to end at the
    boundary. Case-insensitive for text needles, exact for numbers."""
    numeric = not _WORDY.search(needle)
    hits = []
    hay_fn = (lambda s: s) if numeric else (lambda s: s.lower())
    nd = hay_fn(needle)
    for i, line in enumerate(lines):
        hay = hay_fn(line)
        start = 0
        while True:
            j = hay.find(nd, start)
            if j < 0:
                break
            start = j + 1
            if numeric:
                before = line[j - 1] if j > 0 else " "
                after = line[j + len(needle)] if j + len(needle) < len(line) else " "
                if before.isdigit() or after.isdigit():
                    continue
                if before in ".," and j >= 2 and line[j - 2].isdigit():
                    continue    # the tail of a longer grouped number
            hits.append({"line": i, "col": j, "len": len(needle)})
            if len(hits) >= 8:
                return hits
    return hits


def _locator_needles(locator):
    """The extractor's locator is a path like 'Statement of Profit or Loss >
    Net profit for the year'. Its last leg is the row label actually printed on
    the page; the earlier legs name the statement. Try the most specific first."""
    parts = [p.strip() for p in str(locator or "").split(">") if p.strip()]
    return [p for p in reversed(parts) if len(p) >= 4]


_PARSED = {}   # (sha1, page_range) -> (first page, laid-out pages)


def locate(pdf_bytes, value, locator=None, k1000=False, page0=1, page_range=None):
    """Find `value` in a PDF's text layer and say where.

    `page0` is the page number the file's first page has in the ORIGINAL
    document, so a chunk extracted from pages 8-11 reports page 9 rather than
    its own page 2. Returns the page it settled on either way, so the reviewer
    always gets a page to look at - with a reason when there is no box.

    `page_range` is an inclusive 1-based range of pages inside THIS file to read,
    for when the file we hold is the whole document but the extraction only ever
    saw part of it. Its first page is the one `page0` names, so page numbers come
    out the same whether we opened the chunk or the original it was cut from.
    Without it the whole file is searched, which is what a chunk file wants.
    """
    try:
        from pypdf import PdfReader
    except Exception as exc:                      # pragma: no cover - image only
        return {"mode": MODE, "ok": False, "matched": False,
                "reason": f"the PDF reader is unavailable in this runtime ({exc})"}
    # A Word file, a spreadsheet or an image reaches here whenever that is what was
    # uploaded, and pypdf's own complaint about a .docx is "Stream has ended
    # unexpectedly" - which tells a reviewer nothing about why there is no box. The
    # header is checked first so the answer can name the actual reason. Scanned a
    # little way in: some generators put a banner ahead of the header.
    if b"%PDF-" not in (pdf_bytes or b"")[:1024]:
        return {"mode": MODE, "ok": False, "matched": False,
                "reason": "this document is not a PDF, so it has no printed page "
                          "layout to box a figure on - open the file to check the "
                          "figure by eye"}
    try:
        # A verify sweep asks about hundreds of figures in the same few documents;
        # laying a page out is the expensive part, so the read is kept per file.
        ck = (hashlib.sha1(pdf_bytes).hexdigest(), tuple(page_range) if page_range else None)
        cached = _PARSED.get(ck)
        if cached is None:
            reader = PdfReader(io.BytesIO(pdf_bytes))
            src = list(reader.pages)
            first = 1
            if page_range and src:
                # Clamped rather than trusted: the range comes off a stored string and
                # a range past the end of the file should narrow the search, not empty it.
                a = max(1, min(int(page_range[0] or 1), len(src)))
                b = max(a, min(int(page_range[1] or len(src)), len(src)))
                src, first = src[a - 1:b], a
            cached = (first, [_page_lines(p) for p in src])
            if len(_PARSED) >= 6:
                _PARSED.pop(next(iter(_PARSED)))
            _PARSED[ck] = cached
        first, read = cached
        pages = [lines for lines, _ in read]
        # One page that lost its layout is enough to stop calling the answer a
        # laid-out one: the reviewer is looking at whichever page the hit landed on.
        mode = MODE if all(ok for _, ok in read) else "plain"
    except Exception as exc:
        return {"mode": MODE, "ok": False, "matched": False,
                "reason": f"this file could not be read as a PDF ({exc})"}
    if not pages:
        return {"mode": mode, "ok": False, "matched": False,
                "reason": "the file has no pages"}

    needles = value_needles(value, k1000=k1000)
    # Pass 1: the value itself, in every form a document might print it. The
    # needle order is the priority order - a match on the recorded form beats a
    # match on a rounded one, and the answer names which form it was.
    for label, needle in needles:
        for idx, lines in enumerate(pages):
            hits = _find_in_lines(lines, needle)
            if hits:
                return {"mode": mode, "ok": True, "matched": True,
                        "variant": label, "needle": needle,
                        "page": page0 + idx, "localPage": first + idx,
                        "pageCount": len(pages), "lines": lines, "hits": hits,
                        "reason": None}

    # Pass 2: the locator label. Landing on the right line without the figure is
    # a finding, not a miss - it says the recorded value is not what is printed.
    for needle in _locator_needles(locator):
        for idx, lines in enumerate(pages):
            hits = _find_in_lines(lines, needle)
            if hits:
                return {"mode": mode, "ok": True, "matched": False,
                        "variant": None, "needle": needle,
                        "page": page0 + idx, "localPage": first + idx,
                        "pageCount": len(pages), "lines": lines, "hits": hits,
                        "locatorOnly": True,
                        "reason": "found the line the extractor cited, but the value "
                                  "recorded is not printed on it in any form we "
                                  "recognise - check the units and the figure"}

    empty = sum(1 for lines in pages if not any(ln.strip() for ln in lines))
    reason = ("these pages carry no text layer at all - the document is a scan, so "
              "the figure cannot be located without OCR"
              if empty == len(pages) else
              "the value is not printed on these pages in any form we recognise")
    return {"mode": mode, "ok": True, "matched": False, "variant": None,
            "needle": None, "page": page0, "localPage": first,
            "pageCount": len(pages), "lines": pages[0], "hits": [],
            "reason": reason}
