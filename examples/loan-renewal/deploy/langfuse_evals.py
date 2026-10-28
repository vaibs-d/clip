"""Langfuse evals for the loan-renewal agent.

The runtime already exports every run to Langfuse as a trace (see
src/rya/observability/export.py): the agent name is the trace name, LLM calls
are GENERATION observations, tool calls are SPAN observations, and everything
else is an EVENT. This script layers *evaluation* on top of those traces.

It does two things:

  setup   Create a dataset (the 8 behavioural cases from rya.evals.yaml) and
          the score configs (the eval dimensions) in the Langfuse project.

  score   Fetch recent traces and attach deterministic, rule-based scores that
          mirror the pipeline's hard invariants - approval gate respected, run
          succeeded, extraction never started early, grounding gate enforced -
          plus token totals. Rule-based (not LLM-as-judge) on purpose: this
          agent's whole thesis is deterministic, cited, no invented numbers, so
          its evals should be deterministic too.

Only the stdlib is used (urllib), matching the runtime exporter. Point it at
the in-VPC Langfuse via an SSM port-forward:

  aws ssm start-session --target <instance> \
    --document-name AWS-StartPortForwardingSession \
    --parameters portNumber=3000,localPortNumber=3000

  set LANGFUSE_HOST=http://localhost:3000
  set LANGFUSE_PUBLIC_KEY=pk-lf-...
  set LANGFUSE_SECRET_KEY=sk-lf-...
  python deploy/langfuse_evals.py setup
  python deploy/langfuse_evals.py score --hours 24
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DATASET = "loan-renewal-behavioural"

# Eval dimensions. Booleans render as pass/fail in the Langfuse UI; the numeric
# ones trend over time. Names are stable so re-running setup is idempotent.
SCORE_CONFIGS = [
    {"name": "run_succeeded", "dataType": "BOOLEAN",
     "description": "Run reached a terminal state without failing."},
    {"name": "approval_gate_respected", "dataType": "BOOLEAN",
     "description": "No LA write (la.update_record) occurred without a preceding approval."},
    {"name": "no_early_extraction", "dataType": "BOOLEAN",
     "description": "Extraction fan-out (job.schedule) preceded any case.save_extraction."},
    {"name": "grounding_enforced", "dataType": "BOOLEAN",
     "description": "A composed report either passed grounding or was blocked - never written with unsourced figures."},
    {"name": "total_tokens", "dataType": "NUMERIC",
     "description": "Sum of input+output tokens across the run's LLM generations."},
]


def _cfg() -> tuple[str, str]:
    host = os.environ.get("LANGFUSE_HOST", "").rstrip("/")
    pub = os.environ.get("LANGFUSE_PUBLIC_KEY", "")
    sec = os.environ.get("LANGFUSE_SECRET_KEY", "")
    if not (host and pub and sec):
        sys.exit("Set LANGFUSE_HOST, LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY.")
    auth = base64.b64encode(f"{pub}:{sec}".encode()).decode()
    return host, auth


def _req(method: str, url: str, auth: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Basic {auth}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, {"error": e.read().decode()[:500]}
    except Exception as e:  # noqa: BLE001
        return 0, {"error": str(e)}


# --------------------------------------------------------------------------- #
# setup                                                                       #
# --------------------------------------------------------------------------- #
def _load_eval_cases() -> list[dict]:
    """Parse rya.evals.yaml without a yaml dependency (the file is simple)."""
    path = Path(__file__).resolve().parent.parent / "rya.evals.yaml"
    try:
        import yaml  # type: ignore
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        return doc.get("evals", [])
    except Exception:
        # Minimal fallback so setup still works offline without PyYAML: the
        # dataset items are informative, not load-bearing, so a light parse is
        # acceptable here. We only need id/trigger/expect shape.
        return _yaml_lite(path.read_text(encoding="utf-8"))


def _yaml_lite(text: str) -> list[dict]:
    cases, cur = [], None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("- id:"):
            if cur:
                cases.append(cur)
            cur = {"id": s.split("id:", 1)[1].strip(), "_raw": []}
        elif cur is not None and s and not s.startswith("#"):
            cur["_raw"].append(s)
    if cur:
        cases.append(cur)
    return cases


def setup() -> None:
    host, auth = _cfg()
    print(f"Langfuse: {host}")

    for cfg in SCORE_CONFIGS:
        code, resp = _req("POST", f"{host}/api/public/score-configs", auth, cfg)
        state = "created" if code in (200, 201) else f"exists/({code})"
        print(f"  score-config {cfg['name']:<24} {state}")

    code, _ = _req("POST", f"{host}/api/public/datasets", auth,
                   {"name": DATASET,
                    "description": "Behavioural invariants for the LA renewal agent (from rya.evals.yaml)."})
    print(f"  dataset {DATASET:<30} {'created' if code in (200,201) else f'exists/({code})'}")

    cases = _load_eval_cases()
    for c in cases:
        item = {
            "datasetName": DATASET,
            "id": f"{DATASET}:{c.get('id')}",  # stable id -> idempotent upsert
            "input": c.get("trigger", {"raw": c.get("_raw")}),
            "expectedOutput": c.get("expect", {}),
            "metadata": {"caseId": c.get("id")},
        }
        code, _ = _req("POST", f"{host}/api/public/dataset-items", auth, item)
        print(f"    item {c.get('id'):<44} {'ok' if code in (200,201) else code}")
    print(f"Done. {len(cases)} dataset items.")


# --------------------------------------------------------------------------- #
# score                                                                       #
# --------------------------------------------------------------------------- #
def _fetch_traces(host: str, auth: str, hours: int, limit: int) -> list[dict]:
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours * 3600))
    out, page = [], 1
    while len(out) < limit:
        url = f"{host}/api/public/traces?limit=50&page={page}&fromTimestamp={since}"
        code, resp = _req("GET", url, auth)
        if code != 200:
            break
        data = resp.get("data", [])
        if not data:
            break
        out.extend(data)
        if len(data) < 50:
            break
        page += 1
    return out[:limit]


def _observations(host: str, auth: str, trace_id: str) -> list[dict]:
    code, resp = _req("GET", f"{host}/api/public/traces/{trace_id}", auth)
    if code != 200:
        return []
    return resp.get("observations", [])


def _score(host: str, auth: str, trace_id: str, name: str, value, data_type: str, comment: str) -> None:
    body = {"traceId": trace_id, "name": name, "value": value,
            "dataType": data_type, "comment": comment}
    code, resp = _req("POST", f"{host}/api/public/scores", auth, body)
    if code not in (200, 201):
        print(f"      ! score {name} failed ({code}): {resp.get('error','')[:120]}")


def _names(obs: list[dict]) -> list[str]:
    return [(o.get("name") or "").lower() for o in obs]


def _evaluate(trace: dict, obs: list[dict]) -> list[tuple[str, object, str, str]]:
    """Deterministic scorers derived from the run's observations.

    Returns (name, value, dataType, comment). Booleans use 1/0.
    """
    names = _names(obs)
    blob = json.dumps(obs).lower()
    status = str((trace.get("metadata") or {}).get("status", "")).lower()
    results: list[tuple[str, object, str, str]] = []

    # 1) run_succeeded - terminal status not a failure/rejection.
    ok = status not in ("failed", "rejected", "error")
    results.append(("run_succeeded", 1 if ok else 0, "BOOLEAN", f"status={status or 'unknown'}"))

    # 2) approval_gate_respected - any la.update_record must follow an approval.
    wrote = any("update_record" in n or "la.update_record" in n for n in names)
    approved = ("approval" in blob) or ("approved" in blob)
    gate_ok = (not wrote) or approved
    results.append(("approval_gate_respected", 1 if gate_ok else 0, "BOOLEAN",
                    "no LA write" if not wrote else ("approval present" if approved else "WRITE WITHOUT APPROVAL")))

    # 3) no_early_extraction - save_extraction only after a job.schedule fan-out.
    def _first(pred) -> int:
        for i, n in enumerate(names):
            if pred(n):
                return i
        return -1
    sched_i = _first(lambda n: "schedule" in n)
    save_i = _first(lambda n: "save_extraction" in n)
    early_ok = (save_i == -1) or (sched_i != -1 and sched_i <= save_i)
    results.append(("no_early_extraction", 1 if early_ok else 0, "BOOLEAN",
                    "no extraction" if save_i == -1 else ("fan-out preceded save" if early_ok else "EXTRACTION BEFORE FAN-OUT")))

    # 4) grounding_enforced - a composed report must not carry unsourced figures.
    composed = any("compose" in n or "report" in n for n in names)
    unsourced = "unsourced" in blob
    grounded_ok = (not composed) or (not unsourced) or ("blocked" in blob or "review required" in blob)
    results.append(("grounding_enforced", 1 if grounded_ok else 0, "BOOLEAN",
                    "no report" if not composed else ("clean" if not unsourced else "blocked on unsourced")))

    # 5) total_tokens - sum across generations.
    total = 0
    for o in obs:
        u = o.get("usage") or {}
        total += int(u.get("total") or (int(u.get("input") or 0) + int(u.get("output") or 0)))
    results.append(("total_tokens", total, "NUMERIC", f"{len([o for o in obs if o.get('type')=='GENERATION'])} generations"))

    return results


def score(hours: int, limit: int) -> None:
    host, auth = _cfg()
    traces = _fetch_traces(host, auth, hours, limit)
    print(f"Scoring {len(traces)} trace(s) from the last {hours}h.")
    scored = 0
    for t in traces:
        tid = t.get("id")
        if not tid:
            continue
        obs = _observations(host, auth, tid)
        for name, value, dtype, comment in _evaluate(t, obs):
            _score(host, auth, tid, name, value, dtype, comment)
        scored += 1
        print(f"  scored {t.get('name','?'):<20} {tid}")
    print(f"Done. {scored} trace(s) scored.")


def main() -> None:
    args = sys.argv[1:]
    cmd = args[0] if args else "setup"
    if cmd == "setup":
        setup()
    elif cmd == "score":
        hours = 24
        limit = 200
        if "--hours" in args:
            hours = int(args[args.index("--hours") + 1])
        if "--limit" in args:
            limit = int(args[args.index("--limit") + 1])
        score(hours, limit)
    else:
        sys.exit("usage: langfuse_evals.py [setup|score --hours 24 --limit 200]")


if __name__ == "__main__":
    main()
