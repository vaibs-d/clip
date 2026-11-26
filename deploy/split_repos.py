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
echo "app/web <- $REPO @ $(git -C "$TMP/fe" rev-parse --short HEAD)"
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
    "test": "node tests/run_all.js"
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
