# Sample AECB Output (illustrative)

Illustrative AECB output for a single obligor group, showing the format the agent
produces: the per-party bureau summary, the **adverse indicators / red flags**
table, the **other-bank exposure by provider** table, the deterministically
computed **AECB Bureau Analytics**, and a **Key Comparison & Outcomes** block.

> Figures below are SYNTHETIC (Gulfstream demo obligor). A real sample generated
> from an actual AECB PDF can be produced by running a case end to end. Every
> money figure the agent prints is traceable to the source document; nothing is
> summed, netted, or invented.

Obligor: Gulfstream Building Materials Trading LLC (CIF 778820)
AECB report date: 2026-05-20

---

## AECB Bureau Position (per party)

| Party | Role | Score | Outstanding (AED) | Monthly Oblig. (AED) | Active Facilities | Defaults | Bounced Cheques | Worst Delinquency |
|---|---|---|---|---|---|---|---|---|
| Gulfstream Building Materials Trading LLC | Borrower | 688 | 2,350,000 | 148,000 | 5 | 0 | 0 | 0 |
| Gulfstream Logistics LLC | Co-Borrower | 702 | 610,000 | 41,000 | 2 | 0 | 0 | 0 |
| Rashid A. Al Suwaidi | Personal Guarantor | 731 | 0 | 0 | 0 | 0 | 0 | 0 |

## AECB Adverse Indicators / Red Flags

| Indicator | Party | Provider | Details | Status | Amount (AED) |
|---|---|---|---|---|---|
| Arrangement | Gulfstream Logistics LLC | Mashreq | Restructured auto facility, on revised schedule | Active - regular | 180,000 |

> When the bureau reports NO adverse indicators, this section reads:
> "No adverse indicators reported (default, write-off, arrangement, irregular,
> suspended, settlement, deceased, left-country, NDDSF, NLS, restructured, court
> case)." The agent never invents a flag.

## Other-Bank Exposure (AECB - by Provider)

| Provider | Party | Contract Type | Total Approved Limit (AED) | Total Outstanding (AED) | EMI (AED) | Total Inst. | Remaining Inst. | Status |
|---|---|---|---|---|---|---|---|---|
| Emirates NBD | Gulfstream Building Materials Trading LLC | Open | 1,500,000 | 1,180,000 | - | - | - | Regular |
| ADCB | Gulfstream Building Materials Trading LLC | Loan | 1,000,000 | 720,000 | 62,000 | 36 | 21 | Regular |
| Mashreq | Gulfstream Logistics LLC | Auto | 300,000 | 180,000 | 9,500 | 48 | 24 | Restructured |

## AECB Bureau Analytics (computed)

Deterministically computed from the extracted bureau figures. Every value is a
ratio or a count - no derived currency amount - provided for reviewer analysis
alongside the verbatim figures above.

| Metric | Value | Basis |
|---|---|---|
| Exposure utilization | 62.3% | cbrb.total_outstanding_aed / cbrb.total_limits_aed |
| Funded-limit share | 74.3% | cbrb.funded_limits_aed / cbrb.total_limits_aed |
| Default ratio (primary borrower) | 0.0% | aecb.defaults / aecb.active_facilities |
| Bureau parties assessed | 3 | count of aecb.parties |
| Active facilities (all parties) | 7 | sum of aecb.parties[].active_facilities |
| Defaults (all parties) | 0 | sum of aecb.parties[].defaults |
| Bounced cheques (all parties) | 0 | sum of aecb.parties[].bounced_cheques |
| Portfolio default ratio (all parties) | 0.0% | sum(defaults) / sum(active_facilities) |
| Worst delinquency bucket | 0 | aecb.worst_delinquency_bucket (verbatim) |
| Adverse indicators flagged | 1 | count of aecb.adverse_indicators |
| Credit providers reported | 3 | count of aecb.providers |

## Key Comparison & Outcomes

Cross-document reconciliation (0.5% tolerance). Same measure compared across
documents; a divergence is classified and routed for review.

| Measure | Source A | Source B | Result | Outcome | Action |
|---|---|---|---|---|---|
| Total outstanding (bureau) | AECB total_outstanding_liabilities_aed = 2,960,000 | CBRB total_outstanding_aed = 2,180,000 | Differ 35.8% (ratio 1.36x) | **Time Difference** (period) | Credit Analyst confirms the two figures are different report dates; annotate and proceed |
| Net profit | spread = 1,993,000 | financials = 1,993,000 | Within 0.5% | Match | Auto - usable |
| Revenue | spread = 41,800,000 | financials = 41,800,000 | Within 0.5% | Match | Auto - usable |

**Outcome legend and workflow** (see EXTRACTORS.md section 4b for the full table):
- **Match** (within 0.5%): auto, immediately usable.
- **Time Difference** (differ, ratio < 2x): Credit Analyst confirms the periods;
  final once annotated.
- **Required Validation** (differ, ratio >= 2x): Credit Analyst validates scope,
  RM supplies the authoritative document; final once the figure is chosen with a
  recorded rationale.
- **Data Quality Error** (unparseable / within-doc conflict / fails grounding):
  Operations re-sources the document, extraction re-runs; final only after the
  conflict resolves and the grounding gate passes.

The report is written back to the LA database ONLY after human approval; until
then it stays in `waiting_approval`.
