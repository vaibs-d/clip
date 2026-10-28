"""Decode a CCITT Group 4 fax image to a 1-bit PNG, in pure Python.

Why this is here. A scanner does not write one photograph per page; it writes
mixed raster content - a JPEG holding the page's background and colour, and a
bitonal fax-coded MASK holding the text. The Glazier pack's FY2024 audited
financial statements are exactly that: the JPEG layers of those pages are blank
letterhead, and every figure on them lives in a CCITTFaxDecode mask. Handing the
model the JPEGs alone would look like it worked and read a blank page. So the mask
has to be decoded, and Converse takes PNG.

No renderer is involved and none is available - PyMuPDF is AGPL, which rules it
out for a bank deployment, and no renderer wheel installs in this environment. But
none is needed: a fax mask is already the page, and Group 4 (ITU-T T.6) is a
compact, fully specified code. This module implements T.6 two-dimensional coding
and a minimal PNG writer, and nothing else.

Scope: K < 0 (pure two-dimensional G4) only, which is what PDF scanner output
uses. Group 3 one-dimensional and mixed coding raise ValueError rather than
returning a half-decoded page, because a plausible-looking wrong page in a credit
file is worse than a page reported as unreadable.
"""
import struct
import zlib

# ---- T.4 run-length codes -------------------------------------------------
# Terminating codes 0-63 and makeup codes, transcribed from ITU-T T.4 tables 2
# and 3. A single wrong bit here decodes as visible garbage, not as a subtly
# wrong number, which is why these are checked by looking at a decoded page.
_WHITE_TERM = [
    "00110101", "000111", "0111", "1000", "1011", "1100", "1110", "1111",
    "10011", "10100", "00111", "01000", "001000", "000011", "110100", "110101",
    "101010", "101011", "0100111", "0001100", "0001000", "0010111", "0000011",
    "0000100", "0101000", "0101011", "0010011", "0100100", "0011000", "00000010",
    "00000011", "00011010", "00011011", "00010010", "00010011", "00010100",
    "00010101", "00010110", "00010111", "00101000", "00101001", "00101010",
    "00101011", "00101100", "00101101", "00000100", "00000101", "00001010",
    "00001011", "01010010", "01010011", "01010100", "01010101", "00100100",
    "00100101", "01011000", "01011001", "01011010", "01011011", "01001010",
    "01001011", "00110010", "00110011", "00110100",
]
_WHITE_MAKEUP = {
    64: "11011", 128: "10010", 192: "010111", 256: "0110111", 320: "00110110",
    384: "00110111", 448: "01100100", 512: "01100101", 576: "01101000",
    640: "01100111", 704: "011001100", 768: "011001101", 832: "011010010",
    896: "011010011", 960: "011010100", 1024: "011010101", 1088: "011010110",
    1152: "011010111", 1216: "011011000", 1280: "011011001", 1344: "011011010",
    1408: "011011011", 1472: "010011000", 1536: "010011001", 1600: "010011010",
    1664: "011000", 1728: "010011011",
}
_BLACK_TERM = [
    "0000110111", "010", "11", "10", "011", "0011", "0010", "00011",
    "000101", "000100", "0000100", "0000101", "0000111", "00000100", "00000111",
    "000011000", "0000010111", "0000011000", "0000001000", "00001100111",
    "00001101000", "00001101100", "00000110111", "00000101000", "00000010111",
    "00000011000", "000011001010", "000011001011", "000011001100",
    "000011001101", "000001101000", "000001101001", "000001101010",
    "000001101011", "000011010010", "000011010011", "000011010100",
    "000011010101", "000011010110", "000011010111", "000001101100",
    "000001101101", "000011011010", "000011011011", "000001010100",
    "000001010101", "000001010110", "000001010111", "000001100100",
    "000001100101", "000001010010", "000001010011", "000000100100",
    "000000110111", "000000111000", "000000100111", "000000101000",
    "000001011000", "000001011001", "000000101011", "000000101100",
    "000001011010", "000001100110", "000001100111",
]
_BLACK_MAKEUP = {
    64: "0000001111", 128: "000011001000", 192: "000011001001",
    256: "000001011011", 320: "000000110011", 384: "000000110100",
    448: "000000110101", 512: "0000001101100", 576: "0000001101101",
    640: "0000001001010", 704: "0000001001011", 768: "0000001001100",
    832: "0000001001101", 896: "0000001110010", 960: "0000001110011",
    1024: "0000001110100", 1088: "0000001110101", 1152: "0000001110110",
    1216: "0000001110111", 1280: "0000001010010", 1344: "0000001010011",
    1408: "0000001010100", 1472: "0000001010101", 1536: "0000001011010",
    1600: "0000001011011", 1664: "0000001100100", 1728: "0000001100101",
}
# Extended makeup codes are shared by both colours (T.4 table 3, 1792 and up).
_EXT_MAKEUP = {
    1792: "00000001000", 1856: "00000001100", 1920: "00000001101",
    1984: "000000010010", 2048: "000000010011", 2112: "000000010100",
    2176: "000000010101", 2240: "000000010110", 2304: "000000010111",
    2368: "000000011100", 2432: "000000011101", 2496: "000000011110",
    2560: "000000011111",
}


def _table(term, makeup):
    t = {code: run for run, code in enumerate(term)}
    for run, code in makeup.items():
        t[code] = run
    for run, code in _EXT_MAKEUP.items():
        t[code] = run
    return t


_WHITE = _table(_WHITE_TERM, _WHITE_MAKEUP)
_BLACK = _table(_BLACK_TERM, _BLACK_MAKEUP)
_MAX_CODE = max(len(c) for c in list(_WHITE) + list(_BLACK))

# Two-dimensional mode codes (T.6 table 4). V(n) is a vertical mode whose new
# changing element sits n pixels from the reference line's b1.
_MODES = {
    "1": ("V", 0), "011": ("V", 1), "010": ("V", -1),
    "000011": ("V", 2), "000010": ("V", -2),
    "0000011": ("V", 3), "0000010": ("V", -3),
    "001": ("H", 0), "0001": ("P", 0),
}
_MAX_MODE = max(len(c) for c in _MODES)


class _Bits:
    """Most-significant-bit-first reader. `eof` is a state, not an exception: a
    fax stream ends mid-code routinely and the rows decoded so far are still the
    page."""

    def __init__(self, data):
        self.d = data
        self.i = 0
        self.n = len(data) * 8

    @property
    def eof(self):
        return self.i >= self.n

    def bit(self):
        if self.i >= self.n:
            raise EOFError
        b = (self.d[self.i >> 3] >> (7 - (self.i & 7))) & 1
        self.i += 1
        return b

    def align(self):
        self.i = (self.i + 7) & ~7


def _run(bits, table):
    """One run length. Makeup codes accumulate: a makeup code is always followed
    by another code for the same colour, and only a terminating code (< 64) ends
    the run."""
    total = 0
    while True:
        code = ""
        while len(code) <= _MAX_CODE:
            code += str(bits.bit())
            if code in table:
                break
        else:
            raise ValueError("bad run-length code")
        if code not in table:
            raise ValueError("bad run-length code")
        run = table[code]
        total += run
        if run < 64:
            return total


def _mode(bits):
    code = ""
    while len(code) <= _MAX_MODE:
        code += str(bits.bit())
        if code in _MODES:
            return _MODES[code]
        if code == "0000001":
            raise ValueError("T.6 extension code is not supported")
        if code == "00000001":
            return ("EOL", 0)      # start of EOFB - the page is finished
    raise ValueError("bad 2D mode code")


def decode_g4(data, columns, rows=0, k=-1, byte_align=False):
    """Group 4 rows as lists of CHANGING ELEMENTS, not as pixels.

    A row is the column indices where the colour flips, starting from white:
    `[12, 40]` is white to column 12, black to 40, white to the margin. That is
    the form the decoder works in anyway - the reference line for the next row is
    the change list, never a pixel array - and `to_png` packs bits straight from
    it, so nothing in this module ever expands a page to one byte per pixel.

    It matters at this size. A scanned A4 mask is 1653 x 2338 - 3.9 million
    pixels, against roughly fifty changes per row of text. Expanding first cost
    fifteen seconds per document on the Glazier FY2024 statements, and a credit
    file holds two hundred masks. Use `rows_to_bitmap` if pixels are what you
    actually want.

    `rows` is the expected height; 0 means "until the data runs out". Decoding
    stops early rather than raising when the stream ends mid-row, because the
    rows already read are real.
    """
    if k >= 0:
        raise ValueError("only K < 0 (Group 4) is supported, got K=%r" % (k,))
    bits = _Bits(data)
    ref = [columns, columns]        # imaginary all-white line above the first
    out = []
    while rows <= 0 or len(out) < rows:
        if bits.eof:
            break
        cur = []
        a0, color = -1, 0
        try:
            while a0 < columns:
                # b1: first changing element on the reference line right of a0
                # that changes TO the colour opposite `color`. Reference elements
                # alternate, even index changing to black, so the index parity
                # required is `color` itself.
                i = 0
                while i < len(ref) and ref[i] <= a0:
                    i += 1
                if (i & 1) != color:
                    i += 1
                b1 = ref[i] if i < len(ref) else columns
                b2 = ref[i + 1] if i + 1 < len(ref) else columns
                kind, delta = _mode(bits)
                if kind == "EOL":
                    raise EOFError
                if kind == "P":
                    a0 = b2
                elif kind == "H":
                    start = 0 if a0 < 0 else a0
                    r1 = _run(bits, _BLACK if color else _WHITE)
                    r2 = _run(bits, _WHITE if color else _BLACK)
                    a1 = min(start + r1, columns)
                    a2 = min(a1 + r2, columns)
                    cur.append(a1)
                    cur.append(a2)
                    a0 = a2
                else:
                    a1 = min(max(b1 + delta, 0), columns)
                    cur.append(a1)
                    a0 = a1
                    color ^= 1
        except (EOFError, ValueError):
            if cur:
                out.append(cur)
            break
        out.append(cur)
        ref = cur + [columns, columns]
        if byte_align:
            bits.align()
    return out


def _black_runs(changes, columns):
    """The (start, end) of every black run in a change list.

    The first changing element is a white-to-black transition, so the black runs
    are the consecutive pairs; an odd final element is a run reaching the margin.
    """
    for j in range(0, len(changes) - 1, 2):
        a, b = changes[j], min(changes[j + 1], columns)
        if b > a:
            yield a, b
    if len(changes) % 2:
        a = changes[-1]
        if a < columns:
            yield a, columns


def rows_to_bitmap(rows, columns):
    """Change lists -> one bytearray per row, 1 = black.

    Nothing in this module needs this - `to_png` packs from the runs directly.
    It exists because a change list is the wrong thing to hand anyone who wants
    to look at a pixel, and writing the expansion by hand invites getting the
    odd-final-element case wrong.
    """
    out = []
    for changes in rows:
        row = bytearray(columns)
        for a, b in _black_runs(changes, columns):
            row[a:b] = b"\x01" * (b - a)
        out.append(row)
    return out


def _chunk(tag, payload):
    return (struct.pack(">I", len(payload)) + tag + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))


#: 255 - i, for flipping a packed row when the stencil paints its white runs.
_COMPLEMENT = bytes(255 - i for i in range(256))


def _clear(buf, a, b):
    """Zero bits [a, b) of a most-significant-bit-first bit buffer.

    Whole bytes go in one slice assignment, so the cost is the number of runs
    rather than the number of pixels. The partial byte at the end is written
    before the middle is zeroed, since the slice below stops short of it.
    """
    if b <= a:
        return
    fa, fb = a >> 3, b >> 3
    if fa == fb:
        keep = ~((0xFF >> (a & 7)) ^ (0xFF >> (b & 7))) & 0xFF
        buf[fa] &= keep
        return
    if a & 7:
        buf[fa] &= ~(0xFF >> (a & 7)) & 0xFF   # keep the bits above a
        fa += 1
    if b & 7:
        buf[fb] &= 0xFF >> (b & 7)             # keep the bits from b on
    if fb > fa:
        buf[fa:fb] = b"\x00" * (fb - fa)


def to_png(rows, columns, invert=False):
    """A 1-bit greyscale PNG from `decode_g4` rows. Black ink becomes a 0 bit,
    which renders black - so the PNG looks like the page, not its negative.

    Bits are written per RUN, not per pixel: a row starts as all-white and each
    black run is cleared in place. See `decode_g4` for why that is not a
    micro-optimisation at 3.9 megapixels a page.
    """
    h = len(rows)
    stride = (columns + 7) // 8
    blank = b"\xff" * stride                   # all white; pad bits are ignored
    raw = bytearray()
    for changes in rows:
        raw.append(0)                          # filter type: none
        packed = bytearray(blank)
        for a, b in _black_runs(changes, columns):
            _clear(packed, a, b)
        raw += packed.translate(_COMPLEMENT) if invert else packed
    return (b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", struct.pack(">IIBBBBB", columns, h, 1, 0, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + _chunk(b"IEND", b""))


def fax_to_png(data, columns, rows=0, k=-1, byte_align=False, invert=False):
    """CCITT G4 stream -> PNG bytes, or None if nothing decoded.

    `invert` is for a stencil declared `/Decode [1 0]`, where it is the white
    runs that paint. It is NOT driven by the filter's BlackIs1 parameter: that
    describes how samples would have been written, and this decoder works in
    runs, so it already knows which runs are ink.
    """
    px = decode_g4(data, columns, rows=rows, k=k, byte_align=byte_align)
    if not px:
        return None
    return to_png(px, columns, invert=invert)
