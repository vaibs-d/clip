#!/usr/bin/env python3
"""Write the extraction schemas (agent.EXTRACTION_SCHEMAS) to tests/harness/schemas.json.

The frontend's test harness builds made-up cases from these schemas, and the backend checks
that the frontend's copy still matches (tests/test_schema_contract.py), so a field added or
renamed on one side shows up as a failing test on the other.

    python tools/export_schemas.py            # rewrite the file
    python tools/export_schemas.py --check    # exit 1 if the file is stale
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "src"))
OUT = os.path.join(HERE, "tests", "harness", "schemas.json")


def current():
    import agent  # noqa: E402
    return json.dumps(agent.EXTRACTION_SCHEMAS, indent=1, sort_keys=True) + "\n"


if __name__ == "__main__":
    text = current()
    if "--check" in sys.argv:
        old = open(OUT).read() if os.path.exists(OUT) else ""
        sys.exit(0 if old == text else "tests/harness/schemas.json is stale: run tools/export_schemas.py")
    open(OUT, "w").write(text)
    print("wrote", OUT, len(json.loads(text)), "doc types")
