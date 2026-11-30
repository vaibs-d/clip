# CLIP - loan renewal

CLIP prepares RAKBANK SME loan-renewal applications (LA). It reads the case documents, fills the LA workbook with cited figures, and pauses for a credit officer's approval before anything is written back.

CLIP runs on RWAP, Plexe's agent runtime. RWAP provides the API, the durable job queue, approvals, the Postgres store and the model providers.

## Layout

| Path | What it holds |
|---|---|
| `examples/loan-renewal/` | The CLIP app: extraction rules, LA workbook logic, the web page (`web/index.html`) and its tests |
| `src/rya/` | The RWAP runtime package (the folder keeps its internal package name) |
| `deploy/` | AWS deployment (ECS Fargate, CodeBuild) and the script that builds the separate backend and frontend repos |
| `tests/` | Runtime tests |
| `docs/` | Runtime reference: deep dive, primitives, MCP, Langfuse |

## Develop

```bash
pip install -e '.[api,postgres,llm,bedrock,dev]'
cd examples/loan-renewal
python -m pytest -q tests
for t in tests/*.test.js; do node "$t"; done
```

See `examples/loan-renewal/README.md` for running the app, and `deploy/AGENTS.md` for releases.

Copyright 2026 Plexe. Confidential.
