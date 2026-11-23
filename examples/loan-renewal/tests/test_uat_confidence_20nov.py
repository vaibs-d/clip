"""Bank call 20 Nov: the downloaded LA colours each cell by how sure the read was -
red for low, orange for medium - keeping the cell's own format; high stays the
usual yellow."""
import io
import pathlib
import re
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import la_workbook as W  # noqa: E402

TPL = (ROOT / "data" / "la-template.xlsx").read_bytes()


def _fill_of(out, addr):
    z = zipfile.ZipFile(io.BytesIO(out))
    st = z.read("xl/styles.xml").decode()
    fills = re.findall(r"<fill>.*?</fill>|<fill/>", re.search(r"<fills[^>]*>(.*?)</fills>", st, re.S).group(1), re.S)
    xfs = re.findall(r"<xf\b[^>]*?(?:/>|>.*?</xf>)", re.search(r"<cellXfs[^>]*>(.*?)</cellXfs>", st, re.S).group(1), re.S)
    for n in z.namelist():
        if not n.startswith("xl/worksheets/sheet"):
            continue
        m = re.search(r'<c r="%s"[^>]*\bs="(\d+)"' % addr, z.read(n).decode())
        if m:
            fid = int(re.search(r'fillId="(\d+)"', xfs[int(m.group(1))]).group(1))
            rgb = re.search(r'fgColor rgb="([0-9A-F]+)"', fills[fid])
            return rgb.group(1) if rgb else None
    return None


def test_low_and_medium_cells_take_their_colour():
    vals = {"LA": {"B29": 407052, "B97": 592948, "L4": "Some RM"}}
    out, rep = W.fill_template(TPL, vals, highlight=True, confidence={"LA": {"B29": "low", "B97": "medium"}})
    assert rep["written"] == 3
    assert _fill_of(out, "B29") == W.Workbook.CONFIDENCE_RGB["low"]
    assert _fill_of(out, "B97") == W.Workbook.CONFIDENCE_RGB["medium"]
    assert _fill_of(out, "L4") == W.Workbook.HIGHLIGHT_RGB


def test_no_confidence_is_the_old_yellow():
    out, _ = W.fill_template(TPL, {"LA": {"B29": 1}}, highlight=True)
    assert _fill_of(out, "B29") == W.Workbook.HIGHLIGHT_RGB


def test_confidence_fills_stand_apart_from_highlight():
    # 22 Nov: the first fills (FDD7D3 / FDE6CC) were hard to tell from the pale-yellow highlight.
    rgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (2, 4, 6))
    hl = rgb(W.Workbook.HIGHLIGHT_RGB)
    for lv in ('low', 'medium'):
        c = rgb(W.Workbook.CONFIDENCE_RGB[lv])
        assert sum((a - b) ** 2 for a, b in zip(c, hl)) ** .5 > 60, lv


if __name__ == "__main__":
    test_low_and_medium_cells_take_their_colour()
    test_no_confidence_is_the_old_yellow()
    test_confidence_fills_stand_apart_from_highlight()
    print("ok test_uat_confidence_20nov")

