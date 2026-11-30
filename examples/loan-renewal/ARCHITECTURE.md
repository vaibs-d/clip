# LA Renewal Agent - Architecture

BBG credit-renewal agent built on **RWAP**, a durable agent runtime. A relationship
manager says "start an LA renewal for CIF 884411"; the agent resolves the CIF,
collects the required documents, extracts every figure from the PDFs with a
Bedrock Claude model, composes a renewal report where **every number carries a
`[source: ...]` citation**, hard-stops if any figure is unsourced (the grounding
gate), and writes back to the LA database **only after a human approves**.

> Diagrams below render on GitHub / VS Code (Mermaid). An editable draw.io
> version of the same diagrams is in [architecture.drawio](architecture.drawio).

---

## 1. System overview

```mermaid
flowchart LR
  RM["Relationship Manager"]:::actor
  subgraph UI["Demo UI - single index.html"]
    WEB["Cases / Approvals / Report viewer<br/>citations rendered as source pills"]
  end
  subgraph RWAP["RWAP runtime - ECS Fargate"]
    API["HTTP API<br/>events, files, approvals"]
    ENG["Durable engine<br/>journaled + replayable"]
    QUEUE["Postgres job queue<br/>SKIP LOCKED, leases, retries, DLQ"]
    GATE["Grounding gate<br/>blocks unsourced figures"]
  end
  BR["Amazon Bedrock<br/>Claude Haiku 4.5"]:::ext
  DB[("Postgres / RDS<br/>cases, extractions, journal<br/>RLS per workspace")]:::store
  S3[("S3 files bucket<br/>uploads + PDF chunks")]:::store

  RM --> WEB --> API --> ENG
  ENG <--> QUEUE
  ENG --> GATE
  ENG <-->|"extract / compose"| BR
  ENG <--> DB
  ENG <--> S3
  ENG -->|"approval pause"| WEB

  classDef actor fill:#e8eefc,stroke:#4064c0,color:#1a2b56;
  classDef ext fill:#fdf0e3,stroke:#c07a30,color:#5a3410;
  classDef store fill:#eaf6ec,stroke:#3a8a4a,color:#1d4426;
```

Every step is journaled: close the tab or restart the task and the case keeps
going. Approvals are durable pause points, not in-memory promises.

---

## 2. Pipeline - intent to gated write (where chunking lives)

```mermaid
flowchart TD
  M["1. message.received<br/>route: intent (Haiku, temp 0)"] --> C["2. resolve CIF + open case<br/>archive.lookup_cif / la.create_renewal"]
  C --> U["3. collect 9 docs<br/>each upload tick the checklist"]
  U -->|"checklist complete"| P["4. plan_extraction (job)"]

  subgraph CH["CHUNKING - split_pdf()"]
    direction TB
    P --> SP{"PDF > 3 MB<br/>or > 25 pages?"}
    SP -->|"no"| ONE["1 unit = whole doc"]
    SP -->|"yes"| MANY["N page-range chunks<br/>&le;25 pages / &le;3 MB each<br/>1-page overlap at boundaries"]
  end

  ONE --> FO
  MANY --> FO["5. schedule_group - fan out<br/>one extract_unit job per unit"]

  subgraph EX["extract_unit (parallel, per unit)"]
    direction TB
    FO --> G{"chunk or > 20 pages?"}
    G -->|"yes"| REL["relevance gate<br/>route: intent (cheap)"]
    REL -->|"relevant"| DEEP["deep extract<br/>route: extract (Haiku, temp 0)<br/>fixed schema + _evidence locators"]
    G -->|"no"| DEEP
  end

  DEEP --> MG["6. compose_report (fires once<br/>when every unit succeeds)"]
  MG --> MERGE["merge_extractions<br/>per-page provenance<br/>conflicts FLAGGED not averaged (0.5% tol)"]
  MERGE --> COMP["compose - route: compose (Haiku, 8k)<br/>every figure gets [source: doc(file).field @ pages - locator]"]
  COMP --> GG{"Grounding gate<br/>every money figure traceable?"}
  GG -->|"no - derived number"| STOP["HARD STOP<br/>report contains unsourced figures"]
  GG -->|"yes"| APR["7. human approval (durable pause)"]
  APR -->|"approve"| WR["8. la.update_record<br/>the single gated write - CIF-guarded"]

  classDef stop fill:#fdecec,stroke:#c0392b,color:#7a1f16;
  class STOP stop;
```

**Chunking summary** - [rya/documents.py](../rya/src/rya/documents.py) `split_pdf`:
- Triggered when a PDF exceeds **3 MB or 25 pages** (e.g. the 6.5 MB, 48-page
  audited financials).
- Produces page-range chunks each under both caps, with a **1-page overlap** so a
  table spanning a page break is seen whole by at least one chunk.
- Malformed-but-readable PDFs fall back to a single whole-document chunk instead
  of failing the pipeline.
- Each chunk becomes its own `extract_unit` job; they run **in parallel** on the
  queue and merge back with **per-page provenance**. Conflicting values across
  chunks surface as a "CONFLICT - REVIEW REQUIRED" block (tolerance 0.5% so
  rounding noise does not page a human).

---

## 3. Models and agent tasks

One model family (**Anthropic Claude Haiku 4.5** on Bedrock, inference profile
`us.anthropic.claude-haiku-4-5-20251001-v1:0`), four routes tuned per task
([rya.agent.yaml](rya.agent.yaml)):

| Route | Task | Temp | Max tokens | Where |
|---|---|---|---|---|
| `intent` | Classify the request / cheap relevance gate on chunks | 0.0 | 500 | handle_message, extract_unit gate |
| `extract` | Pull fixed-schema fields + `_evidence` locators from a doc/chunk | 0.0 | 4000 | extract_unit |
| `schema` | Derive required-field list from the reference report | 0.0 | 2000 | extract_unit (reference_report) |
| `compose` | Write the full cited report (~20 sections / ~150 fields) | 0.1 | 8192 | compose_report |

**Agent tools** (leaf actions the pipeline calls):

```mermaid
flowchart LR
  subgraph READ["read - permission: allowed"]
    T1["archive.lookup_cif"]
    T2["case.load"]
  end
  subgraph WRITE_CASE["case working file - allowed"]
    T3["la.create_file"]
    T4["la.create_renewal"]
    T5["case.save_extraction"]
  end
  subgraph GATED["gated - approval_required"]
    T6["la.update_record<br/>single side-effectful write"]:::g
  end
  classDef g fill:#fdf0e3,stroke:#c07a30,color:#5a3410;
```

The demo swaps the `data/bank_db.json`-backed leaf tools for `url:` HTTP tools
against the bank's real archive / LA systems - **the pipeline code does not
change, only the tool definitions.**

---

## 4. AWS deployment

Provisioned by one command (`rya deploy aws`) from a single CloudFormation stack.

```mermaid
flowchart TB
  subgraph AWS["AWS account - one region"]
    subgraph EDGE["Public"]
      ALB["Application Load Balancer<br/>(HTTP today; CloudFront + ACM next)"]
    end
    subgraph VPC["VPC"]
      subgraph ECS["ECS Fargate - arm64, 2 tasks"]
        TASK1["RWAP runtime task 1<br/>API + engine + workers"]
        TASK2["RWAP runtime task 2"]
      end
      RDS[("RDS Postgres - Multi-AZ<br/>cases, extractions, journal, jobs<br/>RLS per workspace")]
    end
    S3[("S3 files bucket<br/>uploads + PDF chunks<br/>Glacier lifecycle")]
    SEC["Secrets Manager<br/>app secret, admin token, DB creds"]
    CW["CloudWatch<br/>logs + alarms"]
    IAM["Task-role IAM<br/>Bedrock invoke + S3 + Secrets"]
    BR["Amazon Bedrock<br/>Claude Haiku 4.5 inference profile"]
  end

  USER["Browser / RM"] --> ALB --> TASK1 & TASK2
  TASK1 --> RDS
  TASK2 --> RDS
  TASK1 --> S3
  TASK1 -->|"invoke_model"| BR
  TASK1 --> SEC
  TASK1 --> CW
  IAM -. grants .-> TASK1

  classDef store fill:#eaf6ec,stroke:#3a8a4a,color:#1d4426;
  class RDS,S3 store;
```

**Components in the stack** (from
[template.yaml](../rya/src/rya/deploy_assets/template.yaml)):

| AWS service | Role |
|---|---|
| ECS Cluster / Service / TaskDefinition | Runs the RWAP runtime container (arm64 Fargate, 2 tasks) |
| Elastic Load Balancing v2 (ALB, Listener, TargetGroup) | Fronts the tasks |
| RDS DBInstance + DBSubnetGroup | Multi-AZ Postgres - state, journal, job queue, RLS |
| S3 Bucket | Uploaded documents and generated PDF chunks (Glacier lifecycle) |
| Secrets Manager Secret | App secret key, admin token, DB credentials |
| CloudWatch LogGroup + Alarm | Logs and health alarms |
| IAM Role | Task role granting Bedrock invoke, S3, Secrets access |
| EC2 SecurityGroup | Network isolation for tasks and RDS |
| Cognito UserPool / Client | Identity (available for the hosted variant) |
| Amazon Bedrock (Claude Haiku 4.5) | All LLM routes - external managed service, not in-stack |

**Durability / multi-tenancy notes**
- The **job queue is Postgres** (SKIP LOCKED + leases + backoff + dead-letter) -
  no SQS/Step Functions; the runtime owns fan-out/fan-in via job groups with
  exactly-once completion hooks.
- **Postgres RLS** isolates every workspace; the first user to sign up owns the
  workspace.
- The **grounding gate** and **approval pause** are runtime features, not AWS
  services - they survive task restarts because engine state is journaled in RDS.

---

## 5. Open hardening items (context for the demo)

HTTPS via CloudFront + ACM; private subnets + VPC endpoints (Bedrock, S3,
Secrets Manager); bank IdP SSO; session-to-JWT identity on approvals; load test;
swap `bank_db.json` leaf tools for the bank's real archive / LA HTTP APIs. Full
list in [ENTERPRISE.md](ENTERPRISE.md).
