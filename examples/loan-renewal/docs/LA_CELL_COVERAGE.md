# SME LA renewal: how many template cells the agent actually fills

Measured 2026-08-27 against the RAKBANK SME LA template map in `src/sme_la.py`
(52 sections, 1762 physical cells). Every number below comes from one of three
extraction packs, and each number names its pack. Live production is task
definition `loan-renewal-runtime:92`.

## 1. What is being counted, and what is not

The only metric here is **LA template cells filled**. Narrative-report
completeness is not measured and is not a proxy for it: the agent can write a
fluent renewal memo while leaving most of the template blank, and the template
is what gets signed.

Three packs exist and their numbers are **not comparable to each other**:

| pack | what it is | documents |
| --- | --- | --- |
| `live-extractions.json` | a faithful capture of a real run, kept as the control | 9 |
| `fresh-LA-9608906.json` | one case created from scratch on the current build, case `LA-9608906` | 12 |
| `live-plus-cr.json` | a pack built by hand to exercise every mapping, a ceiling and not a result | 18 |

The hand-built pack also carries LA-spelled keys (`trade_licence`, `la_prior`)
that the runtime never writes, so it flatters mappings that the real pipeline
would leave blank. Quoting its number as a result would be wrong.

### A number I am withdrawing

Earlier in this work I quoted **307 of 403 addressable cells, 76.2%**. That
denominator is not sound and should not be used again. "Addressable" was
computed as extract-kind cells minus spare table rows, and what counts as a
spare row depends on how much data the pack supplied. The same definition gives
306 for the 9-document pack, 375 for the 12-document pack and 504 for the
18-document pack, so the percentage measures the fixture as much as the code.

Two denominators do not move with the pack, and those are the ones used here:

- **1762** physical cells in the template map.
- **255** distinct extract-mapped fields. One field is one mapped item in one
  section: one column of a table block, or one cell of a fixed block. It counts
  as answered if any row of its block resolved to a value.

## 2. Result

All three packs measured with one counter (`.tmptest/fieldcov.js`,
`.tmptest/reconcile.js`, `.tmptest/walklocal.js`) on the current code:

| pack | docs | cells filled of 1762 | mapped fields answered of 255 |
| --- | --- | --- | --- |
| `live-extractions.json` (control) | 9 | 35 (2.0%) | 18 (7.1%) |
| `fresh-LA-9608906.json` | 12 | **77 (4.4%)** | **31 (12.2%)** |
| `live-plus-cr.json` (hand-built ceiling) | 18 | 307 (17.4%) | 206 (80.8%) |

Fresh case, cells per section: ownership 16, related_party_details 14,
financial_highlights 11, structure_proposed 11, external_borrowings 9,
guarantors 4, other_bank_facilities 3, pre_screening 3, profile 2,
corporate_tax 2, facility_snapshot 1, exposure_summary 1.

Fresh case, cells per citing source: financials 43, term_sheet 14, cbrb 10,
aecb 4, rating 2, screening 2, id 1, networth 1.

### The control, so the gain is not confused with the fixture

Running the **9-document control pack through the current code gives 35 cells
and 18 fields, exactly what it gave before this segment's changes**. So the
35 to 77 movement is not a mapping change that would have lifted any pack. It
is attributable to: four more documents in the case, the `reference_report`
second pass that now also extracts under the `la_prior` schema, re-extraction on
the current build, and one mapping fix (section 4.5) whose effect was measured
at exactly +2 cells on the pack that needed it and 0 on the two that did not.

## 3. Where the other 1685 cells are

Every cell lands in exactly one bucket and the buckets sum back to 1762. This
reconciles two independent ways and is checked by the script rather than
asserted:

```
1762 physical cells
  1133  extract-kind          (could come from a document)
   254  derive                (template formulas Excel computes on open)
   192  manual                (reviewer entry)
   183  fetch                 (bank system feeds: iBPS, Finacle, CRM)

1133 extract-kind, on the fresh case
    73  filled
   302  empty, and the map declares which document should fill them
   758  spare table rows (capacity beyond what this customer has)
```

**629 of the 1762 cells will never be filled by extraction, by design.** The
254 formula cells are computed by Excel when the workbook opens, and
`la_workbook.py` refuses to write over them and sets `fullCalcOnLoad="1"`. That
is the grounding gate working: the agent does not invent a figure the template
computes.

The 758 spare rows are real capacity, not a gap. The External Borrowings block
holds 13 bank rows because some customers bank with 13 banks. This one does not.

So the honest headline for the fresh case is **77 filled, 302 identified and
unfilled, 758 spare, 629 out of scope**.

### The 302, by the document that would fill them

| document | cells | in the sample folder? |
| --- | --- | --- |
| call_report | 104 | no |
| bank_statement | 41 | no |
| trade_licence | 39 | no (bundled into the "Trade licence and IDs" intake row) |
| cbrb | 25 | yes, returned partially |
| la_prior | 18 | yes, returned four empty arrays (section 5.2) |
| other_bank_fol | 15 | no |
| id | 14 | yes, but the file is not an identity document (section 5.1) |
| financials | 11 | yes, returned at the wrong scale (section 4.1) |
| buyer_supplier | 8 | no |
| receivables_ageing | 6 | no |
| rating | 5 | yes, and the page does not print these five facts (section 4.5) |
| structure | 5 | no, and it has no extraction schema at all |
| corporate_tax | 4 | no |
| vat_returns | 4 | no |
| stock_statement | 2 | no |
| screening | 1 | yes |

**Ten of the sixteen source documents are simply not in the demo folder.** Of
the 302, 217 are waiting on a document nobody has supplied.

### What each document is worth, as a property of the map alone

This table does not move with any pack (`.tmptest/srcworth.js`; the totals
agree with the map's own 1133):

| source | first row | spare rows | total |
| --- | --- | --- | --- |
| bank_statement | 41 | 316 | 357 |
| call_report | 100 | 102 | 202 |
| other_bank_fol | 13 | 117 | 130 |
| cbrb | 19 | 92 | 111 |
| trade_licence | 18 | 87 | 105 |
| la_prior | 13 | 74 | 87 |
| id | 6 | 33 | 39 |
| structure | 5 | 20 | 25 |
| financials | 6 | 14 | 20 |
| vat_returns | 4 | 12 | 16 |
| rating | 5 | 8 | 13 |
| buyer_supplier | 8 | 0 | 8 |
| receivables_ageing | 6 | 0 | 6 |
| corporate_tax | 4 | 0 | 4 |
| term_sheet | 1 | 3 | 4 |
| stock_statement, screening, rb5, aecb | 6 | 0 | 6 |
| **total** | **255** | **878** | **1133** |

Two things fall out of this table. The bank statement and the call report
together are **559 of the 1133 extract-kind cells, 49%**, and neither exists in
any demo folder. And `spread` does not appear at all: the Financial Spread is a
**required** document, it is in the pack, it returned 20 correctly scaled
figures, and **not one LA cell reads it**.

## 4. Defects found and fixed

### 4.1 Every AED figure from the audited statements was out by 1000x

`financials` returned `revenues_aed: 850153871000` for a travel group whose own
statements print turnover as 850,153,871. `total_assets_aed` came back as
122,659,577,000 against a printed 122,659,577. The Financial Highlights table
showed it.

Cause: the `_AED_UNITS` prompt fragment carried a worked example built from this
customer's own figures. 146,881 appears in the pack twice, as 146,881 in the
spread (which **is** headed AED 000) and as 122,659,577 in the audited
statements (which are in absolute dirhams). Reading one example, the extractor
applied the multiplier to the statements too.

The same payload proves it beyond argument. `financials.financial_highlights`
came back with **four rows for two fiscal years**, the same years twice, one
pair scaled and one pair not:

```
"2024-25 (FY ended 31-Mar-2025)"  audited:false  revenues_aed  850,153,871,000
"2023-24 (FY ended 31-Mar-2024)"  audited:false  revenues_aed  707,838,257,000
"2024-25"                         audited:true   revenues_aed      850,153,871
"2023-24"                         audited:true   revenues_aed      707,838,257
```

Two passes over one chunked document disagreed with each other about scale by
exactly 1000. Corroborating evidence: `rating.pdf` states "Amounts Printed in
Thousands" and `rating_model` is "Corporate Rating Model (Net Sales above 350
million AED)", both consistent with a turnover of AED 850m and not AED 850bn.
The `receivables_ageing` array inside the same extraction was **not** inflated
(49,003,175), which shows the multiplier was invented per-figure rather than
read once off a page.

Fix (commit `2eb53f4`): `_AED_UNITS` now states the scale question as a test
about the page, gives the no-heading case its own worked example, and requires
the extractor to return **`_scale_note`** - the scale it read and where it read
it. `_scale_note` was added to `_fields()` and to all 18 explicit schema
literals, so a figure whose scale was invented is now visible rather than merely
wrong.

**This fix is committed, pushed, built as image `lacells93` and registered as
`loan-renewal-runtime:93`, but it is NOT live.** See section 6.

### 4.2 A 1000x gap was being reported to the reviewer as a scope difference

The cross-document reconciliation compared the spread's revenue (836,360,000)
with the audited figure (850,153,871,000), found a ratio of 1016, and told the
reviewer to go and check whether one figure was single-entity and the other
consolidated. Two documents about the same company do not differ by a factor of
exactly 1000 because one consolidates the group.

Fix (same commit): a ratio sitting near a power of a thousand is now named as a
**unit scale error** and points the reviewer at the scale printed on each source
page and at `_scale_note`. Verified on the classifier: 1016.49 to UNIT x1000,
835.09 to UNIT x1000, 1000000 to UNIT x1000000, 2.40 to SCOPE, 3000 to SCOPE,
1.03 to PERIOD.

### 4.3 Last year's LA was extracted and then never read

The runtime stores the prior-year LA under `reference_report` and runs a second
pass over it with the `la_prior` schema, saving to `la_prior#part0`. Every LA
cell mapped to `la_prior` was looking up a key the runtime never writes. The
captured fixtures hid it, because the hand-built pack carries the LA-spelled key.

Fix (commit `a69323f`): `_exDoc(ex, key)` folds `reference_report` onto
`la_prior` and `term_sheet` onto `structure`, and all seven raw lookups now go
through it. `trade_licence` is deliberately **not** folded onto `id`, even
though one intake row bundles both papers: a citation has to name the document
actually read, and id data is not evidence that the licence said anything.
`newcells.js` proves the fold against a payload carrying only the pipeline's
name, so removing the fold blanks the cell.

### 4.4 The call report row rendered the literal string "undefined"

`DOC_ICONS` had no entry for `call_report` and the checklist interpolates
`DOC_ICONS[d.key]` straight into `innerHTML`. Fixed in the same commit, plus an
assertion that every key in `DOCS` has an icon.

### 4.5 The Credit Grade cells sat blank next to a document stating the grade

The two Credit Grade cells read `rating_for_approval` and fell back to
`current_rating`. This customer's `rating.pdf` prints neither. Decoding the
page shows it states `Model Calculated Rating - Model Scale  57.435  5-
1.2000%` and carries no "Current Rating", no "Rating for Approval", no
"Override" and no "IFRS" or "Stage" anywhere. So the extractor was right to
return `proposed_rating: "5-"` alone, and five rating-declared cells are
correctly blank because the page does not state those five facts.

Fix (commit `7b5e3b1`): `proposed_rating` added as a further fallback on
`facility_snapshot!L25` and `profile!K59`, and **deliberately not** on
`profile!J59`, which is the CL rating and carries the `cl_rating` enum: the
model scale is a different vocabulary and writing "5-" there would put a value
in the cell that the template's own validation rejects, which is worse than a
blank. Measured at +2 cells on the fresh pack, 0 on the control and 0 on the
hand-built pack, both of which already carry an approval grade.

**This fix is committed but not built and not deployed.**

## 5. Found and deliberately not fixed

### 5.1 `web/samples/orchid/id.pdf` is not an identity document

It is a profit and loss statement for "Orchid group International DMCC & its
Subsidiaries". That is why `id.individuals` comes back as an empty array, why 14
id-declared cells are blank, and why `profile!A59` cites "Emirates ID /
Passport" for bytes that were a P&L. This is a fixture mislabelling. I have not
re-tagged it, because re-tagging a demo file to make a number go up is exactly
the kind of fixture shopping this measurement discipline exists to prevent.

### 5.2 `la_prior` returned four empty arrays

The prior-year LA extraction returned `cbrb_prior: []`, `covenants: []`,
`other_bank_facilities: []`, `other_bank_term_loans: []` and none of its
scalars. The credit memo states the RAKBANK relationship began September 2025,
so there may genuinely be no prior-year LA figures for this customer and the 18
`la_prior` cells may be correctly blank. **This is unconfirmed.** It needs a
customer with a real prior-year LA to distinguish "correctly blank" from
"extraction returned nothing".

### 5.3 The Financial Highlights table shows two fiscal years four times

Section 4.1 shows why. Deduping the period rows now would hide the scale bug
rather than fix it, and merging the two rows for one year would compose a row
the document does not print anywhere. The right order is: roll revision 93,
confirm both passes report the same scale, then dedupe on the fiscal year. Doing
the dedupe first would make the table look right while the figures stay wrong.

### 5.4 Four cells are declared `derive`/`formula` and filled by extraction

`financial_highlights!A87` to `A90`, the period labels, are declared as template
formulas but are taken verbatim from the `financials` extraction. A period label
copied off a page is not a computed figure, so this does not breach the
grounding gate, but the declared kind is wrong and the readiness view will
mis-describe them. `wbaudit.py` reports 56 cells in this shape across the map.

## 6. Deployment state, stated plainly

| item | state |
| --- | --- |
| `loan-renewal-runtime:92` | **live**, service `loan-renewal-Service-Gweb3j6Tys97`, 2/2 running, verified in-browser |
| `loan-renewal-runtime:93` (image `lacells93`, the AED scale fix) | built and registered, **not rolled** |
| commit `7b5e3b1` (the Credit Grade fallback) | committed, **not built** |

**Production is still showing the 1000x figures in Financial Highlights.** The
rollout of revision 93 was refused by the permission classifier, on the grounds
that the only standing input was "continue" and the earlier "deploy all changes"
request had already been satisfied by revisions 91 and 92 and never named this
production cluster and service. Clearing it requires you to name the production
service and authorise the deploy. I have not worked around it.

Everything measured in section 2 was measured on the current code, which is
revision 92 plus commit `7b5e3b1`. The 1000x figures do not affect the cell
counts, only the correctness of the figures inside them.

## 7. What stands between here and a filled LA, ranked by cells

1. **Bank statement analysis as a primary source - 357 cells.** No sample
   document exists in any demo folder. This also aligns with the standing
   finding that roughly 70% of SME proposals are not financial-statement backed.
2. **Call report and site visit - 202 cells.** No sample document exists.
3. **Add intake rows for the ten document types that have none** -
   `vat_returns`, `corporate_tax`, `trade_licence`, `other_bank_fol`,
   `structure`, `receivables_ageing`, `stock_statement`, `screening`,
   `buyer_supplier`, `rb5`. This is the single largest structural cap: the
   checklist has 13 rows and the map reads 19 sources. `screening` is the proof
   case - it has a schema and a sample file, and it had to be uploaded by script
   because `guided()` only walks `DOCS`.
4. **Other bank facility offer letters - 130 cells.** No sample document.
5. **Split the "Trade licence and IDs" intake row - 105 cells.** One row
   currently bundles two different papers under one docType, so the licence has
   no extractor of its own.
6. **Build an extraction schema for `structure` - 25 cells.** It has none, so it
   extracts as free-form and fills nothing.
7. **Wire the Financial Spread to LA cells.** It is required, present, correctly
   scaled and read by nothing. Correcting an earlier claim of mine: this is
   **not** the largest code-only lever. The spread carries no facility, bureau
   or conduct data, so its realistic reach is the roughly 20 cells that
   currently declare `financials`, as a fallback when the audited statements are
   absent or unreadable.
8. **Supply a blank LA template.** `data/la-template.xlsx` does not exist, so
   `la.workbook` returns its "template is not on this runtime" error and no
   filled workbook can be produced at all.

## 8. Verification status

Green on the current code: `newcells.js` (42 assertions), `cellmap.js`,
`wbvalues.js`, `wbfill.py`, `wbui.js`, `wbaudit.py`, `provenance.js`,
`readiness.js`, `checkjs.py` (the page parses, 6044 lines), `py_compile` on all
four Python files. The fresh-case walkthrough produced 11 tab screenshots with
**0 literal `undefined` / `NaN` / `[object Object]` in the DOM** and no
JavaScript errors.

**`rya doctor` was NOT run, and this environment cannot run it.** `src/agent.py`
has been modified eleven times across this work. Someone with a working `rya`
needs to run it before any of this is trusted in a release.
