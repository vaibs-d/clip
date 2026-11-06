"""Rows added to the LA: every reference follows, and nothing else moves."""
import io, os, re, sys, warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import la_workbook as wb

TPL = os.path.join(HERE, "..", "data", "la-template.xlsx")


def test_shift_formula():
    m = wb.row_map([(83, 3)])
    s = wb.shift_formula
    assert s("=SUM(B77:B84)+C50", "LA", True, m) == "=SUM(B77:B87)+C50"
    assert s('=LA!A90&"A90"', "LA", False, m) == '=LA!A93&"A90"'
    assert s("='LA'!$A$90", "LA", False, m) == "='LA'!$A$93"
    assert s("=CAM!A90+A90", "LA", False, m) == "=CAM!A90+A90"
    assert s("=CAM!A90+A90", "LA", True, m) == "=CAM!A90+A93"
    assert s("=LOG10(A90)", "LA", True, m) == "=LOG10(A93)"


def _load(data):
    import openpyxl
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return openpyxl.load_workbook(io.BytesIO(data))


def test_insert_on_the_real_template():
    try:
        import openpyxl  # noqa
    except ImportError:
        return
    raw = open(TPL, "rb").read()
    w = wb.Workbook(raw)
    w.insert_rows("LA", [(83, 3)])
    a, b = _load(raw), _load(w.to_bytes())
    la0, la1 = a["LA"], b["LA"]
    m = wb.row_map([(83, 3)])
    # Every label and every formula below the insert moved by exactly three rows.
    for row in la0.iter_rows():
        for c in row:
            if c.value is None:
                continue
            got = la1.cell(m(c.row), c.column).value
            if isinstance(c.value, str) and c.value.startswith("="):
                assert got == wb.shift_formula(c.value, "LA", True, m), c.coordinate
            else:
                assert got == c.value, c.coordinate
    # Other sheets' formulas follow; their own cells do not move.
    for name in a.sheetnames:
        if name == "LA":
            continue
        for row in a[name].iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("="):
                    assert b[name][c.coordinate].value == wb.shift_formula(c.value, "LA", False, m), name + c.coordinate
    # Merges: the same count plus the copied row's, each moved.
    before = {str(r) for r in la0.merged_cells.ranges}
    after = {str(r) for r in la1.merged_cells.ranges}
    copied = sum(1 for r in la0.merged_cells.ranges if r.min_row == r.max_row == 83)
    assert len(after) == len(before) + 3 * copied
    # A new row is styled like its source and empty of values.
    assert la1.row_dimensions[84].height == la1.row_dimensions[83].height
    assert la1["A84"].value is None and la1["A85"].value is None
    assert la1["A84"]._style == la1["A83"]._style
    # Print area and dropdowns came along.
    assert "350" in str(b["LA"].print_area)
    assert any("D5" in str(d.sqref) for d in la1.data_validations.dataValidation)


def test_fill_with_overflow():
    try:
        import openpyxl  # noqa
    except ImportError:
        return
    raw = open(TPL, "rb").read()
    out, rep = wb.fill_template(
        raw, {"LA": {"A77": "first", "A84": "row 84", "A85": "FIN", "C230": "Yes"}},
        percent={"LA": ["E84"]},
        overflow={"LA": [{"r1": 84, "rows": {85: {"A": "row 85", "E": 0.5}, 86: {"A": "row 86"}}}]})
    la = _load(out)["LA"]
    assert rep["rowsAdded"] == {"LA": 2}
    assert [la["A%d" % r].value for r in (77, 84, 85, 86)] == ["first", "row 84", "row 85", "row 86"]
    assert la["A87"].value == "FIN"
    assert la["C232"].value == "Yes"
    assert "%" in la["E85"].number_format


def test_overflow_below_keeps_the_labelled_row():
    try:
        import openpyxl  # noqa
    except ImportError:
        return
    raw = open(TPL, "rb").read()
    out, _ = wb.fill_template(raw, {"LA": {"A90": "YTD"}},
                              overflow={"LA": [{"r1": 90, "below": True, "rows": {91: {"A": "Co"}, 92: {"A": "Total"}}}]})
    la = _load(out)["LA"]
    assert [la["A90"].value, la["A91"].value, la["A92"].value] == ["YTD", "Co", "Total"]


def test_two_tables_and_a_row_under_a_total():
    try:
        import openpyxl  # noqa
    except ImportError:
        return
    raw = open(TPL, "rb").read()
    out, rep = wb.fill_template(raw, {"LA": {"A125": "last"}}, overflow={"LA": [
        {"r1": 125, "rows": {126: {"A": "extra"}}},
        {"r1": 126, "below": True, "plain": True, "rows": {127: {"A": "PY figures", "B": 5}}}]})
    la = _load(out)["LA"]
    assert rep["rowsAdded"] == {"LA": 2}
    assert la["A125"].value == "last" and la["A126"].value == "extra"
    assert la["A128"].value == "PY figures" and la["B128"].value == 5
    assert la["C128"].value is None
    assert la["B127"].value == "=SUM(B111:B126)"


def test_nil_on_an_added_row():
    import sme_la as L
    assert L.nil_totals_of_row({"D": "Nil", "E": "Nil", "F": "Nil", "G": "Nil"}) == {"H": "Nil", "I": "Nil"}
    assert L.nil_totals_of_row({"D": 100, "F": "Nil", "E": 5, "G": 6}) == {"H": 100}
