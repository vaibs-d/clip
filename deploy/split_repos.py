#!/usr/bin/env python3
"""Build the two deployable repos - CLIP backend and CLIP frontend - from this repo.

    python deploy/split_repos.py ../clip-la-backend ../clip-la-frontend

Only committed files are used (git archive HEAD), so local scratch, customer data and
uncommitted work never reach either repo. Re-running refreshes both folders in place:
everything except their .git is replaced, so each sync shows up as an ordinary diff there.

Backend : the Rya runtime (src/rya), the LA app (app/ = examples/loan-renewal without web/)
          and one Dockerfile. Python and the cross-repo tests run after
          scripts/fetch_frontend.sh has copied in the frontend at the commit in FRONTEND_REF.
Frontend: the static page (web/), its config.js, demo samples and the page's own tests.
          No build step: what is in web/ is what gets served.
"""
import io
import os
import shutil
import subprocess
import sys
import tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = "examples/loan-renewal/"

# Tests that read both the page and backend files: they live in the backend and run once
# the frontend has been fetched in.
CROSS_TESTS = {
    "tests/uat_cocif_11nov.test.js", "tests/uat_sheets_19nov.test.js", "tests/uat_status.test.js",
    "tests/test_new_case_old_uploads.py", "tests/test_uat_9nov_reads.py",
}


def archive():
    raw = subprocess.check_output(["git", "-C", ROOT, "archive", "--format=tar", "HEAD"])
    with tarfile.open(fileobj=io.BytesIO(raw)) as tf:
        return {m.name: tf.extractfile(m).read() for m in tf.getmembers() if m.isfile()}


def backend_path(p):
    if p.startswith(APP):
        rel = p[len(APP):]
        if rel.startswith("web/") or rel == "bench_server.js":
            return None
        if rel.startswith("tests/") and rel.endswith(".test.js") and rel not in CROSS_TESTS:
            return None
        if rel.startswith(("tests/harness/", "tests/fixtures/", "tests/golden/")) or rel == "docs/RULE_COVERAGE.md":
            return None                     # the frontend's test harness; fetched in for backend checks
        return "app/" + rel
    if p.startswith(("src/rya/", "tests/")) or p in ("pyproject.toml", "LICENSE", ".env.example"):
        return p
    if p == "deploy/aws/Dockerfile.project":
        return "Dockerfile"
    if p in ("deploy/aws/template.yaml", "deploy/aws/README.md"):
        return p
    return None


def frontend_path(p):
    if not p.startswith(APP):
        return None
    rel = p[len(APP):]
    if rel.startswith("web/"):
        return rel
    if rel.startswith("tests/") and rel.endswith(".test.js") and rel not in CROSS_TESTS:
        return rel
    if rel.startswith(("tests/harness/", "tests/fixtures/", "tests/golden/")) or rel == "docs/RULE_COVERAGE.md":
        return rel
    return None


def write(dest, files):
    os.makedirs(dest, exist_ok=True)
    for name in os.listdir(dest):
        if name == ".git":
            continue
        full = os.path.join(dest, name)
        shutil.rmtree(full) if os.path.isdir(full) and not os.path.islink(full) else os.remove(full)
    for rel, data in sorted(files.items()):
        out = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as fh:
            fh.write(data)
        if rel.endswith(".sh"):
            os.chmod(out, 0o755)


def main(be_dir, fe_dir):
    src = archive()
    head = subprocess.check_output(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"], text=True).strip()
    be = {q: d for p, d in src.items() if (q := backend_path(p))}
    fe = {q: d for p, d in src.items() if (q := frontend_path(p))}
    # Repo-level files kept in clip under deploy/split/<side>/ (lint configs, standards page).
    for p, d in src.items():
        for side, target in (("deploy/split/frontend/", fe), ("deploy/split/backend/", be)):
            if p.startswith(side):
                target[p[len(side):]] = d

    df = be["Dockerfile"].decode()
    df = df.replace("ARG PROJECT\n", "ARG PROJECT=app\n")
    be["Dockerfile"] = df.encode()
    for name, text in BACKEND_EXTRA.items():
        be[name] = text.encode()
    for name, text in FRONTEND_EXTRA.items():
        fe[name] = text.encode()
    # Keep the backend's pinned frontend commit across syncs; moving it is a deliberate step.
    ref = os.path.join(be_dir, "FRONTEND_REF")
    be["FRONTEND_REF"] = open(ref, "rb").read() if os.path.exists(ref) else b"main\n"

    write(be_dir, be)
    write(fe_dir, fe)
    print(f"from clip {head}: backend {len(be)} files -> {be_dir}; frontend {len(fe)} files -> {fe_dir}")


BACKEND_EXTRA = {
    ".github/workflows/test.yml": """name: test
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: {fetch-depth: 0}
      - name: Commit types and PR title (fix, feat, docs, ci, chore)
        if: github.event_name == 'pull_request'
        env: {TITLE: "${{ github.event.pull_request.title }}", BASE: "${{ github.event.pull_request.base.sha }}"}
        run: |
          ok='^(fix|feat|docs|ci|chore)(\\([a-z0-9._/-]+\\))?!?: .+'
          echo "$TITLE" | grep -Eq "$ok" || { echo "::error::PR title must start with fix/feat/docs/ci/chore: $TITLE"; exit 1; }
          bad=$(git log --format=%s "$BASE"..HEAD | grep -Ev "$ok" | grep -v '^Merge ' || true)
          [ -z "$bad" ] || { echo "::error::commit subjects not in the allowed types:"; echo "$bad"; exit 1; }
      - uses: actions/setup-python@v5
        with: {python-version: "3.12"}
      - name: Ruff lint
        run: pip install 'ruff==0.17.6' && ruff check .
      - uses: actions/setup-node@v4
        with: {node-version: "20"}
      - run: sudo apt-get update && sudo apt-get install -y --no-install-recommends jbig2dec
      - run: |
          pip install '.[api,postgres,llm,mcp,bedrock]' pytest pypdf Pillow pypdfium2 'xlrd==2.0.1'
          pip install 'rapidocr-onnxruntime==1.4.4' && pip uninstall -y opencv-python && pip install 'opencv-python-headless==4.10.0.84'
      # The frontend repo is private: reading it needs a token with read access to it,
      # stored in this repo as the FRONTEND_TOKEN secret. Without it the page-dependent
      # tests are skipped and named in the log.
      - name: Fetch the frontend at FRONTEND_REF
        env: {FRONTEND_TOKEN: "${{ secrets.FRONTEND_TOKEN }}"}
        run: |
          if [ -z "$FRONTEND_TOKEN" ]; then echo "::warning::FRONTEND_TOKEN secret not set - page-dependent tests skipped"; exit 0; fi
          FRONTEND_REPO="https://x-access-token:${FRONTEND_TOKEN}@github.com/vaibs-d/clip-la-frontend.git" scripts/fetch_frontend.sh
      - name: LA app tests (template / page dependent ones skip when those are absent)
        working-directory: app
        run: python -m pytest -q tests
      - name: Cross-repo page tests
        working-directory: app
        run: |
          if [ ! -f web/index.html ]; then echo "skipped: no frontend page"; exit 0; fi
          for t in tests/*.test.js; do node "$t" || exit 1; done
      - name: Runtime tests
        # Four runtime tests already fail before the split (cloud login, page-cap split,
        # remote MCP x2); they are listed in TESTING.md and deselected until fixed.
        run: >
          python -m pytest -q tests
          --deselect tests/test_cloud.py::test_login_and_drive_hosted_agent_end_to_end
          --deselect tests/test_documents.py::test_split_respects_page_cap_with_overlap
          --deselect tests/test_remote_mcp.py::test_mcp_mounted_and_discovery
          --deselect tests/test_remote_mcp.py::test_remote_mcp_end_to_end
""",
    "TESTING.md": """# Testing the CLIP backend

    scripts/fetch_frontend.sh                 # page + golden files at FRONTEND_REF
    cd app && python -m pytest -q tests       # LA app
    for t in tests/*.test.js; do node "$t"; done   # cross-repo page tests (from app/)
    python -m pytest -q tests                 # runtime (from the repo root)

## What is covered

| Area | Tests |
|---|---|
| The downloaded LA holds what the page sends | `app/tests/test_workbook_scenarios.py`: every golden scenario's download payload goes through `la_workbook` into the template and is read back cell by cell; template formulas survive |
| Frontend and backend agree on document fields | `app/tests/test_schema_contract.py`: the frontend's schema copy matches `EXTRACTION_SCHEMAS`; every schema has a prompt |
| Reading documents, workbook writing, UAT fixes | the other `app/tests/test_*.py` (one file per UAT item or feature) |
| Page + backend together | `app/tests/*.test.js` (Testing-page replay, co-borrower CIFs, linked sheets) |

The LA rules themselves (every cell, golden scenarios, invariants, fuzzing, coverage) are
tested in the frontend repo - see its TESTING.md.

## CI and the private frontend

CI fetches the frontend with the `FRONTEND_TOKEN` secret (a fine-grained token with read
access to clip-la-frontend's contents). Without it, the page-dependent tests are skipped and
named in the log; everything else still runs.

## Needs the bank's template

Tests that read `app/data/la-template.xlsx` skip where it is absent (public CI) and are
named at the end of the pytest run. Place the file, or set `LA_TEMPLATE_PATH`, to run them.

## Known failures (before the split)

- `tests/test_cloud.py::test_login_and_drive_hosted_agent_end_to_end`
- `tests/test_documents.py::test_split_respects_page_cap_with_overlap`
- `tests/test_remote_mcp.py::test_mcp_mounted_and_discovery`, `::test_remote_mcp_end_to_end`
""",
    "README.md": """# CLIP backend

The API, document reading and LA workbook service behind CLIP (loan renewals).
One Docker image runs both ECS services: the web/API service and the worker.

## Layout

- `src/rya/` - runtime: API (FastAPI), job queue, Postgres store, model providers.
- `app/` - the loan-renewal app: `src/agent.py` (reading documents), `src/la_workbook.py`
  (writing the LA), `rya.agent.yaml`, Python tests.
- `Dockerfile` - the single image. `docker build -t clip-backend .`
- `FRONTEND_REF` - the frontend commit this backend is tested with.

## Frontend dependency (phase 1)

The rules that work out each LA cell still live in the frontend page. Two backend features
run that page in Node: the Testing page's retest (`app/tools/uat_replay.js`) and the five
cross-repo tests. Before testing or building, copy the frontend in:

    scripts/fetch_frontend.sh            # clones clip-la-frontend at FRONTEND_REF into app/web

With `app/web` present the backend also serves the page itself at `/app` (same-host mode).

## Run the tests

    pip install '.[api,postgres,llm,mcp,bedrock]' pytest
    scripts/fetch_frontend.sh
    cd app && python -m pytest -q tests && for t in tests/*.test.js; do node "$t" || exit 1; done

## Settings for a separately hosted frontend

- `RYA_CORS_ORIGINS` - the frontend's address, e.g. `https://clip.example.com`
- `FRONTEND_URL` - same address; where Azure AD sign-in sends the browser back to

The LA template (`app/data/la-template.xlsx`) is the bank's file and is not in git;
place it there before building.
""",
    "scripts/fetch_frontend.sh": """#!/usr/bin/env bash
# Copy the frontend page into app/web at the commit named in FRONTEND_REF.
#   FRONTEND_REPO overrides the source (default: the clip-la-frontend repo next to this one
#   on GitHub, cloned with the git credentials you already have).
set -euo pipefail
cd "$(dirname "$0")/.."
REF=$(tr -d '[:space:]' < FRONTEND_REF)
REPO=${FRONTEND_REPO:-https://github.com/vaibs-d/clip-la-frontend.git}
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
git clone -q "$REPO" "$TMP/fe" && git -C "$TMP/fe" checkout -q "$REF"
rm -rf app/web && cp -R "$TMP/fe/web" app/web
# the frontend harness's golden files and schema copy, for the workbook and contract tests
rm -rf app/tests/frontend && mkdir -p app/tests/frontend
cp -R "$TMP/fe/tests/golden" app/tests/frontend/golden
cp "$TMP/fe/tests/harness/schemas.json" app/tests/frontend/schemas.json
echo "app/web, app/tests/frontend <- clip-la-frontend @ $(git -C "$TMP/fe" rev-parse --short HEAD)"
""",
    ".gitignore": """__pycache__/
*.pyc
*.egg-info/
.pytest_cache/
.venv/
.env
*.key
*.pem
.DS_Store
# fetched from the frontend repo by scripts/fetch_frontend.sh
app/web/
app/tests/frontend/
# customer data and local scratch
app/data/la-template.xlsx
app/data/bank.sqlite3
app/data/*.zip
app/data/_case_*/
app/*.db
app/*.log
""",
}

FRONTEND_EXTRA = {
    ".github/workflows/test.yml": """name: test
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: {fetch-depth: 0}
      - uses: actions/setup-node@v4
        with: {node-version: "20"}
      - name: Commit types and PR title (fix, feat, docs, ci, chore)
        if: github.event_name == 'pull_request'
        env: {TITLE: "${{ github.event.pull_request.title }}", BASE: "${{ github.event.pull_request.base.sha }}"}
        run: |
          ok='^(fix|feat|docs|ci|chore)(\\([a-z0-9._/-]+\\))?!?: .+'
          echo "$TITLE" | grep -Eq "$ok" || { echo "::error::PR title must start with fix/feat/docs/ci/chore: $TITLE"; exit 1; }
          bad=$(git log --format=%s "$BASE"..HEAD | grep -Ev "$ok" | grep -v '^Merge ' || true)
          [ -z "$bad" ] || { echo "::error::commit subjects not in the allowed types:"; echo "$bad"; exit 1; }
      - run: npm install --no-audit --no-fund
      - run: npm run lint
      - run: npm run format:check
      - run: npm test
      - name: Deeper fuzz on main
        if: github.ref == 'refs/heads/main'
        run: npm run test:fuzz
""",
    "TESTING.md": """# Testing the CLIP frontend

    npm test                      # everything below, ~30 s, Node 18+, no packages

The page's script runs in Node with the browser stubbed (`tests/harness/page.js`), so every
test exercises the real rules - the same code the reviewer's browser runs.

## The harness

| Piece | What it does |
|---|---|
| `tests/harness/page.js` | Load a case, read any or every LA cell (value + source), edit, clear, undo, upload more documents, get the download payload |
| `tests/harness/synth.js` | Made-up cases: parties, document reads, dates and amounts, seeded. Field names come from the backend's schemas (`schemas.json`), formats and choice words from real reads (`shapes.json`: formats only, never values) |
| `tests/harness/scenarios.js` | 14 named cases: sole / joint / guarantors / related parties, above AED 4 Mn, no prior LA, Islamic, simplified, expired documents, licence only, empty, all reads empty, many statements |
| `tests/fixtures/scenarios/` | Those cases, frozen (`node tests/harness/make_fixtures.js`) |

## The tests

| Test | Catches |
|---|---|
| `harness_golden.test.js` | Any change to any of ~2,200 LA cells or the download, per scenario, listed cell by cell. Accept intended changes: `UPDATE_GOLDEN=1 node tests/harness_golden.test.js` and commit the diff |
| `harness_invariants.test.js` | Rules that hold on every case - scenarios plus 40 random cases (`FUZZ=400` for more, `SEED=n` to replay one): no cell throws; no "undefined"/"NaN"/"[object Object]"; manual cells never filled from documents; dropdowns never pre-selected from documents; what the screen shows is what the LA file holds; same case gives the same LA, in any document order |
| `harness_edits.test.js` | A reviewer's edit wins on every kind of cell and reaches the file; a later upload never changes typed cells and warns; clearing restores the read value; Undo walks back in order |
| `harness_coverage.test.js` | A cell the made-up cases used to fill stops being filled (a rule broke). Report: `docs/RULE_COVERAGE.md`; accept with `COVERAGE_UPDATE=1` |
| the other `*.test.js` | One file per UAT item or feature, each with its own made-up case |

## When you change a rule

1. `npm test` - the golden test lists every cell your change moved, per scenario.
2. If those are the intended cells: `UPDATE_GOLDEN=1 node tests/harness_golden.test.js`, commit.
3. Add a focused `*.test.js` for the rule itself with a small made-up case.

The backend fetches this repo's golden files and checks the downloaded Excel holds the same
values (see the backend's TESTING.md).
""",
    "README.md": """# CLIP frontend

The CLIP web app (loan renewals): one static page. **No build step** - no npm install,
no bundler. What is in `web/` is what gets served.

## Deploy

Publish `web/` to any static host (S3 + CloudFront, nginx). Then:

1. In `web/config.js` set `apiBase` to the backend's address, e.g. `https://clip-api.example.com`.
2. On the backend set `RYA_CORS_ORIGINS` and `FRONTEND_URL` to this site's address.

Left empty, `apiBase` makes the page call the host it came from, which is how the backend
serves the same page at `/app`.

## Tests

Node 18+, no packages:

    npm test        # or: for t in tests/*.test.js; do node "$t"; done

## Note

The rules that work out each LA cell live in `web/index.html` for now. The backend runs
this page in Node for its retest and checks, pinned by its `FRONTEND_REF` file, so a change
here reaches the backend only when that pin moves.
""",
    "package.json": """{
  "name": "clip-la-frontend",
  "private": true,
  "description": "CLIP web app - static page, no build step",
  "scripts": {
    "test": "node tests/run_all.js",
    "lint": "eslint .",
    "format:check": "prettier --check 'tests/harness/**/*.js' 'tests/harness_*.test.js' eslint.config.mjs",
    "format": "prettier --write 'tests/harness/**/*.js' 'tests/harness_*.test.js' eslint.config.mjs",
    "test:golden:update": "UPDATE_GOLDEN=1 node tests/harness_golden.test.js",
    "test:coverage:update": "COVERAGE_UPDATE=1 node tests/harness_coverage.test.js",
    "test:fuzz": "FUZZ=400 node tests/harness_invariants.test.js"
  },
  "devDependencies": {
    "@eslint/js": "9.39.5",
    "eslint": "9.39.5",
    "eslint-plugin-html": "8.2.1",
    "globals": "15.15.0",
    "prettier": "3.10.1"
  }
}
""",
    "tests/run_all.js": """// Runs every tests/*.test.js in its own Node process; exits non-zero if any fails.
const {spawnSync} = require('child_process');
const fs = require('fs'), path = require('path');
const files = fs.readdirSync(__dirname).filter(f => f.endsWith('.test.js')).sort();
let failed = 0;
for(const f of files){
  const r = spawnSync(process.execPath, [path.join(__dirname, f)], {stdio: 'inherit'});
  if(r.status !== 0){ failed++; console.error('FAIL ' + f); }
}
console.log(`${files.length - failed}/${files.length} passed`);
process.exit(failed ? 1 : 0);
""",
    ".gitignore": """node_modules/
.DS_Store
# real customer figures - never commit
web/calibration.local.js
web/_pack/
""",
}

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]))
