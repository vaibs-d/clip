"""The frontend's copy of the extraction schemas matches the backend's.

The frontend test harness builds made-up cases from tests/harness/schemas.json. If a field is
added, renamed or dropped in agent.EXTRACTION_SCHEMAS, this fails until the copy is refreshed
(python tools/export_schemas.py) - so both sides see the change in the same commit.
In the backend repo the copy comes from the frontend (scripts/fetch_frontend.sh).
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
COPY = next((p for p in (ROOT / "tests" / "harness" / "schemas.json", ROOT / "tests" / "frontend" / "schemas.json")
             if p.exists()), None)


@pytest.mark.skipif(COPY is None, reason="the frontend's schema copy is not here (run scripts/fetch_frontend.sh)")
def test_frontend_schema_copy_is_current():
    import agent
    mine = json.loads(json.dumps(agent.EXTRACTION_SCHEMAS, sort_keys=True))
    theirs = json.loads(COPY.read_text())
    added = sorted(set(mine) - set(theirs))
    dropped = sorted(set(theirs) - set(mine))
    changed = sorted(k for k in set(mine) & set(theirs) if mine[k] != theirs[k])
    assert not (added or dropped or changed), (
        f"schemas differ - added {added}, dropped {dropped}, changed {changed}. "
        "Run python tools/export_schemas.py and commit tests/harness/schemas.json")


def test_every_doc_type_has_a_schema_and_a_prompt():
    import agent
    missing = sorted(k for k in agent.EXTRACTION_SCHEMAS if k not in agent.EXTRACTION_PROMPTS)
    assert not missing, f"doc types with a schema but no extraction prompt: {missing}"
