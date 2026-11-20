"""UAT 19 Nov, LA-9007889-c3 (Al Noor, co-borrower Al Tamani).
1 A CT payment slip for last year, or a CT receipt filed among the VAT returns, no longer
  sets the period or TRN the report gives the returns (it wrote 'FY Dec-2024' for a Dec-2025
  return, and the corporate-tax TRN for the VAT group).
2 A joint SAS workbook says whose each bank is: the company its bank sheet names.
3 The exposure read records the section each account and card is printed under."""
import ast, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = open(os.path.join(HERE, "..", "src", "agent.py"), encoding="utf8").read()
_tree = ast.parse(SRC)
NS = {"re": re}
WANT = {"_RETURN_FIGURES", "drop_side_paper_ids", "_pla_txt", "_pla_num", "_ap_month", "_ap_grid", "_ap_sas", "_sas_returns"}
for n in _tree.body:
    name = getattr(n, "name", None) or (n.targets[0].id if isinstance(n, ast.Assign)
                                         and isinstance(n.targets[0], ast.Name) else None)
    if name in WANT:
        exec(compile(ast.Module([n], []), "agent", "exec"), NS)


def test_payment_slips_do_not_set_the_return_period_or_trn():
    by_doc = {
        "corporate_tax": [
            {"data": {"tax_period": "Tax Year End Dec-2024", "tax_paid_aed": 51000}, "source": "p1-1"},
            {"data": {"tax_period": "Tax Year End Dec-2025", "trn": "100071063000001", "sales_aed": 29395387,
                      "net_profit_aed": 895761}, "source": "p1-7"}],
        "vat_returns": [
            {"data": {"trn": "100071063000001"}, "source": "p1-1"},
            {"data": {"trn": "100206757500003", "quarters": [{"period": "01/11/2025 - 31/01/2026"}]}, "source": "p1-3"}],
        "aecb": [{"data": {"report_date": "07 October 2026"}, "source": "p1-1"}],
    }
    keep = by_doc["corporate_tax"][0]
    out = NS["drop_side_paper_ids"](by_doc)
    assert out["corporate_tax"][0]["data"] == {"tax_paid_aed": 51000}
    assert out["corporate_tax"][1]["data"]["tax_period"] == "Tax Year End Dec-2025"
    assert out["vat_returns"][0]["data"] == {}
    assert out["vat_returns"][1]["data"]["trn"] == "100206757500003"
    assert out["aecb"][0]["data"] == {"report_date": "07 October 2026"}
    assert keep["data"]["tax_period"] == "Tax Year End Dec-2024"      # copied, not edited in place


def test_no_return_figures_anywhere_leaves_the_parts_alone():
    by_doc = {"corporate_tax": [{"data": {"tax_period": "Dec-2024", "trn": "1"}, "source": "p1-1"}]}
    assert NS["drop_side_paper_ids"](by_doc)["corporate_tax"][0]["data"] == {"tax_period": "Dec-2024", "trn": "1"}


class _C:
    def __init__(self, r, c, v): self.row, self.column, self.value = r, c, v


class _WS:
    def __init__(self, title, cells): self.title, self._cells = title, cells
    def iter_rows(self):
        rows = {}
        for (r, c), v in self._cells.items():
            rows.setdefault(r, []).append(_C(r, c, v))
        return [rows[r] for r in sorted(rows)]


class _WB:
    def __init__(self, sheets): self.worksheets = sheets; self.sheetnames = [s.title for s in sheets]
    def __getitem__(self, k): return next(s for s in self.worksheets if s.title == k)


def _bank(title, company, bank, acct):
    return _WS(title, {(4, 1): "No of months to be analysed", (4, 2): 6, (6, 1): "Name of the Company :", (6, 3): company,
                       (7, 1): "Name of the Bank :", (7, 3): bank, (8, 1): "Account No :", (8, 3): acct})


def test_each_bank_sheet_names_its_company():
    summ = _WS("Summary", {(2, 1): "Name of the Company", (2, 3): "AlTaqwaElectWareTrLLC",
                           (5, 1): "Turnover", (8, 1): "RAK BANK Borrower", (8, 3): 7721167.94,
                           (9, 1): "EmiratesNBD, UAE", (9, 3): 750854.46, (10, 1): "ADCB, UAE", (10, 3): 2911706.74,
                           (18, 1): "Total Turnover", (18, 3): 11383729.14,
                           (20, 1): "Average Balance", (23, 1): "RAK BANK Borrower", (23, 3): 575781.29,
                           (34, 1): "Total Average Balance", (34, 3): 575781.29})
    wb = _WB([summ, _WS("M-O-M", {}),
              _bank("Bank1", "AlTaqwaElectWareTrLLC", "RAK BANK Borrower", "0249007889001"),
              _bank("Bank3", "AL TAMANI SWITCHGEAR ASSEMBLY LLC SOLE PROPRIETORSHIP", "EmiratesNBD, UAE", "AE030331111222233334444"),
              _bank("Bank4", "AL NOOR ELECT WARE TR LLC", "ADCB, UAE", "AE840331555566667777888")])
    ap = NS["_ap_sas"](wb, "Standard Account Statement - 6M NOOR.xls")
    by = {a["label"]: a.get("company") for a in ap["accounts"]}
    assert by["EmiratesNBD, UAE"] == "AL TAMANI SWITCHGEAR ASSEMBLY LLC SOLE PROPRIETORSHIP"
    assert by["ADCB, UAE"] == "AL NOOR ELECT WARE TR LLC"


def test_exposure_lines_carry_the_section_cif():
    assert '"holder_cif": {}' in SRC
    assert "Give every " in SRC and "`holder_cif`: the CIF of the section it is printed under" in SRC
