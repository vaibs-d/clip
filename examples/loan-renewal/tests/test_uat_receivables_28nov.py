"""C. Receivables (UAT 28 Nov): a workbook with one sheet for the borrower and one for
another company. The extractor reads every sheet and returns the other company's ageing
as its own schedule (`other_schedules`), never added into the borrower's buckets."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def test_receivables_schema_carries_other_entities_schedules():
    import agent
    props = agent.EXTRACTION_SCHEMAS["receivables_ageing"]["properties"]
    other = props["other_schedules"]
    assert other["type"] == "array"
    item = other["items"]["properties"]
    for f in ("entity", "buckets", "total_aed", "total_label", "currency", "as_at_date"):
        assert f in item, f
    assert set(item["buckets"]["items"]["properties"]) == {"label", "amount_aed"}


def test_receivables_prompt_reads_every_sheet_and_keeps_entities_apart():
    import agent
    p = agent.EXTRACTION_PROMPTS["receivables_ageing"]
    assert "read EVERY sheet of a workbook" in p
    assert "`other_schedules`" in p
    assert "never added into the main schedule" in p
