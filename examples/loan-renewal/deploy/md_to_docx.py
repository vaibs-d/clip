#!/usr/bin/env python3
"""Convert a Markdown file to a DOCX using only the Python standard library.

A .docx is an OOXML zip. This handles the constructs used in EXTRACTORS.md:
headings, paragraphs, bold/inline-code runs, bullet + numbered lists,
fenced code blocks (including mermaid, rendered verbatim in a mono box),
pipe tables, and horizontal rules. Not a general Markdown engine - just
enough to produce a clean, readable document.
"""
import re
import os
import struct
import sys
import zipfile
from html import escape

# Populated during a conversion run: maps a diagram index to embedded-image info.
_MEDIA = []  # list of dicts: {rid, part, path, cx, cy}
_IMG_DIR = "docs/img"


def _png_size(path):
    """Return (width, height) in pixels from a PNG IHDR."""
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return (800, 600)
    w, h = struct.unpack(">II", head[16:24])
    return (w, h)


def _emu_fit(px_w, px_h, max_in=6.3):
    """Scale a pixel size (assumed 96 dpi) to EMUs, capped at max_in inches wide."""
    EMU_PER_IN = 914400
    in_w = px_w / 96.0
    in_h = px_h / 96.0
    if in_w > max_in:
        scale = max_in / in_w
        in_w *= scale
        in_h *= scale
    return int(in_w * EMU_PER_IN), int(in_h * EMU_PER_IN)


def image_paragraph(diagram_index):
    """Register docs/img/diagramN.png as an embedded image and return its XML.
    Returns None if the image is missing (caller falls back to source text)."""
    path = os.path.join(_IMG_DIR, f"diagram{diagram_index}.png")
    if not os.path.isfile(path):
        return None
    idx = len(_MEDIA) + 1
    rid = f"rIdImg{idx}"
    part = f"media/image{idx}.png"
    cx, cy = _emu_fit(*_png_size(path))
    _MEDIA.append({"rid": rid, "part": part, "path": path, "cx": cx, "cy": cy})
    drawing = (
        '<w:r><w:drawing>'
        f'<wp:inline distT="0" distB="0" distL="0" distR="0" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
        f'<wp:extent cx="{cx}" cy="{cy}"/>'
        '<wp:effectExtent l="0" t="0" r="0" b="0"/>'
        f'<wp:docPr id="{idx}" name="Diagram {diagram_index}"/>'
        '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:nvPicPr>'
        f'<pic:cNvPr id="{idx}" name="Diagram {diagram_index}"/>'
        '<pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{rid}" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>'
        '<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        '<pic:spPr><a:xfrm><a:off x="0" y="0"/>'
        f'<a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
        '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>'
    )
    cap = ('<w:p><w:pPr><w:pStyle w:val="Caption"/></w:pPr>'
           f'<w:r><w:rPr><w:i/></w:rPr><w:t>Diagram {diagram_index}</w:t></w:r></w:p>')
    return f'<w:p><w:pPr><w:jc w:val="center"/></w:pPr>{drawing}</w:p>{cap}'


def xml_escape(text):
    return escape(text, quote=False)


def runs_from_inline(text):
    """Turn inline markdown (**bold**, `code`, [link](url)) into run XML."""
    # Strip link syntax to just the visible text.
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    runs = []
    # Tokenize on ** and `.
    pattern = re.compile(r"(\*\*.+?\*\*|`[^`]+`)")
    pos = 0
    for m in pattern.finditer(text):
        if m.start() > pos:
            runs.append(("normal", text[pos:m.start()]))
        tok = m.group(0)
        if tok.startswith("**"):
            runs.append(("bold", tok[2:-2]))
        else:
            runs.append(("code", tok[1:-1]))
        pos = m.end()
    if pos < len(text):
        runs.append(("normal", text[pos:]))
    if not runs:
        runs = [("normal", "")]
    xml = []
    for kind, val in runs:
        val = xml_escape(val)
        if kind == "bold":
            xml.append(f'<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">{val}</w:t></w:r>')
        elif kind == "code":
            xml.append(f'<w:r><w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>'
                       f'<w:shd w:val="clear" w:fill="F2F2F2"/></w:rPr>'
                       f'<w:t xml:space="preserve">{val}</w:t></w:r>')
        else:
            xml.append(f'<w:r><w:t xml:space="preserve">{val}</w:t></w:r>')
    return "".join(xml)


def para(text, style=None, runs_xml=None):
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    body = runs_xml if runs_xml is not None else runs_from_inline(text)
    return f"<w:p>{ppr}{body}</w:p>"


def heading(text, level):
    return para(text, style=f"Heading{level}")


def code_block(lines, mermaid=False):
    label = ""
    if mermaid:
        label = ('<w:p><w:pPr><w:pStyle w:val="Caption"/></w:pPr>'
                 '<w:r><w:rPr><w:i/></w:rPr><w:t>Diagram (Mermaid source)</w:t></w:r></w:p>')
    out = [label]
    for ln in lines:
        run = (f'<w:r><w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>'
               f'<w:sz w:val="18"/></w:rPr>'
               f'<w:t xml:space="preserve">{xml_escape(ln)}</w:t></w:r>')
        out.append(f'<w:p><w:pPr><w:pStyle w:val="CodeBlock"/></w:pPr>{run}</w:p>')
    return "".join(out)


def table(rows):
    """rows: list of list of cell strings; first row is header."""
    def cell(content, header=False):
        shd = '<w:shd w:val="clear" w:fill="1F2937"/>' if header else ""
        tcpr = f'<w:tcPr><w:tcBorders>' \
               f'<w:top w:val="single" w:sz="4" w:color="CCCCCC"/>' \
               f'<w:left w:val="single" w:sz="4" w:color="CCCCCC"/>' \
               f'<w:bottom w:val="single" w:sz="4" w:color="CCCCCC"/>' \
               f'<w:right w:val="single" w:sz="4" w:color="CCCCCC"/>' \
               f'</w:tcBorders>{shd}</w:tcPr>'
        if header:
            body = (f'<w:r><w:rPr><w:b/><w:color w:val="FFFFFF"/></w:rPr>'
                    f'<w:t xml:space="preserve">{xml_escape(content)}</w:t></w:r>')
            ppr = '<w:pPr><w:spacing w:before="20" w:after="20"/></w:pPr>'
        else:
            body = runs_from_inline(content)
            ppr = '<w:pPr><w:spacing w:before="20" w:after="20"/></w:pPr>'
        return f'<w:tc>{tcpr}<w:p>{ppr}{body}</w:p></w:tc>'

    tbl_pr = ('<w:tblPr><w:tblStyle w:val="TableGrid"/>'
              '<w:tblW w:w="0" w:type="auto"/>'
              '<w:tblBorders>'
              '<w:top w:val="single" w:sz="4" w:color="CCCCCC"/>'
              '<w:left w:val="single" w:sz="4" w:color="CCCCCC"/>'
              '<w:bottom w:val="single" w:sz="4" w:color="CCCCCC"/>'
              '<w:right w:val="single" w:sz="4" w:color="CCCCCC"/>'
              '<w:insideH w:val="single" w:sz="4" w:color="CCCCCC"/>'
              '<w:insideV w:val="single" w:sz="4" w:color="CCCCCC"/>'
              '</w:tblBorders></w:tblPr>')
    out = [f"<w:tbl>{tbl_pr}"]
    for i, r in enumerate(rows):
        cells = "".join(cell(c, header=(i == 0)) for c in r)
        out.append(f"<w:tr>{cells}</w:tr>")
    out.append("</w:tbl>")
    # Trailing empty paragraph so consecutive tables don't merge.
    out.append("<w:p/>")
    return "".join(out)


def is_table_sep(line):
    return bool(re.match(r"^\s*\|?\s*:?-{2,}", line)) and "|" in line and set(line.strip()) <= set("|:- ")


def split_row(line):
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def convert(md_text):
    lines = md_text.split("\n")
    body = []
    mermaid_count = 0
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Fenced code block
        m = re.match(r"^```(\w*)", stripped)
        if m:
            lang = m.group(1)
            block = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1  # skip closing fence
            if lang == "mermaid":
                mermaid_count += 1
                img = image_paragraph(mermaid_count)
                if img is not None:
                    body.append(img)
                else:
                    body.append(code_block(block, mermaid=True))
            else:
                body.append(code_block(block))
            continue

        # Table
        if "|" in line and i + 1 < n and is_table_sep(lines[i + 1]):
            header = split_row(line)
            rows = [header]
            i += 2
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(split_row(lines[i]))
                i += 1
            body.append(table(rows))
            continue

        # Horizontal rule
        if re.match(r"^\s*---+\s*$", line):
            body.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" '
                        'w:space="1" w:color="CCCCCC"/></w:pBdr></w:pPr></w:p>')
            i += 1
            continue

        # Headings
        hm = re.match(r"^(#{1,6})\s+(.*)$", line)
        if hm:
            level = min(len(hm.group(1)), 6)
            body.append(heading(hm.group(2).strip(), level))
            i += 1
            continue

        # Bullet list
        bm = re.match(r"^(\s*)[-*]\s+(.*)$", line)
        if bm:
            indent = len(bm.group(1)) // 2
            text = bm.group(2)
            ilvl = min(indent, 2)
            ppr = (f'<w:pPr><w:pStyle w:val="ListBullet"/>'
                   f'<w:numPr><w:ilvl w:val="{ilvl}"/><w:numId w:val="1"/></w:numPr></w:pPr>')
            body.append(f"<w:p>{ppr}{runs_from_inline(text)}</w:p>")
            i += 1
            continue

        # Numbered list
        nm = re.match(r"^(\s*)\d+\.\s+(.*)$", line)
        if nm:
            indent = len(nm.group(1)) // 3
            text = nm.group(2)
            ilvl = min(indent, 2)
            ppr = (f'<w:pPr><w:pStyle w:val="ListNumber"/>'
                   f'<w:numPr><w:ilvl w:val="{ilvl}"/><w:numId w:val="2"/></w:numPr></w:pPr>')
            body.append(f"<w:p>{ppr}{runs_from_inline(text)}</w:p>")
            i += 1
            continue

        # Blank line
        if stripped == "":
            i += 1
            continue

        # Plain paragraph (may span wrapped lines until blank/structural)
        buf = [line]
        i += 1
        while i < n:
            nxt = lines[i]
            if (nxt.strip() == "" or re.match(r"^#{1,6}\s", nxt) or nxt.strip().startswith("```")
                    or re.match(r"^\s*[-*]\s", nxt) or re.match(r"^\s*\d+\.\s", nxt)
                    or ("|" in nxt and i + 1 < n and is_table_sep(lines[i + 1]))
                    or re.match(r"^\s*---+\s*$", nxt)):
                break
            buf.append(nxt)
            i += 1
        body.append(para(" ".join(s.strip() for s in buf)))

    return "".join(body)


STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:sz w:val="21"/></w:rPr></w:rPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:before="360" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:color w:val="111827"/><w:sz w:val="40"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:before="300" w:after="100"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:color w:val="1F2937"/><w:sz w:val="30"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="2"/></w:pPr><w:rPr><w:b/><w:color w:val="374151"/><w:sz w:val="26"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading4"><w:name w:val="heading 4"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:before="200" w:after="60"/><w:outlineLvl w:val="3"/></w:pPr><w:rPr><w:b/><w:color w:val="4B5563"/><w:sz w:val="23"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading5"><w:name w:val="heading 5"/><w:basedOn w:val="Normal"/><w:rPr><w:b/><w:sz w:val="21"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading6"><w:name w:val="heading 6"/><w:basedOn w:val="Normal"/><w:rPr><w:b/><w:i/><w:sz w:val="21"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="CodeBlock"><w:name w:val="Code Block"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/><w:shd w:val="clear" w:fill="F6F8FA"/><w:ind w:left="120" w:right="120"/></w:pPr><w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/><w:sz w:val="18"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Caption"><w:name w:val="Caption"/><w:basedOn w:val="Normal"/><w:rPr><w:i/><w:color w:val="6B7280"/><w:sz w:val="18"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:after="40"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="ListNumber"><w:name w:val="List Number"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:after="40"/></w:pPr></w:style>
<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders><w:top w:val="single" w:sz="4" w:color="CCCCCC"/><w:left w:val="single" w:sz="4" w:color="CCCCCC"/><w:bottom w:val="single" w:sz="4" w:color="CCCCCC"/><w:right w:val="single" w:sz="4" w:color="CCCCCC"/><w:insideH w:val="single" w:sz="4" w:color="CCCCCC"/><w:insideV w:val="single" w:sz="4" w:color="CCCCCC"/></w:tblBorders></w:tblPr></w:style>
</w:styles>"""

NUMBERING = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>
<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="&#8226;"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="360" w:hanging="360"/></w:pPr></w:lvl>
<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="&#9702;"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>
<w:lvl w:ilvl="2"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="&#9642;"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="1080" w:hanging="360"/></w:pPr></w:lvl>
</w:abstractNum>
<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/>
<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="360" w:hanging="360"/></w:pPr></w:lvl>
<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/><w:lvlText w:val="%2."/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>
<w:lvl w:ilvl="2"><w:start w:val="1"/><w:numFmt w:val="lowerRoman"/><w:lvlText w:val="%3."/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="1080" w:hanging="360"/></w:pPr></w:lvl>
</w:abstractNum>
<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>
<w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>
</w:numbering>"""

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Default Extension="png" ContentType="image/png"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>
<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>
<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>
</Types>"""

RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>
<Relationship Id="rIdHdr1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>
<Relationship Id="rIdFtr1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>
</Relationships>"""

DOC_TITLE = "LA Renewal Agent"
DOC_SUBTITLE = "Document Extractors, Data Fields, AECB Coverage and Calculations"
DOC_CONFIDENTIAL = "Confidential - Internal Use Only"


def _t(text, bold=False, italic=False, sz=None, color=None, caps=False):
    rpr = []
    if bold:
        rpr.append("<w:b/>")
    if italic:
        rpr.append("<w:i/>")
    if caps:
        rpr.append('<w:caps/>')
    if sz:
        rpr.append(f'<w:sz w:val="{sz}"/>')
    if color:
        rpr.append(f'<w:color w:val="{color}"/>')
    rpr_xml = f"<w:rPr>{''.join(rpr)}</w:rPr>" if rpr else ""
    return f'<w:r>{rpr_xml}<w:t xml:space="preserve">{xml_escape(text)}</w:t></w:r>'


def cover_page(title, subtitle, meta_lines):
    """A centered title block occupying the first page."""
    p = []
    # Top spacing.
    for _ in range(6):
        p.append('<w:p/>')
    # Accent rule.
    p.append('<w:p><w:pPr><w:jc w:val="center"/><w:pBdr>'
             '<w:bottom w:val="single" w:sz="24" w:space="1" w:color="0F766E"/>'
             '</w:pBdr></w:pPr></w:p>')
    # Title.
    p.append('<w:p><w:pPr><w:jc w:val="center"/><w:spacing w:before="360" w:after="120"/></w:pPr>'
             + _t(title, bold=True, sz="64", color="111827") + '</w:p>')
    # Subtitle.
    p.append('<w:p><w:pPr><w:jc w:val="center"/><w:spacing w:after="120"/></w:pPr>'
             + _t(subtitle, sz="30", color="0F766E") + '</w:p>')
    # Bottom accent rule.
    p.append('<w:p><w:pPr><w:jc w:val="center"/><w:pBdr>'
             '<w:bottom w:val="single" w:sz="12" w:space="1" w:color="CCCCCC"/>'
             '</w:pBdr></w:pPr></w:p>')
    for _ in range(10):
        p.append('<w:p/>')
    # Meta block (date / owner / classification).
    for line in meta_lines:
        p.append('<w:p><w:pPr><w:jc w:val="center"/><w:spacing w:after="40"/></w:pPr>'
                 + _t(line, sz="20", color="6B7280") + '</w:p>')
    return "".join(p)


def _header_xml():
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:p><w:pPr><w:pBdr>'
            '<w:bottom w:val="single" w:sz="4" w:space="4" w:color="D1D5DB"/></w:pBdr>'
            '<w:tabs><w:tab w:val="right" w:pos="9360"/></w:tabs></w:pPr>'
            + _t(DOC_TITLE, bold=True, sz="16", color="374151")
            + '<w:r><w:tab/></w:r>'
            + _t(DOC_CONFIDENTIAL, italic=True, sz="16", color="9CA3AF")
            + '</w:p></w:hdr>')


def _footer_xml():
    page = ('<w:r><w:rPr><w:sz w:val="16"/><w:color w:val="6B7280"/></w:rPr>'
            '<w:fldChar w:fldCharType="begin"/></w:r>'
            '<w:r><w:rPr><w:sz w:val="16"/><w:color w:val="6B7280"/></w:rPr>'
            '<w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
            '<w:r><w:rPr><w:sz w:val="16"/><w:color w:val="6B7280"/></w:rPr>'
            '<w:fldChar w:fldCharType="end"/></w:r>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:p><w:pPr><w:pBdr>'
            '<w:top w:val="single" w:sz="4" w:space="4" w:color="D1D5DB"/></w:pBdr>'
            '<w:tabs><w:tab w:val="center" w:pos="4680"/>'
            '<w:tab w:val="right" w:pos="9360"/></w:tabs></w:pPr>'
            + _t(DOC_TITLE, sz="16", color="9CA3AF")
            + '<w:r><w:tab/></w:r>' + page
            + '<w:r><w:tab/></w:r>'
            + _t(DOC_CONFIDENTIAL, sz="16", color="9CA3AF")
            + '</w:p></w:ftr>')


def build_docx(md_path, out_path):
    _MEDIA.clear()
    with open(md_path, "r", encoding="utf-8") as f:
        md = f.read()
    body = convert(md)

    import datetime
    meta = [
        "Prepared for: Leadership Review",
        datetime.date.today().strftime("%d %B %Y"),
        DOC_CONFIDENTIAL,
    ]
    cover = cover_page(DOC_TITLE, DOC_SUBTITLE, meta)

    # Section 1 = title page (no header/footer). Ends with a section break
    # carried on the cover's final paragraph.
    cover_sect = (
        '<w:p><w:pPr><w:sectPr>'
        '<w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
        'w:header="720" w:footer="720" w:gutter="0"/>'
        '<w:titlePg/>'
        '</w:sectPr></w:pPr></w:p>'
    )

    # Section 2 = body, with running header + page-numbered footer.
    body_sect = (
        '<w:sectPr>'
        '<w:headerReference w:type="default" r:id="rIdHdr1" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>'
        '<w:footerReference w:type="default" r:id="rIdFtr1" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>'
        '<w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
        'w:header="720" w:footer="720" w:gutter="0"/>'
        '<w:pgNumType w:start="1"/>'
        '</w:sectPr>'
    )

    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{cover}{cover_sect}{body}{body_sect}</w:body></w:document>'
    )
    img_rels = "".join(
        f'<Relationship Id="{m["rid"]}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        f'Target="{m["part"]}"/>'
        for m in _MEDIA
    )
    doc_rels = DOC_RELS.replace("</Relationships>", img_rels + "</Relationships>")
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", STYLES)
        z.writestr("word/numbering.xml", NUMBERING)
        z.writestr("word/header1.xml", _header_xml())
        z.writestr("word/footer1.xml", _footer_xml())
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        for m in _MEDIA:
            with open(m["path"], "rb") as imgf:
                z.writestr("word/" + m["part"], imgf.read())
    print(f"wrote {out_path} ({len(_MEDIA)} embedded diagram(s))")


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "EXTRACTORS.md"
    dst = sys.argv[2] if len(sys.argv) > 2 else "EXTRACTORS.docx"
    build_docx(src, dst)
