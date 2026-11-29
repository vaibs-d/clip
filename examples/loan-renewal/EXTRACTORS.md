# LA Renewal Agent

## Document Extractors, Data Fields, AECB Coverage and Calculations

A reference for the LA renewal agent covering every document type the system
ingests, the fields each extractor captures, the current coverage and remaining
gaps in AECB report generation (and the documents that close them), and every
calculation the system performs: backend deterministic analytics, client-side
CLIP indicative maths, and the grounding gate that governs all figures.

Source of truth: [src/agent.py](src/agent.py) (`EXTRACTION_SCHEMAS`,
`EXTRACTION_PROMPTS`, `compose_report`, `compute_aecb_analytics`) and
[web/index.html](web/index.html) (the client-side CLIP calculators).

---

## Executive summary

The LA renewal agent automates the most time-consuming part of a business
banking credit renewal: reading a large pack of source PDFs, extracting every
required figure with an auditable citation, cross-checking the documents against
one another, and drafting a fully sourced renewal report. A credit officer
reviews and approves before anything is written back to the system of record.

Key points for reviewers:

1. **A single, product-aware pipeline.** LA is the umbrella; TWC and RBL are
   product segments processed through the same pipeline. The difference is which
   documents are mandatory: TWC (typically below AED 5M) is cashflow-led and
   requires a bank statement; LA and RBL are balance-sheet-led and require a
   reference report that defines the output format. (Section 2.)

2. **Extraction, not inference.** Every document has a fixed schema and a tailored
   prompt (Section 3). Each figure carries a three-tier citation - page, file,
   and the exact table or row of origin. All monetary values are normalized to
   absolute AED. (Section 1.)

3. **The grounding gate is the core control.** Before a report is shown, the
   grounding check stops it if any currency figure cannot be traced to an
   extracted value. The model is not permitted to sum, net, or convert numbers.
   This is the basis for trusting the output. (Section 5B.)

4. **Cross-document reconciliation.** Where the same measure appears in more than
   one document (often for different periods or scopes), the values are compared
   within a 0.5% tolerance; on a mismatch the report flags "CONFLICT - REVIEW
   REQUIRED" rather than silently selecting one value. This includes an
   AECB-versus-CBRB total-outstanding cross-check. (Section 5A.)

5. **Safe AECB analytics.** From the bureau and CBRB data the system computes
   exposure utilization, funded-limit share, and default ratios. These are
   percentages and counts and are therefore gate-neutral. They appear in the
   report and on the KYC tab. (Sections 4 and 5.)

6. **Documented coverage and gaps.** Section 4 records what the AECB output covers
   today - including adverse-indicator detection and per-provider other-bank
   exposure - and the remaining gaps, with the specific document that closes
   each one.

7. **Indicative CLIP calculators.** The interface also runs indicative CLIP maths
   (Initial Score, DSCR, RORWA, LTV, stress tests). These are clearly labelled
   indicative and do not feed the grounded report, maintaining a clean separation
   between verified facts and analyst scenarios. (Section 5C.)

In one sentence: the agent reads the entire credit file, extracts every figure
with a citation, cross-checks the documents against each other, computes the
bureau and CLIP analytics, and declines to present any number it cannot source -
after which a credit officer approves.

---

## Contents

1. Pipeline overview
2. Document types and routing
3. Extractors and fields, by document type
4. AECB output coverage and remaining gaps
5. Calculations, grounding gate, and CLIP calculators
6. Change reference ("where do I change X")

Section 0 presents the two system diagrams: the extraction map and the
calculations flow.

---

## 0. Diagrams

### Extraction map: which document yields which data

```mermaid
flowchart LR
  RM([RM uploads document pack]) --> SPLIT[plan_extraction<br/>split_pdf + fan-out]
  SPLIT --> EX[extract_unit<br/>relevance gate then deep extract]

  EX --> AECB[aecb<br/>AECB Credit Report]
  EX --> SPR[spread<br/>Financial Spread]
  EX --> ID[id<br/>Trade Licence / ID]
  EX --> TS[term_sheet<br/>Facility Term Sheet]
  EX --> RAT[rating<br/>Internal Credit Rating]
  EX --> CBRB[cbrb<br/>CBRB Bank Borrowings]
  EX --> NW[networth<br/>Net Worth Statement]
  EX --> FIN[financials<br/>Audited Financials]
  EX --> BS[bank_statement<br/>Cashflow / Perfios]
  EX --> CM[credit_memo<br/>RM Writeup]
  EX --> SCR[screening<br/>Compliance Pack]
  EX --> REF[reference_report<br/>Output template]

  AECB --> AECBf["parties[]: score, outstanding,<br/>monthly oblig, active facilities,<br/>defaults, bounced cheques,<br/>worst delinquency bucket"]
  SPR --> SPRf["P&amp;L: revenue, COS, GP, opex,<br/>EBITDA, EBIT, finance cost, PBT, NP<br/>BS: cash, receivables, inventory,<br/>assets, liabilities + current/leverage ratio"]
  ID --> IDf["entities[]: legal name, licence no,<br/>expiry, establishment, authority,<br/>signatories"]
  TS --> TSf["facilities[]: limits/outstanding/proposed<br/>borrowers[], enhancement, fees,<br/>security, covenants, conditions"]
  RAT --> RATf["rating model, current/proposed rating,<br/>override, IFRS9 stage + provision"]
  CBRB --> CBRBf["banks, funded/non-funded/total limits,<br/>total outstanding, classification, security"]
  NW --> NWf["guarantor name, net worth,<br/>assets, liabilities, statement date"]
  FIN --> FINf["headline financials + margins,<br/>working capital, coverage/debt,<br/>business profile, highlights[],<br/>ageing[], shareholders[], suppliers/customers[]"]
  BS --> BSf["monthly_activity[]: credits, debits,<br/>returned cheques, closing balance<br/>+ averages, period, totals"]
  CM --> CMf["narrative: relationship, business,<br/>repayment, rationale, management,<br/>recommendation, risk_drivers[]"]
  SCR --> SCRf["FIRCO, sanctions, world-check,<br/>blacklist, EMCR, ALOC, probe,<br/>adverse media, legal, RB5, overall"]
  REF --> REFf["report structure only:<br/>sections[] in order (schema route)"]

  classDef doc fill:#1f2937,stroke:#4b5563,color:#e5e7eb;
  classDef fld fill:#0f766e,stroke:#134e4a,color:#ecfeff;
  class AECB,SPR,ID,TS,RAT,CBRB,NW,FIN,BS,CM,SCR,REF doc;
  class AECBf,SPRf,IDf,TSf,RATf,CBRBf,NWf,FINf,BSf,CMf,SCRf,REFf fld;
```

### Calculations performed on the extracted data

```mermaid
flowchart TB
  subgraph SRC[Extracted data]
    AE[aecb]
    CB[cbrb]
    SP[spread]
    FI[financials]
    TSs[term_sheet]
    BSs[bank_statement]
    RAs[rating]
  end

  subgraph BACKEND[Backend deterministic - inside compose_report - gate-safe]
    AN["compute_aecb_analytics<br/>ratios and counts only"]
    REC["cross-doc reconciliation<br/>_SHARED map, 0.5% tolerance"]
  end

  AE --> AN
  CB --> AN
  AN --> ANout["Exposure utilization = out / limits<br/>Funded share = funded / limits<br/>Default ratio = defaults / active<br/>Portfolio default ratio<br/>party / facility / cheque counts"]

  AE --> REC
  CB --> REC
  SP --> REC
  FI --> REC
  REC --> RECout["net_profit, assets, liabilities,<br/>revenue, current/leverage ratio<br/>AECB outstanding vs CBRB outstanding<br/>-> CONFLICT - REVIEW REQUIRED if diverge"]

  ANout --> RPT[[Grounded report<br/>AECB Bureau Analytics section]]
  RECout --> RPT
  RPT --> GATE{{check_grounding<br/>currency figures must be sourced}}
  GATE -->|ok| APPR([Approval -> write-back])
  GATE -->|unsourced| STOP([HARD STOP])

  subgraph UI[Client-side CLIP calculators - indicative only, not grounded]
    SC["Initial Score<br/>risk score, band, indicative limit, route"]
    FN["Financial spread<br/>P&amp;L waterfall, DSCR, ICR, leverage, stress"]
    CF["Cashflow<br/>AMT, eligible turnover, implied DSCR"]
    FC["Facility<br/>amortisation, IT%, LTV, RORWA, ROE"]
    RK["Risk and Policy<br/>group/country/sector headroom, CBUAE"]
    DL["Approvals DLA<br/>authority band by exposure + stage"]
  end

  AE -.-> SC
  CB -.-> SC
  SP -.-> FN
  FI -.-> FN
  BSs -.-> CF
  TSs -.-> FC
  RAs -.-> DL

  classDef src fill:#1f2937,stroke:#4b5563,color:#e5e7eb;
  classDef be fill:#0f766e,stroke:#134e4a,color:#ecfeff;
  classDef ui fill:#3730a3,stroke:#312e81,color:#eef2ff;
  classDef gate fill:#7c2d12,stroke:#431407,color:#ffedd5;
  class AE,CB,SP,FI,TSs,BSs,RAs src;
  class AN,REC,ANout,RECout be;
  class SC,FN,CF,FC,RK,DL ui;
  class GATE,STOP gate;
```

---

## 1. The pipeline (where extraction sits)

```
message.received
  -> intent (route=intent)         classify start_renewal / status / other + CIF + product (LA|RBL|TWC)
  -> archive.lookup_cif            resolve the customer, open/create the LA case
  -> document collection            RM uploads docs; each upload ticks the checklist
  -> plan_extraction                when the last REQUIRED doc lands: split + fan out
       split_pdf                    PDFs > 3 MB (or any multi-page PDF) split into page-range chunks
       schedule_group               ONE job group over every unit; compose fires once when all succeed
  -> extract_unit (per unit)        two-pass: relevance gate (route=intent) then deep extract (route=extract)
  -> compose_report                 merge -> reconcile -> filter -> cited compose (route=compose)
       merge_extractions            union chunks per docType, detect per-field conflicts
       cross-doc reconciliation     compare shared measures across docs (incl. AECB<->CBRB)
       compute_aecb_analytics       deterministic AECB ratios/counts (gate-neutral)
       check_grounding              hard-stop if any currency figure is unsourced
  -> approval (pause point)         human approves -> la.update_record writes back
```

Model routes (all Claude Haiku 4.5, see [rya.agent.yaml](rya.agent.yaml)):
- `intent` - temp 0.0, 500 tok - sentence routing + the per-chunk relevance gate
- `extract` - temp 0.0, 8192 tok - per-document field extraction
- `schema` - temp 0.0, 8192 tok - derive the report structure from the reference report
- `compose` - temp 0.1, 8192 tok - write the final cited report
- `assist` - temp 0.3, 1200 tok - the RM copilot chat

### Extraction mechanics (per unit)
- **Chunking**: `plan_extraction` calls `split_pdf`. Small docs = 1 unit; long
  docs = many page-range chunk units. A malformed-but-readable PDF falls back to
  a single whole-document chunk (do not "fix" this).
- **Two-pass**: for chunked docs (part > 0 or > 20 pages), a cheap `route=intent`
  relevance gate asks "do these pages contain any target data?" before the
  expensive `route=extract` call. Most pages of a long credit file are
  irrelevant to any given field.
- **Provenance (3 tiers)** attached to every value so citations name the source:
  - Tier 1: page range (`_pages`, e.g. `p3-4`)
  - Tier 2: original filename (`_file`)
  - Tier 3: `_evidence` map - field -> short LOCATOR label (section/table/row),
    never the numeric value (so it cannot trip the grounding gate)
- **Units**: all money normalized to ABSOLUTE AED. "146,881 (AED '000)" -> 146881000.
  This is a stated unit conversion, not a derived figure.
- **Fixed field names per docType** (`EXTRACTION_SCHEMAS`) - independent chunks
  MUST share key names or the provenance merge can't align them (a real bug:
  chunk 0 `annual_revenue` vs chunk 1 `annual_revenue_aed` hid a conflict).

---

## 2. Document types (required / optional, product-aware)

`required_docs_for(product)` / `optional_docs_for(product)` in
[src/agent.py](src/agent.py#L39).

| docType | Label | LA/RBL | TWC | Purpose |
|---|---|---|---|---|
| aecb | AECB Credit Report | required | required | Bureau position (score, outstanding, defaults) per party |
| spread | Financial Spread | required | required | P&L + balance sheet line items, ratios |
| id | Trade Licence / ID | required | required | Legal entities, licences, signatories |
| term_sheet | Facility Term Sheet | required | required | Facilities, limits, enhancement, conditions |
| rating | Internal Credit Rating | required | required | Model rating, IFRS9 stage/provision |
| cbrb | CBRB Bank Borrowings | required | required | Other-bank limits/outstanding, classification |
| networth | Personal Net Worth | required | required | Guarantor/owner net worth |
| financials | Audited Financial Statements | required | required | Full financials + business writeup |
| reference_report | Reference Renewal Report | **required** | optional | Defines the OUTPUT format (schema derivation) |
| bank_statement | Bank Statement Analysis | optional | **required** | Cashflow route: monthly turnover/debits/cheques |
| credit_memo | RM Credit Memo | optional | optional | Qualitative narrative + RM recommendation |
| financials_coborrower | Audited FS (Co-borrower) | optional | optional | Standalone co-borrower financials |
| screening | Compliance Screening | optional | optional | Dedupe/screening (FIRCO, sanctions, blacklist...) |

**Why the split**: LA is the umbrella process; TWC/RBL are product segments
through the SAME pipeline. TWC (mostly sub-AED-5M) is assessed on the CASHFLOW
route so `bank_statement` gates and `reference_report` does not (TWC packs carry
a BA Letter / FOL, not a prior renewal report). Any product not listed falls
back to the LA required/optional sets.

---

## 3. What each extractor pulls out (field by field)

All money fields end in `_aed` and are absolute dirhams. Every filled field also
gets an `_evidence` locator. Arrays capture multi-party / multi-line structures
that a scalar would silently collapse.

### aecb - AECB Credit Report
- `parties[]` (ONE per party - borrower, each co-borrower, each guarantor):
  `name`, `role`, `credit_score`, `total_outstanding_liabilities_aed`,
  `monthly_obligations_aed`, `active_facilities`, `defaults`, `bounced_cheques`,
  `worst_delinquency_bucket`, `report_date`, `adverse_indicators[]` (flag types for that party),
  `overdue_amount_aed`, `telecom_outstanding_aed` (telecom / utility accounts, kept out of `providers`)
- `adverse_indicators[]` (group red flags, ONE per flag): `type` (Default,
  Write-off, Arrangement, Irregular status, Suspended account, Settlement,
  Deceased, Left Country, NDDSF, NLS, Restructured facility, Court case),
  `party`, `provider`, `details`, `status`, `amount_aed`
- `providers[]` (other-bank exposure, ONE per credit provider): `provider`,
  `party`, `contract_type`, `total_approved_limit_aed`, `total_outstanding_aed`,
  `emi_amount_aed`, `total_installments`, `remaining_installments`, `overdue_amount_aed`, `status`
- Top-level (primary borrower, for back-compat + reconciliation): `credit_score`,
  `total_outstanding_liabilities_aed`, `monthly_obligations_aed`,
  `active_facilities`, `defaults`, `bounced_cheques`, `worst_delinquency_bucket`

### spread - Financial Spread (21 fields)
- Income statement: `annual_revenue_aed`, `cost_of_sales_aed`, `gross_profit_aed`,
  `operating_expenses_aed`, `depreciation_aed`, `ebitda_aed`, `ebit_aed`,
  `finance_cost_aed`, `pbt_aed`, `tax_aed`, `net_profit_aed`
- Balance sheet: `cash_aed`, `trade_receivables_aed`, `inventory_aed`,
  `other_current_assets_aed`, `total_current_assets_aed`, `total_assets_aed`,
  `other_current_liabilities_aed`, `total_current_liabilities_aed`,
  `total_liabilities_aed`
- Ratios: `current_ratio`, `leverage_ratio`
- Disambiguation baked into the prompt: `net_profit_aed` = profit after tax (NOT
  cash profit / EBITDA / gross profit); `leverage_ratio` = total liabilities /
  net worth (NOT debt/EBITDA). Prefer the most recent AUDITED FYE, consolidated.

### id - Trade Licence / ID
- Primary: `legal_entity_name`, `trade_license_number`, `license_expiry_date`,
  `date_of_establishment`, `authorized_signatories`
- `entities[]` (ONE per licence): `name`, `trade_license_number`,
  `license_expiry_date`, `date_of_establishment`, `registered_authority`

### term_sheet - Facility Term Sheet
- `borrowers[]`: `name`, `cif`
- `facilities[]` (ONE per facility line): `name`, `purpose`, `tenor`, `pricing`,
  `margin`, `commission`, `existing_limit_aed`, `outstanding_aed`,
  `proposed_limit_aed`, `revolving`, `committed`
- Totals (verbatim from the printed TOTAL row, never re-summed):
  `total_existing_limit_aed`, `total_proposed_limit_aed`, `enhancement_amount_aed`,
  `enhancement_breakdown`, `total_group_exposure_aed`, `processing_fees_aed`
- Also: `parent_group`, `type_of_proposal`, `security`, `covenants`,
  `conditions_precedent[]` {condition, status}, `conditions_subsequent[]` {condition, status}

### rating - Internal Credit Rating
- `rating_model`, `current_rating`, `proposed_rating`, `override`,
  `rating_for_approval`, `ifrs9_stage`, `ifrs9_provision_aed`

### cbrb - CBRB Bank Borrowings Report
- `banks`, `funded_limits_aed`, `non_funded_limits_aed`, `total_limits_aed`,
  `total_outstanding_aed`, `cbrb_classification`, `security_details`

### networth - Personal Net Worth Statement
- `guarantor_name`, `estimated_net_worth_aed`, `total_assets_aed`,
  `total_liabilities_aed`, `statement_date`

### financials - Audited Financial Statements (richest schema)
- Headline: `auditor_name`, `balance_sheet_date`, `date_of_establishment`,
  `revenues_aed`, `revenue_growth_pct`, `ebitda_aed`, `ebitda_margin_pct`,
  `net_profit_aed`, `net_profit_margin_pct`, `total_assets_aed`,
  `tangible_net_worth_aed`, `total_bank_borrowings_aed`, `short_term_debt_aed`,
  `long_term_debt_aed`, `cash_and_bank_aed`, `current_ratio`, `leverage_ratio`
- Working capital: `cost_of_sales_aed`, `asset_conversion_cycle_days`,
  `funded_wc_requirement_aed`, `existing_limits_other_banks_aed`,
  `funding_gap_aed`, `owners_contribution_aed`
- Cashflow/coverage/debt: `net_cash_from_operations_aed`,
  `interest_coverage_ratio`, `debt_service_coverage_ratio`, `debt_to_ebitda`,
  `secured_debt_aed`, `unsecured_debt_aed`
- Business profile: `business_history`, `number_of_employees`,
  `number_of_branches`, `geographic_presence`, `business_model`,
  `market_position`, `competitors`, `ubos_promoters`
- Arrays: `top_suppliers[]` {name, product, pct_of_purchases},
  `top_customers[]` {name, product, pct_of_revenue},
  `financial_highlights[]` (multi-year trend: period, audited, revenues, ebitda,
  net_profit, total_assets, tangible_net_worth, current_ratio, leverage_ratio,
  interest_coverage_ratio, debt_service_coverage_ratio),
  `receivables_ageing[]` {bucket, amount_aed},
  `shareholders[]` {name, nationality, shareholding_pct, since_date, position},
  `related_parties[]` {name, activity, cbrb_limit_aed, cbrb_status}

### financials_coborrower
- Identical schema/prompt to `financials`, kept as a distinct docType so compose
  can render a standalone co-borrower Financial Analysis section.

### credit_memo - RM Credit Memo (qualitative, prose)
- Prose: `relationship_background`, `business_analysis`, `business_location`,
  `repayment_source`, `transaction_rationale`, `management_assessment`,
  `recommendation_narrative`
- `risk_drivers[]` {risk, mitigant}, `management_team[]` {name, role, background},
  `discussion_points[]`, `meeting_date`
- No figures -> nothing here trips the grounding gate. It is the SOURCE for the
  LA's narrative sections and the RM's recommendation/risk narrative.

### screening - Compliance Screening (text statuses, verbatim)
- `firco_status`, `sanctions_status`, `world_check_status`, `blacklist_status`,
  `emcr_status`, `aloc_status`, `probe_status`, `google_web_check`,
  `adverse_media_status`, `legal_cases_status`, `rb5_checks_status`,
  `overall_screening_result`, `aecb_score` (dedupe artifact, text),
  `cbrb_classification` (dedupe artifact, text), `screening_date`, `screened_by`

### bank_statement - Bank Statement Analysis (cashflow route)
- `monthly_activity[]` (ONE per month): `month`, `total_credits_aed`,
  `total_debits_aed`, `returned_cheques`, `closing_balance_aed`
- Summary scalars: `account_holder`, `banks`, `number_of_months`, `period_from`,
  `period_to`, `average_monthly_credits_aed`, `average_monthly_debits_aed`,
  `average_closing_balance_aed`, `total_returned_cheques`, `total_credits_aed`

### reference_report (special - not extracted, structure-derived)
- Not a field extractor. `route=schema` captures the FULL section structure
  (every section in order, `narrative:true` for prose sections) into
  `report_schema`. Compose then MIRRORS this - emitting every section in order.

---

## 4. AECB: what we generate today vs the gaps

### What the AECB section renders today
From the `aecb` extraction (+ the `screening` dedupe artifacts) the report/KYC
tab shows, per party: name, role, credit score, total outstanding liabilities,
monthly obligations, active facilities, defaults, bounced cheques, worst
delinquency bucket, report date. Plus the computed **AECB Bureau Analytics**
(section 5 below).

### AECB Output Coverage (adverse indicators + other-bank exposure) - shipped

Per the credit team's requirement, the AECB output now explicitly identifies and
highlights **adverse indicators / red flags** and lays out **other-bank exposure
per provider**. Both are captured in `EXTRACTION_SCHEMAS["aecb"]` and rendered as
dedicated report sections and on the KYC tab.

**Adverse indicators / red flags** - `aecb.adverse_indicators[]`, one row per flag
found, each with `{type, party, provider, details, status, amount_aed}`. The
`type` is one of the twelve the team listed:

| Adverse indicator | Adverse indicator |
|---|---|
| Default | Deceased customer |
| Write-off | Left Country status |
| Arrangement | NDDSF |
| Irregular status | NLS |
| Suspended account | Restructured facility |
| Settlement | Court case |

Rendered as the report section **"AECB Adverse Indicators / Red Flags"** and the
KYC-tab table of the same name. When the bureau reports none, the section states
that explicitly (it never invents a flag - the grounding discipline applies).

**Other-bank exposure by provider** - `aecb.providers[]`, one row per credit
provider (bank / finance company), each with the fields the team asked for:

| Column | Field |
|---|---|
| Total approved limit | `total_approved_limit_aed` |
| Total outstanding balance | `total_outstanding_aed` |
| Contract type (e.g. Open) | `contract_type` |
| EMI amount (where applicable) | `emi_amount_aed` |
| Total installments outstanding | `total_installments` |
| Remaining installments outstanding | `remaining_installments` |
| (also) Provider / Party / Status | `provider`, `party`, `status` |

Rendered as the report section **"Other-Bank Exposure (AECB - by Provider)"** and
the matching KYC-tab table. All money figures are extracted VERBATIM from the
bureau report (never summed or averaged across providers), so they pass the
grounding gate. This gives the reviewer the full Other-Bank exposure view.

### Remaining gaps in the AECB data model, and which doc can fill each

The following are commonly present on a real AECB report (or derivable from a
sister document) but are still NOT in our schema. Each row notes the best source.

| Gap (not captured today) | Why it matters | Best source to fill it |
|---|---|---|
| `total_exposure_aed` (sanctioned limit, funded + non-funded) | Denominator for a TRUE AECB exposure-utilization %; today we proxy it from CBRB `total_limits_aed` | AECB report itself (add field), else **cbrb** `total_limits_aed` (already used as proxy) |
| Per-facility DPD / open date (beyond the provider table) | Facility-level delinquency, not just a worst-bucket rollup | AECB report (extend `providers[]` with dpd/open_date) |
| Historical DPD / 12-month payment profile | Trend of delinquency, not a single snapshot | AECB report (add field); no sister doc has it |
| Enquiries / recent credit applications count | Credit-hungry behaviour signal | AECB report (add field); no sister doc has it |
| Number of lenders | Concentration/fragmentation of borrowings | AECB report (now = count of `aecb.providers`), else **cbrb** `banks` |
| Guarantor-specific outstanding vs the entity's | We capture guarantor score but not their own liabilities cleanly | AECB per-party `total_outstanding_liabilities_aed` (schema has it) + **networth** for the asset side |
| Currency/segment breakdown of exposure | For multi-currency obligors | AECB report (add field) |

**How to close the exposure-utilization gap**: the reconciliation already
cross-checks AECB `total_outstanding_liabilities_aed` against CBRB
`total_outstanding_aed`. To compute a true bureau-level exposure-utilization
(rather than the CBRB proxy), add `total_exposure_aed` to
`EXTRACTION_SCHEMAS["aecb"]` and the prompt, then extend `compute_aecb_analytics`
to prefer the AECB figure and fall back to CBRB. Because these feed
PERCENTAGES/counts (gate-neutral) they do not need a tool round-trip.

**Two things that are NOT AECB gaps** (by design): screening/dedupe statuses live
in the `screening` pack, not AECB; and derived money figures are never invented -
the grounding gate hard-blocks any unsourced currency amount.

---

## 4b. Section 4 - Key Comparison & Outcomes (methodology + exception workflow)

"Key Comparison & Outcomes" is the **cross-document reconciliation** step. It
runs deterministically inside `compose_report` after every document is extracted
and merged, and BEFORE the report is composed. Its job: take each measure that
appears in more than one document and check the documents agree.

### Comparison methodology (exact rules)

1. **Pairs compared** - the `_SHARED` map defines which measures are cross-checked
   across which documents (full list in section 5A). The AECB-relevant pair is
   AECB `total_outstanding_liabilities_aed` vs CBRB `total_outstanding_aed`.
2. **Normalization** - each value is parsed to an absolute AED number (commas and
   "Mn"/"million" shorthand handled) before comparison.
3. **Tolerance** - values are treated as MATCHING when they are within **0.5%**:
   `abs(value - base) <= max(1.0, abs(base) * 0.005)`. Rounding artifacts do not
   raise an exception.
4. **Outcome classification** - when values differ beyond tolerance, the ratio of
   the larger to the smaller decides the likely CAUSE:
   - ratio >= 2x -> likely a **reporting-SCOPE** difference (single entity vs
     consolidated group)
   - ratio < 2x -> likely a **reporting-PERIOD** difference (interim vs audited
     FYE)
   The field is added to `conflictedFields` and the report prints
   **"CONFLICT - REVIEW REQUIRED"** in that cell with both candidate values and
   their page sources; a "DATA CONFLICTS - REVIEW REQUIRED" summary section lists
   every conflict. The system NEVER silently averages or picks one value.

### Mapping to the team's outcome labels

The three outcome labels the team uses map onto the engine as follows (this is
the proposed mapping - confirm before sign-off):

| Team outcome | Engine condition | What it means |
|---|---|---|
| **Time Difference** | differ > 0.5%, ratio < 2x | Same measure, different reporting PERIOD (interim vs audited FYE). Usually benign once the periods are confirmed. |
| **Required Validation** | differ > 0.5%, ratio >= 2x | Likely different SCOPE (single entity vs consolidated group) or a real discrepancy. Must be validated before use. |
| **Data Quality Error** | value unparseable, or a within-document conflict from `merge_extractions`, or a figure that fails the grounding gate | The extraction/source is inconsistent (e.g. two pages disagree, or a figure cannot be sourced). Needs correction, not just interpretation. |

### Exception-handling workflow (proposed - for agreement)

> This is the recommended process; the exact owners/SLAs are a business decision
> for the credit team to ratify. It is written so it can be adopted as-is.

| Outcome | Who reviews | Follow-up action | When it becomes final |
|---|---|---|---|
| **Match (within 0.5%)** | none (auto) | none | Immediately usable in the credit assessment |
| **Time Difference** | Credit Analyst | Confirm the two figures are different periods; annotate which period each is; no source change needed | Final once the analyst confirms the periods and records the note in the case |
| **Required Validation** | Credit Analyst, escalated to the RM for source documents | RM supplies the correct/consistent document or confirms the scope; analyst selects the authoritative figure with a recorded rationale | Final once the authoritative figure is chosen and the rationale is recorded on the case |
| **Data Quality Error** | Credit Analyst + Operations (document owner) | Re-source or re-upload the correct document; re-run extraction; if a bureau/source error, raise with the data provider | Final only after re-extraction resolves the conflict AND the grounding gate passes |

Cross-cutting rules that already hold in the system:
- The report **cannot be approved with an unresolved unsourced figure** - the
  grounding gate hard-stops it (this is the hard backstop behind "Data Quality
  Error").
- Every conflict is **carried into the report** ("CONFLICT - REVIEW REQUIRED" +
  the DATA CONFLICTS section), so nothing is hidden from the approver.
- The final human **approval step** is the point at which the output is declared
  suitable for the credit assessment; until approval it stays in
  `waiting_approval` and is not written back to the LA database.

### Sample output

A worked sample of the AECB output (adverse indicators table, per-provider
other-bank exposure table, computed analytics, and a Key Comparison & Outcomes
block) is in [docs/sample_aecb_output.md](docs/sample_aecb_output.md). It is
illustrative (synthetic figures) - a real sample generated from an actual AECB
PDF can be produced on request by running a case end to end.

---

## 5. Calculations

Three layers: (A) backend deterministic AECB analytics + cross-document
reconciliation (both gate-safe), (B) the grounding gate itself, (C) the
client-side CLIP calculators in the UI (indicative, not part of the grounded
report).

### A. Backend - deterministic, runs inside compose_report

**AECB Bureau Analytics** - `compute_aecb_analytics(aecb, cbrb)` in
[src/agent.py](src/agent.py#L1554). Every output is a RATIO (%) or a COUNT -
never a derived currency figure - so it is grounding-gate-neutral by
construction. Appended to the report as the "AECB Bureau Analytics (computed)"
section and mirrored client-side on the KYC tab (`aecbAnalyticsRows` in
[web/index.html](web/index.html)).

| Metric | Formula | Inputs |
|---|---|---|
| Exposure utilization | cbrb.total_outstanding_aed / cbrb.total_limits_aed | cbrb |
| Funded-limit share | cbrb.funded_limits_aed / cbrb.total_limits_aed | cbrb |
| Default ratio (primary) | aecb.defaults / aecb.active_facilities | aecb |
| Bureau parties assessed | count(aecb.parties) | aecb |
| Active facilities (all parties) | sum(parties[].active_facilities) | aecb |
| Defaults (all parties) | sum(parties[].defaults) | aecb |
| Bounced cheques (all parties) | sum(parties[].bounced_cheques) | aecb |
| Portfolio default ratio | sum(defaults) / sum(active_facilities) | aecb |
| Worst delinquency bucket | verbatim | aecb |
| Adverse indicators flagged | count(aecb.adverse_indicators) | aecb |
| Credit providers reported | count(aecb.providers) | aecb |

**Cross-document reconciliation** - the `_SHARED` map in `compose_report`
compares the same measure across documents; a divergence beyond tolerance
(`abs(n - base) > max(1.0, abs(base) * 0.005)`, i.e. 0.5%) is flagged
"CONFLICT - REVIEW REQUIRED" (never silently averaged). A > 2x gap is annotated
as a likely SCOPE difference (single entity vs consolidated); a small gap as a
likely PERIOD difference (interim vs audited FYE).

| Canonical measure | Documents cross-checked |
|---|---|
| net_profit_aed | spread vs financials |
| total_assets_aed | spread vs financials |
| total_liabilities_aed | spread (financials has none) |
| current_ratio | spread vs financials |
| leverage_ratio | spread vs financials |
| revenue_aed | spread.annual_revenue_aed vs financials.revenues_aed |
| **total_outstanding_aed** | **aecb.total_outstanding_liabilities_aed vs cbrb.total_outstanding_aed** |

### B. The grounding gate (governs everything printed)

`check_grounding(report)` in rya/src/rya/guard.py. It flags only
CURRENCY-TAGGED money figures ($ / EUR / GBP / INR / AED + digits) whose numeric
value does not appear in ANY tool output of the same run. If any is unsourced,
compose HARD-STOPS with "report contains unsourced figures". Consequences:
- Percentages, ratios and counts are gate-NEUTRAL (never flagged) - this is why
  the AECB analytics can be computed deterministically and printed safely.
- The compose prompt forbids computing differences/sums/percentages and forbids
  converting Mn <-> full digits; a converted/rounded/summed number reads as
  unsourced and blocks the report. Numeric conflict tolerance is 0.5%.

### C. Client-side CLIP calculators (UI, indicative only)

Computed in [web/index.html](web/index.html) from the extractions; labelled
indicative, they do NOT feed the grounded report or the gate. Families by tab:

- **Initial Score (decision engine)**: debtBurdenRatio = obligations / turnover;
  exposureToTurnover = req / annualTO; RiskScore = clamp(30 + sum(triggered rule
  weights), 0, 100); bands A<25/B<45/C<65/D>=65; indicativeLimit = AMT *
  bandMult(4/3/2/1) * max(0, 1-DBR); route = balance_sheet if req >= 5M else
  cashflow; hard-stop rules force ineligible.
- **Financial spreading (balance-sheet)**: P&L waterfall (GP/EBITDA/EBIT/PBT/NP);
  DSCR = EBITDA / (financeCost + annualPrincipal); ICR = EBIT / financeCost;
  net leverage = totalDebt / EBITDA; current ratio; D/E; ROE; 3-scenario stress;
  breakeven revenue.
- **Cashflow (bank statement)**: AMT = mean(monthly credits); consistency =
  clamp((1 - popStd/AMT) * 100); eligibleTurnover = max(0, AMT * (1 - 0.05 *
  returnedCheques)); maxInstalment = eligibleTurnover * 0.30; impliedDSCR =
  eligibleTurnover / proposedInstalment. Prefilled from `bank_statement.monthly_activity`.
- **Facility**: annuity instalment = P*r / (1-(1+r)^-n); amortisation schedule;
  IT% = totalInstalment / AMT; LTV = secured / securityValue; 5 pricing
  structures; fees; cash margin; income by product; RORWA = netRevenue / RWA,
  RWA = limit * CCF * RW * (1-cashMargin), ECL = RWA * PD * LGD; ROE vs 10% CET1.
- **Risk & Policy**: group/country/sector headroom; CBUAE large-exposure vs Tier1.
- **Approvals (DLA)**: total exposure -> authority band (escalated by IFRS9 stage
  and risk grade).
- **Overview/SLA**: business-day age vs 20-BD target; per-stage on_track/at_risk/breached.

Note: the agent EXTRACTS reported figures from PDFs and does not recompute them
into the grounded report; the CLIP calculators above are a separate,
client-side, indicative analysis layer.

---

## 6. Quick "where do I change X" index

- Add/adjust a field an extractor pulls: `EXTRACTION_SCHEMAS` + `EXTRACTION_PROMPTS` in [src/agent.py](src/agent.py#L127)
- Change which docs gate a product: `REQUIRED_DOCS_BY_PRODUCT` / `OPTIONAL_DOCS_BY_PRODUCT` [src/agent.py](src/agent.py#L69)
- AECB computed ratios: `compute_aecb_analytics` [src/agent.py](src/agent.py#L1554); UI mirror `aecbAnalyticsRows` in [web/index.html](web/index.html)
- Cross-document reconciliation pairs: the `_SHARED` map inside `compose_report` [src/agent.py](src/agent.py)
- Grounding rules the model must obey: the compose system prompt in `compose_report`
- Client-side CLIP maths: the calculator functions in [web/index.html](web/index.html)
