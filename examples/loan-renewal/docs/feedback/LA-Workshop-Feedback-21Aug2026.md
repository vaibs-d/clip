# LA Renewal Agent - Workshop Feedback (21 August 2026)

Consolidated notes from the review of the extraction map and the LA working session.
Covers where each currently-empty report field should come from, one change to the
Header section, and the process points raised for the build.

---

## 1. Missing fields inventory

Every field that renders "Not available" today, with the document it should come from
and whether it is required for the SME and commercial flows.

### Header & obligor identity

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| CIF Numbers | Bank archive / term sheet borrowers | Required | Required |
| Company Name | AECB report + trade licence (in pack) | Required | Required |
| Trade Licence Numbers & Expiry Dates | AECB report + trade licence (in pack) | Required | Required |
| Date of Establishment | AECB report + trade licence (in pack) | Required | Required |
| Location / Address | Credit memo / ID | Required | Required |
| UAE Head Office | Credit memo / ID | Required | Required |
| Bank Representatives | Bank LA system (manual) | Manual entry | Manual entry |
| Last Review Date | Bank LA workflow | Auto (bank system) | Auto (bank system) |
| Next Review Date | Bank LA workflow | Auto (bank system) | Auto (bank system) |

### Obligor profile, ownership & management (J.1 - J.10)

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| Group Organisation Chart | Company-provided org chart | Required; NA if not provided | Required; NA if not provided |
| Owner Age / Nationality | KYC / ID | Required | Required |
| Shareholding % / Ownership-since Date | Trade licence, then shareholding / incumbency certificate, then share certificate | Required | Required |
| Related-party Incorporation Date & Location | Related party's trade licence; RM-prepared letter | Required | Required |
| Related-party Beneficial Owners | Related party's trade licence; RM-prepared letter | Required | Required |
| Per-related-party CBRB Limits & Status | CBRB document | Populate if available; else skip | Populate if available; else skip |
| Top 5 Suppliers (name / country / % / terms) | Buyer-supplier document (owner: Mustafa) | Required | Required |
| Top 5 Customers (detail beyond lead name) | Buyer-supplier document / financials | Required | Required |
| Competitors & Market Position | Web search in CLIP (local competitors, size, industry) | Not applicable | Required |
| Business & Management Narrative | Web search on borrowing company plus customer feedback | Required | Required |
| Manager Age / Years / Nationality / Qualification | Email document (manual); combine with management section | Required | Required |
| Total Staff Count | Email document (currently manual) | Required | Required |

### Transaction request & narrative commentary (K, L.2, L.4)

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| Specific Transaction Request Narrative | Built from all documents: eligibility gap, credit need, approval/rejection findings, term sheet | Deterministic path | Drafted via Copilot from uploaded docs |
| Fund-based Limit Assessment (narrative) | Credit memo / financials | Required | Required |
| Non-fund-based Limit Assessment | Credit memo | Required | Required |
| Amendment Justification Narrative | Credit memo | Required | Required |
| Repayment Source Narrative | Credit memo (repayment source) | Required | Required |
| Revenue & Profitability Commentary | Credit memo (business analysis) | Required | Required |
| Assets & Net Worth Commentary | Credit memo | Required | Required |

### AECB bureau & dedupe (documents were in the pack, not ingested)

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| AECB Credit Score / Range (per party) | AECB reports | Required | Required |
| Total Outstanding Liabilities (per party) | AECB reports | Required | Required |
| Total Monthly Instalments | AECB report | Required | Required |
| Number of Defaults / Delinquency Bucket | AECB reports | Required | Required |
| Bounced / Returned Cheques | AECB reports | Required | Required |
| Active Facilities Count (per party) | AECB reports | Required | Required |
| Maximum Overdue Amount & Date | AECB reports | Required | Required |
| Enquiries Last 90 Days | AECB reports | Required | Required |
| FIRCO / Sanctions / Blacklist / World-Check Status | DeDupe / screening pack | Required | Required |
| Google / Adverse-media / ALOC Screening | DeDupe / screening pack | Required | Required |
| Other-bank Exposure (CBRB) | DeDupe pack CBRB PDF | Required | Required |

### Credit Lens rating

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| Current Rating | Internal rating document | Required | Required |
| Override | Internal rating document | Required | Required |
| IFRS 9 Stage | Internal rating document | Required | Required |
| IFRS 9 Provision | Internal rating document | Required | Required |

### RORWA

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| RORWA Assessment Status | Bank RORWA engine | Not required (below AED 25M) | Required when exposure > AED 25M |
| Additional Capital Charge if Rating Downgraded | Bank RORWA engine | Not required | Required when exposure > AED 25M |
| Additional Provisions if Rating Downgraded | Bank RORWA engine | Not required | Required when exposure > AED 25M |
| Impact on RORWA on Rating Downgrade | Bank RORWA engine | Not required | Required when exposure > AED 25M |

### Policy breaches, deviations & caps

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| Policy Breaches | Bank policy engine | Auto (bank engine) | Auto (bank engine) |
| Policy Deviations | Bank policy engine | Auto (bank engine) | Auto (bank engine) |
| RAK Bank Internal Caps Threshold | Bank policy engine | Auto (bank engine) | Auto (bank engine) |
| RAG Status | Bank policy engine | Auto (bank engine) | Auto (bank engine) |
| Comments | Manual free-text | Manual entry | Manual entry |
| CBUAE Large Exposure Caps | Bank policy engine | Auto (bank engine) | Auto (bank engine) |
| Industry Sector Caps Threshold | Bank policy engine | Auto (bank engine) | Auto (bank engine) |
| Total Existing Limits % | Derivable from term sheet | Auto (derived) | Auto (derived) |
| Total Proposed Limits % | Derivable from term sheet | Auto (derived) | Auto (derived) |

### ESG

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| ESG Linked Status | ESG questionnaire / manual | Manual entry | Manual entry |

### Financial highlights & auditors

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| Year / Period | Spread / financials | Required | Required |
| Balance Sheet Date | Audited financials | Required | Required |
| Auditors | Audited financials | Required | Required |
| Auditor Category | Audited financials (add field) | Required | Required |
| Auditor Certificate Qualified | Audited financials (add field) | Required | Required |
| Revenues | Spread / financials | Required | Required |
| Revenue Growth % | Financials | Required | Required |
| Cost of Sales | Spread / financials | Required | Required |
| Cost of Sales % of Turnover | Derivable from spread | Auto (derived) | Auto (derived) |
| Average Growth Rate | Derivable across periods | Auto (derived) | Auto (derived) |
| EBITDA & EBITDA % | Spread / financials | Required | Required |
| Sustainable EBITDA & % | Analyst adjustment (add field) | Analyst input | Analyst input |
| Cash Profit | Derivable from spread (add field) | Auto (derived) | Auto (derived) |
| Net Profit & Margin % | Spread / financials | Required | Required |

### Balance sheet & net worth

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| Fixed Assets | Financials (add field) | Required | Required |
| Current Assets | Spread / financials | Required | Required |
| Total Assets | Spread / financials | Required | Required |
| Tangible Net Worth | Financials | Required | Required |
| Adjusted Tangible Net Worth | Analyst adjustment (add field) | Analyst input | Analyst input |
| Cash & Bank Balance | Spread / financials | Required | Required |
| Total Bank Borrowings | Financials / CBRB | Required | Required |
| Short / Long Term Debt | Financials | Required | Required |

### Coverage & leverage ratios

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| Interest Coverage Ratio | Financials | Required | Required |
| Debt Service Coverage Ratio | Financials | Required | Required |
| Total Debt / EBITDA | Financials | Required | Required |
| Adjusted Leverage (+ for Contractors) | Analyst adjustment (add field) | Analyst input (editable) | Analyst input (editable) |
| Net Cash from Operations | Financials | Required | Required |
| Free Cash Flow | Financials (add field) | Required | Required |

### Working capital & asset conversion cycle

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| Asset Conversion Cycle (+ in Days) | Financials | Required | Required |
| Funded Working Capital Requirement | Financials | Required | Required |
| Gross Working Capital Requirement (Amount & Days) | Financials (add field) | Required | Required |
| Existing Limits with Other Banks | Financials / CBRB | Required | Required |
| Funding Gap | Financials | Required | Required |
| RAK Proposed Funded Exposure | Derivable from term sheet | Auto (derived) | Auto (derived) |
| Owners Contribution (+ %) | Financials | Required | Required |
| Receivables / Inventory / Payable (Amount & Days) | Financials (add field) | Required | Required |
| Total Receivables | Spread / financials | Required | Required |

### Receivables ageing

| Missing info | Document required | SME requirement | Commercial requirement |
|---|---|---|---|
| Less than 90 Days | Financials ageing table | Required | Required |
| 91 - 180 Days | Financials ageing table | Required | Required |
| 181 - 360 Days | Financials ageing table | Required | Required |
| 366 Days and Above | Financials ageing table | Required | Required |

---

## 2. Header section - change requested

The Header must additionally capture:
- Date of Establishment and Trade Licence number (issue date), via Trade Finance.
- Last approval report (renewals only; new-to-bank is NA).
- Memorandum of Association (MoA) and Power of Attorney documents.

---

## 3. Process points from the working session

**Credit Lens Rating (CLR) setup**
- Create the customer in Moody's.
- Inputs: trade licence, NIA report, 3 years of audited financials.
- Use the last 3 years audited (latest year may be draft), e.g. 2025 + 2024 + 2023 audited plus in-house 2026. The CLR rating consumes these.

**RORWA vs CLR**
- RORWA is required only when the requested exposure exceeds AED 25 million; otherwise it is not needed. It gives an understanding of income.
- CLR is the risk rating (probability of default).

**Financials**
- The tear sheet is commercial; financials feed the CLR.
- Adjusted leverage is an input in Financial Highlights - users must be able to enter and modify it at report-generation time.

**Multiple borrowers and co-borrowers**
- Each borrower and co-borrower has their own CBRB, trade licence, and personal AECB (AECB section P).
- Provide the option to handle borrower and co-borrowers separately.
- Check the number of stakeholders and that the corresponding documents are uploaded.

---

## 4. Resulting build actions

1. Support new document inputs: RM-prepared letter, buyer-supplier document, certificate of shareholding / incumbency, share certificate, MoA, Power of Attorney, last approval report, NIA report, and email-sourced fields.
2. Handle borrower and co-borrowers as separate entities, each with their own CBRB, trade licence, and personal AECB (section P), driven by the number of stakeholders.
3. Make Financial Highlights inputs (starting with adjusted leverage) user-editable at report-generation time.
4. Apply conditional logic: RORWA only when requested exposure exceeds AED 25M; SME follows a deterministic path distinct from the mid-corporate CLIP / web-search path.
5. Add CLIP web-search enrichment for competitors / market position and the business-and-management narrative; disable it for SME.
6. Where a required document is not provided (e.g. org chart, CBRB), render "NA" rather than fabricate.
7. Focus on SME first. SME and commercial are two different flows, so we build and validate the SME path before extending to commercial.
8. For anything not fillable from the current documents, let the business teams edit the generated report directly and leave feedback, so the agent learns and improves those sections over time.
