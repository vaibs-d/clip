# Langfuse - self-hosted traces and evals

The runtime exports every run to Langfuse as a trace already
(`src/rya/observability/export.py` in the rya repo): the agent name is the
trace name, LLM calls become GENERATION observations (with token usage), tool
calls become SPAN observations, and everything else is an EVENT. It POSTs to
`{LANGFUSE_HOST}/api/public/ingestion` with urllib only - no extra dependency,
and it is a no-op unless all three of `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`
and `LANGFUSE_SECRET_KEY` are set. This directory gives that exporter a target
and layers evals on top.

Nothing in `src/agent.py` changes - observability is entirely out-of-band.

## Architecture

`deploy/langfuse.yaml` is a SEPARATE CloudFormation stack
(`loan-renewal-langfuse`), deliberately not part of the app stack so its
lifecycle can never roll back the production runtime. It runs one EC2 instance
in the same VPC as the app, executing the official Langfuse v3 docker-compose
(web + worker + Postgres + ClickHouse + Redis + MinIO). The instance is
SSM-managed (no SSH, no key pair). Its security group allows inbound 3000 only
from the app runtime's security group, so traces flow app -> Langfuse over the
private network and the ingestion API is never exposed publicly.

Project API keys are seeded at boot via `LANGFUSE_INIT_*`, so the app and
Langfuse agree on the keys up front - no manual UI provisioning, no
chicken-and-egg.

```
app ECS task (LANGFUSE_HOST/PUBLIC_KEY/SECRET_KEY)
      |  POST /api/public/ingestion   (SG 3000, app SG only)
      v
Langfuse EC2  ->  web + worker + postgres + clickhouse + redis + minio
```

## 1. Deploy the Langfuse stack

Copy the example params and fill in real values (VPC/subnet/app-SG from the app
stack; generate the secrets with `openssl rand -hex 24` / `-hex 32`; choose the
two `pk-lf-...` / `sk-lf-...` keys - any opaque strings, they are what the app
will present):

```bash
cp deploy/langfuse.params.example.json deploy/langfuse.params.json
# edit deploy/langfuse.params.json   (gitignored - it holds secrets)

aws cloudformation deploy \
  --template-file deploy/langfuse.yaml \
  --stack-name loan-renewal-langfuse \
  --parameter-overrides file://deploy/langfuse.params.json \
  --capabilities CAPABILITY_IAM \
  --region us-east-1
```

First boot takes a few minutes to pull images and run ClickHouse migrations.
Read the outputs:

```bash
aws cloudformation describe-stacks --stack-name loan-renewal-langfuse \
  --query "Stacks[0].Outputs" --output table --region us-east-1
```

- `LangfuseHost` - `http://<PrivateIp>:3000`, the value the app needs.
- `LangfuseSecurityGroupId`, `InstanceId`, `UiAccessHint`.

Prereq: the Langfuse instance's SG must be allowed on the VPC's SSM interface
endpoints (443) for the instance to come Online in Systems Manager.

## 2. Wire the app

Add three settings to the runtime task definition and roll the service:

- env `LANGFUSE_HOST` = the `LangfuseHost` output
- env `LANGFUSE_PUBLIC_KEY` = the seeded `pk-lf-...`
- secret `LANGFUSE_SECRET_KEY` = the seeded `sk-lf-...`, stored in the app's
  `loan-renewal/app` Secrets Manager entry and referenced by `valueFrom`

Register the new task-def revision and `update-service`. Every run after the
rollout exports automatically. Existing app behaviour is unchanged - if the
three vars were ever removed, the exporter simply goes quiet.

## 3. Access the UI

The UI is private. Port-forward through SSM (needs the
`session-manager-plugin` locally):

```bash
aws ssm start-session --target <InstanceId> \
  --document-name AWS-StartPortForwardingSession \
  --parameters portNumber=3000,localPortNumber=3000 --region us-east-1
# then open http://localhost:3000
```

For production, front it with an internal ALB + your IdP instead of
port-forwarding, and set the `PublicUrl` parameter accordingly.

## 4. Evals

`deploy/langfuse_evals.py` is stdlib-only (urllib), matching the exporter. It
has two subcommands:

- `setup` creates the dataset `loan-renewal-behavioural` (the 8 behavioural
  cases from `rya.evals.yaml`) and five score configs.
- `score --hours N` fetches recent traces and attaches deterministic,
  rule-based scores.

The scorers are rule-based, not LLM-as-judge, on purpose: this agent's thesis
is deterministic, cited output with no invented numbers, so its evals are
deterministic too. The dimensions:

| Score | Type | Checks |
|---|---|---|
| `run_succeeded` | boolean | run reached a terminal state without failing |
| `approval_gate_respected` | boolean | no `la.update_record` write without a preceding approval |
| `no_early_extraction` | boolean | extraction fan-out preceded any `save_extraction` |
| `grounding_enforced` | boolean | a composed report either passed grounding or was blocked - never written with unsourced figures |
| `total_tokens` | numeric | sum of input+output tokens across the run's generations |

Run it with the port-forward open (or from the instance itself):

```bash
export LANGFUSE_HOST=http://localhost:3000
export LANGFUSE_PUBLIC_KEY=pk-lf-...
export LANGFUSE_SECRET_KEY=sk-lf-...
python deploy/langfuse_evals.py setup
python deploy/langfuse_evals.py score --hours 24
```

Scores show up on each trace and trend in the Langfuse dashboards.

## 5. Verify a trace end-to-end

Trigger any run (for example a renewal request in the app), then confirm it
landed:

```bash
curl -s -u "$LANGFUSE_PUBLIC_KEY:$LANGFUSE_SECRET_KEY" \
  "$LANGFUSE_HOST/api/public/traces?limit=5"
```

A completed renewal request produces a trace named `loan-renewal` with a
GENERATION for the intent call (carrying token usage) plus SPANs for the tool
calls (`archive.lookup_cif`, `la.create_renewal`). After `score`, the same
trace carries the five scores above.
