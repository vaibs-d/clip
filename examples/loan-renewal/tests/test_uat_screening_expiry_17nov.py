"""UAT 17 Nov review: clear screening answers worded differently are not a conflict,
expired licences and limits are flagged, and existing / previous-year rows the model
left 'Not available' are filled from the prior LA that prints them."""
import ast, os, re, sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
try:
    from rya.documents import merge_extractions
except ImportError:   # a bare checkout without the package's own dependencies
    import importlib.util as _u
    _s = _u.spec_from_file_location("rya_documents", os.path.join(HERE, "..", "..", "..", "src", "rya", "documents.py"))
    _d = _u.module_from_spec(_s); _s.loader.exec_module(_d)
    merge_extractions = _d.merge_extractions

_tree = ast.parse(open(os.path.join(HERE, "..", "src", "agent.py"), encoding="utf8").read())
NS = {"re": re}
_WANT = {"_pla_txt", "_pla_day", "_CLEAR_RE", "_SOFT_CLEAR_RE", "_is_clear", "_screen_day",
         "_SCREEN_STATUS_FIELDS", "settle_soft_conflicts", "expired_items", "place_expired_items",
         "_PRIOR_LA_ROWS", "fill_prior_la"}
for n in _tree.body:
    name = getattr(n, "name", None) or (n.targets[0].id if isinstance(n, ast.Assign)
                                         and isinstance(n.targets[0], ast.Name) else None)
    if name in _WANT:
        exec(compile(ast.Module([n], []), "agent", "exec"), NS)

TODAY = date(2026, 11, 17)


def _merge(*vals):
    return NS["settle_soft_conflicts"]("screening", merge_extractions(
        [{"data": v, "source": f"p{i}"} for i, v in enumerate(vals)]))


def test_three_clean_blacklist_answers_are_one_value():
    # Nebula 9377818-c2: "Not listed", "N", "no rows returned" printed as CONFLICT.
    m = _merge({"blacklist_status": "Not listed", "screened_by": "Ruwani Dias", "screening_date": "06/04/2026"},
               {"blacklist_status": "N", "screened_by": "nrakbc2", "screening_date": "10/04/2026"},
               {"blacklist_status": "Search Results (no rows returned)",
                "dedupe_status": "No matching customers were found"},
               {"dedupe_status": "No Records Found"})
    assert m["conflicts"] == []
    assert m["fields"]["blacklist_status"]["value"] == "Not listed"
    assert m["fields"]["screened_by"]["value"] == "Ruwani Dias; nrakbc2"
    assert m["fields"]["screening_date"]["value"] == "10/04/2026"


def test_a_hit_or_a_pending_against_a_clear_stays_a_conflict():
    m = _merge({"firco_status": "No Hit", "blacklist_status": "Y"},
               {"firco_status": "Pending", "blacklist_status": "N"})
    assert sorted(c["field"] for c in m["conflicts"]) == ["blacklist_status", "firco_status"]
    # Other documents' conflicts are untouched.
    other = NS["settle_soft_conflicts"]("cmr", merge_extractions(
        [{"data": {"x": "Not listed"}, "source": "a"}, {"data": {"x": "N"}, "source": "b"}]))
    assert len(other["conflicts"]) == 1


def test_dates_with_a_time_or_a_spelled_month_still_settle_on_the_latest():
    m = _merge({"screening_date": "26/10/2026 02:03:46"}, {"screening_date": "24 September, 2025"})
    assert m["conflicts"] == [] and m["fields"]["screening_date"]["value"] == "26/10/2026 02:03:46"


def test_expired_limit_and_licences_are_listed_on_their_latest_date():
    ex = {"cmr#part0": {"_file": "cmr.pdf", "customer_name": "DESERT WAY", "limit_expiry_date": "31-08-2026"},
          "la_prior#part0": {"_file": "la.xlsm", "current_expiry_date": "2027-08-31"},
          "id#part0": {"_file": "old.pdf", "legal_entity_name": "DESERT WAY", "trade_license_number": "123",
                       "license_expiry_date": "01/01/2026"},
          "id#part1": {"_file": "new.pdf", "legal_entity_name": "DESERT WAY", "trade_license_number": "123",
                       "license_expiry_date": "01/01/2027"},   # renewed copy: not expired
          "trade_licence#part0": {"_file": "tl.pdf", "entities": [
              {"name": "SISTER CO", "trade_license_number": "999", "license_expiry_date": "08/10/2026"}]}}
    rows = NS["expired_items"](ex, TODAY)
    assert [(r["item"], r["party"], r["expiry"], r["days"]) for r in rows] == [
        ("Credit limit (Limit Expiry Date)", "DESERT WAY", "31-08-2026", 78),
        ("Trade licence 999", "SISTER CO", "08/10/2026", 40)]
    rep = "# T\n\n## Proposed Facility Structure\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n## Next\n"
    out = NS["place_expired_items"](rep, rows, TODAY)
    assert out.index("### Expired Documents and Limits") < out.index("## Next")
    assert "| Credit limit (Limit Expiry Date) | DESERT WAY | **31-08-2026** | 78 days ago | [source: cmr.pdf] |" in out
    assert NS["place_expired_items"](rep, [], TODAY) == rep
    # The facility table's source line and the lines under it stay with that table
    # (UAT 18 Nov, Nebula): the expired table goes at the end of the section.
    rep2 = ("# T\n\n## Proposed Facility Structure\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n"
            "[source: term.xlsx]\n\n**Enhancement Amount:** AED 5\n\n## Next\n")
    out2 = NS["place_expired_items"](rep2, rows, TODAY)
    assert out2.index("[source: term.xlsx]") < out2.index("**Enhancement Amount:**") \
        < out2.index("### Expired Documents and Limits") < out2.index("## Next")
    assert "\n\n## Next" in out2
    # No later heading: the table closes the report.
    out3 = NS["place_expired_items"]("## Facility Structure\n\n| a |\n|---|\n| 1 |\n\nnote\n", rows, TODAY)
    assert out3.index("note") < out3.index("### Expired Documents and Limits")
    assert NS["expired_items"]({"la_prior#part0": {"current_expiry_date": "2027-01-01"}}, TODAY) == []


def test_existing_and_previous_year_rows_come_from_the_prior_la():
    rep = ("| Approved Clean Exposure (Existing) | Not available |\n"
           "| **Previous Year LA Ref #** | Not available |\n"
           "| Proposed Clean Exposure | Not available |\n"
           "| Islamic / Conventional | Not available |\n"
           "| Current Pricing | Not available | Not available |\n")
    prior = {"approved_clean_exposure_aed": 1795342.0, "la_reference_no": "PM/AUG/2025/640",
             "islamic_or_conventional": "NA", "pricing_current": "1.75% below SME Prime"}
    out = NS["fill_prior_la"](rep, prior, {"approved_clean_exposure_aed": "PM.xlsm"})
    lines = out.splitlines()
    assert lines[0] == ("| Approved Clean Exposure (Existing) | 1,795,342 "
                        "[source: Prior Year Approved LA (PM.xlsm).approved_clean_exposure_aed] |")
    assert lines[1].startswith("| **Previous Year LA Ref #** | PM/AUG/2025/640 [source: Prior Year Approved LA.")
    assert lines[2].endswith("| Not available |")       # proposed is this year's decision
    assert lines[3].endswith("| Not available |")       # 'NA' is not a value
    assert lines[4].endswith("| Not available | Not available |")   # multi-column rows untouched
    # A conflicted prior-LA value is not asserted.
    out = NS["fill_prior_la"](rep, prior, {}, {"la_prior.approved_clean_exposure_aed"})
    assert out.splitlines()[0].endswith("| Not available |")


if __name__ == "__main__":
    for _k, _f in list(globals().items()):
        if _k.startswith("test_"):
            _f()
    print("screening-expiry-ok")
