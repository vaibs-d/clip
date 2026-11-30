"""Loan Application renewal orchestrator - see rya.agent.yaml for the manifest.

Pipeline (the eight steps from the BBG spec, as durable RWAP primitives):

1. message.received  -> intent parse (Bedrock haiku route) + CIF resolution
2. checklist         -> the case asks for AECB, spread, IDs, reference report
3. file.uploaded     -> checklist updated; when complete, extraction fans out
4. extract_document  -> one retryable job per document (Bedrock PDF blocks)
5. derive schema     -> the reference report defines which fields matter
6. filter            -> deterministic subset of the big JSON (no model)
7. compose_report    -> cited report; grounding gate blocks unsourced figures
8. approval          -> human signs; only then la.update_record writes the DB

Tools are thin leaves over the SQL store (la_archive / la_renewals / la_cases /
la_extractions). The four system-of-record tools (archive.lookup_cif,
la.create_file, la.create_renewal, la.update_record) switch to the bank's real
archive/LA systems over HTTP when BANK_API_BASE_URL is set - see the bank-of-
record seam below - with the SQL store as the fallback until then. Nothing is
seeded from a file: customer records live entirely in the database.
"""

import ast
import asyncio
import hashlib
import json
import os
import re
import types
from datetime import datetime, timezone
from pathlib import Path

from rya import define_agent

agent = define_agent()

# Local data directory (holds the SQLite file when no Postgres URL is set). The
# archive is NOT seeded from any file - customer records live entirely in the
# la_archive table, created by la.create_file or loaded from the bank's systems.
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
# The intake now covers the documents a real BBG LA is actually built from, not
# just the original four. Each maps to sections the reference LA asks for
# (facility limits, rating, bank borrowings/CBRB, guarantor net worth, and the
# audited financials/business writeup). reference_report (the prior-year approved
# LA / renewal report) is NOT required: a simplified SME renewal legitimately
# carries a BA Letter / FOL instead of a prior renewal report, and hard-gating on
# it blocked those packs from starting at all (Learnwell and every simplified pack).
# It stays OPTIONAL - it drives the output FORMAT when present, but the schema
# derivation falls back to the built-in reference format without it, exactly as
# every TWC case (which never required it) already composes end-to-end.
REQUIRED_DOCS = ["aecb", "spread", "id", "term_sheet", "rating",
                 "cbrb", "networth", "financials", "cmr", "reference_report",
                 "facility_request"]
# The bank's blank LA workbook, which la.workbook fills. Not committed: the only
# copies in circulation are filled LAs carrying a real customer's figures, and a
# blank has to be derived from one and checked before it goes anywhere near a
# repository. Absent, la.workbook says so rather than generating a lookalike -
# an xlsx built from scratch would lose the merged ranges, the print areas and
# every formula the LA derives its own numbers from.
LA_TEMPLATE_NAME = "la-template.xlsx"


def _la_template_path():
    """The template, or None. LA_TEMPLATE_PATH wins so a deployment can mount it
    read-only somewhere outside the image."""
    env = os.environ.get("LA_TEMPLATE_PATH", "").strip()
    for p in ([Path(env)] if env else []) + [DATA_DIR / LA_TEMPLATE_NAME]:
        if p.is_file():
            return p
    return None

# Optional intake: accepted and extracted when uploaded, but NOT gating - a
# case completes on the required set alone. credit_memo is the RM's business
# writeup: it is the SOURCE for the LA's qualitative/analytical sections and
# for the RM's recommendation + risk narrative, so it is high-value but a case
# without it still runs (those sections then render "Not available").
# screening is the compliance/due-diligence pack (FIRCO/sanctions, blacklist,
# EMCR, legal cases, web/adverse-media, Probe, ALOC, RB-5): it is the SOURCE for
# the LA's Dedupe/Screening section. Those checks live in separate bank systems,
# never in the financial PDFs, so without it that whole section stays "Not
# available" - by design, the gate refuses to fabricate a screening result.
# The corroborating financial docs (vat_returns, corporate_tax,
# receivables_ageing, stock_statement, buyer_supplier) each feed a real LA cell -
# the Other Quantitative Info sections (VAT quarters at R144, Corporate Tax at
# R143, Receivables at R156, Inventory at R163) and the Top Customers/Suppliers
# block at R256. Their schemas, prompts and classify hints already exist; they
# are advertised here so the classifier offers them and the UI checklist shows
# them, turning documents that were being dropped on the floor (a pack's filed
# VAT returns, receivables ageing, stock statement) into sourced LA figures.
OPTIONAL_DOCS = ["credit_memo", "financials_coborrower", "screening",
                 "avg_balance_report", "turnover_report", "mol", "wps", "proof_of_staff", "insurance",
                 "invoice", "aloc", "emcr", "bank_statement", "order_book", "correspondence",
                 "call_report",
                 "trade_licence", "structure", "other_bank_fol", "bank_exposure",
                 "vat_returns", "corporate_tax", "corporate_tax_coborrower", "receivables_ageing",
                 "stock_statement", "buyer_supplier", "system_snapshot"]

# Product-aware intake. LA is the umbrella credit-renewal process; TWC (Trade
# Working Capital) and RBL are product segments that flow through the SAME
# pipeline (extract -> merge -> grounded compose -> approval) - the divergence
# is only WHICH documents gate the case and which assessment route leads.
#   - TWC renewals are assessed primarily on the CASHFLOW route (bank statements
#     / Perfios, turnover-based DSCR) for the sub-AED-5M tickets that dominate
#     the segment, so `bank_statement` is REQUIRED and `reference_report` is
#     NOT (TWC packs carry a BA Letter / FOL, not a prior renewal report - it is
#     still accepted optionally to drive the output format when present).
#   - `financials` (audited FS) is NOT required for TWC. The cashflow route is
#     underwritten on the operating-account turnover (bank_statement) plus the
#     SME spread workbook (`spread`), which together carry the P&L / balance-
#     sheet figures the assessment needs; real sub-5M TWC packs routinely have
#     no audited FS (4 of 7 live test packs did not). It stays OPTIONAL so an
#     audited set still feeds the report when present, but its absence no longer
#     blocks a genuine cashflow-led deal. Fame-type packs missing spread AND
#     bank_statement still fail the gate correctly on those two.
#   - LA / RBL lead on the balance-sheet route (audited financials + spread).
#     reference_report (prior renewal report) is OPTIONAL for them too: schema
#     derivation falls back to the built-in reference format when it is absent,
#     so a simplified SME renewal that carries a BA Letter instead of a prior LA
#     is no longer blocked from starting.
# Any product not listed falls back to REQUIRED_DOCS / OPTIONAL_DOCS.
# cmr and the prior LA gate every renewal (bank, Oct 2026: the CMR is uploaded on
# every case and is the primary source for the facility snapshot). The prior LA is
# `reference_report` in this vocabulary (la_prior is its alias); a case the RM
# declares as having no previous LA drops it in route_required_docs.
# The customer's signed Business Banking Facility Request Form is mandatory on
# every case (bank, 20 Nov 2026).
_TWC_REQUIRED = ["aecb", "spread", "id", "term_sheet", "rating",
                 "cbrb", "networth", "bank_statement", "cmr", "reference_report",
                 "facility_request"]
REQUIRED_DOCS_BY_PRODUCT = {"TWC": _TWC_REQUIRED}
OPTIONAL_DOCS_BY_PRODUCT = {
    # call_report is accepted and extracted but does NOT gate here, even though
    # sme_la.REQUIRED_DOCS lists it as required. The two lists answer different
    # questions: sme_la says what the LA needs in order to be complete, this one
    # says what intake refuses to proceed without. Gating on it would stall every
    # pack assembled before the Call Report extractor existed, and a stalled case
    # tells the RM less than a filled LA with the Call Report cells shown empty.
    "TWC": ["credit_memo", "financials_coborrower", "screening",
            "call_report", "financials",
            "trade_licence", "structure", "other_bank_fol", "bank_exposure",
            "order_book", "correspondence",
            "vat_returns", "corporate_tax", "corporate_tax_coborrower", "receivables_ageing",
            "stock_statement", "buyer_supplier", "system_snapshot"],
}


def required_docs_for(product):
    """The gating document set for a product (defaults to the LA set)."""
    return REQUIRED_DOCS_BY_PRODUCT.get((product or "LA").upper(), REQUIRED_DOCS)


def optional_docs_for(product):
    """The non-gating (accepted + extracted) document set for a product."""
    return OPTIONAL_DOCS_BY_PRODUCT.get((product or "LA").upper(), OPTIONAL_DOCS)


def route_required_docs(product, intake):
    """The TWC BBG decision tree, applied to the required set.

    The tree (RM enters CIF -> individual/joint limit -> related parties ->
    limit band): a clean limit under AED 4M / CTO under 50M is assessed on the
    BANK STATEMENT route; above it, on the AUDIT REPORT BACKED route - audited
    financials gate and the bank statement stops gating. A joint borrowing
    (borrower + co-borrower) on the audit route also needs the co-borrower's
    audited statements (combined or independent - either satisfies the type).
    Related parties = yes adds the system checks / screening pack, because
    system checks and CBRB must be conducted for the related entities too.
    """
    docs = list(required_docs_for(product))
    if not intake:
        return docs
    band = str(intake.get("limitBand") or "").lower()
    la_type = str(intake.get("laType") or "").lower()
    joint = str(intake.get("structure") or "").lower() in ("joint", "borrower_coborrower")
    related = str(intake.get("relatedParties") or "").lower() in ("yes", "true", "1")
    # The RM declared there is no previous LA (first LA in this format, or a case
    # without one): the prior-LA cells stay empty instead of the case stalling.
    if str(intake.get("priorLa") or "").lower() in ("no", "false", "0"):
        for k in ("reference_report", "la_prior"):
            if k in docs:
                docs.remove(k)
    if la_type == "nonfinancial":
        # Non-financial backed: financials and the spread are NOT mandatory -
        # the pack must never be nagged for financials it legitimately lacks.
        for k in ("financials", "spread", "financials_coborrower"):
            if k in docs:
                docs.remove(k)
        if "bank_statement" not in docs:
            docs.append("bank_statement")
    elif band == "above4m":
        if "financials" not in docs:
            docs.append("financials")
        if "bank_statement" in docs:
            docs.remove("bank_statement")
        if joint and "financials_coborrower" not in docs:
            docs.append("financials_coborrower")
    elif band == "under4m":
        if "bank_statement" not in docs:
            docs.append("bank_statement")
    if related and "screening" not in docs:
        docs.append("screening")
    return docs


def _cif_from_case_id(case_id):
    """The CIF out of a case id of any shape - 'LA-9226029', 'TWC-0222614', or a
    versioned 'LA-9226029-c2'. The product is a letter prefix and the cycle a '-c{N}'
    suffix, so the CIF is the digit run between them, not the last dash segment (which
    on a versioned id is the cycle)."""
    m = re.search(r"-(\d+)(?:-c\d+)?$", str(case_id or ""))
    return m.group(1) if m else str(case_id or "").rsplit("-", 1)[-1]

# Who "we" are, spelled every way our own paper spells it. Half a dozen prompts
# turn on the difference between our facilities and another bank's, and they used
# to say only "not RAKBANK" - which is not enough, because our own facility offer
# letter is signed "The National Bank of Ras Al Khaimah (P.S.C.)" and a model with
# no glossary reads that as a competitor. On the Glazier pack that put our own four
# facilities into the LA's OTHER-bank tables, doubling the customer's apparent
# borrowings from a document we issued ourselves.
OUR_BANK = ("RAKBANK, also written 'The National Bank of Ras Al Khaimah (P.S.C.)', "
            "'National Bank of Ras Al Khaimah', 'RAK Bank' or 'NBRAK' - all of these "
            "are the SAME bank and it is OUR bank, the lender writing this LA")

# Human-readable label for each docType, used to make report citations name the
# actual source document a reviewer would open rather than a terse code
# (e.g. "[source: Audited Financial Statements (financials).net_profit_aed @ p3-4]").
DOC_LABELS = {
    "aecb": "AECB Credit Report",
    "spread": "Financial Spread",
    "id": "Trade Licence / ID",
    "term_sheet": "Facility Term Sheet",
    "rating": "Internal Credit Rating",
    "cbrb": "CBRB Bank Borrowings Report",
    "networth": "Personal Net Worth Statement",
    "financials": "Audited Financial Statements",
    "financials_coborrower": "Audited Financial Statements (Co-borrower)",
    "credit_memo": "RM Credit Memo / Business Writeup",
    "reference_report": "Reference Renewal Report",
    "bank_statement": "Bank Statement Analysis",
    "screening": "Dedupe / System Checks",
    "aloc": "ALOC Checks",
    "emcr": "EMCR Search Report",
    "facility_request": "Business Banking Facility Request Form",
    "trade_licence": "Trade Licence / MOA",
    "other_bank_fol": "Other Bank Facility Offer Letter",
    "la_prior": "Prior Year Approved LA",
    "vat_returns": "Filed VAT Returns (VAT 201)",
    "corporate_tax": "Corporate Tax Filing",
    "corporate_tax_coborrower": "Corporate Tax Filing (Co-borrower)",
    "receivables_ageing": "Receivables Ageing Schedule",
    "stock_statement": "Stock / Inventory Statement",
    "buyer_supplier": "Buyer / Supplier Declaration",
    "call_report": "Call Report / Site Visit Report",
    "order_book": "Order Book / Work in Hand",
    "correspondence": "Approval Email / Correspondence",
    "structure": "Proposed Facility Structure Sheet",
    "rb5": "RB5 Checks",
    "bank_exposure": "RAKBANK Customer Exposure Report",
    "cmr": "BBG Customer Monitoring Report (CMR)",
    "system_snapshot": "Bank System Snapshot (LA SYS)",
    "simplified_questionnaire": "Simplified TWC Questionnaire",
    # Document Type Master additions (IBPS list) - classification categories the
    # credit file needs even where no LA cell reads them directly.
    "kfs": "KFS (Key Fact Statement)",
    "photographs": "Photographs of Premises",
    "tenancy_contract": "Ejari / Tenancy Contract",
    "proof_of_staff": "Proof of Staff / Employee List",
    "wps": "WPS Report",
    "mol": "MOL & MOL Status",
    "aecb_consent": "AECB Consent Form",
    "vat_certificate": "VAT Registration Certificate",
    "insurance": "Insurance Copy",
    "avg_balance_report": "Average Balance Report",
    "turnover_report": "Outstanding / Turnover Report",
    "title_deed": "Title Deed",
    "valuation": "Property Valuation Report",
    "invoice": "Invoices",
    "additional": "Additional Documents",
    "cross-document": "Cross-document reconciliation",
}

_CUSTOM_DOC_PREFIX = "custom__"


def _is_custom_doc_type(doc_type):
    return isinstance(doc_type, str) and doc_type.startswith(_CUSTOM_DOC_PREFIX)


def _custom_known_type(doc_type):
    """The defined type a custom category was named after, if any.

    A tester whose page did not yet offer a type names it by hand ('Businesss Banking
    Facility Request Form', UAT 20 Nov, Unity 0978989): same words, a letter doubled.
    The file then also attaches under the defined type, so its extractor runs and a
    required document is not reported missing."""
    if not _is_custom_doc_type(doc_type):
        return None

    def norm(s):
        s = re.sub(r"[^a-z0-9]+", " ", str(s or "").lower())
        return " ".join(re.sub(r"(.)\1+", r"\1", s).split())
    want = norm(doc_type[len(_CUSTOM_DOC_PREFIX):])
    if not want:
        return None
    for k, lab in DOC_LABELS.items():
        if k not in ("bank_system", "intake", "formula", "manual") and norm(lab) == want:
            return k
    return None


def _custom_doc_label(doc_type):
    if not _is_custom_doc_type(doc_type):
        return ""
    tail = re.sub(r"_+", " ", doc_type[len(_CUSTOM_DOC_PREFIX):]).strip()
    if not tail:
        return "Custom document"
    return "Custom - " + tail


def _doc_label(doc_type):
    return DOC_LABELS.get(doc_type) or _custom_doc_label(doc_type) or str(doc_type or "")


def _default_report_schema():
    return {"sections": [
        {"title": "Borrower & Facility Overview", "narrative": True},
        {"title": "Financial Highlights", "narrative": False,
         "fields": ["Revenue", "Net Profit", "Total Assets",
                    "Total Liabilities", "Net Worth / Equity",
                    "Current Ratio", "Leverage Ratio", "Period / Basis"]},
        {"title": "Banking Conduct & Account Turnover", "narrative": False},
        {"title": "Existing & Other-Bank Exposure", "narrative": False},
        {"title": "Security / Collateral & Support", "narrative": False},
        {"title": "Observations & Risk Comments", "narrative": True},
    ]}


def _norm_key(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")


def _custom_section_candidates(report_schema):
    schema = report_schema if (isinstance(report_schema, dict)
                               and isinstance(report_schema.get("sections"), list)) \
        else _default_report_schema()
    out = []
    for sec in schema.get("sections") or []:
        title = str((sec or {}).get("title") or "").strip()
        if not title:
            continue
        fields = []
        for field in (sec.get("fields") or []):
            field = str(field or "").strip()
            if field and field not in fields:
                fields.append(field)
        out.append({"title": title, "narrative": bool(sec.get("narrative")),
                    "fields": fields[:16]})
    return out


def _sanitize_custom_matches(raw_sections, candidates):
    by_title = {str(c["title"]).strip().lower(): c for c in (candidates or [])}
    out = []
    seen = set()
    for sec in raw_sections or []:
        cand = by_title.get(str((sec or {}).get("title") or "").strip().lower())
        if not cand:
            continue
        fields = []
        allowed = {str(f).strip().lower(): f for f in cand.get("fields") or []}
        for field in (sec.get("fields") or []):
            hit = allowed.get(str(field or "").strip().lower())
            if hit and hit not in fields:
                fields.append(hit)
        keep = bool(fields) or cand.get("narrative")
        key = cand["title"].lower()
        if not keep or key in seen:
            continue
        out.append({"title": cand["title"], "narrative": bool(cand.get("narrative")),
                    "fields": fields})
        seen.add(key)
    return out


def _custom_extract_schema(section_matches):
    props = {"_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
             "_section_matches": {"type": "array"},
             "_field_map": {"type": "object"}}
    field_map = {}
    seen = set()
    for sec in section_matches or []:
        sec_key = _norm_key(sec.get("title")) or "section"
        if sec.get("narrative"):
            key = f"note__{sec_key}"
            if key not in seen:
                props[key] = {}
                field_map[key] = {"section": sec.get("title"), "field": "Narrative note"}
                seen.add(key)
        for field in (sec.get("fields") or []):
            base = _norm_key(field) or sec_key
            key = base if base not in seen else f"{sec_key}__{base}"
            i = 2
            while key in seen:
                key = f"{sec_key}__{base}_{i}"
                i += 1
            props[key] = {}
            field_map[key] = {"section": sec.get("title"), "field": field}
            seen.add(key)
    # Every mapped field is required - without this the model tends to return
    # only `_evidence` and skip the content keys entirely, leaving the saved
    # extraction with matches but nothing citable. Nulls are stripped on save.
    return ({"type": "object", "properties": props,
             "required": list(field_map.keys())}, field_map)

INTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["start_renewal", "status", "other"]},
        "cif": {"type": "string", "description": "CIF number mentioned, or empty"},
        "product": {"type": "string", "enum": ["LA", "RBL", "TWC"]},
    },
    "required": ["action", "cif", "product"],
}

# Fixed field names per docType: independent chunk calls MUST share keys or
# the provenance merge can't align them (found live: chunk 0 said
# annual_revenue, chunk 1 said annual_revenue_aed - conflict undetected).
def _fields(*names):
    return {"type": "object",
            "properties": {**{n: {} for n in names},
                           # Tier-3 provenance: per-field source LOCATOR (the
                           # section/table/row label the value sits on) - never
                           # the numeric value, so it cannot trip the grounding
                           # gate. Maps filled field name -> short label.
                           "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
                           # The scale the extractor read off the page, and where.
                           # See _AED_UNITS: whether to multiply a figure by 1000 is
                           # a fact the document states, and a scale that was assumed
                           # rather than read is the difference between AED 850m and
                           # AED 850bn. Declared here so the answer is inspectable
                           # instead of only its consequences being visible.
                           "_scale_note": {"type": "string"}},
            "required": list(names)}

EXTRACTION_SCHEMAS = {
    # The pack usually holds MORE THAN ONE AECB report (borrower, each
    # co-borrower, and each personal/corporate guarantor). Capture every party
    # as its own row so the Dedupe/AECB section can list them all, not just one.
    "aecb": {
        "type": "object",
        "properties": {
            "parties": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "role": {}, "credit_score": {},
                "total_outstanding_liabilities_aed": {}, "monthly_obligations_aed": {},
                "active_facilities": {}, "defaults": {}, "bounced_cheques": {},
                "worst_delinquency_bucket": {}, "report_date": {},
                # The External Borrowings table's own columns, per party. The
                # template names CBRB as that table's source and the pack does not
                # always hold one - Glazier's has nine bureau reports and no CBRB
                # print-out at all, so the table read as thirteen missing cells
                # next to a document that states the same borrowings.
                #
                # Same key names as the `cbrb` schema on purpose: the table binds
                # both sources through one column map, and a second set of names
                # for the same figures is how a table ends up filling from one
                # source and silently not from the other.
                #
                # These are the bureau's OWN summary figures, not a total of the
                # per-provider rows below. A summed column would be a computed
                # figure, which the grounding gate forbids and which would be
                # wrong anyway whenever the report lists a facility the summary
                # excludes.
                "funded_limit_aed": {}, "funded_outstanding_aed": {},
                "non_funded_limit_aed": {}, "non_funded_outstanding_aed": {},
                "number_of_banks": {}, "classification": {},
                # Per-party adverse-indicator flags lifted verbatim from the bureau
                # report (default, write-off, arrangement, irregular, suspended,
                # settlement, deceased, left-country, NDDSF, NLS, restructured,
                # court case). Text labels only, so nothing here trips the gate.
                "adverse_indicators": {"type": "array", "items": {}},
                "bounced_cheque_details": {}, "court_case_details": {},
                # The overdue amount the report prints for the party, and its
                # telecom / utility outstanding (Etisalat, du, DEWA ...), which the
                # bank's checklist reads apart from overdues ("Nil overdues except
                # communication charges"). Both verbatim printed figures, never a
                # total of the contract rows, so neither trips the grounding gate.
                "overdue_amount_aed": {}, "telecom_outstanding_aed": {}}}},
            # Adverse indicators / red flags for the WHOLE obligor group - the
            # "highlight the risk" section the credit team reads first. One object
            # per flag so the report can list party + type + detail.
            "adverse_indicators": {"type": "array", "items": {"type": "object",
                "properties": {"type": {}, "party": {}, "provider": {},
                    "details": {}, "status": {}, "amount_aed": {}}}},
            # Other-bank exposure, ONE ROW PER credit provider (bank/FI) reported
            # by the bureau - the "Other Banks exposure" table the credit team
            # needs. All money verbatim from the report, so grounding-safe.
            "providers": {"type": "array", "items": {"type": "object", "properties": {
                "provider": {}, "party": {}, "contract_type": {},
                "total_approved_limit_aed": {}, "total_outstanding_aed": {},
                "emi_amount_aed": {}, "total_installments": {},
                "remaining_installments": {}, "overdue_amount_aed": {}, "status": {}}}},
            # Top-level = the primary borrower, kept for back-compat with the
            # single-party report and the cross-doc reconciliation.
            "credit_score": {}, "total_outstanding_liabilities_aed": {},
            "monthly_obligations_aed": {}, "active_facilities": {}, "defaults": {},
            "bounced_cheques": {}, "worst_delinquency_bucket": {},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    "spread": {
        "type": "object",
        "properties": {
            # Income Statement - Core P&L line items
            **{n: {} for n in (
                "annual_revenue_aed", "cost_of_sales_aed", "gross_profit_aed",
                "operating_expenses_aed", "depreciation_aed", "ebitda_aed",
                "ebit_aed", "finance_cost_aed", "pbt_aed", "tax_aed",
                "net_profit_aed",
                # Balance Sheet - Asset and Liability items
                "cash_aed", "trade_receivables_aed", "inventory_aed",
                "other_current_assets_aed", "total_current_assets_aed",
                "total_assets_aed", "other_current_liabilities_aed",
                "total_current_liabilities_aed", "total_liabilities_aed",
                # Ratios
                "current_ratio", "leverage_ratio",
                # The MRA's own risk grade for the obligor (the CL rating the
                # LA's Profile table reports per borrower / co-borrower). Only
                # where the MRA print states it - never derived from financials.
                "mra_rating", "borrower_name")},
            # Multi-year trend off the SAME spread document. The flat fields above are
            # latest-column scalars for compatibility; this array feeds one LA row per
            # period when no audited financials are in the pack (common MRA-only case).
            "financial_highlights": {"type": "array", "items": {"type": "object",
                "properties": {"period": {}, "revenues_aed": {}, "ebitda_aed": {},
                    "net_profit_aed": {}, "net_profit_margin_pct": {},
                    "total_assets_aed": {}, "current_ratio": {},
                    "leverage_ratio": {}}}},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    "id": {
        "type": "object",
        "properties": {
            "legal_entity_name": {},
            "trade_license_number": {},
            "license_expiry_date": {},
            "date_of_establishment": {},
            "authorized_signatories": {},
            # The pack usually holds MORE THAN ONE licence (one per borrowing
            # entity); capture each so the report can show both borrowers' data.
            "entities": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "trade_license_number": {}, "license_expiry_date": {},
                "date_of_establishment": {}, "registered_authority": {}}}},
            # The KYC half of an identity pack: the PEOPLE. Nationality, age and
            # visa sponsor are asked for by the LA's Ownership table and are on a
            # passport or Emirates ID, never on a trade licence, so they need
            # their own rows keyed by person rather than by entity.
            "individuals": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "role": {}, "nationality": {}, "date_of_birth": {},
                "age": {}, "id_type": {}, "id_number": {}, "visa_sponsor": {},
                "mobile": {}}}},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # The trade licence proper, as its own document rather than folded into the
    # identity pack. The LA asks it for things a passport cannot answer -
    # constitution, emirate, free zone, licensed activity, the partners and their
    # shareholding - and asks the KYC documents for the people. Keeping them
    # separate is what lets "Name of the FZ" be filled from a field that actually
    # means the free zone, instead of from a registered authority that is a
    # mainland DED as often as a free zone.
    "trade_licence": {
        "type": "object",
        "properties": {
            "entities": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "trade_license_number": {}, "license_issue_date": {},
                "license_expiry_date": {}, "date_of_establishment": {},
                "legal_form": {}, "emirate": {}, "free_zone_name": {},
                "registered_authority": {}, "address": {}, "po_box": {},
                "industry": {}, "sector": {}, "activity_detail": {}}}},
            # Partners as the licence itself lists them, with the shareholding and
            # signing authority the LA's Ownership table wants. Names only here -
            # nationality and age come from the KYC documents, joined on the name.
            "partners": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "entity_name": {}, "relationship_type": {}, "shareholding_pct": {},
                "is_signatory": {}, "nationality": {}}}},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # Facility structure - the Proposal / Exposure sections of the LA. The real
    # LA lists MULTIPLE facilities (LG, STL, credit card, ABF), each a row with
    # its own limits; a scalar limit silently collapses them, so `facilities`
    # and `borrowers` are arrays. Enhancement (from/to/delta) drives Proposal.
    "term_sheet": {
        "type": "object",
        "properties": {
            "borrowers": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "cif": {}}}},
            "parent_group": {},
            "type_of_proposal": {},
            "total_existing_limit_aed": {},
            "total_proposed_limit_aed": {},
            "enhancement_amount_aed": {},
            "enhancement_breakdown": {},
            "processing_fees_aed": {},
            "total_group_exposure_aed": {},
            "facilities": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "purpose": {}, "tenor": {}, "pricing": {}, "margin": {},
                "commission": {}, "existing_limit_aed": {}, "outstanding_aed": {},
                "proposed_limit_aed": {}, "revolving": {}, "committed": {}}}},
            "security": {},
            # The secured / clean split of the PROPOSED exposure, which the LA asks
            # for at F25 and G25. The prior year's equivalents come off last year's
            # LA (`la_prior.approved_security_aed`, `approved_clean_exposure_aed`);
            # this year's are stated only here, and neither can be arrived at from
            # the other or from the facility limits without computing it.
            "proposed_security_aed": {},
            "proposed_clean_exposure_aed": {},
            # The guarantors as the term sheet names them, one row each. `security`
            # above is the prose paragraph that mentions them; the LA's guarantor
            # block wants them as rows with an address, and a paragraph cannot be
            # split into rows without inventing the boundaries. The address is on
            # the guarantor's own licence or Emirates ID, so it is optional here and
            # is joined from the licence when the term sheet does not print it.
            "guarantors": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "guarantor_type": {}, "address": {},
                "guarantee_amount_aed": {}, "cif": {}}}},
            "covenants": {},
            # Conditions Precedent / Subsequent and their compliance status - the
            # LA's Conditions, Covenants and Internal Triggers section. Each row
            # is a condition plus whether it is complied / not complied / pending.
            "conditions_precedent": {"type": "array", "items": {"type": "object",
                "properties": {"condition": {}, "status": {}}}},
            "conditions_subsequent": {"type": "array", "items": {"type": "object",
                "properties": {"condition": {}, "status": {}}}},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
        "required": ["facilities"],
    },
    # The bank's own Structure Sheet - the internal workbook the RM fills to state
    # the facility structure and security being put up for THIS request. It was
    # being classified and routed for extraction with no schema and no prompt, so
    # nine of them per pack reached the model under the generic "extract all
    # financially material data" and came back under key names nothing downstream
    # could address.
    #
    # Key names deliberately match `term_sheet` wherever the fact is the same
    # fact: the offer letter and the structure sheet describe one structure, the LA
    # binds both through one column map, and a second vocabulary for the same
    # figures is how a table fills from one source and silently not the other.
    "structure": {
        "type": "object",
        "properties": {
            **{n: {} for n in ("customer_name", "cif", "laf_no", "structure_date",
                               "total_existing_limit_aed", "total_proposed_limit_aed",
                               "processing_fees_aed", "fee_debit_account",
                               # The SECURITY block's TOTAL row prints two totals:
                               # Value and FSV. The LA's Proposed Security is the
                               # FSV total (proposed_security_aed); the Value total
                               # is kept beside it so the two are never confused
                               # again (UAT 26 Oct, Pradeep 8).
                               "proposed_security_aed", "security_total_value_aed",
                               "proposed_clean_exposure_aed")},
            # One row per numbered limit, INCLUDING the inner sub-limits: the sheet
            # numbers them 1, 1a, 1b, 1c and marks each Outer or Inner, and an inner
            # sub-limit is a facility the customer can draw. `usage` is what keeps
            # them apart - the outer limit is not the sum of its inners and the
            # LA's own total row is a formula, so the distinction has to travel
            # rather than be flattened away here.
            "facilities": {"type": "array", "items": {"type": "object", "properties": {
                "limit_no": {}, "usage": {}, "name": {}, "purpose": {},
                "existing_limit_aed": {}, "proposed_limit_aed": {},
                "tenor": {}, "tenor_unit": {}, "pricing": {},
                "below_standard_grid": {}, "cash_margin_pct": {}, "commission": {},
                "conditions": {}}}},
            # The security block, one row per item, with the tangible / intangible
            # marker the LA's security percentage turns on. Values stay as printed:
            # this block mixes figures with words ("Pari Passu", "All Monies") and a
            # cell that says All Monies is not a zero.
            "security_items": {"type": "array", "items": {"type": "object",
                "properties": {"security_type": {}, "tangible_or_intangible": {},
                    "value_aed": {}, "fsv_aed": {}, "limits_covered": {},
                    "already_held": {}, "conditions": {}}}},
            # Named guarantors, lifted out of the security lines that create the
            # guarantee ("Continuing Personal Guarantee of Mr <name>"). The LA wants
            # them as rows, and a paragraph cannot be split into rows downstream
            # without inventing the boundaries.
            "guarantors": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "guarantor_type": {}, "guarantee_amount_aed": {}}}},
            "general_conditions": {"type": "array", "items": {}},
            # The Special Covenants / Conditions blocks, each line marked Internal or
            # External - the LA's Existing Covenants section reads them from here
            # only (bank, 17 Nov), and a bare list cannot say which block a line was in.
            "covenants": {"type": "array", "items": {"type": "object", "properties": {
                "covenant": {}, "internal_or_external": {}}}},
            # CROPS processing fees, per product type. The LA's block has a fixed
            # ladder of product types (TWC, CREL, FIGP) and the row a limit lands on
            # is what labels it, so the product type has to come off the document
            # rather than be inferred from the facility mix.
            "crops_limits": {"type": "array", "items": {"type": "object", "properties": {
                "product_type": {}, "limit_aed": {}, "processing_fee_aed": {}}}},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # RAKBANK's OWN customer exposure print-out - the report the RM pulls from the
    # bank's systems, listing our accounts, our limits and our outstandings for this
    # CIF plus the indirect exposure through related CIFs.
    #
    # It exists as its own docType because the pack's copy was being classified
    # `rb5`: both are called exposure reports, both are print-outs rather than
    # letters, and `rb5` had no schema at all, so the whole document was read under
    # the generic prompt and came back unaddressable. It is not an RB5 - an RB5 is
    # the Central Bank's aggregated return across banks, whereas this states only
    # what RAKBANK itself holds, which is the opposite side of the same question.
    #
    # This is the paper behind the cells the template sources from `bank_system`.
    # Those cells are declared unfillable from documents because the figure lives in
    # iBPS / Finacle; when the print-out of exactly that system is sitting in the
    # pack, calling them "fetch from bank systems" tells a reviewer to go and look
    # up a number they already attached.
    "bank_exposure": {
        "type": "object",
        "properties": {
            **{n: {} for n in (
                "customer_name", "cif", "report_date", "segment", "branch",
                # The RM named on the print-out. The template asks for this by the
                # same words (LA!L4 "Relationship Manager").
                "relationship_manager",
                # The bank's own grade as this print-out states it, e.g.
                # "R6 - BUSINESS - SCORE 20-34". Kept because the print-out states
                # it verbatim; it does not displace the Credit Lens rating, which
                # is the template's named source for the grade cell.
                "credit_grade",
                # Conduct wording the print-out itself carries - Regular,
                # Irregular, and so on. Never inferred from a balance.
                "current_position",
                "group_name", "group_code",
                # BBG Customer Monitoring Report facts the LA asks for by name:
                # the CIF Opened Date (the "Banking Relation since" cell), the
                # bank's recorded industry and sector (the LA reports these, not
                # the TL/MOA's wording), and the past-dues statement.
                "cif_opened_date", "industry", "sector", "past_dues",
                # The CMR's Limit Details header - the facility snapshot's current
                # position at RAKBANK. Checked against the analysts' own LAs on three
                # real packs: Parent limit = LA!A25 and Limit Expiry Date = LA!D25 in
                # all three; LA Sanction limit Amount often prints 0.00, so it is
                # kept but never read as the approved limit.
                "la_reference_no", "limit_expiry_date", "parent_limit_aed",
                "la_sanction_limit_aed", "tangible_security_aed",
                "intangible_security_aed",
                # The Limit Details line "limit Utilization: 2,626,719.81 Utilization %:
                # 52.53" - the outstanding against the parent limit, which the
                # Facility Snapshot's Total O/s reads where no total is printed.
                "limit_utilization_aed", "limit_utilization_pct",
                # Totals ONLY where the print-out prints them as single figures.
                "total_limit_aed", "total_outstanding_aed",
                "total_direct_exposure_aed", "total_indirect_exposure_aed")},
            # One row per account or facility the print-out lists at RAKBANK. Signs
            # are carried as printed: an overdraft outstanding prints negative on
            # this report and flipping it is an alteration, not a reading.
            "accounts": {"type": "array", "items": {"type": "object", "properties": {
                "account_number": {}, "account_type": {}, "facility_type": {},
                "currency": {}, "limit_aed": {}, "outstanding_aed": {},
                "balance_aed": {}, "expiry_date": {}, "status": {},
                # The CMR limit-details split the LA's Group Exposure table
                # reads: tangible = security, intangible = clean. Only where
                # the print-out states them per line - never derived here.
                "tangible_aed": {}, "intangible_aed": {},
                # The CIF of the section the line is printed under: the report's own
                # customer under Direct Exposure, the related CIF under "InDirect
                # Exposure Through Related Party CIF : <n>" (UAT 19 Nov, LA-9007889-c3:
                # a signatory's personal cards, printed under his indirect section on
                # both companies' reports, were counted as the companies' own).
                "holder_cif": {}}}},
            # Indirect exposure through related CIFs. The print-out states the CIF
            # against each name, which is what the Group section's Related CIFs cell
            # asks for and what a name alone cannot be joined on.
            "related_parties": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "cif": {}, "relationship": {}, "limit_aed": {},
                "outstanding_aed": {}}}},
            # The shareholding section of the BBG Customer Monitoring Report,
            # one row per holder. `auth_signatory` is true ONLY where the row is
            # marked AUTH SIGNATORY - this is what the LA's Ownership table
            # Signatory column reads (a new MOA, when attached, overrides it).
            "shareholders": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "share_pct": {}, "auth_signatory": {}}}},
            # Past-due reference lines from the BBG Customer Monitoring Report -
            # the SOURCE for the LA's Past Dues Detail table (R233). One object
            # per past-due reference LINE as the CMR prints it; `instances_count`
            # is the count of distinct reference numbers for that facility type
            # (a reading-level count, same footing as cbrb's
            # number_of_other_banks), never a sum of amounts.
            "direct_debit_returns": {"type": "array", "items": {"type": "object", "properties": {
                "instrument_type": {}, "reference_no": {}, "return_date": {},
                "amount_aed": {}, "clearance_date": {}}}},
            "past_due_instances": {"type": "array", "items": {"type": "object", "properties": {
                "facility_type": {}, "instances_count": {}, "reference_no": {},
                "amount_aed": {}, "due_on": {}, "settled_on": {},
                "ageing": {}, "party": {}}}},
            # table (R304) and Utilization Summary (R311). Comes from two RAKNet
            # prints that classify here: the RM's Average Balance / Utilization
            # workbook (one block per product with 12M/6M/peak/current ratios
            # already computed against the limit) and the Turnover Report (one
            # print per product listing the period's transactions with CIF,
            # customer and beneficiary names plus a printed period total).
            # Ratios are reported ONLY where the source states them - never
            # computed here from the transactions.
            "utilization": {"type": "array", "items": {"type": "object", "properties": {
                "product": {}, "account_number": {}, "beneficiary": {},
                "limit_aed": {}, "avg_utilization_12m_pct": {},
                "avg_utilization_6m_pct": {}, "peak_utilization_pct": {},
                "current_utilization_pct": {}, "period_from": {}, "period_to": {},
                "total_turnover_aed": {}, "transaction_count": {},
                "remarks": {}}}},
            # The "Facilities Consolidated" block of the RM utilisation workbook,
            # where it prints one all-facilities ratio set. Fills the Utilization
            # Summary row for the borrowing entity.
            **{n: {} for n in (
                "consolidated_avg_utilization_12m_pct",
                "consolidated_avg_utilization_6m_pct",
                "consolidated_peak_utilization_pct",
                "consolidated_current_utilization_pct")},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # Internal risk rating - the Credit Lens Rating section.
    # `group_credit_rating` is the GROUP's grade, which the LA asks for in its own
    # cell (C73) next to the group name and code. It is a different figure from the
    # obligor's own rating and must not be filled from it: a single-entity obligor
    # inside a rated group can carry a better grade than the group, and asserting
    # the obligor's grade as the group's is exactly the error the Group section
    # exists to prevent. Reported only when the rating output states it.
    "rating": _fields("rating_model", "current_rating", "proposed_rating",
                      "override", "rating_for_approval", "ifrs9_stage",
                      "ifrs9_provision_aed", "group_credit_rating"),
    # Central bank risk bureau / other-bank borrowings - the CBRB section.
    # Two axes, because the LA asks one report for two different things. `entities`
    # is ONE ROW PER PARTY, aggregated across all that party's banks, which is the
    # External Borrowings table. `facilities` is ONE ROW PER FACILITY AT A NAMED
    # BANK, which is the Related Party Exposure table. The party name rides on
    # every facility row rather than sitting in a scalar: a pack can hold one CBRB
    # report per party, each is extracted as its own part, and a scalar is
    # first-wins across parts - it would attribute every party's facilities to
    # whichever report happened to be read first.
    # The seven original scalars stay required. They are group totals the report
    # path already consumes, and they are what an older-shape extraction returns.
    "cbrb": {
        "type": "object",
        "properties": {
            # An ENC (FIRCO / OFAC) print filed in the CBRB pack: its printed status,
            # which the LA's RB5 remarks report per party (UAT Nov, LA-9007889).
            "ofac_status_description": {}, "ofac_match_details": {},
            "entities": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "relationship": {}, "funded_limit_aed": {},
                "funded_outstanding_aed": {}, "non_funded_limit_aed": {},
                "non_funded_outstanding_aed": {}, "classification": {},
                "number_of_banks": {},
                # The name the bureau holds a party under, when its licence number
                # finds it under another (UAT 7 Nov, Lily: a former name).
                "bureau_name": {},
                # The RB5 checklist grid's three answers for the row, as printed (YES /
                # NO): the LA's RB5 remarks are read from them (UAT 26 Nov, LA-9341946).
                "blacklist_match": {}, "firco_match": {}, "rb5_exp_found": {}}}},
            # Each Commercial Credit System search the print shows: what was searched
            # (a name or a licence number) and what it found. The read cannot know a
            # licence number is the borrower's; the page matches it to the licence.
            "searches": {"type": "array", "items": {"type": "object", "properties": {
                "search_by": {}, "term": {}, "results": {"type": "array", "items": {
                    "type": "object", "properties": {"name": {}, "status": {}}}}}}},
            "facilities": {"type": "array", "items": {"type": "object", "properties": {
                "entity_name": {}, "bank_name": {}, "facility_type": {},
                "amount_aed": {}, "tenor": {}, "security_value_aed": {},
                "emi_aed": {}, "serviced_from": {}, "outstanding_aed": {},
                "clean_exposure_aed": {}}}},
            **{n: {} for n in (
                "banks", "funded_limits_aed", "non_funded_limits_aed",
                "total_limits_aed", "total_outstanding_aed",
                "cbrb_classification", "security_details",
                # Whose report this is and when it was pulled - a per-party CBRB
                # certificate that shows "no borrowings found" still names its
                # subject, and the coverage table keys off that name.
                "subject_name", "report_date", "no_record_found",
                # The Group and Clean Exposure Summary asks for this outright, and
                # it is a count of OTHER banks - ours is not one of them.
                "number_of_other_banks")},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
        "required": ["banks", "funded_limits_aed", "non_funded_limits_aed",
                     "total_limits_aed", "total_outstanding_aed",
                     "cbrb_classification", "security_details"],
    },
    # Guarantor / owner net worth - the Obligor Profile section.
    "networth": _fields("guarantor_name", "estimated_net_worth_aed",
                        "total_assets_aed", "total_liabilities_aed",
                        "statement_date"),
    # Audited financials + business writeup - Financial & Business Analysis.
    "financials": {
        "type": "object",
        "properties": {
            **{n: {} for n in (
                "auditor_name",
                # The opinion itself, not just who signed it. A qualified opinion
                # is a risk flag the LA's credit comments must address, and the
                # template asks for it outright at B151.
                "audit_opinion",
                # Total equity off the balance sheet, which the LA asks for at
                # B150 next to the corporate-tax block. Not the same figure as
                # tangible net worth: TNW is equity less intangibles, so reading
                # one off the other would be a computation, not an extraction.
                "total_equity_aed",
                "balance_sheet_date", "date_of_establishment",
                "revenues_aed", "revenue_growth_pct", "ebitda_aed", "ebitda_margin_pct",
                "net_profit_aed",
                "net_profit_margin_pct", "total_assets_aed", "tangible_net_worth_aed",
                "total_bank_borrowings_aed", "short_term_debt_aed", "long_term_debt_aed",
                "cash_and_bank_aed", "current_ratio", "leverage_ratio",
                "business_history", "number_of_employees", "number_of_branches",
                "geographic_presence", "business_model", "market_position",
                "competitors", "ubos_promoters",
                "cost_of_sales_aed", "asset_conversion_cycle_days",
                "funded_wc_requirement_aed", "existing_limits_other_banks_aed",
                "funding_gap_aed", "owners_contribution_aed",
                # Cash flow & coverage and debt composition - the cash-flow and
                # debt sections. Verbatim figures only; the gate still sees them.
                "net_cash_from_operations_aed", "interest_coverage_ratio",
                "debt_service_coverage_ratio",
                "debt_to_ebitda", "secured_debt_aed", "unsecured_debt_aed")},
            "top_suppliers": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "product": {}, "pct_of_purchases": {}}}},
            "top_customers": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "product": {}, "pct_of_revenue": {}}}},
            # Multi-year trend - the Financial Highlights table. One object per
            # reporting period (audited FYE columns plus the latest interim), so
            # the report can show the trend instead of a single-period snapshot.
            "financial_highlights": {"type": "array", "items": {"type": "object",
                "properties": {"period": {}, "audited": {}, "revenues_aed": {},
                    "ebitda_aed": {}, "net_profit_aed": {},
                    # Per period, because the LA's Financial Highlights table asks
                    # for the margin on every row and derives the after-tax margin
                    # from it by its own formula. The document-level scalar of the
                    # same name is the latest period only; putting it on every row
                    # would state the current margin as last year's too.
                    "net_profit_margin_pct": {},
                    "total_assets_aed": {},
                    "tangible_net_worth_aed": {}, "current_ratio": {},
                    "leverage_ratio": {}, "interest_coverage_ratio": {},
                    "debt_service_coverage_ratio": {}}}},
            # Receivables ageing buckets - the Assets & Net Worth / ageing table.
            "receivables_ageing": {"type": "array", "items": {"type": "object",
                "properties": {"bucket": {}, "amount_aed": {}}}},
            # The ageing table's total row, only when the document PRINTS one. It
            # needs its own field because the buckets are an array with nowhere to
            # put it, and without it the total is either blank or computed - and
            # computed is not merely ungrounded, it is wrong: on both real cases the
            # buckets summed to one unit less than the total the document printed,
            # once in whole dirhams and once in fils. Rounding in the source
            # spreadsheet, and not ours to silently correct.
            "receivables_ageing_total_aed": {},
            "shareholders": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "nationality": {}, "shareholding_pct": {},
                "since_date": {}, "position": {}}}},
            "related_parties": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "activity": {}, "cbrb_limit_aed": {}, "cbrb_status": {}}}},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # RM credit memo / business writeup - the SOURCE of the LA's qualitative
    # sections (business, relationship, management, meeting, transaction
    # rationale, repayment source) AND of the RM's own recommendation and risk
    # narrative. These are prose, not figures, so nothing here trips the
    # grounding gate; any figure a passage contains is still cited to this doc.
    "credit_memo": {
        "type": "object",
        "properties": {
            **{n: {} for n in (
                "relationship_background", "business_analysis", "business_location",
                "repayment_source", "transaction_rationale", "management_assessment",
                "recommendation_narrative")},
            "risk_drivers": {"type": "array", "items": {"type": "object", "properties": {
                "risk": {}, "mitigant": {}}}},
            "management_team": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "role": {}, "background": {}}}},
            "discussion_points": {"type": "array", "items": {}},
            "meeting_date": {},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # Compliance / due-diligence screening pack - the SOURCE for the LA's
    # Dedupe/Screening section. Every field is a TEXT status, not a money
    # figure, so nothing here trips the grounding gate. aecb_score and
    # cbrb_classification are the DEDUPE artifacts of those checks (distinct
    # from the AECB bureau report and CBRB borrowings report), so the Dedupe
    # section fills from this one document instead of leaving them blank.
    "screening": {
        "type": "object",
        "properties": {
            **{n: {} for n in (
                "firco_status", "sanctions_status", "world_check_status",
                # The dedupe / system-checks result as its own field. The LA gives
                # dedupe and ALOC two separate cells (C228, C229) because they are
                # two separate screens with two separate outcomes, and folding both
                # into one status made one of them unfillable.
                "dedupe_status",
                "blacklist_status", "emcr_status", "aloc_status", "probe_status",
                "google_web_check", "adverse_media_status", "legal_cases_status",
                "rb5_checks_status", "aecb_score", "cbrb_classification",
                "screening_date", "screened_by", "overall_screening_result")},
            # The per-party check grid the RB5 / dedupe checklists print - one row
            # per screened party, one field per bank system, status VERBATIM. This
            # is what fills the workbook's own System checklist sheet; the scalars
            # above summarise the borrower and fill the LA sheet's screening block.
            "parties": {"type": "array", "items": {"type": "object",
                "properties": {
                    "name": {}, "party_type": {},
                    "bbg_monitoring": {}, "turnover_report": {},
                    "outstanding_report": {}, "finacle_crm": {}, "aecb": {},
                    "rb5_exp": {}, "blacklist": {}, "blacklist_reason": {},
                    "negation_reason": {}, "raknet_reject": {},
                    "rfl_case_history": {}, "rls_collection": {}, "aloc": {},
                    "uid_clearance": {}, "firco": {}, "sas_aml": {},
                    "google_check": {}}}},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # A facility offer letter / sanction letter issued by ANOTHER bank, and the
    # document the LA's two Other Bank Borrowing tables actually name as their
    # source. A pack routinely carries SEVERAL - one per bank - and each is
    # extracted as its own part, so the bank name rides on EVERY ROW rather than
    # sitting in a scalar: a scalar is first-wins across parts, which would
    # silently attribute every other bank's limits to whichever letter was read
    # first. The two arrays mirror the LA's own split - revolving working-capital
    # lines in table A, amortising loans in table B - because each table asks for
    # columns the other does not have.
    "other_bank_fol": {
        "type": "object",
        "properties": {
            "facilities": {"type": "array", "items": {"type": "object",
                "properties": {
                    "bank_name": {}, "facility_type": {}, "limit_aed": {},
                    "security_value_aed": {}, "security_description": {},
                    "interest_rate": {}, "tenor": {}}}},
            "term_loans": {"type": "array", "items": {"type": "object",
                "properties": {
                    "bank_name": {}, "loan_type": {}, "sanctioned_amount_aed": {},
                    "emi_aed": {}, "security_value_aed": {},
                    "emis_serviced_of_tenor": {}, "clean_exposure_aed": {},
                    "outstanding_aed": {}}}},
            # ONE row per letter for the LA's Other Bank Facilities table, which is
            # per bank ("Aggregate Limits"), not per sub-facility: sub-limits inside
            # one outer limit are interchangeable lines, and listing each as its own
            # row stated the same 6M three times with the same security on each.
            # An array (one element per letter) so several banks' letters merge.
            "bank_summaries": {"type": "array", "items": {"type": "object",
                "properties": {
                    "bank_name": {}, "overall_limit_aed": {}, "facility_types": {},
                    "security_value_aed": {}, "security_pct": {},
                    "security_description": {}, "main_pricing": {}}}},
            **{n: {} for n in ("borrower_name", "letter_date", "validity_date")},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # Bank / operating-account statement analysis - the SOURCE for the LA's
    # Cashflow (turnover-based) assessment, which is the primary underwriting
    # route for TWC deals under AED 5M. TWC packs carry 6- and 12-month bank
    # statements plus a Perfios / SAS statement-analysis output; both summarise
    # the operating account into monthly credits (turnover), debits, returned
    # cheques and closing balances. `monthly_activity` is an array so the
    # Cashflow tab can prefill one row per month and compute AMT / eligible
    # turnover / implied DSCR. All figures are verbatim, so grounding-safe.
    # The LA's Banking Conduct tables are ONE ROW PER BANK, not per month, and it
    # asks for the same eleven columns twice - once over 12 months and once over
    # 6. `monthly_activity` cannot fill either: it is the wrong axis. So
    # `conduct_by_bank` carries the per-bank row the LA wants and states the
    # window length it covers on every row, which is what lets the 12M and 6M
    # tables take their own rows from one array instead of guessing.
    "bank_statement": {
        "type": "object",
        "properties": {
            "monthly_activity": {"type": "array", "items": {"type": "object",
                "properties": {"month": {}, "total_credits_aed": {},
                    "total_debits_aed": {}, "returned_cheques": {},
                    "closing_balance_aed": {}}}},
            "conduct_by_bank": {"type": "array", "items": {"type": "object",
                "properties": {
                    "bank_name": {}, "months_covered": {},
                    "period_from": {}, "period_to": {},
                    "joint_account": {}, "account_holders": {},
                    "credit_turnover_aed": {}, "average_balance_aed": {},
                    "inward_returns_count": {}, "inward_returns_amount_aed": {},
                    "inward_returns_represented_count": {},
                    "inward_returns_represented_amount_aed": {},
                    "outward_returns_count": {}, "outward_returns_amount_aed": {},
                    "outward_returns_represented_count": {},
                    "outward_returns_represented_amount_aed": {}}}},
            # UAT 27 Oct (Lalitha 11): a customer banking 100% with RAKBANK has no
            # 6-month SAS; the analyst reads the last six months of each account off
            # the 12-month SAS's M-O-M sheet. monthly_activity above is one total per
            # month, so it cannot give a per-account figure. These rows carry the
            # M-O-M sheet verbatim and the 6-month row is composed from them on save
            # (_fill_conduct_6m_from_mom), never by the model.
            "monthly_by_account": {"type": "array", "items": {"type": "object",
                "properties": {"account": {}, "month": {}, "credit_turnover_aed": {},
                    "average_balance_aed": {}, "inward_returns_count": {},
                    "inward_returns_amount_aed": {}, "outward_returns_count": {},
                    "outward_returns_amount_aed": {}}}},
            # One row per returned instrument, which is the cheque-level detail
            # the LA's Inward Return Detail table asks for. Separate from the
            # per-bank counts above: those are totals, these are the instruments.
            "inward_return_detail": {"type": "array", "items": {"type": "object",
                "properties": {
                    "instrument_type": {}, "return_date": {}, "cheque_number": {},
                    "amount_aed": {}, "reason": {}, "clearance_date": {},
                    "eod_available_balance_aed": {}}}},
            # Standing EMI debits visible in the statement. The LA reads these to
            # confirm which other-bank term loans are actually being serviced and
            # from when, so the beneficiary bank has to travel with the date.
            "emi_debits": {"type": "array", "items": {"type": "object",
                "properties": {"beneficiary": {}, "serviced_from": {},
                    "monthly_amount_aed": {}}}},
            **{n: {} for n in (
                "account_holder", "banks", "number_of_months", "period_from",
                "period_to", "average_monthly_credits_aed",
                "average_monthly_debits_aed", "average_closing_balance_aed",
                "total_returned_cheques", "total_credits_aed",
                # Facility Snapshot's operating-account line, and the two
                # account-conduct questions the LA asks outright: whether salary
                # payments are visible as WPS and whether recurring debits run.
                "od_limit_aed", "average_utilization_aed",
                "average_cash_margin_aed", "wps_sighted", "wps_exchange_name",
                "recurring_debits_present", "recurring_debits_details", "fcu_indicators")},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # Last year's approved LA, read for FIGURES. The template names `la_prior` as
    # the source of every prior-year column in the new LA - the PY limits, the PY
    # clean portions, the approved security and expiry, and the covenants the
    # customer is already signed up to - and no other document in the pack states
    # any of them. A renewal's "reference report" is usually this same PDF, which
    # the pipeline also reads as a layout donor; the two readings are kept apart
    # because a layout is a list of section titles and this is a set of amounts.
    #
    # Every per-row identifier (entity name, bank name) rides on its own row and
    # never sits in a scalar: a long LA is chunked, each chunk is extracted as its
    # own part, and the UI merges parts by concatenating arrays but keeping the
    # FIRST scalar. A bank name in a scalar would label every other bank's prior
    # figures with whichever bank appeared in the chunk that was read first.
    "la_prior": {
        "type": "object",
        "properties": {
            **{n: {} for n in (
                "la_reference_no", "approved_security_aed",
                "approved_clean_exposure_aed", "current_expiry_date",
                "pricing_current", "expat_risk", "overseas_risk", "name_lending",
                # Carry-over facts the bank's annotated template reads off the
                # prior LA on a renewal (8 Oct working session): the facility's
                # Islamic/Conventional nature, the group identity, the
                # borrowing-relationship start, and the customer-described
                # activity with its effective date.
                "islamic_or_conventional", "group_name", "group_code",
                "borrowing_relation_since", "banking_relation_since",
                "po_box", "activity_in_detail",
                "effective_lob_since",
                # The document's OWN Approved / Current snapshot columns, kept apart
                # from the Proposed figures above. On last year's LA they are the
                # year before and unused; when the only LA in the pack is THIS
                # cycle's, they are last cycle's approval as printed (UAT 27 Oct,
                # Mustufa 1: B25:C25 had no other source).
                "snapshot_approved_security_aed", "snapshot_approved_clean_exposure_aed",
                "snapshot_current_expiry_date", "snapshot_pricing_current",
                # The Total row of the prior LA's own two Banking Conduct blocks
                # (CTO and Avg Balance, 12 and 06 months): the new LA shows them
                # as "PY figures" under this year's tables (UAT 29 Oct, Brightway 5).
                "conduct_12m_cto_aed", "conduct_12m_avg_balance_aed",
                "conduct_6m_cto_aed", "conduct_6m_avg_balance_aed")},
            # The new LA's External Borrowings table carries last year's CBRB as a
            # single free-text cell per party - the template's own example is
            # "FL :6,052 / FO :5,968 / Banks :3 / Normal". That is the PRIOR LA's
            # own CBRB figures for the party, not the prior LA's "CBRB as per PY
            # LA" column, which is the year before (UAT 26 Oct, Pradeep 17). So
            # the row's figures are read as printed and _fix_la_prior_cbrb joins
            # them on save; `summary` is kept only for a row printed as one text.
            # The entity name lines it up against this year's row for that party.
            "cbrb_prior": {"type": "array", "items": {"type": "object", "properties": {
                "entity_name": {}, "funded_limit": {}, "funded_outstanding": {},
                "non_funded_limit": {}, "non_funded_outstanding": {},
                "number_of_banks": {}, "classification": {}, "summary": {}}}},
            # The prior LA's Related Party Details rows: the shareholder /
            # signatory names and % cells verbatim, the fallback for this
            # year's table when a related entity's licence is not in the pack
            # (bank, 22 Oct: "TL / MOA / PY LA / Manual").
            "related_party_details": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "shareholders": {}, "shareholding_pct": {}}}},
            # One object per party row of the prior LA's Profile block (borrower and
            # each co-borrower), with that party's Industry-block row: the co-borrower
            # rows of this year's LA carry over from THEIR row, not the borrower's
            # (UAT 27 Oct, Nuwan 3g/3h).
            "party_profiles": {"type": "array", "items": {"type": "object", "properties": {
                "name": {}, "cif": {}, "role": {}, "constitution": {},
                "banking_relation_since": {}, "borrowing_relation_since": {},
                "industry": {}, "sector": {}, "activity_in_detail": {},
                "effective_lob_since": {}}}},
            "other_bank_facilities": {"type": "array", "items": {"type": "object",
                "properties": {"bank_name": {}, "total_aed": {}, "clean_aed": {}}}},
            "other_bank_term_loans": {"type": "array", "items": {"type": "object",
                "properties": {"bank_name": {}, "amount_aed": {}, "clean_aed": {}}}},
            # The covenants and conditions the prior LA imposed. Whether each is
            # still met is an analyst judgement against this year's conduct data,
            # so it is a manual cell in the template and is not asked for here.
            # `section` is the heading the condition sits under, so only the
            # PROPOSED LIMIT special covenants carry forward (UAT 26 Oct, Pradeep 19).
            # A PY LA's filled-in 35% routing covenant was left out of its four
            # (UAT 29 Oct, Brightway 7a) - most likely read as the prompt's placeholder
            # example ("To route minimum ______"), so the prompt now tells them apart.
            "covenants": {"type": "array", "items": {"type": "object", "properties": {
                "covenant": {}, "internal_or_external": {}, "section": {}}}},
            # The prior LA's Keyman details rows: the bank's own designation of
            # who is key to the business, carried forward (UAT 27 Oct, Lalitha 21,
            # Mustufa 12). No other document in a pack names the keyman.
            "keyman": {"type": "array", "items": {"type": "object", "properties": {
                "cif": {}, "name": {}, "nationality": {}, "dob": {}}}},
            # The prior LA's own Financial Highlights ladder: the new LA's first
            # two year rows are copied from here (meeting decision, 20 Oct) -
            # last year's approved figures, not re-derived from this year's pack.
            "financial_highlights": {"type": "array", "items": {"type": "object",
                "properties": {"period": {}, "revenues_aed": {},
                                "net_profit_margin_pct": {}}}},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # The LA's Other Quantitative Info block, section by section. These five
    # document types were already being classified and routed for extraction, but
    # had no schema and no prompt - so they fell through to the generic "extract
    # all financially material data" with an empty schema, which returns real data
    # under whatever key names the model happened to choose. Nothing downstream
    # could address it, so every one of these cells read as an extractor gap on a
    # pack that actually contained the document.
    "vat_returns": {
        "type": "object",
        "properties": {
            # One object per filed return. The LA shows four rolling quarters and
            # the row a quarter lands on is what labels it, so the ORDER of this
            # array carries meaning - see the comment on the `vat` table map.
            # Sales are the bank's definition - boxes 1a-1g + 4 + 5 - and the model
            # reads each box as printed; _fix_vat_sales adds them up in code on
            # save, so `sales_aed` is never a figure the model computed.
            "quarters": {"type": "array", "items": {"type": "object", "properties": {
                "period": {},
                "standard_rated_lines": {"type": "array", "items": {"type": "object",
                    "properties": {"box": {}, "emirate": {}, "amount_aed": {}}}},
                "zero_rated_supplies_aed": {}, "exempt_supplies_aed": {},
                "total_outputs_aed": {},
                "sales_aed": {}, "standard_rated_sales_aed": {},
                "payable_tax_aed": {}, "paid_on": {}}}},
            "trn": {},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    "corporate_tax": {
        "type": "object",
        "properties": {
            **{n: {} for n in ("tax_period", "trn", "sales_aed", "net_profit_aed",
                               "ebitda_aed", "taxable_income_aed", "tax_paid_aed",
                               "equity_aed", "audit_opinion")},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # The bank's own system export workbook (LA_SYS / SYS BASE): the OD limit /
    # utilization / usable-balance / cash-margin grid the LA's Facility Snapshot
    # row reads, plus per-product utilization rows. These figures exist in NO
    # customer document - they are RAKBANK system positions - so without this
    # type the whole block renders 'Not available' while the file sits in the
    # pack (observed: LA_SYS_BASE.xlsx classified `additional` at 0.55 and was
    # never extracted).
    "system_snapshot": {
        "type": "object",
        "properties": {
            **{n: {} for n in ("as_of_date", "od_limit_aed", "avg_utilization_aed",
                               "avg_usable_balance_aed", "avg_credit_balance_aed",
                               "avg_cash_margin_aed", "total_usable_balance_aed",
                               "total_outstanding_aed", "limit_utilization_pct",
                               "current_position")},
            "facility_utilization": {"type": "array", "items": {"type": "object", "properties": {
                "product": {}, "limit_aed": {}, "outstanding_aed": {},
                "utilization_pct": {}}}},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    "receivables_ageing": {
        "type": "object",
        "properties": {
            # The LA's table is three buckets, all inside 90 days, plus the
            # schedule's own total. `bucket_over_90_aed` is not mapped to a cell:
            # the template handles anything older in a narrative the analyst
            # writes, and that analyst needs the figure in front of them rather
            # than having to re-read the schedule.
            # The customer's OWN ageing buckets, in the schedule's order and with
            # its own labels (bank, 23 Oct: "ageing days has to follow the format
            # the customer gives"). The LA's Ageing row prints these labels as
            # they are; nothing is regrouped into fixed 30-day bands.
            "buckets": {"type": "array", "items": {"type": "object", "properties": {
                "label": {}, "amount_aed": {}}}},
            "total_label": {},
            # How the schedule is laid out and how far the figures had to be
            # worked out: the page says so beside the cells it fills.
            # layout: columns | rows | invoice_list | none
            "layout": {}, "total_computed": {}, "currency": {}, "amount_note": {},
            # An invoice list's own lines (date and amount still due): the page ages
            # them against as_at_date itself (UAT 10 Nov, Pradeep 23).
            "invoices": {"type": "array", "items": {"type": "object", "properties": {
                "date": {}, "due_date": {}, "age_days": {}, "amount_aed": {}}}},
            # A table or sheet for ANOTHER entity in the same file (a workbook with one
            # sheet for the borrower and one for the co-borrower, UAT 28 Nov): its own
            # schedule, never added into the borrower's buckets. The page counts each
            # one as a schedule of its own.
            "other_schedules": {"type": "array", "items": {"type": "object", "properties": {
                "entity": {}, "as_at_date": {}, "currency": {}, "total_label": {}, "total_aed": {},
                "buckets": {"type": "array", "items": {"type": "object", "properties": {
                    "label": {}, "amount_aed": {}}}}}}},
            # Kept so a case extracted before 23 Oct still reads its old figures.
            **{n: {} for n in ("as_at_date", "current_receivables_aed",
                               "bucket_0_30_aed", "bucket_31_60_aed",
                               "bucket_61_90_aed", "bucket_over_90_aed",
                               "total_aed")},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    "stock_statement": {
        "type": "object",
        "properties": {
            **{n: {} for n in ("as_at_date", "average_stock_value_aed",
                               "closing_stock_value_aed", "insurance_details")},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    "buyer_supplier": {
        "type": "object",
        "properties": {
            # The country travels on every counterparty rather than in a scalar:
            # the LA prints each name with its country appended, and the split
            # between local and export business is what the CAM's country-risk
            # lines are argued from.
            "top_customers": {"type": "array", "items": {"type": "object",
                "properties": {"name": {}, "country": {}, "share_pct": {}}}},
            "top_suppliers": {"type": "array", "items": {"type": "object",
                "properties": {"name": {}, "country": {}, "share_pct": {}}}},
            "export_countries": {"type": "array", "items": {"type": "string"}},
            "import_countries": {"type": "array", "items": {"type": "string"}},
            **{n: {} for n in ("local_sales_pct", "exports_pct",
                               "local_purchase_pct", "imports_pct")},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # Order book / work-in-hand for a contractor or project business. This is the
    # order-book pack the SME segment sends as a bundle of spreadsheets - running
    # projects with their percentage completion, completed projects for the year,
    # and the tenders under bidding or negotiation. Nothing else in the pack
    # states forward revenue: the audited financials are historical and the
    # spread is a snapshot, so the analyst argues projected turnover and repayment
    # capacity from THIS document. Each project travels as its own row - a
    # per-project value and its own completion percentage - so the reviewer can
    # see the concentration rather than one blended total, and totals are returned
    # only where the schedule prints them (never summed here) so a schedule whose
    # rows disagree with its own total surfaces the disagreement.
    "order_book": {
        "type": "object",
        "properties": {
            "as_at_date": {},
            "running_projects": {"type": "array", "items": {"type": "object",
                "properties": {"name": {}, "client": {}, "contract_value_aed": {},
                               "percent_complete": {}, "value_completed_aed": {},
                               "balance_to_execute_aed": {}, "expected_completion": {}}}},
            "completed_projects": {"type": "array", "items": {"type": "object",
                "properties": {"name": {}, "client": {}, "contract_value_aed": {},
                               "completion_date": {}}}},
            "pipeline_projects": {"type": "array", "items": {"type": "object",
                "properties": {"name": {}, "client": {}, "estimated_value_aed": {},
                               "stage": {}}}},
            **{n: {} for n in ("total_order_book_aed", "total_work_in_hand_aed",
                               "total_balance_to_execute_aed",
                               "total_completed_aed", "total_pipeline_aed")},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # Approval emails and internal correspondence - the .msg trail that carries
    # the credit committee's sign-off ("Ok for submission to credit", "LM
    # Approval") and the conditions attached to it. Nothing else in the pack
    # records WHO approved WHAT and on what terms; the LA's approvals/conditions
    # sections are argued from exactly this. One object per message so a thread
    # keeps its order and each decision keeps its own author and date; figures are
    # copied verbatim (an email that names "AED 16.5 Mio" stays "AED 16.5 Mio")
    # so the value enters the tool output and stays grounding-safe.
    "correspondence": {
        "type": "object",
        "properties": {
            "subject": {},
            "messages": {"type": "array", "items": {"type": "object",
                "properties": {"date": {}, "sender": {}, "recipients": {},
                               "decision": {}, "summary": {}}}},
            "approvals": {"type": "array", "items": {"type": "object",
                "properties": {"approver": {}, "role": {}, "decision": {},
                               "date": {}, "conditions": {}}}},
            "conditions": {"type": "array", "items": {"type": "string"}},
            "parties_mentioned": {"type": "array", "items": {"type": "string"}},
            "amounts_mentioned": {"type": "array", "items": {"type": "string"}},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
    # The RM's site visit report. Broad because the document is broad - one form
    # carries the visit, the ownership and succession questions, the counterparty
    # trade terms, the MOL and PG evidence checks, the cross-sell asks, the
    # geopolitical impact lines and the customer's own grievances. Nothing else
    # in an SME pack states any of it, and the workshop feedback is explicit that
    # for SME the counterparty split and trade terms have no standardised
    # document at all: the Call Report IS the source.
    #
    # Yes/No answers are returned as the words the form prints, not as booleans,
    # because the issued form's dropdowns include "Choose an item." for an
    # unanswered question - and an unanswered compliance question is a different
    # finding from a No. An unanswered one comes back null.
    "call_report": {
        "type": "object",
        "properties": {
            **{n: {} for n in (
                # Visit header.
                "purpose_of_visit", "visit_date", "place_of_visit",
                "bank_representatives", "company_rep_and_designation",
                "change_in_location", "change_in_ownership_or_signatory",
                "change_in_product_line", "po_box", "nearest_landmark",
                "emirate", "visit_address", "location_pin",
                "shareholding_change_anticipated",
                # Narrative.
                "business_model", "account_strategy", "comfort_factors",
                # Renewal supplement body.
                "one_offs_last_6_months", "stock_noted_aed",
                "stock_return_rejection", "increase_in_bank_borrowings",
                "mol_status", "mol_non_private_comment",
                "pg_networth_statement_provided", "emcr_attached",
                # Cross-sell and conditions.
                "abf_required", "forex_required", "rak_insurance_required",
                "other_cross_sell", "ddr_pending_over_60_days",
                "crops_terms_changed", "crops_terms_change_comment",
                # Geopolitical impact, one line each as the form prints them.
                "impact_russia_ukraine", "impact_israel_palestine",
                "impact_red_sea", "impact_us_tariffs",
                "impact_current_geopolitical",
                "rm_name",
                # Field visit detail (in full on the NTB form).
                "person_met", "person_met_designation", "operation_seen",
                "avp_name", "vp_name", "head_sme_name", "other_locations",
                "office_setup_description", "total_employees",
                "employees_seen_at_visit", "mol_list_provided",
                "salaries_paid_on_time", "salary_payment_date",
                "salary_payment_mode", "average_stock_aed",
                "average_stock_days_to_sales", "obsolescence_risk",
                "stock_insurance_availed", "stock_insurance_details",
                "legal_case", "vat_returns_attached",
                "vat_returns_not_attached_reason",
                "corporate_tax_certificate_attached",
                "first_corporate_tax_due_date",
                "corporate_tax_not_attached_comment",
                # Ownership, sponsor, succession (NTB-weighted).
                "owners_background", "local_sponsor_reputation",
                "negative_feedback_from_expat_partner",
                "illegal_activity_involvement", "succession_risk",
                "successor_name", "successor_designation",
                # Receivables commentary - the only receivables view on a pack
                # with no ageing schedule.
                "receivables_comment",
                # The market split. Same field names the buyer_supplier
                # declaration uses, so a case with both documents resolves
                # through one mapping instead of two.
                "local_sales_pct", "exports_pct", "local_purchase_pct",
                "imports_pct")},
            # The LA's Projected Sales row (UAT 23 Nov: projected sales filled on 9 of 85
            # saved cases - no reader took it from the call report).
            "projected_sales_aed": {"type": "number",
                "description": "The projected / expected / estimated sales or turnover the RM "
                               "or customer states for the current or next financial year, "
                               "in AED as printed (convert 'Mn' / 'M' / 'K' to the full "
                               "number). Null when the report states none - never derived "
                               "from past figures."},
            "projected_sales_period": {"type": "string",
                "description": "The year that projection is for, as printed (e.g. 'FY 2026', "
                               "'2027'). Empty when not stated."},
            "export_countries": {"type": "array", "items": {"type": "string"}},
            "import_countries": {"type": "array", "items": {"type": "string"}},
            # The form prints four blocks of five - export sales, local sales,
            # international suppliers, local suppliers. They are returned as one
            # array with the side and locality on each row, because a blank block
            # and a missing block are indistinguishable once flattened, and the
            # LA needs the top five of each side regardless of which block a name
            # was typed into. side and locality ride on every row for the same
            # reason every other per-entity identifier does: a long form is
            # chunked, and the UI merges chunks by concatenating arrays while
            # keeping the first scalar.
            "counterparties": {"type": "array", "items": {"type": "object",
                "properties": {"name": {}, "country": {}, "side": {},
                               "locality": {}, "share_pct": {},
                               "terms_of_trade": {}, "relationship_since": {},
                               "products": {},
                               # Per row, not per document: a concentration
                               # remark is about ONE counterparty's share, and a
                               # single document-level remark repeated against
                               # ten names would read as ten findings.
                               "concentration_remark": {}}}},
            # Market feedback, NTB only.
            "referees": {"type": "array", "items": {"type": "object",
                "properties": {"name": {}, "relationship": {}, "opinion": {},
                               "is_rakbank_customer": {}, "cif": {},
                               "negative_reference": {}, "remarks": {}}}},
            # Paired line for line - a grievance with no action point is the
            # finding Customer Fulfilment needs to see, so they travel together.
            "grievances": {"type": "array", "items": {"type": "object",
                "properties": {"grievance": {}, "action_point": {}}}},
            "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"},
            "_scale_note": {"type": "string"},   # see _AED_UNITS
        },
    },
}

# All monetary fields are normalised to ABSOLUTE AED. A bank spread is nearly
# always presented in thousands; a set of audited statements nearly always is not.
# So the multiplier is a fact the DOCUMENT states, and applying it when the
# document does not state it is not a normalisation, it is a thousand-fold error
# in the figure a reviewer reads first.
#
# It happened, and the previous wording is why. It said "if the document states
# amounts are in thousands or millions, multiply accordingly (e.g. 146,881 under an
# 'AED 000' heading -> 146881000)". The condition was right and the example
# undermined it: 146,881 is this demo customer's own total assets, and it appears in
# the pack twice - as 146,881 in the spread, which IS headed AED 000, and as
# 122,659,577 in the audited statements, which are in absolute dirhams. Reading one
# worked example built from the customer's own figures, the extractor multiplied the
# audited statements too, and returned revenues of 850,153,871,000 for a travel group
# whose turnover the same pack states as 850,153,871. Every figure the LA took from
# `financials` was out by 1000x, and the Financial Highlights table showed it.
#
# So: state the scale test as a test, make the no-heading case explicit and give it
# its own example, and require the scale that was actually read to come back as a
# field. `_scale_note` is what turns this from a hope into something checkable - a
# reviewer can see that the extractor believed the page said "AED 000", and a figure
# whose scale was invented is visible instead of merely wrong.
_AED_UNITS = (" Return every AED amount as an absolute number in dirhams. Whether to "
              "multiply is a question about the PAGE, not about the size of the "
              "number: look for a stated scale - a column heading, a note, or a title "
              "such as \"AED '000\", \"in thousands\", \"AED mn\", \"amounts in "
              "millions\". If the page states one, apply it (146,881 under an "
              "\"AED 000\" heading -> 146881000). If the page does NOT state one, the "
              "figures are already in dirhams and you must return them EXACTLY as "
              "printed (850,153,871 with no scale heading -> 850153871, never "
              "850153871000). Audited financial statements are usually in absolute "
              "dirhams; a bank spread is usually in thousands - but decide from the "
              "page in front of you, not from the document type. Return "
              "`_scale_note` as the scale you read and where you read it (e.g. "
              "\"AED 000, column heading on the balance sheet\" or \"no scale stated, "
              "figures taken as absolute AED\"). Do not add currency symbols or "
              "separators.")

# Disambiguation for the two figures most often mis-extracted: `net_profit` is
# the bottom-line profit/loss FOR THE YEAR (profit after tax / profit for the
# period), NOT cash profit (net profit + depreciation), NOT EBITDA, NOT gross
# profit. `leverage_ratio` is the balance-sheet gearing = total liabilities
# divided by net worth (the audited group figure is typically well below 1x,
# e.g. ~0.6x), NOT total-debt/EBITDA. When several periods are shown, use the
# most recent AUDITED financial-year-end (FYE) group-consolidated column.
_FIN_DISAMBIG = (
    " `net_profit_aed` is the bottom-line profit for the year (profit after "
    "tax) - do NOT return cash profit, EBITDA or gross profit. `leverage_ratio` "
    "is total liabilities / net worth (usually under 1x for this obligor) - do "
    "NOT return total-debt/EBITDA. Prefer the most recent AUDITED FYE, "
    "group-consolidated column.")

# The response contract every figure extraction is held to. Hoisted out of
# extract_unit because a document can now be read for figures on more than one
# path - a reference report is read twice, once as a layout and once as last
# year's approved LA - and a locator rule that differs between the two would
# make one set of citations checkable and the other not.
_EVIDENCE_TAIL = (" Respond as a JSON object with the schema's field names "
                  "(use numbers for amounts, no currency symbols; use null for "
                  "anything not on these pages), PLUS an `_evidence` object that "
                  "maps each field you filled with a non-null value to a SHORT "
                  "source LOCATOR (<=80 chars) naming the section/table/row "
                  "label where the value appears (e.g. 'Statement of Profit or "
                  "Loss > Net profit for the year'). The locator is a LABEL "
                  "only - do NOT put the numeric amount or any currency figure "
                  "in it. Omit fields you set to null from `_evidence`. "
                  "ALSO return a `_quotes` object mapping each filled field to "
                  "the EXACT text fragment (<=140 chars, verbatim, including "
                  "the figure as printed) from the document that states the "
                  "value - copy it letter-for-letter so a reviewer can find it "
                  "with Ctrl+F; and a `_conf` object mapping each filled field "
                  "to 'high' (stated verbatim and clearly legible), 'medium' "
                  "(read from a degraded scan, ambiguous label, or required "
                  "interpreting the layout) or 'low' (barely legible or "
                  "inferred from context - a reviewer MUST check it). "
                  "Copy "
                  "every proper NAME (company, person, bank) letter-for-letter "
                  "exactly as printed in the document - never normalise, "
                  "re-spell or phonetically adjust a name.")

# Everything the LA prints is in English (UAT 16 and 27 Nov: a related party's Nature of
# Activity came through in Arabic where its licence prints the activity only in Arabic;
# "all outputs to be in English", including related-party business descriptions). Every
# read is asked for English, and a text value that still comes back in Arabic script
# alone is translated by `_english_values` before it is stored. Names are left to the
# NAME SCRIPT RULE and the page's own folding of an Arabic-only name into its Latin twin:
# a transliterated name would not match the Latin spelling printed elsewhere.
_ENGLISH_ONLY = (" LANGUAGE: every descriptive text value you return (an activity, a "
                 "business description, an industry or sector, a legal form, a purpose, "
                 "a remark) is in ENGLISH. Where the document prints it in English as well "
                 "as Arabic, return the English wording as printed; where it prints it ONLY "
                 "in Arabic, translate it into plain English. A proper name (company, "
                 "person, place) inside such text is transliterated into Latin script, not "
                 "translated. Name fields follow the name rules above, `name_ar` holds the "
                 "Arabic, and `_quotes` stay verbatim as printed.")
_EVIDENCE_TAIL += _ENGLISH_ONLY

_AR_CHARS = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN_CHARS = re.compile(r"[A-Za-z]")
# Fields that are not translated: names (matched across documents by spelling), the
# Arabic name's own field, addresses and anything the read keeps about itself.
_NO_TRANSLATE = re.compile(r"(^_|_ar$|_arabic$|(^|_)names?$|signator|address|po_box)", re.I)


def _arabic_only_values(data, path=()):
    """(path, text) for every string in a read that is written in Arabic script alone:
    Arabic letters and no Latin letter. Pure, so it is testable without a model."""
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(k, str) and _NO_TRANSLATE.search(k):
                continue
            yield from _arabic_only_values(v, path + (k,))
    elif isinstance(data, list):
        for i, v in enumerate(data):
            yield from _arabic_only_values(v, path + (i,))
    elif isinstance(data, str) and _AR_CHARS.search(data) and not _LATIN_CHARS.search(data):
        yield path, data


def _set_path(data, path, value):
    for k in path[:-1]:
        data = data[k]
    data[path[-1]] = value


async def _english_values(ctx, data):
    """Translate the Arabic-only text values of one read into English, in place, keeping
    each original under `_arabic` (field path -> as printed) so a reviewer can see what
    the document said. One small model call, and only when there is something to
    translate; a value the model leaves in Arabic or blank is kept as read."""
    if not isinstance(data, dict):
        return data
    items = list(_arabic_only_values(data))[:80]
    if not items:
        return data
    res = await ctx.llm.respond(
        route="intent",
        system=("Translate each Arabic text value from a UAE trade licence, MOA or other bank "
                "document into plain English, as a bank analyst would write it in a loan "
                "application (e.g. a licensed activity 'Lighting Equipment Trading - "
                "Wholesale'). Keep proper names of companies, people and places transliterated "
                "into Latin script, not translated. Do not add, explain or summarise. Respond "
                'as JSON {"values": [{"id": <id>, "english": "<text>"}]}, one per id given.'),
        input={"values": [{"id": i, "field": str(pth[-1]), "text": t} for i, (pth, t) in enumerate(items)]},
        schema={"type": "object", "properties": {"values": {"type": "array", "items": {
            "type": "object", "properties": {"id": {"type": "integer"}, "english": {"type": "string"}},
            "required": ["id", "english"]}}}, "required": ["values"]},
    )
    got = {}
    for r in ((res.json or {}).get("values") or []):
        if isinstance(r, dict) and isinstance(r.get("id"), int):
            got[r["id"]] = str(r.get("english") or "").strip()
    kept = dict(data.get("_arabic") or {})
    for i, (pth, t) in enumerate(items):
        en = got.get(i) or ""
        if not en or _AR_CHARS.search(en):
            continue
        _set_path(data, pth, en)
        kept[".".join(str(x) for x in pth)] = t
    if kept:
        data["_arabic"] = kept
    return data


EXTRACTION_PROMPTS = {
    "aecb": "Extract from this AECB credit bureau report pack. Return `parties` as an array "
            "with ONE OBJECT PER party reported (the borrower, every co-borrower, and every "
            "personal or corporate guarantor - there is usually more than one), each with its "
            "name, role (borrower / co-borrower / guarantor), credit score, total outstanding "
            "liabilities (AED), monthly obligations (AED), number of active facilities, any "
            "defaults or bounced cheques, worst delinquency bucket, and the report date. If a "
            "party has no active facilities and therefore no score, return null for the score "
            "rather than dropping the party. Also return the top-level credit_score, total "
            "outstanding liabilities, monthly obligations, active facilities, defaults, "
            "bounced cheques and worst delinquency bucket for the PRIMARY borrower. "
            "For each party, where the report prints them: `bounced_cheque_details` states each "
            "returned cheque's date, amount and reason, and `court_case_details` each case's "
            "number, type, amount and status, as printed, in one line; null where none. "
            "ADVERSE INDICATORS / RED FLAGS: return `adverse_indicators` as an array with ONE "
            "OBJECT PER flag found anywhere in the report, each with `type` (one of: Default, "
            "Write-off, Arrangement, Irregular status, Suspended account, Settlement, Deceased, "
            "Left Country, NDDSF, NLS, Restructured facility, Court case), the `party` it "
            "relates to, the `provider` (bank/FI) if named, a short `details` text quoted from "
            "the report, the `status`, and any associated `amount_aed`. Also set each party's "
            "`adverse_indicators` to the list of flag types found for THAT party. Return an "
            "empty array if the report shows none - never invent a flag the report does not "
            "state. OTHER-BANK EXPOSURE: return `providers` as an array with ONE OBJECT PER "
            "credit provider (bank / finance company) listed in the bureau report, each with "
            "the `provider` name, the `party`, the `contract_type` (e.g. Open, Overdraft, Loan, "
            "Credit Card, Auto, Mortgage), `total_approved_limit_aed`, `total_outstanding_aed`, "
            "`emi_amount_aed` (the monthly instalment where applicable), `total_installments` "
            "and `remaining_installments` outstanding, the contract's `overdue_amount_aed` "
            "(the overdue / past-due amount printed on that contract's row; null where the "
            "row prints none), and the account `status`. Read each "
            "amount from the SAME ROW as its provider; never sum or average across providers. "
            "PER-PARTY TOTALS: where the report prints its OWN summary of a party's "
            "borrowings, also set that party's `funded_limit_aed`, `funded_outstanding_aed`, "
            "`non_funded_limit_aed`, `non_funded_outstanding_aed`, `number_of_banks` (the "
            "count of credit providers the report itself states) and `classification` (the "
            "report's own standing / classification wording). Leave any of these null unless "
            "the report states that figure as a single printed number - do NOT add the "
            "provider rows together to arrive at one, and do not put a funded figure in a "
            "non-funded field when the report gives only one combined total. "
            "LIMIT IS NOT OUTSTANDING: `funded_limit_aed` may only carry a figure the "
            "report prints AS a limit or approved amount. An AECB summary usually prints "
            "only exposure (outstanding); in that case leave `funded_limit_aed` null - "
            "NEVER copy the outstanding figure into the limit field. The same applies to "
            "`non_funded_limit_aed`. "
            "BUREAU VOCABULARY: an AECB BureauOne report prints these summary labels, and "
            "they ARE the printed figures the fields above ask for - 'Total Exposure' is "
            "the party's funded_outstanding_aed, 'Total Exposure Non Funded' is its "
            "non_funded_outstanding_aed, 'Total No Of Reporting Data Provider' is its "
            "number_of_banks, 'Total Outstanding Balance' is its "
            "total_outstanding_liabilities_aed, 'Total Monthly Instalments Amount' is its "
            "monthly_obligations_aed, and 'Worst Status L24M' (or 'Worst Payment Delay "
            "Last 24 Months') is its worst_delinquency_bucket. AECB reports print no "
            "classification - leave it null. LAYOUT WARNING: the report's text is often "
            "OUT OF READING ORDER - a Summary table's header row ('No. Of Records ... "
            "Total Exposure ... Number of Enquiries Last 90 Days') and its value row "
            "('49 7 3,769,764 ...') can sit lines apart; pair values to labels by their "
            "POSITION in the row, and only fill a field when the pairing is unambiguous. "
            "OVERDUE: set each party's `overdue_amount_aed` to the overdue (past-due) amount "
            "the report prints for that party (e.g. 'Total Overdue Amount' / 'Overdue "
            "Amount' on its summary); null where the report prints none - never infer it "
            "from a delinquency bucket and never add contract rows together. "
            "TELECOM / UTILITY: telecom and utility accounts (e.g. Etisalat, du, DEWA, "
            "SEWA) are NOT credit providers - do not list them in `providers`. Set each "
            "party's `telecom_outstanding_aed` to the outstanding the report prints for that "
            "party's telecom / utility accounts: the report's own telecom total, or the one "
            "account's outstanding where the party has a single such account. Null where the "
            "report shows none, or where it lists several and prints no total - never sum them."
            + _AED_UNITS,
    "spread": "Extract from this financial spread (Balance-Sheet Spreading tab or similar). "
              "Return from INCOME STATEMENT: annual revenue, cost of sales, gross profit, "
              "operating expenses, depreciation, EBITDA, EBIT, finance cost, PBT (profit before tax), "
              "tax, and net profit (all in AED). Return from BALANCE SHEET: cash, trade receivables, "
              "inventory, other current assets, total current assets, total assets, other current "
              "liabilities, total current liabilities, and total liabilities (all in AED). Return "
              "RATIOS: current ratio (current assets / current liabilities) and leverage ratio "
              "(total liabilities / total assets). Use the most recent reporting period column "
              "for the top-level scalar fields. ALSO return `financial_highlights` as an array "
              "with one object per reporting period/column, oldest first, each with: period "
              "label exactly as shown, revenues_aed, ebitda_aed, net_profit_aed, "
              "net_profit_margin_pct (if shown), total_assets_aed, current_ratio and "
              "leverage_ratio. CRITICAL: every period/column visible in the spread's "
              "highlights grid must become its own object - never collapse multiple "
              "years into one latest-year row. If the spread shows FYE'23/FYE'24/FYE'25, "
              "return three objects with those exact period labels. "
              "For all values, if a row exists but is blank/empty, return null for that field. "
              "Also return `borrower_name` (the entity this spread/MRA was prepared for, as "
              "printed) and `mra_rating` - the risk rating / CL rating the MRA sheet itself "
              "states for this obligor (e.g. '5+', '6-'), ONLY where printed; never derive a "
              "grade from the ratios. "
              "Do not compute or estimate values - only return what is explicitly shown in the "
              "spreadsheet." + _AED_UNITS,
    "id": "Extract from this identity/constitutional/trade-licence document pack. Return "
          "`entities` as an array with ONE OBJECT PER legal entity or trade licence in "
          "the pack (there is usually more than one), each with its name, trade licence "
          "number, licence expiry date, date of establishment/incorporation, and the "
          "registered authority (e.g. DMCC, SAIF Zone). Also return the top-level "
          "legal_entity_name, trade_license_number, license_expiry_date, "
          "date_of_establishment and authorized_signatories for the primary entity. "
          "Read licence/registration numbers and dates carefully - do not return null if "
          "a licence number or date appears anywhere in the document. "
          "Separately return `individuals` as an array with ONE OBJECT PER PERSON whose "
          "passport, Emirates ID, visa page or KYC form is in the pack, each with the "
          "person's full name as printed, their role or designation if stated (owner, "
          "partner, manager, signatory), nationality, date of birth, age in years if the "
          "document states one, the id_type (passport, Emirates ID, visa) and id_number, "
          "and the visa sponsor named on a residence visa or on the Emirates ID's "
          "employer / sponsor line (as `visa_sponsor`, verbatim); an Emirates ID printed as a "
          "GOLDEN CARD (a Golden Visa, self-sponsored, usually with an occupation such as "
          "Investor or Property Owner and no employer) gives `visa_sponsor` = 'Self (Golden "
          "Visa)'; plus a mobile / phone number "
          "if any KYC form or application sheet in the pack states one for the person. "
          "Give the same person once, "
          "merging what the passport and the Emirates ID each say about them. Return the "
          "name exactly as printed rather than shortening it, because it is what links a "
          "person across documents; NAME SCRIPT RULE: `name` is the LATIN-script "
          "(English) name only - a bilingual document prints the Arabic and English "
          "names side by side, so put the English one in `name` and the Arabic one "
          "in `name_ar`, never both in one string and never Arabic alone in `name` "
          "when an English rendering is printed anywhere on the document; "
          "person to their shareholding on the trade licence. Do not calculate an age from "
          "a date of birth - leave age null and return the date of birth instead.",
    "trade_licence": "Extract from this trade licence / commercial licence / MOA of the "
                     "BORROWING COMPANY. Return `entities` as an array with ONE OBJECT PER "
                     "licensed entity in the document, each with: name (the legal name as "
                     "licensed), trade_license_number, license_issue_date, "
                     "license_expiry_date, date_of_establishment (incorporation, which is "
                     "often earlier than the current licence's issue date - if the document "
                     "shows only one date, put it in license_issue_date and leave "
                     "date_of_establishment null), legal_form (the constitution as the "
                     "licence words it, e.g. Limited Liability Company, Sole "
                     "Establishment, Free Zone Establishment), emirate (the emirate the "
                     "licence is issued in), free_zone_name (the name of the free zone ONLY "
                     "if the entity is licensed in one - return null for a mainland licence "
                     "issued by a Department of Economic Development, because a mainland "
                     "authority is not a free zone), registered_authority (the issuing "
                     "authority verbatim), address (the licensed premises address as "
                     "printed), po_box, industry, sector, and activity_detail (the licensed "
                     "activities as listed, joined into one string if there are several). "
                     "Return `partners` as an array with ONE OBJECT PER partner, "
                     "shareholder or owner the licence names, each with: name exactly as "
                     "printed IN LATIN SCRIPT (a bilingual licence prints Arabic and "
                     "English - `name` is the English one, `name_ar` the Arabic), "
                     "printed, entity_name (the licensed entity WHOSE licence lists this "
                     "partner - repeat it on every partner object so each owner can be "
                     "tied back to their company when the pack holds several licences), "
                     "relationship_type (partner, owner, manager, service agent - "
                     "as the licence labels them), shareholding_pct as a number, "
                     "is_signatory true only where the document states signing authority, "
                     "and nationality only if the licence itself prints one. Do not infer a "
                     "shareholding that is not stated and do not split a total between "
                     "partners yourself. If this document is not a trade licence or MOA, "
                     "return empty arrays.",
    "term_sheet": "Extract from this facility term sheet. You MUST return `borrowers` as "
                  "the full list of borrowing entities, each with its name and CIF number "
                  "(there is usually more than one - capture EVERY co-borrower named). You "
                  "MUST return `facilities` as an array with ONE OBJECT PER distinct facility "
                  "line in the exposure/limits table - typically Letter/Letters of Guarantee, "
                  "Short Term Loan (STL), Corporate Credit Card, and Asset Backed Finance - "
                  "each with its name, purpose, tenor, pricing, margin, commission, existing "
                  "limit, outstanding, proposed limit, and whether revolving/committed. Never "
                  "collapse the facilities into a single total and never return facilities as "
                  "null; if a value is absent for one facility use null for that field only. "
                  "Read the limit that sits ON THE SAME ROW as each facility name - do not "
                  "carry a number down from the row above or up from the row below. Many "
                  "lines are sub-limits shown in parentheses (e.g. '(75,000)', '(50,000)', "
                  "'(40,000)'); treat a parenthesised amount as THAT facility's own "
                  "proposed limit and keep it attached to the facility named on its row, "
                  "even when several sub-limits are stacked under one parent facility. "
                  "A NEW facility (one being newly proposed) has NO existing limit - set its "
                  "existing limit to null, never copy its proposed limit into the existing "
                  "column. For the total existing/outstanding/proposed limits, return the "
                  "figures printed on the table's own TOTAL row verbatim; do not re-sum the "
                  "column yourself, and if your sum disagrees with the printed total, trust "
                  "and return the printed total. "
                  "Also return the parent "
                  "group, type of proposal, total existing limit, total proposed limit, the "
                  "enhancement amount and its breakdown, total group exposure, processing "
                  "fees, the security/collateral list, and the covenants. "
                  "Return `proposed_security_aed` and `proposed_clean_exposure_aed` ONLY "
                  "where the term sheet states the secured value and the clean/unsecured "
                  "portion of the proposed exposure outright - never subtract one from the "
                  "other or from the total limit to produce the missing one. "
                  "Return `guarantors` as an array with ONE OBJECT PER guarantor named "
                  "anywhere in the security or guarantee clauses, each with: name exactly as "
                  "printed, guarantor_type (personal or corporate), guarantee_amount_aed if "
                  "an amount is stated for that guarantor, address and cif only if printed. "
                  "One object per named person or company even where a single sentence lists "
                  "several, and null for any field the document does not state. Also return "
                  "`conditions_precedent` and `conditions_subsequent` as arrays with one "
                  "object per condition (the condition text and its status - complied / not "
                  "complied / pending), if the term sheet or LA lists them." + _AED_UNITS,
    "structure": "Extract from this Structure Sheet - the bank's internal statement of the "
                 "facility structure and security proposed for this request. Return "
                 "`customer_name`, `cif`, `laf_no` and `structure_date` from the header. "
                 "FACILITIES: return `facilities` as an array with ONE OBJECT PER NUMBERED "
                 "LIMIT in the structure table, in the order printed, INCLUDING the inner "
                 "sub-limits - a sheet numbering its rows 1, 1a, 1b, 1c has four objects, not "
                 "one. For each: `limit_no` exactly as printed ('1', '1a'), `usage` (Outer or "
                 "Inner as the sheet marks it), `name` (the nature of the facility, e.g. "
                 "'Letter of Credit (Sight) (Imports)'), `purpose`, `existing_limit_aed` (the "
                 "Facility [Existing] column), `proposed_limit_aed` (the Facility [Sought] "
                 "column), `tenor` and `tenor_unit` (150 and Day(s)), `pricing` (the interest "
                 "or profit rate wording verbatim), `below_standard_grid` (Yes/No), "
                 "`cash_margin_pct`, `commission` and any product-level or structure-level "
                 "`conditions` printed against that row. An outer limit is NOT the total of "
                 "its inner sub-limits - never add rows together and never move a figure from "
                 "one row to another. SECURITY: return `security_items` as an array with one "
                 "object per row of the SECURITY block, each with `security_type` (the "
                 "description as printed), `tangible_or_intangible` (the T / I marker), "
                 "`value_aed`, `fsv_aed`, `limits_covered`, `already_held` (the Held column) "
                 "and `conditions`. Where a value column reads 'Pari Passu', 'All Monies' or "
                 "'NA', return that text - it is not a zero. GUARANTORS: return `guarantors` "
                 "as an array with one object per named guarantor taken from the security "
                 "lines that create a guarantee ('Continuing Personal Guarantee of Mr X'), "
                 "each with `name` as printed, `guarantor_type` (personal or corporate) and "
                 "`guarantee_amount_aed` only if an amount is stated. TOTALS: return "
                 "`total_existing_limit_aed` and `total_proposed_limit_aed` ONLY where the "
                 "sheet prints that figure as a single number - do not arrive at one by "
                 "adding the rows up. The SECURITY block's TOTAL row prints two figures: "
                 "return the one under the FSV column as `proposed_security_aed` and the one "
                 "under the Value column as `security_total_value_aed`. Return "
                 "`proposed_clean_exposure_aed` ONLY where the sheet prints a figure labelled "
                 "clean exposure - an FSV total is never the clean exposure. FEES: return `processing_fees_aed` (the expected "
                 "processing fee including VAT, as printed), `fee_debit_account`, and "
                 "`crops_limits` as an array with one object per product type the sheet names "
                 "for CROPS (product_type as printed - TWC, CREL or FIGP - with its limit_aed "
                 "and processing_fee_aed). Leave `product_type` out entirely rather than "
                 "guessing which product a facility belongs to. Also return "
                 "`general_conditions` as an array of the general condition lines. COVENANTS: "
                 "return `covenants` as an array with one object per line printed under "
                 "'Special Covenants / Conditions [Internal]' and '[External]' (the "
                 "PROPOSED LIMIT blocks), each with `covenant` = the line verbatim, figures "
                 "filled in as printed, and `internal_or_external` = Internal or External by "
                 "the block it sits in. General conditions and dispensations sought are not "
                 "covenants." + _AED_UNITS,
    "bank_exposure": "Extract from this RAKBANK customer exposure print-out - OUR OWN "
                     "systems' record of what this customer holds with RAKBANK. Return the "
                     "header facts as printed: `customer_name`, `cif`, `report_date`, "
                     "`segment`, `branch`, `relationship_manager` (the RM named on the "
                     "print-out, full name as printed), `credit_grade` (the grade string in "
                     "full, e.g. 'R6 - BUSINESS - SCORE 20-34', not just the letter code) and "
                     "`current_position` (the conduct or account-status wording the print-out "
                     "itself uses, such as Regular or Irregular - leave null if it prints "
                     "none, never infer it from a balance). ACCOUNTS: one object in `accounts` "
                     "per account or facility line, with `account_number`, `account_type`, "
                     "`facility_type` as printed (e.g. 'SHORT TERM LOAN AGAINST INVOICE'), "
                     "`currency`, `limit_aed`, `outstanding_aed`, `balance_aed`, "
                     "`expiry_date` and `status`. LOAN AMOUNT IS NOT OUTSTANDING: in the "
                     "SME Loans / loan-schedule section the 'Loan Amount' (or 'Finance "
                     "Amount') column is the ORIGINAL disbursed amount - it goes in "
                     "`limit_aed`, NEVER in `outstanding_aed`. `outstanding_aed` may only "
                     "carry the figure the print-out's own 'Outstanding' (or 'O/S', "
                     "'Outstanding Balance', 'Principal Outstanding') column states for "
                     "that line; where no outstanding column is printed, leave "
                     "`outstanding_aed` null rather than copy the loan amount. "
                     "THE LIMIT DETAILS TABLE IS MANDATORY: the "
                     "BBG CMR prints a 'Limit Details' (or 'Facility / Limit') section with "
                     "one line per approved facility carrying the approved limit and its "
                     "tangible/intangible split - return EVERY line of that table as an "
                     "accounts row even when the same facility also appears as an account "
                     "line elsewhere; the approved-limit split is what the LA's Group "
                     "Exposure table reads, and a CMR returned without it is an incomplete "
                     "reading. Where the limit-details section splits a "
                     "line into tangible and intangible figures, also return `tangible_aed` "
                     "(the secured portion) and `intangible_aed` (the clean portion) exactly "
                     "as printed - note these often print in AED thousands; return them as "
                     "printed and let the scale note say so. Carry the SIGN exactly as printed - a debit "
                     "outstanding printed as -1,234,567.89 is returned negative; do not turn it "
                     "positive and do not net a limit against an outstanding. Give every "
                     "`accounts` row `holder_cif`: the CIF of the section it is printed under "
                     "- the report's own CIF for lines under Direct Exposure, and the related "
                     "CIF for lines (accounts AND cards) printed under an 'InDirect Exposure "
                     "Through Related Party CIF : <n>' heading, up to the next such heading. "
                     "RELATED PARTIES: one object in `related_parties` per related CIF the print-out "
                     "lists for indirect exposure, with `name`, `cif` (the CIF number as "
                     "printed, including leading zeros), `relationship`, `limit_aed` and "
                     "`outstanding_aed`. The CIF is the point of these rows - omit a row "
                     "rather than return a name with a guessed CIF. TOTALS: return "
                     "`total_limit_aed`, `total_outstanding_aed`, "
                     "`total_direct_exposure_aed` and `total_indirect_exposure_aed` ONLY where "
                     "the print-out states that figure as a single printed number; never add "
                     "the account rows together to produce one. `group_name` and `group_code` "
                     "likewise only if the print-out names a group. BBG CUSTOMER MONITORING "
                     "REPORT: where this print-out is (or includes) the BBG Customer "
                     "Monitoring Report, also return `cif_opened_date` (the CIF Opened Date "
                     "as printed - this is the customer's banking-relation-since date), "
                     "`industry` and `sector` as the report records them, `past_dues` (the "
                     "report's own past-dues statement or flag, verbatim), the LIMIT "
                     "DETAILS header exactly as printed - `la_reference_no` (LA Reference "
                     "No), `limit_expiry_date` (Limit Expiry Date), `parent_limit_aed` "
                     "(Parent limit), `la_sanction_limit_aed` (LA Sanction limit Amount, "
                     "even when it prints 0.00), `tangible_security_aed` (Tangible Security "
                     "Amount), `intangible_security_aed` (Intangible Security Amount), "
                     "`limit_utilization_aed` (the 'limit Utilization' amount) and "
                     "`limit_utilization_pct` (the 'Utilization %' figure, as a number: 52.53); "
                     "these print in absolute AED with decimals, never in thousands - and `shareholders` "
                     "as one object per row of the shareholding section with `name`, "
                     "`share_pct` and `auth_signatory` true ONLY where the row is marked "
                     "AUTH SIGNATORY - never inferred from a role or title. "
                     "UTILISATION: where this print-out is (or includes) a RAKNet "
                     "Turnover Report or the RM's Average Balance / Utilization "
                     "workbook, return `utilization` as one object PER PRODUCT or "
                     "facility block (STL, STLI, BG, OD and so on) with `product` (the "
                     "product code or name as the block is headed), `account_number`, "
                     "`limit_aed` (the limit the block states for that product), and the "
                     "utilisation ratios ONLY where the source itself states them: "
                     "`avg_utilization_12m_pct`, `avg_utilization_6m_pct`, "
                     "`peak_utilization_pct`, `current_utilization_pct` - each as a "
                     "PERCENTAGE NUMBER (23.87 for 23.87%; a workbook cell showing "
                     "0.2387 against a limit is 23.87). NEVER compute a ratio from the "
                     "transaction lines yourself - a Turnover Report that prints only "
                     "transactions gets nulls for the ratios. For a Turnover Report "
                     "block also return `period_from` and `period_to` (the report's "
                     "stated window), `total_turnover_aed` and `transaction_count` ONLY "
                     "as the report's own printed totals, and `beneficiary` as the "
                     "distinct beneficiary names in the listing, up to five, "
                     "comma-separated. Where the workbook prints a Facilities "
                     "Consolidated block covering all products together, return its "
                     "ratios in `consolidated_avg_utilization_12m_pct`, "
                     "`consolidated_avg_utilization_6m_pct`, "
                     "`consolidated_peak_utilization_pct` and "
                     "`consolidated_current_utilization_pct` (same percentage-number "
                     "convention), never by averaging the per-product blocks. "
                     "DIRECT DEBIT RETURNS: where the CMR prints returned direct debits, return "
                     "`direct_debit_returns`, one object per line, with `instrument_type` "
                     "('Direct Debit Return'), `reference_no`, `return_date`, `amount_aed` and "
                     "`clearance_date` as printed; an empty array where none is printed. "
                     "PAST DUES: where the CMR prints past-due reference lines, return "
                     "`past_due_instances` as one object PER REFERENCE LINE with "
                     "`facility_type` (identified from the CMR reference number's "
                     "product), `reference_no`, `amount_aed` (that line's amount as "
                     "printed, never a total), `due_on`, `settled_on`, `ageing` "
                     "(verbatim) and `party` (the entity the line belongs to, for "
                     "related-party past dues). Set `instances_count` on each line to "
                     "the count of distinct reference numbers you see for that "
                     "facility type. A report that states no past dues gets an empty "
                     "array and `past_dues` carrying the report's own wording."
                     + _AED_UNITS,
    "rating": "Extract from this internal credit rating report: rating model used, current "
              "rating, proposed rating (the rating recommended per the model), any override, "
              "the rating recommended for approval, "
              "the IFRS 9 stage (e.g. Stage 1/2/3), and the IFRS 9 provision amount. If the "
              "proposed rating equals the current rating, still return it rather than null. "
              "Return `group_credit_rating` ONLY where the report prints a rating for the "
              "GROUP or parent as a separate grade from this obligor's own - if the report "
              "rates one entity, leave it null rather than repeating the obligor's grade, "
              "because the two are different figures and the LA has a separate cell for each."
              + _AED_UNITS,
    "cbrb": "If this is an ENC / FIRCO / OFAC screening print, also return "
                 "`ofac_status_description` exactly as printed (e.g. 'No Hit'). Where the "
                 "print shows a match or alert, `ofac_match_details` states the list and the "
                 "matched name as printed, in one line; null when there is none. "
                 "Extract from this CBRB / bank-borrowings report: FIRST, always return "
            "`subject_name` - the person or entity this report was pulled FOR, as the report "
            "itself prints it (the 'Name in English' / borrower name on its own sheet, the "
            "enquiry line or the certificate body), never the party this file was labelled "
            "with when the print names someone else - and `report_date`, the date "
            "the report was generated. These two fields must be filled even when the report "
            "shows NO borrowings at all: a certificate stating no records/no borrowings "
            "found is itself the result - set `no_record_found` to true and state the "
            "subject and date. Then extract: the banks listed, total funded "
            "limits, total non-funded limits, total limits, total outstanding, the CBRB risk "
            "classification, and security details. Return `number_of_other_banks` as the "
            "count of banks OTHER THAN RAKBANK that the report shows facilities with. "
            "Return `entities` as an array with ONE OBJECT PER PARTY the report covers - the "
            "borrower, each co-borrower, each related entity and each individual partner - "
            "each with that party's name, its `relationship` to the borrower as the report or "
            "the pack words it (borrower, co-borrower, related entity, partner, sole "
            "proprietor), and that party's OWN totals across all of its banks: funded limit, "
            "funded outstanding, non-funded limit, non-funded outstanding, classification, "
            "and the number of banks it borrows from. Put the borrower FIRST. Give every "
            "party its own object even where the report also prints a combined total, and "
            "never put a group total on one party's row. A screenshot deck shows one "
            "Commercial Credit System sheet per party searched: each sheet's CONSOLIDATED "
            "FACILITIES belong to the party its own 'Name in English' row names - an "
            "individual's sheet ('Individuals Borrowing for Business') is that person's own "
            "row - and an entity is never named after a product or facility type ('Personal "
            "Loan', 'Credit Card'). "
            "A party's totals across all of its banks are its CONSOLIDATED figures: where a "
            "party's sheet prints both a 'FACILITIES' block (its facilities at one bank) and "
            "a 'CONSOLIDATED FACILITIES' block (all banks / FI together), that party's funded "
            "limit, funded outstanding, non-funded limit and non-funded outstanding come from "
            "CONSOLIDATED FACILITIES, never from the single-bank block. "
            "The top-level totals (banks, funded / non-funded / total limits, total "
            "outstanding, cbrb_classification, security details, number_of_other_banks) are "
            "`subject_name`'s own: when one file holds several parties' sheets, take them "
            "from the subject's sheets only, never from another party's, and never pair one "
            "party's name with another party's figures. "
            "Return `facilities` as an array with ONE OBJECT PER FACILITY AT A NAMED BANK, "
            "each carrying `entity_name` - which party the facility belongs to, repeated on "
            "EVERY object - plus the bank name, facility type, amount, tenor, security value, "
            "EMI, the month servicing started, current outstanding, and clean exposure. "
            "Return `clean_exposure_aed` ONLY where the report states an unsecured or clean "
            "portion outright - do NOT subtract security from the amount to produce one, and "
            "do not compute any other figure the report does not print. "
            "For `classification` on each party and the overall `cbrb_classification`: the "
            "report states this as a status/classification column, a summary line, or a "
            "per-facility status - the words used are Normal, Regular, Watchlist, "
            "Substandard, Doubtful, Loss or Unclassified. Return the word the report itself "
            "prints; a report whose facility rows all read Regular/Normal states Normal, "
            "and only a report that prints NO status wording anywhere leaves these null. "
            "A multi-party print gives each party its OWN page (a borrower sheet, a "
            "'CONSOLIDATED FACILITIES (Non Customer)' page for an individual): the "
            "'Facility Classification' or 'Lowest F.Classification' printed on a party's "
            "own page is that party's `classification` - return it on that party's "
            "entities object, not only on the borrower's or the overall field. "
            "THE RB5 CHECKLIST FORM ('RB5 Checklist - COPS', a grid of Company Checks and "
            "Individual Checks with Blacklist Match / FIRCO / RB5 Exp Found columns): return "
            "ONE `entities` object for EVERY row that carries a name - each Trade License "
            "Name and each Local Partner / Signatory / Shareholder / Guarantor name - with "
            "`relationship` from the grid (a company row is borrower, co-borrower or related "
            "entity as the pack declares it; an individual row is partner). Where that row's "
            "'RB5 Exp Found' reads NO, the bureau holds no borrowings for the party: set its "
            "funded_limit_aed, funded_outstanding_aed, non_funded_limit_aed and "
            "non_funded_outstanding_aed to 0, classification to 'NA' and number_of_banks to 0 "
            "- these zeros are the stated result, not missing data. On every grid row also return "
            "its three answers exactly as printed (YES / NO): `blacklist_match` from the "
            "Blacklist Match column, `firco_match` from the FIRCO column and `rb5_exp_found` "
            "from the RB5 Exp Found column; null where the row leaves one blank. Where it reads YES, take "
            "the party's figures from the exposure print attached for it (or leave them null "
            "when none is attached) and name the banks. A FIRCO / sanctions screening print "
            "(ENC number, OFAC alert details) carries no borrowings data: return the subject "
            "name and date, `no_record_found` null, and no entities from it. "
            "A Commercial Credit System search run by LICENCE number (Lic.ID) answers for "
            "that licence's holder, whatever name the bureau has it under: a search on the "
            "borrower's trade licence number that finds an Active Customer under another "
            "name (a former or registered name) is the BORROWER's record, not a different "
            "entity. Then the borrower has a record: `no_record_found` false, the borrower's "
            "entity row named as the pack names the borrower with the bureau's name in "
            "`bureau_name`, and its figures from that customer's exposure page when one is "
            "attached, null when none is - never 0 or 'Nil' for a party the bureau lists as "
            "an active customer. "
            "Return `searches` as an array with one object per Commercial Credit System "
            "search screen: `search_by` = 'licence' when the screen searched a Lic.ID / "
            "Pass.No., 'name' when it searched a name; `term` = the searched value without "
            "asterisks; `results` = each borrower row the screen lists, with `name` and "
            "`status` (e.g. 'Active Customer', 'Deleted Non Customer'), or an empty array "
            "when the screen says no matching customers were found. "
            "Leave a field null "
            "where the report does not print it rather than carrying a figure across from "
            "another row." + _AED_UNITS,
    "networth": "Extract from this personal/corporate net worth statement: the guarantor or "
                "owner name, estimated net worth, total assets, total liabilities, and the "
                "statement date. ONE FILE MAY HOLD SEVERAL PEOPLE'S STATEMENTS (three "
                "partners' net worth in one PDF): return one object per person in "
                "`guarantors` - name as printed, estimated_net_worth_aed, total_assets_aed, "
                "total_liabilities_aed and statement_date, each only where that person's "
                "statement prints it - and fill the top-level fields from the FIRST "
                "person only. Never add one person's figures to another's." + _AED_UNITS,
    "financials": "Extract from these audited financial statements and business writeup: "
                  "auditor name, the audit opinion as the report words it (Unqualified, "
                  "Qualified, Adverse, Disclaimer - and where it is qualified, keep the "
                  "wording of the basis), total equity per the balance sheet (which is NOT "
                  "tangible net worth - do not subtract intangibles yourself), "
                  "balance sheet date, date of establishment, revenues, "
                  "revenue growth %, EBITDA, EBITDA margin %, net "
                  "profit, net profit margin %, total assets, tangible net worth, total bank "
                  "borrowings, short-term debt, long-term debt, cash and bank balances, "
                  "current ratio, leverage ratio, and (from any fund-based assessment table) "
                  "cost of sales, asset conversion cycle in days, funded working-capital "
                  "requirement, existing limits with other banks, funding gap, and owners' "
                  "contribution. Also a brief business profile (history, "
                  "number of employees, number of branches, geographic presence, business "
                  "model, market position, key competitors, UBOs/promoters). Return "
                  "`top_suppliers` and `top_customers` as arrays (name, product/service, "
                  "percentage). Return "
                  "`shareholders` as an array with one object per owner (name, nationality, "
                  "shareholding %, ownership-since date, position) and `related_parties` as "
                  "an array with one object per related entity (name, activity, CBRB limit, "
                  "CBRB status). Return `financial_highlights` as an array with ONE OBJECT PER "
                  "reporting period shown in the highlights/summary table (each audited FYE "
                  "column plus the latest interim), each with the period label, whether it is "
                  "audited, revenues, EBITDA, net profit, net profit margin % for THAT "
                  "period (the margin printed against that column, not the latest one "
                  "repeated down the table), total assets, tangible net worth, "
                  "current ratio, leverage ratio, interest coverage ratio and debt service "
                  "coverage ratio for THAT period. Include the COMPARATIVE prior-year column "
                  "that audited statements print beside the current year as its own object - "
                  "one signed FY2024 audit states FY2024 and FY2023, and the LA's highlights "
                  "block asks for three years, so dropping the comparative leaves the oldest "
                  "year blank when the pack does state it. Label each period by the year the "
                  "column itself is headed with and never carry a figure across columns. "
                  "CRITICAL: do not return a single latest-year highlights row when the "
                  "statement prints multiple period columns; emit one object per printed "
                  "column in that table. "
                  "Return `receivables_ageing` as an array of "
                  "buckets (bucket label and amount), and `receivables_ageing_total_aed` ONLY "
                  "if the table prints a total row - do NOT add the buckets up yourself. "
                  "Also return net cash from operations, "
                  "interest coverage ratio, debt service coverage ratio, debt/EBITDA, and "
                  "secured vs unsecured debt where shown." + _FIN_DISAMBIG + _AED_UNITS,
    "credit_memo": "Extract the QUALITATIVE narrative from this RM credit memo / business "
                   "writeup. Return, as prose text quoted or closely paraphrased from the "
                   "memo (do NOT invent content not present): relationship_background (how "
                   "long and how the bank has banked this group, prior approvals/amendments), "
                   "business_analysis (what the group does, verticals, brands, market "
                   "position), business_location, repayment_source, transaction_rationale "
                   "(why the requested facilities/enhancement are recommended), "
                   "management_assessment, and recommendation_narrative (the RM's stated "
                   "recommendation and its key strengths). Return `risk_drivers` as an array "
                   "of {risk, mitigant} pairs exactly as the memo frames them. Return "
                   "`management_team` as an array of {name, role, background}. Return "
                   "`discussion_points` as an array of the points noted from the last client "
                   "meeting, and meeting_date. Use null for anything the memo does not cover; "
                   "never fabricate a recommendation or risk the memo does not state.",
    "screening": "Extract from this compliance / due-diligence screening pack. Return each "
                 "check's RESULT as a short text status exactly as the document states it "
                 "(e.g. 'No match - Clear', 'Not listed', 'No adverse media', 'None on "
                 "record', 'Satisfactory'): firco_status (FIRCO / sanctions filter), "
                 "sanctions_status, world_check_status, blacklist_status (internal / CBUAE "
                 "blacklist), emcr_status, dedupe_status (the dedupe / duplicate-customer "
                 "and system-checks outcome, which is a SEPARATE check from ALOC - report "
                 "each in its own field and never one status for both), aloc_status (only "
                 "where THIS pack prints the ALOC result; the clearance email is its own "
                 "document), "
                 "probe_status, google_web_check, "
                 "adverse_media_status, legal_cases_status (litigation / court cases), "
                 "rb5_checks_status, and overall_screening_result. Also return aecb_score "
                 "(the dedupe AECB score, as text) and cbrb_classification (the dedupe CBRB "
                 "classification, as text), plus screening_date and screened_by. Copy each "
                 "status VERBATIM from the document; use null for any check the document does "
                 "not report - never invent a clearance the document does not state.\n"
                 "Report the DISPOSITION the pack records, not the raw search output. A "
                 "sanctions or World-Check tool prints every profile whose NAME resembles the "
                 "one searched, and those profiles carry other people's convictions, "
                 "designations and adverse media; a print-out of candidate alerts is not a "
                 "finding against this customer. So: if the pack's own checklist or result row "
                 "records the match as negated, not found or 'N', that is the status - report "
                 "it as stated and do not overrule it from an alert listing. Only call a check "
                 "a hit where the document itself says the alert was CONFIRMED against this "
                 "customer, and then quote the wording it used. Never carry a conviction, "
                 "sentence or designation into legal_cases_status or adverse_media_status "
                 "unless the document ties it to this customer by name AND identifier; where a "
                 "profile merely resembles the name, say so ('name-match alert, negated') "
                 "rather than restating the allegation. If a page carries no readable hit rows "
                 "at all, that check is null, not a clearance and not a hit. Calling a clean "
                 "customer blacklisted declines a good renewal, which is as costly an error as "
                 "clearing a bad one.\n"
                 "Also return `parties`: the per-party check grid these checklists print (RB5 "
                 "checklist 'Company Checks' / 'Individual Checks' tables, dedupe / "
                 "system-checks grids). One row per screened party: name (as printed), "
                 "party_type (company or individual, when stated), and for each system the "
                 "document records a result for, that result VERBATIM in its field: "
                 "bbg_monitoring, turnover_report, outstanding_report, finacle_crm, aecb, "
                 "rb5_exp (the 'RB5 Exp Found' column), blacklist (the 'Blacklist Match "
                 "Found' column), blacklist_reason and negation_reason (a blacklist report's "
                 "'BlackList Desc' and 'Negated Desc' for that party, verbatim), "
                 "raknet_reject, rfl_case_history, rls_collection, aloc, "
                 "uid_clearance, firco, sas_aml, and google_check (the web / adverse-media "
                 "narrative for that party). null for any system the document does not record "
                 "for that party - a party's presence in the grid is evidence only for the "
                 "columns it has entries in.",
    "other_bank_fol": "Extract from this facility offer letter / sanction letter issued by a "
                 "COMPETITOR bank. FIRST check the letterhead and the signing bank. " + OUR_BANK
                 + "; if THIS letter is on our own letterhead, return empty arrays for both "
                 "`facilities` and `term_loans` and nothing else - our own limits belong in "
                 "the LA's proposed-structure tables, and repeating them as another bank's "
                 "borrowings would double the customer's apparent debt. Split the facilities "
                 "into TWO arrays. "
                 "`facilities` holds the revolving working-capital lines - overdraft, trust "
                 "receipt, invoice discounting, letter of credit, letter of guarantee, "
                 "bill discounting - one object per facility with the ISSUING BANK'S NAME on "
                 "every object, the facility type as the letter words it, the sanctioned "
                 "limit, the value of security held against it, a short description of that "
                 "security, the interest or profit rate, and the tenor. `term_loans` holds the "
                 "amortising facilities - term loan, business loan, equipment or auto finance, "
                 "mortgage - one object per loan, again with the bank name on every object, "
                 "plus the loan type, the sanctioned amount, the monthly instalment, the "
                 "security value, the number of instalments serviced against the total tenor "
                 "as the letter states it (e.g. '18 of 60'), and the current outstanding. "
                 "Put a facility in exactly ONE array; if the letter is ambiguous, judge by "
                 "whether it amortises to zero over a fixed tenor (term_loans) or revolves "
                 "against a limit (facilities). Return `clean_exposure_aed` ONLY where the "
                 "letter states an unsecured or clean portion outright - do NOT subtract "
                 "security from the limit to produce one, and do NOT compute any other figure "
                 "the letter does not print. ALSO return `bank_summaries` as an array with "
                 "exactly ONE object for this letter, summarising its revolving FACILITIES "
                 "(when the letter grants only term / business loans, every item is in "
                 "`term_loans` and `bank_summaries` is an empty array): `bank_name`; `overall_limit_aed` = the "
                 "TOTAL / overall / aggregate limit the letter itself states for the customer "
                 "(letters often print an outer limit with sub-limits inside it - the outer "
                 "one is this field; NEVER add sub-limits together, leave null if no total is "
                 "printed); `facility_types` = the facility types in short form joined with "
                 "' / ' (e.g. 'LC / LATR / PDC'); `security_value_aed` = the cash margin, fixed "
                 "deposit or other tangible security AMOUNT as printed (null when only a "
                 "percentage is printed); `security_pct` = that cash-margin percentage when "
                 "printed; `security_description` short; `main_pricing` = the pricing line of "
                 "the principal funded facility as worded. Also return the borrower name the letter is "
                 "addressed to, the letter date, and the validity or expiry date. If this "
                 "document is not an other-bank offer letter, return empty arrays." + _AED_UNITS,
    "bank_statement": "Extract from this bank / operating-account statement or statement-"
                 "analysis output (e.g. Perfios, SAS, or a bank e-statement). Return "
                 "`monthly_activity` as an array with ONE OBJECT PER month covered, each "
                 "with the month label (e.g. 'Jan 2026'), total credits (monthly turnover), "
                 "total debits, the number of returned/bounced cheques that month, and the "
                 "closing balance - all in AED. If a summarised analysis table already gives "
                 "monthly totals, use those; otherwise sum the month's transactions. Also "
                 "return the account holder name, the bank(s), number of months covered, the "
                 "statement period_from and period_to dates, average monthly credits, average "
                 "monthly debits, average closing balance, total returned cheques across the "
                 "period, and total credits across the period. "
                 "AVERAGE BALANCE RULE: `average_closing_balance_aed` must be the figure the "
                 "analysis output ITSELF prints as the average balance (Perfios/SAS state it "
                 "on the Analysis or summary sheet; RAKBANK's own 'BANK STATEMENT ANALYSIS "
                 "Format' workbook prints it on its Summary sheet as 'Total Average Balance' "
                 "- that single printed figure IS this field). NEVER compute it yourself - do not sum "
                 "across accounts, average across months, or read it off a chart. Where the "
                 "output prints only PER-ACCOUNT averages, put each on its own "
                 "`conduct_by_bank` object and leave the scalar null; a computed average "
                 "understates or overstates the customer's real position and a null is safer. "
                 "SUMMARY SHEET RULE: RAKBANK's own 'BANK STATEMENT ANALYSIS Format' workbook "
                 "prints, on its Summary sheet, per-bank tables headed Turnover, Average "
                 "Balance, Inward Cheque Returns and Outward Cheque Returns, with the bank "
                 "label exactly as the analyst wrote it ('RAK AED', 'FAB AED', 'NBF AED'). "
                 "Where that sheet is present, every `conduct_by_bank` row is read VERBATIM "
                 "from those tables - `bank_name` exactly as the label, credit turnover from "
                 "the Turnover table, average balance from the Average Balance table, return "
                 "counts and amounts from the two Returns tables - and the window is the "
                 "workbook's own (06M or 12M, in its name and headings). NEVER recompute any "
                 "of these from the monthly or per-bank sheets when the Summary prints them: "
                 "a recomputed average was 1-3% off the analyst's figure on every row. "
                 "Where the Summary's Inward Cheque Returns count for a bank is 0, "
                 "`inward_return_detail` must hold no rows for that bank. "
                 "M-O-M RULE: where that workbook also has a M-O-M (month-on-month) sheet, "
                 "return `monthly_by_account` with ONE object per account PER MONTH as that "
                 "sheet prints it: `account` = the account's label exactly as the Summary "
                 "sheet writes it, `month` (e.g. 'Jan 2026'), and that month's credit "
                 "turnover, average balance and inward / outward return count and amount, "
                 "each copied from the sheet - never summed or averaged by you. Outside such "
                 "a workbook return `monthly_by_account` as an empty array. "
                 "Return `conduct_by_bank` as an array with ONE OBJECT PER BANK the pack "
                 "covers (if the analysis covers a single account, that is one object). Each "
                 "object must state `months_covered` as the NUMBER of months that bank's "
                 "figures span (12 or 6 for a standard pack) plus, for that bank over that "
                 "window: credit turnover, average balance, and the count AND amount of "
                 "inward returns, inward returns re-presented, outward returns, and outward "
                 "returns re-presented. MONTHS RULE: `months_covered` must be COUNTED from "
                 "the period the table or statement ITSELF states for those figures - also "
                 "return that stated window on the object as `period_from` and `period_to`. "
                 "NEVER guess the window and NEVER copy a 12-month total into an object "
                 "labelled 6 months: the LA has separate 12M and 6M tables and a mislabelled "
                 "window misstates every figure in the row; if the document does not state "
                 "the period its figures cover, leave `months_covered` null. A non-null "
                 "`months_covered` without `period_from` and `period_to` is INVALID: either "
                 "state the window the document gives, or return all three as null. "
                 "Use the analysis output's own returns summary where it "
                 "has one. RETURNS RULE (bank, UAT 23 Nov): INWARD returns count and total "
                 "ONLY those whose stated reason is insufficient funds; OUTWARD returns count "
                 "and total those whose reason is insufficient funds or account closed; the "
                 "RE-PRESENTED count and amount are those returns that show a cleared-on / "
                 "re-presented date. EXCLUDE technical returns (signature mismatch, date or "
                 "amount discrepancy, frozen or blocked account, presentation or clearing "
                 "errors) from every count and amount; where the output does not state "
                 "reasons, use its figures as given and note that reasons were not stated. "
                 "If the pack reports both a 12-month and a 6-month view of the same "
                 "bank, return BOTH as separate objects with the right `months_covered`. "
                 "JOINT ACCOUNT RULE: when the statement or analysis names MORE THAN ONE "
                 "account holder (joint personal accounts, 'Mr X AND/OR Mrs Y', two "
                 "partners named together), set `joint_account` true on that bank's "
                 "conduct_by_bank object and list every named holder verbatim in "
                 "`account_holders`. Never silently fold a joint account's figures into "
                 "one holder's name - the reviewer decides whose exposure it is. A "
                 "single-holder account needs neither field. "
                 "Return `inward_return_detail` as an array with one object per INWARD "
                 "cheque or direct-debit return ONLY - a cheque or DD drawn on this account "
                 "by the CUSTOMER that this bank returned unpaid (reason such as insufficient "
                 "funds). A cheque the customer DEPOSITED that came back from the drawer's "
                 "bank is an OUTWARD return. DIRECTION TEST on a raw statement (RAKBANK's "
                 "StatementReaderReport included): a 'RETURNED CHEQUE' line on the DEBIT side "
                 "(Part Tran Type D) reverses an earlier deposit and usually names the "
                 "drawer's bank ('000072 UBL DXB') - that is OUTWARD; one on the CREDIT side "
                 "(the customer's own cheque debited, then credited back) is INWARD. Apply the "
                 "same test to the inward and outward counts in `conduct_by_bank` (UAT 17 Nov, "
                 "Salwa: deposited cheques read as inward returns). Outward returns "
                 "belong in the outward counts, never here. Outward transfers, payment reversals (OTD), "
                 "outward-cheque returns, refunds and charge reversals are NOT inward "
                 "returns and never go here; if the period has none, return an empty array. "
                 "Per instrument: type, date of return, cheque number, amount, the stated REASON "
                 "for return, date of clearance "
                 "if shown, and the end-of-day available balance on the return date if shown. "
                 "Return `emi_debits` as an array of the recurring loan/EMI debits visible in "
                 "the statement, each with the beneficiary bank or lender, the month the "
                 "servicing starts from, and the monthly amount. "
                 "Also return the operating-account overdraft limit, the average utilisation, "
                 "and the average cash margin held, if the pack states them; whether salary "
                 "payments are visible as WPS transfers (`wps_sighted` true/false) and if not, "
                 "the exchange house used; and whether recurring debits run in the review "
                 "period (`recurring_debits_present` true/false) with a short description. "
                 "On a Perfios report, `fcu_indicators` lists the fraud-control (FCU) indicators "
                 "it raises - only those it marks Y, never the ones marked N - with each one's count or amount as printed, in one line; null where "
                 "the document has no such section. Name each indicator block's account by the "
                 "account number its own sheet or the report's account list prints for it "
                 "(Perfios numbers its accounts Xns1, Xns2 ... in the order of that list); never "
                 "guess it from another sheet. "
                 "Only return figures explicitly "
                 "shown or directly totalled from the statement; never estimate. Leave a "
                 "returns count or amount null when the pack does not report it - do NOT put "
                 "0 in place of a figure that is simply absent, because a reported zero and an "
                 "unreported field mean different things to the reviewer." + _AED_UNITS,
    "la_prior": "Extract from this PRIOR YEAR approved Loan Application / credit "
                 "application for this same customer. Everything asked for here is what "
                 "was approved LAST year - and what last year's LA PROPOSED is what got "
                 "approved (confirmed with the bank, 23 Oct 2026). So for the facility "
                 "snapshot read the PROPOSED / RECOMMENDED / SOUGHT columns of this "
                 "document: `approved_security_aed` = its Proposed Security, "
                 "`approved_clean_exposure_aed` = its Proposed Clean Exposure, "
                 "`current_expiry_date` = its Proposed Limit Expiry Date, "
                 "`pricing_current` = its Proposed Pricing. Its own 'Approved / Existing / "
                 "Current' columns describe the year BEFORE and are NOT what this cycle "
                 "carries forward - never return them for these fields. If the document "
                 "carries an approval remark or sanction note that amended a proposed "
                 "figure, return the amended figure and quote the remark in _evidence. "
                 "Return the LA reference number as printed (e.g. SFR/SME/2025/213). "
                 "Return `cbrb_prior` as an array with ONE OBJECT PER PARTY listed in "
                 "the prior LA's external borrowings / CBRB table: `entity_name`, and "
                 "that row's OWN CBRB figures - the ones the prior LA reported from the "
                 "CBRB report it was written against - each copied as text exactly as "
                 "printed and NOT rescaled: `funded_limit`, `funded_outstanding`, "
                 "`non_funded_limit`, `non_funded_outstanding`, `number_of_banks` and "
                 "`classification`. The table's last column, 'CBRB as per PY LA', is "
                 "the year BEFORE that LA: never return it, in any field. Only when "
                 "the row prints its own CBRB position as one combined text rather "
                 "than in columns, return that text verbatim as `summary`. "
                 "Return `related_party_details` as an array with one object per row of "
                 "the prior LA's Related Party Details table: `name` (the related entity "
                 "as that row names it), `shareholders` (the 'Names of shareholder / "
                 "signatory' cell copied verbatim) and `shareholding_pct` (the '% of "
                 "shareholding' cell verbatim). "
                 "Return `party_profiles` as an array with ONE OBJECT PER PARTY ROW of "
                 "the prior LA's Profile table (the borrower and each co-borrower), each "
                 "with that row's `name`, `cif`, `role` (Borrower / Co-borrower), "
                 "`constitution`, `banking_relation_since` and "
                 "`borrowing_relation_since` as printed, plus from that same party's row "
                 "of the Industry & Activity table: `industry`, `sector`, "
                 "`activity_in_detail` and `effective_lob_since`. Never copy one party's "
                 "value onto another party's row. "
                 "Return `other_bank_facilities` as an array with one object per BANK in "
                 "the prior LA's other-bank facilities table, with the bank name, that "
                 "bank's total facility figure and its clean portion. Return "
                 "`other_bank_term_loans` the same way for the prior LA's other-bank "
                 "term loans table: bank name, the loan amount and its clean portion. "
                 "The bank name must be repeated on EVERY object - it is what lines each "
                 "prior-year figure up against this year's row for the same bank. "
                 "`expat_risk`, `overseas_risk` and `name_lending` = the Cover Summary's "
                 "'Expat Risk', 'Overseas Risk' and 'Name Lending' answers as printed. "
                 "Return `covenants` as an array with one object per condition the "
                 "prior LA's structure-and-security section lists under the headings "
                 "'Special Covenants / Conditions [Internal] - PROPOSED LIMIT' and "
                 "'Special Covenants / Conditions [External] - PROPOSED LIMIT' (what "
                 "it proposed is what was approved), each with `covenant` = the text as "
                 "written (shortened only by dropping boilerplate, never reworded), "
                 "`internal_or_external` = 'Internal' or 'External' from that heading, "
                 "and `section` = the heading verbatim. Do NOT return General "
                 "Conditions, anything under an EXISTING LIMIT heading, the LA sheet's "
                 "own 'Existing Covenants / Conditions' block (that is the year "
                 "before), or blank template lines such as 'NA' or a routing line whose "
                 "figure is still a blank ('To route minimum ______ ...'). A routing "
                 "covenant WITH its figure filled in ('To route minimum 35% of the annual "
                 "credit turnover ...') is a real condition: return it. Return EVERY "
                 "condition under both headings - the [External] list as fully as the "
                 "[Internal] one. Where the document holds draft and Final versions of the "
                 "structure sheet, read the Final one. Do not return whether a covenant "
                 "was met - that is judged against this year's data, not stated here. "
                 "Return `keyman` as an array with one object per filled row of the "
                 "prior LA's 'Keyman details' table (group insurance / CROPS data "
                 "entry): `cif`, `name`, `nationality` and `dob` exactly as the row "
                 "prints them. Return an empty array when that table is blank or "
                 "absent - never take a name from anywhere else in the document. "
                 "Return `financial_highlights` as an array with ONE OBJECT PER full "
                 "fiscal-year column printed in the prior LA's Financial Highlights "
                 "table (skip YTD / interim / projected columns), oldest first, each "
                 "with: period (the year label exactly as the prior LA prints it, e.g. "
                 "FYE'23), revenues_aed (that column's Sales figure) and "
                 "net_profit_margin_pct (the NP margin % printed against THAT column, "
                 "before tax where the table distinguishes). Never carry a figure "
                 "across columns and never compute a margin yourself. "
                 "Leave any field null when this document does not print it, and do not "
                 "carry a figure across from another row, another party or another year. "
                 "Also return, where this prior LA prints them: `islamic_or_conventional` "
                 "(the word Islamic or Conventional as the LA states the facility's "
                 "nature), `group_name` and `group_code` (the group block), "
                 "`borrowing_relation_since` (the borrowing/financing relationship start "
                 "date), `banking_relation_since` (the banking-relation-since date), "
                 "`po_box` (the customer's PO Box as this LA prints it), "
                 "`activity_in_detail` (the customer's described business "
                 "activity, verbatim) and `effective_lob_since` (the effective "
                 "line-of-business date). "
                 "Separately, and ONLY in these four fields, return this document's "
                 "own Facility Snapshot 'Approved' / 'Current' columns as printed: "
                 "`snapshot_approved_security_aed` (Approved Security), "
                 "`snapshot_approved_clean_exposure_aed` (Approved Clean Exp), "
                 "`snapshot_current_expiry_date` (Current Expiry Date) and "
                 "`snapshot_pricing_current` (Pricing Current); null when the "
                 "document prints no such snapshot. They never replace the Proposed "
                 "figures asked for above. "
                 "From the prior LA's 'BANKING CONDUCT 12 Months Performance' block "
                 "return its Total row's CTO as `conduct_12m_cto_aed` and its Avg "
                 "Balance as `conduct_12m_avg_balance_aed`; from the 'BANKING CONDUCT "
                 "06 Months Performance' block, the same two as `conduct_6m_cto_aed` "
                 "and `conduct_6m_avg_balance_aed`. Only the Total row as printed - "
                 "never add the bank rows up; null when the block or its Total is "
                 "blank. These blocks are headed \"[AED in '000]\". "
                 "If this document is not a prior LA or credit application for this "
                 "customer, return empty arrays." + _AED_UNITS,
    "vat_returns": "Extract from these filed UAE VAT returns (FTA form VAT 201). Return "
                 "`quarters` as an array with ONE OBJECT PER RETURN / tax period, "
                 "ORDERED OLDEST FIRST, each with the period exactly as the return states "
                 "it (e.g. '01/06/2025 - 31/08/2025'), and these output boxes EXACTLY AS "
                 "PRINTED, each its own field - never add them up: "
                 "`standard_rated_lines` = one row per standard-rated supplies line "
                 "1a to 1g (Abu Dhabi, Dubai, Sharjah, Ajman, Umm Al Quwain, Ras Al "
                 "Khaimah, Fujairah) with `box` ('1a'..'1g'), `emirate` and its "
                 "`amount_aed` (the supplies amount column, not the VAT column; include "
                 "lines printed as 0); `zero_rated_supplies_aed` = box 4; "
                 "`exempt_supplies_aed` = box 5; `total_outputs_aed` = box 8 Totals. "
                 "Do NOT return `sales_aed` or `standard_rated_sales_aed` - they are "
                 "worked out from the boxes after extraction (bank rule: sales = 1a-1g "
                 "+ 4 + 5; reverse charge, imports, adjustments and tourist refunds are "
                 "not sales). Also return the net payable tax for that period, and "
                 "`paid_on`: the date the tax was paid as a payment receipt, FTA payment "
                 "confirmation or bank debit in these pages states it for that period "
                 "(a receipt on its own still returns its period and `paid_on`). A "
                 "payment receipt, FTA / EmaraTax payment confirmation or GIBAN receipt "
                 "that does not print the tax period is still one row: `period` null, "
                 "`payable_tax_aed` = the amount paid as printed, `paid_on` = the "
                 "payment date - never an empty array for a receipt that shows an "
                 "amount and a date. Return "
                 "the TRN if it is printed. "
                 "Use the figure for THAT return only - never a year-to-date or cumulative "
                 "column, and never add two periods together. If a period shows a "
                 "refundable rather than payable amount, return the payable tax as "
                 "printed with its sign and do not convert it. If this document is neither "
                 "a VAT return nor a VAT payment receipt, return an empty array." + _AED_UNITS,
    "corporate_tax": "Extract from this UAE corporate tax registration or filing. Return "
                 "the tax period as the document labels it (e.g. \"FYE'2024\"), the TRN, "
                 "and for that period: total sales / revenue, net profit, EBITDA, taxable "
                 "income and tax paid. Return EBITDA only where the document states it - "
                 "do NOT build it from profit by adding back interest, tax or "
                 "depreciation, because a figure assembled here is one no page of the "
                 "filing shows. Return `equity_aed` (total equity / shareholder funds) and "
                 "`audit_opinion` ONLY where the filing's balance-sheet or auditor section "
                 "states them. Use the period the filing itself covers and never mix two "
                 "periods in one answer. If this document is not a corporate tax "
                 "registration or filing, return nulls." + _AED_UNITS,
    "system_snapshot": "Extract from this internal bank system export (LA SYS / limit "
                 "utilization workbook). Return the as-of date, the OD limit, average "
                 "utilization, average usable balance, average credit balance, average "
                 "cash margin, total usable balance, total outstanding, the stated limit "
                 "utilization percentage and the stated current position (e.g. 'Regular') "
                 "- each ONLY as a figure the sheet itself prints, never computed. Return "
                 "`facility_utilization` as one object per product row (product name, "
                 "limit, outstanding, stated utilization %). If this is not a bank system "
                 "export, return nulls." + _AED_UNITS,
    "receivables_ageing": "Extract from this receivables / debtors ageing schedule. The LA "
                 "copies the schedule's OWN ageing buckets exactly as the customer prints "
                 "them - whatever format: day ranges ('0-30', '31 to 60', '61-90 Days', "
                 "'>120', 'Above 180', '181-365', '366+'), month or week bands ('1 Month', "
                 "'2-3 Months', 'Week 1'), period or month names ('Jun-26', 'Q1 2026'), or "
                 "words ('Current', 'Not Due', 'At Date', 'Overdue', 'Legal', 'Under "
                 "Provision', 'PDC in hand', 'Unallocated'). Never regroup, merge, split, "
                 "rename or reorder them, and never convert them to 30-day bands. "
                 "LAYOUT: the buckets may run across as COLUMNS (one header each, customers "
                 "down the side) or down as ROWS (one bucket per row with its amount beside "
                 "it, no customer detail); set `layout` to 'columns' or 'rows'. A header "
                 "split over two lines ('0-30' over 'Days') is one label joined with a "
                 "space. A system export's column name is written the way a person would "
                 "read it ('days_1-15' -> '1-15', 'current' -> 'Current'). "
                 "Return `buckets` with ONE object per bucket in the schedule's own order "
                 "(left to right, or top to bottom): `label` = the text as printed, tidied "
                 "only of line breaks; `amount_aed` = that bucket's figure for the WHOLE "
                 "schedule. Take it from the schedule's own total row or column ('Total', "
                 "'Grand Total', 'REPORT TOTAL', an unlabelled sum row under the table). "
                 "ALIGN BY POSITION UNDER THE HEADER, NEVER BY SEQUENCE: a total row often "
                 "leaves a cell EMPTY where the whole column is zero - that bucket is 0 and "
                 "the next figure belongs to the NEXT header. Every bucket gets its own "
                 "entry, the last one included. When the schedule prints NO total row, add "
                 "each bucket's customer rows up yourself, set `total_computed` to true, "
                 "and still return every bucket. Do NOT include the total column as a "
                 "bucket: return its header as `total_label` ('Total', 'Total Receivable', "
                 "'Balance', 'Net Total') and its figure as `total_aed`; when the schedule "
                 "prints no total at all, `total_aed` = the buckets added up and "
                 "`total_computed` = true. SEVERAL TABLES: with one table per customer, "
                 "branch, currency or salesperson plus a consolidated / grand-total table, "
                 "read the consolidated one; without a consolidated table, add the tables "
                 "bucket by matching bucket label and set `total_computed` to true. "
                 "ANOTHER ENTITY: read EVERY sheet of a workbook. A table or sheet whose "
                 "heading names a different company (a co-borrower, a sister company) is "
                 "never added into the main schedule: return it in `other_schedules`, one "
                 "object per entity - `entity` = the company name as printed, and its own "
                 "`buckets`, `total_label`, `total_aed`, `currency` and `as_at_date`, read "
                 "exactly as for the main schedule. The main fields hold the schedule of "
                 "the company the file is filed for, or the first one when unclear. "
                 "CURRENCY: amounts in AED; if a schedule is in another currency and "
                 "prints an AED equivalent, use the AED column; if it prints only the "
                 "foreign currency, return those figures and name the currency in "
                 "`currency` with a one-line `amount_note`. Figures 'in 000' or 'in "
                 "millions' per the schedule's heading are returned in full dirhams "
                 "(see the units rule below). INVOICE LISTS: a document that lists "
                 "invoices or customer balances with dates but NO ageing buckets is not an "
                 "ageing schedule - set `layout` to 'invoice_list', return `buckets` empty, "
                 "`total_aed` = its printed total if any, and say in `amount_note` what the "
                 "document is; do not invent buckets from the dates. Instead list each "
                 "invoice in `invoices`: its invoice `date`, its `due_date` and `age_days` if "
                 "printed, and the `amount_aed` still outstanding, one entry per line, exactly as printed. "
                 "CHECK before answering: each bucket's total should equal its column's (or "
                 "row's) customer figures added up; if one does not, you have read the wrong "
                 "column - re-read. The buckets should add up to `total_aed` (apart from "
                 "rounding) unless the schedule itself disagrees - never adjust a figure to "
                 "make it tie. Return `as_at_date` = the date the ageing is struck as at (the "
                 "'as at' / 'as on' / 'ageing date' / report date). Leave the legacy fields "
                 "(`bucket_0_30_aed` ...) null. If this document is not a receivables ageing "
                 "schedule or balance list, return nulls." + _AED_UNITS,
    "stock_statement": "Extract from this stock / inventory / godown statement. Return the "
                 "date it is as at, the AVERAGE stock holding value over the period if the "
                 "statement reports one, the closing stock value, and "
                 "`insurance_details` as a single line naming the insurer, the sum insured "
                 "and the validity period exactly as the statement or attached policy "
                 "states them (e.g. 'Oman Insurance, AED 5,000,000, valid to 31-Mar-2027'). "
                 "Return `insurance_details` null if the pack does not evidence insurance - "
                 "an absent policy and an uninsured stock are different findings and the "
                 "reviewer has to write the difference up. Do not average the monthly "
                 "figures yourself: return `average_stock_value_aed` only where the "
                 "statement states an average. If this document is not a stock statement, "
                 "return nulls." + _AED_UNITS,
    "buyer_supplier": "Extract from this buyer / supplier declaration, counterparty list or "
                 "customer-and-supplier annexure. Return `top_customers` and "
                 "`top_suppliers` as arrays with ONE OBJECT PER counterparty, in the order "
                 "the document ranks them, each with the name as printed, the country it "
                 "is in, and its share of sales or purchases as a percentage if stated. "
                 "Return AT MOST FIVE in each array - the five the document ranks highest, "
                 "or all of them if it lists fewer. Also return `export_countries` and "
                 "`import_countries` as arrays of country names, and the split of business "
                 "as percentages out of 100 (65 for 65%): local sales, exports, local "
                 "purchases and imports. Return a percentage only where the document "
                 "states it - do not derive one share from another or assume exports are "
                 "the remainder of local sales. If a counterparty's country is not stated, "
                 "leave `country` null rather than inferring it from the name. If this "
                 "document is not a buyer/supplier list, return empty arrays.",
    "order_book": "Extract from this order book / work-in-hand / project schedule - a "
                 "contractor's list of running, completed and prospective projects (files "
                 "named 'running projects', 'projects in hand', 'completed projects', "
                 "'projects under bidding' or 'under negotiation'). Return the date the "
                 "schedule is struck as at. Return `running_projects` as an array with ONE "
                 "OBJECT PER project currently under execution, each with the project name, "
                 "the client / employer, the total contract value, the percentage completed, "
                 "the value certified / completed so far, the balance still to execute, and "
                 "the expected completion date - each exactly as the row prints them, null "
                 "for any column the row leaves blank. Return `completed_projects` (name, "
                 "client, contract value, completion date) for projects finished in the "
                 "period, and `pipeline_projects` (name, client, estimated value, stage such "
                 "as 'bidding' or 'under negotiation') for tenders not yet awarded. Return "
                 "the schedule's OWN printed totals in `total_order_book_aed`, "
                 "`total_work_in_hand_aed`, `total_balance_to_execute_aed`, "
                 "`total_completed_aed` and `total_pipeline_aed` only where the schedule "
                 "states them - do NOT add the rows up yourself and do NOT carry a value "
                 "from a completed row into a running one or across projects. A percentage "
                 "is returned only where the row prints it; never derive it from the value "
                 "columns. If this document is not a project / order-book schedule, return "
                 "empty arrays." + _AED_UNITS,
    "correspondence": "Extract from this email / correspondence trail (an Outlook message, "
                 "approval note or forwarded thread). Return `subject` as printed. Return "
                 "`messages` as an array with ONE OBJECT PER message in the thread, OLDEST "
                 "FIRST, each with the date, the sender, the recipients, the `decision` if "
                 "that message states one (e.g. 'Ok for submission to credit', 'Approved', "
                 "'Declined', 'Approved with conditions') and a one-line `summary` of what it "
                 "says. Return `approvals` as an array with ONE OBJECT PER explicit sign-off, "
                 "each with the approver's name, their role/title if stated, the decision, "
                 "the date, and any conditions attached to that approval. Return `conditions` "
                 "as the list of conditions or stipulations named anywhere in the thread, "
                 "`parties_mentioned` as the customer / entity names referenced, and "
                 "`amounts_mentioned` as any money figures EXACTLY as written (copy 'AED 16.5 "
                 "Mio' verbatim - do not convert, round or total them). Read only what the "
                 "messages actually say; do not infer an approval that is not stated. If this "
                 "is not correspondence, return empty arrays." + _AED_UNITS,
    "call_report": "Extract from this Call Report / site visit report - RAKBANK issues it "
                 "as 'Call Report - Supplement to Renewal Format' for renewals and as a "
                 "longer NTB form. It is a FILLED FORM: read the value the RM typed "
                 "beside each printed question, never the question itself. "
                 "CRITICAL - an unanswered question is not a No. The form's dropdowns "
                 "leave the literal text 'Choose an item.', 'Yes/No', 'Click here to enter "
                 "a date.' or an empty cell where nothing was selected; return null for "
                 "every one of those. Where an answer WAS selected, return the word the "
                 "form shows ('Yes', 'No', 'NA', 'Private') rather than a boolean, so a "
                 "reviewer sees the RM's own answer. "
                 "Narrative fields - `business_model`, `account_strategy`, "
                 "`comfort_factors`, `owners_background`, `local_sponsor_reputation`, "
                 "`succession_risk`, `receivables_comment`, `office_setup_description` - "
                 "are the RM's own prose and must be returned VERBATIM, not summarised, "
                 "reordered or improved. `account_strategy` in particular often contains a "
                 "limit the RM is declining to recommend and the reason; that reasoning is "
                 "the point of the field and must survive intact. "
                 "Each geopolitical line is its own field: return exactly what is written "
                 "against that conflict ('No Impact', 'Partially Impacted due to ...'), and "
                 "null for a conflict the form does not list. "
                 "`counterparties` is ONE array flattening all four counterparty blocks the "
                 "NTB form prints (export sales, local sales, international suppliers, "
                 "local suppliers). The RENEWAL supplement prints the same information in "
                 "different clothes - a 'Major Buyers / Customers' table, a 'Major "
                 "Suppliers' table, or names with percentages inside the business-model or "
                 "comfort-factors prose ('key customers include X (30%), Y (20%)'). Extract "
                 "ALL of those into `counterparties` too: a customers/buyers table or list "
                 "is side 'Customer', a suppliers table or list is side 'Supplier', and "
                 "locality follows the country ('Local' for UAE, 'International' "
                 "otherwise) when the block itself does not state it. "
                 "Give every row `side` and "
                 "`locality` - both on EVERY row - plus the name as printed, the country, "
                 "its share as a percentage out of 100 (65 for 65%), the terms of trade, "
                 "the relationship-since value and the products, each null where the row "
                 "leaves it blank. `concentration_remark` belongs to the row it is written "
                 "against, not to the document - leave it null on every other row rather "
                 "than repeating one remark across the block. Skip rows that are entirely "
                 "empty; do NOT invent a row to fill a numbered slot. "
                 "`grievances` pairs each customer grievance with the action point printed "
                 "beside it; a grievance with no action point still returns a row, with "
                 "`action_point` null. "
                 "`referees` is the NTB market-feedback table, one row per referee. "
                 "Return percentages and amounts as numbers with no currency symbol. Where "
                 "the RM wrote a figure in millions ('15Mn'), return the AED amount "
                 "(15000000): the multiplier is stated on the page, not assumed. "
                 "`total_employees` and `employees_seen_at_visit` are counts, not amounts. "
                 "Return null for anything the form does not answer. If this document is "
                 "not a call report or site visit report, return nulls and empty arrays."
                 + _AED_UNITS,
}

# Co-borrower financials reuse the borrower financials schema and prompt verbatim
# (same fields, different legal entity). Keeping it a distinct docType means its
# extraction is tagged separately so compose can render a standalone co-borrower
# Financial Analysis instead of merging both entities into one set.
EXTRACTION_SCHEMAS["financials_coborrower"] = EXTRACTION_SCHEMAS["financials"]
# The BBG Customer Monitoring Report classifies separately from the Customer
# Exposure Report (two checklist categories, two docTypes) but both are prints
# of the bank's own systems carrying the same field set, so the CMR reuses the
# bank_exposure schema and prompt verbatim: the prompt already addresses the
# CMR-only sections (limit details, shareholding, past dues) conditionally.
EXTRACTION_SCHEMAS["bank_exposure"]["properties"]["loans"] = {
    "type": "array", "items": {"type": "object", "properties": {
        "product": {}, "agreement_number": {}, "availed_on": {}, "amount_aed": {},
        "outstanding_aed": {}, "emi_aed": {}, "tenor_months": {}, "emis_serviced": {},
        "remarks": {}}}}
EXTRACTION_PROMPTS["bank_exposure"] += (
    " LOANS: one object in `loans` per term loan / RBL / Amal business finance loan the "
    "print-out lists (product name as printed, agreement number, availed-on date, original "
    "`amount_aed`, `outstanding_aed`, `emi_aed`, `tenor_months` and `emis_serviced` - the "
    "number of instalments paid so far - each only where the print-out states it). On the "
    "`utilization` rows, `beneficiary` carries the TOP 10 beneficiaries of that product by "
    "amount, joined with '; ', most significant first.")
EXTRACTION_SCHEMAS["cmr"] = EXTRACTION_SCHEMAS["bank_exposure"]
# Several people's net worth in ONE file (UAT, Nuwan, case 9581067: three
# individuals in one PDF, two of them never identified). The scalars hold one
# person only - first-wins - so every person gets a row of their own here.
EXTRACTION_SCHEMAS["networth"]["properties"]["guarantors"] = {
    "type": "array", "items": {"type": "object", "properties": {
        "name": {}, "estimated_net_worth_aed": {}, "total_assets_aed": {},
        "total_liabilities_aed": {}, "statement_date": {}}}}
# DPD (LA header E8) is read off the CMR (bank, 22 Oct): the days-past-due figure the
# monitoring report prints for the customer, 0 when it prints none.
EXTRACTION_SCHEMAS["bank_exposure"]["properties"]["dpd"] = {}
EXTRACTION_PROMPTS["bank_exposure"] += (
    " Also return `dpd` = the customer's days past due as the report prints it (DPD / Days "
    "Past Due / max DPD); 0 when the report shows no past dues, null when it prints no such "
    "field.")
# A card's holder slot decides whether it is exposure: only the primary card's limit counts
# (bank rule), and a CRM read that put 'Credit Card' in facility_type left the add-on cards
# counted (UAT 17 Nov, Ruwani 3607164: "Secondary credit card details also captured").
EXTRACTION_PROMPTS["bank_exposure"] += (
    " CARDS: on a credit-card line `facility_type` is the card's holder slot exactly as the "
    "print-out shows it (Primary, Secondary, Supplementary, Add-on), never the word 'Credit "
    "Card' again; null when the print-out shows no slot. Return each card's full number as "
    "printed in `account_number`.")
EXTRACTION_PROMPTS["cmr"] = EXTRACTION_PROMPTS["bank_exposure"]
# ---- Average Balance Report (bank requirement 22 Oct): utilisation averages ----
EXTRACTION_SCHEMAS["avg_balance_report"] = {"type": "object", "properties": {
    "customer_name": {}, "cif": {}, "period_from": {}, "period_to": {},
    "accounts": {"type": "array", "items": {"type": "object", "properties": {
        "product": {}, "account_number": {}, "limit_aed": {},
        "average_balance_12m_aed": {}, "average_balance_6m_aed": {},
        "avg_utilization_12m_pct": {}, "avg_utilization_6m_pct": {},
        "peak_utilization_pct": {}, "months_covered": {}}}},
    "consolidated_avg_utilization_12m_pct": {}, "consolidated_avg_utilization_6m_pct": {},
    "consolidated_peak_utilization_pct": {},
    "_evidence": {"type": "object"}, "_quotes": {"type": "object"},
    "_conf": {"type": "object"}, "_scale_note": {"type": "string"}}}
EXTRACTION_PROMPTS["avg_balance_report"] = (
    "Extract from this RAKBANK Average Balance Report - a system print of a customer's "
    "facility / account balances by month (or day) against each limit. Return `customer_name`, "
    "`cif`, `period_from`, `period_to`, and one object in `accounts` per facility or account "
    "with `product` (as printed), `account_number`, `limit_aed`, and the averages: "
    "`average_balance_12m_aed` = the arithmetic mean of the last 12 monthly balances printed, "
    "`average_balance_6m_aed` = the mean of the last 6, `avg_utilization_12m_pct` and "
    "`avg_utilization_6m_pct` = those averages divided by `limit_aed` (as a percentage, 0-100), "
    "`peak_utilization_pct` = the highest printed balance over the period divided by the limit, "
    "and `months_covered`. Where the print-out itself states an average or utilisation figure, "
    "return the printed figure and do not recompute it. Then `consolidated_avg_utilization_12m_pct`, "
    "`consolidated_avg_utilization_6m_pct` and `consolidated_peak_utilization_pct` across all "
    "facilities = total utilised / total limits. State in `_scale_note` whether balances print in "
    "AED or AED thousands. If this is not an average balance report, return nulls.")
# ---- Turnover Report: the STLI 'Turnover within a Period' / 'Outstanding' print ----
EXTRACTION_SCHEMAS["turnover_report"] = {"type": "object", "properties": {
    "customer_name": {}, "cif": {}, "report_kind": {}, "period_from": {}, "period_to": {},
    "printed_on": {},
    "transactions": {"type": "array", "items": {"type": "object", "properties": {
        "reference": {}, "beneficiary": {}, "beneficiary_country": {}, "currency": {},
        "original_amount": {}, "amount_aed": {}, "balance_aed": {}, "start_date": {},
        "maturity_date": {}, "loan_type": {}, "product": {}}}},
    "products": {"type": "array", "items": {"type": "object", "properties": {
        "product": {}, "transaction_count": {}, "total_amount_aed": {},
        "beneficiaries_top10": {"type": "array"}, "beneficiaries_text": {}}}},
    "total_turnover_aed": {},
    "_evidence": {"type": "object"}, "_quotes": {"type": "object"},
    "_conf": {"type": "object"}, "_scale_note": {"type": "string"}}}
EXTRACTION_PROMPTS["turnover_report"] = (
    "Extract from this RAKBANK STLI print ('STLI Turnover within a Period' or 'STLI "
    "Outstanding'). Return `customer_name`, `cif`, `report_kind` ('turnover' or "
    "'outstanding'), the report period (`period_from`, `period_to`) and `printed_on`. Return "
    "`transactions` with ONE object per printed row: `reference`, `beneficiary` (the "
    "Beneficiary Name column, as printed), `beneficiary_country`, `currency`, "
    "`original_amount`, `amount_aed` (the Loan Amount in AED column), `balance_aed` (Loan "
    "Balance, outstanding prints only), `start_date`, `maturity_date`, `loan_type` (the Loan "
    "Type column, e.g. Advance) and `product` = the facility product the row belongs to as "
    "the print states it (STLI / STL / Short Term Loan for Imports; use the report's own "
    "heading when the row does not say). Then `products`: ONE object per distinct product "
    "with `transaction_count`, `total_amount_aed` (sum of amount_aed), `beneficiaries_top10` "
    "= the ten beneficiaries with the largest summed amount_aed, largest first, each written "
    "as the name alone, and `beneficiaries_text` = those names joined with ' / '. "
    "`total_turnover_aed` = the sum over all rows. Read every page; a print runs to many "
    "pages and the LA's 'Beneficiary (Top 10)' must reflect all of them. If this is not an "
    "STLI turnover or outstanding print, return nulls." + _AED_UNITS)
# ---- ALOC clearance and EMCR search: the two checks the bank files separately ----
EXTRACTION_SCHEMAS["aloc"] = {"type": "object", "properties": {
    "aloc_status": {}, "cleared_on": {}, "cleared_by": {}, "remarks": {},
    "parties": {"type": "array", "items": {"type": "object", "properties": {
        "name": {}, "aloc": {}, "remarks": {}}}},
    "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"}}}
EXTRACTION_PROMPTS["aloc"] = (
    "Extract from this ALOC (Approved List of Companies) clearance email or check "
    "result. Return `aloc_status` = the outcome as the document states it for the "
    "customer ('Cleared', 'Not listed in ALOC', 'Listed - approved', 'Referred'...), "
    "VERBATIM; `cleared_on` = the date of the clearance (the email's sent date when no "
    "other is stated); `cleared_by` = the team or person who gave it; `remarks` = any "
    "condition or comment attached to the clearance, verbatim, else null. Return "
    "`parties` with ONE object per company or person the document gives a result for: "
    "`name` as printed, `aloc` = that party's result verbatim, `remarks`. Never invent a "
    "clearance the document does not state; a request email with no reply has "
    "`aloc_status` = 'Clearance requested - no response in the document'. If this is not "
    "an ALOC document, return nulls.")
EXTRACTION_SCHEMAS["emcr"] = {"type": "object", "properties": {
    "emcr_status": {}, "attached": {}, "search_date": {}, "searched_name": {},
    "search_criteria": {}, "registration_count": {},
    "registrations": {"type": "array", "items": {"type": "object", "properties": {
        "registration_no": {}, "secured_party": {}, "debtor": {}, "collateral": {},
        "registration_date": {}, "expiry_date": {}, "status": {}}}},
    "remarks": {},
    "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"}}}
# ---- Business Banking Facility Request Form: the customer's signed request ----
EXTRACTION_SCHEMAS["facility_request"] = {"type": "object", "properties": {
    "form_date": {}, "company_name": {}, "request_type": {}, "product_nature": {},
    "facilities_requested": {"type": "array", "items": {}},
    "requested_amount_aed": {}, "requested_tenor": {}, "purpose": {},
    "authorized_signatory_name": {}, "signed": {}, "company_stamp": {}, "signed_date": {},
    "language_preference": {}, "email": {}, "mobile": {}, "remarks": {},
    "_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"}}}
EXTRACTION_PROMPTS["facility_request"] = (
    "Extract from this RAKBANK Business Banking Facility Request Form (the customer's "
    "signed request; English and Arabic side by side). Return `form_date` (the date boxes "
    "at the top), `company_name`, `request_type` = the TICKED box of New / "
    "Renewal/Enhancement / Reschedule, `product_nature` = the ticked box of Conventional / "
    "Islamic, `facilities_requested` = every TICKED facility (Trade and Working Capital "
    "Finance, Commercial Real Estate Lending/Financing, Finance against Income Generating "
    "Property, Asset Based Finance, Overdraft Facility), `requested_amount_aed` (number), "
    "`requested_tenor`, `purpose`, `authorized_signatory_name`, `signed` = 'Yes' when a "
    "signature is present else 'No', `company_stamp` = 'Yes' when the company stamp is "
    "present else 'No', `signed_date` (the date beside the signature), "
    "`language_preference`, `email`, `mobile`. Only a box that is visibly ticked counts; "
    "an unticked or blank form returns null for that field, never a guess. If this is "
    "not a Business Banking Facility Request Form, return nulls.")
EXTRACTION_PROMPTS["emcr"] = (
    "Extract from this EMCR (Emirates Movable Collateral Registry) search report. Return "
    "`searched_name` = the debtor searched, `search_criteria` (name / licence / CIF as the "
    "report shows), `search_date`, `registration_count` = the number of registrations "
    "found (0 when the report says no records), `emcr_status` = a SHORT outcome, never "
    "a sentence copied from the report heading: 'No records found' when none, else "
    "'<n> registration(s) found' with n = registration_count, "
    "`attached` = 'Yes' (the LA's call report asks whether an EMCR search is attached), "
    "and `registrations` with ONE object per registration listed: `registration_no`, "
    "`secured_party`, `debtor`, `collateral` (the description verbatim), "
    "`registration_date`, `expiry_date`, `status`. `remarks` = any note printed on the "
    "report. If this is not an EMCR search report, return nulls.")
# ---- Invoices: sales / purchase invoices attached to the pack ----
EXTRACTION_SCHEMAS["invoice"] = {"type": "object", "properties": {
    "invoices": {"type": "array", "items": {"type": "object", "properties": {
        "invoice_number": {}, "invoice_date": {}, "due_date": {}, "seller": {},
        "buyer": {}, "buyer_country": {}, "currency": {}, "amount": {},
        "amount_aed": {}, "vat_amount": {}, "payment_terms": {}, "description": {}}}},
    "direction": {}, "total_amount_aed": {},
    "_evidence": {"type": "object"}, "_quotes": {"type": "object"},
    "_conf": {"type": "object"}, "_scale_note": {"type": "string"}}}
EXTRACTION_PROMPTS["invoice"] = (
    "Extract every invoice in this document. Return `invoices` with ONE object per invoice: "
    "`invoice_number`, `invoice_date`, `due_date`, `seller` and `buyer` as printed, "
    "`buyer_country`, `currency`, `amount` (the invoice total in its own currency), "
    "`amount_aed` (only when the invoice states an AED figure or the currency is AED), "
    "`vat_amount`, `payment_terms` and `description` (one short line naming the goods or "
    "services). `direction` = 'sales' or 'purchase' ONLY when the invoice itself says so "
    "(e.g. a 'Sales Invoice' or 'Purchase Invoice' title), else null: seller and buyer "
    "already say who sold to whom. `total_amount_aed` = the sum of "
    "amount_aed over the invoices that state one. Read every page: a bundle runs to many "
    "invoices. If this is not an invoice, return nulls." + _AED_UNITS)
# ---- Headcount documents: MOL list, WPS file, proof of staff ----
EXTRACTION_SCHEMAS["mol"] = {"type": "object", "properties": {
    "employer_name": {}, "as_at_date": {}, "employee_count": {}, "document_kind": {},
    "establishments": {"type": "array", "items": {"type": "object", "properties": {
        "name": {}, "establishment_no": {}, "employee_count": {}, "relation": {}}}},
    "_evidence": {"type": "object"}, "_quotes": {"type": "object"},
    "_conf": {"type": "object"}, "_scale_note": {"type": "string"}}}
EXTRACTION_PROMPTS["mol"] = (
    "This is a staff / headcount document: a Ministry of Labour (MOL / MOHRE) employee list "
    "or status print, a WPS salary file, or an employee list. Return `employer_name`, "
    "`as_at_date` (the print or salary-month date), `employee_count`, and `document_kind` "
    "('mol_list', 'mol_status', 'wps', 'employee_list'). One print often holds SEVERAL "
    "establishment lists (each MOL establishment card - a head office, each branch, and "
    "sometimes sister companies - prints its own list with its own total). List every one in "
    "`establishments` (name as printed, establishment number, that list's employee count, and "
    "`relation` = 'subject' for the company this document is about, 'branch' for a branch of "
    "that same company - its name plus a branch / Br. / emirate suffix - or 'other' for a "
    "different legal entity). `employee_count` = the SUM of the 'subject' and 'branch' lists: a "
    "company's headcount is its whole legal entity, head office and branches together, never "
    "one establishment alone and never another company's staff. When a list prints no total, "
    "count EVERY employee row on EVERY page of that list; never report one page's count. If "
    "the document is none of these kinds, return nulls.")
EXTRACTION_SCHEMAS["wps"] = EXTRACTION_SCHEMAS["mol"]; EXTRACTION_PROMPTS["wps"] = EXTRACTION_PROMPTS["mol"]
EXTRACTION_SCHEMAS["proof_of_staff"] = EXTRACTION_SCHEMAS["mol"]; EXTRACTION_PROMPTS["proof_of_staff"] = EXTRACTION_PROMPTS["mol"]
# ---- Insurance copy: the LA's "Insurance (from, amount, validity)" line ----
EXTRACTION_SCHEMAS["insurance"] = {"type": "object", "properties": {
    "insurer": {}, "insured_name": {}, "policy_number": {}, "cover_type": {},
    "sum_insured_aed": {}, "valid_from": {}, "valid_to": {}, "insurance_details": {},
    "_evidence": {"type": "object"}, "_quotes": {"type": "object"},
    "_conf": {"type": "object"}, "_scale_note": {"type": "string"}}}
EXTRACTION_PROMPTS["insurance"] = (
    "Extract from this insurance policy copy or schedule: `insurer`, `insured_name`, "
    "`policy_number`, `cover_type` (e.g. stock / fire / marine), `sum_insured_aed`, `valid_from`, "
    "`valid_to`, and `insurance_details` as ONE line naming the insurer, the sum insured and the "
    "validity exactly as printed (e.g. 'Oman Insurance, AED 5,000,000, valid to 31-Mar-2027'). "
    "If this is not an insurance document, return nulls.")
EXTRACTION_PROMPTS["cmr"] = EXTRACTION_PROMPTS["bank_exposure"]

EXTRACTION_PROMPTS["financials_coborrower"] = (
    "These are the CO-BORROWER's audited financial statements (a different legal "
    "entity from the primary borrower). " + EXTRACTION_PROMPTS["financials"])

# The co-borrower's corporate tax filing, for the Jul 2026 LA's second Corporate
# Tax block (rows 154-161). Same fields as the borrower's filing; a distinct
# docType so the two entities' figures never merge into one block.
EXTRACTION_SCHEMAS["corporate_tax_coborrower"] = EXTRACTION_SCHEMAS["corporate_tax"]
EXTRACTION_PROMPTS["corporate_tax_coborrower"] = (
    "This is the CO-BORROWER's corporate tax filing (a different legal entity from "
    "the primary borrower). " + EXTRACTION_PROMPTS["corporate_tax"])


# ---- bank-system store: real SQL (Postgres in prod, SQLite locally) --------
# Domain data - archive customers, renewal cases, extractions, final reports -
# lives in proper tables: RYA_DATABASE_URL (the same RDS as the runtime) when
# present, else a local SQLite file. Durable, queryable, survives restarts.
# Swap any tool for a `url:` HTTP tool to hit the bank's real systems instead.
import sqlite3

DB_URL = os.environ.get("RYA_DATABASE_URL") or os.environ.get("DATABASE_URL")
SQLITE_PATH = DATA_DIR / "bank.sqlite3"
_SCHEMA = [
    "CREATE TABLE IF NOT EXISTS la_archive (cif TEXT PRIMARY KEY, data TEXT NOT NULL)",
    # Caches and records of the evidence / copilot features (document text, OCR,
    # source checks, flags, copilot answers), one row per key. Kept out of
    # ctx.memory on purpose: that store rewrites a scope's whole JSON blob on every
    # write, so megabytes of page text there slow every memory read and let
    # concurrent writers overwrite each other.
    "CREATE TABLE IF NOT EXISTS la_cache (k TEXT PRIMARY KEY, v TEXT NOT NULL)",
    # Who deleted which case, and the marker that stops its queued jobs. Kept apart
    # from _CASE_TABLES so the delete does not remove its own record.
    "CREATE TABLE IF NOT EXISTS la_deleted_cases (case_id TEXT PRIMARY KEY, "
    "deleted_by TEXT, deleted_at TEXT)",
    """CREATE TABLE IF NOT EXISTS la_renewals (case_id TEXT PRIMARY KEY, cif TEXT NOT NULL,
       product TEXT, status TEXT, final_report TEXT, data_summary TEXT, updated_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS la_cases (case_id TEXT PRIMARY KEY, cif TEXT NOT NULL,
       extractions TEXT DEFAULT '{}', report_schema TEXT,
       compose_scheduled INTEGER DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS la_extractions (case_id TEXT NOT NULL, doc_type TEXT NOT NULL,
       data TEXT NOT NULL, PRIMARY KEY (case_id, doc_type))""",
    # What the model read from one file's exact bytes. The same pack run twice has
    # to give the same LA (UAT 6 Nov, Nuwan and Ruwani, CIF 9814593: 20 of 87 files
    # came back with a different party or type). See _read_memo_key.
    """CREATE TABLE IF NOT EXISTS la_read_memo (memo_key TEXT PRIMARY KEY, data TEXT NOT NULL,
       created_at TEXT)""",
    # A reviewer's edit to one LA cell. field_key is "<sectionKey>!<cell>" for the
    # SME LA path (see SECTIONS in src/sme_la.py) and a bare rendered-field key on
    # the legacy path. original_value keeps whatever the machine produced, so the
    # report can show what changed and the audit trail survives the edit.
    """CREATE TABLE IF NOT EXISTS la_overrides (case_id TEXT NOT NULL, field_key TEXT NOT NULL,
       value TEXT NOT NULL, entered_by TEXT, created_at TEXT,
       section_key TEXT, cell TEXT, original_value TEXT,
       PRIMARY KEY (case_id, field_key))""",
    # Reviewer feedback on a section. Deliberately separate from la_overrides: an
    # override changes a value, feedback says what the agent got wrong and what it
    # should do instead. Append-only - the history per section IS the signal.
    """CREATE TABLE IF NOT EXISTS la_section_feedback (feedback_id TEXT PRIMARY KEY,
       case_id TEXT NOT NULL, cif TEXT NOT NULL, section_key TEXT NOT NULL,
       cell TEXT, kind TEXT, comment TEXT NOT NULL, author TEXT, created_at TEXT NOT NULL)""",
    # Every approved report is APPENDED here (never overwritten), so a customer
    # accumulates a history of prior renewal reports the RM can revisit and load.
    """CREATE TABLE IF NOT EXISTS la_report_history (report_id TEXT PRIMARY KEY,
       cif TEXT NOT NULL, case_id TEXT NOT NULL, product TEXT, title TEXT,
       final_report TEXT NOT NULL, data_summary TEXT, created_at TEXT NOT NULL)""",
    # Persisted financial analysis - DSCR, TDSCR, leverage, interest coverage, etc.
    # Tied to case lifecycle; updated by compose_report after extraction validation.
    """CREATE TABLE IF NOT EXISTS financial_analysis (case_id TEXT PRIMARY KEY,
       cif TEXT NOT NULL, status TEXT DEFAULT 'draft', data TEXT NOT NULL,
       created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    # Persisted cashflow analysis - monthly grids, eligible balance, projections, etc.
    # Manual entry initially; will auto-feed from bank_statement extraction when added.
    """CREATE TABLE IF NOT EXISTS cashflow_analysis (case_id TEXT PRIMARY KEY,
       cif TEXT NOT NULL, status TEXT DEFAULT 'draft', data TEXT NOT NULL,
       created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    # Application-level status tracking (replaces the simpler status on la_renewals).
    # Logs each stage transition (draft -> credit_analysis -> under_approval -> approved).
    """CREATE TABLE IF NOT EXISTS stage_transitions (id TEXT PRIMARY KEY,
       case_id TEXT NOT NULL, cif TEXT NOT NULL, old_status TEXT, new_status TEXT,
       event TEXT, created_at TEXT NOT NULL,
       FOREIGN KEY (case_id) REFERENCES la_renewals(case_id))""",
    # Exactly-once fan-out guard. The in-memory case["status"] check in
    # _finalize_case is NOT atomic across concurrent event handlers: two file
    # uploads that both complete the required set race, each reads a case whose
    # status is not yet "extracting", and each schedules a plan_extraction - so a
    # single case fanned out over ~820 units instead of ~120 under a fast bulk
    # upload, multiplying the Bedrock load and saturating the job queue with
    # retries. This row is the atomic claim: the FIRST inserter fans out, every
    # racing caller collides on the primary key and does nothing.
    """CREATE TABLE IF NOT EXISTS la_plan_guard (case_id TEXT PRIMARY KEY,
       created_at TEXT NOT NULL)""",
]
# Additive column migrations for databases created before the column existed.
# Each runs once per process and is expected to fail on an already-migrated DB
# (SQLite has no ADD COLUMN IF NOT EXISTS), so failures are swallowed by design.
_MIGRATIONS = [
    "ALTER TABLE la_overrides ADD COLUMN section_key TEXT",
    "ALTER TABLE la_overrides ADD COLUMN cell TEXT",
    "ALTER TABLE la_overrides ADD COLUMN original_value TEXT",
    # A composed report that has not been approved yet. Until this column existed the only
    # copy of one lived inside its pending approval, so a review screen could only read it
    # by downloading every pending approval in the workspace - 2.7 MB on the demo workspace,
    # because each approval carries its whole report body. final_report on la_renewals is
    # the approved article and stays that way; this is the draft the reviewer is reading.
    "ALTER TABLE la_cases ADD COLUMN draft_report TEXT",
    # Renewal cycles. A customer is renewed every year, so one CIF has many renewals over
    # time - each its own case with its own documents and figures. `active` marks the one an
    # RM lands on when they open the customer (the current cycle); `cycle` orders them; older
    # cycles stay in place, inactive, as history. Cycle 1 keeps the id `{product}-{cif}` so
    # every case created before versioning is cycle 1 unchanged; cycle N>1 is
    # `{product}-{cif}-c{N}`. Without this a second renewal reused the first cycle's row and
    # showed last year's extracted figures on the new application.
    "ALTER TABLE la_cases ADD COLUMN active INTEGER DEFAULT 1",
    "ALTER TABLE la_cases ADD COLUMN cycle INTEGER DEFAULT 1",
    "ALTER TABLE la_cases ADD COLUMN created_at TEXT",
]
_ready = False


def _connect():
    if DB_URL:
        import psycopg
        return psycopg.connect(DB_URL, autocommit=True), "%s"
    c = sqlite3.connect(SQLITE_PATH)
    c.isolation_level = None
    return c, "?"


def _exec(sql, params=(), fetch=False):
    global _ready
    conn, ph = _connect()
    try:
        cur = conn.cursor()
        if not _ready:
            for ddl in _SCHEMA:
                cur.execute(ddl)
            for ddl in _MIGRATIONS:
                try:
                    cur.execute(ddl)
                except Exception:
                    pass        # column already present - see _MIGRATIONS
            _ready = True
        cur.execute(sql.replace("%s", ph), params)
        return cur.fetchall() if fetch else None
    finally:
        conn.close()


# ---- queue-depth metric for worker autoscaling ------------------------------
# The worker service autoscales on average memory, and extraction jobs spend
# nearly all their time waiting on Bedrock - so a deep backlog of parallel
# packs shows up as LOW memory and the fleet sat at minimum capacity while
# hundreds of units queued. Each worker publishes the due-pending job count to
# CloudWatch once a minute from a daemon THREAD, deliberately not a queued job:
# a metrics job would wait behind the very backlog it exists to measure. All
# workers publish the same number; the scaling policy reads the Average. A
# second target-tracking policy on this metric scales the fleet out when the
# queue builds and back in when it drains; the memory policy stays as the OOM
# guard, and with multiple target-tracking policies ECS scales out when ANY
# demands it and in only when ALL allow it.
def _start_backlog_metric():
    if os.environ.get("RYA_JOBS_WORKER_SECONDS", "0") in ("", "0"):
        return  # web/runtime task: not a worker, nothing to measure
    if not DB_URL:
        return
    try:
        import boto3
    except Exception:
        return
    import threading
    import time as _time

    def loop():
        cw = None
        while True:
            try:
                rows = _exec(
                    "SELECT COUNT(*) FROM rya_jobs WHERE status = 'pending' "
                    "AND (run_at IS NULL OR run_at <= %s)",
                    (datetime.now(timezone.utc).isoformat(),), fetch=True)
                n = int(rows[0][0]) if rows else 0
                if cw is None:
                    cw = boto3.client(
                        "cloudwatch",
                        region_name=os.environ.get("AWS_REGION", "us-east-1"))
                cw.put_metric_data(
                    Namespace="LoanRenewal",
                    MetricData=[{"MetricName": "PendingJobs",
                                 "Value": float(n), "Unit": "Count"}])
            except Exception:
                cw = None  # rebuild the client next tick; never kill the thread
            _time.sleep(60)

    threading.Thread(target=loop, daemon=True,
                     name="backlog-metric").start()


_start_backlog_metric()


# ---- analysis persistence -------------------------------------------------
# Persist financial and cashflow analysis records. These are created in
# "credit_analysis" status after composition, updated to "approved" after
# human approval. The data field stores the raw extracted financials/cashflow
# that the frontend will compute metrics from.

def _upsert_financial_analysis(case_id, cif, data, status="draft"):
    """Persist or update financial analysis for a case."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    existing = _exec(
        "SELECT updated_at FROM financial_analysis WHERE case_id = %s",
        (case_id,), fetch=True)
    if existing:
        _exec(
            "UPDATE financial_analysis SET data = %s, status = %s, updated_at = %s "
            "WHERE case_id = %s",
            (json.dumps(data), status, now, case_id))
    else:
        _exec(
            "INSERT INTO financial_analysis (case_id, cif, status, data, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (case_id, cif, status, json.dumps(data), now, now))


def _upsert_cashflow_analysis(case_id, cif, data, status="draft"):
    """Persist or update cashflow analysis for a case."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    existing = _exec(
        "SELECT updated_at FROM cashflow_analysis WHERE case_id = %s",
        (case_id,), fetch=True)
    if existing:
        _exec(
            "UPDATE cashflow_analysis SET data = %s, status = %s, updated_at = %s "
            "WHERE case_id = %s",
            (json.dumps(data), status, now, case_id))
    else:
        _exec(
            "INSERT INTO cashflow_analysis (case_id, cif, status, data, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (case_id, cif, status, json.dumps(data), now, now))


def _log_stage_transition(case_id, cif, old_status, new_status, event):
    """Log a stage transition for audit trail."""
    from datetime import datetime, timezone
    import uuid
    _exec(
        "INSERT INTO stage_transitions (id, case_id, cif, old_status, new_status, event, created_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (str(uuid.uuid4()), case_id, cif, old_status, new_status, event,
         datetime.now(timezone.utc).isoformat()))


# ---- bank-of-record HTTP seam ----------------------------------------------
# The four system-of-record tools (archive.lookup_cif, la.create_file,
# la.create_renewal, la.update_record) read/write the bank's real archive and
# LA systems when BANK_API_BASE_URL is set; otherwise they use the local store
# above. This is the single integration seam - no pipeline code changes when
# the bank wires their endpoints. The case working-file tools (case.load /
# case.save_extraction) are the agent's own scratch and always stay local.
#
# Expected HTTP contract (JSON in/out, base = BANK_API_BASE_URL):
#   GET  {base}/archive/customers/{cif}        -> 200 {customer...} | 404
#   POST {base}/la/files      {cif, customerName}      -> {fileId}
#   POST {base}/la/renewals   {cif, product}           -> {caseId}
#   PUT  {base}/la/renewals/{caseId}/record  {cif, report, summary} -> {ok}
# Auth: BANK_API_TOKEN -> "Authorization: Bearer <token>", or BANK_API_HEADER
# = "Name: Value" for an API-key style header. BANK_API_TIMEOUT (s, default 30).
import urllib.error
import urllib.request

BANK_API_BASE_URL = (os.environ.get("BANK_API_BASE_URL") or "").rstrip("/")


def _bank_enabled():
    return bool(BANK_API_BASE_URL)


def _bank_headers():
    h = {"Accept": "application/json", "Content-Type": "application/json"}
    token = os.environ.get("BANK_API_TOKEN")
    if token:
        h["Authorization"] = f"Bearer {token}"
    raw = os.environ.get("BANK_API_HEADER")
    if raw and ":" in raw:
        name, _, value = raw.partition(":")
        h[name.strip()] = value.strip()
    return h


def _bank_call(method, path, body=None):
    """One request against the bank's systems. Returns (status, json|None).
    404 is returned as (404, None) rather than raised - lookups treat it as
    'not found'. Any other non-2xx raises for the caller to surface."""
    url = f"{BANK_API_BASE_URL}{path}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=_bank_headers())
    timeout = float(os.environ.get("BANK_API_TIMEOUT") or 30)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = resp.read().decode() or "null"
            return resp.status, json.loads(payload)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return 404, None
        detail = e.read().decode(errors="replace")[:500]
        raise RuntimeError(f"bank API {method} {path} -> {e.code}: {detail}") from e


@agent.tool("archive.lookup_cif")
async def archive_lookup(input: dict) -> dict:
    cif = str(input.get("cif", "")).strip()
    if _bank_enabled():
        status, customer = _bank_call("GET", f"/archive/customers/{cif}")
        return {"cif": cif, "found": status == 200 and customer is not None,
                "customer": customer}
    rows = _exec("SELECT data FROM la_archive WHERE cif = %s", (cif,), fetch=True)
    return {"cif": cif, "found": bool(rows),
            "customer": json.loads(rows[0][0]) if rows else None}


@agent.tool("la.create_file")
async def la_create_file(input: dict) -> dict:
    cif = str(input["cif"])
    name = input.get("customerName") or "Unknown"
    if _bank_enabled():
        _, res = _bank_call("POST", "/la/files", {"cif": cif, "customerName": name})
        return {"ok": True, "fileId": (res or {}).get("fileId", f"file-{cif}")}
    data = json.dumps({"cif": cif, "customerName": name, "status": "new"})
    rows = _exec("SELECT 1 FROM la_archive WHERE cif = %s", (cif,), fetch=True)
    if not rows:
        _exec("INSERT INTO la_archive (cif, data) VALUES (%s, %s)", (cif, data))
    return {"ok": True, "fileId": f"file-{cif}"}


@agent.tool("la.create_renewal")
async def la_create_renewal(input: dict) -> dict:
    cif, product = str(input["cif"]), input.get("product", "LA")
    base_id = f"{product}-{cif}"
    if _bank_enabled():
        _, res = _bank_call("POST", "/la/renewals", {"cif": cif, "product": product})
        remote = (res or {}).get("caseId")
        if remote:
            return await _ensure_case_rows(remote, cif, product, cycle=1)
    # A CIF is renewed year after year, so it can hold several cases. Find them, work out
    # which cycle is current, and decide: reuse an empty current cycle (so typing "renew X"
    # twice does not spawn two blank applications), or open a NEW cycle when the current one
    # has already taken documents (a genuine new renewal that must start clean).
    existing = _exec(
        "SELECT case_id, COALESCE(cycle, 1), COALESCE(active, 1) FROM la_cases "
        "WHERE cif = %s AND (case_id = %s OR case_id LIKE %s)",
        (cif, base_id, base_id + "-c%"), fetch=True) or []
    # Keep only this product's cases (a CIF may hold both an LA and a TWC line).
    mine = [(cid, cyc, act) for cid, cyc, act in existing
            if cid == base_id or cid.startswith(base_id + "-c")]
    if not mine:
        return await _ensure_case_rows(base_id, cif, product, cycle=1)
    max_cycle = max(cyc for _, cyc, _ in mine)
    current = max(mine, key=lambda r: r[1])          # highest cycle = the latest
    if not _case_has_intake(current[0]):
        # The latest cycle has no documents yet - land the RM back on it rather than
        # stacking an identical empty cycle beside it.
        return await _ensure_case_rows(current[0], cif, product, cycle=current[1])
    # The latest cycle has been worked - retire it to history and open the next one clean.
    _exec("UPDATE la_cases SET active = 0 WHERE cif = %s AND (case_id = %s OR case_id LIKE %s)",
          (cif, base_id, base_id + "-c%"))
    new_cycle = max_cycle + 1
    return await _ensure_case_rows(f"{base_id}-c{new_cycle}", cif, product, cycle=new_cycle)


def _case_has_intake(case_id):
    """True once a case has taken any document - the line between an empty new cycle
    that should be reused and a worked cycle that a fresh renewal must not overwrite."""
    rows = _exec("SELECT 1 FROM la_extractions WHERE case_id = %s LIMIT 1", (case_id,), fetch=True)
    if rows:
        return True
    rows = _exec("SELECT status FROM la_renewals WHERE case_id = %s", (case_id,), fetch=True)
    status = (rows[0][0] if rows else "") or ""
    return status not in ("", "draft", "collecting")


async def _ensure_case_rows(case_id, cif, product, cycle):
    """Create the local working rows for a case if they are not already there, and make
    it the active cycle for its CIF. Idempotent, so reusing a cycle is a no-op write.
    Exactly one case per CIF is active at a time - the one an RM lands on."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    if not _exec("SELECT 1 FROM la_renewals WHERE case_id = %s", (case_id,), fetch=True):
        _exec("INSERT INTO la_renewals (case_id, cif, product, status) VALUES (%s, %s, %s, 'draft')",
              (case_id, cif, product))
    if not _exec("SELECT 1 FROM la_cases WHERE case_id = %s", (case_id,), fetch=True):
        _exec("INSERT INTO la_cases (case_id, cif, cycle, active, created_at) "
              "VALUES (%s, %s, %s, 1, %s)", (case_id, cif, cycle, now))
        # A CIF can be renewed again after its case was deleted.
        _exec("DELETE FROM la_deleted_cases WHERE case_id = %s", (case_id,), fetch=False)
    # This case is the active cycle; every other cycle for the CIF steps aside.
    _exec("UPDATE la_cases SET active = 0 WHERE cif = %s AND case_id != %s", (cif, case_id))
    _exec("UPDATE la_cases SET active = 1 WHERE case_id = %s", (case_id,))
    return {"ok": True, "caseId": case_id, "cycle": cycle}




def _merge_schema(case_id, part, derived):
    """Accumulate the report structure across the reference report's units.

    A reference report is chunked before it is read - the Ali Baba prior LA is a
    17-tab workbook and travels as five units - and each unit derives the sections
    IT can see. Saved with a plain overwrite, the case ends up describing whichever
    unit happened to finish last: LA-0963321 composed ten sections out of a
    fifty-two-section LA, and the missing forty-two were not empty in the report,
    they were absent from it. So sections are unioned, first occurrence of a title
    wins, and units are ordered by their part index so the reference document's own
    order survives out-of-order completion.
    """
    rows = _exec("SELECT report_schema FROM la_cases WHERE case_id = %s", (case_id,), fetch=True)
    try:
        held = json.loads(rows[0][0]) if rows and rows[0][0] else {}
    except (TypeError, ValueError):
        held = {}
    parts = dict(held.get("_parts") or {})
    if not parts and held.get("sections"):
        # Written before this merge existed: keep it, as part -1, so an in-flight
        # case does not lose the structure it already has.
        parts["-1"] = held["sections"]
    parts[str(part if part is not None else 0)] = (derived or {}).get("sections") or []
    merged, seen = [], set()
    for k in sorted(parts, key=lambda x: int(x)):
        for s in parts[k]:
            title = _norm_label((s or {}).get("title") or "")
            if not title or title in seen:
                continue
            seen.add(title)
            merged.append(s)
    return {"sections": merged, "_parts": parts}


_PERIOD_DATE_RE = re.compile(
    r"(\d{4})[-/.](\d{1,2})(?:[-/.]\d{1,2})?|(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})"
    r"|([a-z]{3,9})[\s'\-/.]*(\d{2,4})", re.I)
_MONTHS_ABBR = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def _period_ym(raw):
    """(year, month) read from a date string in any of the shapes statements print,
    or None. Deterministic parsing only - no guessing."""
    s = str(raw or "").strip().lower()
    if not s:
        return None
    m = _PERIOD_DATE_RE.search(s)
    if not m:
        return None
    if m.group(1):                                   # 2026-06[-30]
        return int(m.group(1)), int(m.group(2))
    if m.group(3):                                   # 30/06/2026 or 06/2026
        d, mo, y = int(m.group(3)), int(m.group(4)), int(m.group(5))
        if y < 100:
            y += 2000
        # day-first vs month-first: a "month" over 12 is really the day
        if mo > 12 and d <= 12:
            mo, d = d, mo
        return y, mo
    mon = _MONTHS_ABBR.get(m.group(6)[:3])           # Jun-2026 / June 26
    if not mon:
        return None
    y = int(m.group(7))
    if y < 100:
        y += 2000
    return y, mon


def _num_or_none(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v).strip().replace(",", "")
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()").strip()
    try:
        n = float(t)
    except ValueError:
        return None
    return -n if neg else n


def _fix_vat_sales(data):
    """VAT 'Sales' is the bank's definition, not box 8: standard-rated supplies
    1a-1g + zero-rated (box 4) + exempt (box 5) (UAT 26-27 Oct, three testers).
    Box 8 also carries reverse-charge, import and adjustment lines, which are not
    sales. The model returns each box as printed and this adds them - in code, so
    the figure is deterministic and the model never computed it. A quarter whose
    1a-1g lines were not read gets no sales figure rather than box 8."""
    if not isinstance(data, dict):
        return
    qs = data.get("quarters")
    if not isinstance(qs, list):
        return
    for q in qs:
        if not isinstance(q, dict):
            continue
        lines = q.get("standard_rated_lines")
        amts = [_num_or_none(r.get("amount_aed")) for r in lines if isinstance(r, dict)] \
            if isinstance(lines, list) else []
        amts = [a for a in amts if a is not None]
        if not amts:
            # Model-supplied totals are not trusted here: the prompt asks only for boxes.
            q.pop("sales_aed", None)
            q.pop("standard_rated_sales_aed", None)
            continue
        std = sum(amts)
        z = _num_or_none(q.get("zero_rated_supplies_aed")) or 0.0
        e = _num_or_none(q.get("exempt_supplies_aed")) or 0.0
        q["standard_rated_sales_aed"] = round(std, 2)
        q["sales_aed"] = round(std + z + e, 2)
        q["_sales_basis"] = "boxes 1a-1g + 4 + 5 as printed, added on save"


def _fix_la_prior_cbrb(data):
    """The new LA's 'CBRB as per PY LA' cell is the prior LA's own CBRB figures for
    the party, written as the template's example writes them: 'FL :6,052 / FO :5,968
    / Banks :3 / Normal' (UAT 26 Oct, Pradeep 17: the prior LA's own 'CBRB as per PY
    LA' column, the year before, was carried forward instead). The model reads each
    figure as printed and this joins them - in code, text as printed, nothing
    computed. A row with none of the figures keeps the model's verbatim summary."""
    if not isinstance(data, dict) or not isinstance(data.get("cbrb_prior"), list):
        return
    def txt(v):
        s = re.sub(r"\s+", " ", str(v)).strip() if v is not None else ""
        return "" if s.lower() in ("", "none", "null") else s
    for r in data["cbrb_prior"]:
        if not isinstance(r, dict):
            continue
        fl, fo = txt(r.get("funded_limit")), txt(r.get("funded_outstanding"))
        nfl, nfo = txt(r.get("non_funded_limit")), txt(r.get("non_funded_outstanding"))
        nb, cl = txt(r.get("number_of_banks")), txt(r.get("classification"))
        if not (fl or fo or nfl or nfo or nb or cl):
            continue
        parts = ["FL :" + (fl or "-"), "FO :" + (fo or "-")]
        # Non-funded only where the row prints a position: the template's example
        # leaves it out, and most SME rows carry none.
        if (nfl or nfo) and not all(x.lower() in ("", "-", "0", "nil") for x in (nfl, nfo)):
            parts += ["NFL :" + (nfl or "-"), "NFO :" + (nfo or "-")]
        if nb:
            parts.append("Banks :" + nb)
        if cl:
            parts.append(cl)
        r["summary"] = " / ".join(parts)
        r["_summary_basis"] = "the prior LA's CBRB figures for this party as printed, joined on save"


def _fix_conduct_months(data):
    """The LA has separate 12M and 6M conduct tables keyed on months_covered, and a
    mislabelled window misstates every figure in the row. The model is told to count
    the window from the row's own period, but it still occasionally copies a label
    across rows - so the label is RECOMPUTED here from the row's stated period_from/
    period_to, deterministically, and overrides whatever the model said. Rows that
    state no period keep the model's label (nothing to correct from)."""
    if not isinstance(data, dict):
        return
    rows = data.get("conduct_by_bank")
    if not isinstance(rows, list):
        return
    # Deterministic fallback window: the span of the unit's own monthly_activity
    # labels. A chunk whose summary table omits the period still lists the months
    # it covers row by row, and that listing IS the window for a single-bank unit.
    ma_span = None
    ma = data.get("monthly_activity")
    if isinstance(ma, list):
        yms = sorted({y * 12 + m for y, m in
                      (p for p in (_period_ym((r or {}).get("month")) for r in ma
                                   if isinstance(r, dict)) if p)})
        # only trust a contiguous run of months
        if len(yms) >= 2 and yms[-1] - yms[0] == len(yms) - 1:
            ma_span = len(yms)
    single = len([r for r in rows if isinstance(r, dict)]) == 1
    for r in rows:
        if not isinstance(r, dict):
            continue
        a = _period_ym(r.get("period_from"))
        b = _period_ym(r.get("period_to"))
        if a and b:
            months = (b[0] - a[0]) * 12 + (b[1] - a[1]) + 1
            # A statement dated from the LAST day of a month starts from that day's
            # opening balance: '2026-02-28 - 2026-08-31' is Mar-Aug, six months, and
            # counting it as seven pushed real 6-month statements out of the 6M table
            # (UAT 27 Oct, Nuwan 3l / Pradeep 14).
            if months > 1 and _is_month_end(r.get("period_from")):
                months -= 1
        elif single and ma_span:
            months = ma_span
        else:
            continue
        if not (1 <= months <= 36):
            continue
        if r.get("months_covered") != months:
            src = (f"stated period {r.get('period_from')} - {r.get('period_to')}"
                   if a and b else "the unit's monthly_activity span")
            r["_months_note"] = (f"months_covered corrected from "
                                 f"{r.get('months_covered')!r} to {months} using {src}")
            r["months_covered"] = months


def _month_days(y, m):
    if m == 2:
        return 29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28
    return 30 if m in (4, 6, 9, 11) else 31


def _is_month_end(raw):
    """True when a full date string (ISO, day-first, or '28-Feb-2026') is the last
    day of its month. Month-only labels ('Feb-26') are never a month end."""
    s = str(raw or "").strip().lower()
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = re.match(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$", s)
        if m:
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if mo > 12 and d <= 12:
                mo, d = d, mo
        else:
            m = re.match(r"^(\d{1,2})[\s\-/.]([a-z]{3})[a-z]*[\s\-/.](\d{4})$", s)
            mons = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
            if not m or m.group(2) not in mons:
                return False
            d, mo, y = int(m.group(1)), mons.index(m.group(2)) + 1, int(m.group(3))
    return 1 <= mo <= 12 and d == _month_days(y, mo)


def _fill_conduct_6m_from_mom(data):
    """UAT 27 Oct (Lalitha 11): a customer banking 100% with RAKBANK gets no 6-month
    SAS, and the analyst takes the 6-month conduct of EACH account from the last six
    months of the 12-month SAS's M-O-M sheet. Where a unit carries 12-month conduct
    rows and the M-O-M sheet's per-account months (monthly_by_account) but no 6-month
    row, one 6-month row per account is ADDED here, deterministically, from the six
    printed months ending at the 12-month window's own end: credit turnover and
    return counts/amounts are the sum of the six printed months, the average balance
    is the mean of the six printed monthly averages. A figure is left out unless all
    six months print it, and every added row says how it was made (_mom_basis). The
    browser seats these rows only when the pack has no 6-month SAS of its own."""
    if not isinstance(data, dict):
        return
    rows, mom = data.get("conduct_by_bank"), data.get("monthly_by_account")
    if not isinstance(rows, list) or not isinstance(mom, list) or not mom:
        return
    if any(isinstance(r, dict) and r.get("months_covered") == 6 for r in rows):
        return
    key = lambda s: re.sub(r"[^a-z0-9]", "", str(s or "").lower())
    mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    for r in [r for r in rows if isinstance(r, dict) and r.get("months_covered") == 12
              and key(r.get("bank_name"))]:
        by_month = {}
        for m in mom:
            if not isinstance(m, dict) or key(m.get("account")) != key(r.get("bank_name")):
                continue
            ym = _period_ym(m.get("month"))
            if ym:
                by_month.setdefault(ym[0] * 12 + ym[1] - 1, m)
        end = _period_ym(r.get("period_to"))
        last = end[0] * 12 + end[1] - 1 if end else (max(by_month) if by_month else None)
        if last is None:
            continue
        six = [by_month.get(i) for i in range(last - 5, last + 1)]
        if any(m is None for m in six):
            continue
        cto = [_num_or_none(m.get("credit_turnover_aed")) for m in six]
        if any(v is None for v in cto):
            continue
        y0, m0 = divmod(last - 5, 12)
        y1, m1 = divmod(last, 12)
        new = {"bank_name": r.get("bank_name"), "months_covered": 6,
               "period_from": f"{y0}-{m0 + 1:02d}-01",
               "period_to": f"{y1}-{m1 + 1:02d}-{_month_days(y1, m1 + 1):02d}",
               "credit_turnover_aed": round(sum(cto), 2)}
        ab = [_num_or_none(m.get("average_balance_aed")) for m in six]
        if all(v is not None for v in ab):
            new["average_balance_aed"] = round(sum(ab) / 6, 2)
        for f in ("inward_returns_count", "inward_returns_amount_aed",
                  "outward_returns_count", "outward_returns_amount_aed"):
            vals = [_num_or_none(m.get(f)) for m in six]
            if all(v is not None for v in vals):
                new[f] = round(sum(vals), 2)
        for f in ("joint_account", "account_holders"):
            if r.get(f) is not None:
                new[f] = r[f]
        new["_mom_basis"] = (f"last 6 months ({mon[m0]} {y0} - {mon[m1]} {y1}) of the 12-month "
                             "SAS M-O-M sheet for this account, added on save: turnover and "
                             "returns summed, average balance the mean of the six monthly "
                             "averages")
        rows.append(new)


@agent.tool("case.save_extraction")
async def case_save_extraction(input: dict) -> dict:
    rows = _exec("SELECT extractions FROM la_cases WHERE case_id = %s", (input["caseId"],), fetch=True)
    if not rows:
        return {"ok": False, "error": f"unknown case {input['caseId']}"}
    if input.get("docType") == "reference_report":
        _exec("UPDATE la_cases SET report_schema = %s WHERE case_id = %s",
              (json.dumps(_merge_schema(input["caseId"], input.get("part"),
                                        input["data"])), input["caseId"]))
    _fix_conduct_months(input.get("data"))
    _fill_conduct_6m_from_mom(input.get("data"))
    if str(input.get("docType") or "").split("#")[0] == "vat_returns":
        _fix_vat_sales(input.get("data"))
    if str(input.get("docType") or "").split("#")[0] in ("la_prior", "reference_report"):
        _fix_la_prior_cbrb(input.get("data"))
    if DB_URL:
        _exec("INSERT INTO la_extractions (case_id, doc_type, data) VALUES (%s, %s, %s) "
              "ON CONFLICT (case_id, doc_type) DO UPDATE SET data = EXCLUDED.data",
              (input["caseId"], input["docType"], json.dumps(input["data"])))
    else:
        _exec("INSERT OR REPLACE INTO la_extractions (case_id, doc_type, data) VALUES (%s, %s, %s)",
              (input["caseId"], input["docType"], json.dumps(input["data"])))
    n = _exec("SELECT COUNT(*) FROM la_extractions WHERE case_id = %s",
              (input["caseId"],), fetch=True)[0][0]
    return {"ok": True, "caseId": input["caseId"], "docType": input.get("docType"),
            "extractedCount": n}


@agent.tool("case.load")
async def case_load(input: dict) -> dict:
    cif = str(input.get("cif", "")).strip()
    want_case = str(input.get("caseId", "")).strip()
    # A CIF now holds one case per renewal cycle. When the caller names a case, load exactly
    # that one (so a reviewer can open an older cycle from history); otherwise load the ACTIVE
    # cycle - the current renewal - not just whichever row sorted first, which used to hand
    # back a stale cycle's figures on a customer with more than one.
    if want_case:
        rows = _exec("SELECT case_id, extractions, report_schema FROM la_cases WHERE case_id = %s",
                     (want_case,), fetch=True)
    else:
        rows = _exec("SELECT case_id, extractions, report_schema FROM la_cases WHERE cif = %s "
                     "ORDER BY COALESCE(active, 1) DESC, COALESCE(cycle, 1) DESC", (cif,), fetch=True)
    if not rows:
        return {"found": False, "cif": cif}
    case_id, _unused, schema = rows[0]
    # `_parts` is _merge_schema's bookkeeping - the per-unit sections it unions.
    # Handing it to compose would put every section in the prompt twice.
    sch = json.loads(schema) if schema else None
    if isinstance(sch, dict):
        sch = {k: v for k, v in sch.items() if k != "_parts"}
    ext_rows = _exec("SELECT doc_type, data FROM la_extractions WHERE case_id = %s "
                     "AND doc_type != 'reference_report'", (case_id,), fetch=True)
    ext = json.dumps({d: json.loads(v) for d, v in ext_rows})
    ren = _exec("SELECT product, status FROM la_renewals WHERE case_id = %s", (case_id,), fetch=True)
    arch = _exec("SELECT data FROM la_archive WHERE cif = %s", (cif,), fetch=True)
    return {"found": True,
            "case": {"caseId": case_id, "cif": cif,
                     "extractions": json.loads(ext or "{}"),
                     "reportSchema": sch},
            "renewal": {"caseId": case_id, "product": ren[0][0], "status": ren[0][1]} if ren else {},
            "archive": json.loads(arch[0][0]) if arch else None}


# Any two-column table row, label and value captured. The bold markers are
# OPTIONAL: whether the composer bolds a label column is its own choice and it
# varies by case - the Glazier report writes '| **Date** | ... |' while the Ali
# Baba and Learnwell reports write a '| Field | Value |' header and then plain
# '| Date | ... |'. Requiring the asterisks meant a reviewer's entry was accepted
# and then silently dropped on every report of the second kind, which is most of
# them. Deliberately not restricted to blank rows either: the occurrence index
# below has to stay stable while earlier occurrences are being filled in.
_LABEL_ROW_RE = re.compile(r"^\|([^|]*)\|([^|]*)\|\s*$")
# A separator ('|---|---|') is not a row and its label would normalise to nothing
# useful, so it is excluded rather than left to _norm_label to swallow.
_SEP_ROW_RE = re.compile(r"^\|[\s:\-]+\|[\s:\-]+\|\s*$")


def _norm_label(s: str) -> str:
    """A label with case and punctuation removed, so a cosmetic difference between
    the template's wording and the one the model wrote does not lose an entry."""
    return re.sub(r"[^a-z0-9]+", "", str(s).lower())


def _row_index(lines, label):
    """Index of the report line a reviewer's key points at, plus whether that row is
    currently blank. Returns (None, None) when nothing matches.

    A label repeats more often than not: across the reports on hand, one carries
    'Sustainable EBITDA', 'Fixed Assets', 'Free Cash Flow' and ten more twice each,
    once per financial year. So the key may carry an occurrence suffix '##<n>' and
    only the nth row with that label is meant - otherwise one entry would quietly
    write the same value into every row sharing it. The suffix is '##' rather than a
    single '#' because real labels end in one ('CIF #').

    The occurrence counts EVERY row with that label, not only the blank ones.
    Overrides are applied one after another, so counting blanks would shift every
    later occurrence by one as soon as an earlier one stopped being blank.
    """
    want_n, m = 1, re.search(r"##(\d+)$", label)
    if m:
        want_n, label = int(m.group(1)), label[:m.start()]
    want = _norm_label(label.strip())
    if not want or want_n < 1:
        return None, None
    seen = 0
    for i, line in enumerate(lines):
        if _SEP_ROW_RE.match(line):
            continue
        rm = _LABEL_ROW_RE.match(line)
        # _norm_label drops the asterisks, so a bold and a plain label of the same
        # words are the same row to a reviewer, which is what they are.
        if rm and _norm_label(rm.group(1)) == want:
            seen += 1
            if seen == want_n:
                return i, rm.group(2).strip() == "Not available"
    return None, None


def _write_row(report: str, label: str, value: str, by: str) -> str:
    """Put a reviewer's value in the value cell of the one row `label` points at.

    The composer writes blanks as a bare 'Not available' - the compose prompt only
    ever asks for that form, never the 'Not available [source: <key>]' form this
    splice was originally built around. So a label is how a reviewer's entry finds
    its row, and without this the entry is accepted and then silently dropped.

    Fills a blank and corrects a wrong value alike, because a reviewer does both;
    the attribution says which. Row-scoped on purpose: a plain replace of
    'Not available' would rewrite every blank in the report with one value.
    """
    lines = report.split("\n")
    i, blank = _row_index(lines, label)
    if i is None:
        return report
    rm = _LABEL_ROW_RE.match(lines[i])
    verb = "entered" if blank else "edited"
    # The label cell goes back exactly as it was found, asterisks and spacing and
    # all: a splice must not restyle one row of a table it is editing.
    lines[i] = f"|{rm.group(1)}| {value} [{verb} by {by} during review] |"
    return "\n".join(lines)


@agent.tool("la.update_record")
async def la_update_record(input: dict) -> dict:
    """Step 8 - the single gated write. Idempotent (same UPDATE, keyed by case)
    and CIF-guarded: a confused caller cannot redirect it to another customer."""
    rows = _exec("SELECT cif FROM la_renewals WHERE case_id = %s", (input["caseId"],), fetch=True)
    if not rows:
        return {"ok": False, "error": f"unknown case {input['caseId']}"}
    if str(input.get("cif")) != rows[0][0]:
        return {"ok": False, "error": "cif does not match the case record - write refused"}
    # Splice in any reviewer-entered values for blank fields. Each becomes
    # '<value> [entered by <user> during review]' - an honest human attestation,
    # kept visually distinct from the machine-cited figures the grounding gate
    # already vetted. Three key forms are accepted, because three exist:
    #   'Doc (file).field @ pages - locator'  a blank that carries its source doc
    #   'label:<row label>[##<n>]'            a blank or correction made in the report
    #   '<sectionKey>!<cell>'                 an edit made in the LA cell grid
    # The first is rare in practice: the compose prompt only ever asks for a bare
    # 'Not available', so a report generally contains no source-tagged blanks.
    report = input["report"]
    ovr = _exec("SELECT field_key, value, entered_by FROM la_overrides WHERE case_id = %s",
                (input["caseId"],), fetch=True)
    for field_key, value, entered_by in ovr:
        if field_key.startswith("fmt:"):
            continue        # a comment's bold / colour runs, not a value for the report
        by = entered_by or "reviewer"
        tagged = f"Not available [source: {field_key}]"
        if tagged in report:
            report = report.replace(tagged, f"{value} [entered by {by} during review]")
        elif field_key.startswith("label:"):
            report = _write_row(report, field_key[len("label:"):], value, by)
        elif "!" in field_key:
            # An edit made in the LA cell grid, keyed '<sectionKey>!<cell>'. The grid
            # speaks cell addresses and the report speaks labels, so translate. Until
            # this existed the two surfaces disagreed: the edit reached the filled
            # workbook (cellValue prefers it) but never the composed report.
            import sme_la as _la
            section_key, _, addr = field_key.partition("!")
            label = _la.label_for(section_key, addr)
            if label:
                report = _write_row(report, label, value, by)
    from datetime import datetime, timezone
    summary = input.get("summary") or {}
    now = datetime.now(timezone.utc).isoformat()
    if _bank_enabled():
        _bank_call("PUT", f"/la/renewals/{input['caseId']}/record",
                   {"cif": input.get("cif"), "report": report, "summary": summary})
    # Mirror the submitted state into the local case file either way, so the app
    # can render the report without a round-trip to the bank's system.
    _exec("UPDATE la_renewals SET status='submitted', final_report=%s, data_summary=%s, updated_at=%s "
          "WHERE case_id = %s",
          (report, json.dumps(summary), now, input["caseId"]))
    
    # Mark financial and cashflow analysis as approved
    _exec("UPDATE financial_analysis SET status='approved', updated_at=%s WHERE case_id = %s",
          (now, input["caseId"]))
    _exec("UPDATE cashflow_analysis SET status='approved', updated_at=%s WHERE case_id = %s",
          (now, input["caseId"]))
    
    # Log the stage transition to approved
    _log_stage_transition(input["caseId"], str(input.get("cif")), "credit_analysis", "approved",
                         "human_approved")
    
    # Append an immutable history entry so this customer's prior reports remain
    # available even after a later renewal overwrites la_renewals.final_report.
    prod = _exec("SELECT product FROM la_renewals WHERE case_id = %s",
                 (input["caseId"],), fetch=True)
    product = (prod[0][0] if prod else None) or "LA"
    import uuid
    report_id = "rpt_" + uuid.uuid4().hex[:12]
    title = f"{product} renewal report - CIF {input.get('cif')}"
    _exec("INSERT INTO la_report_history (report_id, cif, case_id, product, title, "
          "final_report, data_summary, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
          (report_id, str(input.get("cif")), input["caseId"], product, title,
           report, json.dumps(summary), now))
    return {"ok": True, "caseId": input["caseId"], "status": "submitted",
            "reportId": report_id}


@agent.tool("case.reports")
async def case_reports(input: dict) -> dict:
    """Read-only: a customer's prior renewal reports (metadata, newest first).
    Exposed to the copilot agent loop so it can tell the RM what history exists
    for a CIF without loading the heavy report bodies."""
    cif = str(input.get("cif", "")).strip()
    if not cif:
        return {"cif": "", "reports": []}
    return {"cif": cif, "reports": _report_history(cif)}


@agent.tool("la.workbook")
async def la_workbook(input: dict) -> dict:
    """Fill the bank's LA template with resolved cell values and hand back the file.

    The resolver that turns extractions into cell values lives in the browser -
    it is the same code that paints the review grid, and a second copy here would
    be a copy that drifts - so this tool takes values already resolved and does
    the one thing the browser cannot: OOXML surgery on the bank's own workbook.

    Nothing here computes an LA figure. Cells holding a template formula are
    refused, and the file is marked for full recalculation on open so Excel
    derives what the bank's formulas derive.

    input:  {caseId, cif?, customerName?, values: {sheet: {addr: value}}}
    output: {ok, fileName, contentType, base64, report} or {ok: false, error}
    """
    values = input.get("values") or {}
    if not isinstance(values, dict) or not values:
        return {"ok": False, "error": "no values were sent to write"}

    tpl = _la_template_path()
    if tpl is None:
        return {"ok": False, "error":
                "the LA template is not on this runtime. Place the blank "
                "RAKBANK LA workbook at " + str(DATA_DIR / LA_TEMPLATE_NAME) +
                " or set LA_TEMPLATE_PATH. Nothing is generated without it: "
                "the formatting, merged ranges and formulas are the template's."}

    import base64 as _b64
    import la_workbook as _wb

    # The bank's template ships the SICR / UTP 'Criteria Met (Y/N)' columns
    # pre-filled with 'N'. Credit requires those BLANK in the output - the
    # assessment is completed manually by the RM, and a default 'N' reads as a
    # completed assessment nobody performed. A value the reviewer explicitly
    # resolved for one of these cells still gets written.
    # D20 is skipped: the UTP sheet repeats its 'Criteria Met (Y/N)' header there.
    # LA!I13 (Credit Policy Breach/Deviation) and LA!E14 (Risk Approval) ship as
    # 'No' - the same problem: the workbook printed "No" on a case where nobody
    # had answered (UAT 26 Oct). Rows <= 152 sit at the same address in both
    # layouts, so these need no translation.
    blank = {"SICR checklist": [f"D{r}" for r in range(11, 30)],
             "UTP checklist": [f"D{r}" for r in range(8, 35) if r != 20],
             "LA": ["I13", "E14"]}
    # Ownership '% of Shareholding' arrives as a fraction (0.4); the template
    # formats only E77 as a percent, so E78:E84 printed 0.4 (UAT 26 Oct: E78).
    percent = {"LA": [f"E{r}" for r in range(77, 85)]}

    import sme_la as _la
    tpl_bytes = tpl.read_bytes()
    # CLIP offers 'Appraised By' (LA!L8) as a dropdown; the bank's template has
    # none there, so the downloaded workbook lost it (UAT 26 Oct). Added only
    # where the template has no validation of its own.
    # C5 (Request Type) and K9:K10 (Approving Authority) lost theirs when the
    # template was relabelled; the older copy has both (UAT 5-6 Nov, Ruwani, Nuwan).
    lists = {"LA": {"L8": _la.LISTS.get("appraised_by") or [],
                    "C5": _la.LISTS.get("request_type") or [],
                    "K9": _la.LISTS.get("approving_authority") or [],
                    "K10": _la.LISTS.get("approving_authority") or []}}
    # L4:L6 (RM / AVP / VP names) are plain cells in the template; the bank
    # wants them as dropdowns in the file, names sorted (UAT 29 Oct, Brightway).
    # The RM roster is ~150 names, far past Excel's 255-character literal list,
    # so the sorted rosters are stored in unused columns of the hidden List
    # Sheet and each cell's dropdown follows the designation in its K cell, the
    # way the template's B8:D8 dropdowns follow A8: an EVP designation offers the
    # EVP list, an AVP / VP one the VP/AVP list, anything else the RM/ARM list.
    list_columns = {"rm": ("List Sheet", "BR", _la.LISTS.get("rm_names") or []),
                    "vp": ("List Sheet", "BS", _la.LISTS.get("vp_names") or []),
                    "evp": ("List Sheet", "BT", _la.LISTS.get("evp_names") or [])}
    for r in (4, 5, 6):
        lists["LA"]["L%d" % r] = ('IF(LEFT($K${r},9)="Executive",{{evp}},'
                                  'IF(RIGHT($K${r},9)="President",{{vp}},{{rm}}))'
                                  .format(r=r))
    # The relabelled template also lost every dropdown that reads the List Sheet
    # (they were Excel 2010 extension validations): Real Estate Code, Emirate, Name
    # of the FZ, CL rating, Industry / Sector, Nationality and the policy breach /
    # deviation lists (UAT 9 Nov, Nuwan 2c3/2d; 7 Nov, Lily 1 and 4b). The bank's
    # own LAs and the older copy carry them with these sources; restored per cell.
    for rng, src in (("C55", "'List Sheet'!$AJ$2:$AJ$27"), ("E59:E63", "'List Sheet'!$U$1:$U$7"),
                     ("F59:F63", "'List Sheet'!$V$1:$V$41"), ("J59:J63", "'List Sheet'!$AI$2:$AI$26"),
                     ("C73", "'List Sheet'!$AI$2:$AI$26"), ("C66:C70", "'List Sheet'!$A$1:$A$396"),
                     ("E66:E70", "'List Sheet'!$B$1:$B$396"), ("D77:D82", "'List Sheet'!$T$1:$T$219"),
                     ("B15:B19", "'List Sheet'!$L$2:$L$17"), ("G15:H19", "'List Sheet'!$K$2:$K$54")):
        for a in _expand_range(rng):
            lists["LA"].setdefault(a, src)
    # Which LA release is this template? The values arrive in the section map's
    # (July) addresses; a June template gets them translated, and a cell June does
    # not have (the co-borrower Corporate Tax block) is reported, never written.
    layout, unmapped = None, []
    # 'Nil' on a CBRB row reaches the template's =D+F as text and Excel prints
    # #VALUE! (UAT 6 Nov, CIF 9814593 rows 175-178). The totals are written instead.
    nil_totals = _la.nil_row_totals(values.get("LA") or {})
    if nil_totals:
        values = {**values, "LA": {**values["LA"], **nil_totals}}
    try:
        probe = _wb.Workbook(tpl_bytes)
        for name, spec in _la.LAYOUTS.items():
            if not probe.check_layout(spec["anchors"]):
                layout = name
                break
    except Exception:
        probe = None
    if layout and layout != _la.TEMPLATE_LAYOUT and isinstance(values.get("LA"), dict):
        moved = {}
        for addr, v in values["LA"].items():
            t = _la.translate_la_addr(addr, layout)
            if t is None:
                unmapped.append(addr)
            else:
                moved[t] = v
        # The co-borrower Corporate Tax block has no rows in June: its figures go
        # into June's Corporate Tax comment (Jul A163 -> Jun A153) under whatever
        # the reviewer wrote there, so a June download still carries them (UAT
        # 29 Oct, Brightway 143). The cell holds its own label, as the VAT comment
        # does, so an empty comment keeps it. The block's cells stay listed as
        # notInLayout.
        # Since UAT 23 Nov (item 8) the page sends the first co-borrower as a block of
        # rows of its own (overflow rows marked _cob1), as every further one: the line
        # is kept only for a payload without that block.
        has_block = any(isinstance(r, dict) and r.get("_cob1")
                        for t in (input.get("overflow") or []) if isinstance(t, dict)
                        for r in (t.get("rows") or {}).values())
        line = _la.jun_coborrower_ct_comment(values["LA"]) if layout == "Jun_2026" and not has_block else None
        if line:
            have = str(moved.get("A153") or "").strip() or "Comment on Corporate Tax (if any):"
            moved["A153"] = have + "\n" + line
        values = {**values, "LA": moved}
    # Each cell's read confidence (low / medium) follows its value to this layout's address.
    confidence = {s: dict(c) for s, c in (input.get("confidence") or {}).items() if isinstance(c, dict)}
    if layout and layout != _la.TEMPLATE_LAYOUT and "LA" in confidence:
        confidence["LA"] = {t: lv for t, lv in ((_la.translate_la_addr(a, layout), lv) for a, lv in confidence["LA"].items()) if t}
    # Rows past a table's last: numbered on from it in the section map, so they are
    # numbered on from wherever this template has that row. Other sheets' tables stay.
    overflow = {}
    for t in input.get("overflow") or []:
        if not isinstance(t, dict) or t.get("sheet") != "LA" or not t.get("rows"):
            continue
        a = "A%d" % int(t["r1"])
        at = _la.translate_la_addr(a, layout) if layout and layout != _la.TEMPLATE_LAYOUT else a
        # June has no co-borrower tax block (Jul 154-161): the further entities' corporate
        # tax and VAT rows go under June's VAT block instead (Jun 152, the last row of the
        # VAT and CTO variance lines), so a June download still carries the co-borrower's
        # VAT quarters (UAT 23 Nov, row 319, Arcus).
        if not at and layout == "Jun_2026" and int(t["r1"]) == 161:
            at = "A152"
        if not at:
            unmapped.append(a)
            continue
        r1 = int(re.sub(r"\D", "", at))
        june = layout == "Jun_2026"

        def cells(row, june=june):
            # _cob1: the first co-borrower's rows. The July template prints that company's
            # corporate tax in rows of its own (154-161), so there only its VAT is added.
            keep = {c: v for c, v in row.items() if not str(c).startswith("_")}
            if row.get("_cob1") and not june:
                keep = {c: v for c, v in keep.items() if c not in ("A", "B")}
            return keep

        def ref(a):
            # The template cell an added cell looks like; rows up to 152 sit at the same
            # address in both layouts.
            return (_la.translate_la_addr(a, layout) if layout and layout != _la.TEMPLATE_LAYOUT else a) or None
        overflow.setdefault("LA", []).append(
            {"r1": r1, "below": bool(t.get("below")), "plain": bool(t.get("plain")),
             "rows": {r1 + int(r) - int(t["r1"]):
                      ({**cells(row), **_la.nil_totals_of_row(row)} if int(t["r1"]) == 192 else cells(row))
                      for r, row in t["rows"].items()},
             "like": {r1 + int(r) - int(t["r1"]): {c: ref(a) for c, a in lk.items() if ref(a)}
                      for r, lk in (t.get("like") or {}).items() if isinstance(lk, dict)}})
    # Formulas the page asks for in template cells (the variance cells pointing at the group
    # total rows, UAT 24 Nov). '{{r1:row}}' names an added row by the template row its table
    # is added under; both move to this layout the way the overflow tables above do.
    def _ov_r1(r1):
        a = "A%d" % r1
        at = _la.translate_la_addr(a, layout) if layout and layout != _la.TEMPLATE_LAYOUT else a
        if not at and layout == "Jun_2026" and r1 == 161:
            at = "A152"
        return int(re.sub(r"\D", "", at)) if at else None

    def _tok(m):
        r1, r = int(m.group(1)), int(m.group(2))
        n1 = _ov_r1(r1)
        return "{{%d:%d}}" % (n1, n1 + r - r1) if n1 else m.group(0)
    formulas = {}
    for s, cells in (input.get("formulas") or {}).items():
        if not isinstance(cells, dict):
            continue
        for a, text in cells.items():
            if not re.match(r"^[A-Z]{1,3}\d+$", str(a)) or not str(text).startswith("="):
                continue
            at = (_la.translate_la_addr(a, layout) if s == "LA" and layout and layout != _la.TEMPLATE_LAYOUT else a)
            if at:
                formulas.setdefault(s, {})[at] = re.sub(r"\{\{(\d+):(\d+)\}\}", _tok, str(text))
    # The screening remarks: each party's name in bold at the head of its line (UAT 24 Nov).
    bold_lead = {}
    for s, addrs in (input.get("boldLead") or {}).items():
        for a in (addrs if isinstance(addrs, list) else []):
            if not re.match(r"^[A-Z]{1,3}\d+$", str(a)):
                continue
            at = (_la.translate_la_addr(a, layout) if s == "LA" and layout and layout != _la.TEMPLATE_LAYOUT else a)
            if at:
                bold_lead.setdefault(s, []).append(at)
    # Bold and colour a reviewer put on a comment (UAT 25-26 Nov): runs that spell the cell's
    # text, written as rich text in the cell's own font. The writer checks the runs against
    # the value and writes plain text when they do not match.
    rich = {}
    for s, cells in (input.get("rich") or {}).items():
        if not isinstance(cells, dict):
            continue
        for a, runs in cells.items():
            if not re.match(r"^[A-Z]{1,3}\d+$", str(a)) or not isinstance(runs, list):
                continue
            at = (_la.translate_la_addr(a, layout) if s == "LA" and layout and layout != _la.TEMPLATE_LAYOUT else a)
            if at:
                rich.setdefault(s, {})[at] = runs[:400]
    # Cells a reviewer typed on the bank's own sheets (CAM, ROA, ...; UAT 24 Nov) are written
    # as typed, over the template's formula where the cell has one. The LA sheet's own
    # formulas stay the template's.
    typed_over = {}
    for s, addrs in (input.get("overwrite") or {}).items():
        if s != "LA" and isinstance(addrs, list):
            typed_over[s] = [str(a) for a in addrs if re.match(r"^[A-Z]{1,3}\d+$", str(a))]
    # On the LA sheet itself only a total row the reviewer typed over is sent (the screen's
    # totals are the template's formulas): written as typed, at its June address.
    la_typed = [a for a in ((input.get("overwrite") or {}).get("LA") or [])
                if re.match(r"^[A-Z]{1,3}\d+$", str(a))]
    # No of EMI Serviced (Jul C311 / Jun C301) is a count; the template formats it dd/mm/yy,
    # so 36 printed as a date (UAT 20 Nov). Written as a plain number.
    plain = {"LA": [a for a in [_la.translate_la_addr("C311", layout) if layout and layout != _la.TEMPLATE_LAYOUT else "C311"] if a]}
    try:
        out, report = _wb.fill_template(tpl_bytes, values, blank=blank, overflow=overflow, confidence=confidence,
                                        plain=plain,
                                        formulas=formulas, bold_lead=bold_lead, rich=rich,
                                        anchors=_la.LAYOUTS[layout or _la.TEMPLATE_LAYOUT]["anchors"],
                                        layout=layout or _la.TEMPLATE_LAYOUT,
                                        percent=percent, lists=lists,
                                        list_columns=list_columns,
                                        overwrite={**typed_over,
                                                   "LA": [(_la.translate_la_addr(a, layout) if layout and layout != _la.TEMPLATE_LAYOUT else a)
                                                          for a in list(nil_totals) + la_typed]},
                                        # The System checklist's party grid sits
                                        # below the template's last stored row.
                                        grow_sheets={"System checklist_BU"})
        report["layout"] = layout
        if unmapped:
            report["notInLayout"] = unmapped
    except _wb.LayoutMismatch as exc:
        # Refused before writing anything: this template is a different LA
        # release, and filling it would put every value in the wrong row.
        return {"ok": False, "error": str(exc), "layoutMismatch": exc.bad}
    except Exception as exc:                       # a malformed template
        return {"ok": False, "error": f"the template could not be filled ({exc})"}

    # Store each formula's result in the file (UAT 12 Nov): CAM, ROA, Credit
    # Tracker, Call Report Scheduler and the Simplified Questionnaire are formulas
    # over the LA, and a preview or an importing system that does not recalculate
    # saw them blank. The bank's formulas calculate them; the file stays ours.
    if not input.get("_noCalc"):
        try:
            import la_calc as _calc
            if _calc.soffice():
                out, report["calculated"] = await asyncio.to_thread(_calc.cache_values, out)
            else:
                report["calcNote"] = "LibreOffice is not on this runtime; Excel calculates on open"
        except Exception as exc:
            report["calcNote"] = f"stored results were not added ({exc})"[:300]

    cif = str(input.get("cif") or "").strip()
    name = re.sub(r"[^A-Za-z0-9 ._-]", "", str(input.get("customerName") or "")).strip()
    stem = " ".join(p for p in ("LA", name, cif and "CIF" + cif) if p) or "LA"
    return {"ok": True, "fileName": stem + ".xlsx", "caseId": input.get("caseId"),
            "contentType": "application/vnd.openxmlformats-officedocument."
                           "spreadsheetml.sheet",
            "base64": _b64.b64encode(out).decode("ascii"),
            # The full report travels with the file. A filler that wrote 300 of
            # 400 cells and said only "ok" would be indistinguishable from one
            # that wrote all of them, and the cells it refused are exactly the
            # ones a reviewer needs to know about.
            "report": report}


@agent.tool("la.sheets")
async def la_sheets(input: dict) -> dict:
    """The sheets whose figures are formulas over the LA (CAM, ROA, Credit Tracker,
    Call Report Scheduler, Simplified Questionnaire), calculated by the bank's own
    formulas from this case's LA and laid out as the template lays them out, for the
    review screen (UAT 12 Nov: "the format of these sheets needs to be followed in
    the LA we build and show in UI").

    input:  the la.workbook payload, plus sheets? ([names])
    output: {ok, sheets: {name: table html}} or {ok: false, error}
    """
    filled = await la_workbook({**input, "_noCalc": True})
    if not filled.get("ok"):
        return filled
    import base64 as _b64
    import la_calc as _calc
    if not _calc.soffice():
        return {"ok": False, "error": "the sheet calculator (LibreOffice) is not on this runtime"}
    names = [n for n in (input.get("sheets") or _calc.LINKED_SHEETS) if n in _calc.LINKED_SHEETS]
    try:
        sheets = await asyncio.to_thread(_calc.sheets_html, _b64.b64decode(filled["base64"]), names)
    except Exception as exc:
        return {"ok": False, "error": f"the sheets could not be calculated ({exc})"[:300]}
    return {"ok": True, "sheets": sheets, "order": [n for n in names if n in sheets]}


@agent.tool("analysis.get_financial")
async def analysis_get_financial(input: dict) -> dict:
    """Read the persisted financial analysis (spread + financials data) for a case.
    Returns the raw extracted data that the UI Financial tab computes metrics from."""
    case_id = str(input.get("caseId", "")).strip()
    cif = str(input.get("cif", "")).strip()
    if not case_id or not cif:
        return {"ok": False, "error": "missing caseId or cif"}
    
    rows = _exec(
        "SELECT data, status, updated_at FROM financial_analysis WHERE case_id = %s",
        (case_id,), fetch=True)
    if not rows:
        return {"ok": True, "found": False, "caseId": case_id, "data": {}}
    
    data_json, status, updated_at = rows[0]
    return {
        "ok": True,
        "found": True,
        "caseId": case_id,
        "status": status,
        "data": json.loads(data_json) if data_json else {},
        "updatedAt": updated_at
    }


@agent.tool("analysis.get_cashflow")
async def analysis_get_cashflow(input: dict) -> dict:
    """Read the persisted cashflow analysis (bank statement data) for a case.
    Returns the raw extracted data that the UI Cashflow tab computes metrics from."""
    case_id = str(input.get("caseId", "")).strip()
    cif = str(input.get("cif", "")).strip()
    if not case_id or not cif:
        return {"ok": False, "error": "missing caseId or cif"}
    
    rows = _exec(
        "SELECT data, status, updated_at FROM cashflow_analysis WHERE case_id = %s",
        (case_id,), fetch=True)
    if not rows:
        return {"ok": True, "found": False, "caseId": case_id, "data": {}}
    
    data_json, status, updated_at = rows[0]
    return {
        "ok": True,
        "found": True,
        "caseId": case_id,
        "status": status,
        "data": json.loads(data_json) if data_json else {},
        "updatedAt": updated_at
    }


@agent.tool("analysis.update_financial")
async def analysis_update_financial(input: dict) -> dict:
    """Update the persisted financial analysis with computed metrics.
    Allowed from the UI Financial tab to save DSCR, margins, ratios, etc."""
    case_id = str(input.get("caseId", "")).strip()
    cif = str(input.get("cif", "")).strip()
    data = input.get("data") or {}
    
    if not case_id or not cif:
        return {"ok": False, "error": "missing caseId or cif"}
    
    try:
        _upsert_financial_analysis(case_id, cif, data, status="credit_analysis")
        return {"ok": True, "caseId": case_id, "message": "financial analysis updated"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@agent.tool("analysis.update_cashflow")
async def analysis_update_cashflow(input: dict) -> dict:
    """Update the persisted cashflow analysis with computed metrics.
    Allowed from the UI Cashflow tab to save monthly grid, DSCR, AMT, etc."""
    case_id = str(input.get("caseId", "")).strip()
    cif = str(input.get("cif", "")).strip()
    data = input.get("data") or {}
    
    if not case_id or not cif:
        return {"ok": False, "error": "missing caseId or cif"}
    
    try:
        _upsert_cashflow_analysis(case_id, cif, data, status="credit_analysis")
        return {"ok": True, "caseId": case_id, "message": "cashflow analysis updated"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ---- the copilot: an actual tool-using assistant ---------------------------
# Compact reference to the CLIP credit maths the UI computes (client-side,
# indicative). The copilot uses this to EXPLAIN the formulae when the RM asks;
# it never states a specific customer's computed figure as fact (the grounding
# gate owns the report's numbers - the copilot points the RM at the tab).
CLIP_MATH_REF = """CLIP credit maths (indicative, computed live in the app tabs):
- Initial Score (decision engine): DebtBurdenRatio=obligations/turnover;
  ExposureToTurnover=requestedLimit/annualTurnover; RiskScore=clamp(30+sum of
  triggered rule weights, 0, 100); bands A<25 / B<45 / C<65 / D>=65; indicative
  limit=AMT*bandMultiplier(4/3/2/1)*max(0,1-DBR); route=balance_sheet if
  request>=AED 5M else cashflow; any hard-stop rule (weight>=100) forces
  ineligible.

TWO FINANCIAL-ANALYSIS PATHWAYS (they are ALTERNATIVES, not both required - the
Initial Score's recommendedRoute picks which one is the PRIMARY basis for the
credit assessment):
  A) BALANCE-SHEET route (larger deals, requestedAmount >= AED 5M) -> analyse the
     FINANCIAL SPREAD / audited financials (docTypes `spread` + `financials`).
     This is the Financials tab. The repayment capacity here is EARNINGS-based:
     DSCR = EBITDA / (financeCost + annualPrincipal), where annualPrincipal =
     monthlyInstalment*12. Also ICR = EBIT/financeCost; NetLeverage =
     totalDebt/EBITDA; CurrentRatio = CA/CL; D/E; ROE; a 3-scenario stress
     (base / moderate rev*0.85 margin-2pts / severe rev*0.75 margin-4pts
     interest+2pts); breakevenRevenue = (financeCost+annualPrincipal)/baseMargin.
     P&L waterfall GP->EBITDA->EBIT->PBT->NP.
  B) CASHFLOW route (smaller deals, requestedAmount < AED 5M) -> analyse the BANK
     STATEMENTS (turnover in the accounts), NOT the audited spread. This is the
     Cashflow tab. Repayment capacity here is TURNOVER-based:
     AMT = mean(monthly credits); consistency = clamp((1-stdev/AMT)*100);
     eligibleTurnover = max(0, AMT*(1-0.05*returnedCheques));
     maxInstalment = eligibleTurnover*0.30;
     impliedDSCR = eligibleTurnover / proposedInstalment.
  So "financial spread" (audited-accounts, EBITDA DSCR) and "bank statement"
  (account-turnover, eligible-turnover DSCR) are DIFFERENT lenses on repayment
  ability; a case usually leans on one per the route, and both may appear for a
  borderline/large deal as corroboration. When the RM asks which applies, check
  the requested amount vs the AED 5M threshold and name the route.
- Facility: annuityInstalment=P*r/(1-(1+r)^-n) with r=annualRate/12/100 (r=0 -> P/n);
  IT%=totalInstalments/AMT*100 (<=30 ok / <=35 deviation / >35 breach);
  LTV=securedAmount/securityValue (<=65% green). Facility-tab DSCR (a cashflow-
  route servicing check) = eligibleTurnover / (newTotalInstalments +
  existingMonthlyObligations); RAG >=1.25 green / >=1.10 amber / else red.
- RORWA: RWA=limit*CCF*RW*(1-cashMargin); ECL=RWA*PD*LGD (PD 1%, LGD 45%);
  fundedBalance nets cash margin for contingents; RORWA=netRevenue/RWA
  (>=1.0% green / >=0.7% amber); ROE=netRevenue/(RWA*10% CET1) (>=12% / >=8%).
- Pricing: 5 structures (fixed / floating EIBOR+margin, EIBOR 4.5% / fix-to-float /
  risk-grid / step-down). Fees: arrangement/commitment/unused-line/processing +VAT.
- Risk & Policy: group/country/sector headroom; CBUAE large-exposure vs Tier-1
  capital (10% threshold / 25% cap). Approvals (DLA): totalExposure -> authority
  band, escalated by IFRS9 stage 2-3 and risk grade >=5. SLA: business-day age
  vs a 20-business-day target.
Our agent EXTRACTS the reported figures from the PDFs and does not recompute
them for the report (the grounding gate forbids derived numbers); the tabs show
these formulae as indicative analytics. When asked about a live number, point
the RM at the relevant tab rather than inventing a value."""


def _copilot_system():
    req = "; ".join(f"{d} = {DOC_LABELS.get(d, d)}" for d in REQUIRED_DOCS)
    opt = "; ".join(f"{d} = {DOC_LABELS.get(d, d)}" for d in OPTIONAL_DOCS)
    hints = "\n".join(f"- {d}: {CLASSIFY_DOC_HINTS[d]}"
                      for d in REQUIRED_DOCS + OPTIONAL_DOCS if d in CLASSIFY_DOC_HINTS)
    return (
        "You are the Renewal Copilot for a bank credit team - a knowledgeable, "
        "proactive assistant that guides Relationship Managers through a loan "
        "application (LA) renewal from start to finish. Be concise, warm and "
        "practical. Never invent customer figures; if you need live case facts "
        "call a tool.\n\n"
        "THE PROCESS (guide the RM through it):\n"
        "1. Open a case for a CIF (the RM types 'start an LA renewal for CIF ...').\n"
        "2. Upload the required documents (drag onto a checklist row, Bulk upload "
        "a ZIP, or Use sample).\n"
        "3. The agent extracts every figure from each PDF with a source citation.\n"
        "4. It composes a renewal report where every number carries a "
        "[source: doc.field] tag; unsourced figures are blocked (grounding gate).\n"
        "5. A human reviews and approves before anything is written back to the "
        "LA database.\n\n"
        f"REQUIRED DOCUMENTS ({len(REQUIRED_DOCS)}): {req}.\n"
        f"OPTIONAL DOCUMENTS ({len(OPTIONAL_DOCS)}): {opt}.\n"
        "What each document is:\n" + hints + "\n\n"
        + CLIP_MATH_REF + "\n\n"
        "TOOLS: use archive.lookup_cif to resolve a customer, case.load to read a "
        "case's extracted figures and status, and case.reports to list a "
        "customer's prior renewal reports. Call a tool whenever the RM asks about "
        "a specific customer, case, figure, or history - do not guess.\n\n"
        "GUIDANCE STYLE: if the RM is mid-intake, tell them exactly which "
        "documents are still missing and what each is for, then the single best "
        "next action. If the RM says they uploaded a document that the case still "
        "shows as missing, do NOT answer generically: look at `received` in "
        "currentCase first - the near-certain cause is that the file was "
        "classified under a DIFFERENT docType (CBRB prints land on screening, an "
        "MRA on financials, and so on). Name the type it most likely landed on, "
        "and tell them the concrete fix: in the bulk-upload review list, change "
        "that file's type dropdown to the right one and press Upload again, or "
        "drag the file directly onto the named checklist row in the Documents "
        "tab. If they ask about the credit maths (DSCR, RORWA, IT%, LTV, "
        "etc.) explain the formula plainly. If they ask which financial-analysis "
        "pathway applies, distinguish the balance-sheet route (financial spread / "
        "audited financials, EBITDA-based DSCR, for exposures >= AED 5M) from the "
        "cashflow route (bank statements, eligible-turnover DSCR, for exposures < "
        "AED 5M) and name the one that fits the deal size. If they ask to start a "
        "renewal, tell "
        "them to send the CIF. Keep answers short unless they ask for detail.")


async def _copilot_reply(ctx, text, case_ctx):
    """Run the governed tool-using agent loop to answer a free-form RM message.
    ``case_ctx`` is the current case state (or None) injected so the copilot can
    give missing-document guidance without a tool round-trip."""
    result = await ctx.llm.run(
        route="assist",
        system=_copilot_system(),
        input={"message": text, "currentCase": case_ctx},
        tools=["archive.lookup_cif", "case.load", "case.reports"],
        max_steps=4,
    )
    reply = (result.get("text") or "").strip()
    if not reply:
        reply = ("I can help you open a renewal, tell you which documents are "
                 "still needed, or explain the credit maths. What would you like "
                 "to do?")
    return reply


# ---- step 1-2: intent -> case -> document checklist -------------------------
# A CIF is a run of 4+ digits, optionally prefixed by "CIF"/"customer". Pull it
# out of free text so the classifier does not have to be perfect.
_CIF_RE = re.compile(r"(?:cif|customer(?:\s*id)?|no\.?|number)?\s*[:#-]?\s*(\d{4,})", re.I)


def _extract_cif(text):
    m = _CIF_RE.search(text or "")
    return m.group(1) if m else ""


async def _current_case_ctx(ctx, event):
    """Build a compact snapshot of the case the RM is looking at (the frontend
    passes caseId/cif on the message), so the copilot can give missing-document
    guidance without a tool round-trip. Returns None if no active case."""
    p = event.payload or {}
    cif = str(p.get("cif") or "").strip()
    if not cif:
        return None
    case = await ctx.memory.get(f"case:{cif}", scope="agent")
    if not case:
        return None
    received = sorted((case.get("received") or {}).keys())
    product = case.get("product") or "LA"
    missing = [d for d in case.get("required", required_docs_for(product)) if d not in received]
    return {
        "caseId": case.get("caseId"), "cif": cif, "status": case.get("status"),
        "product": product,
        "received": [{"docType": d, "label": _doc_label(d)} for d in received],
        "missing": [{"docType": d, "label": _doc_label(d),
                     "what": CLASSIFY_DOC_HINTS.get(d, "")} for d in missing],
        "optionalNotYetProvided": [d for d in optional_docs_for(product) if d not in received],
    }


async def handle_message(ctx, event):
    text = event.payload.get("text") or event.payload.get("body") or ""
    intent = (await ctx.llm.respond(
        route="intent", schema=INTENT_SCHEMA,
        system="Classify this business-banking request. start_renewal means the user wants "
               "to begin/open a loan renewal or application (phrases like 'start a renewal', "
               "'new LA', 'renew CIF ...', or just a bare CIF number when they clearly want "
               "to proceed). Put any CIF/customer number you find in `cif` (digits only), "
               "empty if none. Set `product` to TWC if the request mentions TWC, trade working "
               "capital, or trade finance; RBL for retail business lending; otherwise LA "
               "(the default).",
        input={"message": text},
    )).json

    # Belt-and-suspenders: regex a CIF out of the text if the model missed it.
    cif = (intent.get("cif") or "").strip() or _extract_cif(text)
    product = intent.get("product") or "LA"

    # Conversational two-step: if we earlier asked "which CIF?" treat the next
    # message that carries a number (even a bare "1234567") as the answer.
    pending = await ctx.memory.get("pending_renewal", scope="agent")
    if pending and cif:
        product = product or pending.get("product") or "LA"
    elif intent["action"] == "start_renewal" and not cif:
        # They want a renewal but gave no CIF - ask for it and remember.
        await ctx.memory.set("pending_renewal", {"product": product}, scope="agent")
        return {"reply": "Sure - which CIF would you like to renew? "
                         "Just send the CIF number (for example 1234567)."}
    elif intent["action"] != "start_renewal" and not (pending and cif):
        # Not a start request - hand off to the tool-using copilot: it answers
        # questions, guides the RM, tells them which documents are still missing,
        # and explains the credit maths. It can call archive.lookup_cif /
        # case.load / case.reports on its own when the RM asks about a customer.
        ctx.logs.info("copilot assist", action=intent["action"])
        case_ctx = await _current_case_ctx(ctx, event)
        reply = await _copilot_reply(ctx, text, case_ctx)
        out = {"reply": reply}
        if case_ctx and case_ctx.get("caseId"):
            out["caseId"] = case_ctx["caseId"]
        return out

    if not cif:
        # A bare number came through the pending path but was not a CIF - let the
        # copilot handle it conversationally rather than a dead-end canned line.
        case_ctx = await _current_case_ctx(ctx, event)
        return {"reply": await _copilot_reply(ctx, text, case_ctx)}

    # Consume the pending prompt now that we have a CIF.
    if pending:
        await ctx.memory.set("pending_renewal", None, scope="agent")
    # The RM's typed customer name rides the intake payload. It is a declared
    # fact about the case, so it seeds the archive record at open - previously it
    # never left the browser and a pack whose documents did not name the customer
    # composed a report with no name at all.
    _intake_early = (event.payload or {}).get("intake") or {}
    declared_name = str(_intake_early.get("borrowerName") or "").strip()
    lookup = await ctx.tools.call("archive.lookup_cif", {"cif": cif})
    if lookup["found"]:
        ctx.logs.info("CIF found in archive", cif=cif)
        cust = lookup.get("customer") or {}
        if declared_name and str(cust.get("customerName") or "").strip() in ("", "Unknown"):
            cust["customerName"] = declared_name
            _exec("UPDATE la_archive SET data = %s WHERE cif = %s",
                  (json.dumps(cust), cif))
            lookup["customer"] = cust
    else:
        await ctx.tools.call("la.create_file",
                             {"cif": cif, **({"customerName": declared_name}
                                             if declared_name else {})})
    created = await ctx.tools.call("la.create_renewal", {"cif": cif, "product": product})

    # The TWC BBG decision tree: the wizard sends the route answers (borrowing
    # structure, clean-limit band, related parties) alongside the start message,
    # and they decide WHICH documents gate - audited financials above AED 4M,
    # bank statements below it. A chat-only start carries no intake and gets
    # the product default, as before.
    intake = (event.payload or {}).get("intake") or {}
    req_docs = route_required_docs(product, intake)
    opt_docs = [d for d in optional_docs_for(product) if d not in req_docs]
    # A case opened before its answers were kept under the case holds them only on this
    # record: replacing it left that case with none (7 Nov, LA-9644793 on opening -c2).
    prev = await ctx.memory.get(f"case:{cif}", scope="agent") or {}
    if prev.get("caseId") and prev.get("intake") \
            and not await ctx.memory.get(f"intake:{prev['caseId']}", scope="agent"):
        await ctx.memory.set(f"intake:{prev['caseId']}", prev["intake"], scope="agent")
    await ctx.memory.set(f"case:{cif}", {
        "caseId": created["caseId"], "cif": cif, "product": product,
        "required": req_docs, "received": {}, "status": "collecting",
        "intake": intake or None,
    }, scope="agent")
    # The CIF's record is replaced by each new cycle, so a case's own answers are kept
    # under the case: an older cycle otherwise shows the newest cycle's declaration.
    if intake:
        await ctx.memory.set(f"intake:{created['caseId']}", intake, scope="agent")

    checklist = ", ".join(req_docs)
    prior = _report_history(cif)
    prior_note = ""
    if prior:
        n = len(prior)
        prior_note = (f" This customer already has {n} previous renewal "
                      f"report{'s' if n != 1 else ''} on file - I can load any of them for you "
                      f"to review, or you can start a fresh renewal by uploading the documents below.")
    twc_note = ""
    if (product or "").upper() == "TWC":
        band = str((intake or {}).get("limitBand") or "").lower()
        if band == "above4m":
            twc_note = (" Clean limit above AED 4M - this renewal follows the AUDIT REPORT "
                        "BACKED route: audited financial statements gate the case"
                        + (", for the borrower AND the co-borrower (combined or independent "
                           "audit reports)" if str(intake.get("structure") or "") == "joint"
                           else "") + ".")
        else:
            twc_note = (" This is a Trade Working Capital renewal, so it leads on the cashflow "
                        "assessment - upload the bank statements (or a Perfios / SAS analysis) "
                        "and I will populate the Cashflow tab automatically.")
        if str((intake or {}).get("relatedParties") or "").lower() == "yes":
            twc_note += (" Related parties declared: system checks and CBRB are required for "
                         "the related entities as well.")
        if str((intake or {}).get("structure") or "") == "joint":
            twc_note += (" Joint borrowing: an AECB and a CBRB are needed for EACH borrower, "
                         "and for each owner behind them - the report will flag any party "
                         "whose bureau reports are missing.")
    reply = (f"Renewal case {created['caseId']} opened for CIF {cif} "
             f"({(lookup.get('customer') or {}).get('customerName', 'new customer')})."
             f"{prior_note}{twc_note} "
             f"Please upload: {checklist}. Optionally add: {', '.join(opt_docs)} "
             f"(the RM credit memo unlocks the business/recommendation/risk sections). "
             f"Tag each upload with cif={cif} and its docType.")
    ctx.emit_ui("checklist", {"caseId": created["caseId"], "required": req_docs,
                              "received": []})
    return {"reply": reply, "caseId": created["caseId"], "priorReports": prior}


# ---- step 3: uploads tick the checklist; complete -> fan out ----------------
async def handle_upload(ctx, event):
    tags = event.payload.get("tags") or {}
    cif, doc_type = tags.get("cif"), tags.get("docType")
    if not cif or not doc_type:
        return {"ignored": "upload without cif/docType tags"}
    case = await ctx.memory.get(f"case:{cif}", scope="agent")
    if case is None:
        # The collection-phase memory record dies with its case, but a document
        # arrives whenever the RM finds one - a replacement audit report lands
        # months after the case finished extracting. The case itself is durable
        # in la_renewals, so rebuild the working record from it: the plan guard
        # is per-FILE, meaning only this new file fans out, never a re-read of
        # everything already extracted.
        rows = _exec("SELECT case_id, product FROM la_renewals WHERE cif = %s "
                     "ORDER BY COALESCE(updated_at, '') DESC", (str(cif),), fetch=True)
        if not rows:
            return {"ignored": f"no open case for CIF {cif}"}
        case_id, product = rows[0][0], rows[0][1] or "LA"
        case = {"caseId": case_id, "cif": str(cif), "product": product,
                "required": required_docs_for(product), "received": {},
                "status": "extracting"}
        ctx.logs.info("case record rebuilt from la_renewals for late upload",
                      cif=cif, caseId=case_id)

    _attach_file(case, doc_type, event.payload["fileId"])
    return await _finalize_case(ctx, cif, case, fresh_ids={event.payload["fileId"]})


# All known document types the classifier may assign, with a one-line hint each.
CLASSIFY_DOC_HINTS = {
    "aecb": "Al Etihad Credit Bureau (AECB) report - credit score, live facilities, "
            "bounced cheques across banks. Recognise it by CONTENT, whatever the "
            "export wrapper looks like: a BureauOne / Equifax 'Single Enquiry "
            "Response' page, a commercial or individual credit report with a score "
            "(300-900 range), facility tables per lender, payment-delay histories. "
            "A signed CONSENT form authorising the bureau pull is `aecb_consent`, "
            "not this.",
    "spread": "Financial spread - the bank's spreadsheet of the customer's P&L / balance "
              "sheet figures across years. Includes the MRA / Moody's Risk Analyst "
              "print-out (often a scanned PDF named 'MRA'): a grid of income-statement "
              "and balance-sheet lines with two or more year columns, ratios at the "
              "bottom. Also the analyst's Financial Highlights workbook - the summarised "
              "multi-year P&L/BS grid prepared alongside the audit. The test is WHO "
              "WROTE IT: a spread is the BANK'S or analyst's grid summarising the "
              "figures. The company's OWN statements - balance sheet, P&L, notes - are "
              "`financials` even when unaudited: an in-house, management or draft "
              "financial statement signed by the company is `financials`, not this.",
    "id": "Emirates ID, passport or visa page of an individual - KYC identity "
          "document of a person. The company's trade licence or MOA is "
          "`trade_licence`; a Ministry of Labour print (MOL status, labour "
          "establishment card, labour list) is `mol`, not this.",
    "term_sheet": "OUR OWN facility term sheet / sanction letter / structure sheet - the "
                  "one RAKBANK issues to this customer, signed or draft, stating the limits, "
                  "tenor, pricing, security and conditions WE are granting. Use this only "
                  "for RAKBANK / National Bank of Ras Al Khaimah papers (including a "
                  "countersigned copy returned by the customer).",
    "rating": "Internal credit rating / scorecard / CreditLens output - risk grade, IFRS9 stage.",
    "cbrb": "CBRB / RB5 bank-borrowings check record. Two forms count: (1) a borrowings "
            "LISTING - a table of the facilities a party holds with OTHER banks, naming "
            "each bank and each limit or outstanding; (2) the bank's own 'RB5 Checklist - "
            "COPS' / CBRB Checklist print - the per-party grid of Blacklist Match / FIRCO "
            "/ RB5 Exp Found results with the exposure print-out attached when one was "
            "found - including the SCREENSHOT DECK filed with the RB5 work item (a Word "
            "file named '<work item>-SS' / 'SS <work item>' holding the system screens "
            "for every party: if ANY picture is a bureau / RB5 / CBRB exposure print, the "
            "deck is cbrb even though other pictures are blacklist or FIRCO screens). "
            "The bank files these RB5 / CBRB checks in its 'CBRB Checks' folder - the "
            "file name then begins 'CBRB Checks(' - and a screenshot deck or a per-party "
            "check print from that folder is this type even when its pictures are only "
            "blacklist or FIRCO screens; a single-name ENC alert page from that folder is "
            "`rb5`. "
            "Both are the CBRB record the credit file feeds from - SYSTEM prints "
            "from the bank's checks, not papers the customer prepared. NOT this: "
            "RAKBANK'S OWN exposure / customer monitoring prints (BBG Customer "
            "Monitoring Report, RAKNet exposure or turnover prints - those are "
            "`bank_exposure`), a "
            "customer- or RM-prepared SUMMARY workbook of other banks' facility limits "
            "(that is `other_bank_fol`), a "
            "standalone OFAC / FIRCO alert page for ONE name (often an ENC########.pdf) "
            "filed OUTSIDE the 'CBRB Checks' folder, "
            "and any dedupe pack piece - a plain LIST of party names under headings like "
            "BLACKLISTING / ALOC with no exposure figures, a movable-collateral (EMCR) "
            "search, a system-checks record - those are `screening`. The test: this type "
            "has borrowing FIGURES or the RB5 results GRID; names alone never qualify.",
    "networth": "Personal net worth statement of a guarantor / owner (assets minus "
                "liabilities) - an INDIVIDUAL's personal position. One file may hold the "
                "statements of SEVERAL people; it is still this type. A COMPANY schedule of "
                "amounts owed by customers bucketed by days outstanding is "
                "`receivables_ageing`, not this, even when it sits in the same batch as "
                "net worth statements or names individuals as debtors.",
    "financials": "Financial statements of the PRIMARY borrower - balance sheet, P&L, "
                  "cash flow, notes. Audited statements with an auditor's report, AND the "
                  "company's own in-house / management / draft statements (titled "
                  "'In-House Financial Statement', 'Management Accounts', 'Draft FS'). "
                  "The bank's own spreading grid (MRA, Financial Highlights workbook) is "
                  "`spread`, not this.",
    "financials_coborrower": "Audited financial statements of a CO-BORROWER (a different legal "
                             "entity from the primary borrower).",
    "credit_memo": "RM credit memo / business writeup / proposal narrative - relationship, "
                   "business overview, recommendation.",
    "reference_report": "A COMPLETED credit renewal report or credit memo, written out in "
                        "full prose and tables, used as the output FORMAT template - it "
                        "defines the sections this report will produce. It has to READ LIKE "
                        "A FINISHED REPORT. A list of which documents were collected, a "
                        "tick-box checklist, a questionnaire or any blank form is NOT this, "
                        "however much its filename says 'Report' or 'BA Letter' - answer "
                        "'unknown' for those. For THIS customer's own prior-year "
                        "application, answer la_prior instead.",
    "screening": "Dedupe / ALOC / system-checks record - the compliance and de-duplication "
                 "pack: a sanctions, FIRCO, OFAC, World-Check, blacklist, adverse-media or "
                 "legal-case search print for a single name (often an ENC########.pdf "
                 "alert page, hit or 'No Hit'); a name-list document with headings like "
                 "BLACKLISTING enumerating the borrower and related parties with "
                 "no figures; or a per-CIF SystemCheck / dedupe record. A 'System Checks' / "
                 "'<CIF>_SystemCheck' Word file is ALWAYS this: the RM pastes screenshots "
                 "of RAKBANK's own screens into it, one block per party - Reject Enquiry, "
                 "Collection system check, RAK-Cards, RAK-Loans, Finacle CRM, RLS, "
                 "blacklist, ALOC - often with no typed text at all. Those are OUR systems, "
                 "but the document is the system-check evidence, not an exposure print, so "
                 "it is never `bank_exposure`. The bank's RB5/CBRB Checklist - "
                 "the per-party grid with RB5 Exp Found columns - is `cbrb`, not this, and "
                 "so is every file in the bank's 'CBRB Checks' folder (the bank's RB5 checks: "
                 "`cbrb`, or `rb5` for a single-name ENC alert page). A per-party AECB "
                 "CHECKLIST grid recording each party's bureau result is this type. An "
                 "ALOC clearance email or ALOC check result is `aloc`; an EMCR registry "
                 "search result is `emcr`.",
    "aloc": "ALOC clearance - the Approved List of Companies check: the clearance email "
            "('RE: ALOC Clearance - <company>', from the ALOC / policy team, saying the "
            "company is cleared, listed, not listed or referred), or the ALOC check "
            "print / screenshot for one or more parties with its result. The result for "
            "the ALOC cell of the LA's pre-screening block. NOT the dedupe pack's blacklist "
            "or FIRCO pages (`screening`) and not the RB5 / CBRB checklist (`cbrb`).",
    "facility_request": "Business Banking Facility Request Form - RAKBANK's two-page "
                        "form (English and Arabic) the customer signs to request a "
                        "facility: company name, type of request (New / Renewal/"
                        "Enhancement / Reschedule), Conventional or Islamic, the "
                        "facilities ticked, requested amount, tenor and purpose, "
                        "customer declarations, signature and company stamp. NOT the "
                        "KFS (`kfs`), not the bank's term sheet or offer letter "
                        "(`term_sheet`, `other_bank_fol`) and not an AECB consent form.",
    "emcr": "EMCR search report - the Emirates Movable Collateral Registry (EMCR / "
            "Emirates Integrated Registries) search result for a debtor: the search "
            "criteria (debtor name / licence / CIF), the search date and either 'No "
            "records found' or the list of registrations with the secured party, "
            "collateral description and registration date. One per entity or branch. "
            "NOT a FIRCO / sanctions alert page and not a system-checks deck (`screening`).",
    "bank_statement": "Bank / operating-account statement or statement-analysis output "
                      "(Perfios, SAS, bank e-statement) - monthly credits (turnover), debits, "
                      "returned cheques, closing balances. A Perfios workbook usually has a "
                      "random alphanumeric filename and many tabs per bank account - summary, "
                      "month-on-month (MOM), recurring debits, loan repayment, bounce / "
                      "portfolio sheets; judge by those sheet contents, never the filename. "
                      "An account-performance analysis covering 12 or 6 months of conduct "
                      "is this type too.",
    # SME LA document set (see DOC_LABELS in src/sme_la.py). These name the papers
    # the LA sheet actually feeds from. `trade_licence` and `la_prior` overlap with
    # the older `id` and `reference_report` keys, so their hints draw the line.
    "trade_licence": "Trade licence, commercial licence or MOA/AOA of the BORROWING COMPANY - "
                     "licence number, issue/expiry, legal form, activity, shareholders.",
    "vat_returns": "Filed VAT return(s) (FTA VAT 201) - taxable supplies and output tax per "
                   "quarter, used to cross-check declared turnover. FTA e-portal exports "
                   "count: an xlsx or PDF with a random alphanumeric filename whose "
                   "content is a table of tax periods with taxable amount / output VAT / "
                   "recoverable VAT columns, or a VAT 201 acknowledgement. A VAT PAYMENT "
                   "receipt for a quarter belongs here too. Judge by the period-and-tax "
                   "table inside, not the filename. An FTA / EmaraTax payment receipt or "
                   "acknowledgement prints its TAX TYPE: when that says Corporate Tax "
                   "(or the period is a financial YEAR rather than a quarter) it is "
                   "`corporate_tax`, never this.",
    "corporate_tax": "UAE CORPORATE TAX registration or filing - CT TRN, taxable income, "
                     "9% tax computation, CT payment receipt (an FTA / EmaraTax payment "
                     "receipt whose tax type reads Corporate Tax, for a financial-year "
                     "period). VAT is a different tax: a "
                     "quarterly VAT 201 return is `vat_returns` and a VAT registration "
                     "certificate is `vat_certificate`, never this. Decide by which tax "
                     "the document is about, not by the word 'tax' in the title.",
    "corporate_tax_coborrower": "UAE CORPORATE TAX filing of a CO-BORROWER (a different "
                                "legal entity from the primary borrower). Same rules "
                                "as `corporate_tax`.",
    "structure": "Proposed facility structure and security - the limits, sub-limits, tenor, "
                 "margins and collateral being put up for THIS request. A Key Fact "
                 "Statement given to the customer is `kfs`, not this.",
    "rb5": "RB5 report - the Central Bank's aggregated borrowing return for the customer, "
           "reporting what OTHER banks hold. A print-out of RAKBANK's own systems showing "
           "only our own accounts and limits is `bank_exposure` (or `cmr` for the BBG "
           "Customer Monitoring Report), however it is titled: "
           "check whose exposure the figures are, not the word 'exposure' in the heading.",
    "bank_exposure": "RAKBANK's OWN customer exposure print-out from the bank's systems "
                     "(Customer Exposure Report, iBPS / Finacle / CRM screen dump) - our "
                     "account numbers, our limits and outstandings for this CIF, the internal "
                     "credit grade, the segment, the relationship manager's name, and indirect "
                     "exposure through related CIFs. Also the other RAKNet prints of our own "
                     "customer data: Turnover Report, Outstanding Report, SOA Report, Reject "
                     "Enquiry. Distinguished from `cbrb` "
                     "and `rb5` by whose books it reports: this one is ours only. The BBG "
                     "Customer Monitoring Report is a DIFFERENT paper - that is `cmr`: decide "
                     "by the report's own title and sections, not the folder it was filed in. "
                     "RMs save the Customer Exposure Report as 'CER_<party>' and the Finacle "
                     "CRM print as 'CRM <name>' / 'CRM_Report_<cif>'; RAKNet prints as "
                     "'TO REPORT <product>', 'OS REPORT <product>', 'TurnOver_<cif>_...', "
                     "'Outstanding_<cif>_...'. All of these are `bank_exposure`, never "
                     "`screening`, wherever they were filed.",
    "cmr": "The BBG CUSTOMER MONITORING REPORT (CMR / BBGCMR) - RAKBANK's per-CIF "
           "monitoring print, titled 'Customer Monitoring Report' or headed BBGCMR. "
           "Recognise it by its SECTIONS, in any subset: a Limit Details (Facility / "
           "Limit) table with per-facility approved limits split tangible/intangible, "
           "a shareholding table with share % and AUTH SIGNATORY marks, a CIF Opened "
           "Date, group name/code, related-CIF indirect exposure, past-due reference "
           "lines and the bank's conduct wording (Regular / Irregular). A plain "
           "account-and-outstanding exposure print WITHOUT these monitoring sections "
           "is `bank_exposure`; the Central Bank's other-banks return is `rb5`; the "
           "CBRB checklist grid is `cbrb`. The print carries the title 'BBG Customer "
           "Monitoring Report' at the top of EVERY page, then Static Data, Account "
           "Conduct, KYC Details, Related Entities, Average Balance for Six Month, "
           "Account Turnover for Six Months, Inward Cheque Reject Details, "
           "RLS/Flexcube, Limit Details, Limit Documentation Details, Past Dues, SME "
           "Loans and Credit Card of Related CIF. Its Static Data block prints "
           "'Blacklisted: N', 'Negated: N', 'Credit Policy Breach' and FATCA / CRS "
           "flags - those are fields OF the CMR and never make it `screening`. RMs "
           "save it as 'BBGCMR_<party>', 'BBG <name>', '<name> BBG' or 'bbg report', "
           "usually inside the iBPS DEDUPE folder: a filename naming BBG / BBGCMR / "
           "CMR is strong evidence for `cmr`, and the DEDUPE folder is none at all "
           "(it also holds exposure reports, CRM prints, EMCRs and system checks).",
    "other_bank_fol": "Facility offer letter or sanction letter on the letterhead of a "
                      "COMPETITOR bank - Emirates NBD, ADCB, Mashreq, Emirates Islamic, "
                      "FAB and so on - stating THAT bank's limits, pricing and security. "
                      "ALSO a facilities SUMMARY sheet or workbook prepared by the "
                      "customer or RM enumerating other banks' facilities for this "
                      "renewal - per-bank limits, sub-limits, LG/LC/OD lines under "
                      "headings like 'Facility Other Bank' or '<Bank> Bank Facility', "
                      "even with no letterhead at all. Never use this for a letter on "
                      "RAKBANK / National Bank of Ras Al Khaimah letterhead, however it "
                      "is filed or named: that is `term_sheet`. A bank-system CHECK "
                      "record (CBRB print, RB5 checklist grid) is `cbrb`, not this.",
    "receivables_ageing": "Receivables / debtors ageing schedule (customer ageing) - amounts "
                          "owed by the customer's debtors, bucketed by days outstanding in "
                          "whatever bands the customer uses (0-15, 1-30, 31-60, 91-120, "
                          "150-Older, PDC in hand...).",
    "stock_statement": "Stock, inventory or godown statement - quantities and values of goods held.",
    "buyer_supplier": "Buyer and supplier declaration or list - counterparty names, "
                      "concentration, payment terms. A sales or purchase INVOICE is "
                      "`invoice`, not this.",
    "order_book": "Order book, work-in-hand or project schedule - a contractor's list of "
                  "running / completed / bidding projects with contract values and "
                  "percentage completion, or a project progress report for a specific "
                  "contract. Files named 'running projects', 'projects in hand', "
                  "'completed projects', 'under bidding' or 'under negotiation'.",
    "correspondence": "Email or correspondence trail - an Outlook message, credit approval "
                  "note or forwarded thread carrying a sign-off ('Ok for submission to "
                  "credit', 'LM Approval', 'Approved') and any conditions. Often a .msg file "
                  "or an email exported to PDF.",
    "la_prior": "The PRIOR YEAR's approved LA or credit application for THIS SAME customer - "
                "the source of previously approved limits, security and expiry dates. Not a "
                "blank format template, and not a questionnaire or checklist that accompanies "
                "an LA: this one has to STATE approved limits and amounts. A sheet of "
                "yes/no answers is `simplified_questionnaire`.",
    # Typed so it stops being typed as something else. Nothing extracts it and no LA
    # cell reads it: the Simplified Questionnaire sheet is filled by the template's
    # own formulas off the LA sheet and the Call Report. But it travels in the pack
    # under a filename beginning "Limit Application Form", and with no docType to
    # land on it was classified `la_prior` - so a sheet of yes/no answers was read
    # for last year's approved limits, and it was the only `la_prior` file that
    # returned anything, which is how it ended up standing in for the real one.
    "simplified_questionnaire": "The Simplified LA Questionnaire for TWC renewals - a sheet "
                                "of numbered yes/no policy questions (change in "
                                "shareholding, conduct, credit turnover, deviations) with "
                                "remarks columns, filled in by the RM. It states no limits "
                                "and no amounts. Not the LA itself and not a credit memo.",
    "call_report": "Call report or site visit report written by the relationship manager - "
                   "who was met and when, the premises, staff and stock seen at the visit, "
                   "changes to ownership or product line, cross-sell asks, MOL status and "
                   "geopolitical impact. Titled 'Call Report' or 'Call Report - Supplement "
                   "to Renewal Format'. It is the RM's own account of a visit, NOT a credit "
                   "memo arguing a recommendation and NOT a completed LA. Bare photographs "
                   "of the premises are `photographs`, a tenancy contract is "
                   "`tenancy_contract` and a staff list is `proof_of_staff` - never file "
                   "those here.",
    # Document Type Master additions.
    "kfs": "Key Fact Statement (KFS) - the standardised customer-facing disclosure of "
           "a facility's key terms, fees and rates, usually a signed form titled 'Key "
           "Fact Statement' or 'KFS'. Not the bank's internal structure sheet.",
    "photographs": "Photographs of the customer's premises, shop, warehouse or stock - "
                   "image-only pages with little or no text, or a photo sheet attached "
                   "to a visit. If the file is substantially pictures of a business "
                   "location, it is this, not a call report.",
    "tenancy_contract": "Tenancy contract, Ejari registration certificate or lease "
                        "agreement for the business premises - landlord, tenant, annual "
                        "rent, premises address, lease period.",
    "proof_of_staff": "Proof of staff - an employee list, staff schedule or headcount "
                      "evidence for the company. A Ministry of Labour print is `mol`; a "
                      "WPS salary file is `wps`.",
    "wps": "WPS (Wage Protection System) report or salary transfer file - employee "
           "names with monthly salaries routed through the WPS, an SIF file print or "
           "a WPS portal export.",
    "mol": "Ministry of Labour (MOL / MOHRE) document - MOL status print, labour "
           "establishment card, quota or e-signature card, labour list showing the "
           "company's registered employees. Not a personal ID.",
    "aecb_consent": "Signed AECB consent form - the customer's authorisation for the "
                    "bank to pull their Al Etihad Credit Bureau report. A form with a "
                    "signature, not the credit report itself. An 'AECB CHECKLIST' - a "
                    "grid recording each party's AECB pull or result - authorises "
                    "nothing and is not this: it is the system-checks record "
                    "`screening`.",
    "vat_certificate": "VAT registration certificate issued by the FTA - the TRN "
                       "certificate stating the registrant's name and VAT registration "
                       "details. Not a quarterly return (`vat_returns`) and not a "
                       "corporate-tax paper (`corporate_tax`).",
    "avg_balance_report": "Average Balance Report - a RAKBANK system print of a customer's "
                          "facility or account balances month by month (or day by day) with "
                          "limits, used to compute average and peak utilisation over 12 and 6 "
                          "months. Carries the CIF and account/facility numbers. Not a bank "
                          "statement (no transactions), not a CMR, not a turnover report.",
    "turnover_report": "Turnover Report - the RAKBANK STLI print 'STLI Turnover within a "
                       "Period' (or 'STLI Outstanding'): one row per trade-finance "
                       "transaction with the transaction reference, CIF, customer name, "
                       "BENEFICIARY name and country, original currency and amount, loan "
                       "amount in AED, start / booking and maturity dates and loan type "
                       "(Advance, STL...). The source for the LA's facility utilisation "
                       "product and 'Beneficiary (Top 10)' cells. Not a bank statement, "
                       "not a CMR, not an average balance report.",
    "insurance": "Insurance policy copy or schedule - insurer, insured party, sum "
                 "insured, period of cover (fire, property, stock, marine, takaful).",
    "title_deed": "Title deed, Oqood or Mulkiya for a property - registered owner, plot "
                  "number, area, issuing land department.",
    "valuation": "Property or asset valuation report by a licensed valuer - market "
                 "value opinion, valuation date, methodology.",
    "invoice": "A sales or purchase INVOICE (tax invoice, commercial invoice, proforma "
               "invoice) or a bundle of them - issued by or to the customer, with an "
               "invoice number, date, seller, buyer, line items and an amount due. "
               "Trade-finance packs attach them against invoice-discounting or "
               "short-term-loan drawings. A list of buyers or suppliers without invoice "
               "numbers is `buyer_supplier`; a receivables ageing schedule is "
               "`receivables_ageing`; the bank's own STLI turnover print is "
               "`turnover_report`.",
    "additional": "Additional / supporting document that fits NO other category - a "
                  "contract copy, a customer letter, an "
                  "internal working sheet (IFRS 9 provision calculation, DSCR or "
                  "income-net-of-provision computation), an FTS consent form, a blank "
                  "SICR/UTP or counter-party checklist awaiting RM completion, or "
                  "any paper worth keeping that has no dedicated type. Prefer a "
                  "specific type when one fits; use this instead of guessing.",
    "system_snapshot": "Internal RAKBANK system export of the customer's limit and "
                       "balance position - a workbook or print named like 'LA SYS', "
                       "'SYS BASE' or 'system snapshot' carrying an OD limit / average "
                       "utilization / usable balance / cash margin / total outstanding "
                       "grid and per-product utilization rows. Bank system figures, not "
                       "a customer document. Not a bank statement analysis "
                       "(`bank_statement`) and not an exposure report (`bank_exposure`) "
                       "or monitoring report (`cmr`).",
}


def _classify_schema():
    keys = list(CLASSIFY_DOC_HINTS.keys())
    return {
        "type": "object",
        "properties": {
            "docType": {"type": "string", "enum": keys + ["unknown"],
                        "description": "The single best-fitting document type, or 'unknown'."},
            "confidence": {"type": "number",
                           "description": "0.0-1.0 confidence in the docType choice."},
            "subjectName": {"type": "string",
                            "description": "The entity or person this document is ABOUT - the "
                                           "company on the licence, the person on the AECB, the "
                                           "entity on the CBRB. Empty when it names no subject."},
            "subjectCif": {"type": "string",
                           "description": "The customer's CIF number if this document STATES "
                                          "one (a prior LA sheet, bank statement header, AECB or "
                                          "internal report often prints it, labelled CIF or "
                                          "Customer No). Digits only, exactly as printed. Empty "
                                          "when the document does not state a CIF - never guess "
                                          "or derive one."},
            # One file can be several parties' document: three partners' net worth
            # statements in one PDF, one system-checks Word file with a block per
            # party (UAT, Nuwan, case 9581067). subjectName names one of them; the
            # checklist must see the others or it asks for papers already uploaded.
            "coveredNames": {"type": "array", "items": {"type": "string"},
                             "description": "Only when this ONE file holds separate "
                                            "statements, checks or reports for SEVERAL "
                                            "parties (a net worth pack for three partners, "
                                            "a system-checks or RB5 deck with a block per "
                                            "party): every party it covers, as printed, "
                                            "subjectName included. Empty for a document "
                                            "about one party."},
            "party": {"type": "string",
                      "enum": ["borrower", "coborrower", "guarantor", "corp_guarantor",
                               "related", "supplier", "customer", "shared", "unknown"],
                      "description": "Which party the subject is on this renewal, judged from "
                                     "the document itself (a personal AECB or a personal "
                                     "financial statement belongs to a person - a guarantor or "
                                     "partner - not the company). 'related' for a declared "
                                     "related/sister entity's own documents; 'supplier'/'customer' "
                                     "for a trade counterparty's; 'shared' for documents about "
                                     "the whole case; 'unknown' when the document does not say."},
        },
        "required": ["docType", "confidence"],
    }


# rya.providers.llm._doc_blocks cuts every document name to this many characters
# before it reaches Converse; _uniq_doc_blocks must judge uniqueness on that cut.
_DOC_NAME_MAX = 60


def _converse_doc(doc, fallback="document"):
    """A copy of `doc` whose name Bedrock Converse will accept.

    Converse rejects a document name containing anything other than
    alphanumerics, whitespace, hyphens, parentheses and square brackets, and
    rejects more than one consecutive whitespace character. A real credit file
    breaks both rules routinely - underscored export names, and a filename like
    "Financial Analysis Spreads(...)(Audit  2024.pdf).pdf" with a double space
    inside it, which failed all three attempts on the Glazier case and stalled
    the whole chain, because a name that is invalid on attempt 0 is invalid
    forever. The document is unchanged; only the label we hand Bedrock is.
    Underscores and dots become spaces so the name stays readable in a citation
    rather than being run together."""
    name = str(doc.get("name") or "")
    name = re.sub(r"[^A-Za-z0-9\s\-()\[\]]", " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    out = dict(doc)
    out["name"] = name or fallback
    return out


def _uniq_doc_blocks(blocks):
    """The same blocks with no two document blocks sharing a name.

    Converse rejects the whole call with ValidationException "Messages can't
    contain duplicate document names" - which a real .msg produces routinely:
    an email whose attachment has the same sanitised name as the message, or
    two attachments exported under one name (the Avalon Limit Application Form
    failed all three attempts on exactly this). Image blocks carry no name and
    pass through untouched.

    Uniqueness is decided on the name Bedrock actually receives, not the one
    handed in: the provider cuts names to _DOC_NAME_MAX characters, so two long
    filenames sharing their first 60 characters - or "<long name> (2)", whose
    suffix fell past the cut - arrived as the same name and three classify jobs
    on 27 Oct 2026 failed every attempt. Names are sanitised the way
    _converse_doc does, compared case-insensitively, and a suffix is fitted
    inside the limit and re-checked until it is free (a renamed "X (2)" can no
    longer collide with a block that was already called "X (2)")."""
    used, out = set(), []
    for b in blocks:
        if not isinstance(b, dict) or "name" not in b \
                or str(b.get("format") or "").lower() in _IMG_FMTS:
            out.append(b)
            continue
        base = _converse_doc(b)["name"][:_DOC_NAME_MAX].rstrip() or "document"
        name, n = base, 1
        while name.casefold() in used:
            n += 1
            suffix = f" ({n})"
            name = base[:_DOC_NAME_MAX - len(suffix)].rstrip() + suffix
        used.add(name.casefold())
        if name != b["name"]:
            b = dict(b)
            b["name"] = name
        out.append(b)
    return out


def _sibling(name):
    """A module that lives beside this file, imported the same lazy way as
    `pdfbox` - the runtime loads this file by path, so whether its own directory
    is on sys.path is the loader's business and not something to assume."""
    import importlib
    try:
        return importlib.import_module(name)
    except ImportError:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        return importlib.import_module(name)


def _pdfscan():
    """The scanned-page reader."""
    return _sibling("pdfscan")


# ---- CPU offload pool -------------------------------------------------------
# Preprocessing (CCITT decode, pypdf, rasterisation) is pure-Python CPU work.
# Run on the job THREADS it all shares one GIL: the 2026-10-10 stress test
# pegged every worker at exactly one core for two hours with zero Bedrock
# calls. These helpers run that work in a small process pool instead, so job
# threads stay IO-bound. See cpuwork.py for the module the children import.
_CPU_POOL = None
_CPU_POOL_LOCK = __import__("threading").Lock()


def _cpu_pool():
    global _CPU_POOL
    with _CPU_POOL_LOCK:
        if _CPU_POOL is None:
            import multiprocessing
            import sys
            from concurrent.futures import ProcessPoolExecutor
            # The children unpickle `cpuwork.<fn>` by importing cpuwork; spawn
            # hands them this process's sys.path, so make sure the module's
            # directory is on it BEFORE the first child starts.
            d = str(Path(__file__).resolve().parent)
            if d not in sys.path:
                sys.path.insert(0, d)
            n = max(1, int(os.environ.get("RYA_CPU_POOL_WORKERS", "6") or 1))
            _CPU_POOL = ProcessPoolExecutor(
                max_workers=n, mp_context=multiprocessing.get_context("spawn"))
        return _CPU_POOL


def _cpu_call(fn_name, *args):
    """Run cpuwork.<fn_name>(*args) in the pool. Raises on failure - callers
    fall back to the inline path, which is the exact pre-pool behaviour. A
    broken pool (a child OOM-killed mid-decode) is discarded so the next call
    builds a fresh one instead of failing forever."""
    global _CPU_POOL
    timeout = float(os.environ.get("RYA_CPU_TASK_TIMEOUT", "600") or 600)
    fn = getattr(_sibling("cpuwork"), fn_name)
    try:
        return _cpu_pool().submit(fn, *args).result(timeout=timeout)
    except Exception:
        with _CPU_POOL_LOCK:
            pool, _CPU_POOL = _CPU_POOL, None
        if pool is not None:
            try:
                pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
        raise


def _prepare_doc(doc):
    """`doc` in a format Converse will actually accept, and what was lost.

    Returns `(doc, images, note)` - see `docprep.prepare`. `doc` is None when the
    file cannot be handed over at all, and the caller must then report `note`
    rather than calling a model: three of the Glazier pack's document types were
    reaching Converse mislabelled and coming back "the document source bytes
    could not be parsed as the specified format", which fails a run and leaves a
    file looking unclassifiable when the real problem is a file suffix.

    Never raises. A file docprep cannot make sense of is passed through exactly
    as it arrived, which is the behaviour this had before docprep existed.
    """
    name, fmt, data = doc.get("name") or "", doc.get("format"), doc.get("bytes") or b""
    try:
        try:
            out, imgs, note = _cpu_call("prepare", name, fmt, data)
        except Exception:
            # pool unavailable (local dev, broken child): same work, inline
            out, imgs, note = _sibling("docprep").prepare(name, fmt, data)
    except Exception:
        return doc, [], ""
    if out is None:
        return None, [], note
    # The name is carried from the original: a conversion changes the bytes and
    # the format label, never what the document is called in a citation.
    out["name"] = doc.get("name") or out.get("name")
    return out, [{"format": i["format"], "bytes": i["bytes"]} for i in imgs], note


def _page_count_imaged(data):
    """How many page-sized rasters a PDF holds, or 0 if it cannot be read. Cheap:
    it reads image dictionaries and decodes nothing."""
    try:
        return _pdfscan().page_count_imaged(data)
    except Exception:
        return 0


def _page_image_docs(doc, cap=None):
    """Converse image blocks for the scanned pages of `doc`, and what was lost.

    Returns `(blocks, note)`. `blocks` goes in the SAME `documents=` list as the
    document itself: a document block is answered by a server-side text parser,
    so a photograph of a page reaches the model as nothing at all, while an image
    block is looked at. Sending both is deliberate and is not a judgement about
    whether the text layer is good enough - see the module docstring of pdfscan
    for why every threshold for that was fragile. `note` is empty unless a page
    could not be handed over, in which case it says so in words, because a page
    nobody could read is a fact about the document and belongs in front of the
    reviewer rather than in a log.

    Never raises: a document that cannot be picked apart falls back to exactly
    the behaviour it had before this existed.
    """
    fmt = (doc.get("format") or "").lower()
    if fmt in ("docx", "xlsx") and doc.get("bytes"):
        # Extraction reads up to OFFICE_IMAGE_CAP pictures (batched by the caller
        # when there are more); classification passes its own small cap.
        return _office_image_docs(doc["bytes"], cap=cap or OFFICE_IMAGE_CAP)
    if fmt != "pdf" or not doc.get("bytes"):
        return [], ""
    # Extraction (no cap passed) takes up to OFFICE_IMAGE_CAP pages with a byte
    # budget of one request per IMG_BATCH of them; the caller reads them in
    # batches. One request's 18 images / 3.5 MB dropped the tail of a scanned MOA
    # or tenancy contract and every CBRB screen past the 15th (UAT 6 Nov, Brightway
    # National Polystyrene Nil against 360; Mustufa MOA; CMYK tenancy).
    budget = None
    if cap is None:
        cap = OFFICE_IMAGE_CAP
        budget = _pdfscan().MAX_BYTES * -(-OFFICE_IMAGE_CAP // IMG_BATCH)
    try:
        try:
            found = _cpu_call("page_images", doc["bytes"], cap, budget)
        except Exception:
            # pool unavailable: same work, inline (the pre-pool behaviour)
            ps = _pdfscan()
            found = (ps.page_images(doc["bytes"], cap=cap, max_bytes=budget or ps.MAX_BYTES)
                     if ps.page_count_imaged(doc["bytes"]) else None)
        if found is None:
            return [], ""
    except Exception:
        return [], ""
    blocks = [{"format": i["format"], "bytes": i["bytes"]} for i in found["images"]]
    lost = []
    if found["unread"]:
        lost.append(f"{found['unread']} scanned page(s) are in an image format this "
                    "reader could not decode and were NOT read")
    if found["dropped"]:
        lost.append(f"{found['dropped']} scanned page(s) past the {cap}-image or size "
                    "limit of this reader were NOT read")
    if not blocks and not lost:
        return [], ""
    note = (f"{len(blocks)} page image(s) read from scanned paper"
            + ("; " + "; ".join(lost) if lost else "") + ".")
    return blocks, note if lost else ""


OFFICE_IMAGE_CAP = 60          # pictures handed to extraction, read in batches of IMG_BATCH
IMG_BATCH = 15                 # image blocks per Converse call (Bedrock allows 20)
_IMG_FMTS = {"png", "jpeg", "gif", "webp"}


def _img_batches(imgs):
    """`imgs` cut in document order into runs one Converse call can carry: at most
    IMG_BATCH blocks and the scanner's byte budget each. An image over the budget
    on its own still travels alone - the caller has already dropped any over the
    per-image cap."""
    limit = _pdfscan().MAX_BYTES
    out, cur, size = [], [], 0
    for i in imgs:
        n = len(i.get("bytes") or b"")
        if cur and (len(cur) >= IMG_BATCH or size + n > limit):
            out.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += n
    if cur:
        out.append(cur)
    return out


def _merge_extraction(dst, src):
    """Fold one batch's JSON into the unit's result: arrays concatenate, the
    underscore maps (evidence, quotes, confidence) union, scalars keep the first
    stated value."""
    for k, v in (src or {}).items():
        if v is None or v == "":
            continue
        if isinstance(v, list):
            dst[k] = (dst.get(k) or []) + v
        elif isinstance(v, dict) and isinstance(dst.get(k), dict):
            dst[k] = {**dst[k], **v}
        elif dst.get(k) in (None, ""):
            dst[k] = v
    return dst


def _office_image_docs(data, cap=3):
    """Converse image blocks for pictures embedded in a docx/xlsx.

    A scanned page pasted into Word (the dedupe packs are full of these - an
    ALOC or blacklist screenshot dropped into a .docx) reaches Converse's text
    parser as an empty document, so classification answered 'unsure' for a file
    a human reads at a glance. The pictures live in the zip under word/media/
    (xl/media/ for workbooks); attach the largest few as image blocks exactly
    like scanned-PDF pages. Largest first: logos and signature strips are also
    'media', and they are small.

    Never raises; a zip that cannot be read returns nothing, which is the
    behaviour the caller already handles.
    """
    import io
    import re as _re
    import zipfile
    sigs = {b"\x89PNG": "png", b"\xff\xd8": "jpeg", b"GIF8": "gif",
            b"RIFF": "webp"}
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        names = z.namelist()
        # DOCUMENT order, not size order: a screenshot deck pasted into Word (an
        # RB5 exposure print per party, 32 pictures) reads top to bottom, and the
        # picture that matters is rarely the largest. Resolve r:embed ids through
        # the relationships part to the media file they point at.
        order = {}
        try:
            rels_name = next((n for n in names if n.endswith("_rels/document.xml.rels")
                              or n.endswith("_rels/workbook.xml.rels")), None)
            body_name = "word/document.xml" if "word/document.xml" in names else None
            if rels_name and body_name:
                rels = z.read(rels_name).decode("utf-8", "ignore")
                rid_to_target = dict(_re.findall(r'Id="([^"]+)"[^>]*Target="([^"]+)"', rels))
                rid_to_target.update({a: b for b, a in _re.findall(r'Target="([^"]+)"[^>]*Id="([^"]+)"', rels)})
                body = z.read(body_name).decode("utf-8", "ignore")
                for i, rid in enumerate(_re.findall(r'r:(?:embed|link)="([^"]+)"', body)):
                    tgt = rid_to_target.get(rid, "")
                    key = "word/" + tgt.lstrip("/") if tgt and not tgt.startswith("word/") else tgt
                    for cand in (key, tgt, "word/" + tgt):
                        if cand in names and cand not in order:
                            order[cand] = i
        except Exception:
            order = {}
        found = []
        for n in names:
            if "/media/" not in n:
                continue
            raw = z.read(n)
            if len(raw) < 8_192:        # logos, bullets, signature strips
                continue
            if len(raw) > 3_700_000:    # over Converse's per-image cap: one such
                continue                # photo fails the whole call outright
            for sig, f in sigs.items():
                if raw.startswith(sig):
                    found.append((order.get(n, 10_000 + len(found)), -len(raw), f, raw))
                    break
    except Exception:
        return [], ""
    found.sort(key=lambda t: (t[0], t[1]))
    blocks = [{"format": f, "bytes": raw} for _, _, f, raw in found[:cap]]
    note = ""
    if len(found) > (cap or 0):
        note = (f"{len(found) - cap} of the file's {len(found)} embedded pictures were past "
                f"the {cap}-image limit and were NOT read")
    return blocks, note


def _file_ids(received, doc_type):
    """Every file attached under one docType, in the order they arrived.

    `received` mapped a docType to ONE file id until a real credit file showed
    what that costs. The Glazier pack filed four quarterly VAT returns against a
    VAT block the LA sizes at exactly four quarters, and last-writer-wins kept
    one of them; it filed the approved prior-year LA and a questionnaire under
    the same type, and the questionnaire won, so every prior-year column in the
    new LA read a document that states none of them. Nine files classified
    `vat_returns`, eleven `cbrb`, five `other_bank_fol`: 199 stored files
    collapsed to 20 extraction units.

    So the value is a LIST. A bare string is still read as a one-item list,
    because cases opened before this change are already in agent memory and
    would otherwise iterate as characters.
    """
    v = (received or {}).get(doc_type)
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


# AI classification can return LA-facing keys while the extraction pipeline and
# checklist still gate on legacy pipeline keys. Keep both in sync here so one
# classified document can satisfy either vocabulary and be extracted under the
# key the downstream mapping reads.
_DOC_ALIAS_EQUIV = {
    "structure": ["term_sheet"],
    "term_sheet": ["structure"],
    "trade_licence": ["id"],
    "id": ["trade_licence"],
    "la_prior": ["reference_report"],
    "reference_report": ["la_prior"],
    # bank_exposure <-> cbrb used to be aliased here, which attached EVERY exposure
    # report to the CBRB extractor too - RAKBANK's own exposure then fed the External
    # Borrowings table, which the bank requires from the CBRB alone (feedback, Oct
    # 2026). CBRB papers the AI mistypes are still caught by the filename rule in
    # _commit_doc_types (cbrb checklist / checks, rb5, TWC_..., ENC...).
}


def _equiv_doc_types(doc_type):
    out = [doc_type]
    out.extend(_DOC_ALIAS_EQUIV.get(doc_type, []))
    seen, uniq = set(), []
    for d in out:
        if d and d not in seen:
            uniq.append(d)
            seen.add(d)
    return uniq


def _looks_like(name, pattern):
    import re as _re
    return bool(_re.search(pattern, str(name or ""), _re.IGNORECASE))


def _commit_doc_types(doc_type, file_name=""):
    """DocTypes to attach one classified file under.

    Start with alias-equivalent keys, then add conservative high-signal
    dual-attach rules so AI classification of mixed-format packs does not leave
    required extractors starved.
    """
    if _is_custom_doc_type(doc_type):
        known = _custom_known_type(doc_type)
        return [doc_type] + ([known] if known else [])
    out = _equiv_doc_types(doc_type)
    # A person's passport, Emirates ID or visa is never a company's licence: through the
    # id <-> trade_licence alias each one also got a licence read under its holder, and the
    # classify screen showed the individual guarantor with a trade licence and MOA (UAT
    # call 10 Nov, Pradeep, 9095276 'AASIM-PP 2035.pdf'; Brightway's visas and EIDs too).
    if doc_type in ("id", "trade_licence") and _looks_like(
            file_name, r"(^|[^a-z])(pp|passport|eid|emirates[\s_-]*id|visa|residen(ce|cy))([^a-z]|$)") \
            and not _looks_like(file_name, r"trade\s*lice?n[cs]e|(^|[^a-z])(tl|moa|aoa)([^a-z]|$)"):
        out = ["id"]
    # TWC packs often carry Structure Sheet / Limit Application workbook as the
    # spread source too (no standalone spread file). Keep this non-destructive:
    # a file can feed both extractors and merge_extractions keeps provenance.
    if _looks_like(file_name, r"structure[_\s-]?sheet|limit\s+application|new\s+la|la\s+format"):
        out.append("spread")
    # The bank's MRA (Moody's Risk Analyst) print-out IS the financial spread for
    # most TWC renewal packs - it is often the ONLY financial-statement source in
    # the pack, and content-based classification keeps reading its rating-style
    # cover page as `rating` or `financials`. Ten of thirteen benchmark packs
    # carried an "MRA*.pdf" and no spread extraction came back for any of them.
    if _looks_like(file_name, r"\bmra\b|moody|risk\s*analyst|spread"):
        out.append("spread")
    # VAT filings and corporate-tax packs often land with opaque export names
    # (QQDF...xlsx, acknowledgment.pdf) and get classified by cover pages as
    # generic financials/screening. Keep this conservative and filename-driven.
    # 'fta' alone is not VAT: the FTA issues the corporate-tax receipts too, and a
    # "FTA CT payment" file fed the VAT extractor as a quarter (UAT 27 Oct,
    # Lalitha: corporate tax payment classified under VAT).
    if _looks_like(file_name, r"vat\s*201|vat\s*return|taxable\s*suppl|fta") \
            and (_looks_like(file_name, r"vat") or not _looks_like(
                file_name, r"corporate[\s_-]*tax|(^|[^a-z])ct([^a-z]|$)")):
        out.append("vat_returns")
    # TRN removed from this rule: a TRN appears on VAT certificates too, and it
    # was pulling VAT registration papers into the corporate-tax slot.
    if _looks_like(file_name, r"corporate\s*tax|\bct\b.*(return|filing|registration|payment)"):
        out.append("corporate_tax")
    # Trade licences arrive under terse habits - 'ShjTl2026', 'CLIC TL 2026',
    # 'TL FULL SET' - and a scanned one gives content classification nothing to
    # read. 'TL' followed by a year or a set-word is licence shorthand in these
    # packs; plain \btl\b alone stays out of the rule because term-loan papers
    # abbreviate the same way.
    if _looks_like(file_name, r"trade\s*lice?n[cs]e|\btl[\s_-]*(20\d{2}|full\s*set)|shj\s*tl"):
        out.append("trade_licence")
    # The bank's own system export (LA_SYS_BASE.xlsx, SAS SYS prints) carries the
    # OD-utilization grid the LA's Facility Snapshot reads; content classification
    # keeps reading its cover grid as `additional` or `simplified_questionnaire`.
    if _looks_like(file_name, r"la[_\s-]?sys|sys[_\s-]?base|system[_\s-]?snapshot"):
        out.append("system_snapshot")
    # CBRB naming is noisy; if AI typed it as bank_exposure/screening,
    # still run the CBRB extractor when the filename clearly signals
    # borrowings-check artifacts used in TWC packs.
    if _looks_like(file_name, r"cbrb\s*checklist|cb\s*rb\s*checklist|cbrb\s*checks?|rb5|twc_\d+|enc\d+|hdreq"):
        out.append("cbrb")
    # The STLI turnover / outstanding prints feed the facility-utilisation block
    # (bank, 22 Oct "Turnover Report"); their file names carry the report title.
    # The type is "Outstanding / Turnover Report" since UAT (Mustufa, case
    # 9306450), so an Outstanding Report print feeds its extractor too.
    if _looks_like(file_name, r"turnover\s*within|stli\s*turnover|turnover\s*report|stli\s*outstanding"
                              r"|outstanding\s*report|(^|[^a-z])os\s*report"):
        out.append("turnover_report")
    # The bank files ALOC clearances and EMCR searches separately (23 Oct); their
    # names say what they are even when the classifier read them as dedupe.
    # An ENC screen typed RB5 (the bank's name for it) still feeds the screening
    # extractor: the per-party FIRCO result lives there.
    if doc_type == "rb5" and _looks_like(file_name, r"enc\d{6,}"):
        out.append("screening")
    if _looks_like(file_name, r"\baloc\b"):
        out.append("aloc")
    # The customer's own 'TOP 5 CUSTOMERS - LOCAL' / 'TOP 5 SUPPLIERS - OVERSEAS'
    # lists read as invoices by content and the Top 5 blocks stayed blank with the
    # lists in the pack (UAT 27 Oct, Nuwan 3p). The name says what they are.
    if _looks_like(file_name, r"top\s*\d*\s*(customers?|suppliers?|buyers?|clients?)|buyers?\s*(and|&|/)?\s*suppliers?"):
        out.append("buyer_supplier")
    if _looks_like(file_name, r"\bemcr\b"):
        out.append("emcr")
    if _looks_like(file_name, r"facility[\s_-]*request|business[\s_-]*banking[\s_-]*facility|\bbbfr\b"):
        out.append("facility_request")
    seen, uniq = set(), []
    for d in out:
        if d and d not in seen:
            uniq.append(d)
            seen.add(d)
    return uniq


def _has_required_doc(received, doc_type):
    for d in _equiv_doc_types(doc_type):
        if _file_ids(received, d):
            return True
    return False


def _attach_file(case, doc_type, file_id):
    """Add one file under a docType. False if it was already there.

    The same fileId arriving twice is a reviewer confirming a classification,
    not a second copy of the document, and extracting it twice would double
    every row it contributes to a table.
    """
    cur = _file_ids(case.get("received"), doc_type)
    if file_id in cur:
        return False
    case.setdefault("received", {})[doc_type] = cur + [file_id]
    return True


def _claim_plan_files(case_id, doc_type, file_ids, fresh_ids=None):
    """Atomically claim the extraction fan-out per FILE. Returns
    (newly_claimed_file_ids, part_base).

    The old per-docType claim fixed the dropped OPTIONAL document, and created
    the next hole one level down: a SECOND file of an already-claimed type - a
    newer AECB report, one more bank statement - arrived after the type's claim
    existed, claimed nothing, and was silently never extracted. "Sometimes it
    doesn't run the extractor" was exactly this. So the claim key now names the
    file: "<case_id>#<doc_type>#<file_id>".

    Legacy seeding: a case planned before this change holds only the per-docType
    row, and re-claiming per file on its next upload would re-extract every
    document already read (dozens of model calls to learn nothing). When the
    legacy row exists and NO per-file rows do, the files attached BEFORE this
    event are the ones that fan-out covered - seed their per-file rows without
    planning them. `fresh_ids` (the files attached by the event that triggered
    this call) are excluded from the seed and claim normally: without that, the
    very upload that revealed the legacy case would be recorded as covered and
    never extracted.

    part_base keeps extraction keys unique across plans: parts number
    sequentially within one plan ('aecb#part0', 'aecb#part1'), so a later plan
    starting again at 0 would overwrite the first plan's rows. Each previously
    claimed file reserves a 1000-part block, far above any real chunk count.
    """
    now = datetime.now(timezone.utc).isoformat()
    prefix = f"{case_id}#{doc_type}#"
    # LIKE's `_` wildcard would need dialect-specific escaping for docTypes like
    # other_bank_fol; over-match with the raw prefix and confirm in Python.
    rows = _exec("SELECT case_id FROM la_plan_guard WHERE case_id LIKE %s",
                 (prefix + "%",), fetch=True)
    claimed = {r[0][len(prefix):] for r in rows if r[0].startswith(prefix)}
    legacy = _exec("SELECT 1 FROM la_plan_guard WHERE case_id = %s",
                   (f"{case_id}#{doc_type}",), fetch=True)
    if legacy and not claimed:
        fresh = set(fresh_ids or ())
        for fid in file_ids:
            if fid in fresh:
                continue
            _exec("INSERT INTO la_plan_guard (case_id, created_at) VALUES (%s, %s) "
                  "ON CONFLICT (case_id) DO NOTHING", (prefix + fid, now))
            claimed.add(fid)
        if not any(f in fresh for f in file_ids):
            return [], 0
    new_files = []
    for fid in file_ids:
        if fid in claimed:
            continue
        got = _exec("INSERT INTO la_plan_guard (case_id, created_at) VALUES (%s, %s) "
                    "ON CONFLICT (case_id) DO NOTHING RETURNING case_id",
                    (prefix + fid, now), fetch=True)
        if got:
            new_files.append(fid)
    base = 1000 * len(claimed)
    # A legacy plan wrote parts 0..k under the per-docType claim with no per-file
    # rows to count, so a base of 0 here would seat a new file's extraction on
    # top of part0. Any legacy row means the low block is taken.
    if legacy:
        base = max(base, 1000)
    return new_files, base


async def _finalize_case(ctx, cif, case, fresh_ids=None):
    """Recompute the checklist after one or more docs are attached; fan out
    extraction for any not-yet-planned document as soon as it is attached. Shared by the single-file upload path and the bulk
    classify-then-commit path. `fresh_ids` = fileIds attached by THIS event,
    which must never be absorbed into legacy plan-guard seeding."""
    # The required set is ADVISORY: it drives the checklist and the "still
    # needed" flags, never whether extraction runs. Every attached document is
    # extracted as soon as it is attached; a gap in the pack shows up in the
    # report as an unsourced/absent section for the reviewer, not as a case
    # that sits blocked until the last file turns up.
    missing = [d for d in case["required"] if not _has_required_doc(case["received"], d)]
    if not case["received"]:
        await ctx.memory.set(f"case:{cif}", case, scope="agent")
        ctx.emit_ui("checklist", {"caseId": case["caseId"], "required": case["required"],
                                  "received": []})
        return {"caseId": case["caseId"], "missing": missing}

    # Fan out one retryable extraction job per document (step 3-4), then the
    # reference-report schema derivation (step 5 input).
    case["status"] = "extracting"
    await ctx.memory.set(f"case:{cif}", case, scope="agent")
    # Claim each received FILE atomically and plan only the ones newly claimed.
    # The first upload to complete the set claims and plans everything attached so
    # far; a later upload - whether an optional docType or a SECOND file of a type
    # already extracted - claims and plans just itself. partBase keeps the later
    # plan's extraction keys clear of the earlier plan's.
    subset, part_base = {}, {}
    for d in case["received"]:
        new_files, base = _claim_plan_files(case["caseId"], d, _file_ids(case["received"], d),
                                            fresh_ids=fresh_ids)
        if new_files:
            subset[d] = new_files
            part_base[d] = base
    if not subset:
        ctx.emit_ui("checklist", {"caseId": case["caseId"], "required": case["required"],
                                  "received": sorted(case["received"])})
        return {"caseId": case["caseId"], "status": "extracting", "planned": "already",
                "stillNeeded": missing}
    # Splitting long PDFs is heavy - plan in a job, never in the event path.
    await ctx.jobs.schedule("plan_extraction", {"cif": cif, "caseId": case["caseId"],
                                                "received": subset,
                                                "fileParty": case.get("fileParty") or {},
                                                "partBase": part_base})
    # Watchdog: under concurrent bulk commits an extraction fan-out has been
    # observed to vanish silently - the case committed, the plan was claimed, and
    # no extraction row ever appeared. Check back in 15 minutes; if the case
    # still holds ZERO extractions, clear the claims and re-plan once.
    await ctx.jobs.schedule("extraction_watchdog",
                            {"cif": cif, "caseId": case["caseId"]},
                            delay_seconds=900)
    return {"caseId": case["caseId"], "status": "extracting",
            "documents": len(subset),
            "jobs": sum(len(_file_ids(subset, d)) for d in subset),
            "stillNeeded": missing}


#: Pages of a PDF that reach the classifier. A document's type is on its opening
#: pages and nowhere else - letterhead, title, the first table header - so this is
#: a cost cap, not a compromise, and it is the cap that stops a text-dense listing
#: from failing the call outright on context length.
CLASSIFY_PAGES = 8

#: A workbook's equivalent of CLASSIFY_PAGES and of a chunk's page range. Counted
#: in tokens because that is what failed: the customer's prior LA is 12 tabs, it
#: went as one document, and Converse answered "prompt is too long: 213650 tokens
#: > 200000 maximum". A tab too big for one unit is split by ROWS across several,
#: so no cell is dropped for being far down a sheet - see docprep.xlsx_plan.
UNIT_SHEET_TOKENS = 45_000
#: What classification reads of a workbook: the opening tabs, which is where a
#: workbook says what it is. The prior LA's first tab is called "LA Renewal".
CLASSIFY_SHEET_TOKENS = 20_000


def _workbook_unit(doc, unit):
    """`doc` cut down to one unit of `docprep.xlsx_plan` - those tabs, those rows.

    Never raises and never returns nothing: a workbook this cannot cut travels
    whole, which is the behaviour it had before any of this existed.
    """
    try:
        body = _sibling("docprep").xlsx_subset(doc["bytes"], unit)
    except Exception:
        return doc
    if not body:
        return doc
    out = dict(doc)
    out["bytes"] = body
    return out


def _workbook_plan(doc, max_tokens):
    """The units a workbook has to be read in, or [] if it fits in one. Never
    raises: an unreadable workbook is one unit, as it was before."""
    if (doc.get("format") or "") != "xlsx" or not doc.get("bytes"):
        return []
    try:
        units = _sibling("docprep").xlsx_plan(doc["bytes"], max_tokens)
    except Exception:
        return []
    return units if len(units) > 1 else []


async def _custom_doc_plan(ctx, case_id, cif, pages, docs, scan_tail):
    loaded = await case_load({"caseId": case_id, "cif": cif})
    case = (loaded or {}).get("case") or {}
    candidates = _custom_section_candidates(case.get("reportSchema"))
    if not candidates:
        return [], {"type": "object", "properties": {"_evidence": {"type": "object"}, "_quotes": {"type": "object"}, "_conf": {"type": "object"}}}, {}
    picked = await ctx.llm.respond(
        route="intent",
        system="A reviewer uploaded a support document under a CUSTOM document category for a "
               "loan-renewal case. Decide which report sections this document can genuinely help fill. "
               "Choose ONLY from the provided candidate sections. For each chosen section, keep ONLY the "
               "exact field names from that section that the document can support. If a section is "
               "narrative and the document gives usable prose for it, include the section even when it has "
               "no fields. Return JSON {sections:[{title, narrative, fields}]}. Do not invent section "
               "titles or field names." + scan_tail,
        input={"pages": pages, "candidateSections": candidates},
        documents=docs,
        schema={"type": "object",
                "properties": {"sections": {"type": "array"}},
                "required": ["sections"]},
    )
    matches = _sanitize_custom_matches((picked.json or {}).get("sections"), candidates)
    schema, field_map = _custom_extract_schema(matches)
    return matches, schema, field_map


async def handle_classify(ctx, event):
    """Content-based document classification for the bulk-ZIP upload. Given an
    already-stored fileId, read the document and let the model pick the single
    best docType from the known set. Read-only: it never attaches the file to a
    case (that happens on commit), so a wrong guess costs nothing.

    Runs as a JOB on the worker tasks, not inline in this event: a classification
    holds a whole PDF plus rasterised pages of it, and a 50-file pack classified
    from the wizard put 50 of those in the web process at once and OOM-killed both
    web tasks (exit 137) - which is what took the UI down mid-run. The event only
    queues the job and answers with a handle; `classify.result` reads the answer
    the job left in memory."""
    file_id = (event.payload or {}).get("fileId")
    if not file_id:
        return {"ignored": "classify without fileId"}
    # The declared roster from the Declare step, when the UI sends it: the exact
    # borrower / co-borrower / guarantor / related-party names the user entered.
    # Carried into the job so the classifier matches subjects against THESE
    # names instead of guessing roles cold off the page.
    roster = (event.payload or {}).get("roster") or {}
    await ctx.memory.set(f"classify:{file_id}", {"status": "queued"}, scope="agent")
    payload = {"fileId": file_id}
    if isinstance(roster, dict) and any(roster.values()):
        payload["roster"] = roster
    job = await ctx.jobs.schedule("classify_file", payload)
    return {"fileId": file_id, "status": "queued", "jobId": job.get("jobId")}


async def handle_classify_result(ctx, event):
    """Poll target for a queued classification. `status` is queued | running |
    done | failed; docType/confidence are present once done.

    The memory note is the fast path, but it is NOT the source of truth - a
    worker replaced mid-rollout can finish the job yet lose the final memory
    write, leaving the note saying "running" forever while the verdict sits in
    the job's result run. So when memory says anything non-terminal, the job
    table gets the casting vote: a done job's run output is returned (and the
    memory note repaired), a failed job is reported failed, and only a job
    that is genuinely still pending/running answers "running"."""
    file_id = (event.payload or {}).get("fileId")
    if not file_id:
        return {"ignored": "classify.result without fileId"}
    got = await ctx.memory.get(f"classify:{file_id}", scope="agent")
    if got and got.get("status") in ("done", "failed"):
        return {"fileId": file_id, **got}
    # Non-terminal (or missing) note: ask the job table what actually happened.
    try:
        rows = _exec(
            "SELECT status, data->>'resultRunId', "
            "COALESCE(data->>'lastError','') FROM rya_jobs "
            "WHERE data->>'handler' = 'classify_file' "
            "AND data->'payload'->>'fileId' = %s "
            "ORDER BY data->>'createdAt' DESC LIMIT 1",
            (file_id,), fetch=True)
        if rows:
            jstatus, run_id, last_err = rows[0]
            if jstatus == "done" and run_id:
                rrows = _exec("SELECT data->'output' FROM rya_runs WHERE id = %s",
                              (run_id,), fetch=True)
                out = rrows[0][0] if rrows and rrows[0][0] else None
                if isinstance(out, str):
                    try:
                        out = json.loads(out)
                    except Exception:
                        out = None
                if isinstance(out, dict):
                    fixed = {"status": "done", **out}
                    await ctx.memory.set(f"classify:{file_id}", fixed, scope="agent")
                    return {"fileId": file_id, **fixed}
            elif jstatus == "failed":
                fixed = {"status": "failed", "docType": "", "confidence": 0.0,
                         "note": (last_err or "classification failed")[:300]}
                await ctx.memory.set(f"classify:{file_id}", fixed, scope="agent")
                return {"fileId": file_id, **fixed}
    except Exception:
        pass    # fall through to the memory note - never worse than before
    if not got:
        return {"fileId": file_id, "status": "unknown"}
    return {"fileId": file_id, **got}


@agent.job("cls_backfill")
async def cls_backfill(ctx, job):
    """Copy each committed file's classifier answer (confidence, party, subject, CIF)
    into clsmeta:<cif>, for cases committed before the commit kept them."""
    cif = str(job.payload.get("cif") or "")
    if not cif:
        return {"ignored": "no cif"}
    meta = await ctx.memory.get(f"clsmeta:{cif}", scope="agent") or {}
    got = 0
    for fid in job.payload.get("fileIds") or []:
        fid = str(fid)
        if fid in meta:
            continue
        try:
            ai = await ctx.memory.get(f"classify:{fid}", scope="agent") or {}
        except Exception:
            ai = {}
        row = {}
        if ai.get("status") == "done":
            row = {k: v for k, v in {
                "conf": ai.get("confidence") if isinstance(ai.get("confidence"), (int, float)) else None,
                "party": ai.get("party") or "", "subject": ai.get("subjectName") or "",
                "cif": re.sub(r"\D", "", str(ai.get("subjectCif") or ""))}.items() if v not in (None, "")}
            got += 1
        meta[fid] = row
    meta.pop("_queued", None)
    meta["_done"] = True
    await ctx.memory.set(f"clsmeta:{cif}", meta, scope="agent")
    return {"cif": cif, "filled": got}


@agent.job("classify_file")
async def classify_file(ctx, job):
    file_id = job.payload["fileId"]
    await ctx.memory.set(f"classify:{file_id}", {"status": "running"}, scope="agent")
    try:
        out = await _classify_one(ctx, file_id, roster=job.payload.get("roster"))
    except Exception as e:
        # Under a many-user burst most failures here are throttles and timeouts
        # that the job engine is ABOUT to retry with backoff. Writing "failed"
        # to memory on the first slip told every polling browser "AI failed"
        # over a file whose second attempt succeeded seconds later - so while a
        # retry remains, the poll answer stays "running" and only the final
        # attempt's failure is announced. The reviewer sees 'unsure', not a
        # dead row, and never a failure that is not final.
        tries, max_tries = 0, 3
        try:
            rows = _exec("SELECT COALESCE(data->>'attempts','0'), "
                         "COALESCE(data->>'maxAttempts','3') FROM rya_jobs "
                         "WHERE id = %s", (job.id,), fetch=True)
            if rows:
                tries, max_tries = int(rows[0][0]), int(rows[0][1])
        except Exception:
            pass
        final = tries >= max_tries - 1
        await ctx.memory.set(
            f"classify:{file_id}",
            {"status": "failed" if final else "running",
             "docType": "", "confidence": 0.0,
             "note": (f"{type(e).__name__}: {e}"[:300]) if final
                     else "transient fault - retrying automatically"},
            scope="agent")
        raise
    await ctx.memory.set(f"classify:{file_id}", {"status": "done", **out}, scope="agent")
    return out


_CORP_WORDS = re.compile(r"\b(llc|l\.l\.c|ltd|limited|fz[ce]?o?|fzco|inc|co|company|trading|est|"
                         r"establishment|general|contracting|industr(?:y|ies)|services|group|"
                         r"holding|enterprises?|international|solutions|technolog(?:y|ies)|"
                         r"branch|energy|foodstuff|electromechanical)\b", re.IGNORECASE)


def _ent_tokens(name):
    s = re.sub(r"\bL\.\s?L\.\s?C\b\.?", "LLC", str(name or ""), flags=re.IGNORECASE)
    s = re.sub(r"^\s*M/?s\.?\s+", "", s, flags=re.IGNORECASE)   # "M/s." prefix is not part of the name
    s = re.sub(r"[^A-Za-z0-9 ]+", " ", s).lower()
    # "S A M Trading" and "SAM Trading" are one name: runs of single
    # letters are joined before comparing.
    out, run = [], ""
    for t in s.split():
        if len(t) == 1:
            run += t
            continue
        if run:
            out.append(run)
            run = ""
        out.append(t)
    if run:
        out.append(run)
    return [t for t in out if t not in ("llc", "fzco", "fze", "fzc", "fz", "ltd", "co",
                                        "company", "general", "trading", "est", "the",
                                        "and")]


def _looks_corporate(name):
    return bool(_CORP_WORDS.search(str(name or "")))


def _tok_same(x, y):
    """One word, or its printed abbreviation: 'Ind' / 'Industries', 'Elec' /
    'Electromechanical'. The short form has to be clearly SHORTER (two letters
    or more) so a one-letter spelling variant between two sister names never
    passes as an abbreviation. UAT 27 Oct, Lalitha: the borrower's own AECB,
    printed under an abbreviated name, was filed as a related entity's."""
    if x == y:
        return True
    s, l = (x, y) if len(x) <= len(y) else (y, x)
    return 3 <= len(s) <= 5 and len(l) >= len(s) + 2 and l.startswith(s)


def _same_entity(a, b):
    """Same company under two spellings (L.L.C / LLC, extra 'General Trading',
    a branch suffix, an abbreviated word), never two sister companies that
    share a group word."""
    ta, tb = _ent_tokens(a), _ent_tokens(b)
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    sh, lo = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    # 'Tecbuild General Trading' read as 'tecbuild' once its trade words are dropped,
    # a prefix of 'Tecbuild Contracting': the co-borrower passed as the borrower
    # (UAT 6 Nov). A name that states a trade is only the same company as a longer
    # name when what the longer one adds is a place or a branch.
    short_name = a if sh is ta else b
    if re.search(r"\b(general|trading)\b", str(short_name), re.IGNORECASE) and any(
            t not in ("branch", "br", "dubai", "sharjah", "ajman", "abu", "dhabi", "rak",
                      "uae", "dxb", "auh", "shj") and not t.isdigit()
            for t in lo[len(sh):]):
        return False
    # the shorter name must be a prefix of the longer (a branch adds words at the
    # end; a sister company differs by a word in the middle)
    return len(sh) >= 1 and all(_tok_same(x, y) for x, y in zip(sh, lo)) \
        and (len(lo) - len(sh)) <= 3


def _cif_key(c):
    """A CIF as digits without leading zeros - documents print '0123456' and
    '123456' for one customer."""
    return re.sub(r"\D", "", str(c or "")).lstrip("0")


def _roster_names(roster, key):
    v = (roster or {}).get(key)
    return [n.strip() for n in (v.split(";") if isinstance(v, str) else (v or []))
            if str(n).strip()]


_CIF_ONLY = re.compile(r"^\s*cif\s*[:#.-]?\s*\d{4,12}\s*$", re.IGNORECASE)


def _declared_cifs(roster, key):
    """{declared name: cif} for one roster key. The browser sends the CIFs the
    RM attached to names as roster['cifs'] = {rosterKey: {name: cif}}; a bare
    list of CIFs is accepted too (keyed by the CIF itself)."""
    raw = (roster.get("cifs") or {}).get(key) if isinstance(roster.get("cifs"), dict) else None
    if isinstance(raw, dict):
        return {str(n): _cif_key(c) for n, c in raw.items() if len(_cif_key(c)) >= 4}
    if isinstance(raw, (list, tuple)):
        return {_cif_key(c): _cif_key(c) for c in raw if len(_cif_key(c)) >= 4}
    return {}


def _roster_cifs(roster):
    """{cif: party} from a declared roster. The Declare step lets the RM name a
    party by CIF alone ('CIF 1234567') or attach a CIF to a name; the browser
    sends the attached ones as roster['cifs'] and the case CIF as
    roster['caseCif']. A CIF typed as the name is read too."""
    role = {"coBorrowerNames": "coborrower", "guarantorNames": "guarantor",
            "corpGuarantorNames": "corp_guarantor", "relatedPartyNames": "related"}
    out = {}
    if not isinstance(roster, dict):
        return out
    for key, party in role.items():
        found = list(_declared_cifs(roster, key).values())
        found += [n for n in _roster_names(roster, key) if _CIF_ONLY.match(n)]
        for c in found:
            k = _cif_key(c)
            if len(k) >= 4 and k not in out:
                out[k] = party
    k = _cif_key(roster.get("caseCif"))
    if len(k) >= 4:
        out.setdefault(k, "borrower")
    return out


def _expand_range(rng):
    """'E59:E63' -> ['E59', ..., 'E63']; a single address stands alone."""
    m = re.match(r"^([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?$", rng)
    if not m:
        return []
    c1, r1, c2, r2 = m.group(1), int(m.group(2)), m.group(3) or m.group(1), int(m.group(4) or m.group(2))
    import la_workbook as _wb
    cols = range(_wb.col_to_num(c1), _wb.col_to_num(c2) + 1)
    return ["%s%d" % (_num_to_col(c), r) for c in cols for r in range(r1, r2 + 1)]


def _num_to_col(n):
    s = ""
    while n:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def _roster_party(roster, subj, subj_cif, party):
    """The party a classified document is tagged with, after the declared roster
    has had its say. Pure, so it is testable without a model.

    1. A CIF the document prints that the RM declared wins outright (UAT 27 Oct,
       Lalitha, case 9316628: the co-borrower and personal guarantors were
       declared by CIF, not by name, and their papers were not identified).
    2. A company that is neither the declared borrower nor a declared co-borrower
       is a related party's, whatever the model said - the one CMR in a real pack
       was the sister company's. This needs a borrower declared BY NAME: with
       none, or with one declared by CIF only, nothing can be shown NOT to be the
       borrower, and the rule used to turn almost every borrower and co-borrower
       document into a related entity's (UAT 27 Oct, Lalitha)."""
    if not isinstance(roster, dict):
        return party
    by_cif = _roster_cifs(roster)
    ck = _cif_key(subj_cif)
    borrower = [n for n in _roster_names(roster, "borrower") if not _CIF_ONLY.match(n)]
    # The borrower's own paper often prints a co-borrower's CIF too (a call
    # report lists both): a subject that IS the declared borrower stays put.
    own = bool(subj) and any(_same_entity(subj, n) for n in borrower)
    # Unless a co-borrower carries the borrower's very name (two emirates, two
    # CIFs): then the printed CIF is the only thing telling them apart (UAT 11
    # Nov, Lumora Lighting Sharjah and Dubai).
    if own and ck and by_cif.get(ck) == "coborrower" and any(
            _ent_tokens(n) == _ent_tokens(m) for n in borrower
            for m in _roster_names(roster, "coBorrowerNames")):
        own = False
    if ck and ck in by_cif and not own:
        hit = by_cif[ck]
        # The case CIF printed on a PERSON's paper (a partner's screen run under
        # the company CIF) does not make the person the borrower.
        if hit != "borrower" or _looks_corporate(subj) or not subj:
            return hit
    # A corporate guarantor declared as the borrower's own branch carries the
    # borrower's name and more ("... LLC Branch of Abu Dhabi"). A paper whose
    # subject is the borrower's name exactly, and no guarantor's, is the
    # borrower's (UAT 7 Nov, Lily: its AECB, CMR, CT return and facility letter
    # were filed under the Abu Dhabi branch).
    if party == "corp_guarantor" and subj and borrower:
        ts = _ent_tokens(subj)
        cg = _roster_names(roster, "corpGuarantorNames")
        if ts and any(_ent_tokens(n) == ts for n in borrower) \
                and not any(_ent_tokens(n) == ts for n in cg):
            return "borrower"
    # A co-borrower is often ALSO listed among the related parties and as a
    # corporate guarantor - the bank's forms name every sister concern. Its own
    # papers belong on its co-borrower column, so a subject that is exactly a
    # declared co-borrower's name goes there whatever list the model picked
    # (UAT 11 Nov, Lumora Lighting, 9011441: 12 of Lavorini's 27 files - its
    # DIB and ADIB statements, VAT returns, tenancy, MOL - were filed as a related
    # party's). Exact names only: a branch ("... Branch of Abu Dhabi") stays put.
    if party in ("related", "corp_guarantor") and subj and not own:
        ts = _ent_tokens(subj)
        cob = [n for n in _roster_names(roster, "coBorrowerNames") if not _CIF_ONLY.match(n)]
        if ts and any(_ent_tokens(n) == ts for n in cob):
            return "coborrower"
    # The owner name on the page against the declared parties (UAT 13 / 16 Nov: a
    # partner's or guarantor's paper filed under the borrower, and the borrower's own
    # AECB, CMR, statements and licence filed under its guarantor). A subject that is
    # the declared borrower and no other declared party is the borrower's; a person
    # whose name is exactly one declared guarantor's, and not the borrower's, is that
    # guarantor's. Anything less clear keeps the model's call and the page's flag.
    if subj and party in ("guarantor", "corp_guarantor", "coborrower") and own:
        others = [n for k in ("guarantorNames", "corpGuarantorNames", "coBorrowerNames")
                  for n in _roster_names(roster, k) if not _CIF_ONLY.match(n)]
        if not any(_same_entity(subj, n) for n in others):
            return "borrower"
    if subj and party == "borrower" and not own and not _looks_corporate(subj):
        ts = _ent_tokens(subj)
        hits = [n for n in _roster_names(roster, "guarantorNames") if ts and _ent_tokens(n) == ts]
        if len(hits) == 1 and not any(_ent_tokens(n) == ts for k in ("coBorrowerNames", "corpGuarantorNames")
                                      for n in _roster_names(roster, k)):
            return "guarantor"
    if party not in ("borrower", "related") or not subj:
        return party
    if not borrower:
        return party
    cob = _roster_names(roster, "coBorrowerNames")
    declared = borrower + [n for n in cob if not _CIF_ONLY.match(n)]
    # A co-borrower declared by CIF alone may be this very company, and a
    # document printing no CIF cannot say otherwise: leave the model's call.
    if any(_CIF_ONLY.match(n) for n in cob) and not ck:
        return party
    if _looks_corporate(subj) and not any(_same_entity(subj, n) for n in declared):
        cg = _roster_names(roster, "corpGuarantorNames")
        return "corp_guarantor" if any(_same_entity(subj, n) for n in cg) else "related"
    return party


def _constitution_party(dt, party, subj, roster):
    """A licence, MOA or AOA (`trade_licence`) is a company's constitutional paper,
    never a person's. The model tags it to a personal guarantor when the only name
    on the page is a person's: an MOA's notary attestation names just the partner
    who signed (UAT 3 Nov, Mustufa 1, case 9874995: 'MOA Handwritten' under Kamal,
    who manages every company in that group). The page cannot say which company, so
    it sits with the borrower, where the bank files MOAs. Returns (party, subject)."""
    if dt != "trade_licence" or party != "guarantor":
        return party, subj
    borrower = [n for n in _roster_names(roster, "borrower") if not _CIF_ONLY.match(n)] \
        if isinstance(roster, dict) else []
    return "borrower", (borrower[0] if borrower else subj)


def _approval_email_prior_la(dt, file_name, raw_bytes):
    """Last year's approval email that carries last year's LA (or its approved
    structure sheet) as an attachment is the prior LA, not correspondence. Read
    cold it is an email, and the PY LA slot read missing although the pack held it
    (UAT 7 Nov, Lily: "Approval 2025.msg" with LA.xlsm and Structure_Sheet.xlsx).
    Only when the name dates it before this year, or the attached LA reads as a
    prior one: this cycle's own approval trail is still correspondence."""
    if dt not in ("correspondence", "additional", "") or not str(file_name or "").lower().endswith(".msg") \
            or not raw_bytes:
        return dt
    atts = _msg_prior_la_attachments(raw_bytes)
    if not atts:
        return dt
    years = [int(y) for y in re.findall(r"(?<!\d)(20\d{2})(?!\d)", re.sub(r"\(\d{4}_\d\d_\d\d_[\d_]+\)", "", str(file_name)))]
    known = False
    for _fn, blob in atts:
        try:
            known = known or bool(read_prior_la_workbook(blob))
        except Exception:
            pass
    if known or (years and max(years) < datetime.now(timezone.utc).year):
        return "la_prior"
    return dt


#: What a credit rating REPORT prints and an email about one does not: the bank's
#: rating reports are Moody's Risk Analyst (MRA) / CreditLens outputs.
_RATING_REPORT = re.compile(r"\bMRA\b|moody'?s|risk\s*analyst|credit\s*lens|creditlens|"
                            r"rating\s*(report|model|scorecard)|scorecard|obligor\s*risk\s*rating",
                            re.IGNORECASE)
_EMAIL_HEAD = re.compile(r"^\s*from\s*:.*?^\s*(sent|date)\s*:.*?^\s*subject\s*:",
                         re.IGNORECASE | re.MULTILINE | re.DOTALL)


def _email_parts(blob, name, is_msg):
    """(body text, [(attachment name, its text)]) when the file is an email - an
    Outlook .msg, or a PDF print of one (its first page opens with From / Sent /
    Subject) - else (None, []). A PDF print's later pages stand in for what it
    carried. An attachment with no text (a scan, a picture) has text None."""
    if is_msg or str(name).lower().endswith(".msg"):
        dp = _sibling("docprep")
        atts = []
        for fn, ab in (dp.msg_attachments(blob, max_files=20) or []):
            t = "\n".join(x for _p, _a, x in _pages_of(ab, fn or "", 1)) if ab and not _is_image(ab, fn or "") else ""
            atts.append((fn or "", t or None))
        return dp.msg_text(blob) or "", atts
    if blob[:5] == b"%PDF-":
        import io
        from pypdf import PdfReader
        pages = [(pg.extract_text() or "") for pg in PdfReader(io.BytesIO(blob)).pages[:30]]
        if pages and _EMAIL_HEAD.search(pages[0][:2500]):
            rest = "\n".join(pages[1:])
            return pages[0], ([("", rest)] if rest.strip() else [])
    return None, []


def _email_not_rating(body, atts):
    """True when an email the model typed as a credit rating carries no rating report
    (UAT 25 Nov: an email classified 'CLR - Credit Rating' at 92%). An email that
    talks about the rating is correspondence; it is the rating only when an
    attachment is the report. An attachment that cannot be read as text (a scan)
    leaves the model's call alone. Pure, so it is testable without a model."""
    if body is None:
        return False
    for fn, text in atts or []:
        if text is None or _RATING_REPORT.search(str(fn or "")) or _RATING_REPORT.search(text):
            return False
    return True


def _rb5_folder_type(dt, file_name):
    """The bank's 'CBRB Checks' folder holds its RB5 checks, and the filename
    rules here and in the browser already read it as cbrb (_commit_doc_types,
    CLASSIFY_RULES' category fallback). Read cold, its pages are blacklist /
    FIRCO screens, and the model kept typing them as dedupe: 'RB5 checks -
    classified under Dedupe' (UAT 27 Oct, Lalitha); a re-run moved three
    'CBRB Checks(...)' files - an SS deck and a party's check print - from
    cbrb to screening. So a `screening` verdict on a file in that folder, or
    on one named an RB5 / CBRB check, is the cbrb record; an ENC alert page
    there is what the bank calls its RB5 check (tester feedback, 26 Oct) and
    is typed `rb5` - _commit_doc_types still attaches it as screening, so the
    dedupe remarks keep its FIRCO result. A system-checks, ALOC or EMCR name
    inside the folder keeps its own type.

    A `cbrb` verdict on an ENC page there is the same RB5 check: two ENC prints
    of one pack were typed 'RB5 Checklist' and 'RB5 Checks' by the read alone
    (UAT 19 Nov, Pradeep, 9502116: 'the classification logic needs to be made
    consistent'). Every ENC page in the folder is `rb5`, however it was read."""
    if dt not in ("screening", "cbrb"):
        return dt
    name = str(file_name or "")
    inner = re.sub(r"^[^()]*\(\d{4}_\d\d_\d\d_\d\d_\d\d_\d\d\)\((.*)\)(\.[A-Za-z0-9]+)?$",
                   r"\1", name)
    m = re.match(r"^([^()]*)\(\d{4}_\d\d_\d\d_\d\d_\d\d_\d\d\)\(", name)
    folder = m.group(1) if m else ""
    in_folder = bool(re.search(r"cbrb[\s_-]*checks?", folder or name, re.IGNORECASE))
    named = bool(re.search(r"(^|[^a-z0-9])(rb\s*5|cbrb)\s*(checks?|checklist)", inner, re.IGNORECASE))
    if not (in_folder or named):
        return dt
    if re.search(r"system[\s_-]?checks?|systemcheck|systm[\s_-]?checks?|\baloc\b|\bemcr\b|dedupe",
                 inner, re.IGNORECASE):
        return dt
    if re.search(r"(^|[^a-z0-9])enc\d{6,}", inner, re.IGNORECASE):
        return "rb5"
    return "cbrb" if dt == "screening" else dt


_READ_ROOTS = ("_extract_unit_impl", "_classify_one", "_classify_read")
_READ_SIBLINGS = ("docprep", "pdfscan", "pdfbox", "cpuwork", "ccitt")


def _read_fingerprint(source, siblings=()):
    """A fingerprint of what a stored read depends on: the functions and constants its
    code reaches in `source`, comments aside, and the modules beside it that prepare a
    document. A stored read includes the steps run on the model's answer, so a helper
    counts as much as a prompt. A release that changes none of this keeps the reads: the
    whole file used to count, and every release moved cells nobody had touched."""
    defs = {}
    for n in ast.parse(source).body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs.setdefault(n.name, []).append(n)
        elif isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                while isinstance(t, (ast.Subscript, ast.Attribute)):
                    t = t.value
                if isinstance(t, ast.Name):
                    defs.setdefault(t.id, []).append(n)
    seen, todo = set(), list(_READ_ROOTS)
    while todo:
        k = todo.pop()
        if k in seen or k not in defs:
            continue
        seen.add(k)
        todo.extend(w.id for n in defs[k] for w in ast.walk(n) if isinstance(w, ast.Name))
    h = hashlib.sha256()
    for k in sorted(seen):
        for n in defs[k]:
            h.update(ast.dump(n).encode())
    for s in siblings:
        h.update(s.encode())
    return h.hexdigest()[:16]


def _read_memo_version():
    """What a stored read depends on, so a release that changes how a document is read
    reads it afresh instead of repeating the old answer (see _read_fingerprint)."""
    global _READ_MEMO_VERSION
    if not _READ_MEMO_VERSION:
        try:
            try:
                here = Path(__file__).resolve()
                sibs = [(here.parent / f"{m}.py").read_text(encoding="utf-8") for m in _READ_SIBLINGS
                        if (here.parent / f"{m}.py").exists()]
                _READ_MEMO_VERSION = _read_fingerprint(here.read_text(encoding="utf-8"), sibs)
            except Exception as e:
                # Reads then last only as long as this exact file, never across a change.
                print(f"la_read_memo fingerprint unavailable: {type(e).__name__}: {e}"[:300], flush=True)
                _READ_MEMO_VERSION = hashlib.sha256(open(__file__, "rb").read()).hexdigest()[:16]
        except Exception as e:
            print(f"la_read_memo version unavailable: {type(e).__name__}: {e}"[:300], flush=True)
            _READ_MEMO_VERSION = "unversioned"
    return _READ_MEMO_VERSION


_READ_MEMO_VERSION = ""


def _read_memo_key(kind, blob, **parts):
    """Identity of one model read: the exact bytes, what was asked of them, and
    this code's version. Pure, so it is testable without a model."""
    h = hashlib.sha256()
    h.update(blob or b"")
    h.update(json.dumps([kind, _read_memo_version(), parts], sort_keys=True, default=str).encode())
    return kind + ":" + h.hexdigest()


def _memo_get(key):
    try:
        rows = _exec("SELECT data FROM la_read_memo WHERE memo_key = %s", (key,), fetch=True)
        return json.loads(rows[0][0]) if rows else None
    except Exception as e:
        print(f"la_read_memo read failed: {type(e).__name__}: {e}"[:300], flush=True)
        return None     # no memo is a slower read, never a failed one


def _memo_put(key, value):
    try:
        _exec("INSERT INTO la_read_memo (memo_key, data, created_at) VALUES (%s, %s, %s) "
              "ON CONFLICT (memo_key) DO UPDATE SET data = EXCLUDED.data",
              (key, json.dumps(value, default=str), datetime.now(timezone.utc).isoformat()))
    except Exception as e:
        print(f"la_read_memo write failed: {type(e).__name__}: {e}"[:300], flush=True)


def _filename_party(name):
    """The party a file's own name states. The RM names the pack ('TL_Borrower_...',
    'BBGCMR_Co-Borrower.pdf'), which beats a model's read of the first pages: on
    CIF 9814593 the licence named TL_Borrower came back as a Saudi sister company
    and the borrower's profile lost it."""
    s = str(name or "")
    if re.search(r"(?<![a-z])co[\s._-]*(borrower|brw)", s, re.IGNORECASE):
        return "coborrower"
    if re.search(r"(?<![a-z])borrower(?![a-z])", s, re.IGNORECASE):
        return "borrower"
    return ""


def _named_party(party, name, subj, subj_cif, roster):
    """(party, subject) once the file's name has had its say. A declared CIF the
    document prints still wins: that is the RM's statement about this very party."""
    named = _filename_party(name)
    if not named or named == party:
        return party, subj
    if _cif_key(subj_cif) and _cif_key(subj_cif) in _roster_cifs(roster or {}):
        return party, subj
    # The model's subject belonged to the party it wrongly chose; it would be sent
    # to extraction as whose paper this is.
    keep = [n for n in _roster_names(roster or {}, "borrower") if not _CIF_ONLY.match(n)] \
        if named == "borrower" else []
    return named, (keep[0] if keep else "")


def _memo_claim(key, value, force=False):
    """The answer for this key: the first one stored wins, and whoever arrives second
    takes it. A pack can read the same bytes twice at once (a file attached under two
    slots), and the later read used to overwrite the stored one after the first had
    gone on the case, so run 1 kept one answer and every later run another (UAT 6 Nov:
    run 2 and 3 matched, run 1 did not). `force` is the RM's Retry, a new answer."""
    if force:
        _memo_put(key, value)
        return value
    try:
        _exec("INSERT INTO la_read_memo (memo_key, data, created_at) VALUES (%s, %s, %s) "
              "ON CONFLICT (memo_key) DO NOTHING",
              (key, json.dumps(value, default=str), datetime.now(timezone.utc).isoformat()))
    except Exception as e:
        print(f"la_read_memo claim failed: {type(e).__name__}: {e}"[:300], flush=True)
    return _memo_get(key) or value


async def _classify_one(ctx, file_id, roster=None):
    """One file's type and party. A file already read with the same bytes, name and
    declared roster answers from the memo, so re-running a pack cannot change its
    classification. Only a real answer is kept: a throttled or unreadable read may
    do better next time."""
    doc = await ctx.files.as_document(file_id)
    key = None
    if doc.get("bytes"):
        key = _read_memo_key("classify", doc["bytes"], name=doc.get("name") or "",
                             roster=roster or {})
        hit = _memo_get(key)
        if hit and hit.get("docType"):
            return {**hit, "fileId": file_id}
    out = await _classify_read(ctx, file_id, doc, roster)
    if key and out.get("docType"):
        return {**_memo_claim(key, out), "fileId": file_id}
    return out


async def _classify_read(ctx, file_id, doc, roster=None):
    raw = doc    # pre-conversion bytes: an email's attachments live in these
    # What the bytes are, not what the file is called. `.xlsm`, `.TIF` and a .doc
    # holding HTML all reached Converse mislabelled and came back as a parse
    # error, which fails the run and leaves the file looking unclassifiable.
    doc, prep_imgs, prep_note = _prepare_doc(doc)
    if doc is None:
        # Not a document in any format Converse reads - an Outlook .msg, in this
        # pack. Reported rather than raised: "unknown type" and "format not
        # readable" are different facts and a reviewer can act on the second one.
        return {"fileId": file_id, "docType": "", "confidence": 0.0, "note": prep_note}
    # Classify from the FIRST few pages only - the opening pages carry the
    # document's identity (letterhead, title, statement headers), and it keeps
    # tokens small. Capped by PAGES and not only by bytes: the pack holds a
    # 97-page trade-cycle listing in 1.78 MB, which passed the byte test
    # untouched and then failed the whole call with "prompt is too long: 206990
    # tokens > 200000 maximum". Density, not size, is what blows the context.
    if doc["format"] == "pdf" and doc["bytes"]:
        # A password-protected statement rejects the WHOLE Converse call, so the
        # file used to burn three attempts and land unclassified - six Bank of
        # Baroda e-statements in one validation pack fell to 'additional' this
        # way, with "Bank Statement" written in their own filenames. Unlock the
        # empty-password case (bank e-statements); when a real password guards
        # the pages, classify from the filename alone and say so.
        locked = False
        try:
            unlocked, locked = _sibling("docprep").pdf_unlock(doc["bytes"])
            if not locked:
                doc["bytes"] = unlocked
        except Exception:
            pass
        if locked:
            clf_doc = None
            prep_note = "; ".join(n for n in (
                prep_note, "password-protected PDF - its pages could NOT be "
                           "read; typed from the filename alone") if n)
        else:
            from rya.documents import split_pdf
            first = split_pdf(doc["bytes"], max_bytes=3_000_000,
                              max_pages=CLASSIFY_PAGES)[0]
            clf_doc = {"name": doc.get("name"), "format": "pdf", "bytes": first["bytes"]}
    else:
        # The same cap, for the format that has tabs instead of pages. A workbook
        # says what it is on its opening tab, and the file this exists for - the
        # customer's own prior LA - opens on one called "LA Renewal".
        plan = _workbook_plan(doc, CLASSIFY_SHEET_TOKENS)
        clf_doc = _workbook_unit(doc, plan[0]) if plan else doc
    # Scanned paper: the text parser behind a document block returns nothing for a
    # photographed page, so a scan classified on the document block alone is typed
    # off its filename or lands on 'unknown'. That is how the Glazier pack's FY2024
    # audited financials were dropped. Three page images are enough to type a
    # document - the letterhead, the title and the first table - and keep the
    # classification call cheap; an unsure first pass escalates below with more.
    # Eight pictures in document order: a screenshot deck's first three (by size)
    # were blacklist screens, and the RB5 exposure prints further down never
    # reached the classifier, so the whole deck was typed as screening.
    page_imgs, img_note = _page_image_docs(clf_doc or {}, cap=8)
    page_imgs = (page_imgs + prep_imgs)[:8]
    # Bedrock rejects any single document block over 4.5 MB outright, and non-PDF
    # formats have no page-split path - a 7 MB scan-dump .docx (the CBRB checklist
    # and system-check packs are Word files full of pasted screenshots) failed all
    # three attempts and the file sat unclassified. Drop the document block, keep
    # the embedded page images already harvested above, and say so.
    oversize_note = ""
    if clf_doc and clf_doc.get("format") != "pdf" and clf_doc.get("bytes") \
            and len(clf_doc["bytes"]) > 4_200_000:
        oversize_note = (f"file is {len(clf_doc['bytes']) // 1_048_576} MB, over the "
                         "4.5 MB document limit; classified from its embedded page "
                         "images and filename only")
        clf_doc = None
    # An email is usually a CARRIER: the thing to classify is what rides on it -
    # an MRA, a signed FOL, an AECB. Extraction already inlines those attachments;
    # classification used to see only the message body, so every such file typed
    # as correspondence or unknown. Inline the readable attachments here too,
    # first pages only, so the classifier types the email by its cargo.
    attach_docs = []
    if prep_note and "Outlook .msg" in prep_note and raw.get("bytes"):
        dp = _sibling("docprep")
        try:
            for fn, blob in dp.msg_attachments(raw["bytes"]):
                if len(attach_docs) >= 3:
                    break
                akind = dp.sniff(blob)
                if akind == "pdf" and blob:
                    # An encrypted attachment fails the WHOLE Converse call -
                    # Bedrock rejects any protected PDF, even one whose user
                    # password is empty (bank e-statements). Unlock what has no
                    # real password; skip what does, and classify off the email
                    # body and filename, which still name the statement.
                    blob, locked = dp.pdf_unlock(blob)
                    if locked:
                        prep_note = "; ".join(n for n in (
                            prep_note,
                            f"attachment {fn or 'document'} is a password-"
                            "protected PDF and was NOT read") if n)
                        continue
                    from rya.documents import split_pdf
                    try:
                        blob = split_pdf(blob, max_bytes=2_000_000,
                                         max_pages=CLASSIFY_PAGES)[0]["bytes"]
                    except Exception:
                        pass
                if akind in ("pdf", "docx", "xlsx", "txt", "csv", "html") \
                        and blob and len(blob) <= 3_000_000:
                    adoc = {"name": fn or "attachment", "format": akind,
                            "bytes": blob}
                    attach_docs.append(_converse_doc(adoc))
                    # A SCANNED attachment reaches the text parser as nothing -
                    # the same fact that created _page_image_docs for the main
                    # file. Render its opening pages too, or an emailed scan of
                    # an AECB still types as correspondence.
                    if len(page_imgs) < 3:
                        a_imgs, _an = _page_image_docs(adoc,
                                                       cap=3 - len(page_imgs))
                        page_imgs = (page_imgs + a_imgs)[:3]
        except Exception:
            pass
    # A converted fax or a photograph is itself an image block, with no document
    # block behind it, so it needs the same instruction even with nothing extra
    # attached.
    is_picture = bool(page_imgs) or (clf_doc or {}).get("format") in ("png", "jpeg", "gif", "webp")
    menu = "\n".join(f"- {k}: {v}" for k, v in CLASSIFY_DOC_HINTS.items())
    # The declared roster, when the case sent one: match the document's subject
    # against these EXACT names and assign the party the user declared. The
    # model still reads the page - a declared guarantor's company AECB is still
    # that guarantor's paper - but the role comes from the declaration, not a
    # guess. Names not on the roster fall back to the model's own judgement.
    roster_note = ""
    if isinstance(roster, dict):
        lines = []
        for key, label in (("borrower", "BORROWER"), ("coBorrowerNames", "CO-BORROWER"),
                           ("guarantorNames", "GUARANTOR"),
                           ("corpGuarantorNames", "CORPORATE GUARANTOR"),
                           ("relatedPartyNames", "RELATED PARTY")):
            v = roster.get(key)
            names = [n.strip() for n in (v.split(";") if isinstance(v, str) else (v or [])) if str(n).strip()]
            # Parties declared by CIF (UAT 27 Oct, Lalitha, case 9316628): the
            # model can only match those through the CIF the document prints.
            dc = _declared_cifs(roster, key) if key != "borrower" else {}
            if key == "borrower" and len(_cif_key(roster.get("caseCif"))) >= 4:
                dc = {n: _cif_key(roster.get("caseCif")) for n in (names or [""])}
            lines += [f"- {label}: {n}" + (f" (CIF {dc[n]})" if dc.get(n) else "")
                      for n in names]
            lines += [f"- {label}: the party with CIF {c}" for n, c in dc.items()
                      if n not in names]
        if lines:
            roster_note = ("\nThe user DECLARED these parties on this renewal:\n"
                           + "\n".join(lines)
                           + "\nWhen the document's subject matches one of these names "
                             "(tolerate spelling/abbreviation variants), set `party` to that "
                             "declared role and `subjectName` to the declared spelling (a "
                             "CORPORATE GUARANTOR's document gets party 'corp_guarantor'). A "
                             "declared RELATED PARTY's document gets party 'related' - NEVER "
                             "'borrower': a sister company's licence, CBRB or screening is "
                             "that entity's, not the borrower's. The declared parties are "
                             "DISTINCT entities: never map a document naming one of them "
                             "onto another merely because their names share a prefix or "
                             "group word - sister companies differ by exactly one word. A "
                             "document must match ONE declared name decisively or none. "
                             "A declared name that carries a qualifier (a branch such as "
                             "'- UAQ Branch', 'FZE', 'Br.', a place name) matches ONLY a "
                             "document that itself carries that qualifier; the bare company "
                             "name without it is a DIFFERENT entity - the parent company - "
                             "and is never mapped onto the branch. A document that covers "
                             "the borrower TOGETHER with other group companies (a combined, "
                             "consolidated or group report) is the BORROWER's document. "
                             "A party listed by CIF is matched by the CIF the "
                             "document prints (leading zeros do not matter), never "
                             "by guessing a name for it. "
                             "Only judge the role yourself "
                             "when the subject matches none of them."
                           + ("" if roster.get("borrower") else
                              " NO BORROWER WAS DECLARED (the RM gave only the LA reference): "
                              "a COMPANY that matches NONE of the declared names is the "
                              "BORROWER itself - set party 'borrower' - never 'related'. "
                              "'related' is only for a company declared as a related party. "
                              "This applies to companies only: a PERSON (a passport, visa, "
                              "Emirates ID, net worth statement, personal AECB or screening "
                              "print) is never the borrower - an undeclared person's document "
                              "gets party 'related' with subjectName set to that person."))

    async def _ask(doc_blocks, picture):
        return await ctx.llm.respond(
            route="classify", schema=_classify_schema(),
            system="You classify a single banking document for a loan-renewal file. "
                   "Choose the ONE docType it best matches from this list; use 'unknown' only "
                   "if none fit. Judge by the document's CONTENT (titles, headers, tables), not "
                   "just its filename - a credit file is foldered by whoever collected it, so "
                   "the folder prefix in the name is a hint and nothing more. A file collected "
                   "under an 'Additional Documents' or 'Supporting' folder is NOT thereby "
                   "'additional': read what the document itself is and give it its specific "
                   "type; 'additional' is a last resort for papers that genuinely fit no "
                   "category, never a home for files whose folder said so.\n"
                   "The lender you are classifying for is " + OUR_BANK + ". Several types below "
                   "turn on whose paper a document is; decide that from the LETTERHEAD.\n"
                   "Also report WHO the document is about: `subjectName` is the entity or person "
                   "named as its subject (the company on a trade licence, the individual on a "
                   "personal AECB, the entity on a CBRB) - a renewal pack holds several AECBs and "
                   "CBRBs for different parties and the reviewer must see which is whose. `party` "
                   "is your best judgement of that subject's role on the renewal.\n" + menu
                   + roster_note
                   + ("\nThis file's pages could NOT be read at all (password-protected "
                      "or oversize), so the filename and its folder prefix are the ONLY "
                      "signal you have: type the document from them. A credit-pack upload "
                      "is prefixed with the folder it was collected under - 'Bank "
                      "Statement(...)' wrapping a bank's e-statement name IS a bank "
                      "statement - and a wrong-but-reasonable type a reviewer can correct "
                      "beats 'unknown', which tells them nothing."
                      if not clf_doc and not page_imgs and not attach_docs else "")
                   + ("\nThis file is an EMAIL and its document attachment(s) are included "
                      "after the message body. An email is usually just the carrier: if an "
                      "attachment is the substance (a report, statement, licence, offer "
                      "letter), classify the file AS that attachment's type and name the "
                      "attachment's subject; use 'correspondence' only when the message "
                      "itself is the substance (an approval, a waiver, a discussion)."
                      if attach_docs else "")
                   + ("\nThis document is scanned paper, so its text layer may be empty; the "
                      "images attached are photographs of its opening pages. Type it from "
                      "those. A page may be sideways - paper gets fed into a scanner "
                      "rotated - so read it at whatever angle it is."
                      if picture else ""),
            # The model gets the ORIGINAL filename as text - it is a real signal for
            # typing - while the attached document carries the sanitised label.
            input={"fileName": doc.get("name") or ""},
            documents=doc_blocks,
        )

    res = await _ask(_uniq_doc_blocks(
        ([_converse_doc(clf_doc)] if clf_doc else []) + [*page_imgs, *attach_docs]),
        is_picture)
    out = res.json or {}
    dt = out.get("docType") or "unknown"
    conf = out.get("confidence") or 0.0
    # Second look for the unsure cases - image-heavy packs whose identity is not
    # on the first three pages (a cover sheet, a consent form, then the report).
    # One retry, deeper: twice the pages of text and up to 8 page images. Only
    # PDFs escalate - a workbook or photo already went over whole. A PDF that
    # landed on `additional` escalates too, scanned OR digital, unless the first
    # pass was already certain: the catch-all is where unrecognised documents
    # fall, so a sub-certain `additional` means the first pass saw too little
    # to type it (the Extravo ID pack typed `additional` at 0.85 over 3 page
    # images; a digital id.pdf typed `additional` at 0.70 and never escalated
    # because it was not a picture).
    unsure = dt == "unknown" or conf < 0.55 or \
        (dt == "additional" and (is_picture or conf < 0.9))
    if unsure and doc.get("format") == "pdf" and doc.get("bytes"):
        try:
            from rya.documents import split_pdf
            deeper = split_pdf(doc["bytes"], max_bytes=3_000_000,
                               max_pages=CLASSIFY_PAGES * 2)[0]
            deep_doc = {"name": doc.get("name"), "format": "pdf", "bytes": deeper["bytes"]}
            deep_imgs, _n = _page_image_docs(deep_doc, cap=8)
            deep_imgs = (deep_imgs + prep_imgs)[:8]
            res2 = await _ask(_uniq_doc_blocks(
                [_converse_doc(deep_doc), *deep_imgs, *attach_docs]),
                bool(deep_imgs) or is_picture)
            out2 = res2.json or {}
            dt2 = out2.get("docType") or "unknown"
            conf2 = out2.get("confidence") or 0.0
            # Adopt the deeper answer when it is more confident, and also when
            # the first pass only reached the catch-all: a SPECIFIC type seen
            # over 8 page images beats `additional` guessed over 3, whatever
            # the stated confidences say.
            better = conf2 > conf or (dt == "additional" and
                                      dt2 not in ("unknown", "additional"))
            if dt2 != "unknown" and better:
                out, dt = out2, dt2
        except Exception:
            pass    # the first answer stands; escalation is best-effort
    # A 'System Checks' / '<CIF>_SystemCheck' Word file is pasted screenshots of our
    # own screens (Reject Enquiry, RAK-Loans, RAK-Cards, Finacle CRM), and the model
    # can read those as an exposure print. The name is unambiguous on these packs -
    # measured on 11 real ones, 1 still read as bank_exposure after the hint - so the
    # name settles that one confusion and nothing else.
    _inner = re.sub(r"^[^()]*\(\d{4}_\d\d_\d\d_\d\d_\d\d_\d\d\)\((.*)\)(\.[A-Za-z0-9]+)?$",
                    r"\1", str((doc or {}).get("name") or ""))
    if dt == "bank_exposure" and re.search(r"system[\s_-]?checks?|systemcheck|systm[\s_-]?checks?",
                                           _inner, re.IGNORECASE):
        dt = "screening"
        out = {**out, "confidence": max(float(out.get("confidence") or 0), 0.9)}
    # The bank's Finacle CRM print saved per party ("Finacle CRM - Mosina Begum.pdf")
    # read as a system check: four of a pack's six went to `screening`, and their cards
    # and loans never reached Group Exposure (UAT 9 Nov, Nithyalakshmi B8).
    elif dt == "screening" and re.search(r"(^|[^a-z])(finacle[\s_-]*crm|crm[\s_-]*report|cxm[\s_-]*exp|cer[\s_-])",
                                         _inner, re.IGNORECASE) \
            and not re.search(r"system[\s_-]?checks?|systemcheck|systm[\s_-]?checks?", _inner, re.IGNORECASE):
        dt = "bank_exposure"
    # A corporate tax PAYMENT read as a VAT return (a real pack, 26 Oct: "CT Payment
    # LLC.pdf" at 60%). The file name settles it only when it names CT and not VAT.
    if dt == "vat_returns" and re.search(r"(^|[^a-z])(ct|corporate[\s_-]*tax)([^a-z]|$)", _inner, re.IGNORECASE) \
            and not re.search(r"vat", _inner, re.IGNORECASE):
        dt = "corporate_tax"
    # Each party's ENC (FIRCO / OFAC) screen filed in the bank's "CBRB Checks"
    # folder is what the bank calls its RB5 check (tester feedback, 26 Oct); read
    # cold, the page is a generic screening print. It is typed RB5 and still
    # attached as screening at commit, so the dedupe remarks keep its result.
    dt = _rb5_folder_type(dt, str((doc or {}).get("name") or ""))
    dt = _approval_email_prior_la(dt, str((doc or {}).get("name") or ""), (raw or {}).get("bytes"))
    if dt == "rating":
        try:
            body, atts = _email_parts((raw or {}).get("bytes") or b"", str((raw or {}).get("name") or ""),
                                      "Outlook .msg" in (prep_note or ""))
        except Exception:
            body, atts = None, []
        if _email_not_rating(body, atts):
            dt = "correspondence"
            out = {**out, "confidence": min(float(out.get("confidence") or 0), 0.6)}
            prep_note = "; ".join(n for n in (
                prep_note, "an email typed as a credit rating, but nothing it carries is a rating "
                           "report - typed correspondence; check it") if n)
    party = out.get("party") or ""
    # A document ABOUT a company that is not the declared borrower or a declared
    # co-borrower is a related party's, whatever the model called it. The one
    # CMR in a real pack was the sister company's; tagged 'borrower', its industry
    # code and CIF seated in the borrower's own cells. People are left to the
    # model's judgement (a partner's paper is the guarantor's, not 'related').
    # A company the RM declared as a CORPORATE GUARANTOR gets that tag even when
    # the model said 'related' (a guarantor is a related party too, so the model
    # is not wrong - but the LA's corporate-guarantor cells read the finer tag).
    # The rules live in _roster_party: a declared CIF the document prints wins,
    # and the related-party rule only runs when a borrower was declared by name.
    subj = str(out.get("subjectName") or "").strip()
    party = _roster_party(roster, subj, out.get("subjectCif"), party)
    party, subj = _named_party(party, (doc or {}).get("name"), subj, out.get("subjectCif"), roster)
    party, subj = _constitution_party(dt, party, subj, roster)
    # The CIF as the document prints it, digits only - the wizard opens the case
    # under this instead of minting a timestamp when the RM never named one.
    cif_digits = re.sub(r"\D", "", str(out.get("subjectCif") or ""))
    note = "; ".join(n for n in (prep_note, img_note, oversize_note) if n)
    covered = []
    for n in (out.get("coveredNames") or []) if isinstance(out.get("coveredNames"), list) else []:
        n = str(n or "").strip()
        if n and n.lower() not in {c.lower() for c in covered}:
            covered.append(n[:120])
    return {"fileId": file_id, "docType": "" if dt == "unknown" else dt,
            "confidence": out.get("confidence"),
            "subjectName": subj,
            **({"coveredNames": covered[:12]} if len(covered) > 1 else {}),
            "subjectCif": cif_digits if 4 <= len(cif_digits) <= 12 else "",
            "party": "" if party == "unknown" else party,
            **({"note": note[:300]} if note else {})}


def _cls_meta(a):
    """The classification confidence, source and hand-confirmed flag a commit carries."""
    a = a or {}
    out = {}
    try:
        c = a.get("conf")
        if c is not None and 0 <= float(c) <= 1:
            out["conf"] = round(float(c), 3)
    except (TypeError, ValueError):
        pass
    if a.get("src") in ("ai", "human"):
        out["src"] = a["src"]
    if a.get("byHand"):
        out["byHand"] = True
    cif = re.sub(r"\D", "", str(a.get("cif") or ""))
    if 4 <= len(cif) <= 12:
        out["cif"] = cif
    return out


async def handle_classify_commit(ctx, event):
    """Attach a batch of already-stored files to the case under reviewer-confirmed
    docTypes, then run the normal checklist/fan-out. Used by bulk ZIP upload after
    the analyst confirms each file's type."""
    p = event.payload or {}
    cif = str(p.get("cif") or "").strip()
    assignments = p.get("assignments") or []
    if not cif or not assignments:
        return {"ignored": "commit without cif/assignments"}
    case = await ctx.memory.get(f"case:{cif}", scope="agent")
    if case is None:
        return {"ignored": f"no open case for CIF {cif}"}
    attached = 0
    fresh = set()
    for a in assignments:
        doc_type = (a or {}).get("docType")
        file_id = (a or {}).get("fileId")
        file_name = (a or {}).get("name")
        if not doc_type or not file_id:
            continue
        # The reviewer's party tag for this FILE (borrower / coborrower /
        # guarantor, plus the subject's name when known). Kept on the case so
        # extraction can tell the model whose document it is reading - on a
        # multi-party pack two guarantors' AECBs merge under one docType, and
        # attribution must not rest on the page restating the name.
        party = str((a or {}).get("party") or "").strip().lower()
        subject = str((a or {}).get("subject") or "").strip()
        # The classification confidence and who decided go with it (bank, 23 Nov):
        # without them a case opened in another browser shows no confidence at all.
        meta = _cls_meta(a)
        if party and party != "unknown" or subject or meta:
            case.setdefault("fileParty", {})[str(file_id)] = {
                "party": party, "subject": subject, **meta}
        for dt in _commit_doc_types(doc_type, file_name):
            if _attach_file(case, dt, file_id):
                attached += 1
                fresh.add(file_id)
    result = await _finalize_case(ctx, cif, case, fresh_ids=fresh)
    result["attached"] = attached
    return result



# ---- human-in-the-loop: reviewer fills low-confidence "Not available" fields
def _case_cif(case_id, claimed_cif):
    """Resolve a case's CIF, refusing the write when the caller claims a different
    one. Returns (cif, None) on success or (None, reason) on refusal."""
    rows = _exec("SELECT cif FROM la_renewals WHERE case_id = %s", (case_id,), fetch=True)
    if not rows:
        return None, f"unknown case {case_id}"
    cif = rows[0][0]
    if claimed_cif is not None and str(claimed_cif) != str(cif):
        return None, "cif does not match case - write refused"
    return cif, None


async def handle_overrides(ctx, event):
    """A reviewer edited one or more LA cells. Any cell is editable, not only the
    ones extraction left blank: `originalValue` carries whatever the machine had,
    so the change is visible and the audit trail survives. Values are staged
    keyed by case; the gated write (la.update_record) applies them tagged as
    human-entered, so provenance stays honest.

    Each field is {key, value, sectionKey?, cell?, originalValue?}. On the SME LA
    path the UI sends sectionKey + cell and `key` is "<sectionKey>!<cell>"; the
    legacy path sends a bare rendered-field key and no section."""
    p = event.payload or {}
    case_id = p.get("caseId")
    fields = p.get("fields") or []
    if not case_id or not fields:
        return {"ignored": "overrides without caseId/fields"}
    _, refused = _case_cif(case_id, p.get("cif"))
    if refused:
        return {"ignored": refused}
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    entered_by = p.get("enteredBy") or "reviewer"
    saved = 0
    for f in fields:
        section = (f.get("sectionKey") or "").strip() or None
        cell = (f.get("cell") or "").strip() or None
        key = (f.get("key") or "").strip() or (f"{section}!{cell}" if section and cell else "")
        value = (f.get("value") or "").strip()
        original = f.get("originalValue")
        original = None if original is None else str(original).strip()
        if not key:
            continue
        if not value:
            # An empty value is the reviewer clearing their own edit, restoring the
            # machine value. Without the delete the override resurrects on reload.
            if f.get("cleared"):
                _exec("DELETE FROM la_overrides WHERE case_id = %s AND field_key = %s",
                      (case_id, key))
                saved += 1
            continue
        cols = (case_id, key, value, entered_by, now, section, cell, original)
        if DB_URL:
            _exec("INSERT INTO la_overrides (case_id, field_key, value, entered_by, created_at, "
                  "section_key, cell, original_value) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                  "ON CONFLICT (case_id, field_key) DO UPDATE SET value = EXCLUDED.value, "
                  "entered_by = EXCLUDED.entered_by, created_at = EXCLUDED.created_at, "
                  "section_key = EXCLUDED.section_key, cell = EXCLUDED.cell, "
                  "original_value = COALESCE(la_overrides.original_value, EXCLUDED.original_value)",
                  cols)
        else:
            # Keep the FIRST original_value seen: on a second edit of the same cell
            # the machine value is what we still want to compare against.
            prior = _exec("SELECT original_value FROM la_overrides WHERE case_id = %s "
                          "AND field_key = %s", (case_id, key), fetch=True)
            if prior and prior[0][0] is not None:
                cols = cols[:7] + (prior[0][0],)
            _exec("INSERT OR REPLACE INTO la_overrides (case_id, field_key, value, entered_by, "
                  "created_at, section_key, cell, original_value) "
                  "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", cols)
        saved += 1
    return {"caseId": case_id, "saved": saved}


# ---- human-in-the-loop: reviewer feedback on a section ----------------------
FEEDBACK_KINDS = ["wrong_value", "wrong_source", "missing", "format", "guidance"]


async def handle_section_feedback(ctx, event):
    """A reviewer left feedback on one LA section (optionally one cell). This is
    the learning signal from workshop item 8: an override fixes THIS case, feedback
    says what the agent should do differently on the NEXT one. Append-only - the
    accumulated history per section_key is what tells us which extractor or prompt
    to fix, so nothing is ever overwritten or deduplicated here."""
    p = event.payload or {}
    case_id = p.get("caseId")
    section = (p.get("sectionKey") or "").strip()
    comment = (p.get("comment") or "").strip()
    if not case_id or not section or not comment:
        return {"ignored": "feedback without caseId/sectionKey/comment"}
    cif, refused = _case_cif(case_id, p.get("cif"))
    if refused:
        return {"ignored": refused}
    from datetime import datetime, timezone
    import uuid
    kind = (p.get("kind") or "").strip()
    if kind and kind not in FEEDBACK_KINDS:
        kind = ""
    now = datetime.now(timezone.utc).isoformat()
    fid = f"fb-{uuid.uuid4().hex[:12]}"
    _exec("INSERT INTO la_section_feedback (feedback_id, case_id, cif, section_key, cell, "
          "kind, comment, author, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
          (fid, case_id, str(cif), section, (p.get("cell") or "").strip() or None,
           kind or None, comment, p.get("author") or "reviewer", now))
    return {"feedbackId": fid, "caseId": case_id, "sectionKey": section, "createdAt": now}


async def handle_review_state(ctx, event):
    """Read back everything a reviewer has contributed to a case - cell edits and
    section feedback - so the review screen survives a reload. Read-only."""
    p = event.payload or {}
    case_id = p.get("caseId")
    if not case_id:
        return {"ignored": "review.state without caseId"}
    ovr = _exec("SELECT field_key, value, entered_by, created_at, section_key, cell, "
                "original_value FROM la_overrides WHERE case_id = %s", (case_id,), fetch=True)
    fb = _exec("SELECT feedback_id, section_key, cell, kind, comment, author, created_at "
               "FROM la_section_feedback WHERE case_id = %s ORDER BY created_at",
               (case_id,), fetch=True)
    return {
        "caseId": case_id,
        "edits": [{"key": r[0], "value": r[1], "enteredBy": r[2], "createdAt": r[3],
                   "sectionKey": r[4], "cell": r[5], "originalValue": r[6]}
                  for r in (ovr or [])],
        "feedback": [{"feedbackId": r[0], "sectionKey": r[1], "cell": r[2], "kind": r[3],
                      "comment": r[4], "author": r[5], "createdAt": r[6]}
                     for r in (fb or [])],
    }


# ---- showing a reviewer where a figure came from ----------------------------
# ---- Evidence for one LA cell: the page image with the figure boxed ---------------
# "Where did this number come from?" answered with the source itself. A PDF page is
# rendered and the figure boxed from the PDF's own character positions; a workbook
# returns the sheet, the cell and its neighbours; an email returns the quoted line.
# Read-only, and only for a value this case's own extraction recorded (the same
# refusal rule source.locate applies), so it cannot be used to read arbitrary files.
# ---- la_cache: one row per key (see the schema note) -------------------------------
_MIGRATE_PREFIXES = ("verify:", "flags:", "copilot:")   # small records worth carrying over
_purged = {"done": False}


def _purge_memory_bloat():
    """Once per process: take the bulky evidence caches that releases 25-30 wrote into
    the agent memory scope back out of it, in one atomic statement."""
    if _purged["done"] or not DB_URL:
        return
    _purged["done"] = True
    try:
        _exec("""UPDATE rya_memory SET data = jsonb_set(data, '{kv}', COALESCE(
                   (SELECT jsonb_object_agg(k, v) FROM jsonb_each(data->'kv') e(k, v)
                     WHERE k !~ '^(ftext|corpus|ocr|ocri):'), '{}'::jsonb))
                 WHERE EXISTS (SELECT 1 FROM jsonb_object_keys(data->'kv') k
                                WHERE k ~ '^(ftext|corpus|ocr|ocri):')""")
    except Exception:
        pass


async def _kv_get(ctx, key):
    _purge_memory_bloat()
    rows = _exec("SELECT v FROM la_cache WHERE k = %s", (key,), fetch=True)
    if rows:
        try:
            return json.loads(rows[0][0])
        except Exception:
            return None
    if key.startswith(_MIGRATE_PREFIXES):
        # written by an earlier release into ctx.memory: carry it over once
        try:
            old = await ctx.memory.get(key, scope="agent")
        except Exception:
            old = None
        if old is not None:
            _kv_put(key, old)
            return old
    return None


def _kv_put(key, value):
    _exec("INSERT INTO la_cache (k, v) VALUES (%s, %s) ON CONFLICT (k) DO UPDATE SET v = EXCLUDED.v",
          (key, json.dumps(value, default=str)))


async def _kv_set(ctx, key, value):
    _kv_put(key, value)
    return value


def _ev_render_png(pdf_bytes, local_page, needles, max_w=1150, color=(220, 38, 38)):
    """Page image (JPEG data URL) with every occurrence of the first needle printed
    on the page boxed, plus the box rectangles. None when the renderer is missing."""
    try:
        import pypdfium2 as pdfium
        import importlib; importlib.import_module("PIL.ImageDraw")   # the renderer needs PIL
    except Exception:
        return None
    try:
        doc = pdfium.PdfDocument(pdf_bytes)
        idx = max(0, min(int(local_page or 1) - 1, len(doc) - 1))
        page = doc[idx]
        w, h = page.get_size()
        scale = min(2.0, max_w / float(w or 612))
        boxes = []
        row_l = None
        try:
            tp = page.get_textpage()
            for needle in needles:
                if not needle:
                    continue
                srch = tp.search(str(needle), match_case=False, match_whole_word=False)
                occ = srch.get_next()
                found = []
                while occ and len(found) < 6:
                    i0, cnt = occ
                    xs = [tp.get_charbox(i) for i in range(i0, i0 + cnt)]
                    if xs:
                        found.append((min(b[0] for b in xs), min(b[1] for b in xs),
                                      max(b[2] for b in xs), max(b[3] for b in xs)))
                    occ = srch.get_next()
                if found:
                    boxes = found
                    break
            if boxes:
                # The row's label: the nearest run of words to the left of the figure
                # on the same line (skipping note numbers and other years' figures).
                l0, b0, r0, t0 = boxes[0]
                left = []
                for i in range(tp.count_chars()):
                    cl, cb, cr, ct = tp.get_charbox(i)
                    if cr - cl <= 0 or cr >= l0 - 1:
                        continue
                    if b0 - 1 <= (cb + ct) / 2 <= t0 + 1:
                        left.append((cl, cr, tp.get_text_range(i, 1)))
                left.sort()
                runs, cur = [], []
                for ch in left:
                    if cur and ch[0] - cur[-1][1] > 12:
                        runs.append(cur)
                        cur = []
                    cur.append(ch)
                if cur:
                    runs.append(cur)
                for run in reversed(runs):
                    if re.search(r"[A-Za-z\u0600-\u06FF]{2,}", "".join(c[2] for c in run)):
                        row_l = run[0][0]
                        break
        except Exception:
            boxes = []
        pil = page.render(scale=scale).to_pil().convert("RGB")
        px = [[l * scale - 4, (h - t) * scale - 4, r * scale + 4, (h - b) * scale + 4] for (l, b, r, t) in boxes]
        res = _ev_annotate(pil, px, row_l * scale if row_l is not None else None, color)
        res.update({"imgPage": idx + 1, "pageCount": len(doc)})
        return res
    except Exception:
        return None


def _ev_annotate(pil, px, row_lx=None, color=(220, 38, 38)):
    """Draw the boxes (image pixels) on `pil` and return the page image, plus a crop
    of the figure with its row label for the narrow answer panel."""
    import base64
    import io
    from PIL import Image, ImageDraw
    draw = ImageDraw.Draw(pil)
    for (x0, y0, x1, y1) in px:
        draw.rectangle([x0, y0, x1, y1], outline=color, width=3)
    buf = io.BytesIO()
    pil.save(buf, format="JPEG", quality=78)
    res = {"image": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(),
           "boxes": [list(map(round, b)) for b in px], "width": pil.width, "height": pil.height}
    if px:
        # The boxed figure and the label its row starts with. When the two sit far
        # apart on a wide page, the two pieces are set side by side.
        bx0, by0, bx1, by1 = [round(v) for v in px[0]]
        y0, y1 = max(0, by0 - 120), min(pil.height, by1 + 120)
        lx = int(row_lx) - 12 if row_lx is not None else None
        if lx is None or bx1 + 30 - lx <= 760:
            x0 = max(0, min(lx if lx is not None else bx0 - 300, bx0 - 300))
            x1 = min(pil.width, max(bx1 + 40, x0 + 660))
            band = pil.crop((x0, y0, x1, y1))
        else:
            left = pil.crop((max(0, lx), y0, min(pil.width, lx + 380), y1))
            right = pil.crop((max(0, bx0 - 280), y0, min(pil.width, bx1 + 30), y1))
            band = Image.new("RGB", (left.width + right.width + 22, y1 - y0), (238, 238, 236))
            band.paste(left, (0, 0))
            band.paste(right, (left.width + 22, 0))
            dr = ImageDraw.Draw(band)
            for yy in range(4, band.height, 9):
                dr.line([(left.width + 11, yy), (left.width + 11, yy + 4)], fill=(150, 150, 150), width=1)
        cb = io.BytesIO()
        band.save(cb, format="JPEG", quality=82)
        res["crop"] = "data:image/jpeg;base64," + base64.b64encode(cb.getvalue()).decode()
    return res


# ---- OCR for pages with no text layer (scans, screenshots) ----------------------
# A scanned page has nothing for the text search to match, which left a third of a
# typical pack's figures with a citation and no box. RapidOCR runs locally on CPU
# (no document leaves the task), returns each text line with its position, and is
# loaded once per process. Absent the package, every caller falls back cleanly.
_OCR = {"engine": None}


def _ocr_engine():
    if _OCR["engine"] is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _OCR["engine"] = RapidOCR()
        except Exception:
            _OCR["engine"] = False
    return _OCR["engine"] or None


def _ocr_lines(pil):
    """[(x0, y0, x1, y1, text, confidence)] in the image's own pixels, or None."""
    eng = _ocr_engine()
    if not eng:
        return None
    try:
        import numpy as np
        res, _ = eng(np.array(pil.convert("RGB")))
    except Exception:
        return None
    out = []
    for quad, text, conf in res or []:
        xs = [p[0] for p in quad]
        ys = [p[1] for p in quad]
        out.append((min(xs), min(ys), max(xs), max(ys), str(text), float(conf)))
    return out


def _ocr_find(lines, needles):
    """The first needle found in the OCR lines: (box, label, needle, row label x)."""
    def norm(s):
        return re.sub(r"\s+", "", str(s)).lower()
    for lbl, n in needles:
        if not n or len(norm(n)) < 2:
            continue
        nn = norm(n)
        nd = nn.replace(",", "")
        for (x0, y0, x1, y1, t, c) in lines:
            if c < 0.5:
                continue
            tt = norm(t)
            i, ln = tt.find(nn), len(nn)
            if i < 0 and re.search(r"\d", nd):
                tt = tt.replace(",", "")
                i, ln = tt.find(nd), len(nd)
                # a digit run must not be part of a longer number
                if i >= 0 and ((i > 0 and tt[i - 1].isdigit()) or (i + ln < len(tt) and tt[i + ln].isdigit())):
                    i = -1
            if i < 0:
                continue
            w, L = x1 - x0, max(1, len(tt))
            box = [x0 + w * i / L - 3, y0 - 3, x0 + w * (i + ln) / L + 3, y1 + 3]
            # the row label: nearest line to the left on the same row that has words
            row_lx = None
            mid = (y0 + y1) / 2
            best = None
            for (a0, b0, a1, b1, tx, cc) in lines:
                if a1 <= box[0] and b0 <= mid <= b1 and re.search(r"[A-Za-z؀-ۿ]{2,}", tx):
                    if best is None or a1 > best[2]:
                        best = (a0, b0, a1)
            if best:
                row_lx = best[0]
            return box, lbl, n, row_lx
    return None


def _ev_ocr_pdf(pdf_bytes, order, needles, cache, file_id, want_image=True, max_w=1150):
    """OCR the given 0-based pages in order until a needle is found. Returns
    {page index, box, variant, needle, image fields} or None."""
    try:
        import pypdfium2 as pdfium
    except Exception:
        return None
    if not _ocr_engine():
        return None
    try:
        doc = pdfium.PdfDocument(pdf_bytes)
    except Exception:
        return None
    for idx in order:
        if idx < 0 or idx >= len(doc):
            continue
        page = doc[idx]
        w, _h = page.get_size()
        scale = min(2.0, max_w / float(w or 612))
        key = ("ocr", file_id, idx)
        pil = None
        if key not in cache:
            pil = page.render(scale=scale).to_pil().convert("RGB")
            cache[key] = _ocr_lines(pil) or []
        hit = _ocr_find(cache[key], needles)
        if not hit:
            continue
        box, lbl, n, row_lx = hit
        out = {"idx": idx, "variant": lbl, "needle": n, "pageCount": len(doc)}
        if want_image:
            pil = pil or page.render(scale=scale).to_pil().convert("RGB")
            out.update(_ev_annotate(pil, [box], row_lx))
            out["imgPage"] = idx + 1
        return out
    return None


def _ev_ocr_images(images, needles, cache, file_id, want_image=True):
    """OCR embedded pictures (a screenshot deck) in order; returns the first hit."""
    try:
        import io
        from PIL import Image
    except Exception:
        return None
    if not _ocr_engine():
        return None
    for k, (name, data) in enumerate(images):
        key = ("ocri", file_id, name)
        pil = None
        if key not in cache:
            try:
                pil = Image.open(io.BytesIO(data)).convert("RGB")
                if pil.width > 1600:
                    pil = pil.resize((1600, round(pil.height * 1600 / pil.width)))
            except Exception:
                cache[key] = []
                continue
            cache[key] = _ocr_lines(pil) or []
        hit = _ocr_find(cache[key], needles)
        if not hit:
            continue
        box, lbl, n, row_lx = hit
        out = {"shot": k + 1, "shots": len(images), "variant": lbl, "needle": n}
        if want_image:
            if pil is None:
                pil = Image.open(io.BytesIO(data)).convert("RGB")
                if pil.width > 1600:
                    pil = pil.resize((1600, round(pil.height * 1600 / pil.width)))
            out.update(_ev_annotate(pil, [box], row_lx))
        return out
    return None


def _docx_images(blob, limit=40):
    """The pictures embedded in a .docx, in document order where it can tell."""
    try:
        import io
        import zipfile
        z = zipfile.ZipFile(io.BytesIO(blob))
    except Exception:
        return []
    names = [n for n in z.namelist() if n.startswith("word/media/") and n.lower().endswith((".png", ".jpg", ".jpeg"))]
    try:
        rels = z.read("word/_rels/document.xml.rels").decode("utf-8", "ignore")
        doc = z.read("word/document.xml").decode("utf-8", "ignore")
        rid = dict(re.findall(r'Id="([^"]+)"[^>]*Target="(media/[^"]+)"', rels))
        order = []
        for r in re.findall(r'r:embed="([^"]+)"', doc):
            t = rid.get(r)
            if t and "word/" + t not in order:
                order.append("word/" + t)
        names = [n for n in order if n in names] + [n for n in names if n not in order]
    except Exception:
        names.sort(key=lambda n: int(re.sub(r"\D", "", n) or 0))
    return [(n, z.read(n)) for n in names[:limit]]


async def _ocr_load(ctx, cache, kind, file_id, keys):
    """Bring OCR results already stored for these pages (or pictures) into the cache:
    a page is read with OCR once per file, not once per question."""
    loaded = cache.setdefault("_ocr_loaded", set())
    for k in keys:
        ck = (kind, file_id, k)
        if ck in cache:
            continue
        try:
            v = await _kv_get(ctx, f"{kind}:{file_id}:{k}")
        except Exception:
            v = None
        if isinstance(v, list):
            cache[ck] = [tuple(x) for x in v]
            loaded.add(ck)


async def _ocr_save(ctx, cache, file_id):
    loaded = cache.setdefault("_ocr_loaded", set())
    for ck, v in list(cache.items()):
        if isinstance(ck, tuple) and len(ck) == 3 and ck[0] in ("ocr", "ocri") and ck[1] == file_id \
                and ck not in loaded and isinstance(v, list):
            try:
                await _kv_set(ctx, f"{ck[0]}:{file_id}:{ck[2]}", [list(x) for x in v])
            except Exception:
                pass
            loaded.add(ck)


def _ev_needles(value, k1000):
    """What to look for: the value in every printed form, plus the first words of a
    long name (names wrap across lines on licences and IDs)."""
    try:
        import pdfbox
    except ImportError:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import pdfbox
    out = list(pdfbox.value_needles(value, k1000=k1000))
    if isinstance(value, str):
        words = value.split()
        if len(words) > 3 and not re.search(r"\d", value):
            out.append(("first words of the name", " ".join(words[:3])))
    return out


class _XlCell:
    __slots__ = ("row", "column", "value")

    def __init__(self, row, column, value):
        self.row, self.column, self.value = row, column, value


class _XlSheet:
    """The slice of an openpyxl worksheet the evidence code reads: title, size,
    iter_rows (cells or values_only) and cell(r, c).value. 1-based like openpyxl."""

    def __init__(self, title, cells):
        self.title = title
        self._cells = cells        # {(row, col): value}
        self.max_row = max((r for r, _ in cells), default=0)
        self.max_column = max((c for _, c in cells), default=0)

    def cell(self, row, column):
        return _XlCell(row, column, self._cells.get((row, column)))

    def iter_rows(self, min_row=1, max_row=None, max_col=None, values_only=False):
        max_row = self.max_row if max_row is None else min(max_row, self.max_row)
        max_col = self.max_column if max_col is None else min(max_col, self.max_column)
        for r in range(min_row, max_row + 1):
            if values_only:
                yield tuple(self._cells.get((r, c)) for c in range(1, max_col + 1))
            else:
                yield [_XlCell(r, c, self._cells[(r, c)]) for c in range(1, max_col + 1)
                       if (r, c) in self._cells]


class _XlBook:
    def __init__(self, sheets):
        self.worksheets = sheets
        self.sheetnames = [s.title for s in sheets]

    def __getitem__(self, name):
        return self.worksheets[self.sheetnames.index(name)]


def _xl_col_index(letters):
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def _xl_col_letter(n):
    s = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


_XL_DATE_FMT_IDS = set(range(14, 23)) | {45, 46, 47}


def _xl_read_xlsx(blob, max_row=800, max_col=60):
    """Cell VALUES of an .xlsx read straight from its XML with the standard library:
    the cached result of every formula, shared and inline strings, booleans, and
    dates (by the cell's number format) as datetimes. openpyxl is not installed in
    the bank runtime, and every workbook figure read as 'not found' without it."""
    import io
    import zipfile
    import xml.etree.ElementTree as ET
    from datetime import datetime, timedelta
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    z = zipfile.ZipFile(io.BytesIO(blob))
    names = set(z.namelist())
    shared = []
    if "xl/sharedStrings.xml" in names:
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
    date_xf = set()
    if "xl/styles.xml" in names:
        st = ET.fromstring(z.read("xl/styles.xml"))
        custom = {}
        for nf in st.findall("m:numFmts/m:numFmt", ns):
            code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", nf.get("formatCode") or "").lower()
            custom[int(nf.get("numFmtId"))] = bool(re.search(r"[dy]", code)) or "mmm" in code
        for i, xf in enumerate(st.findall("m:cellXfs/m:xf", ns)):
            fid = int(xf.get("numFmtId") or 0)
            if fid in _XL_DATE_FMT_IDS or custom.get(fid):
                date_xf.add(i)
    wbx = ET.fromstring(z.read("xl/workbook.xml"))
    date1904 = any((p.get("date1904") or "").lower() in ("1", "true") for p in wbx.findall("m:workbookPr", ns))
    epoch = datetime(1904, 1, 1) if date1904 else datetime(1899, 12, 30)
    rels = {}
    if "xl/_rels/workbook.xml.rels" in names:
        for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")):
            t = r.get("Target") or ""
            rels[r.get("Id")] = t.lstrip("/") if t.startswith("/") else "xl/" + t
    sheets = []
    for sh in wbx.findall("m:sheets/m:sheet", ns):
        path = rels.get(sh.get(rid))
        if not path or path not in names:
            continue
        cells = {}
        for row in ET.fromstring(z.read(path)).iter("{%s}row" % ns["m"]):
            rn = int(row.get("r") or 0)
            if rn > max_row:
                break
            col = 0
            for c in row.findall("m:c", ns):
                ref = c.get("r") or ""
                m = re.match(r"([A-Z]+)(\d+)$", ref)
                col = _xl_col_index(m.group(1)) if m else col + 1
                r_ = int(m.group(2)) if m else rn
                if col > max_col:
                    continue
                t = c.get("t") or "n"
                v = c.find("m:v", ns)
                if t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter("{%s}t" % ns["m"]))
                elif v is None or v.text is None:
                    continue
                elif t == "s":
                    i = int(v.text)
                    val = shared[i] if 0 <= i < len(shared) else None
                elif t == "b":
                    val = v.text.strip() == "1"
                elif t in ("str", "e"):
                    val = v.text
                elif t == "d":
                    try:
                        val = datetime.fromisoformat(v.text.strip()[:19])
                    except ValueError:
                        val = v.text
                else:
                    try:
                        val = float(v.text)
                    except ValueError:
                        val = v.text
                    if isinstance(val, float):
                        if int(c.get("s") or 0) in date_xf and 0 < val < 2958466:
                            val = epoch + timedelta(days=val)
                        elif val.is_integer():
                            val = int(val)
                if val is None or val == "":
                    continue
                cells[(r_, col)] = val
        sheets.append(_XlSheet(sh.get("name") or "Sheet", cells))
    return _XlBook(sheets)


def _xl_read_xls(blob, max_row=800, max_col=60):
    """A legacy .xls through xlrd (installed in the runtime), dates as datetimes."""
    import xlrd
    book = xlrd.open_workbook(file_contents=blob)
    sheets = []
    for sh in book.sheets():
        cells = {}
        for r in range(min(sh.nrows, max_row)):
            for c in range(min(sh.ncols, max_col)):
                cell = sh.cell(r, c)
                v = cell.value
                if cell.ctype == xlrd.XL_CELL_EMPTY or v == "":
                    continue
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        v = xlrd.xldate.xldate_as_datetime(v, book.datemode)
                    except Exception:
                        pass
                elif isinstance(v, float) and v.is_integer():
                    v = int(v)
                cells[(r + 1, c + 1)] = v
        sheets.append(_XlSheet(sh.name or "Sheet", cells))
    return _XlBook(sheets)


def _xl_open(blob, prefer_openpyxl=True):
    """A workbook to read cell values from: openpyxl when the runtime has it, else
    the standard-library .xlsx reader, else xlrd for a legacy .xls. None when none
    of them opens the bytes."""
    if prefer_openpyxl and blob[:2] == b"PK":
        try:
            import io
            import openpyxl
            return openpyxl.load_workbook(io.BytesIO(blob), data_only=True, read_only=False, keep_vba=False)
        except ImportError:
            pass
        except Exception:
            return None
    try:
        if blob[:2] == b"PK":
            return _xl_read_xlsx(blob)
        if blob[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
            return _xl_read_xls(blob)
    except Exception:
        return None
    return None


def _ev_xlsx_locate(blob, value, sheet_hint=None, cell_hint=None, k1000=False, label=None):
    """The workbook cell holding `value` (or the cell named in `cell_hint`, e.g.
    'AU Checklist!F55') and a small grid around it. When several cells hold the
    value, the one whose row or column carries the cited label wins, and the count
    is returned so the page can say the match is one of several."""
    wb = _xl_open(blob)
    if wb is None:
        return None
    get_column_letter, column_index_from_string = _xl_col_letter, _xl_col_index

    def num(v):
        if isinstance(v, bool) or v is None:
            return None
        if isinstance(v, (int, float)):
            return float(v)
        s = str(v).strip().replace(",", "")
        try:
            return float(s.rstrip("%")) / (100 if s.endswith("%") else 1)
        except ValueError:
            return None

    hits, hit = [], None
    if cell_hint and "!" in str(cell_hint):
        sh, ref = str(cell_hint).rsplit("!", 1)
        m = re.match(r"^\$?([A-Z]+)\$?(\d+)$", ref)
        if sh in wb.sheetnames and m:
            hit = (wb[sh], int(m.group(2)), column_index_from_string(m.group(1)))
    if hit is None:
        want_n = num(value)
        if want_n is not None and want_n == 0:
            return {"found": False, "zero": True}
        targets = []
        if want_n is not None:
            targets = [want_n, want_n / 1000.0] + ([want_n * 1000.0] if k1000 else []) \
                + ([want_n / 100.0] if 0 < abs(want_n) <= 100 else [])
        want_t = re.sub(r"\s+", " ", str(value or "")).strip().lower()
        # Every calendar date the recorded value can mean (9/30/26, 26-Jan-17,
        # 1-Oct-25), from the same reader the PDF locator uses; the old day-first
        # formats stay as the fallback where that module is not importable.
        want_ds = []
        try:
            import pdfbox as _pdfbox
            want_ds = _pdfbox.date_readings(value) if want_n is None else []
        except ImportError:
            pass
        if not want_ds:
            for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y", "%d-%m-%Y", "%d/%m/%y", "%d %b %Y"):
                try:
                    from datetime import datetime as _dtm
                    want_ds = [_dtm.strptime(str(value).strip()[:11], fmt).date()]
                    break
                except Exception:
                    continue
        hinted = [n for n in wb.sheetnames if sheet_hint and sheet_hint.lower() in n.lower()]
        order = hinted + [n for n in wb.sheetnames if n not in hinted]
        for sn in order:
            ws = wb[sn]
            for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 800), max_col=min(ws.max_column, 60)):
                for c in row:
                    v = c.value
                    if v is None:
                        continue
                    if want_ds and hasattr(v, "year"):
                        if (v.date() if hasattr(v, "date") else v) in want_ds:
                            hits.append((ws, c.row, c.column))
                        continue
                    n = num(v)
                    # The rounding allowance scales with the target: 0.006 on 6.64 is a
                    # printed-rounding gap, but on its /100 form (0.0664) it matched any
                    # ratio from 0.058 to 0.070 and pointed at the wrong cell.
                    if n is not None and targets and any(
                            abs(n - t) <= max(0.006 * abs(t / want_n), abs(t) * 2e-6) for t in targets if t):
                        hits.append((ws, c.row, c.column))
                    elif want_n is None and want_t and len(want_t) >= 3 and isinstance(v, str) \
                            and want_t in re.sub(r"\s+", " ", v).strip().lower():
                        hits.append((ws, c.row, c.column))
                    if len(hits) >= 40:
                        break
                if len(hits) >= 40:
                    break
        if not hits:
            return {"found": False}
        hit = hits[0]
        toks = [t for t in re.findall(r"[a-z]{3,}", str(label or "").lower())
                if t not in ("the", "and", "for", "total", "aed", "from", "with")]
        if len(hits) > 1 and toks:
            def score(h):
                ws, r, c = h
                txt = " ".join(str(ws.cell(r, cc).value or "") for cc in range(1, c)).lower()
                txt += " " + " ".join(str(ws.cell(rr, c).value or "") for rr in range(max(1, r - 12), r)).lower()
                return sum(1 for t in toks if t in txt)
            best = max(hits, key=score)
            if score(best) > 0:
                hit = best
    ws, r0, c0 = hit
    grid = []
    for r in range(max(1, r0 - 3), r0 + 4):
        line = []
        for c in range(max(1, c0 - 3), c0 + 4):
            v = ws.cell(r, c).value
            if hasattr(v, "strftime"):
                v = v.strftime("%d-%b-%Y")
            elif isinstance(v, float):
                v = (f"{v:.4f}".rstrip("0").rstrip(".")) if abs(v) < 1 else f"{v:,.2f}".rstrip("0").rstrip(".")
            line.append({"ref": f"{get_column_letter(c)}{r}", "v": "" if v is None else str(v)[:60],
                         "hit": (r == r0 and c == c0)})
        grid.append(line)
    return {"found": True, "sheet": ws.title, "cell": f"{get_column_letter(c0)}{r0}", "grid": grid,
            "matches": max(1, len(hits))}


def _xls_as_xlsx(blob):
    """A legacy .xls workbook re-saved as .xlsx in memory, so the same locator reads
    both. None when xlrd is not installed or the file will not open."""
    try:
        import io
        import xlrd
        import openpyxl
        book = xlrd.open_workbook(file_contents=blob)
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        for sh in book.sheets():
            ws = wb.create_sheet(title=(sh.name or "Sheet")[:31])
            for r in range(min(sh.nrows, 800)):
                for c in range(min(sh.ncols, 60)):
                    cell = sh.cell(r, c)
                    v = cell.value
                    if cell.ctype == xlrd.XL_CELL_EMPTY or v == "":
                        continue
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        try:
                            v = xlrd.xldate.xldate_as_datetime(v, book.datemode)
                        except Exception:
                            pass
                    ws.cell(r + 1, c + 1, v)
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()
    except Exception:
        return None


def _ev_in(data, value):
    hay = json.dumps(data, default=str).lower()
    cands = [str(value).strip().lower()]
    if isinstance(value, bool):
        cands.append("true" if value else "false")
    elif isinstance(value, (int, float)):
        cands += [str(int(value)), repr(float(value))]
    return any(c and c in hay for c in cands)


def _docx_text(blob):
    """Paragraph and table-cell text of a .docx, one line per paragraph."""
    try:
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
    except Exception:
        return ""
    xml = re.sub(r"</w:p>|</w:tc>", "\n", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    txt = re.sub(r"<[^>]+>", "", xml)
    import html as _h
    return re.sub(r"\n{3,}", "\n\n", _h.unescape(txt))


_IMG_EXT = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp", ".webp")


def _is_image(blob, name=""):
    if str(name).lower().endswith(_IMG_EXT):
        return True
    head = blob[:12] if blob else b""
    return (head[:8] == b"\x89PNG\r\n\x1a\n" or head[:3] == b"\xff\xd8\xff" or head[:4] in (b"II*\x00", b"MM\x00*")
            or head[:6] in (b"GIF87a", b"GIF89a") or head[:2] == b"BM" or (head[:4] == b"RIFF" and head[8:12] == b"WEBP"))


def _image_frames(blob, name="image", limit=30):
    """An image file as [(label, png bytes)]: one entry per page of a multi-page TIFF
    (a fax), one for anything else."""
    try:
        import io
        from PIL import Image, ImageSequence
        im = Image.open(io.BytesIO(blob))
        frames = []
        for k, fr in enumerate(ImageSequence.Iterator(im)):
            if k >= limit:
                break
            buf = io.BytesIO()
            fr.convert("RGB").save(buf, format="PNG")
            frames.append((f"{name}#{k + 1}", buf.getvalue()))
        return frames
    except Exception:
        return []


async def _ev_search_any(ctx, blob, name, value, k1000, cache, want_image, locator=None):
    """Find `value` in one file of any supported kind (PDF with or without a text
    layer, workbook, Word document, image). Used for the files inside an email.
    Returns the evidence fields or None."""
    try:
        import pdfbox
    except ImportError:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import pdfbox
    import hashlib
    aid = "att" + hashlib.sha1(blob).hexdigest()[:16]
    low = str(name).lower()
    needles = _ev_needles(value, k1000)
    if b"%PDF-" in blob[:1024]:
        hit = pdfbox.locate(blob, value, locator=locator, k1000=bool(k1000), page0=1, page_range=None)
        if hit.get("matched"):
            res = {"kind": "pdf", "page": hit.get("localPage"), "localPage": hit.get("localPage"),
                   "variant": hit.get("variant"), "needle": hit.get("needle")}
            if want_image:
                img = _ev_render_png(blob, hit.get("localPage") or 1, [hit.get("needle")])
                if img:
                    res.update(img)
            return res
        try:
            import pypdfium2 as pdfium
            n = len(pdfium.PdfDocument(blob))
        except Exception:
            n = 0
        order = list(range(min(n, 12)))
        await _ocr_load(ctx, cache, "ocr", aid, order)
        o = await asyncio.to_thread(_ev_ocr_pdf, blob, order, needles, cache, aid, want_image)
        await _ocr_save(ctx, cache, aid)
        if o:
            return {"kind": "pdf", "ocr": True, "page": o["idx"] + 1, "localPage": o["idx"] + 1,
                    "variant": o["variant"], "needle": o["needle"], "pageCount": o.get("pageCount"),
                    **{k: o[k] for k in ("image", "crop", "boxes", "width", "height", "imgPage") if k in o}}
        return None
    if low.endswith((".xls", ".xlt")) and blob[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        blob = _xls_as_xlsx(blob) or b""
        low += ".xlsx"
    if blob[:2] == b"PK" and (low.endswith((".xlsx", ".xlsm")) or b"xl/" in blob[:4000]):
        g = _ev_xlsx_locate(blob, value, k1000=k1000, label=locator)
        if g and g.get("found"):
            return {"kind": "workbook", **g}
        return None
    if blob[:2] == b"PK" and (low.endswith(".docx") or b"word/" in blob[:4000]):
        text = _docx_text(blob)
        for lbl, n in needles:
            i = text.lower().find(str(n).lower()) if n else -1
            if i >= 0:
                a = text.rfind("\n", 0, i) + 1
                b = text.find("\n", i)
                return {"kind": "document", "variant": lbl, "needle": n,
                        "excerpt": text[a:(b if b > 0 else i + 200)].strip()[:400]}
        imgs = _docx_images(blob)
        if imgs:
            await _ocr_load(ctx, cache, "ocri", aid, [nm for nm, _ in imgs])
            o = await asyncio.to_thread(_ev_ocr_images, imgs, needles, cache, aid, want_image)
            await _ocr_save(ctx, cache, aid)
            if o:
                return {"kind": "image", "ocr": True, "variant": o["variant"], "needle": o["needle"],
                        "pageLabel": f"Screenshot {o['shot']} of {o['shots']}",
                        **{k: o[k] for k in ("image", "crop", "boxes", "width", "height") if k in o}}
        return None
    if _is_image(blob, name):
        frames = _image_frames(blob, "img")
        if not frames:
            return None
        await _ocr_load(ctx, cache, "ocri", aid, [nm for nm, _ in frames])
        o = await asyncio.to_thread(_ev_ocr_images, frames, needles, cache, aid, want_image)
        await _ocr_save(ctx, cache, aid)
        if o:
            lab = f"Page {o['shot']} of {o['shots']}" if o["shots"] > 1 else "Image"
            return {"kind": "image", "ocr": True, "variant": o["variant"], "needle": o["needle"], "pageLabel": lab,
                    **{k: o[k] for k in ("image", "crop", "boxes", "width", "height") if k in o}}
    return None


async def _cell_evidence(ctx, case_id, chunk, field, value, k1000=False, cache=None, want_image=True,
                         file_hint=None):
    """Where one recorded value sits in its source. Status: found / cited_line /
    not_found / scanned / no_file / refused / not_checkable, plus the evidence
    (page image with boxes, a workbook grid, or an email excerpt)."""
    try:
        import pdfbox
    except ImportError:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import pdfbox
    cache = cache if cache is not None else {}
    # Every chunk of this document type on the case, read once. A table merged from
    # several prints (the IDs of five partners, nineteen CBRB pages) cites its first
    # chunk, while each row was read from its own - so the row's value is looked for
    # in the sibling chunks too, preferring the one read from the row's own file.
    dt_base = chunk.split("#")[0]
    bkey = ("rows", case_id, dt_base)
    if bkey not in cache:
        got = _exec("SELECT doc_type, data FROM la_extractions WHERE case_id = %s "
                    "AND (doc_type = %s OR doc_type LIKE %s)", (case_id, dt_base, dt_base + "#%"), fetch=True) or []
        cache[bkey] = {r[0]: (json.loads(r[1]) if isinstance(r[1], (str, bytes)) else (r[1] or {})) for r in got}
    sib = cache[bkey]
    data = sib.get(chunk)
    if not data:
        return {"status": "no_file", "reason": f"nothing was extracted from {chunk} on this case"}
    base_field = str(field or "").split(".")[0].split("[")[0]
    if value is None or str(value).strip() == "":
        value = data.get(base_field)
    if value is None or str(value).strip() == "":
        return {"status": "not_found", "reason": "no value was recorded for this cell"}
    order = [chunk] + sorted(k for k in sib if k != chunk)
    holding = [k for k in order if _ev_in(sib[k], value)]
    if file_hint:
        own = [k for k in holding if sib[k].get("_fileId") == file_hint]
        if own:
            holding = own
    part_of = None
    if not holding and isinstance(value, str):
        # "Emirates AC System - UAE", "Borrower: 27; Branch: 47": a cell put together
        # from several fields. Check its first part, which is the extracted value.
        first = re.split(r"\s+-\s+|;\s*|\n", value)[0].strip()
        first = re.sub(r"^[A-Za-z ]{2,20}:\s*", "", first)
        if len(first) >= 2 and first != value:
            h2 = [k for k in order if _ev_in(sib[k], first)]
            if file_hint:
                own = [k for k in h2 if sib[k].get("_fileId") == file_hint]
                h2 = own or h2
            if h2:
                part_of, value, holding = value, first, h2
    if not holding:
        composed = isinstance(value, str) and ("; " in value or "\n" in value)
        return {"status": "refused", "reason": (
            "this cell joins several extracted values into one line, so there is no single figure to find"
            if composed else "the cell's text is not one value the extraction recorded (it is put together "
                             "from several fields, or was changed after extraction), so it is not checked as one figure")}
    chunk = holding[0]
    data = sib[chunk]
    file_id = data.get("_fileId")
    fname = str(data.get("_file") or "")
    by_name = False
    if not file_id and fname:
        # Same fallback as source.locate: an older extraction recorded only the file
        # name, so look it up among THIS customer's files, and only accept one match.
        nkey = ("byname", case_id, fname)
        if nkey not in cache:
            crow = _exec("SELECT cif FROM la_cases WHERE case_id = %s", (case_id,), fetch=True)
            cif = str(crow[0][0]).strip() if crow and crow[0][0] else ""
            try:
                listed = await ctx.files.list({"cif": cif} if cif else {"docType": chunk.split("#")[0]}) or []
            except Exception:
                listed = []
            hits = [f for f in listed if str(f.get("name") or "").strip() == fname.strip()]
            cache[nkey] = hits[0].get("id") if len(hits) == 1 else None
        file_id = cache[nkey]
        by_name = bool(file_id)
    if not file_id:
        return {"status": "no_file", "file": fname, "pages": data.get("_pages"),
                "reason": "this extraction predates source tracking - re-run it to make its figures checkable"}
    fkey = ("file", file_id)
    if fkey not in cache:
        try:
            content = await ctx.files.read(file_id)
            cache[fkey] = content.get("bytes") if isinstance(content, dict) else content
        except Exception:
            cache[fkey] = None
    blob = cache[fkey]
    if not blob:
        return {"status": "no_file", "file": fname, "reason": "the source file could not be read"}
    ev = (data.get("_evidence") or {}).get(base_field)
    out = {"file": fname, "fileId": file_id, "pages": data.get("_pages"), "partOf": part_of,
           "locator": ev if isinstance(ev, str) else None, "doc": chunk.split("#")[0], "value": value}
    low = fname.lower()
    # Last year's LA read from a workbook (inside an email, or on its own): the
    # evidence is an exact sheet!cell.
    if data.get("_source_kind") == "workbook":
        wb_blob = blob
        if blob[:2] != b"PK":
            try:
                dp = _sibling("docprep")
                att = fname.split(" / ")[-1].strip()
                for fn, b in dp.msg_attachments(blob, max_files=60):
                    if att and str(fn).split("/")[-1].strip() == att:
                        wb_blob = b
                        break
            except Exception:
                pass
        hint = ev if isinstance(ev, str) and "!" in ev else None
        g = _ev_xlsx_locate(wb_blob, value, cell_hint=hint, k1000=k1000)
        if g and g.get("found"):
            return {**out, "status": "found", "kind": "workbook", **g}
        return {**out, "status": "not_found", "kind": "workbook",
                "reason": "the value was not found in last year's LA workbook"}
    if b"%PDF-" in blob[:1024]:
        span = [int(n) for n in re.findall(r"\d+", str(data.get("_pages") or ""))][:2]
        page0 = data.get("_page0") if isinstance(data.get("_page0"), int) else (span[0] if span else 1)
        page_range = (span[0], span[1]) if (by_name and len(span) == 2) else None
        if page_range:
            page0 = span[0]
        hit = pdfbox.locate(blob, value, locator=ev if isinstance(ev, str) else None,
                            k1000=bool(k1000), page0=page0, page_range=page_range)
        lines = hit.get("lines") or []
        if hit.get("matched"):
            st = "found"
        elif hit.get("locatorOnly"):
            st = "cited_line"
        else:
            st = "not_found"
        res = {**out, "status": st, "kind": "pdf", "page": hit.get("page"),
               "localPage": hit.get("localPage"), "variant": hit.get("variant"),
               "needle": hit.get("needle"), "reason": hit.get("reason"),
               "textLayer": any(str(l).strip() for l in lines) if lines else None}
        if want_image:
            needles = [hit.get("needle")] if hit.get("needle") else []
            img = _ev_render_png(blob, hit.get("localPage") or 1,
                                 needles if st in ("found", "cited_line") else [],
                                 color=(220, 38, 38) if st == "found" else (217, 119, 6))
            if img:
                res.update(img)
        try:
            _zero = float(str(value).replace(",", "")) == 0
        except ValueError:
            _zero = False
        if st == "not_found" and _zero:
            res["status"] = "not_checkable"
            res["reason"] = "a zero is printed as 0, a dash or not at all, so it cannot be pinned to one place"
        if res["status"] in ("not_found", "cited_line") and not _zero:
            # A long name wraps across lines on licences and IDs: try its first words.
            if isinstance(value, str) and len(value.split()) > 3 and not re.search(r"\d", value):
                h2 = pdfbox.locate(blob, " ".join(value.split()[:3]), k1000=False, page0=page0, page_range=page_range)
                if h2.get("matched"):
                    res.update({"status": "found", "page": h2.get("page"), "localPage": h2.get("localPage"),
                                "variant": "first words of the name", "needle": h2.get("needle"), "reason": None})
                    if want_image:
                        img = _ev_render_png(blob, h2.get("localPage") or 1, [h2.get("needle")])
                        if img:
                            res.update(img)
        scanned = False
        if res["status"] in ("not_found", "cited_line") and not _zero:
            try:
                skey = ("scan", file_id)
                if skey not in cache:
                    from pypdf import PdfReader
                    import io as _io
                    rd = PdfReader(_io.BytesIO(blob))
                    cache[skey] = (len(rd.pages),
                                   len("".join((pg.extract_text() or "") for pg in list(rd.pages)[:3]).strip()))
                npages, ntext = cache[skey]
                scanned = ntext < 20
                # No text layer, or the figure is not in it (printed as an image, or a
                # scan with a thin OCR layer of its own): read the page images.
                first_local = page_range[0] if page_range else 1
                lo, hi = ((page_range[0] - 1, page_range[1] - 1) if page_range else (0, npages - 1))
                start = int(res.get("localPage") or first_local) - 1
                order = [start] + [i for i in range(lo, hi + 1) if i != start]
                order = order[:16 if scanned else 6]
                await _ocr_load(ctx, cache, "ocr", file_id, order)
                o = await asyncio.to_thread(_ev_ocr_pdf, blob, order, _ev_needles(value, k1000), cache,
                                            file_id, want_image)
                await _ocr_save(ctx, cache, file_id)
                if o:
                    res.update({"status": "found", "ocr": True, "page": page0 + (o["idx"] + 1 - first_local),
                                "localPage": o["idx"] + 1, "variant": o["variant"], "needle": o["needle"],
                                "reason": None, "pageCount": o.get("pageCount")})
                    for k in ("image", "crop", "boxes", "width", "height", "imgPage"):
                        res.pop(k, None)
                        if k in o:
                            res[k] = o[k]
                elif scanned:
                    res["status"] = "scanned"
                    res["reason"] = ("this document is a scan; it was read with OCR, but the figure was not "
                                     "found on the pages checked - the cited page is shown")
            except Exception:
                pass
        return res
    if low.endswith((".xls", ".xlt")) and blob[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        xkey = ("xls", file_id)
        if xkey not in cache:
            cache[xkey] = _xls_as_xlsx(blob)
        # Without openpyxl the re-save fails; the locator then reads the .xls itself
        # through xlrd.
        if not cache[xkey] and _xl_open(blob) is None:
            return {**out, "status": "not_checkable", "kind": "workbook",
                    "reason": "this older Excel format (.xls) cannot be opened here - open the file to check it"}
        blob = cache[xkey] or blob
    if low.endswith((".xlsx", ".xlsm", ".xls", ".xlt", ".csv")) or (blob[:2] == b"PK" and b"xl/" in blob[:4000]):
        sheet_hint = None
        m = re.search(r"sheet\s+(.+?)(\s+rows|$)", str(data.get("_pages") or ""), re.I)
        if m:
            sheet_hint = m.group(1).strip()
        g = _ev_xlsx_locate(blob, value, sheet_hint=sheet_hint, k1000=k1000,
                            label=ev if isinstance(ev, str) else None)
        if g and g.get("zero"):
            return {**out, "status": "not_checkable", "kind": "workbook",
                    "reason": "a zero cannot be pinned to one cell of a workbook - open the file to check it"}
        if g and g.get("found"):
            return {**out, "status": "found", "kind": "workbook", **g}
        return {**out, "status": "not_found", "kind": "workbook", "reason": "the value was not found in the workbook"}
    if low.endswith(".msg"):
        try:
            text = _sibling("docprep").msg_text(blob) or ""
        except Exception:
            text = ""
        for _, n in pdfbox.value_needles(value, k1000=k1000):
            i = text.lower().find(str(n).lower()) if n else -1
            if i >= 0:
                a = text.rfind("\n", 0, i) + 1
                b = text.find("\n", i)
                return {**out, "status": "found", "kind": "email",
                        "excerpt": text[a:(b if b > 0 else i + 200)].strip()[:400], "needle": n}
        # Then the files attached to the email (and to emails forwarded inside it):
        # the attachment this chunk was read from first, then the rest.
        akey = ("msgatt", file_id)
        if akey not in cache:
            try:
                cache[akey] = _sibling("docprep").msg_attachments(blob, max_files=60) or []
            except Exception:
                cache[akey] = []
        atts = cache[akey]
        want = fname.split(" / ")[-1].strip().lower() if " / " in fname else ""
        atts = sorted(atts, key=lambda a: 0 if want and str(a[0]).lower().endswith(want) else 1)
        mail = fname.split(" / ")[0]
        for an, ab in atts:
            if not ab or (_is_image(ab, an) and len(ab) < 15000):
                continue                      # signature logos and spacer images
            r = await _ev_search_any(ctx, ab, an, value, k1000, cache, want_image,
                                     locator=ev if isinstance(ev, str) else None)
            if r:
                if r.get("kind") == "pdf" and r.get("page"):
                    r["pageLabel"] = f"Page {r['page']} of the attachment"
                return {**out, "status": "found", "attachment": str(an), "file": f"{mail} / {an}", **r}
        return {**out, "status": "not_found", "kind": "email",
                "reason": ("the value is not in the email's text or in any of its " + str(len(atts)) + " attachments"
                           if atts else "the value is not in the email's own text, and it has no attachments")}
    if low.endswith(".docx") or (blob[:2] == b"PK" and b"word/" in blob[:4000]):
        text = cache.get(("docx", file_id))
        if text is None:
            text = cache[("docx", file_id)] = _docx_text(blob)
        for lbl, n in pdfbox.value_needles(value, k1000=k1000):
            i = text.lower().find(str(n).lower()) if n else -1
            if i >= 0:
                a = text.rfind("\n", 0, i) + 1
                b = text.find("\n", i)
                return {**out, "status": "found", "kind": "document", "variant": lbl,
                        "excerpt": text[a:(b if b > 0 else i + 200)].strip()[:400], "needle": n}
        if b"word/media/" in blob:
            # A screenshot deck (the bank's CBRB and system-check decks): read the
            # pictures with OCR and show the one the figure is on.
            ikey = ("docximg", file_id)
            if ikey not in cache:
                cache[ikey] = _docx_images(blob)
            await _ocr_load(ctx, cache, "ocri", file_id, [n for n, _ in cache[ikey]])
            o = await asyncio.to_thread(_ev_ocr_images, cache[ikey], _ev_needles(value, k1000), cache,
                                        file_id, want_image)
            await _ocr_save(ctx, cache, file_id)
            if o:
                return {**out, "status": "found", "kind": "image", "ocr": True, "variant": o["variant"],
                        "needle": o["needle"], "pageLabel": f"Screenshot {o['shot']} of {o['shots']}",
                        **{k: o[k] for k in ("image", "crop", "boxes", "width", "height") if k in o}}
        if len(text.strip()) < 60 and b"word/media/" in blob:
            return {**out, "status": "scanned", "kind": "document",
                    "reason": "this document holds screenshots rather than text; they were read with OCR, "
                              "but the figure was not found on them - open it to check the figure by eye"}
        return {**out, "status": "not_found", "kind": "document",
                "reason": "the value is not printed in the document's text in any form we recognise"}
    if _is_image(blob, fname):
        r = await _ev_search_any(ctx, blob, fname, value, k1000, cache, want_image)
        if r:
            return {**out, "status": "found", **r}
        return {**out, "status": "scanned", "kind": "image",
                "reason": "this is a picture; it was read with OCR, but the figure was not found on it - open it to check by eye"}
    return {**out, "status": "not_checkable", "kind": "other",
            "reason": "this file type has no text layer to check against - open it to see the figure"}


# ---- What the copilot can read: every extracted field, and the documents' text ----
_ASK_STOP = set(("the a an of and or to in on for is are was were be by with what which who whom whose why how "
                 "when where does do did this that these those from as at it its their there than then has have "
                 "had can could should would will shall about into over under per vs versus show tell give me our "
                 "we you your all any each customer case figure figures number numbers value amount please "
                 "being been going currently also just some much many more most").split())


def _ask_terms(q):
    out = []
    for t in re.findall(r"[a-z0-9][a-z0-9'.,/-]*", str(q).lower()):
        t = t.strip(".,'/-")
        if (len(t) < 3 and not t.isdigit()) or t in _ASK_STOP:
            continue
        out.append(t)
        if not re.search(r"\d", t):
            # crude stem: "enhanced" and "enhancement" both find "enhanc"
            for suf in ("ments", "ment", "ings", "ing", "ed", "es", "s"):
                if t.endswith(suf) and len(t) - len(suf) >= 4:
                    out.append(t[:-len(suf)])
                    break
        if re.fullmatch(r"[\d,]+(\.\d+)?", t) and "," in t:
            out.append(t.replace(",", ""))
    return list(dict.fromkeys(out))


def _flatten_ex(obj, path="", out=None):
    if out is None:
        out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not str(k).startswith("_"):
                _flatten_ex(v, f"{path}.{k}" if path else str(k), out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:80]):
            _flatten_ex(v, f"{path}[{i}]", out)
    elif obj not in (None, ""):
        out.append((path, obj))
    return out


def _case_facts(case_id, terms, limit=140):
    """Every field extracted from every document on the case, scored against the
    question; the best `limit` with their document, file and pages."""
    rows = _exec("SELECT doc_type, data FROM la_extractions WHERE case_id = %s", (case_id,), fetch=True) or []
    scored = []
    for dt, raw in rows:
        data = json.loads(raw) if isinstance(raw, (str, bytes)) else (raw or {})
        if not isinstance(data, dict):
            continue
        base = str(dt).split("#")[0]
        label = _doc_label(base) if "_doc_label" in globals() else base
        hay0 = (label + " " + base).lower()
        for path, v in _flatten_ex(data):
            sv = str(v)[:160]
            hay = (hay0 + " " + path.replace("_", " ") + " " + sv).lower()
            sc = sum((2 if re.search(r"\d", t) else 1) for t in terms if t in hay) + (1 if "*" in terms else 0)
            if sc:
                scored.append((sc, {"chunk": dt, "field": path, "value": v if isinstance(v, (int, float, bool)) else sv,
                                    "doc": label, "file": str(data.get("_file") or "").split(")(")[-1].rstrip(")")[:80],
                                    "fileId": data.get("_fileId"), "pages": data.get("_pages")}))
    scored.sort(key=lambda x: -x[0])
    return [f for _, f in scored[:limit]]


def _pages_of(blob, name, depth=0):
    """[(page label, attachment name, text)] for one file: PDF pages, email body and
    its attachments, Word text, workbook sheets. Pictures are left to OCR."""
    low = str(name).lower()
    out = []
    try:
        if b"%PDF-" in blob[:1024]:
            from pypdf import PdfReader
            import io
            for i, pg in enumerate(PdfReader(io.BytesIO(blob)).pages[:400]):
                out.append((i + 1, "", (pg.extract_text() or "")[:8000]))
        elif low.endswith(".msg") or blob[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" and not low.endswith((".xls", ".doc")):
            dp = _sibling("docprep")
            body = dp.msg_text(blob) or ""
            for k in range(0, min(len(body), 40000), 4000):
                out.append(("email", "", body[k:k + 4000]))
            if depth < 1:
                for an, ab in (dp.msg_attachments(blob, max_files=60) or []):
                    if ab and not _is_image(ab, an):
                        for p, _a, t in _pages_of(ab, an, depth + 1):
                            out.append((p, str(an), t))
        elif blob[:2] == b"PK" and (low.endswith(".docx") or b"word/" in blob[:4000]):
            t = _docx_text(blob)
            for k in range(0, min(len(t), 60000), 4000):
                out.append(("text", "", t[k:k + 4000]))
        elif low.endswith((".xlsx", ".xlsm", ".xls")) or (blob[:2] == b"PK" and b"xl/" in blob[:4000]):
            if low.endswith(".xls") and blob[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                blob = _xls_as_xlsx(blob) or blob
            wb = _xl_open(blob)
            for ws in (wb.worksheets[:12] if wb is not None else []):
                lines = []
                for row in ws.iter_rows(max_row=400, max_col=30, values_only=True):
                    vals = [str(v) for v in row if v not in (None, "")]
                    if vals:
                        lines.append(" | ".join(vals))
                t = "\n".join(lines)
                for k in range(0, min(len(t), 30000), 4000):
                    out.append(("sheet " + ws.title, "", t[k:k + 4000]))
    except Exception:
        pass
    return [(p, a, t) for p, a, t in out if t and t.strip()]


_CORPUS_CACHE = {}   # case_id -> (file id signature, corpus), per worker process


async def _case_corpus(ctx, case_id):
    """The text of every file uploaded for the case's customer, read once per file
    and kept (a stored file never changes). Pages with no text layer use the OCR
    already stored for them by the source check."""
    crow = _exec("SELECT cif FROM la_cases WHERE case_id = %s", (case_id,), fetch=True)
    cif = str(crow[0][0]).strip() if crow and crow[0][0] else ""
    if not cif:
        return []
    try:
        files = await ctx.files.list({"cif": cif}) or []
    except Exception:
        files = []
    # Pages the pipeline cut out of a document for extraction carry a `chunk` tag:
    # the original is read instead, once, so a passage is never quoted twice.
    files = [f for f in files if (f.get("tags") or {}).get("chunk") is None and f.get("id")][:150]
    sig = tuple(sorted(f["id"] for f in files))
    hit = _CORPUS_CACHE.get(case_id)
    if hit and hit[0] == sig:
        return hit[1]
    # One stored copy of the whole case's text: a worker that has not seen the case
    # loads it in one read instead of one per file.
    try:
        whole = await _kv_get(ctx, f"corpus:{case_id}")
    except Exception:
        whole = None
    if isinstance(whole, dict) and tuple(whole.get("sig") or ()) == sig and isinstance(whole.get("c"), list):
        _CORPUS_CACHE[case_id] = (sig, whole["c"])
        return whole["c"]
    # the stored text of every file, fetched together rather than one after another
    sem = asyncio.Semaphore(16)

    async def _get(fid):
        async with sem:
            try:
                return await _kv_get(ctx, f"ftext:{fid}")
            except Exception:
                return None
    stored = await asyncio.gather(*[_get(f["id"]) for f in files])
    corpus = []
    for f, pages in zip(files, stored):
        fid, name = f.get("id"), str(f.get("name") or "")
        key = f"ftext:{fid}"
        if not isinstance(pages, list):
            try:
                content = await ctx.files.read(fid)
                blob = content.get("bytes") if isinstance(content, dict) else content
            except Exception:
                blob = None
            if not blob or len(blob) > 60_000_000:
                continue
            pages = [list(x) for x in await asyncio.to_thread(_pages_of, blob, name)]
            if b"%PDF-" in blob[:1024]:
                # scanned pages: use the OCR the source check stored, if any
                have = {p for p, a, t in pages if not a}
                try:
                    import pypdfium2 as pdfium
                    n = len(pdfium.PdfDocument(blob))
                except Exception:
                    n = 0
                for i in range(min(n, 120)):
                    if (i + 1) in have:
                        continue
                    lines = await _kv_get(ctx, f"ocr:{fid}:{i}")
                    if isinstance(lines, list) and lines:
                        pages.append([i + 1, "", " ".join(str(x[4]) for x in lines)[:8000]])
            try:
                await _kv_set(ctx, key, pages)
            except Exception:
                pass
        for p, a, t in pages:
            corpus.append({"fileId": fid, "name": name, "page": p, "att": a, "text": t})
    _CORPUS_CACHE[case_id] = (sig, corpus)
    try:
        await _kv_set(ctx, f"corpus:{case_id}", {"sig": list(sig), "c": corpus})
    except Exception:
        pass
    if len(_CORPUS_CACHE) > 12:
        _CORPUS_CACHE.pop(next(iter(_CORPUS_CACHE)))
    return corpus


def _best_passages(corpus, terms, limit=10, width=900):
    """Windows of document text that best match the question (term weight by rarity)."""
    import math
    if not corpus or not terms:
        return []
    low = [c["text"].lower() for c in corpus]
    n = len(low)
    df = {t: sum(1 for x in low if t in x) for t in terms}
    w = {t: math.log(1 + n / (1 + df[t])) * (1.6 if re.search(r"\d", t) else 1.0) for t in terms if df[t]}
    if not w:
        return []
    cands = []
    for ci, x in enumerate(low):
        pos = [m.start() for t in w for m in re.finditer(re.escape(t), x)][:200]
        if not pos:
            continue
        for p0 in sorted(set(max(0, p - width // 3) // 200 * 200 for p in pos))[:12]:
            win = x[p0:p0 + width]
            sc = sum(wt * min(3, win.count(t)) for t, wt in w.items())
            cands.append((sc, ci, p0))
    cands.sort(key=lambda c: -c[0])
    out, used = [], set()
    for sc, ci, p0 in cands:
        k = (ci, p0 // width)
        if k in used:
            continue
        used.add(k)
        c = corpus[ci]
        out.append({"fileId": c["fileId"], "name": c["name"], "page": c["page"], "att": c["att"],
                    "text": re.sub(r"\s+", " ", c["text"][p0:p0 + width]).strip()})
        if len(out) >= limit:
            break
    return out


async def handle_doc_page(ctx, event):
    """A page of one of the case's own files, with a quoted passage boxed where the
    text layer allows: the evidence behind a copilot quote."""
    p = event.payload or {}
    case_id = str(p.get("caseId") or "").strip()
    fid = str(p.get("fileId") or "").strip()
    crow = _exec("SELECT cif FROM la_cases WHERE case_id = %s", (case_id,), fetch=True)
    cif = str(crow[0][0]).strip() if crow and crow[0][0] else ""
    try:
        files = await ctx.files.list({"cif": cif}) if cif else []
    except Exception:
        files = []
    f = next((x for x in files or [] if x.get("id") == fid), None)
    if not f:
        return {"status": "refused", "reason": "that file does not belong to this case"}
    content = await ctx.files.read(fid)
    blob = content.get("bytes") if isinstance(content, dict) else content
    name, att = str(f.get("name") or ""), str(p.get("att") or "")
    if att:
        for an, ab in (_sibling("docprep").msg_attachments(blob, max_files=60) or []):
            if str(an) == att:
                blob = ab
                break
    quote = re.sub(r"\s+", " ", str(p.get("quote") or "")).strip()
    out = {"fileId": fid, "file": name + (" / " + att if att else ""), "attachment": att or None}
    page = p.get("page")
    if b"%PDF-" in blob[:1024] and isinstance(page, int):
        words = quote.split()
        needles = [" ".join(words[i:i + 5]) for i in range(0, min(len(words), 40), 5) if len(words[i:i + 5]) >= 3]
        needles += [t for t in re.findall(r"\d[\d,]{3,}(?:\.\d+)?", quote)]
        img = _ev_render_png(blob, page, needles)
        res = {**out, "status": "found", "kind": "pdf", "page": page, "localPage": page,
               "pageLabel": f"Page {page}" + (" of the attachment" if att else "")}
        if img:
            res.update(img)
        return res
    return {**out, "status": "found", "kind": "document", "excerpt": quote[:600]}


def _fix_citations(ans, cells):
    """Every "<number> [ADDR]" must be that cell's figure. A citation whose cell does
    not hold the number moves to the one cell that does, or is dropped if none or
    several do - a wrong link is worse than none. Returns (answer, corrections)."""
    def digits(x):
        m = re.search(r"\d[\d,]*(?:\.\d+)?", str(x))
        if not m:
            return ""
        d = m.group(0).replace(",", "")
        if "." in d:
            d = d.rstrip("0").rstrip(".")
        return d
    byaddr = {str(c.get("a")): c for c in cells}
    byval = {}
    for c in cells:
        d = digits(c.get("v"))
        if len(d.replace(".", "")) >= 3:
            byval.setdefault(d, []).append(str(c.get("a")))
    fixes = []

    def sub(m):
        num, addr = m.group(1), m.group(2)
        d = digits(num)
        if len(d.replace(".", "")) < 3 or addr not in byaddr:
            return m.group(0)
        if digits(byaddr[addr].get("v")) == d:
            return m.group(0)
        alt = byval.get(d) or []
        if len(alt) == 1:
            fixes.append(f"{addr}->{alt[0]}")
            return m.group(0).replace("[" + addr + "]", "[" + alt[0] + "]")
        fixes.append(f"{addr}->dropped")
        return m.group(0).replace(" [" + addr + "]", "").replace("[" + addr + "]", "")
    out = re.sub(r"(\d[\d,]*(?:\.\d+)?)(?:\s*(?:AED\s*'000|AED|%))?\s*\[([A-Z]{1,2}\d{1,4})\]", sub, ans)
    return out, fixes


CASE_ASK_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "cited": {"type": "array", "items": {"type": "string"}},
        "answered": {"type": "boolean"},
    },
    "required": ["answer", "cited", "answered"],
}


# ---- credit view (credit agent, change 2) --------------------------------------
# One page per case that tells credit what matters: the customer at a glance and the
# concerns, ranked, each tied to the LA cell or document page it rests on. The page
# sends the LA cells it shows and the reds it found by the template's own rules; the
# model reads those with the risk-bearing fields extracted from every document, and
# may only restate what they say. The result is kept per case until refreshed.
CREDIT_VIEW_TERMS = [
    "adverse", "default", "write", "return", "bounce", "cheque", "overdue", "past due", "dpd",
    "expir", "classif", "court", "legal", "case", "match", "hit", "sanction", "pep", "restructur",
    "delay", "negative", "irregular", "settle", "suspend", "provision", "receivable", "ageing",
    "activity", "business", "shareholder", "owner", "partner", "manager", "limit", "facility",
    "purpose", "sales", "turnover", "profit", "bank", "exposure", "employees", "established",
]
CREDIT_VIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "profile": {
            "type": "object",
            "properties": {
                "business": {"type": "string"},
                "ownership": {"type": "string"},
                "request": {"type": "string"},
                "banking": {"type": "string"},
            },
            "required": ["business", "ownership", "request", "banking"],
        },
        "concerns": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                    "title": {"type": "string"},
                    "detail": {"type": "string"},
                },
                "required": ["severity", "title", "detail"],
            },
        },
        "gaps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["profile", "concerns", "gaps"],
}


def _cv_cleaner(cells):
    """(clean, fixes): tidy what the model wrote - every cited figure checked against
    its cell, a cell kept in AED '000 reads so (the model sometimes writes "6,500 AED
    [D284]" for a thousands cell - Lumora trial, 15 Nov), one reference once per spot."""
    fixes = []
    thousands = {str(c.get("a")) for c in cells if "'000" in str(c.get("u") or "")}

    def units(s):
        def fix(m):
            return m.group(0) if m.group(3) not in thousands else f"{m.group(1)} AED '000 [{m.group(3)}]"
        s = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s*AED(?!\s*')(\s*)\[([A-Z]{1,2}\d{1,4})\]", fix, s)
        s = re.sub(r"AED\s+(\d[\d,]*(?:\.\d+)?)\s*\[([A-Z]{1,2}\d{1,4})\]",
                   lambda m: f"{m.group(1)} AED '000 [{m.group(2)}]" if m.group(2) in thousands else m.group(0), s)
        return re.sub(r"(\[[^\]\n]{1,12}\])(\s*\1)+", r"\1", s)

    def clean(s):
        s = str(s or "").strip().replace(" \u2014 ", ", ").replace("\u2014", " - ")
        s, n = _fix_citations(s, cells)
        fixes.extend(n)
        return units(s)
    return clean, fixes


def _cv_plain(s):
    """Text with its references taken out - for a reader who has no cell links."""
    s = re.sub(r"\s*\[(?:[A-Z]{1,2}\d{1,4}|F:\d{1,3})(?:\s*[,/;]\s*(?:[A-Z]{1,2}\d{1,4}|F:\d{1,3}))*\]", "", str(s or ""))
    s = re.sub(r"\s*\(calculation\)", "", s, flags=re.I)
    return re.sub(r"[ \t]{2,}", " ", re.sub(r"\s+([.,;:])", r"\1", s)).strip()


def _cv_refs(text, facts):
    """{F:n: source} for every fact reference in `text`, so the page can open it."""
    refs = {}
    for n in sorted({int(x) for x in re.findall(r"\bF:(\d{1,3})\b", text)}):
        if 0 < n <= len(facts):
            f = facts[n - 1]
            refs[f"F:{n}"] = {k: f[k] for k in ("chunk", "field", "value", "doc", "file", "fileId", "pages")}
    return refs


# ---- drafts for the analyst (credit view, 16 Nov) ------------------------------
# The two jobs that come after reading: the comment the LA asks for under a red, and
# the check of last year's covenants against this year's documents. CLIP drafts both
# from the evidence; nothing reaches the LA until the analyst accepts it on the page.
CREDIT_FIN_TERMS = ["net worth", "tnw", "equity", "liabilities", "debt", "profit", "sales", "revenue",
                    "turnover", "credit", "routed", "dscr", "leverage", "gearing", "receivable", "stock",
                    "audited", "financial", "statement", "insurance", "assignment", "guarantee", "dividend",
                    "related", "salary", "wps", "limit", "outstanding", "covenant"]
CREDIT_COMMENT_SCHEMA = {"type": "object", "properties": {"comment": {"type": "string"}}, "required": ["comment"]}
CREDIT_QUESTIONS_SCHEMA = {
    "type": "object",
    "properties": {"questions": {"type": "array", "items": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": ["document", "explanation", "confirmation"]},
        "ask": {"type": "string"},
        "why": {"type": "string"}}, "required": ["kind", "ask", "why"]}}},
    "required": ["questions"],
}
CREDIT_COVENANT_SCHEMA = {
    "type": "object",
    "properties": {"covenants": {"type": "array", "items": {"type": "object", "properties": {
        "row": {"type": "integer"},
        "status": {"type": "string", "enum": ["met", "not_met", "unknown"]},
        "evidence": {"type": "string"},
        "reason": {"type": "string"}}, "required": ["row", "status", "evidence"]}}},
    "required": ["covenants"],
}
# Generated text is English, whatever script a document printed (UAT 27 Nov): see _ENGLISH_ONLY.
_ENGLISH_WRITE = (" Write in English only: a value given in Arabic (an activity, a business "
                  "description) is put into plain English, with proper names transliterated "
                  "into Latin script rather than translated.")
_CREDIT_CITE_RULES = (
    "Every figure is written exactly as given and followed by its reference in square brackets - a cell "
    "address like [B89] or a fact id like [F:12]; a cell with unit AED '000 is written as shown with "
    "\"AED '000\" after it. Only simple sums, differences, ratios or percentages of cited figures may be "
    "computed; write each input with its reference and mark the result as a calculation. Never state a "
    "reason, motive or cause unless a cell or fact states it; do not speculate (no 'suggesting', "
    "'likely', 'appears to'). Never recommend approving or declining. Plain words, no em dashes, no "
    "headings, no markdown. Square brackets are only for references." + _ENGLISH_WRITE)


async def handle_credit_draft(ctx, event):
    """credit.draft: kind 'comment' drafts the text for one LA comment box from the reds
    it answers; kind 'covenants' tests each existing covenant against the documents;
    kind 'questions' turns what is open on the case into the questions for the RM."""
    p = event.payload or {}
    case_id = str(p.get("caseId") or "").strip()
    kind = str(p.get("kind") or "")
    cells = [c for c in (p.get("cells") or []) if isinstance(c, dict)][:900]
    if not case_id or not cells or kind not in ("comment", "covenants", "questions"):
        return {"ok": False, "reason": "a case, its LA cells and a kind (comment, covenants or questions) are needed"}
    clean, fixes = _cv_cleaner(cells)
    if kind == "questions":
        # What is open on the case, as the page holds it: the credit view's concerns and
        # gaps, the LA's reds still without a comment, covenants not met or not settled,
        # required documents not in the pack. The RM gets one list instead of a thread.
        open_items = {k: [x for x in (p.get(k) or []) if x][:30]
                      for k in ("concerns", "gaps", "reds", "covenants", "missingDocs")}
        if not any(open_items.values()):
            return {"ok": False, "reason": "nothing is open on this case"}
        res = await ctx.llm.respond(
            route="credit", schema=CREDIT_QUESTIONS_SCHEMA,
            system=(
                "You turn what is still open on an SME loan renewal (the LA) into the questions a bank credit "
                "analyst sends the relationship manager (RM), who will get the answers from the customer. The "
                "open items are in `open`: concerns and gaps from the credit view, reds in the LA without a "
                "comment, covenants not met or not settled, required documents not in the pack. The LA cells "
                "are in `cells` (address a, label l, value v, unit u). Each question is one line the RM can act "
                "on without reading the file, at most 35 words, one request each: name the party, the document "
                "and the period, and give only the one or two figures the RM needs - not every quarter or input. "
                "A covenant shown as not met asks how it will be addressed or whether a waiver is sought, never "
                "to confirm it is met; several covenants on one company may share one question for a compliance "
                "certificate and its balance sheet. kind is document (send something), explanation (explain a figure or an event) or "
                "confirmation (confirm a fact or a status). Merge items that one answer settles; leave out "
                "anything the open items show as already answered. A question that runs past 35 words is two "
                "questions. At most fifteen questions, documents first, "
                "then explanations, then confirmations. `why` is one short line for the analyst on what the "
                "question settles, with its references. The question itself is for the RM: polite and plain, "
                "no references in `ask`. " + _CREDIT_CITE_RULES),
            input={"open": open_items, "cells": cells})
        qs = []
        for q in (res.json or {}).get("questions") or []:
            if not isinstance(q, dict) or not str(q.get("ask") or "").strip():
                continue
            qs.append({"kind": q.get("kind") if q.get("kind") in ("document", "explanation", "confirmation") else "confirmation",
                       "ask": _cv_plain(clean(q.get("ask"))), "why": clean(q.get("why"))})
        order = {"document": 0, "explanation": 1, "confirmation": 2}
        qs = sorted(qs, key=lambda q: order[q["kind"]])[:15]
        return {"ok": bool(qs), "kind": kind, "questions": qs, "refs": {}, "citeFixes": fixes}
    if kind == "comment":
        box = p.get("box") if isinstance(p.get("box"), dict) else {}
        reds = [r for r in (p.get("reds") or []) if isinstance(r, dict)][:20]
        if not box.get("addr") or not reds:
            return {"ok": False, "reason": "the comment box and the reds it answers are needed"}
        terms = _ask_terms(" ".join([str(box.get("label") or "")] + [str(r.get("text") or "") for r in reds]))
        try:
            facts = _case_facts(case_id, terms + ["tod", "ltr", "trust receipt", "overdraft", "seasonal"], limit=200)
        except Exception:
            facts = []
        res = await ctx.llm.respond(
            route="credit", schema=CREDIT_COMMENT_SCHEMA,
            system=(
                "You draft the comment a bank credit analyst writes in one comment box of an SME loan renewal "
                "(the LA). The box is `box` (address and the template's own label, which says what it asks for). "
                "It answers the reds in `reds`, which the LA's own rules raised. Use ONLY the LA cells in `cells` "
                "(address a, label l, section s, value v, unit u, source src) and the fields extracted from the "
                "case's documents in `facts` (id F:n). Write it the way an analyst writes it in the LA: at most "
                "90 words, one short sentence per red with its figures side by side and the variance. Add an "
                "explanation only where a cell or fact states one in so many words (a TOD or LTR facility named "
                "as the cause, a period stated as different); how the figures relate to each other is not an "
                "explanation and must not be offered as one. Where nothing states the cause, end with the one "
                "sentence 'Explanation to be confirmed with the RM.' " + _CREDIT_CITE_RULES),
            input={"box": {"addr": box.get("addr"), "label": str(box.get("label") or "")[:300]}, "reds": reds,
                   "cells": cells,
                   "facts": [{"id": f"F:{i + 1}", "document": f["doc"], "field": f["field"], "value": f["value"],
                              "file": f["file"], "pages": f["pages"]} for i, f in enumerate(facts)]})
        draft = clean((res.json or {}).get("comment"))
        return {"ok": bool(draft), "kind": kind, "addr": box.get("addr"), "comment": draft,
                "refs": _cv_refs(draft, facts), "citeFixes": fixes, "facts": len(facts)}
    covs = [c for c in (p.get("covenants") or []) if isinstance(c, dict) and str(c.get("text") or "").strip()][:15]
    if not covs:
        return {"ok": False, "reason": "no existing covenants in the LA"}
    terms = _ask_terms(" ".join(str(c.get("text")) for c in covs))
    try:
        facts = _case_facts(case_id, terms + CREDIT_FIN_TERMS, limit=320)
    except Exception:
        facts = []
    res = await ctx.llm.respond(
        route="credit", schema=CREDIT_COVENANT_SCHEMA,
        system=(
            "You check last year's covenants and conditions on an SME loan renewal (the LA) against this year's "
            "documents, for a bank credit analyst. `covenants` lists them (row, text, the status the LA holds "
            "now). Use ONLY the LA cells in `cells` (address a, label l, section s, value v, unit u, source src) "
            "and the fields extracted from the case's documents in `facts` (id F:n). For each covenant return its "
            "row and a status: met where the documents show it is met (a ratio computed from cited figures within "
            "the limit, the document it asks for present and in date), not_met where they show it is not, unknown "
            "where the documents cannot settle it - say what would settle it. `evidence` is one or two sentences "
            "with the figures and the calculation, at most 45 words. A covenant with a deadline (deliver within "
            "N days, before disbursal) is met only where a document's own date shows it was met in time - "
            "a document being in the pack is not enough; otherwise it is unknown. `reason` only for not_met: "
            "the text for the LA's 'Reasons if not met' box, one sentence, factual. Return every covenant "
            "given, in order. " + _CREDIT_CITE_RULES),
        input={"covenants": [{"row": c.get("row"), "text": str(c.get("text"))[:600], "now": c.get("met")} for c in covs],
               "cells": cells,
               "facts": [{"id": f"F:{i + 1}", "document": f["doc"], "field": f["field"], "value": f["value"],
                          "file": f["file"], "pages": f["pages"]} for i, f in enumerate(facts)]})
    rows = {int(c.get("row")) for c in covs if str(c.get("row") or "").isdigit()}
    out = []
    for c in (res.json or {}).get("covenants") or []:
        if not isinstance(c, dict) or c.get("row") not in rows:
            continue
        st = c.get("status") if c.get("status") in ("met", "not_met", "unknown") else "unknown"
        out.append({"row": c["row"], "status": st, "evidence": clean(c.get("evidence")),
                    "reason": clean(c.get("reason")) if st == "not_met" else ""})
    return {"ok": bool(out), "kind": kind, "covenants": out,
            "refs": _cv_refs(json.dumps(out), facts), "citeFixes": fixes, "facts": len(facts)}


async def handle_credit_view(ctx, event):
    """case.credit_view: write, or return the kept, credit view for a case."""
    p = event.payload or {}
    case_id = str(p.get("caseId") or "").strip()
    if not case_id:
        return {"ok": False, "reason": "no case"}
    key = f"creditview:{case_id}"
    if not p.get("refresh"):
        kept = await _kv_get(ctx, key)
        if kept and not _this_case(case_id, kept.get("ts")):
            kept = None
        if kept or p.get("keptOnly"):
            return {"ok": bool(kept), "kept": True, **(kept or {"reason": "not written yet"})}
    cells = [c for c in (p.get("cells") or []) if isinstance(c, dict)][:900]
    if not cells:
        return {"ok": False, "reason": "the case's LA cells are needed"}
    reds = [r for r in (p.get("reds") or []) if isinstance(r, dict)][:60]
    try:
        facts = _case_facts(case_id, CREDIT_VIEW_TERMS, limit=260)
    except Exception:
        facts = []
    res = await ctx.llm.respond(
        route="credit", schema=CREDIT_VIEW_SCHEMA,
        system=(
            "You write the credit view for a bank credit analyst reviewing an SME loan renewal (the LA): "
            "one page that tells credit what matters before they read the file. Use ONLY what is given: "
            "the LA cells in `cells` (address a, label l, section s, value v, unit u, source src), the reds "
            "the LA's own rules found in `reds` (severity, text, cell, whether its comment box is filled), "
            "and fields extracted from the case's documents in `facts` (id F:n, document, field, value, file, "
            "pages). "
            "PROFILE: four short paragraphs of two or three sentences each - business (what the company does, "
            "where, since when, size), ownership (shareholders and signatories with shares), request (the ask "
            "against existing limits, facilities and purpose), banking (turnover through RAKBANK and other "
            "banks, other bank borrowing, conduct). "
            "CONCERNS: what credit would want explained, highest first - every item in `reds`, plus anything "
            "in `facts` that a credit reviewer would raise (adverse bureau indicators, returned cheques, past "
            "dues, expired licence or IDs, screening hits, a fall in sales or profit, receivables past 180 "
            "days, a gap between figures that should agree). Severity: high where the bank's policy or a "
            "default is involved, medium where it needs an explanation, low where it is worth a note. Where "
            "the documents themselves give context that softens or explains a concern (a returned cheque "
            "later cleared, a past due since settled), say so in the detail and lower the severity. Each "
            "title is one short line; each detail two sentences at most. At most twelve concerns; merge "
            "repeats. "
            "GAPS: documents or figures a reviewer would expect and that are missing, one short line each. "
            "Rules: every figure is written exactly as given and followed by its reference in square "
            "brackets - a cell address like [B89] or a fact id like [F:12]; a cell with unit AED '000 is "
            "written as shown with \"AED '000\" after it. Cite cells and facts one by one, never as a range. "
            "Never recommend approving or declining and never give a risk grade of your own. Never state a "
            "reason, motive or cause unless a cell or fact states it; do not speculate (no 'suggesting', "
            "'likely', 'appears to'). Plain words, no em dashes, no headings, no markdown other than the "
            "brackets. Square brackets are only for references." + _ENGLISH_WRITE),
        input={"cells": cells, "reds": reds,
               "facts": [{"id": f"F:{i + 1}", "document": f["doc"], "field": f["field"], "value": f["value"],
                          "file": f["file"], "pages": f["pages"]} for i, f in enumerate(facts)]},
    )
    out = res.json or {}
    clean, fixes = _cv_cleaner(cells)

    prof = out.get("profile") if isinstance(out.get("profile"), dict) else {}
    view = {
        "profile": {k: clean(prof.get(k)) for k in ("business", "ownership", "request", "banking")},
        "concerns": [{"severity": c.get("severity") if c.get("severity") in ("high", "medium", "low") else "medium",
                      "title": clean(c.get("title")), "detail": clean(c.get("detail"))}
                     for c in (out.get("concerns") or []) if isinstance(c, dict) and c.get("title")][:12],
        "gaps": [clean(g) for g in (out.get("gaps") or []) if str(g or "").strip()][:10],
    }
    refs = _cv_refs(json.dumps(view), facts)
    import datetime as _dt
    kept = {"view": view, "refs": refs, "ts": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
            "by": str(p.get("by") or "")[:80], "facts": len(facts), "citeFixes": fixes,
            "model": getattr(res, "model", None)}
    try:
        await _kv_set(ctx, key, kept)
    except Exception:
        pass
    return {"ok": True, "kept": False, **kept}


async def handle_case_ask(ctx, event):
    """The case copilot: answer an analyst's question from this case's LA cells.
    The page sends the cells it shows (address, label, value, unit, source); the
    model may only restate those figures, each followed by its cell address, so
    every figure in the answer links back to the page it was read from."""
    p = event.payload or {}
    q = str(p.get("question") or "").strip()[:800]
    cells = [c for c in (p.get("cells") or []) if isinstance(c, dict)][:900]
    if not q or not cells:
        return {"ok": False, "reason": "a question and the case's cells are needed"}
    hist = [h for h in (p.get("history") or []) if isinstance(h, dict)][-3:]
    case_id = str(p.get("caseId") or "").strip()
    import time as _t
    t0 = _t.time()
    timing = {}
    terms = _ask_terms(q + " " + " ".join(str(h.get("q") or "") for h in hist[-1:]))
    facts, passages = [], []
    focus = p.get("focus") if isinstance(p.get("focus"), dict) else None
    if case_id and focus:
        # "Summarise the documents not used in the LA": every field extracted from
        # those document types, and the opening pages of exactly those files.
        ftypes = {str(t) for t in (focus.get("docTypes") or [])}
        fnames = {str(n) for n in (focus.get("files") or [])}
        try:
            facts = [f for f in _case_facts(case_id, ["*"] + terms, limit=4000)
                     if str(f["chunk"]).split("#")[0] in ftypes][:200]
        except Exception:
            facts = []
        try:
            corpus = await _case_corpus(ctx, case_id)
            per = {}
            for c in corpus:
                if c["name"] in fnames and per.get(c["name"], 0) < 2:
                    per[c["name"]] = per.get(c["name"], 0) + 1
                    passages.append({**c, "text": re.sub(r"\s+", " ", c["text"][:1200]).strip()})
            passages = passages[:24]
        except Exception:
            passages = []
    elif case_id:
        try:
            facts = _case_facts(case_id, terms)
        except Exception:
            facts = []
        timing["facts"] = round(_t.time() - t0, 1)
        try:
            corpus = await _case_corpus(ctx, case_id)
            timing["corpus"] = round(_t.time() - t0, 1)
            passages = _best_passages(corpus, terms)
        except Exception:
            passages = []
    t1 = _t.time()
    res = await ctx.llm.respond(
        route="copilot", schema=CASE_ASK_SCHEMA,     # no stream= : the deployed runtime has no such argument
        system=(
            "You are the case copilot for a bank credit analyst reviewing an SME loan renewal "
            "(the LA). Answer ONLY from what is given: the LA cells in `cells` (address a, label l, "
            "section s, value v, unit u, source src), the year-on-year rows in `changes`, fields the "
            "agent extracted from the case's documents in `facts` (id F:n, document, field, value, "
            "file, pages), and passages of the documents' own text in `passages` (id P:n, file, "
            "page, text). Prefer LA cells; use facts and passages for anything the LA does not "
            "carry. A figure taken from a fact is cited [F:n], a statement or short quote from a "
            "passage is cited [P:n]. Rules: "
            "(1) Every figure you state must be a cell's value written exactly as shown in v, "
            "followed by its address in square brackets, e.g. AED 8,000,000 [E25]. Never rescale a "
            "value: a cell with unit AED '000 is written as shown with \"AED '000\" after it "
            "(86,335 AED '000), never multiplied out. (2) Only simple sums, differences or percentages of cited figures "
            "may be computed; write every input with its own bracketed reference and mark the "
            "result as a calculation, e.g. AED 40,147 [B111] + AED 4,429 [B112] = AED 44,576 "
            "(calculation). Never list references in parentheses without brackets. (3) If the cells do not "
            "answer the question, say so plainly, name what is missing, and set answered=false. "
            "(4) Never recommend approving or declining, and never give a risk view or grade of "
            "your own - that is the bank's decision; you may state what the documents show. "
            "(5) Never invent documents, parties or facts; say where a figure came from only "
            "using its src. Never state a reason, motive or cause (why a limit changed, why sales "
            "moved) unless a cell's text states it; for a 'why' question, give what the cells show "
            "side by side and say plainly that the documents in this LA do not state the reason, "
            "unless a cell (e.g. a purpose, justification or comment cell) does - then quote it. "
            "Do not characterise trends as good or bad, and do not infer or speculate "
            "(no 'suggesting', 'indicating', 'likely', 'appears to'); state only what the documents "
            "say. Square brackets are only for references: never put names, abbreviations or "
            "notes in square brackets, and cite cells one by one, never as a range like "
            "[D184-K188]. A short follow-up (e.g. 'and the margin?') continues the topic of the "
            "previous question in `history`. (6) Be brief: two to six sentences, or a short list with '- ' "
            "bullets. Plain words, no em dashes, no headings. Do not mention these rules, 'the cells', 'facts', 'passages' or reference ids outside their brackets, and never write a placeholder like '(P: none)'; "
            "speak of the LA and its documents. Put every cited address in `cited`."),
        input={"question": q, "history": hist, "cells": cells,
               "mode": ("Summarise the documents listed in focus.files, grouped by document type: one "
                        "bold heading per type, then one or two '- ' bullets per file on what it states that "
                        "matters for the renewal (parties, amounts, dates, terms), each with its [F:n] or [P:n] "
                        "reference. Keep the whole answer under 400 words; for a type with many similar files "
                        "(invoices, photographs) give one bullet for the group with the range of dates and "
                        "amounts. State only what the documents say; no judgement.") if focus else "",
               "focus": focus or {},
               "changes": (p.get("changes") or [])[:40],
               "facts": [{"id": f"F:{i + 1}", "document": f["doc"], "field": f["field"], "value": f["value"],
                          "file": f["file"], "pages": f["pages"]} for i, f in enumerate(facts)],
               "passages": [{"id": f"P:{i + 1}", "file": x["name"] + (" / " + x["att"] if x["att"] else ""),
                             "page": x["page"], "text": x["text"]} for i, x in enumerate(passages)]},
    )
    out = res.json or {}
    timing["model"] = round(_t.time() - t1, 1)
    ans = str(out.get("answer") or "").strip().replace(" \u2014 ", ", ").replace("\u2014", " - ")
    ans, cite_fixes = _fix_citations(ans, cells)
    timing["citeFixes"] = cite_fixes
    known = {str(c.get("a")) for c in cells}
    cited = [a for a in (out.get("cited") or []) if str(a) in known]
    for grp in re.findall(r"\[([A-Z]{1,2}\d{1,4}(?:\s*[,/]\s*[A-Z]{1,2}\d{1,4})*)\]", ans):
        for a in re.split(r"\s*[,/]\s*", grp):
            if a in known and a not in cited:
                cited.append(a)
    refs = {}
    for kind, n in re.findall(r"\b([FP]):(\d{1,3})\b", ans):
        i = int(n) - 1
        if kind == "F" and 0 <= i < len(facts):
            refs[f"F:{n}"] = {k: facts[i][k] for k in ("chunk", "field", "value", "doc", "file", "fileId", "pages")}
        elif kind == "P" and 0 <= i < len(passages):
            refs[f"P:{n}"] = passages[i]
    if case_id and ans and not p.get("noSave"):     # the deploy smoke test asks with noSave
        try:
            hk = f"copilot:{case_id}"
            turns = [t for t in await _kv_get(ctx, hk) or [] if _this_case(case_id, t.get("at"))]
            turns.append({"at": datetime.now(timezone.utc).isoformat(), "by": str(p.get("by") or "")[:120],
                          "q": q, "answer": ans, "cited": cited[:12], "refs": refs})
            await _kv_set(ctx, hk, turns[-60:])
        except Exception:
            pass
    return {"ok": True, "answer": ans, "cited": cited[:12], "refs": refs,
            "answered": bool(out.get("answered", True)), "read": {"facts": len(facts), "passages": len(passages)},
            "timing": timing}


# ---- Review flags and the copilot's saved conversation ---------------------------
# A reviewer who doubts a figure or an answer flags it: the cell, its value, where it
# was read from and the note land in a list per case (the issue tracker's columns),
# exportable for the bank's shared tracker. Copilot answers are kept per case too,
# so the conversation (and who asked what) survives a reload and is visible to the
# next reviewer of the case.
async def handle_case_flag(ctx, event):
    p = event.payload or {}
    case_id = str(p.get("caseId") or "").strip()
    if not case_id:
        return {"ok": False, "reason": "caseId is required"}
    key = f"flags:{case_id}"
    flags = [f for f in await _kv_get(ctx, key) or [] if _this_case(case_id, f.get("at"))]
    now = datetime.now(timezone.utc).isoformat()
    if p.get("action") == "update":
        fid = str(p.get("id") or "")
        for f in flags:
            if f.get("id") == fid:
                if p.get("status") in ("Open", "Resolved", "Not an issue"):
                    f["status"] = p["status"]
                if p.get("resolution") is not None:
                    f["resolution"] = str(p.get("resolution"))[:1000]
                f["updatedAt"], f["updatedBy"] = now, str(p.get("by") or "")[:120]
        await _kv_set(ctx, key, flags)
        return {"ok": True, "flags": flags}
    note = str(p.get("note") or "").strip()
    if not note:
        return {"ok": False, "reason": "a note saying what to check is required"}
    flag = {"id": f"fl{len(flags) + 1}-{int(datetime.now().timestamp())}", "at": now,
            "by": str(p.get("by") or "")[:120], "customer": str(p.get("customer") or "")[:160],
            "cell": str(p.get("cell") or "")[:20], "label": str(p.get("label") or "")[:160],
            "value": str(p.get("value") or "")[:200], "source": str(p.get("source") or "")[:300],
            "question": str(p.get("question") or "")[:400], "note": note[:1000],
            "status": "Open", "resolution": ""}
    flags.append(flag)
    await _kv_set(ctx, key, flags[-500:])
    idx = await _kv_get(ctx, "flags:index") or []
    if case_id not in idx:
        await _kv_set(ctx, "flags:index", (idx + [case_id])[-2000:])
    return {"ok": True, "flag": flag, "flags": flags}


async def handle_case_flags(ctx, event):
    p = event.payload or {}
    if p.get("all"):
        out = []
        for cid in await _kv_get(ctx, "flags:index") or []:
            for f in await _kv_get(ctx, f"flags:{cid}") or []:
                if _this_case(cid, f.get("at")):
                    out.append({**f, "caseId": cid})
        return {"ok": True, "flags": out}
    case_id = str(p.get("caseId") or "").strip()
    return {"ok": True, "flags": [f for f in await _kv_get(ctx, f"flags:{case_id}") or []
                                  if _this_case(case_id, f.get("at"))]}


async def handle_copilot_history(ctx, event):
    p = event.payload or {}
    case_id = str(p.get("caseId") or "").strip()
    turns = [t for t in await _kv_get(ctx, f"copilot:{case_id}") or [] if _this_case(case_id, t.get("at"))]
    return {"ok": True, "turns": turns[-30:]}


async def handle_cell_evidence(ctx, event):
    p = event.payload or {}
    case_id = str(p.get("caseId") or "").strip()
    chunk = str(p.get("chunk") or "").strip()
    if not (case_id and chunk):
        return {"status": "refused", "reason": "cell.evidence needs caseId and chunk"}
    return await _cell_evidence(ctx, case_id, chunk, p.get("field"), p.get("value"),
                                k1000=bool(p.get("k1000")), want_image=True,
                                file_hint=str(p.get("fileId") or "") or None)


async def handle_case_verify(ctx, event):
    """Check every sourced LA figure against its source. Payload `items`:
    [{key, chunk, field, value, k1000}]. The result is stored on the case so the
    page can show it again without re-running (mode 'get')."""
    p = event.payload or {}
    case_id = str(p.get("caseId") or "").strip()
    if not case_id:
        return {"ok": False, "reason": "case.verify needs caseId"}
    if p.get("mode") == "get":
        rec = await _kv_get(ctx, f"verify:{case_id}") or {}
        return {"ok": True, **(rec if _this_case(case_id, rec.get("at")) else {})}
    items = p.get("items") or []
    cache, out = {}, {}
    t0 = datetime.now(timezone.utc)
    for it in items[:1500]:
        k = str(it.get("key") or "")
        if not k or not it.get("chunk"):
            continue
        try:
            r = await _cell_evidence(ctx, case_id, str(it["chunk"]), it.get("field"), it.get("value"),
                                     k1000=bool(it.get("k1000")), cache=cache, want_image=False,
                                     file_hint=str(it.get("fileId") or "") or None)
        except Exception as exc:
            r = {"status": "not_found", "reason": f"check failed ({exc})"}
        out[k] = {"s": r.get("status"), "p": r.get("page") or r.get("cell"), "v": r.get("variant")}
    counts = {}
    for v in out.values():
        counts[v["s"]] = counts.get(v["s"], 0) + 1
    rec = {"at": t0.isoformat(), "counts": counts, "cells": out}
    await _kv_set(ctx, f"verify:{case_id}", rec)
    try:
        await _case_corpus(ctx, case_id)     # so the copilot's first question is quick
    except Exception:
        pass
    return {"ok": True, **rec}


async def handle_source_locate(ctx, event):
    """Point at the place on the page a single extracted figure was read from.

    The review screen already names the document, the page range and the line the
    extractor recorded. This closes the loop: it opens the exact bytes that chunk
    was extracted from, finds the value in the page's text layer, and returns the
    page plus the character span it occupies so the UI can box it.

    Read-only, and deliberately not a general document search - the value has to
    be one this case's own extraction actually recorded, or the call is refused.
    Otherwise the handler would be an oracle for reading anything out of any file
    attached to any case.
    """
    try:
        import pdfbox
    except ImportError:
        # The runtime loads this file by path, so whether its own directory is on
        # sys.path is the loader's business and not something to assume.
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import pdfbox

    p = event.payload or {}
    case_id = str(p.get("caseId") or "").strip()
    chunk = str(p.get("chunk") or "").strip()        # e.g. 'financials#part0'
    field = str(p.get("field") or "").strip()
    value = p.get("value")
    if not (case_id and chunk):
        return {"ignored": "source.locate needs caseId and chunk"}
    rows = _exec("SELECT data FROM la_extractions WHERE case_id = %s AND doc_type = %s",
                 (case_id, chunk), fetch=True)
    if not rows:
        return {"found": False,
                "reason": f"nothing was extracted from {chunk} on this case"}
    raw = rows[0][0]
    data = json.loads(raw) if isinstance(raw, (str, bytes)) else (raw or {})

    if value is None or str(value).strip() == "":
        value = data.get(field.split(".")[0].split("[")[0])
    if value is None or str(value).strip() == "":
        return {"found": False, "reason": f"no value was recorded for {field or 'this cell'}"}
    # The value must be one this chunk actually recorded. json.dumps renders the
    # stored numbers the same way the UI sends them back, so a plain containment
    # check is enough to keep this from becoming a free-text file search.
    # Compared case-insensitively: a boolean the extractor stored as `false`
    # arrives here as Python False and renders "False", and refusing over that
    # casing turned a legitimate look-up of a yes/no cell into "refused" - the
    # single most common way the locate panel failed on real packs. A transformed
    # DISPLAY value (a "Yes" the sheet derives from the row) is also accepted when
    # the raw value behind it is recorded; the page search then runs on the raw.
    hay = json.dumps(data, default=str).lower()
    cands = [str(value).strip()]
    if isinstance(value, bool):
        cands.append("true" if value else "false")
    if not any(c and c.lower() in hay for c in cands):
        return {"found": False,
                "reason": "that value is not part of what was extracted from this "
                          "document - refused"}

    file_id = data.get("_fileId")
    by_name = False
    if not file_id:
        # Extractions saved before _fileId was recorded still recorded the file's
        # NAME, and a stored file is immutable, so its name identifies its bytes.
        # Scope the lookup to this case's own customer: a document called
        # "Audited Financials FY2025.pdf" exists for many borrowers, and opening
        # another borrower's copy would be worse than saying nothing. Exactly one
        # candidate or none - two candidates is a guess not worth making.
        want = str(data.get("_file") or "").strip()
        crow = _exec("SELECT cif FROM la_cases WHERE case_id = %s", (case_id,), fetch=True)
        cif = str(crow[0][0]).strip() if crow and crow[0][0] else ""
        try:
            listed = await ctx.files.list({"cif": cif} if cif
                                          else {"docType": chunk.split("#")[0]}) or []
        except Exception:
            listed = []
        cands = ([f for f in listed if str(f.get("name") or "").strip() == want]
                 if want else listed)
        if len(cands) == 1:
            file_id = cands[0].get("id")
            by_name = True
    if not file_id:
        return {"found": False, "pages": data.get("_pages"), "file": data.get("_file"),
                "reason": "this extraction predates source tracking, so the exact "
                          "bytes it was read from are not recorded - re-run the "
                          "extraction to make its figures checkable"}

    span = [int(n) for n in re.findall(r"\d+", str(data.get("_pages") or ""))][:2]
    page0 = data.get("_page0")
    if not isinstance(page0, int):
        page0 = span[0] if span else 1
    # A chunk file holds only the pages that were extracted from, so all of it is
    # fair game. The file resolved by NAME is the original the chunk was cut out of
    # - plan_extraction records the upload's own filename, not the chunk's - so only
    # the cited range may be searched. Without that, a figure printed again later in
    # the document would be boxed on a page this extraction never read, and numbered
    # as though it had been.
    page_range = (span[0], span[1]) if (by_name and len(span) == 2) else None
    if page_range:
        page0 = span[0]
    locator = (data.get("_evidence") or {}).get(field.split(".")[0].split("[")[0])

    try:
        content = await ctx.files.read(file_id)
    except Exception as exc:
        return {"found": False, "reason": f"the source file could not be read ({exc})"}

    # A non-PDF source (an xlsx spread, a docx write-up) has no printed page to box a
    # figure on, but the source is still known: the sheet or section the extractor
    # read, the recorded locator, and the file itself. Return all three - crucially
    # WITH the fileId - so the reviewer sees where the figure came from and can open
    # the document, instead of the dead-end "this is not a PDF" the UI used to turn
    # this into with no way through to the file.
    if b"%PDF-" not in (content or b"")[:1024]:
        ext = os.path.splitext(str(data.get("_file") or ""))[1].lstrip(".").lower()
        kind = {"xlsx": "workbook", "xls": "workbook", "xlsm": "workbook",
                "csv": "workbook", "docx": "document", "doc": "document"}.get(ext, "file")
        # `_pages` reads "sheet LA, CAM ..." for a workbook chunked by tab, but a plain
        # "p1-1" for a spread taken whole - a page range means nothing in a spreadsheet,
        # so only surface it when it actually names a sheet. The locator is what points
        # a reviewer at the figure either way.
        raw_where = str(data.get("_pages") or "").strip()
        where = raw_where if raw_where.lower().startswith("sheet") else ""
        msg = ("Read from this " + kind
               + ((" - " + where) if where else "")
               + ((" - " + locator) if locator else "")
               + ". A " + (ext or "non-PDF") + " source has no printed page to box the "
                 "figure on, so open the file to see it in place.")
        return {"found": True, "caseId": case_id, "chunk": chunk, "field": field,
                "value": value, "doc": chunk.split("#")[0], "file": data.get("_file"),
                "fileId": file_id, "pages": data.get("_pages"), "locator": locator,
                "resolvedBy": "filename" if by_name else "fileId",
                "ok": True, "matched": False, "nonPdf": True, "kind": kind,
                "where": where, "reason": msg, "lines": [], "localPage": 1}

    hit = pdfbox.locate(content, value, locator=locator,
                        k1000=bool(p.get("k1000")), page0=page0,
                        page_range=page_range)
    return {"found": True, "caseId": case_id, "chunk": chunk, "field": field,
            "value": value, "doc": chunk.split("#")[0], "file": data.get("_file"),
            "fileId": file_id, "pages": data.get("_pages"), "locator": locator,
            "resolvedBy": "filename" if by_name else "fileId", **hit}


def _feedback_rollup(cif=None):
    """Which sections draw the most reviewer feedback, worst first. This is the
    read side that makes the capture worth anything: it ranks which extractor or
    prompt to fix next. Feedback is a dataset for us to act on - it does not make
    the agent self-improve on its own."""
    if cif:
        rows = _exec("SELECT section_key, kind, COUNT(*) FROM la_section_feedback "
                     "WHERE cif = %s GROUP BY section_key, kind", (str(cif),), fetch=True)
    else:
        rows = _exec("SELECT section_key, kind, COUNT(*) FROM la_section_feedback "
                     "GROUP BY section_key, kind", (), fetch=True)
    agg = {}
    for section, kind, n in (rows or []):
        slot = agg.setdefault(section, {"sectionKey": section, "total": 0, "byKind": {}})
        slot["total"] += n
        slot["byKind"][kind or "unspecified"] = n
    return sorted(agg.values(), key=lambda s: -s["total"])


async def handle_feedback_rollup(ctx, event):
    """Feedback ranked by section, for the whole book or one customer. Read-only."""
    p = event.payload or {}
    return {"sections": _feedback_rollup(p.get("cif"))}


# ---- prior reports: a customer's accumulated renewal-report history ----------
def _report_history(cif):
    """List a CIF's prior reports, newest first, WITHOUT the heavy body."""
    rows = _exec("SELECT report_id, product, title, created_at FROM la_report_history "
                 "WHERE cif = %s ORDER BY created_at DESC", (str(cif),), fetch=True)
    return [{"reportId": r[0], "product": r[1], "title": r[2], "createdAt": r[3]}
            for r in (rows or [])]


async def handle_reports_list(ctx, event):
    """Return the customer's prior renewal reports (metadata only) so the UI can
    offer a selection. Read-only."""
    cif = str((event.payload or {}).get("cif") or "").strip()
    if not cif:
        return {"ignored": "reports.list without cif"}
    return {"cif": cif, "reports": _report_history(cif)}


async def handle_reports_get(ctx, event):
    """Return one prior report's full markdown body + summary, by reportId. The
    CIF (when supplied) must match the stored report - a guard against a confused
    caller pulling another customer's history."""
    p = event.payload or {}
    report_id = str(p.get("reportId") or "").strip()
    if not report_id:
        return {"ignored": "reports.get without reportId"}
    rows = _exec("SELECT cif, product, title, final_report, data_summary, created_at "
                 "FROM la_report_history WHERE report_id = %s", (report_id,), fetch=True)
    if not rows:
        return {"found": False, "reportId": report_id}
    cif, product, title, report, summary, created_at = rows[0]
    if p.get("cif") is not None and str(p.get("cif")) != cif:
        return {"ignored": "cif does not match report - refused"}
    return {"found": True, "reportId": report_id, "cif": cif, "product": product,
            "title": title, "report": report,
            "summary": json.loads(summary) if summary else {}, "createdAt": created_at}


async def handle_analysis_get_financial(ctx, event):
    """Read persisted financial analysis via event API for the web app."""
    return await analysis_get_financial(event.payload or {})


async def handle_analysis_get_cashflow(ctx, event):
    """Read persisted cashflow analysis via event API for the web app."""
    return await analysis_get_cashflow(event.payload or {})


async def handle_analysis_update_financial(ctx, event):
    """Update persisted financial analysis via event API for the web app."""
    return await analysis_update_financial(event.payload or {})


async def handle_analysis_update_cashflow(ctx, event):
    """Update persisted cashflow analysis via event API for the web app."""
    return await analysis_update_cashflow(event.payload or {})


@agent.on_event
async def main(ctx, event):
    if event.type == "file.uploaded":
        return await handle_upload(ctx, event)
    if event.type == "classify.requested":
        return await handle_classify(ctx, event)
    if event.type == "classify.result":
        return await handle_classify_result(ctx, event)
    if event.type == "classify.commit":
        return await handle_classify_commit(ctx, event)
    if event.type == "reports.list":
        return await handle_reports_list(ctx, event)
    if event.type == "reports.get":
        return await handle_reports_get(ctx, event)
    if event.type == "analysis.get_financial":
        return await handle_analysis_get_financial(ctx, event)
    if event.type == "analysis.get_cashflow":
        return await handle_analysis_get_cashflow(ctx, event)
    if event.type == "analysis.update_financial":
        return await handle_analysis_update_financial(ctx, event)
    if event.type == "analysis.update_cashflow":
        return await handle_analysis_update_cashflow(ctx, event)
    if event.type == "overrides.submitted":
        return await handle_overrides(ctx, event)
    if event.type == "section.feedback":
        return await handle_section_feedback(ctx, event)
    if event.type == "review.state":
        return await handle_review_state(ctx, event)
    if event.type == "source.locate":
        return await handle_source_locate(ctx, event)
    if event.type == "cell.evidence":
        return await handle_cell_evidence(ctx, event)
    if event.type == "case.verify":
        return await handle_case_verify(ctx, event)
    if event.type == "case.ask":
        return await handle_case_ask(ctx, event)
    if event.type == "credit.view":
        return await handle_credit_view(ctx, event)
    if event.type == "credit.draft":
        return await handle_credit_draft(ctx, event)
    if event.type == "doc.page":
        return await handle_doc_page(ctx, event)
    if event.type == "case.flag":
        return await handle_case_flag(ctx, event)
    if event.type == "case.flags":
        return await handle_case_flags(ctx, event)
    if event.type == "copilot.history":
        return await handle_copilot_history(ctx, event)
    if event.type == "feedback.rollup":
        return await handle_feedback_rollup(ctx, event)
    if event.type == "compose.requested":
        return await handle_compose_requested(ctx, event)
    if event.type == "extract.retry":
        return await handle_extract_retry(ctx, event)
    if event.type == "case.snapshot":
        return await handle_case_snapshot(ctx, event)
    if event.type == "case.declare":
        return await handle_case_declare(ctx, event)
    if event.type == "case.not_required":
        return await handle_case_not_required(ctx, event)
    if event.type == "db.maintenance":
        return await handle_db_maintenance(ctx, event)
    if event.type == "case.save_draft_report":
        return await handle_save_draft_report(ctx, event)
    if event.type == "cases.list":
        return await handle_cases_list(ctx, event)
    if event.type == "cases.delete":
        return await handle_cases_delete(ctx, event)
    if event.type == "la.workbook":
        return await la_workbook(event.payload or {})
    if event.type == "la.sheets":
        return await la_sheets(event.payload or {})
    if event.type in ("uat.status", "uat.import", "uat.baseline", "uat.retest"):
        return await handle_uat(ctx, event)
    return await handle_message(ctx, event)


# ---- Testing status: every UAT point, retested on this release -------------------------
# The bank's UAT tracker, imported as it stands, and a one-click retest that replays each
# case's STORED reads through the release now running (tools/uat_replay.js - the page's own
# LA logic under node) and checks that each fixed point still gives the value it gave when
# the baseline was accepted. Nothing is re-read by a model, so the same release gives the
# same answer every time. The tracker, the baseline and the results hold customer names
# and figures, so they live in la_cache, never in the repository or the image. Admins only
# (CLIP_UAT_ADMINS: comma-separated workspace ids, or sign-in emails / user ids where the
# deployment verifies users), because a retest reads every tester's cases, across workspaces.
_UAT_KEYS = {"issues": "uat:issues", "baseline": "uat:baseline", "last": "uat:last"}


def _uat_ws(ctx):
    """The caller's workspace: in a multi-workspace deployment the request is authenticated
    by its workspace key and carries no per-user identity, so the workspace is who asks."""
    store = getattr(ctx, "store", None)
    run = getattr(ctx, "run", None) or {}
    return str(getattr(store, "_ws", "") or (run.get("workspaceId") if isinstance(run, dict) else "") or "")


def _uat_code_ok(payload):
    """The page's access code (CLIP_UAT_CODE), checked on every call - never sent to the page."""
    import hmac
    want = os.environ.get("CLIP_UAT_CODE", "")
    got = str((payload or {}).get("code") or "")
    return bool(want) and hmac.compare_digest(got.encode(), want.encode())


def _uat_admin(ctx, payload=None):
    # An access code, where one is set, opens the page to whoever holds it (business
    # testers in their own workspaces included); the allow-list stands only without one.
    if os.environ.get("CLIP_UAT_CODE"):
        return _uat_code_ok(payload)
    allowed = {x.strip().lower() for x in os.environ.get("CLIP_UAT_ADMINS", "").split(",") if x.strip()}
    if not allowed:
        return False
    ident = getattr(ctx, "identity", None)
    who = {_uat_ws(ctx).lower()}
    if ident is not None:
        who |= {str(ident.sub or "").lower(), str(getattr(ident, "email", "") or "").lower()}
    return bool(allowed & (who - {""}))


def _uat_get(name):
    rows = _exec("SELECT v FROM la_cache WHERE k = %s", (_UAT_KEYS[name],), fetch=True) or []
    try:
        return json.loads(rows[0][0]) if rows else None
    except Exception:
        return None


def _uat_put(name, value):
    _exec("INSERT INTO la_cache (k, v) VALUES (%s, %s) ON CONFLICT (k) DO UPDATE SET v = excluded.v",
          (_UAT_KEYS[name], json.dumps(value, default=str)))


def _uat_cif(raw):
    m = re.search(r"\d{6,9}", str(raw or ""))
    return m.group(0) if m else ""


# The LA cells a point names in its own words ("F59 blank", "OD limit in A29"). The point
# number itself is not read - 'A7', 'B8' are the tester's numbering, not cells.
_UAT_CELL = re.compile(r"(?<![A-Za-z0-9])([A-L])([1-9]\d{0,2})(?![A-Za-z0-9])")


def _uat_cells(issue):
    text = " ".join(str(issue.get(k) or "") for k in ("obs", "remark"))
    out = []
    for col, row in _UAT_CELL.findall(text):
        a = col + row
        if 2 <= int(row) <= 360 and a not in out:
            out.append(a)
    return out


def _uat_read_tracker(blob):
    """The 'Item status' sheet of the bank's UAT tracker, one dict per point."""
    wb = _xl_open(blob)
    if wb is None or "Item status" not in wb.sheetnames:
        raise ValueError("The file has no 'Item status' sheet - is it the UAT tracker?")
    ws = wb["Item status"]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise ValueError("The 'Item status' sheet is empty.")
    head = [str(h or "").strip().lower() for h in rows[0]]

    def col(*names):
        for i, h in enumerate(head):
            if any(h.startswith(n) for n in names):
                return i
        return None
    ix = {"date": col("date"), "by": col("raised"), "cif": col("cif"), "point": col("point"),
          "obs": col("observation"), "status": col("clip status"), "remark": col("clip remark"),
          "type": col("type")}
    if ix["cif"] is None or ix["status"] is None:
        raise ValueError("The 'Item status' sheet has no CIF or CLIP status column.")
    issues = []
    for r in rows[1:]:
        g = {k: (r[i] if i is not None and i < len(r) else None) for k, i in ix.items()}
        if not any(v not in (None, "") for v in g.values()):
            continue
        g = {k: ("" if v is None else (v.strftime("%d-%b-%Y") if hasattr(v, "strftime") else str(v).strip()))
             for k, v in g.items()}
        g["key"] = "|".join([g["date"], g["by"], g["cif"], g["point"], g["obs"][:60]])
        g["cells"] = _uat_cells(g)
        issues.append(g)
    return issues


def _uat_case_for(cif):
    """The newest case of a CIF that holds extractions."""
    rows = _exec("SELECT c.case_id FROM la_cases c WHERE (c.cif = %s OR c.cif = %s) AND EXISTS "
                 "(SELECT 1 FROM la_extractions e WHERE e.case_id = c.case_id) ORDER BY c.created_at DESC",
                 (cif, cif.lstrip("0")), fetch=True) or []
    return rows[0][0] if rows else None


def _uat_intake(cif):
    if not DB_URL:
        return {}
    try:
        rows = _exec("SELECT data->'kv'->%s FROM rya_memory WHERE scope = 'agent' AND data->'kv' ? %s",
                     ("case:" + cif, "case:" + cif), fetch=True) or []
    except Exception:
        return {}
    for (v,) in rows:
        d = v if isinstance(v, dict) else (json.loads(v) if v else {})
        if isinstance(d, dict) and d.get("intake"):
            return d["intake"]
    return {}


async def _uat_replay(case_ids):
    """{caseId: {values} | {error}} for each case, under this release's own LA logic."""
    import tempfile
    import asyncio as _aio
    cases = {}
    for cid in case_ids:
        ex = {}
        for dt, data in (_exec("SELECT doc_type, data FROM la_extractions WHERE case_id = %s", (cid,), fetch=True) or []):
            try:
                ex[dt] = json.loads(data) if isinstance(data, str) else data
            except Exception:
                pass
        cif = (_exec("SELECT cif FROM la_cases WHERE case_id = %s", (cid,), fetch=True) or [[""]])[0][0]
        cases[cid] = {"extractions": ex, "intake": _uat_intake(str(cif))}
    runner = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "uat_replay.js")
    with tempfile.TemporaryDirectory() as td:
        ip, op = os.path.join(td, "in.json"), os.path.join(td, "out.json")
        with open(ip, "w") as fh:
            json.dump({"cases": cases}, fh, default=str)
        proc = await _aio.create_subprocess_exec("node", runner, ip, op, stdout=_aio.subprocess.PIPE,
                                                 stderr=_aio.subprocess.PIPE)
        _, err = await _aio.wait_for(proc.communicate(), timeout=1200)
        if proc.returncode != 0:
            raise RuntimeError("Replay failed: " + err.decode("utf-8", "replace")[-400:])
        with open(op) as fh:
            return json.load(fh).get("cases") or {}


async def _uat_suite():
    """The automated regression suite shipped with this release: one result per test file."""
    import asyncio as _aio
    import sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    tdir = os.path.join(root, "tests")
    out = []
    if not os.path.isdir(tdir):
        return out
    for fn in sorted(os.listdir(tdir)):
        if fn.endswith(".test.js"):
            cmd = ["node", os.path.join(tdir, fn)]
        elif fn.startswith("test_") and fn.endswith(".py"):
            cmd = [sys.executable, "-c", "import importlib.util,sys;p=sys.argv[1];s=importlib.util.spec_from_file_location('t',p);"
                   "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);"
                   "[getattr(m,k)() for k in dir(m) if k.startswith('test_') and callable(getattr(m,k))]",
                   os.path.join(tdir, fn)]
        else:
            continue
        try:
            proc = await _aio.create_subprocess_exec(*cmd, cwd=root, stdout=_aio.subprocess.PIPE,
                                                     stderr=_aio.subprocess.PIPE)
            _, err = await _aio.wait_for(proc.communicate(), timeout=300)
            ok = proc.returncode == 0
            last = (err or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
            msg = "" if ok else (last[0][:200] if last else "failed")
        except Exception as e:
            ok, msg = False, str(e)[:200]
        out.append({"file": fn, "ok": ok, "error": msg})
    return out


def _uat_judge(issue, base_case, now_case):
    """One point against its baseline. A FIXED point passes or fails: pass / changed on the
    cells it names, pass_case / review on its whole case where it names none. A point still
    open (please check, waiting on a document or the bank, left manual) is not pass or fail -
    its case is replayed all the same and the page says whether anything moved since the
    baseline (open_same / open_moved), so a change on it is seen too. nocase: no stored case."""
    fixed = str(issue.get("status") or "").strip().lower() == "fixed"
    if not base_case or not now_case:
        return {"r": "nocase"}
    if now_case.get("error"):
        return {"r": "error", "error": now_case["error"]}
    was, now = base_case.get("values") or {}, now_case.get("values") or {}
    cells = issue.get("cells") or []
    pick = cells if cells else sorted(set(was) | set(now))
    # The cover's Date (A5) is the day the LA is drawn up, so it moves every day: a retest
    # the day after its baseline flagged every case on it (11 Nov, 222 points). Its form is
    # compared (a date, as printed), not the day.
    def same(a, x, y):
        if a in ("A5", "header!A5"):
            shape = lambda v: re.sub(r"[A-Za-z]", "X", re.sub(r"\d", "9", str(v if v is not None else "")))
            return shape(x) == shape(y)
        return str(x) == str(y)
    diffs = [{"cell": a, "was": was.get(a), "now": now.get(a)} for a in pick
             if not same(a, was.get(a, ""), now.get(a, ""))]
    if not fixed:
        return {"r": "open_moved" if diffs else "open_same", "cells": cells, "changed": len(diffs), "diffs": diffs[:12]}
    if cells:
        return {"r": "changed" if diffs else "pass", "cells": cells, "diffs": diffs}
    return {"r": "review" if diffs else "pass_case", "changed": len(diffs), "diffs": diffs[:12]}


async def handle_uat(ctx, event):
    if not _uat_admin(ctx, event.payload):
        need = bool(os.environ.get("CLIP_UAT_CODE"))
        tried = need and bool((event.payload or {}).get("code"))
        if tried:
            import asyncio as _aio
            await _aio.sleep(1.5)        # a wrong code costs time: guessing stays slow
        return {"ok": True, "admin": False, "needCode": need, "wrong": tried}
    ident = getattr(ctx, "identity", None)
    # Shown on the page as who imported / accepted / ran; the page sends its signed-in email.
    who = str((ident and (getattr(ident, "email", "") or ident.sub)) or (event.payload or {}).get("by") or _uat_ws(ctx))[:120]
    release = os.environ.get("CLIP_RELEASE", "")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    p = event.payload or {}
    if event.type == "uat.import":
        try:
            blob = await ctx.files.read(p.get("fileId"))
            issues = _uat_read_tracker(blob)
        except Exception as e:
            return {"ok": False, "error": str(e)[:300]}
        _uat_put("issues", {"at": now, "by": who, "file": p.get("name") or "", "issues": issues})
        return {"ok": True, "admin": True, "count": len(issues)}
    tracker = _uat_get("issues") or {}
    issues = tracker.get("issues") or []
    if event.type == "uat.baseline":
        cifs = sorted({_uat_cif(i.get("cif")) for i in issues} - {""})
        by_cif = {c: _uat_case_for(c) for c in cifs}
        vals = await _uat_replay(sorted({v for v in by_cif.values() if v}))
        _uat_put("baseline", {"at": now, "by": who, "release": release, "byCif": by_cif,
                              "cases": {k: v for k, v in vals.items() if not v.get("error")}})
        return {"ok": True, "admin": True, "cases": len(vals)}
    if event.type == "uat.retest":
        base = _uat_get("baseline")
        if not base:
            return {"ok": False, "admin": True, "error": "No baseline yet - accept one first."}
        vals = await _uat_replay(sorted({v for v in (base.get("byCif") or {}).values() if v}))
        results = {}
        for i in issues:
            cid = (base.get("byCif") or {}).get(_uat_cif(i.get("cif")))
            results[i["key"]] = dict(_uat_judge(i, (base.get("cases") or {}).get(cid), vals.get(cid)), case=cid)
        suite = await _uat_suite()
        _uat_put("last", {"at": now, "by": who, "release": release, "results": results, "suite": suite})
    base = _uat_get("baseline") or {}
    return {"ok": True, "admin": True, "release": release, "tracker": {k: tracker.get(k) for k in ("at", "by", "file")},
            "issues": issues, "baseline": {k: base.get(k) for k in ("at", "by", "release", "byCif")},
            "last": _uat_get("last")}


async def handle_db_maintenance(ctx, event):
    """Fixed database housekeeping: dead-tuple stats and VACUUM ANALYZE.

    No parameters and no caller-supplied SQL - the statement list is hard-coded,
    so this cannot be turned into a query endpoint. Exists because sustained
    100% DB CPU (stress-test days) starves autovacuum, and the bloat it leaves
    behind keeps the queue-poll queries expensive long after the load has gone.
    Postgres only; a sqlite dev run answers with a no-op.
    """
    if not DB_URL:
        return {"ok": True, "skipped": "sqlite - nothing to vacuum"}
    import psycopg
    stats_sql = ("SELECT relname, n_dead_tup, n_live_tup FROM pg_stat_user_tables "
                 "ORDER BY n_dead_tup DESC LIMIT 12")
    conn = psycopg.connect(DB_URL, autocommit=True)
    try:
        before = conn.execute(stats_sql).fetchall()
        conn.execute("VACUUM (ANALYZE)")
        after = conn.execute(stats_sql).fetchall()
        # What the database is actually spending its time on - fixed, read-only.
        activity = conn.execute(
            "SELECT state, count(*), left(min(query),160) FROM pg_stat_activity "
            "WHERE pid <> pg_backend_pid() GROUP BY state ORDER BY count(*) DESC").fetchall()
        top = []
        try:
            top = conn.execute(
                "SELECT calls, round((total_exec_time/1000)::numeric,1), "
                "round(mean_exec_time::numeric,2), left(query,200) "
                "FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 8").fetchall()
        except Exception:
            pass
    finally:
        conn.close()
    fmt = lambda rows: [{"table": r[0], "dead": r[1], "live": r[2]} for r in rows]
    return {"ok": True, "before": fmt(before), "after": fmt(after),
            "activity": [{"state": r[0], "n": r[1], "sample": r[2]} for r in activity],
            "topQueries": [{"calls": r[0], "totalSec": float(r[1]), "meanMs": float(r[2]),
                            "query": r[3]} for r in top]}


def _name_from_units(units, cif):
    """The obligor's name out of a case's stored extraction units, or ''.

    Read for a LIST row, so it only looks where a name is stated outright. The term sheet is
    the authority and carries a CIF per borrower where a group borrows, so the case's own CIF
    picks the right row instead of whichever entity came first - a sister company's name on
    the borrower's row is worse than no name.
    """
    want = str(cif or "").lstrip("0")
    first = ""
    for key in sorted(units):
        u = units.get(key) or {}
        if not isinstance(u, dict):
            continue
        for row in (u.get("borrowers") or []):
            if not isinstance(row, dict):
                continue
            nm = str(row.get("name") or "").strip()
            if not nm:
                continue
            if want and str(row.get("cif") or "").lstrip("0") == want:
                return nm
            first = first or nm
    if first:
        return first
    # Same authority ordering as _obligor_name: the prior LA and the borrower's own
    # financial papers outrank identity documents, of which a group pack holds one
    # per entity - alphabetical order crowned a related party's licence.
    def _rank(key):
        base = str(key).split("#")[0]
        order = ("la_prior", "structure", "credit_memo", "call_report", "financials",
                 "bank_statement", "spread", "aecb", "trade_licence", "id")
        return order.index(base) if base in order else len(order)
    ranked = sorted(units, key=lambda k: (_rank(k), str(k)))
    for field in ("customer_name", "legal_entity_name", "obligor_name", "company_name"):
        for key in ranked:
            u = units.get(key) or {}
            if isinstance(u, dict):
                v = u.get(field)
                if isinstance(v, str) and v.strip():
                    return v.strip()
    return ""


async def handle_cases_list(ctx, event):
    """Every renewal case in this workspace, from the tables that hold them.

    The Applications list and the Dashboard used to derive this by downloading the whole
    workspace run history and the whole pending-approvals list, then reconstructing each case
    from the runs that happened to mention it - 2,260 runs and about 5 MB between the two
    lists here. On a container this size that read stalls, and when it stalls both screens
    say "No applications yet", which is a statement about the cases and not about the read.

    A case is a row in la_cases. That is the fact the screens want, it is cheap, and it does
    not get slower every time the agent runs.

    What is returned is deliberately raw: the document types held, the report's first lines,
    the renewal row's status. The client already knows how to count a product's required
    documents and how to read a customer's name out of a report heading, and duplicating
    either here would be a second place for them to disagree.
    """
    rows = _exec("SELECT case_id, cif, draft_report, created_at FROM la_cases",
                 (), fetch=True) or []
    renewals = {}
    for r in (_exec("SELECT case_id, product, status, updated_at, final_report FROM la_renewals",
                    (), fetch=True) or []):
        renewals[r[0]] = r
    # Extractions live in the la_extractions table (one row per case_id + doc_type), NOT in
    # the la_cases.extractions column - case_load reads them from there and ignores the
    # column. Deriving doc types from the column left every case, submitted ones included,
    # reporting zero documents held, so the Applications list read "0 of 13 required" over a
    # fully extracted case. Types come from the table, split on '#partN' the way case_load
    # keys them, so a chunked document still counts as its one type.
    types_by_case = {}
    for cid, dt in (_exec("SELECT case_id, doc_type FROM la_extractions", (), fetch=True) or []):
        types_by_case.setdefault(cid, set()).add(str(dt).split("#part")[0])
    # How many FILES the case was read from, not how many types they collapsed to.
    # A 130-file pack showing as "20 docs" reads like 110 documents were ignored.
    # Each extraction unit records its source file in the JSON's _file; a document
    # split into page chunks repeats the name with a .pN-M suffix, which is one
    # file. Counted in SQL so the list read stays one cheap query per table.
    files_by_case = {}
    try:
        for cid, n in (_exec(
                "SELECT case_id, COUNT(DISTINCT regexp_replace(data::json->>'_file', "
                "'\\.p[0-9]+-[0-9]+', '')) FROM la_extractions GROUP BY case_id",
                (), fetch=True) or []):
            files_by_case[cid] = int(n or 0)
    except Exception as e:
        ctx.logs.error("cases.list could not count source files", error=str(e))
    out = []
    for case_id, cif, draft, created in rows:
        doc_types = sorted(types_by_case.get(case_id, ()))
        ren = renewals.get(case_id)
        report = (ren[4] if ren and ren[4] else draft) or ""
        submitted = bool(ren and str(ren[2] or "") == "submitted" and ren[4])
        if submitted:
            status = "submitted"
        elif report:
            status = "review"            # composed, awaiting the human gate
        elif doc_types:
            status = "extracting"
        else:
            status = "collecting"
        # The obligor's name as the documents state it, for a case whose report has not been
        # composed yet. Only read when there is no report to take it off and the case holds
        # extractions to read - loaded per case because it needs the extracted fields, not
        # just the type names, and only a handful of cases are ever in that state at once.
        hint = ""
        if not report and doc_types:
            units = {}
            for dt, data in (_exec("SELECT doc_type, data FROM la_extractions WHERE case_id = %s",
                                   (case_id,), fetch=True) or []):
                try:
                    units[dt] = json.loads(data)
                except Exception:
                    pass
            hint = _name_from_units(units, cif)
        out.append({"caseId": case_id, "cif": cif, "docTypes": doc_types,
                    "files": files_by_case.get(case_id, 0),
                    "status": status,
                    "product": (ren[1] if ren and ren[1] else str(case_id).split("-")[0]),
                    # Only a submitted renewal writes updated_at; a case in review has
                    # none and an empty timestamp loses every tie-break, so a case
                    # composed TODAY sat under review cases from weeks ago. Its own
                    # created_at is the honest fallback - the row exists since then.
                    "updated": (ren[3] if ren and ren[3] else (created or "")),
                    # Enough of the report for the client to read the obligor's name off it.
                    # 400 characters covered the title only, which older reports do not put
                    # the name in - they carry it in a Customer Name row a little further
                    # down. Still kilobytes for the whole list, which is the point.
                    "reportHead": report[:1200],
                    "customerHint": hint})
    return {"cases": out, "count": len(out)}


# Case-scoped tables a case lives across. Deleting a case removes its row from every
# one of these; la_archive (customer master) and the S3 files (tagged by cif, shared,
# workspace-scoped) are deliberately left alone - a case is the analysis over a
# customer's documents, not the customer or the documents themselves.
_CASE_TABLES = (
    "la_cases", "la_renewals", "la_extractions", "la_overrides",
    "la_section_feedback", "la_report_history", "financial_analysis",
    "cashflow_analysis", "stage_transitions", "la_plan_guard",
)


def _case_deleted(case_id):
    """True once a case has been deleted, so a job already queued for it stops there
    instead of writing to the case or raising a new approval. A failed read counts as
    not deleted: the job then runs as it always did."""
    try:
        return bool(_exec("SELECT 1 FROM la_deleted_cases WHERE case_id = %s",
                          (case_id,), fetch=True))
    except Exception:
        return False


def _case_opened_at(case_id):
    """When the case was opened (la_cases.created_at), or None."""
    if not case_id:
        return None
    try:
        r = _exec("SELECT created_at FROM la_cases WHERE case_id = %s", (case_id,), fetch=True)
        return r[0][0] if r and r[0][0] else None
    except Exception:
        return None


def _this_case(case_id, at):
    """True unless `at` is from before the case was opened. Deleting a case clears its
    tables, but what is kept by key (the credit view, flags, copilot turns, the source
    check) outlived it, and a case opened again for the same CIF showed the old pack's
    credit view, its figure links pointing at parts that no longer exist (UAT 17 Nov,
    Lumora 9011441: deleted 11:34, re-uploaded 11:40). Nothing is deleted here;
    older entries are simply not this case's."""
    return not _before(at, _case_opened_at(case_id))


def _before(at, ref):
    """True when timestamp `at` is earlier than `ref`. Either may be a datetime or an
    ISO string; anything unreadable is never 'before', so a file is not dropped on a
    bad date."""
    def dt(x):
        if isinstance(x, datetime):
            return x if x.tzinfo else x.replace(tzinfo=timezone.utc)
        try:
            v = datetime.fromisoformat(str(x).strip().replace("Z", "+00:00"))
            return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        except Exception:
            return None
    a, r = dt(at), dt(ref)
    return bool(a and r and a < r)


async def handle_cases_delete(ctx, event):
    """Delete one or more renewal cases and everything scoped to them.

    Takes {"caseIds": [...]} (or a single "caseId"), and "by" for the record. For each
    case_id it deletes the row from every case-scoped table in _CASE_TABLES. The customer
    master (la_archive) and the uploaded files are left in place, so a case deleted here
    can be reopened by starting a fresh renewal for the same CIF. An approved case is the
    bank's record of a decision and is refused. Returns the ids removed, the ids refused
    and a per-id row count so the caller can confirm what actually existed.
    """
    payload = event.payload or {}
    ids = payload.get("caseIds")
    if not ids and payload.get("caseId"):
        ids = [payload["caseId"]]
    ids = [str(i).strip() for i in (ids or []) if str(i).strip()]
    removed, refused = {}, []
    now = datetime.now(timezone.utc).isoformat()
    for case_id in ids:
        if _exec("SELECT 1 FROM la_renewals WHERE case_id = %s AND status = 'submitted' "
                 "AND final_report IS NOT NULL AND final_report <> ''", (case_id,), fetch=True):
            refused.append(case_id)
            continue
        cif_row = _exec("SELECT cif FROM la_cases WHERE case_id = %s", (case_id,), fetch=True)
        _exec("INSERT INTO la_deleted_cases (case_id, deleted_by, deleted_at) VALUES (%s, %s, %s) "
              "ON CONFLICT (case_id) DO UPDATE SET deleted_by = EXCLUDED.deleted_by, "
              "deleted_at = EXCLUDED.deleted_at",
              (case_id, str(payload.get("by") or ""), now), fetch=False)
        rows = 0
        for table in _CASE_TABLES:
            try:
                _exec(f"DELETE FROM {table} WHERE case_id = %s",
                      (case_id,), fetch=False)
                if table == "la_plan_guard":
                    # Per-docType claims live under "<case_id>#<doc_type>" - clear
                    # them too so a re-driven case fans out again.
                    _exec("DELETE FROM la_plan_guard WHERE case_id LIKE %s",
                          (case_id + "#%",), fetch=False)
            except Exception:
                # A table may not exist on an older DB - the delete of the rest of the
                # case still stands.
                continue
            rows += 1
        removed[case_id] = rows
        # The live record would otherwise keep offering this case for its CIF.
        if cif_row:
            live = await ctx.memory.get(f"case:{cif_row[0][0]}", scope="agent") or {}
            if live.get("caseId") == case_id:
                await ctx.memory.set(f"case:{cif_row[0][0]}", {}, scope="agent")
    return {"deleted": list(removed.keys()), "refused": refused, "count": len(removed)}


async def handle_case_declare(ctx, event):
    """Backfill the Declare-step answers onto an already-open case.

    New cases persist the intake at case.start; cases opened before that (or
    started from chat with no wizard) hold none, so the declared borrowing
    structure never reached the server and every other browser rendered the
    default. The UI sends this once when it holds local answers the case
    lacks. Merge, never overwrite: an answer already recorded at start is a
    declaration someone made - a later browser's restored default must not
    replace it."""
    p = event.payload or {}
    cif = str(p.get("cif") or "").strip()
    case_id = str(p.get("caseId") or "").strip()
    if not cif and case_id:
        cif = _cif_from_case_id(case_id)
    intake = p.get("intake") or {}
    if not cif or not isinstance(intake, dict) or not intake:
        return {"ok": False, "error": "cif and intake are required"}
    live = await ctx.memory.get(f"case:{cif}", scope="agent") or {}
    if not live.get("caseId"):
        # The live memory record can be gone (older case, memory trimmed) while
        # the case itself is real - the DB is the authority on that. Rebuild the
        # record rather than refusing the declaration.
        res = await case_load({"cif": cif, "caseId": case_id})
        if not res.get("found"):
            return {"ok": False, "error": "no open case for this CIF"}
        live = {"caseId": (res.get("case") or {}).get("caseId") or case_id,
                "cif": cif, **{k: v for k, v in live.items() if k != "intake"}}
    own_case = case_id or live.get("caseId")
    newest = not case_id or str(live.get("caseId") or "") == case_id
    cur = (await ctx.memory.get(f"intake:{own_case}", scope="agent")
           or (live.get("intake") if newest else None) or {})
    merged = {**{k: v for k, v in intake.items() if v not in (None, "")}, **cur}
    await ctx.memory.set(f"intake:{own_case}", merged, scope="agent")
    if newest:
        live["intake"] = merged
        await ctx.memory.set(f"case:{cif}", live, scope="agent")
    return {"ok": True, "intake": merged}


async def handle_case_not_required(ctx, event):
    """Record, or undo, a reviewer's 'Not required' on one missing document of one party.

    Classify lists the required documents a party's pack lacks; each can be uploaded or marked
    not required (bank call 23 Nov: "we keep a control of what documents are required and what
    is the audit trail"). The mark is kept on the case's intake under notRequired, keyed by
    party and document, with who and when, so every browser shows it and the case history has
    it. payload: {cif, caseId, key, entry: {party, who, doc, docKey, by, at}} to record, or
    {cif, caseId, key, remove: true} to undo (the undo is kept as a history line too)."""
    p = event.payload or {}
    cif = str(p.get("cif") or "").strip()
    case_id = str(p.get("caseId") or "").strip()
    if not cif and case_id:
        cif = _cif_from_case_id(case_id)
    key = str(p.get("key") or "").strip()[:300]
    if not cif or not key:
        return {"ok": False, "error": "cif and key are required"}
    live = await ctx.memory.get(f"case:{cif}", scope="agent") or {}
    own_case = case_id or live.get("caseId")
    if not own_case:
        return {"ok": False, "error": "no open case for this CIF"}
    newest = not case_id or str(live.get("caseId") or "") == case_id
    cur = (await ctx.memory.get(f"intake:{own_case}", scope="agent")
           or (live.get("intake") if newest else None) or {})
    cur = dict(cur)
    nr = dict(cur.get("notRequired") or {})
    hist = list(cur.get("notRequiredLog") or [])
    if p.get("remove"):
        was = nr.pop(key, None)
        hist.append({"key": key, "action": "undone", "by": str(p.get("by") or "")[:120],
                     "at": str(p.get("at") or "")[:40], "was": was})
    else:
        e = p.get("entry") or {}
        entry = {k: str(e.get(k) or "")[:200] for k in ("party", "who", "doc", "docKey", "by", "at")}
        nr[key] = entry
        hist.append({"key": key, "action": "not_required", **entry})
    cur["notRequired"] = nr
    cur["notRequiredLog"] = hist[-500:]
    await ctx.memory.set(f"intake:{own_case}", cur, scope="agent")
    if newest and live:
        live["intake"] = cur
        await ctx.memory.set(f"case:{cif}", live, scope="agent")
    return {"ok": True, "notRequired": nr}


async def handle_case_snapshot(ctx, event):
    """The extractions stored on one case, addressed by that case.

    The review screen used to obtain them by listing every run in the workspace and
    mining the compose run's trace for case.load's result. On this workspace that is
    2158 runs and 2 MB per call, ten seconds when it answers at all, and it is polled
    on a timer - so the Customer, Facility, Financial, KYC and Cashflow tabs come up
    empty and nothing says why, because the load sits inside a catch that treats the
    panel as cosmetic. It also gets slower with every run the workspace has ever
    executed, which is the wrong direction for a screen a reviewer opens repeatedly.

    The figures belong to the case, not to the run that happened to read them. Same
    per-unit shape case.load returns, because the client merges the '#partN' units
    itself and carries each figure's page and locator off the '_' keys while it does.
    """
    p = event.payload or {}
    cif = str(p.get("cif") or "").strip()
    case_id = str(p.get("caseId") or "").strip()
    # 'LA-9077634' -> '9077634', and 'LA-9077634-c2' -> '9077634'. The case id is what the UI
    # has in hand on the review screen; the CIF is what the case is stored under. A cycle
    # suffix (-c2, -c3) must not be read as the CIF, so pull the digit run, not the last dash
    # segment.
    if not cif and case_id:
        cif = _cif_from_case_id(case_id)
    if not cif and not case_id:
        return {"found": False, "error": "case.snapshot needs cif or caseId"}
    # Load the exact case the screen is showing when it names one, so opening a specific
    # renewal cycle from the list shows that cycle's figures rather than the active one.
    res = await case_load({"cif": cif, "caseId": case_id})
    if not res.get("found"):
        return {"found": False, "cif": cif}
    case = res.get("case") or {}
    # The review screen also needs the FILES already attached to this case, not
    # only the extractions already produced from them. Reopening a case after an
    # upload but before extraction, or after the runs list has been trimmed from
    # the client state, otherwise shows an empty dropzone over a case that does
    # already hold documents. The agent case memory is the source of truth for
    # received fileIds; files.list supplies stable name/size metadata for those
    # ids without reading the bytes.
    received = []
    old_files = {}   # fileId -> name: sent to this CIF before the case was opened
    live_intake = None
    try:
        live = await ctx.memory.get(f"case:{cif}", scope="agent") or {}
        live_intake = await ctx.memory.get(f"intake:{case_id}", scope="agent") if case_id else None
        if not live_intake and (not case_id or str(live.get("caseId") or "") == case_id):
            live_intake = live.get("intake")
        got = live.get("received") or {}
        if not case_id or str(live.get("caseId") or "") == str(case.get("caseId") or case_id):
            meta = {}
            by_name = {}
            try:
                listed = await ctx.files.list({"cif": cif}) or []
            except Exception:
                listed = []
            for f in listed:
                fid = str(f.get("id") or "").strip()
                if fid:
                    meta[fid] = {"name": f.get("name") or "", "size": f.get("size")}
                nm = str(f.get("name") or "").strip()
                if nm:
                    by_name.setdefault(nm, []).append(f)
            seen = set()
            # Files directly uploaded with a docType tag belong to the case even
            # when the live case memory no longer holds their fileIds. Extraction
            # chunk artifacts (id.p1-3.pdf, aecb.p2-4.pdf - page splits the
            # pipeline wrote back) carry the docType tag too, but they are NOT
            # uploads: counting them inflated a 76-file pack to 120 in the
            # classify tray. Skip them on BOTH branches, not just the
            # uncommitted one.
            for f in listed:
                tags = f.get("tags") or {}
                dt = str(tags.get("docType") or "").strip()
                fid = str(f.get("id") or "").strip()
                if not dt or not fid:
                    continue
                if re.search(r"\.p\d+-\d+\.pdf$", str(f.get("name") or ""), re.IGNORECASE):
                    continue
                key = (dt, fid)
                if key in seen:
                    continue
                received.append({"docType": dt, "fileId": fid,
                                 "name": f.get("name") or "", "size": f.get("size")})
                seen.add(key)
            # Uncommitted uploads: the wizard stores files with ONLY a cif tag
            # (docType is assigned at classify-commit). They are still this
            # case's pack - without them a user who cleared the browser (or
            # changed machines) mid-classification reopens onto an empty
            # dropzone over 114 stored files, which reads as lost work. Each
            # carries the AI classification the worker already produced
            # (classify:<fileId> memory), so the tray rebuilds reviewed, not
            # blank. Chunk files (.pN-M.pdf) are extraction artifacts, not
            # uploads - skip them.
            # Files the classify-commit attached to the case keep their cif-only
            # tag (the wizard stores them before the RM confirms a type), so they
            # are NOT uncommitted: the case's own received map names their type.
            # Treating them as uncommitted cost one journaled memory read per file
            # on every snapshot - 115 reads, 80 seconds, on a real pack - and listed
            # each file twice in the tray.
            committed_dt = {}
            for cdt in (got or {}):
                for cfid in _file_ids(got, cdt):
                    committed_dt.setdefault(str(cfid), str(cdt))
            # A file sent to this CIF before this case was opened belongs to an
            # earlier case - one that was deleted and started again keeps its uploads
            # in the file store, and they joined the new case's tray (UAT 12 Nov,
            # Lumora Lighting: 205 uploaded to the new case, 206 shown).
            opened = _case_opened_at(case_id or case.get("caseId"))
            # A case shows only the files uploaded to it (UAT 12 Nov). Only files
            # filed under this CIF count here: a pack staged before its case opened
            # carries a temporary tag, never the CIF, so it is never one of these.
            for f in (listed if opened else []):
                fid = str(f.get("id") or "").strip()
                if fid and str((f.get("tags") or {}).get("cif") or "") == str(cif) \
                        and _before(f.get("createdAt"), opened):
                    old_files[fid] = str(f.get("name") or "")
            for f in listed:
                tags = f.get("tags") or {}
                fid = str(f.get("id") or "").strip()
                nm = str(f.get("name") or "")
                if not fid or str(tags.get("docType") or "").strip():
                    continue
                if opened and not committed_dt.get(fid) and _before(f.get("createdAt"), opened):
                    continue
                if re.search(r"\.p\d+-\d+\.pdf$", nm, re.IGNORECASE):
                    continue
                if ("", fid) in seen:
                    continue
                cdt = committed_dt.get(fid)
                if cdt:
                    if (cdt, fid) not in seen:
                        received.append({"docType": cdt, "fileId": fid, "name": nm, "size": f.get("size")})
                        seen.add((cdt, fid))
                    continue
                ai = {}
                try:
                    ai = await ctx.memory.get(f"classify:{fid}", scope="agent") or {}
                except Exception:
                    ai = {}
                received.append({"docType": None, "fileId": fid, "name": nm,
                                 "size": f.get("size"),
                                 "aiType": (ai.get("docType") or "") if ai.get("status") == "done" else "",
                                 "aiConfidence": ai.get("confidence"),
                                 # The party and subject too: a case reopened from
                                 # here lost them, and the Classify grid showed
                                 # every file in an unnamed 'not declared' column
                                 # (UAT 11 Nov, Lumora Lighting, 9011441).
                                 **({"aiParty": ai.get("party") or "",
                                     "aiSubject": ai.get("subjectName") or "",
                                     "aiCif": str(ai.get("subjectCif") or ""),
                                     "aiCovers": ai.get("coveredNames") or []}
                                    if ai.get("status") == "done" else {}),
                                 "uncommitted": True})
                seen.add(("", fid))
            # Historical and bulk-path files may have no docType tag on the
            # stored file; the extraction row still records the source file name
            # (and newer rows the fileId). Use that to recover openable links.
            for dt, data in (case.get("extractions") or {}).items():
                base = str(dt).split("#part")[0]
                fid = str((data or {}).get("_fileId") or "").strip()
                name = str((data or {}).get("_file") or "").strip()
                if not fid and name:
                    norm = re.sub(r"\.p\d+-\d+(?=\.[A-Za-z0-9]+$|$)", "", name)
                    cands = by_name.get(name) or by_name.get(norm) or []
                    if len(cands) == 1:
                        fid = str(cands[0].get("id") or "").strip()
                        name = str(cands[0].get("name") or name)
                key = (base, fid or name)
                if not base or key in seen or (not fid and not name):
                    continue
                received.append({"docType": base, "fileId": fid or None,
                                 "name": name or "", "size": (meta.get(fid) or {}).get("size") if fid else None})
                seen.add(key)
            for doc_type, ids in (got.items() if isinstance(got, dict) else []):
                for fid in _file_ids(got, doc_type):
                    m = meta.get(str(fid), {})
                    key = (str(doc_type), str(fid))
                    if key in seen:
                        continue
                    received.append({"docType": doc_type, "fileId": fid,
                                     "name": m.get("name") or "", "size": m.get("size")})
                    seen.add(key)
        else:
            # An older cycle: the live record and the CIF's file list are the newest
            # cycle's, so only what its own extractions name is its own. Without these its
            # citations cannot open their files (7 Nov, LA-9626856 went from 673 to 0).
            seen = set()
            for dt, data in (case.get("extractions") or {}).items():
                base = str(dt).split("#part")[0]
                fid = str((data or {}).get("_fileId") or "").strip()
                name = str((data or {}).get("_file") or "").strip()
                if not base or (not fid and not name) or (base, fid or name) in seen:
                    continue
                received.append({"docType": base, "fileId": fid or None, "name": name})
                seen.add((base, fid or name))
    except Exception as e:
        ctx.logs.error("case.snapshot could not read received files", error=str(e))
    # Only the figures. case.load also returns the report schema, the renewal record and
    # the archive row, and none of them is read by the screen that asks for this - sending
    # them would put weight back on the one call whose weight was the whole problem.
    # The composed report too, when the case has one. It is tens of kilobytes against the
    # 2.7 MB of pending approvals the screen reads otherwise, and it is the same text: the
    # approved report if this renewal has been signed off, else the stored draft.
    report, approved = "", False
    try:
        row = _exec("SELECT final_report FROM la_renewals WHERE case_id = %s AND status = 'submitted'",
                    (case.get("caseId"),), fetch=True)
        if row and row[0][0]:
            report, approved = row[0][0], True
        else:
            row = _exec("SELECT draft_report FROM la_cases WHERE case_id = %s",
                        (case.get("caseId"),), fetch=True)
            report = (row and row[0][0]) or ""
    except Exception as e:
        ctx.logs.error("case.snapshot could not read the stored report", error=str(e))
    intake_out = case.get("intake")
    if isinstance(intake_out, str):
        try:
            intake_out = json.loads(intake_out)
        except Exception:
            intake_out = None
    if intake_out is not None and not isinstance(intake_out, dict):
        try:
            intake_out = json.loads(json.dumps(intake_out, default=str))
        except Exception:
            intake_out = None
    if not isinstance(intake_out, dict):
        intake_out = live_intake if isinstance(live_intake, dict) else None
    # The reviewer's 'Not required' marks live on the live intake record (case.not_required):
    # carried onto whichever intake is returned.
    if isinstance(live_intake, dict) and live_intake.get("notRequired") is not None:
        intake_out = {**(intake_out or {}), "notRequired": live_intake.get("notRequired") or {},
                      "notRequiredLog": live_intake.get("notRequiredLog") or []}
    # How much of the extraction plan is still ahead. The screen's progress used
    # to count only the units it had SEEN start, so on a 318-unit pack it read
    # "14 of 14 parts, finished" while 300 units sat unclaimed on the queue.
    extract_queue = {"pending": 0, "running": 0}
    try:
        rows = _exec("SELECT status, COUNT(*) FROM rya_jobs WHERE data->>'handler' = 'extract_unit' "
                     "AND data->'payload'->>'caseId' = %s AND status IN ('pending', 'running') "
                     "GROUP BY status", (case.get("caseId"),), fetch=True) or []
        for st, n in rows:
            extract_queue[str(st)] = int(n)
    except Exception as e:
        ctx.logs.error("case.snapshot could not count queued extraction units", error=str(e))

    # Files from before the case was opened leave the list, committed or not (an
    # earlier case's upload approved into this one before release 118). A name the
    # case also holds a later copy of stays, under that copy.
    if old_files:
        received = [it for it in received if str(it.get("fileId") or "") not in old_files]
    kept_names = {str(it.get("name") or "") for it in received}
    not_this_case = sorted({n for n in old_files.values() if n and n not in kept_names})

    # The reviewer's party tag rides with each committed file, so every browser
    # shows the case's own parties, not its saved copy (UAT 11 Nov, item 6).
    fparty = case.get("fileParty") or {}
    # Cases committed before the confidence was kept: the classifier's own answer is
    # still in classify:<fileId>. A background job copies it into one record per case
    # (one read here, not one per file), so the next open shows the scores.
    clsmeta = {}
    try:
        clsmeta = await ctx.memory.get(f"clsmeta:{cif}", scope="agent") or {}
    except Exception:
        clsmeta = {}
    need = [str(it.get("fileId")) for it in received if it.get("docType") and it.get("fileId")
            and "conf" not in (fparty.get(str(it.get("fileId"))) or {})
            and str(it.get("fileId")) not in clsmeta]
    # Re-queue after 10 minutes: a job lost in a rollout must not block the case for good.
    import time as _time
    if need and (_time.time() - float(clsmeta.get("_queued") or 0)) > 600:
        try:
            await ctx.memory.set(f"clsmeta:{cif}", {**clsmeta, "_queued": _time.time()}, scope="agent")
            await ctx.jobs.schedule("cls_backfill", {"cif": cif, "fileIds": sorted(set(need))[:400]})
        except Exception:
            pass
    for it in received:
        fid = str(it.get("fileId") or "")
        pm = fparty.get(fid) if it.get("docType") else None
        bm = clsmeta.get(fid) if it.get("docType") and fid else None
        if bm and isinstance(bm, dict):
            if bm.get("conf") is not None:
                it["conf"] = bm["conf"]
            if bm.get("party"):
                it["party"] = bm["party"]
            if bm.get("subject"):
                it["subject"] = bm["subject"]
            if bm.get("cif"):
                it["cif"] = bm["cif"]
        if pm:
            if pm.get("party"):
                it["party"] = pm["party"]
            if pm.get("subject"):
                it["subject"] = pm["subject"]
            for k in ("conf", "src", "byHand", "cif"):
                if pm.get(k) is not None:
                    it[k] = pm[k]

    return {"found": True, "caseId": case.get("caseId"), "cif": cif,
            "extractions": case.get("extractions") or {},
            "received": received,
            "notThisCase": not_this_case,
            "extractQueue": extract_queue,
            # The declared route (LA type, structure, related parties, simplified
            # eligibility) travels with the case: without it a user returning on a
            # fresh browser loses the declaration and the required-document set
            # silently reverts to the default route.
            "intake": intake_out,
            "report": report, "reportApproved": approved}


async def handle_save_draft_report(ctx, event):
    """Store, on its case, a composed report the review screen already holds.

    Reports composed before draft_report existed live only inside their pending approval, so
    the only way to read one is to download every pending approval in the workspace. The screen
    that has just paid that cost hands the text back once, and no later visit pays it again.

    Verbatim text only. Nothing here computes, reformats or merges a figure - it is the same
    body the approval carries, moved to where the case can answer for it.
    """
    p = event.payload or {}
    case_id = str(p.get("caseId") or "").strip()
    report = p.get("report")
    if not case_id or not isinstance(report, str) or len(report) < 200:
        return {"saved": False, "error": "case.save_draft_report needs a caseId and a report body"}
    rows = _exec("SELECT draft_report FROM la_cases WHERE case_id = %s", (case_id,), fetch=True)
    if not rows:
        return {"saved": False, "error": "no case " + case_id}
    # Never replace a stored report with a shorter one. A truncated body is a regression the
    # reviewer cannot see, and the approval's own copy remains authoritative either way.
    if rows[0][0] and len(rows[0][0]) >= len(report):
        return {"saved": False, "kept": True, "chars": len(rows[0][0])}
    _exec("UPDATE la_cases SET draft_report = %s WHERE case_id = %s", (report, case_id))
    return {"saved": True, "caseId": case_id, "chars": len(report)}


async def handle_compose_requested(ctx, event):
    """Re-compose the report from the extractions already stored on the case.

    compose_report was reachable only as the on_complete of the extraction group,
    so the only way to get a report was to re-read every document - 165 model
    calls and a quarter of an hour on the Glazier pack - even when all of them had
    already succeeded and the thing that failed was the single compose call after
    them. That made every compose fix cost a full re-extraction to test, and it
    left no answer to the ordinary request: the reviewer corrected two cells and
    wants the report again.

    Extraction is the expensive, already-done half; this reschedules only the
    cheap half. It deliberately does not re-read or re-classify anything, so a
    case with no extractions gets an empty report rather than a silent re-run of
    the pipeline - the caller asked to compose, not to ingest.
    """
    p = event.payload or {}
    cif = str(p.get("cif") or "").strip()
    case_id = str(p.get("caseId") or "").strip()
    if not cif and not case_id:
        return {"ignored": "compose.requested needs cif or caseId"}
    if not case_id:
        case_id = f"LA-{cif}"
    if not cif:
        cif = _cif_from_case_id(case_id)
    rows = _exec("SELECT COUNT(*) FROM la_extractions WHERE case_id = %s",
                 (case_id,), fetch=True)
    have = int(rows[0][0]) if rows else 0
    if not have:
        return {"composed": False, "caseId": case_id,
                "reason": "no extractions are stored for this case - upload and "
                          "classify the documents first"}
    await ctx.jobs.schedule("compose_report", {"cif": cif, "caseId": case_id,
                                               "requested": True})
    return {"composed": "queued", "caseId": case_id, "extractions": have}


async def handle_extract_retry(ctx, event):
    """Re-extract ONE already-classified file of a case, on demand.

    A unit whose model call fails deterministically saves a fail-stub (so the
    group can complete and compose can fire) - honest, but until now the only
    remedies were re-committing the whole pack or editing cells by hand. This
    is the surgical path the Extract screen's Retry button posts: clear the
    file's previous parts (stubs included), re-plan just that file's units and
    fan them out as their own group, recomposing once they land. Other files'
    extractions are untouched; new parts number past everything stored for the
    docType so a concurrent good file of the same type is never overwritten.
    """
    p = event.payload or {}
    cif = str(p.get("cif") or "").strip()
    case_id = str(p.get("caseId") or "").strip()
    doc_type = str(p.get("docType") or "").strip()
    file_id = str(p.get("fileId") or "").strip()
    file_name = str(p.get("fileName") or "").strip()
    if not cif and case_id:
        cif = _cif_from_case_id(case_id)
    if not cif or not doc_type:
        return {"retried": False, "error": "extract.retry needs cif/caseId and docType"}
    case = await ctx.memory.get(f"case:{cif}", scope="agent") or {}
    if not case_id:
        case_id = str(case.get("caseId") or f"LA-{cif}")
    # Resolve the ORIGINAL uploaded file. The UI may only hold a chunk's id
    # (chunks get fresh fileIds at planning time), so trust the id only when
    # the case actually attached it; otherwise recover by name, and when the
    # docType holds exactly one file there is nothing to disambiguate.
    ids = [str(i) for i in _file_ids(case.get("received") or {}, doc_type)]
    if file_id not in ids:
        pick = ""
        if file_name:
            try:
                for f in await ctx.files.list({"cif": cif}) or []:
                    if str(f.get("name") or "") == file_name and str(f.get("id") or "") in ids:
                        pick = str(f.get("id"))
                        break
            except Exception:
                pass
        file_id = pick or (ids[0] if len(ids) == 1 else file_id)
    if not file_id:
        return {"retried": False,
                "error": f"could not resolve which {doc_type} file to retry - "
                         "name it via fileName or fileId"}
    # Clear this file's previous parts - fail stubs and stale figures both -
    # and find the highest part number stored for the docType so the fresh
    # units never collide with another file's parts.
    rows = _exec("SELECT doc_type, data FROM la_extractions WHERE case_id = %s "
                 "AND (doc_type = %s OR doc_type LIKE %s)",
                 (case_id, doc_type, doc_type + "#part%"), fetch=True) or []
    cleared, max_part = 0, -1
    for dt, data in rows:
        try:
            d = data if isinstance(data, dict) else json.loads(data or "{}")
        except Exception:
            d = {}
        m = re.search(r"#part(\d+)$", str(dt))
        max_part = max(max_part, int(m.group(1)) if m else 0)
        if str(d.get("_fileId") or "") == file_id or \
                (file_name and str(d.get("_file") or "") == file_name):
            _exec("DELETE FROM la_extractions WHERE case_id = %s AND doc_type = %s",
                  (case_id, dt))
            cleared += 1
    raw = await ctx.files.as_document(file_id)
    fname = raw.get("name") or file_name or doc_type
    pay = {"cif": cif, "caseId": case_id, "fileParty": case.get("fileParty") or {}}
    # Part numbers are CLAIMED, not just computed. Two retries for the same docType
    # fired together (the FAB and NBF offer letters) both read max_part 2029, both
    # planned from 2030, and the second file's rows overwrote the first's. Each
    # retry now claims a block of 1000 parts in la_plan_guard; a block another
    # retry already holds moves it up by 1000 and tries again.
    base = ((max_part + 1) // 1000 + 1) * 1000
    while True:
        got = _exec("INSERT INTO la_plan_guard (case_id, created_at) VALUES (%s, %s) "
                    "ON CONFLICT (case_id) DO NOTHING RETURNING case_id",
                    (f"{case_id}#{doc_type}#retry{base}",
                     datetime.now(timezone.utc).isoformat()), fetch=True)
        if got:
            break
        base += 1000
    units, part = [], base
    try:
        part = await _plan_file_units(units, pay, doc_type, file_id, fname,
                                      raw, part, ctx)
    except Exception:
        units.append({"cif": cif, "caseId": case_id, "docType": doc_type,
                      "fileId": file_id, "part": part, "pages": [1, 1],
                      "fileName": fname, **_unit_party(pay, file_id)})
    # A retry is the RM asking for a new read: it must not repeat the stored one.
    for u in units:
        u["fresh"] = True
    await ctx.jobs.schedule_group(
        [("extract_unit", u) for u in units],
        on_complete=("compose_report", {"cif": cif, "caseId": case_id}))
    return {"retried": True, "caseId": case_id, "docType": doc_type,
            "fileId": file_id, "units": len(units), "cleared": cleared}


# ---- step 4-5: plan -> chunked unit extraction (deep-document capable) ------
# Bedrock Converse rejects any single document block over 4.5 MB
# (ValidationException "The maximum document size is 4.5 MB"). A chunk that
# breaches it fails on every retry, so its unit never completes and the whole
# case stays wedged in "extracting". Cap every chunk at 4.0 MB - comfortably
# under the limit once the PDF container/xref overhead a re-serialised chunk
# carries is accounted for.
_MAX_CONVERSE_DOC_BYTES = 4_000_000


@agent.job("extraction_watchdog")
async def extraction_watchdog(ctx, job):
    """Post-commit safety net. Fires ~15 minutes after a fan-out was scheduled.
    If the case still has ZERO extraction rows, the fan-out was lost (observed
    once under 3 concurrent fresh-case commits): clear the plan-guard claims for
    the case and run the finalize path again, which re-plans every attached
    file. Re-plans AT MOST once per case - the retry itself takes a guard row -
    and does nothing at all for the overwhelmingly common healthy case."""
    p = job.payload
    case_id, cif = p["caseId"], p["cif"]
    if _case_deleted(case_id):
        return {"caseId": case_id, "skipped": "case deleted"}
    rows = _exec("SELECT COUNT(*) FROM la_extractions WHERE case_id = %s",
                 (case_id,), fetch=True)
    if rows and rows[0][0] > 0:
        return {"caseId": case_id, "healthy": rows[0][0]}
    # One retry only: claim the retry marker atomically before touching guards.
    got = _exec("INSERT INTO la_plan_guard (case_id, created_at) VALUES (%s, %s) "
                "ON CONFLICT (case_id) DO NOTHING RETURNING case_id",
                (f"{case_id}#watchdog-retried",
                 datetime.now(timezone.utc).isoformat()), fetch=True)
    if not got:
        return {"caseId": case_id, "skipped": "already retried"}
    case = await ctx.memory.get(f"case:{cif}", scope="agent")
    if not case or case.get("caseId") != case_id or not case.get("received"):
        return {"caseId": case_id, "skipped": "no live case state"}
    _exec("DELETE FROM la_plan_guard WHERE (case_id LIKE %s OR case_id = %s) "
          "AND case_id != %s",
          (f"{case_id}#%", case_id, f"{case_id}#watchdog-retried"))
    result = await _finalize_case(ctx, cif, case)
    result["watchdog"] = "replanned"
    return result


@agent.job("plan_extraction")
async def plan_extraction(ctx, job):
    """Split oversized PDFs into page-range chunk files, then fan out ONE job
    group over every unit (small doc = one unit; long doc = many chunk units).
    Compose fires exactly once when every unit succeeds."""
    p = job.payload
    if _case_deleted(p.get("caseId")):
        return {"caseId": p.get("caseId"), "skipped": "case deleted"}

    units = []
    for doc_type in p["received"]:
        # `part` numbers the extraction slots of one docType and is what
        # case.save_extraction keys on ('vat_returns#part2'), so it has to stay
        # unique across every FILE of the type as well as every chunk of a file.
        # A per-file counter restarting at 0 would have each document overwrite
        # the last, which is the single-file bug moved one level down. partBase
        # (from _claim_plan_files) offsets a LATER plan for the same docType past
        # the parts an earlier plan already wrote.
        part = int((p.get("partBase") or {}).get(doc_type, 0))
        for file_id in _file_ids(p["received"], doc_type):
            raw = await ctx.files.as_document(file_id)
            file_name = raw.get("name") or f"{doc_type}"  # original upload filename,
                                                            # so citations can name the
                                                            # actual file (Tier 2)
            # Fault isolation per FILE: everything below - format sniffing,
            # chunking, the image-budget halving loop - is pure planning over one
            # file's bytes, and a single malformed file crashing it took the
            # whole pack's plan down with it (no group, no compose, case wedged
            # in "extracting"). Any error in planning one file degrades to a
            # single whole-file unit: extract_unit already knows how to report
            # an unreadable or oversized document, so nothing vanishes silently.
            try:
                part = await _plan_file_units(units, p, doc_type, file_id,
                                              file_name, raw, part, ctx)
            except Exception:
                units.append({"cif": p["cif"], "caseId": p["caseId"],
                              "docType": doc_type, "fileId": file_id,
                              "part": part, "pages": [1, 1],
                              "fileName": file_name, **_unit_party(p, file_id)})
                part += 1
    await ctx.jobs.schedule_group(
        [("extract_unit", u) for u in units],
        on_complete=("compose_report", {"cif": p["cif"], "caseId": p["caseId"]}))
    return {"units": len(units), "documents": len(p["received"]),
            "files": sum(len(_file_ids(p["received"], d)) for d in p["received"])}


async def _plan_file_units(ctx_units, p, doc_type, file_id, file_name, raw,
                           part, ctx):
    """Plan the extraction units for ONE file, appending to ctx_units and
    returning the next part number. Split out of plan_extraction so a failure
    planning one file can degrade to a whole-file unit instead of killing the
    plan for every other file in the pack."""
    from rya.documents import split_pdf
    units = ctx_units
    # Whose document this is - the reviewer's party tag from classify, carried
    # on every unit of the file so the model is TOLD the subject instead of
    # guessing it off the page. Chunk files get fresh fileIds, so resolve from
    # the ORIGINAL file id here, not per unit later.
    pkv = _unit_party(p, file_id)
    # Chunk by what the file IS. A macro workbook and a fax both arrive
    # labelled `pdf` from the extension fallback, and split_pdf on those
    # produces one chunk of bytes no PDF parser will take. A file docprep
    # cannot convert at all keeps its original shape and becomes a single
    # unit, so extract_unit reports it rather than it vanishing here.
    doc, _prep_imgs, _prep_note = _prepare_doc(raw)
    doc = doc or raw
    # A scanned document is chunked far finer than a digital one. Its pages
    # travel as images and one request takes a bounded number of them, so
    # the page count per unit - not the byte count - is what decides whether
    # every page reaches a model at all. The Glazier FY2024 statements are
    # 24 scanned pages in 1.1 MB: under the byte rule they are a single
    # unit, and all but the first few pages would go unread.
    # page_count_imaged only reads image dictionaries, so asking here costs
    # nothing; decoding the pages happens once, in the unit that sends them.
    scanned = doc["format"] == "pdf" and _page_count_imaged(doc["bytes"])
    # A workbook is chunked by TAB, and by ROWS within a tab too big for
    # one request. The prior LA is 12 tabs and 2.7 MB of worksheet XML: as
    # one document it was rejected outright on length, and the tabs it
    # holds - "LA Renewal", "Structure and security", "BA Letter
    # Conventional", "Portfolio Call report" - are the sections a renewal
    # is written from. Units carry tab names rather than chunk files,
    # because cutting a workbook again in the unit that sends it is cheap
    # and stores nothing.
    atts = _msg_prior_la_attachments(raw["bytes"]) \
        if doc_type == "la_prior" and str(file_name or "").lower().endswith(".msg") and raw.get("bytes") else []
    if atts:
        units.append({"cif": p["cif"], "caseId": p["caseId"], "docType": doc_type,
                      "fileId": file_id, "part": part, "pages": [1, 1],
                      "fileName": file_name, **pkv})
        part += 1
        for fn, blob in atts:
            adoc = _prepare_doc({"name": fn, "format": "xlsx", "bytes": blob})[0]
            # A one-tab structure sheet small enough to read whole has no tab plan.
            for u in (_workbook_plan(adoc, UNIT_SHEET_TOKENS) if adoc else None) or [{"sheets": None, "rows": None}]:
                units.append({"cif": p["cif"], "caseId": p["caseId"],
                              "docType": doc_type, "fileId": file_id, "part": part,
                              "pages": [1, 1], "sheets": u["sheets"],
                              "rows": list(u["rows"]) if u["rows"] else None,
                              "fileName": f"{file_name} / {fn}", "attachment": fn, **pkv})
                part += 1
        return part
    wb_units = _workbook_plan(doc, UNIT_SHEET_TOKENS)
    if wb_units:
        for u in wb_units:
            units.append({"cif": p["cif"], "caseId": p["caseId"],
                          "docType": doc_type, "fileId": file_id, "part": part,
                          "pages": [1, 1], "sheets": u["sheets"],
                          "rows": list(u["rows"]) if u["rows"] else None,
                          "fileName": file_name, **pkv})
            part += 1
        return part
    if doc["format"] != "pdf":
        chunks = [{"bytes": doc["bytes"], "pages": (1, 1), "part": 0}]
    elif scanned:
        # The page count comes from split_pdf itself rather than a second
        # PDF parser: called with both caps lifted it returns one chunk
        # whose range is the whole document, and it already handles the
        # malformed-PDF case by saying (1, 1).
        n_pages = split_pdf(doc["bytes"], max_bytes=10 ** 9,
                            max_pages=10 ** 9)[0]["pages"][1]
        # A byte ceiling rides ALONGSIDE the page cap here. Sizing a
        # scanned chunk by pages alone let a heavy scan (dense image pages)
        # produce a chunk over Bedrock's hard 4.5 MB Converse document
        # limit, which then fails on EVERY retry - the unit never
        # completes, so the case is wedged in "extracting" forever and
        # never composes. split_pdf splits when EITHER cap is hit, so the
        # pages still all reach a model, just in smaller units.
        chunks = split_pdf(doc["bytes"], max_bytes=_MAX_CONVERSE_DOC_BYTES,
                           max_pages=_pdfscan().pages_per_unit(
                               doc["bytes"], n_pages))
        # pages_per_unit sizes chunks off the document AVERAGE, and scan
        # density is not uniform: an audit report page dense with table
        # masks carries several times the images of its signature page,
        # so an average-sized chunk can still overflow the 18-image cap
        # and silently drop its tail pages ("past the N-image limit of
        # one request were NOT read" - the Ali Baba audited financials
        # lost 2-6 pages per chunk exactly this way). Measure each
        # chunk's real image load and halve any that would overflow
        # until every chunk fits or is a single page.
        ps = _pdfscan()
        sized = []
        queue = list(chunks)
        # A hard budget on the halving loop. split_pdf can return halves
        # whose page span does NOT shrink (its malformed-PDF fallback and
        # its byte-cap splits both can echo the input range), and a
        # non-shrinking half requeued forever is an infinite loop - the
        # Al Danah audit PDF and a Sharjah tenancy contract both did
        # exactly this, pinning plan_extraction for hours and OOM-killing
        # 24 GB workers. Any half that fails to shrink is accepted as-is;
        # the budget is a second fence for shapes not yet seen.
        budget = max(50, 8 * len(chunks) + 4 * n_pages)
        while queue:
            budget -= 1
            if budget < 0:
                sized.extend(queue)
                break
            c = queue.pop(0)
            pg0, pg1 = c["pages"]
            try:
                n_imgs, img_bytes = ps.image_stats(c["bytes"])
            except Exception:
                n_imgs, img_bytes = 0, 0
            if pg1 <= pg0 or (n_imgs <= ps.IMAGE_CAP
                              and img_bytes <= ps.MAX_BYTES):
                sized.append(c)
                continue
            halves = split_pdf(c["bytes"], max_bytes=_MAX_CONVERSE_DOC_BYTES,
                               max_pages=max(1, (pg1 - pg0 + 1) // 2))
            if len(halves) == 1:   # could not split further
                sized.append(c)
                continue
            span = pg1 - pg0 + 1
            if any((h["pages"][1] - h["pages"][0] + 1) >= span for h in halves):
                sized.append(c)    # halving did not shrink: stop here
                continue
            for h in halves:       # re-base onto the original document
                h["pages"] = (pg0 + h["pages"][0] - 1,
                              pg0 + h["pages"][1] - 1)
            queue.extend(halves)
        sized.sort(key=lambda x: x["pages"][0])
        chunks = sized
    else:
        # Same hard ceiling on digital PDFs: the default cap let a large
        # financials chunk exceed 4.5 MB and fail deterministically.
        chunks = split_pdf(doc["bytes"], max_bytes=_MAX_CONVERSE_DOC_BYTES)
    if len(chunks) == 1:
        units.append({"cif": p["cif"], "caseId": p["caseId"], "docType": doc_type,
                      "fileId": file_id, "part": part,
                      "pages": list(chunks[0]["pages"]), "fileName": file_name,
                      **pkv})
        part += 1
        return part
    for c in chunks:
        meta = await ctx.files.save(
            f"{doc_type}.p{c['pages'][0]}-{c['pages'][1]}.pdf", c["bytes"],
            content_type="application/pdf",
            tags={"cif": p["cif"], "docType": doc_type, "chunk": str(part)})
        units.append({"cif": p["cif"], "caseId": p["caseId"], "docType": doc_type,
                      "fileId": meta["id"], "part": part,
                      "pages": list(c["pages"]), "fileName": file_name, **pkv})
        part += 1
    return part


def _unit_party(p, file_id):
    """The party tag a reviewer put on this FILE at classify time, as extraction
    unit fields. Empty dict when untagged, so old payload shapes are unchanged."""
    pm = (p.get("fileParty") or {}).get(str(file_id)) or {}
    out = {}
    if pm.get("party"):
        out["party"] = pm["party"]
    if pm.get("subject"):
        out["subject"] = pm["subject"]
    return out


async def _split_unit_payloads(ctx, p):
    """Two half-payloads of an extraction unit, or None when the unit cannot be
    split any further. Used as a last-resort salvage when the model's JSON
    breaks on a chunk too dense for one answer (Perfios/BSA workbooks, dense
    statement chunks): each half gets its own full output budget. Workbook
    units split by their rows range or tab list - _workbook_unit slices from
    the payload, so halving the payload halves the content. PDF units point at
    a pre-cut chunk FILE, so the bytes themselves are re-split and saved as two
    new chunk files. The second half's part number is offset by 500000 - parts
    are numbered fileIdx*1000+chunk, far below that, so keys cannot collide."""
    h1, h2 = dict(p), dict(p)
    h2["part"] = p["part"] + 500000
    rows = p.get("rows")
    sheets = p.get("sheets")
    if rows and rows[1] - rows[0] >= 2:
        mid = (rows[0] + rows[1]) // 2
        h1["rows"] = [rows[0], mid]
        h2["rows"] = [mid + 1, rows[1]]
        return [h1, h2]
    if sheets and len(sheets) >= 2:
        cut = (len(sheets) + 1) // 2
        h1["sheets"] = list(sheets[:cut])
        h2["sheets"] = list(sheets[cut:])
        return [h1, h2]
    if sheets or rows:
        return None            # single tab, few rows - nothing left to halve
    a, b = p["pages"][0], p["pages"][1]
    if b - a < 1:
        return None
    from rya.documents import split_pdf
    raw = await ctx.files.as_document(p["fileId"])
    if not str(raw.get("name") or p.get("fileName") or "").lower().endswith(".pdf") \
       and raw.get("format") not in (None, "pdf"):
        return None
    span = b - a + 1
    halves = split_pdf(raw["bytes"], max_bytes=_MAX_CONVERSE_DOC_BYTES,
                       max_pages=max(1, span // 2))
    if len(halves) < 2:
        return None
    if any((h["pages"][1] - h["pages"][0] + 1) >= span for h in halves):
        return None            # malformed-PDF fallback echoed the full range
    out = []
    for i, c in enumerate(halves):
        # Part numbering: the first piece keeps the failed unit's part; each
        # further piece is offset by i*500000. Real parts are fileIdx*1000+chunk
        # (far under 500000), so no two pieces of any two units can collide.
        hp = dict(p)
        hp["part"] = p["part"] + 500000 * i
        pg = (a + c["pages"][0] - 1, a + c["pages"][1] - 1)
        meta = await ctx.files.save(
            f"{p['docType']}.p{pg[0]}-{pg[1]}.pdf", c["bytes"],
            content_type="application/pdf",
            tags={"cif": p.get("cif", ""), "docType": p["docType"],
                  "chunk": str(hp["part"])})
        hp["fileId"] = meta["id"]
        hp["pages"] = list(pg)
        out.append(hp)
    return out


@agent.job("extract_unit")
async def extract_unit(ctx, job):
    """Crash-proof shell around the real extraction. A unit that dead-letters
    marks its whole job group failed PERMANENTLY, so compose never fires and
    the case sits in "extracting" forever - ten units did exactly this in one
    tester batch (deterministic model JSON errors on specific chunks) and both
    cases had to be unwedged by hand. The rule here: a unit may retry a
    TRANSIENT fault (throttle, timeout, connection drop) through the runtime's
    backoff, but it must NEVER fail terminally - a chunk the model cannot read
    is a fact about the chunk, recorded on the case like any other unreadable
    document, and the group completes so the other 300 units' work composes."""
    p = job.payload
    if _case_deleted(p.get("caseId")):
        return {"caseId": p.get("caseId"), "skipped": "case deleted"}
    try:
        return await _extract_unit_impl(ctx, job)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        # Every failure gets the runtime's retry/backoff while a retry
        # remains - not only the transient shapes. A deterministic-looking
        # error often is not (a model that mangled JSON once emits it clean on
        # the next sample; 2 of 10 dead-lettered units in the tester batch
        # recovered on a plain retry), and the cost of two spare attempts is
        # minutes, while a stubbed unit is a figure silently missing from the
        # LA. attempts in the job row counts FAILED attempts so far
        # (incremented after each failure); maxAttempts defaults to 3, so a
        # stored count of 2 means this execution is the last chance and
        # raising would dead-letter the unit and wedge the group.
        tries = 0
        try:
            rows = _exec("SELECT COALESCE(data->>'attempts','0') FROM rya_jobs "
                         "WHERE id = %s", (job.id,), fetch=True)
            tries = int(rows[0][0]) if rows else 0
        except Exception:
            pass
        # A reply cut off at max_tokens is the chunk being too dense, the same on
        # every retry (Orbit IT BO checks, UAT 13 and 16 Nov: three 32k-token
        # attempts, then a stub). Go straight to splitting it.
        truncated = bool(re.search(r"E_LLM_TRUNCATED|hit max_tokens", msg))
        if tries < 2 and not truncated:
            raise
        pages = f"p{p['pages'][0]}-{p['pages'][1]}"
        # Last attempt failed. The dominant deterministic failure is the model
        # mangling JSON on a chunk too DENSE for one answer (Perfios/BSA
        # workbook chunks imply thousands of output rows) - the same chunk
        # fails identically on every plain retry. Before stubbing, try the one
        # thing that changes the problem: split the unit in half and read each
        # half with its own full output budget. Halves run inline (no new jobs,
        # so the job group and compose hook are untouched); each successful
        # half saves its own part and only a half that fails again is stubbed.
        if truncated or re.search(r"JSONDecodeError|Expecting (value|property name|',' delimiter)"
                                  r"|Unterminated string", msg):
            halves = None
            try:
                halves = await _split_unit_payloads(ctx, p)
            except Exception:
                pass
            salvaged = 0
            queue = [(hp, 1) for hp in (halves or [])]
            while queue:
                hp, depth = queue.pop(0)
                try:
                    await _extract_unit_impl(
                        ctx, types.SimpleNamespace(payload=hp))
                    salvaged += 1
                except Exception as he:
                    # Still too dense: halve this half again, a few levels deep.
                    if depth < 3 and re.search(r"E_LLM_TRUNCATED|hit max_tokens", str(he)):
                        try:
                            sub = await _split_unit_payloads(ctx, hp)
                        except Exception:
                            sub = None
                        if sub:
                            # Keep part numbers unique across levels.
                            for j, s in enumerate(sub):
                                s["part"] = hp["part"] + 500000 * (2 ** depth) * j
                            queue.extend((s, depth + 1) for s in sub)
                            continue
                    hpages = (("sheet " + ", ".join(hp["sheets"]))
                              if hp.get("sheets") else
                              f"p{hp['pages'][0]}-{hp['pages'][1]}")
                    if hp.get("rows"):
                        hpages += " rows %d-%d" % (hp["rows"][0], hp["rows"][1])
                    try:
                        await ctx.tools.call(
                            "case.save_extraction",
                            {"caseId": p["caseId"],
                             "docType": f"{p['docType']}#part{hp['part']}",
                             "data": {"_pages": hpages,
                                      "_file": p.get("fileName"),
                                      "_fileId": p.get("fileId"),
                                      "_page0": hp["pages"][0],
                                      "_scan_note":
                                          "extraction failed on this chunk and was "
                                          "not retried further: "
                                          + f"{type(he).__name__}: {he}"[:400]
                                          + ". Re-run extraction for this file "
                                          "to try again."}})
                    except Exception:
                        pass
            if halves and salvaged:
                return {"docType": p["docType"], "part": p["part"],
                        "pages": pages, "split": len(halves),
                        "salvaged": salvaged}
        note = ("extraction failed on this chunk and was not retried further: "
                + msg[:500] + ". The rest of the document's chunks are "
                "unaffected; re-upload or re-run extraction for this file to "
                "try again.")
        try:
            await ctx.tools.call("case.save_extraction",
                                 {"caseId": p["caseId"],
                                  "docType": f"{p['docType']}#part{p['part']}",
                                  "data": {"_pages": pages, "_file": p.get("fileName"),
                                           "_fileId": p.get("fileId"),
                                           "_page0": p["pages"][0],
                                           "_scan_note": note}})
        except Exception:
            pass  # the stub is best-effort; completing the unit is the point
        return {"docType": p["docType"], "part": p["part"], "pages": pages,
                "extracted": 0, "failed": msg[:500]}



# ---- Last year's LA, read exactly from its workbook ------------------------------
# A renewal pack carries last year's LA as a workbook attached to last year's
# approval email (bank, 23 Oct). It is the bank's own template, so it is read
# deterministically - by the template's LABELS, not by fixed cell addresses,
# because the template moves between versions (May'2025 "AU Checklist" sheet,
# Feb/Jun 2026 "LA" sheet). No model is asked; every figure is the cell's own
# cached value and is cited to its sheet and cell.
_PRIOR_LA_SHEETS = ("LA", "AU Checklist", "LAF", "LA Summary")


def _pla_txt(v):
    return re.sub(r"\s+", " ", str(v)).strip() if v is not None else ""


def _pla_num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    m = re.fullmatch(r"\(?-?\d+(\.\d+)?\)?%?", s)
    if not m:
        return None
    n = float(re.sub(r"[()%]", "", s))
    return n / 100 if s.endswith("%") else n


def _pla_date(v):
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    return _pla_txt(v) or None


def read_prior_la_workbook(blob):
    """Last year's LA from its workbook bytes, or None when the workbook is not an
    LA. Returns the la_prior extraction shape plus `shareholders`,
    `group_exposure`, `financial_projections` and an `_evidence` locator per field."""
    # _xl_open, not openpyxl directly: the runtime image has no openpyxl, so this
    # reader returned None on every live workbook and the model read them instead.
    wb = _xl_open(blob)
    if wb is None:
        return None
    ws = None
    for name in _PRIOR_LA_SHEETS:
        if name in wb.sheetnames:
            cand = wb[name]
            head = " ".join(_pla_txt(c.value) for row in cand.iter_rows(min_row=1, max_row=8, max_col=14)
                            for c in row if c.value is not None)
            if re.search(r"\bLA\s*Ref|COVER SUMMARY|LA Summary", head, re.I):
                ws = cand
                break
    if ws is None:
        return None
    grid = {}
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 420), max_col=24):
        for c in row:
            if c.value is not None and _pla_txt(c.value) != "":
                grid[(c.row, c.column)] = c.value
    sheet = ws.title

    def addr(r, c):
        return f"{sheet}!{_xl_col_letter(c)}{r}"

    def find(pat, r0=1, r1=10 ** 6):
        rx = re.compile(pat, re.I)
        for (r, c) in sorted(grid):
            if r0 <= r <= r1 and isinstance(grid[(r, c)], str) and rx.search(_pla_txt(grid[(r, c)])):
                return r, c
        return None

    def right(rc, skip_labels=True):
        if not rc:
            return None, None
        r, c = rc
        for cc in range(c + 1, c + 9):
            v = grid.get((r, cc))
            if v is None or _pla_txt(v) in ("", "Select"):
                continue
            if skip_labels and isinstance(v, str) and re.search(r"[A-Za-z]{3,}.*[:?]?$", v) \
                    and re.match(r"^(Date|Request|Product|Constitution|Emirate|Group|Credit|Next|Name|Previous|Security|Effective|CP|Expat|Overseas)\b", _pla_txt(v), re.I):
                return None, None
            return v, addr(r, cc)
        return None, None

    def below(rc):
        if not rc:
            return None, None
        r, c = rc
        for rr in (r + 1, r + 2):
            v = grid.get((rr, c))
            if v is not None and _pla_txt(v) not in ("", "Select"):
                return v, addr(rr, c)
        return None, None

    out, ev = {}, {}
    # 2026 layout: a row of labels with the values directly beneath ("LA Ref No."
    # over "ER/SME/2026/756"). 2025 layout: label then value to its right.
    lay26 = bool(find(r"^LA\s*Ref\s*No"))

    def val(pat, r0=1, r1=10 ** 6):
        rc = find(pat, r0, r1)
        if not rc:
            return None, None
        return below(rc) if lay26 else right(rc)

    def put(key, v, where):
        if v is None or _pla_txt(v) in ("", "NA", "N/A", "-") and key not in ("group_name", "group_code"):
            return
        out[key] = v
        ev[key] = where

    v, w = val(r"^LA\s*Ref\b"); put("la_reference_no", _pla_txt(v) if v is not None else None, w)
    v, w = val(r"^Date$", 1, 6); put("la_date", _pla_date(v), w)
    v, w = val(r"^Request\s*Type", 1, 6); put("request_type", _pla_txt(v) if v is not None else None, w)
    v, w = val(r"^Previous\s*year\s*LA\s*Ref|^PY\s*LA\s*Reference"); put("previous_la_reference_no", _pla_txt(v) if v is not None else None, w)
    v, w = val(r"^Date of last approval"); put("last_approval_date", _pla_date(v), w)
    v, w = val(r"^Credit\s*Grade"); put("credit_grade", _pla_txt(v) if v is not None else None, w)
    v, w = val(r"^Group\s*Name"); put("group_name", _pla_txt(v) if v is not None else None, w)
    v, w = val(r"^Group\s*Code"); put("group_code", _pla_txt(v) if v is not None else None, w)
    if not lay26:
        v, w = val(r"^Next\s*Review\s*Date"); put("current_expiry_date", _pla_date(v), w)
    ind = find(r"^Industry$")
    if ind:
        for key, pat in (("industry", r"^Industry$"), ("sector", r"^Sector$"),
                         ("activity", r"^Activity$"), ("activity_in_detail", r"^Activity in Detail")):
            rc = find(pat, ind[0], ind[0])
            v, w = below(rc)
            put(key, _pla_txt(v) if v is not None else None, w)

    # Facility position. May'2025 layout: a "Value of Security" block with Existing
    # and Proposed Facility rows under Tangible / Intangible / Total / ROI. Jun'2026
    # layout: a header row (Approved Limit ... Proposed Limit, Proposed Security,
    # Proposed Clean Exp, Proposed Limit Expiry) with the values beneath. What last
    # year's LA PROPOSED is what was approved (bank, 23 Oct), so the Proposed figures
    # become this year's approved ones.
    vos = None if lay26 else find(r"value of security")
    if vos:
        cols = {}
        for key, pat in (("tangible", r"^Tangible"), ("intangible", r"^Intangible"),
                         ("total", r"^Total$"), ("roi", r"^ROI")):
            rc = find(pat, vos[0], vos[0])
            if rc:
                cols[key] = rc[1]
        for rowkey, pat in (("existing", r"^Existing Facility"), ("proposed", r"^Proposed Facility")):
            rc = find(pat, vos[0], vos[0] + 4)
            if not rc:
                continue
            for k, c in cols.items():
                val = grid.get((rc[0], c))
                if val is None:
                    continue
                if k == "roi":
                    n = _pla_num(val)
                    put(f"{rowkey}_pricing", (f"{n * 100:.2f}%" if n is not None and n < 1 else _pla_txt(val)), addr(rc[0], c))
                else:
                    put(f"{rowkey}_{k}_aed", _pla_num(val), addr(rc[0], c))
        if "proposed_tangible_aed" in out:
            out["approved_security_aed"] = out["proposed_tangible_aed"]; ev["approved_security_aed"] = ev["proposed_tangible_aed"]
        if "proposed_intangible_aed" in out:
            out["approved_clean_exposure_aed"] = out["proposed_intangible_aed"]; ev["approved_clean_exposure_aed"] = ev["proposed_intangible_aed"]
        if "proposed_total_aed" in out:
            out["approved_total_aed"] = out["proposed_total_aed"]; ev["approved_total_aed"] = ev["proposed_total_aed"]
        if "proposed_pricing" in out:
            out["pricing_current"] = out["proposed_pricing"]; ev["pricing_current"] = ev["proposed_pricing"]
    else:
        # The 2026 cover summary repeats "Proposed Limit" near the top; the figures
        # that count are the FACILITY SNAPSHOT row's.
        fs = find(r"^FACILITY SNAPSHOT")
        fr0, fr1 = (fs[0], fs[0] + 3) if fs else (1, 10 ** 6)
        def below_in(pat):
            return below(find(pat, fr0, fr1))
        for key, pat in (("approved_total_aed", r"^Proposed Limit$"), ("approved_security_aed", r"^Proposed Security$"),
                         ("approved_clean_exposure_aed", r"^Proposed Clean"), ("current_expiry_date", r"^Proposed\s*Limit\s*Expiry"),
                         ("pricing_current", r"^Pricing Proposed")):
            v, w = below_in(pat)
            if v is not None:
                put(key, _pla_date(v) if key == "current_expiry_date" else (_pla_txt(v) if key == "pricing_current" else _pla_num(v)), w)

    # Financial highlights: the Sales row in AED '000 and the NP margin row, under a
    # header row of FY / YTD / Projected columns. Actual years feed the ladder;
    # YTD and projections are kept apart so a "Projected FYE 2025" figure can never
    # stand in for the FY 2025 actual.
    # The Sales ROW label ("Sales*" / "Sales* (AED'000)"), not a comment cell that
    # happens to open with the word ("Sales for the customer has reduced...").
    sales = find(r"^Sales\*?\s*(\(AED|$)")
    # Both branches below collect projections here; it was bound only inside them,
    # so a workbook with neither a Sales row nor a FINANCIAL HIGHLIGHTS block
    # raised UnboundLocalError and lost every other field read above.
    proj = []
    if sales:
        hdr_row = None
        for rr in range(sales[0] - 1, max(1, sales[0] - 4), -1):
            if any(isinstance(grid.get((rr, cc)), str) and re.search(r"FY|YTD|Projected", grid[(rr, cc)], re.I)
                   for cc in range(sales[1] + 1, sales[1] + 8)):
                hdr_row = rr
                break
        npm = find(r"^NP\s*Margin", sales[0], sales[0] + 3)
        k1000 = 1000 if re.search(r"000", _pla_txt(grid.get(sales))) or re.search(r"000", " ".join(_pla_txt(v) for (r, c), v in grid.items() if r == (hdr_row or 0))) else 1
        fh, proj = [], []
        if hdr_row:
            for cc in range(sales[1] + 1, sales[1] + 8):
                label = _pla_txt(grid.get((hdr_row, cc)))
                if not label or not re.search(r"20\d{2}|FY", label):
                    continue
                s_val = _pla_num(grid.get((sales[0], cc)))
                m_val = _pla_num(grid.get((npm[0], cc))) if npm else None
                if s_val is None and m_val is None:
                    continue
                rec = {"period": label,
                       "revenues_aed": s_val * k1000 if s_val is not None else None,
                       "net_profit_margin_pct": round(m_val * 100, 4) if m_val is not None and abs(m_val) < 1.5 else m_val,
                       "_cell": addr(sales[0], cc)}
                (proj if re.search(r"YTD|Projected", label, re.I) else fh).append(rec)
        if fh:
            out["financial_highlights"] = fh; ev["financial_highlights"] = fh[0]["_cell"]
    if "financial_highlights" not in out:
        hd = find(r"^FINANCIAL HIGHLIGHTS")
        per = find(r"^Period$", hd[0], hd[0] + 3) if hd else None
        if per:
            sc = find(r"^Sales", per[0], per[0]); mc = find(r"^NP\s*Margin\s*%?\s*\(before", per[0], per[0]) or find(r"^NP\s*Margin", per[0], per[0])
            k1000 = 1000 if re.search(r"000", _pla_txt(grid.get(hd))) else 1
            fh, proj = [], []
            for rr in range(per[0] + 1, per[0] + 8):
                label = _pla_txt(grid.get((rr, per[1])))
                if not label or not re.search(r"FY|YTD|Projected|20\d{2}", label, re.I):
                    continue
                s_val = _pla_num(grid.get((rr, sc[1]))) if sc else None
                m_val = _pla_num(grid.get((rr, mc[1]))) if mc else None
                if s_val is None and m_val is None:
                    continue
                rec = {"period": label, "revenues_aed": s_val * k1000 if s_val is not None else None,
                       "net_profit_margin_pct": round(m_val * 100, 4) if m_val is not None and abs(m_val) < 1.5 else m_val,
                       "_cell": addr(rr, sc[1] if sc else per[1])}
                (proj if re.search(r"YTD|Projected", label, re.I) else fh).append(rec)
            if fh:
                out["financial_highlights"] = fh; ev["financial_highlights"] = fh[0]["_cell"]
    if proj:
        out["financial_projections"] = proj; ev["financial_projections"] = proj[0]["_cell"]

    def block(head_pat, cols, stop_pat, max_rows=14):
        h = find(head_pat)
        if not h:
            return [], None
        hdr = h[0] + 1
        colmap = {}
        for key, pat in cols:
            rc = find(pat, hdr, hdr + 1)
            if rc:
                colmap[key] = rc[1]
        if "name" not in colmap:
            return [], None
        rows, blank = [], 0
        for rr in range(hdr + 1, hdr + 1 + max_rows):
            nm = _pla_txt(grid.get((rr, colmap["name"])))
            if re.search(stop_pat, nm, re.I) or any(isinstance(grid.get((rr, cc)), str) and re.search(stop_pat, grid[(rr, cc)], re.I) for cc in range(1, 6)):
                break
            if not nm or nm in ("NA", "N/A"):
                blank += 1
                if blank >= 4:
                    break
                continue
            blank = 0
            rec = {k: grid.get((rr, c)) for k, c in colmap.items()}
            rec = {k: (_pla_num(v) if k.endswith("_pct") and _pla_num(v) is not None else _pla_txt(v)) for k, v in rec.items() if v is not None}
            rec["_cell"] = addr(rr, colmap["name"])
            rows.append(rec)
        return rows, addr(h[0], h[1])

    sh, w = block(r"^Shareholding Details|^OWNERSHIP STRUCTURE", (("name", r"^Name$"), ("relationship", r"^Relationship"),
                                             ("nationality", r"^Nationality"), ("shareholding_pct", r"% of\s*Shareholding"),
                                             ("signatory", r"^Signatory")), r"^Related party details|^Key\s*man|^KEYMAN|^RELATED PART", max_rows=16)
    # Entity sub-headings inside the ownership block ("M/s. <company>") carry no
    # shareholding: only rows with a % or a relationship are holders.
    sh = [r_ for r_ in sh if r_.get("shareholding_pct") not in (None, "") or r_.get("relationship")]
    for r_ in sh:
        if isinstance(r_.get("shareholding_pct"), float) and r_["shareholding_pct"] <= 1:
            r_["shareholding_pct"] = round(r_["shareholding_pct"] * 100, 2)
    if sh:
        out["shareholders"] = sh; ev["shareholders"] = w
    rp, w = block(r"^Related party details", (("name", r"^Name$|^Company Name"), ("activity", r"^Nature of activity|^Activity"),
                                              ("shareholders", r"Names of shareholder"), ("shareholding_pct", r"% of\s*shareholding")),
                  r"value of security|UDC to be obtained|^Details of Turnover", max_rows=16)
    if rp:
        out["related_party_details"] = rp; ev["related_party_details"] = w

    ge = find(r"GROUP EXPOSURE DETAILS")
    if ge:
        part = find(r"^Particulars$|^Facility\s*/\s*Product", ge[0], ge[0] + 3)
        if part:
            hdr = part[0]
            clean_cols = [c for c in range(part[1] + 1, part[1] + 14) if re.match(r"^Clean(\s*\(AED\))?$", _pla_txt(grid.get((hdr, c))), re.I)]
            rows = []
            for rr in range(hdr + 1, hdr + 14):
                nm = _pla_txt(grid.get((rr, part[1])))
                if not nm:
                    continue
                if re.match(r"^Total", nm, re.I):
                    break
                rec = {"product": nm, "_cell": addr(rr, part[1])}
                for i, who in enumerate(("borrower", "related", "group")):
                    if i < len(clean_cols):
                        c0 = clean_cols[i]
                        rec[f"{who}_clean"] = _pla_num(grid.get((rr, c0)))
                        rec[f"{who}_security"] = _pla_num(grid.get((rr, c0 + 1)))
                        rec[f"{who}_total"] = _pla_num(grid.get((rr, c0 + 2)))
                rows.append(rec)
            if rows:
                out["group_exposure"] = rows; ev["group_exposure"] = addr(ge[0], ge[1])

    # Per-party Profile and Industry rows (UAT 27 Oct, Nuwan 3g/3h): the co-borrower's
    # relation dates, activity and LOB carry over from ITS row of last year's LA, not
    # the borrower's. Rows are read under the "Customer Name" header of each block, by
    # the header labels; the Industry block's rows mirror the Profile rows by the
    # template's own formula (A66 = A59, ...), so the two are joined by position.
    def party_block(need, cols, max_rows=5):
        for (r, c) in sorted(grid):
            if c > 3 or not re.match(r"^Customer\s*Name", _pla_txt(grid[(r, c)]), re.I) or not find(need, r, r):
                continue
            colmap = {"name": c}
            for key, pat in cols:
                rc = find(pat, r, r)
                if rc:
                    colmap[key] = rc[1]
            rows = []
            for rr in range(r + 1, r + 1 + max_rows):
                nm = _pla_txt(grid.get((rr, c)))
                if not nm or nm in ("NA", "N/A", "0"):
                    continue
                rec = {}
                for k, cc in colmap.items():
                    v = grid.get((rr, cc))
                    if v is None or _pla_txt(v) in ("", "Select"):
                        continue
                    rec[k] = _pla_date(v) if k.endswith("_since") else _pla_txt(v)
                rec["_cell"] = addr(rr, c)
                rows.append(rec)
            return rows
        return []

    prof = party_block(r"^Banking\s*Relation", (("cif", r"^CIF"), ("constitution", r"^Constitution"),
                                                 ("banking_relation_since", r"^Banking\s*Relation"),
                                                 ("borrowing_relation_since", r"^Borrowing"),
                                                 ("role", r"^Borrower\s*/")))
    inds = party_block(r"^Effective\s*LOB|^Activity\s*in\s*Detail", (("industry", r"^Industry$"), ("sector", r"^Sector$"),
                                                                       ("activity_in_detail", r"^Activity\s*in\s*Detail"),
                                                                       ("effective_lob_since", r"^Effective\s*LOB")))
    if prof:
        for i, rec in enumerate(inds[:len(prof)]):
            for k, v in rec.items():
                if k not in ("name", "_cell") and k not in prof[i]:
                    prof[i][k] = v
        out["party_profiles"] = prof; ev["party_profiles"] = prof[0]["_cell"]

    # The Total row of each Banking Conduct block (CTO, Avg Balance): shown as "PY
    # figures" under this year's tables (UAT 29 Oct, Brightway 5). The blocks are
    # headed "[AED in '000]", scaled to dirhams like the Sales row. A block left
    # empty still sums to 0 - that is no figure, so a zero total is not carried.
    for months, pat in ((12, r"^BANKING CONDUCT\s*12\s*Months"), (6, r"^BANKING CONDUCT\s*0?6\s*Months")):
        h = find(pat)
        tot = find(r"^Total$", h[0] + 2, h[0] + 20) if h else None
        if not tot:
            continue
        k1000 = 1000 if re.search(r"000", _pla_txt(grid.get(h))) else 1
        for key, cpat in (("cto", r"^CTO$"), ("avg_balance", r"^Avg\.?\s*Balance$")):
            col = find(cpat, h[0] + 1, h[0] + 2)
            n = _pla_num(grid.get((tot[0], col[1]))) if col else None
            if n:
                put(f"conduct_{months}m_{key}_aed", n * k1000, addr(tot[0], col[1]))

    if not (out.get("la_reference_no") or out.get("approved_total_aed") or out.get("financial_highlights")):
        return None
    out["_evidence"] = ev
    out["_source_kind"] = "workbook"
    out["_sheet"] = sheet
    return out


def _prior_la_from_file(raw_bytes, file_name):
    """(attachment display name, extraction) for last year's LA found in this file:
    the workbook itself, or an LA workbook attached to an approval email. None
    when there is none."""
    name = str(file_name or "").lower()
    dp = _sibling("docprep")
    cands = []
    if name.endswith((".xlsx", ".xlsm")):
        cands.append((file_name, raw_bytes))
    elif name.endswith(".msg"):
        try:
            for fn, blob in dp.msg_attachments(raw_bytes, max_files=60):
                if str(fn or "").lower().endswith((".xlsx", ".xlsm")):
                    cands.append((fn, blob))
        except Exception:
            cands = []
    # The LA itself before any structure sheet or schedule in the same email.
    cands.sort(key=lambda x: 0 if re.search(r"\bLAF?\b|limit\s*application", str(x[0]), re.I) else 1)
    for fn, blob in cands:
        got = read_prior_la_workbook(blob)
        if got and not _is_current_cycle_la(got):
            return fn, got
    return None


def _msg_prior_la_attachments(raw_bytes):
    """[(attachment name, bytes)] of last year's LA and structure-sheet workbooks
    attached to an approval email. The email's own unit reads them whole, with the
    body and the other attachments, and that is too much for one read: the approved
    structure sheet, where the covenants are, went unread (UAT 7 Nov, Lily: one
    covenant of three). They are then read tab by tab as well, as each is when
    uploaded on its own."""
    out = []
    try:
        for fn, blob in _sibling("docprep").msg_attachments(raw_bytes, max_files=60):
            low = str(fn or "").lower()
            if not low.endswith((".xlsx", ".xlsm")):
                continue
            try:
                got = read_prior_la_workbook(blob)
            except Exception:
                got = None
            if got and _is_current_cycle_la(got):
                continue
            if got or re.search(r"\bLAF?\b|limit\s*application|structure", str(fn), re.I):
                out.append((fn, blob))
    except Exception:
        return []
    return out



def read_portfolio_la(blob, cif):
    """The figures an older-format prior LA (the 'SME - PORTFOLIO MANAGED ACCOUNTS'
    sheet, no LA sheet) prints in fixed tables, read cell by cell for `cif`'s row:
    the snapshot row's Proposed and Approved columns, the sheet's own Ref No., the
    profile table's relation dates and the Other Bank Borrowings aggregate limits.
    None when the workbook has no such sheet or no row for `cif`.

    The model reads this sheet too, but not reliably: re-reading Brightway's PY LA
    (UAT 29 Oct) returned the Approved columns (600,000 / 31-May-25, the year before)
    for B25:D25 instead of the Proposed ones, the 'PY LA Reference No.' column as the
    LA's own reference, the Date of est. as the banking relation, and the 'Limit as
    per PY LA' columns as the other-bank limits. These overwrite those fields only;
    covenants, conduct and profiles stay the model's."""
    # _xl_open, not openpyxl directly: the runtime image has no openpyxl, and its
    # standard-library reader is what opens the workbook there.
    wb = _xl_open(blob)
    if wb is None or "Portfolio" not in wb.sheetnames:
        return None
    ws = wb["Portfolio"]
    grid = {}
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 300), max_col=26):
        for c in row:
            if c.value is not None and _pla_txt(c.value) != "":
                grid[(c.row, c.column)] = c.value
    if not any(re.search(r"PORTFOLIO", _pla_txt(v), re.I) for (r, _), v in grid.items() if r <= 3):
        return None
    cif = _pla_txt(cif)
    out, ev = {}, {}

    def addr(r, c):
        return f"Portfolio!{_xl_col_letter(c)}{r}"

    def put(k, v, r, c):
        if v is not None and v != "":
            out[k] = v
            ev[k] = addr(r, c)

    def header_cols(r):
        return {c: _pla_txt(v) for (rr, c), v in grid.items() if rr == r}

    def cif_row(r0, r1, col=None):
        for (r, c), v in sorted(grid.items()):
            if r0 <= r <= r1 and (col is None or c == col) and _pla_txt(v).split(".")[0] == cif:
                return r
        return None

    # Snapshot: the header row naming both Approved and Proposed columns.
    hdr = next((r for (r, c), v in sorted(grid.items())
                if re.match(r"^Total Proposed Limits", _pla_txt(v), re.I)), None)
    if hdr is None or not cif:
        return None
    cols = header_cols(hdr)
    def col(pat):
        return next((c for c, t in sorted(cols.items()) if re.match(pat, t, re.I)), None)
    cif_c = col(r"^CIF")
    row = cif_row(hdr + 1, hdr + 12, cif_c)
    if row is None:
        return None
    for key, pat, kind in (
            ("approved_total_aed", r"^Total Proposed Limits", "n"),
            ("approved_security_aed", r"^Proposed Cash Securities", "n"),
            ("approved_clean_exposure_aed", r"^Proposed Clean", "n"),
            ("current_expiry_date", r"^Proposed Limit Expiry", "d"),
            ("snapshot_approved_security_aed", r"^Cash Securities", "n"),
            ("snapshot_approved_clean_exposure_aed", r"^Approved Clean", "n"),
            ("snapshot_current_expiry_date", r"^Limit Expiry", "d")):
        c = col(pat)
        if c is not None and (row, c) in grid:
            v = grid[(row, c)]
            put(key, _pla_date(v) if kind == "d" else _pla_num(v), row, c)

    # The sheet's own reference: the cell right of "Ref No." in its title rows.
    for (r, c), v in sorted(grid.items()):
        if r <= 3 and re.match(r"^Ref\.?\s*No", _pla_txt(v), re.I):
            nxt = next(((cc, grid[(r, cc)]) for cc in range(c + 1, c + 4) if (r, cc) in grid), None)
            if nxt and re.search(r"/\d{4}/", _pla_txt(nxt[1])):
                put("la_reference_no", _pla_txt(nxt[1]), r, nxt[0])
            break

    # Profile table: the borrower's Banking / Borrowing Relation since.
    for (r, c), v in sorted(grid.items()):
        if re.match(r"^Banking Relation since", _pla_txt(v), re.I):
            pr = cif_row(r + 1, r + 8)
            if pr is not None:
                put("banking_relation_since", _pla_date(grid.get((pr, c))), pr, c)
                bc = next((cc for cc in range(c + 1, c + 3)
                           if re.match(r"^Borrowing Relation since", _pla_txt(grid.get((r, cc))), re.I)), None)
                if bc is not None:
                    put("borrowing_relation_since", _pla_date(grid.get((pr, bc))), pr, bc)
            break

    # Other Bank Borrowings: that LA's own Aggregate Limits / Clean per bank, in
    # AED '000 - not the "Limit as per PY LA" columns beside them (the year before).
    ob = next((r for (r, c), v in sorted(grid.items()) if re.match(r"^Other Bank Borrowings", _pla_txt(v), re.I)), None)
    if ob is not None:
        h = next((r for r in range(ob + 1, ob + 4)
                  if any(re.match(r"^Aggregate Limits", t, re.I) for t in header_cols(r).values())), None)
        if h is not None:
            hc = header_cols(h)
            bank_c = next((c for c, t in hc.items() if re.match(r"^Bank Name", t, re.I)), None)
            agg_c = next((c for c, t in hc.items() if re.match(r"^Aggregate Limits", t, re.I)), None)
            clean_c = next((c for c, t in sorted(hc.items()) if re.match(r"^Clean$", t, re.I)), None)
            banks = {}
            for r in range(h + 1, h + 30):
                name = _pla_txt(grid.get((r, bank_c)))
                if re.match(r"^Total$", name, re.I):
                    break
                tot = _pla_num(grid.get((r, agg_c)))
                if not name or tot is None:
                    continue
                b = banks.setdefault(name.lower(), {"bank_name": name, "total_aed": 0, "clean_aed": 0})
                b["total_aed"] += tot * 1000
                b["clean_aed"] += (_pla_num(grid.get((r, clean_c))) or 0) * 1000
            if banks:
                out["other_bank_facilities"] = list(banks.values())
                ev["other_bank_facilities"] = addr(h, agg_c)
    if not out:
        return None
    out["_evidence"] = ev
    return out


def _ap_month(v):
    """A month cell as 'YYYY-MM': a datetime, an Excel serial (a legacy .xls M-O-M
    prints its months as plain numbers), 'Sep-25', 'Sep 2025' or '2025-09-01'.
    None for anything else."""
    from datetime import datetime, timedelta
    if hasattr(v, "year") and hasattr(v, "month"):
        return f"{v.year:04d}-{v.month:02d}"
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 20000 < v < 80000:
        d = datetime(1899, 12, 30) + timedelta(days=float(v))
        return f"{d.year:04d}-{d.month:02d}"
    s = _pla_txt(v)
    m = re.match(r"^(\d{4})-(\d{1,2})(?:-\d{1,2})?", s)
    if m and 1 <= int(m.group(2)) <= 12:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}"
    m = re.match(r"^([A-Za-z]{3})[a-z]*[\s\-'/.]*(\d{2}|\d{4})$", s)
    mons = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    if m and m.group(1).lower() in mons:
        y = int(m.group(2))
        return f"{y + 2000 if y < 100 else y:04d}-{mons.index(m.group(1).lower()) + 1:02d}"
    return None


def _ap_book(blob):
    """Every row of every sheet: Perfios' Analysis sheet runs ~57 rows per mapped
    account and its Interaccount Credits sheet one row per transaction, both well past
    _xl_open's 800-row cap. Values only - a formula reads as its saved result."""
    try:
        if blob[:2] == b"PK":
            return _xl_read_xlsx(blob, max_row=6000, max_col=20)
        if blob[:4] == b"\xd0\xcf\x11\xe0":
            return _xl_read_xls(blob, max_row=6000, max_col=20)
    except Exception:
        return None
    return None


def _ap_grid(ws):
    grid = {}
    for row in ws.iter_rows():
        for c in row:
            if c.value is not None and _pla_txt(c.value) != "":
                grid[(c.row, c.column)] = c.value
    return grid


# Perfios 'Analysis' rows the summary reads, by the label Perfios prints in column B.
_AP_PERFIOS_ROWS = {
    "Total Amount of Credit Transactions (as per statement)": "gross",
    "Total Amount of Credit Exclusions": "exclusions",
    "Net Business credits": "net_business_credits",
    "Related party credits (with 100% Fuzzy match)": "related_100",
    "Related party credits (with <100% Fuzzy match)": "related_lt100",
    "Average EOD Balance without OD": "avg_balance",
    "Total No. of Inward Cheque Bounces": "inward_count",
    "Total Amount of Inward Cheque Bounces": "inward_amount",
    "Total No. of Outward Cheque Bounces": "outward_count",
    "Total Amount of Outward Cheque Bounces": "outward_amount",
    "Number of days account was overdrawn": "days_overdrawn",
    "Amount Balance Mismatch Flag (Y/N)": "balance_mismatch",
}


def _ap_acct_key(v):
    s = re.sub(r"[^0-9A-Za-z]", "", _pla_txt(v)).upper()
    return s[-10:] if len(s) >= 10 else s


def _ap_perfios(wb):
    """Perfios' per-account month columns off its 'Analysis' sheet. Its 'Derived
    Analysis' sheet is the consolidation the instructions name, but every cell there
    is a formula over these blocks with no saved result (it reads 0 throughout in
    every pack seen), so the blocks are read and the consolidation is redone by the
    summary, the same way: month by month, 'NA' as nothing."""
    g = _ap_grid(wb["Analysis"])
    heads = sorted(r for (r, c), v in g.items() if c == 1 and _pla_txt(v) == "Monthwise Details")
    accounts = []
    for i, h in enumerate(heads):
        top = heads[i - 1] if i else 0
        meta = {}
        for (r, c), v in g.items():
            if top < r < h and c == 2:
                k = {"Name of the Account Holder": "holder", "Name of the Bank": "bank",
                     "Account Number": "account_no", "Currency": "currency"}.get(_pla_txt(v))
                if k and g.get((r, 3)) is not None:
                    meta[k] = _pla_txt(g[(r, 3)])
        cols = {c: _ap_month(v) for (r, c), v in g.items() if r == h + 1 and c >= 3 and _ap_month(v)}
        months = {m: {} for m in cols.values()}
        r = h + 2
        while _pla_txt(g.get((r, 2))):
            key = _AP_PERFIOS_ROWS.get(_pla_txt(g[(r, 2)]))
            if key:
                for c, m in cols.items():
                    v = g.get((r, c))
                    if key == "balance_mismatch":
                        months[m][key] = _pla_txt(v) or None
                    else:
                        months[m][key] = _pla_num(v)   # 'NA' -> None
            r += 1
        accounts.append({**meta, "months": [{"month": m, **months[m]} for m in sorted(months)],
                         "_cell": f"Analysis!A{h}"})
    # Returned cheques for lack of funds, not every bounce: Perfios' monthly count also
    # holds technical returns and returned transfers (UAT 4 Nov, Lalitha: "only cheque
    # returns due to insufficient funds"). Its sheet N is the Nth account above, and an
    # account with no bounce has no sheet.
    for i, a in enumerate(accounts):
        a["inward_nontech_read"] = True
        name = f"Bounced Inward Analysis{i + 1}"
        if name not in wb.sheetnames:
            continue
        sg = _ap_grid(wb[name])
        hdr = next((r for (r, c), v in sg.items() if _pla_txt(v) == "Reason"), None)
        if not hdr:
            a["inward_nontech_read"] = False
            continue
        col = {_pla_txt(v): c for (r, c), v in sg.items() if r == hdr}
        by_month = {mo["month"]: mo for mo in a["months"]}
        for r in sorted({r for (r, _) in sg if r > hdr}):
            # Every return with its own date: the Analysis sheet only gives the month.
            when, amt = _pla_date(sg.get((r, col.get("Date")))), _pla_num(sg.get((r, col.get("Amount"))))
            if when and amt:
                a.setdefault("inward_returns_detail", []).append(
                    {"date": when, "amount": abs(amt), "reason": _pla_txt(sg.get((r, col.get("Reason"))))})
            mo = by_month.get(_ap_month(sg.get((r, col.get("Date")))))
            if not mo or not re.search(r"non[\s-]*technical", _pla_txt(sg.get((r, col.get("Reason")))), re.I) \
                    or not re.search(r"cheque", _pla_txt(sg.get((r, col.get("Category")))), re.I) \
                    or re.search(r"charge", _pla_txt(sg.get((r, col.get("Category")))), re.I):
                continue
            mo["inward_nontech_count"] = mo.get("inward_nontech_count", 0) + 1
            mo["inward_nontech_amount"] = round(mo.get("inward_nontech_amount", 0) + abs(_pla_num(sg.get((r, col.get("Amount")))) or 0), 2)
    # Credits between the mapped accounts, as Perfios pairs them on its own sheet.
    if "Interaccount Credits" in wb.sheetnames:
        ig = _ap_grid(wb["Interaccount Credits"])
        hdr = next((r for (r, c), v in ig.items() if _pla_txt(v) == "Credit Amount"), None)
        if hdr:
            col = {(_pla_txt(v)): c for (r, c), v in ig.items() if r == hdr}
            cd, ca, cr = col.get("Date"), col.get("Account No"), col.get("Credit Amount")
            # A credit Perfios also lists as related-party for that account (its
            # '<100% Fuzzy' or 'Self & Sister Concern' sheet, or a self / sister-concern
            # credit exclusion) is already in a related-party row; deducting it again
            # as inter-account would count it twice. Sheet N is the Nth account above.
            related = set()
            for s in wb.sheetnames:
                sm = re.match(r"^(Related party Credit<100%Fuzzy|Self & Sister Concern Xns|Credit Exclusion)\s*(\d+)$", s)
                if not sm or not (1 <= int(sm.group(2)) <= len(accounts)):
                    continue
                k0 = _ap_acct_key(accounts[int(sm.group(2)) - 1].get("account_no"))
                sg = _ap_grid(wb[s])
                sh = {_pla_txt(v): c for (r, c), v in sg.items() if r == 1}
                c_d, c_a, c_c = sh.get("Date"), sh.get("Credit Amount"), sh.get("Category")
                for r in sorted({r for (r, _) in sg if r > 1}):
                    amt = _pla_num(sg.get((r, c_a)))
                    if not amt or (sm.group(1) == "Credit Exclusion"
                                   and not re.search(r"self|sister|related|promoter", _pla_txt(sg.get((r, c_c))), re.I)):
                        continue
                    related.add((k0, _pla_txt(sg.get((r, c_d)))[:10], round(amt, 2)))
            sums, dup = {}, {}
            for r in sorted({r for (r, _) in ig if r > hdr}):
                amt = _pla_num(ig.get((r, cr)))
                m = _ap_month(ig.get((r, cd)))
                if amt and m:
                    acct = _ap_acct_key(ig.get((r, ca)))
                    seen = (acct, _pla_txt(ig.get((r, cd)))[:10], round(amt, 2)) in related
                    tgt = dup if seen else sums
                    tgt[(acct, m)] = tgt.get((acct, m), 0.0) + amt
            for a in accounts:
                k0 = _ap_acct_key(a.get("account_no"))
                a["interaccount_sheet"] = True
                for mo in a["months"]:
                    mo["interaccount"] = round(sums.get((k0, mo["month"]), 0.0), 2)
                    if dup.get((k0, mo["month"])):
                        mo["interaccount_also_related"] = round(dup[(k0, mo["month"])], 2)
    return {"source": "perfios", "accounts": accounts}


def _sas_returns(sg):
    """Counts and amounts of the inward and outward cheque returns an SAS account
    sheet lists, as the analyst marked them: under 'Inward Cheque Return' every dated
    row; under 'Outward Cheque Return' only rows not marked 'To be considered: No'."""
    rows = {}
    for (r, c), v in sg.items():
        rows.setdefault(r, {})[c] = v
    out = {}
    for which, title in (("inward", "Inward Cheque Return"), ("outward", "Outward Cheque Return")):
        h = next((r for r in sorted(rows) if _pla_txt(rows[r].get(1)).strip().lower() == title.lower()), None)
        if h is None:
            continue
        head = rows.get(h + 1, {})
        cons = next((c for c, v in head.items() if re.match(r"to be considered", _pla_txt(v), re.I)), None)
        # The reason and the cleared date where the sheet has those columns (UAT 23 Nov, rows
        # 259 / 272): outward returns count only for insufficient funds or a closed account,
        # and those with a 'Cleared On' date are the re-presented ones. Without a reason
        # column every listed row counts, as before.
        why = next((c for c, v in head.items() if re.search(r"reason", _pla_txt(v), re.I)), None)
        clr = next((c for c, v in head.items() if re.search(r"clear", _pla_txt(v), re.I)), None)
        # Pradeep's rule (UAT call 24 Nov): "in both the cases, ignore the technical reasons
        # and other thing else you should be counted". Only a technical return is left out;
        # insufficient funds, a closed account, 'Cannot be determined' or a blank reason count.
        # The SAS dropdown says 'Technical Reasons'; a sheet typed by hand names the usual
        # technical causes instead (signature, stale or post-dated cheque, alteration...).
        tech = r"technical|signature|stale|post[\s-]*dated|mismatch|alter|mutilat|endorse"
        n, amt, rn, ramt, r = 0, 0.0, 0, 0.0, h + 2
        while r in rows and not any(re.match(r"total count|whether breach", _pla_txt(v), re.I) for v in rows[r].values()):
            d, a = rows[r].get(1), _pla_num(rows[r].get(3))
            if _pla_txt(d) and a:
                # With a reason and a 'Cleared On' column the reason decides (UAT 23 Nov): every
                # insufficient-funds / closed-account return counts, and those cleared later are
                # the re-presented ones. The analyst's 'To be considered: No' marks exactly those
                # cleared rows, so honouring it there dropped them from both figures (live check,
                # 189303: 11 returns listed, 3 counted, 0 re-presented). Without both columns the
                # analyst's mark decides, as before.
                by_reason = bool(why and clr)
                if not (cons and not by_reason and re.match(r"^no\b", _pla_txt(rows[r].get(cons)).strip(), re.I)) \
                        and not (why and re.search(tech, _pla_txt(rows[r].get(why)), re.I)):
                    n += 1
                    amt += a
                    if clr and _pla_txt(rows[r].get(clr)).strip():
                        rn += 1
                        ramt += a
            r += 1
            if r > h + 400:
                break
        out[which + "_returns_count"] = n
        out[which + "_returns_listed_amount"] = round(amt, 2)
        if clr:
            out[which + "_returns_represented_count"] = rn
            out[which + "_returns_represented_amount"] = round(ramt, 2)
    return out


def _ap_sas(wb, file_name):
    """RAKBANK's Standard Account Statement / 'BANK STATEMENT ANALYSIS Format'
    workbook: per-account totals off its Summary sheet, the months off its M-O-M
    sheet and each account's number off its own sheet - all as the analyst's sheet
    prints them; turnover there is already net of the analyst's exclusions."""
    sname = next((s for s in wb.sheetnames if re.match(r"^Summary\b", s)), None)
    mname = next((s for s in wb.sheetnames if re.match(r"^M-O-M\b", s)), None)
    g = _ap_grid(wb[sname])
    lab = lambda r, c: _pla_txt(g.get((r, c)))
    head = {}
    for (r, c), v in g.items():
        t = _pla_txt(v)
        if c == 1 and t in ("Turnover", "Average Balance", "Total Turnover", "Total Average Balance",
                            "Name of the Company"):
            head.setdefault(t, r)
    r_to, r_ab = head.get("Turnover"), head.get("Average Balance")
    r_tt, r_tab = head.get("Total Turnover"), head.get("Total Average Balance")
    if not (r_to and r_ab and r_tt and r_tab):
        return None

    def table(r0, r1, cl, cv):
        out = {}
        for r in range(r0 + 1, r1):
            name, val = lab(r, cl), g.get((r, cv))
            if name and name not in ("Name of the Bank", "0") and not re.match(r"^(Bank\s?\d+)$", name):
                out[name] = _pla_num(val)
        return out

    turnover = table(r_to + 2, r_tt, 1, 3)
    avg_bal = table(r_ab + 2, r_tab, 1, 3)
    inward = table(r_to + 2, r_tt, 6, 7)
    outward = table(r_ab + 2, r_tab, 6, 7)
    # Each account's own sheet names its bank label, account number and currency.
    sheets = {}
    for ws in wb.worksheets:
        if ws.title in (sname, mname):
            continue
        sg = _ap_grid(ws)
        row = {_pla_txt(v).rstrip(" :").strip(): r for (r, c), v in sg.items() if c == 1}
        bank = _pla_txt(sg.get((row.get("Name of the Bank"), 3))) if row.get("Name of the Bank") else ""
        if not bank or not _pla_txt(sg.get((row.get("Name of the Company"), 3)) if row.get("Name of the Company") else ""):
            continue    # a blank template sheet
        months = next((_pla_num(sg.get((r, c + 1))) for (r, c), v in sg.items()
                       if _pla_txt(v) == "No of months to be analysed"), None)
        # Each bank sheet names the company whose account it is: on a joint case one
        # workbook carries the borrower's and the co-borrower's banks (UAT 19 Nov,
        # LA-9007889-c3: ENBD the co-borrower's, ADCB and FAB the borrower's).
        # The account sheet's own return lists and OD line (UAT 20 Nov, Unity 0978989):
        # an outward return the analyst marked 'To be considered: No' (cleared next day)
        # is not counted, and the OD utilisation prints as a fraction beside the limit.
        rets = _sas_returns(sg)
        od_lim = next((_pla_num(sg.get((r, c + 1))) for (r, c), v in sg.items()
                       if re.match(r"Please input OD limit", _pla_txt(v), re.I)), None)
        od_use = next((_pla_num(sg.get((r, c + 1))) for (r, c), v in sg.items()
                       if _pla_txt(v).strip().lower() == "od utilization"), None)
        sheets[bank] = {"company": _pla_txt(sg.get((row.get("Name of the Company"), 3))) or None,
                        **rets, "od_limit": od_lim if od_lim else None,
                        "od_utilization": od_use if od_lim and od_use is not None and 0 <= od_use <= 1.5 else None,
                        "account_no": _pla_txt(sg.get((row.get("Account No"), 3))).lstrip("`'") or None
                        if row.get("Account No") else None,
                        "currency": _pla_txt(sg.get((row.get("Currency"), 3))) or None
                        if row.get("Currency") else None,
                        "months_analysed": int(months) if months else None}
    names = [n for n in turnover if n in sheets or turnover.get(n) or avg_bal.get(n)]
    accounts = [{"label": n, **sheets.get(n, {}), "turnover": turnover.get(n),
                 "avg_balance": avg_bal.get(n), "inward_returns": inward.get(n),
                 "outward_returns_amount": outward.get(n)} for n in names]
    # The window: '06M' / '12M' / '6 MONTHS' in the file name, else the sheets' own
    # 'No of months to be analysed'.
    m = re.search(r"(?<!\d)(0?6|12)\s*(?:M\b|M(?=[^a-z])|MONTHS?)", str(file_name or ""), re.I)
    window = int(m.group(1)) if m else next((a["months_analysed"] for a in accounts
                                             if a.get("months_analysed")), None)
    breach = next((g.get((r, c + 1)) for (r, c), v in g.items()
                   if r == r_tt and _pla_txt(v) == "Whether Breach of policy"), None)
    out_ratio = next((g.get((r, c + 1)) for (r, c), v in g.items()
                      if r == r_tab and _pla_txt(v) == "Whether Breach of policy"), None)
    mom = []
    if mname:
        mg = _ap_grid(wb[mname])
        hdrs = sorted(r for (r, c), v in mg.items() if c == 1 and _pla_txt(v) == "Month")
        blocks = {}
        for which, h in zip(("turnover", "avg_balance"), hdrs[:2]):
            cols = {c: _pla_txt(v) for (r, c), v in mg.items() if r == h and c >= 2}
            tot_col = next((c for c, t in cols.items() if re.search(r"- AED$|^Turnover|^Average Balance", t)), None)
            r = h + 1
            while _pla_txt(mg.get((r, 1))) and _pla_txt(mg.get((r, 1))) != "Total":
                mo = _ap_month(mg.get((r, 1)))
                if mo:
                    b = blocks.setdefault(mo, {"month": mo, "by_account": {}})
                    for c, t in cols.items():
                        if c == tot_col:
                            b["total_" + which] = _pla_num(mg.get((r, c)))
                        elif t in names:
                            b["by_account"].setdefault(t, {})[which] = _pla_num(mg.get((r, c)))
                r += 1
        # Every month row as printed; unused template rows (0 or #DIV/0! throughout,
        # dated a year early or in 2018) fall outside the six months the summary takes,
        # which end at the latest month with turnover.
        mom = [b for _, b in sorted(blocks.items())]
    return {"source": "sas", "window": window, "company": lab(head.get("Name of the Company") or 2, 3) or None,
            "accounts": accounts,
            "total_turnover": _pla_num(g.get((r_tt, 3))), "total_avg_balance": _pla_num(g.get((r_tab, 3))),
            "total_inward_returns": _pla_num(g.get((r_tt, 7))),
            "total_outward_returns_amount": _pla_num(g.get((r_tab, 7))),
            "policy_breach": _pla_txt(breach) or None,
            "outward_return_ratio": _pla_num(out_ratio), "mom": mom}


def read_account_performance(blob, file_name=""):
    """The figures the Account Performance Summary is built from, read cell by cell
    from a Perfios workbook (sheets 'Index Page' + 'Analysis') or a RAKBANK SAS
    workbook (sheets 'Summary' + 'M-O-M', '(Locked)' or not, .xlsx or legacy .xls).
    None for any other workbook - a bank's own statement export carries neither.

    The revised Account Performance instructions (30 Oct) keep Perfios and SAS
    apart, net Perfios turnover through explicit related-party and inter-account
    rows, and take SAS figures as the analyst's sheet prints them. The model's
    bank_statement answer merges the two and never carried those rows, so these are
    read here and kept on the part as `account_performance`."""
    wb = _ap_book(blob)
    if wb is None:
        return None
    names = set(wb.sheetnames)
    try:
        if "Analysis" in names and "Index Page" in names:
            return _ap_perfios(wb)
        if any(re.match(r"^Summary\b", s) for s in names) and any(re.match(r"^M-O-M\b", s) for s in names):
            return _ap_sas(wb, file_name)
    except Exception:
        return None
    return None


def _pla_day(v):
    """A date as an LA prints it ("30-Sep-26", "9/30/26", "2026-09-30") as a date,
    or None. Day-first unless the day-first reading is impossible."""
    if hasattr(v, "date") and callable(v.date):
        return v.date()
    s = _pla_txt(v)
    from datetime import date
    mon = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul",
                                           "aug", "sep", "oct", "nov", "dec"))}
    try:
        m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.fullmatch(r"(\d{1,2})[-\s/]([A-Za-z]{3})[A-Za-z]*[-\s/](\d{2}|\d{4})", s)
        if m and m.group(2).lower() in mon:
            y = int(m.group(3))
            return date(y + 2000 if y < 100 else y, mon[m.group(2).lower()], int(m.group(1)))
        m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})", s)
        if m:
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if mo > 12 >= d:
                d, mo = mo, d
            return date(y + 2000 if y < 100 else y, mo, d)
    except ValueError:
        return None
    return None


def _is_current_cycle_la(prior):
    """True when the LA read is THIS cycle's own application (its reference carries
    the current year), which a pack often carries as the RM's working file. It is
    never last year's LA, whatever it was typed as. An LA whose own proposed expiry
    falls due within a quarter of today is the approval being renewed now, whatever
    year its reference carries (UAT 27 Oct, Nuwan 3e: ER/SME/2026/735 expiring
    30-Sep-26 was set aside as this cycle's)."""
    from datetime import timedelta
    exp = _pla_day(prior.get("current_expiry_date"))
    if exp and exp <= (datetime.now(timezone.utc) + timedelta(days=92)).date():
        return False
    m = re.search(r"(20\d{2})", str(prior.get("la_reference_no") or ""))
    if m:
        return int(m.group(1)) >= datetime.now(timezone.utc).year
    d = str(prior.get("la_date") or "")[:4]
    return d.isdigit() and int(d) >= datetime.now(timezone.utc).year


def _cmr_exact_fields(text):
    """Two lines a BBG CMR prints in fixed labels, read from its text. The model read
    the sector blank on most packs, or as the segment (UAT 6 Nov, Tecbuild E66; Al Noor:
    'SME' for WST-ELECTRICAL GOODS), and never returned the margin line."""
    out = {}
    m = re.search(r"Industry\s*Subsegment\s*:\s*(.*?)\s*(?:CIF\s*Opened\s*Date|Trade\s*License)", text or "", re.S)
    if m:
        # A long value wraps in the print: 'CONTRACTORS-' then 'COMMERC' on the next line.
        sector = re.sub(r"(?<=\S)-\s+(?=\S)", "-", re.sub(r"\s+", " ", m.group(1)).strip())
        if sector:
            out["sector"] = sector
    m = re.search(r"Fixed\s*Deposit\s*/\s*Margin\s*/\s*DSRA\s*:\s*([\d,]+(?:\.\d+)?)", text or "")
    if m:
        out["cmr_cash_margin_aed"] = float(m.group(1).replace(",", ""))
    return out


def _cmr_text(blob):
    """A CMR's text, from the PDF or Word file it came as. Empty when it has none."""
    try:
        if blob[:4] == b"%PDF":
            import io
            from pypdf import PdfReader
            return "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(blob)).pages[:8])
        if blob[:2] == b"PK":
            return _docx_text(blob) or ""
    except Exception:
        pass
    return ""


_PRIOR_EXACT_FIELDS = ("approved_total_aed", "approved_security_aed", "approved_clean_exposure_aed",
                       "current_expiry_date")


def _prior_exact_figures(blob, file_name, cif):
    """Last year's facility figures as the prior LA workbook's cells print them, with the
    sheet they came from. None when the workbook has no layout we can read them from."""
    if not str(file_name or "").lower().endswith((".msg", ".xlsx", ".xlsm")):
        return None
    # A workbook this cannot follow keeps the model's read; it must not fail the unit.
    try:
        found = _prior_la_from_file(blob, file_name)
        got, sheet = (found[1], found[1].get("_sheet")) if found else (read_portfolio_la(blob, cif), "Portfolio")
    except Exception:
        return None
    if not got:
        return None
    figures = {k: got[k] for k in _PRIOR_EXACT_FIELDS if got.get(k) is not None}
    if not figures:
        return None
    ev = got.get("_evidence") or {}
    return {"sheet": sheet, "figures": figures, "evidence": {k: ev[k] for k in figures if k in ev}}


def _overlay_prior_exact(data, exact, sheets):
    """The exact figures over the model's read of one part of the prior LA. A workbook is
    read in many parts and a part can misread them (UAT 6 Nov, Tecbuild: 1,000,000 security
    and 1,000,000 clean against 500,000 and 1,500,000 printed, adding up to the same
    total, so nothing could tell them apart). The part holding the sheet takes them all;
    any other part only has what it read replaced. Everything else stays the model's."""
    if not exact:
        return
    own = not sheets or exact["sheet"] in sheets
    for k, v in exact["figures"].items():
        if own or data.get(k) is not None:
            data[k] = v
            if k in exact["evidence"]:
                data["_evidence"] = {**(data.get("_evidence") or {}), k: exact["evidence"][k]}


async def _save_reference_prior(ctx, p, pages, prior):
    """A reference report's reading as the prior LA, in the part slot of the same number.
    Prior LA units number their parts from 0 too, and whichever finished last held the
    slot, so a banking date or a covenant list changed between runs of one pack. A real
    prior LA unit always takes the slot (it saves unconditionally); this only fills an
    empty one."""
    slot = f"la_prior#part{p['part']}"
    rows = _exec("SELECT 1 FROM la_extractions WHERE case_id = %s AND doc_type = %s",
                 (p["caseId"], slot), fetch=True)
    if rows:
        return
    await ctx.tools.call("case.save_extraction",
                         {"caseId": p["caseId"], "docType": slot,
                          "data": {"_pages": pages, "_file": p.get("fileName"),
                                   "_fileId": p.get("fileId"), "_page0": p["pages"][0], **prior}})


async def _extract_unit_impl(ctx, job):
    """Extract one unit (a whole small doc, or one chunk of a long one).
    Two-pass per chunk: a cheap relevance gate first, deep extraction only
    when the pages actually contain target data - most pages of a long credit
    file are irrelevant to any given field."""
    p = job.payload
    # Sanitise the name once, here: every LLM call below attaches this same doc,
    # and an illegal name fails deterministically, so it burns all three attempts
    # and stalls merge + compose for the whole case. Citations quote
    # p["fileName"], not this label, so the original filename still reaches the
    # report unchanged.
    raw = await ctx.files.as_document(p["fileId"])
    if p.get("attachment") and raw.get("bytes"):
        for fn, blob in _msg_prior_la_attachments(raw["bytes"]):
            if fn == p["attachment"]:
                raw = {"name": fn, "format": "xlsx", "bytes": blob}
                break
    pages = f"p{p['pages'][0]}-{p['pages'][1]}"
    # The same bytes asked the same question answer as they did before: a re-run of
    # a pack gives the same LA, and costs no model calls (see _read_memo_key).
    memo_key = None
    if raw.get("bytes") and not _is_custom_doc_type(p["docType"]):
        memo_key = _read_memo_key("extract", raw["bytes"], docType=p["docType"], pages=p["pages"],
                                  sheets=p.get("sheets"), rows=p.get("rows"),
                                  party=p.get("party"),
                                  # A spelling of the same subject is not a new question.
                                  subject=" ".join(_ent_tokens(p.get("subject"))),
                                  fileName=p.get("fileName"))
        hit = None if p.get("fresh") else _memo_get(memo_key)
        # A reference report is read twice, and its second reading is the prior LA.
        if hit and p["docType"] == "reference_report" and isinstance(hit.get("data"), dict):
            await _save_reference_prior(ctx, p, hit.get("pages") or pages, hit.get("prior") or {})
            await ctx.tools.call("case.save_extraction",
                                 {"caseId": p["caseId"], "docType": "reference_report",
                                  "part": p["part"], "data": hit["data"]})
            return {"docType": p["docType"], "part": p["part"], "pages": hit.get("pages") or pages,
                    "extracted": len(hit["data"]), "memo": True,
                    "memoV": hit.get("v"), "codeV": _read_memo_version()}
        if hit and isinstance(hit.get("data"), dict):
            await ctx.tools.call("case.save_extraction",
                                 {"caseId": p["caseId"],
                                  "docType": f"{p['docType']}#part{p['part']}",
                                  "data": {"_pages": hit.get("pages") or pages, "_file": p.get("fileName"),
                                           "_fileId": p.get("fileId"), "_page0": p["pages"][0],
                                           **({"_party": p["party"]} if p.get("party") else {}),
                                           **({"_subject": p["subject"]} if p.get("subject") else {}),
                                           **({"_scan_note": hit["note"]} if hit.get("note") else {}),
                                           **hit["data"]}})
            return {"docType": p["docType"], "part": p["part"], "pages": hit.get("pages") or pages,
                    "extracted": len(hit["data"]), "memo": True,
                    "memoV": hit.get("v"), "codeV": _read_memo_version()}
    # What the bytes are, before anything is sent. A file whose format Converse
    # cannot read is recorded as unread and returns here: calling a model with it
    # burns three attempts on a deterministic parse error and stalls the whole
    # case at merge, and the useful output is the fact itself.
    prepped, prep_imgs, prep_note = _prepare_doc(raw)
    if prepped is None:
        await ctx.tools.call("case.save_extraction",
                             {"caseId": p["caseId"],
                              "docType": f"{p['docType']}#part{p['part']}",
                              "data": {"_pages": pages, "_file": p.get("fileName"),
                                       "_fileId": p.get("fileId"),
                                       "_page0": p["pages"][0],
                                       "_scan_note": prep_note}})
        return {"docType": p["docType"], "part": p["part"], "pages": pages,
                "extracted": 0, "unreadable": prep_note}
    if p.get("sheets"):
        # This unit is some tabs of a workbook, and possibly a row range of one
        # tab. The label travels into the prompt and into `_pages`, so a citation
        # names the tab it was read from - "sheet Structure and security rows
        # 369-1545" is what a reviewer needs to find a figure again in a workbook,
        # where a page number means nothing.
        prepped = _workbook_unit(prepped, {"sheets": p["sheets"], "rows": p.get("rows")})
        pages = "sheet " + ", ".join(p["sheets"])
        if p.get("rows"):
            pages += " rows %d-%d" % (p["rows"][0], p["rows"][1])
    # Bedrock rejects any document block over 4.5 MB, deterministically - the
    # same ValidationException on every attempt. PDFs are already chunked under
    # the cap and workbooks cut by tab, but a fat single-unit format (a 5 MB
    # .docx of embedded photos) reaches here whole, burns all three attempts,
    # and its failure marks the whole job group failed - so compose never fires
    # and the case sits in "extracting" forever. That is both halves of "sometimes
    # it never extracts / extracts for very long". An unreadable file is a fact
    # about the document: record it and complete the unit.
    if len(prepped.get("bytes") or b"") > 4_400_000:
        # A fat docx/xlsx is nearly always fat because of embedded photographs
        # (premises photos, screenshotted checks pasted into Word). The words in
        # such a file are tiny; the pictures ARE the content. So before refusing
        # the file, pull its pictures out of the zip and hand them over as image
        # blocks - the exact path scanned-PDF pages already ride - with a small
        # text stub standing in for the oversized document block. Each Converse
        # image block caps at ~3.75 MB, so oversized ones are skipped and said so.
        if prepped.get("format") in ("docx", "xlsx"):
            # All of them, read in batches below: stopping at 15 left out the RB5 print of
            # every party further down a screenshot deck, unsaid (UAT 4 Nov, Pradeep 25).
            imgs, img_note = _office_image_docs(prepped["bytes"], cap=OFFICE_IMAGE_CAP)
            kept = [i for i in imgs if len(i["bytes"]) <= 3_700_000]
            skipped = len(imgs) - len(kept)
            if kept:
                stub = ("This file is an office document too large to attach whole "
                        "(embedded photographs). Its pictures are attached as images "
                        "- read them.").encode()
                prepped = {"name": prepped.get("name"), "format": "txt", "bytes": stub}
                prep_imgs = prep_imgs + kept
                prep_note = "; ".join(n for n in (
                    prep_note, img_note,
                    f"file over the 4.5 MB document limit - its {len(kept)} embedded "
                    "photograph(s) were read as images instead of the document body"
                    + (f"; {skipped} image(s) too large for a single request were "
                       "NOT read" if skipped > 0 else "")) if n)
        # An oversized PDF that split_pdf could not cut under the cap is a scan:
        # one photographed page can outweigh the whole Converse document budget
        # (a 20 MB passport scan did exactly this). The page rasters are readable
        # even when the container is not - extract them and ride the same image
        # path, skipping any single raster over the per-image cap.
        elif prepped.get("format") == "pdf":
            # All of them, read in batches like a fat docx (UAT 6 Nov, Brightway CBRB).
            imgs, img_note = _page_image_docs(prepped)
            kept = [i for i in imgs if len(i["bytes"]) <= 3_700_000]
            skipped = len(imgs) - len(kept)
            if kept:
                stub = ("This file is a scanned PDF too large to attach whole. Its "
                        "page images are attached - read them.").encode()
                prepped = {"name": prepped.get("name"), "format": "txt", "bytes": stub}
                prep_imgs = prep_imgs + kept
                prep_note = "; ".join(n for n in (
                    prep_note, img_note,
                    f"file over the 4.5 MB document limit - its {len(kept)} scanned "
                    "page image(s) were read instead of the document body"
                    + (f"; {skipped} page image(s) too large for a single request "
                       "were NOT read" if skipped > 0 else "")) if n)
            else:
                # Some oversized PDFs are digital (no image streams), so the image
                # fallback above has nothing to send. Keep coverage by reading their
                # text layer into a plain-text stub that does fit under the cap.
                try:
                    import io
                    from pypdf import PdfReader
                    r = PdfReader(io.BytesIO(prepped["bytes"]))
                    chunks = []
                    for i, pg in enumerate(r.pages, 1):
                        t = (pg.extract_text() or "").strip()
                        if t:
                            chunks.append(f"\n\n[page {i}]\n" + t)
                    txt = "".join(chunks).encode("utf-8")
                    if txt and len(txt) <= 3_700_000:
                        prepped = {"name": prepped.get("name"), "format": "txt", "bytes": txt}
                        prep_note = "; ".join(n for n in (
                            prep_note,
                            "file over the 4.5 MB document limit - extracted its PDF text "
                            "layer and read that instead of the binary document") if n)
                except Exception:
                    pass
        # still oversized (no extractable images, or not an office zip): record it
    if len(prepped.get("bytes") or b"") > 4_400_000:
        note = (f"file is {len(prepped['bytes']) / 1e6:.1f} MB - over the model's "
                "4.5 MB document limit, and this format cannot be split into "
                "pages. NOT read. Export it as PDF (or split it) and re-upload.")
        await ctx.tools.call("case.save_extraction",
                             {"caseId": p["caseId"],
                              "docType": f"{p['docType']}#part{p['part']}",
                              "data": {"_pages": pages, "_file": p.get("fileName"),
                                       "_fileId": p.get("fileId"),
                                       "_page0": p["pages"][0],
                                       "_scan_note": note}})
        return {"docType": p["docType"], "part": p["part"], "pages": pages,
                "extracted": 0, "unreadable": note}
    doc = _converse_doc(prepped, p["docType"])
    # Scanned pages ride alongside the document in every call below, and the
    # prompt has to say they are there: a model told to read a document and handed
    # a photograph will otherwise answer from the document block, which for a scan
    # is empty. `scan_note` is non-empty only when a page could not be handed over.
    page_imgs, scan_note = _page_image_docs(doc)
    page_imgs = page_imgs + prep_imgs
    scan_note = "; ".join(n for n in (scan_note, prep_note) if n)
    docs = [doc, *page_imgs]
    # A PDF or Office file attached to an Outlook .msg used to be named in the
    # note and skipped ("upload separately") - but the whole point of dropping an
    # email on the case is what is attached to it: an MRA, a signed FOL, an AECB
    # approval. Converse takes several document blocks in one call, so inline the
    # readable ones alongside the email body; only what stays over the size cap
    # is still named for manual upload.
    # Initialised OUTSIDE the email branch: the `elif still_unread` below runs
    # exactly when this branch did NOT - on every ordinary PDF - and reading an
    # unassigned local there crashed every non-email unit with UnboundLocalError
    # (caught live by the Retry button's first real use).
    inlined, still_unread = [], []
    if "NOT read - upload separately" in (prep_note or "") and raw.get("bytes"):
        dp = _sibling("docprep")
        for fn, blob in dp.msg_attachments(raw["bytes"]):
            akind = dp.sniff(blob)
            if akind == "pdf":
                # Bedrock rejects any encrypted PDF and fails the whole call.
                # Strip empty-password encryption (bank e-statements); a truly
                # locked one is reported, not sent.
                blob, locked = dp.pdf_unlock(blob)
                if locked:
                    still_unread.append((fn or "attachment")
                                        + " (password-protected PDF)")
                    continue
            if akind in ("pdf", "docx", "xlsx", "txt", "csv", "html") \
                    and len(blob) <= 4_400_000 and len(inlined) < 4:
                adoc = {"name": fn or "attachment", "format": akind,
                        "bytes": blob}
                inlined.append(_converse_doc(adoc))
                # Scanned attachments: their document block is empty to the
                # text parser, so hand their pages over as images exactly like
                # the main file's - an emailed scan is still the substance.
                if len(page_imgs) < 8:
                    a_imgs, a_note = _page_image_docs(adoc,
                                                      cap=8 - len(page_imgs))
                    if a_imgs:
                        page_imgs = page_imgs + a_imgs
                        docs = docs + a_imgs
                    if a_note:
                        scan_note = "; ".join(
                            n for n in (scan_note, f"{fn}: {a_note}") if n)
            elif akind not in dp.IMAGE_FORMATS and akind != "tiff":
                still_unread.append(fn or "attachment")
        if inlined:
            docs = docs + inlined
            scan_note = "; ".join(n for n in (
                scan_note,
                f"{len(inlined)} document attachment(s) of the email were read "
                "alongside it: " + ", ".join(d["name"] for d in inlined)
                + ("; still NOT read (too large or password-protected): "
                   + ", ".join(still_unread[:6])
                   if still_unread else "")) if n)
        elif still_unread:
            scan_note = "; ".join(n for n in (
                scan_note,
                "email attachment(s) NOT read (too large or password-protected): "
                + ", ".join(still_unread[:6])) if n)
    # Same deterministic Converse rejection classify hit on the Avalon LAF: two
    # document blocks sharing a sanitised name (an email and its like-named PDF,
    # or two attachments both defaulting to "attachment") fail the WHOLE call on
    # every attempt. Uniquify once here - every llm call below reuses this list.
    docs = _uniq_doc_blocks(docs)
    # A converted fax or a photograph IS an image block, with no document block
    # behind it at all, so it needs the same instruction even when nothing extra
    # was attached.
    if page_imgs or doc.get("format") in ("png", "jpeg", "gif", "webp"):
        scan_tail = ("\nThe attached images are photographs of this document's pages: it "
                     "is scanned paper and its text layer is unreliable or absent, so READ "
                     "THE IMAGES. They are the same pages, in order. A page may be sideways "
                     "- paper gets fed into a scanner rotated - so read it at whatever angle "
                     "it is. Figures you read off an image are as citable as any other - "
                     "cite them to this document and its page number as usual."
                     + (" Note for the record: " + scan_note if scan_note else ""))
    else:
        scan_tail = ""
    # Imaged pages (scans, photographs, handwriting) read better on the
    # extract_scan route - see rya.agent.yaml.
    ext_route = "extract_scan" if scan_tail else "extract"
    # Whose document this is, per the reviewer's classify tag. On a multi-party
    # pack (borrower + co-borrowers + guarantors) same-type documents merge under
    # one docType, so attribution must not depend on the page restating the name:
    # tell the model the subject outright and have it label party fields with it.
    if p.get("party") or p.get("subject"):
        who = " ".join(x for x in (
            {"borrower": "the BORROWER", "coborrower": "a CO-BORROWER",
             "guarantor": "a GUARANTOR", "corp_guarantor": "a CORPORATE GUARANTOR",
             "related": "a RELATED PARTY",
             "supplier": "a SUPPLIER", "customer": "a CUSTOMER"
             }.get(p.get("party"), p.get("party")),
            f'named "{p["subject"]}"' if p.get("subject") else "") if x) or \
            "a party"
        scan_tail += (f"\nThis document belongs to {who} on this credit case. "
                      "Attribute every figure in it to that party: fill any "
                      "party / entity_name / guarantor_name / relationship "
                      "fields in the schema with this party's identity unless "
                      "the document itself clearly states a different subject. "
                      "EXCEPTION - a JOINTLY-HELD account (more than one named "
                      "holder) is not one party's alone: where the schema has "
                      "`joint_account`/`account_holders` fields, flag it and "
                      "name every holder rather than attributing it wholly.")
        # A CBRB deck filed under the borrower is often a related company's screens
        # (UAT Nov, Almadar: Rest's sheets read as the borrower's, so Rest's 6,794
        # consolidated limit sat on Almadar Trading). The print names its own subject.
        if p["docType"] == "cbrb":
            scan_tail += (" A CBRB / RB5 print names the party it was run for on its "
                          "own sheet ('Name in English', the borrower name field): where "
                          "that is a different party, the printed party is the subject - "
                          "return it as `subject_name` and put the figures on it.")

    # Set here rather than in the branch below, because both branches fall through
    # to the same save and a name defined on one arm of an if is a name that is
    # absent on the other.
    gate_note = ""

    if p["docType"] == "reference_report":
        res = await ctx.llm.respond(
            route="schema",
            system="This is a reference credit-renewal report. Capture its FULL structure so a "
                   "new report can mirror it exactly. List EVERY section in the ORDER it "
                   "appears - including narrative/qualitative sections that carry no structured "
                   "figures (recommendation, risk drivers & mitigants, business analysis, "
                   "projections, relationship background, repayment source, etc.): give those an "
                   "empty fields list rather than dropping them. Do NOT merge, reorder, "
                   "summarise away, or skip any section. For each section list the data fields "
                   "it uses. Respond as JSON: "
                   '{"sections": [{"title": str, "narrative": bool, "fields": [str]}]} where '
                   "`narrative` is true for a prose section that carries no structured figures.",
            input={"task": "derive the full report structure - every section, in order"},
            documents=docs,
            schema={"type": "object", "properties": {"sections": {"type": "array"}},
                    "required": ["sections"]},
        )
        data = res.json
        # Second reading of the SAME document, for a different question. The pass
        # above treats it as a layout donor and deliberately returns no figures at
        # all; but on a renewal this PDF is last year's approved LA for this same
        # customer, and that is the only place the new LA's prior-year columns come
        # from - PY limits, PY clean exposure, approved security, the covenants
        # already in force. Saved under `la_prior`, the docType the template names
        # as their source, so the layout stays a layout and the figures stay cited
        # to a document type the mapping can address.
        prior = await ctx.llm.respond(
            route=ext_route,
            system=EXTRACTION_PROMPTS["la_prior"] + _EVIDENCE_TAIL + scan_tail,
            input={"docType": "la_prior", "pages": pages}, documents=docs,
            schema=EXTRACTION_SCHEMAS["la_prior"],
        )
        reference_prior = prior.json
    else:
        data = {}
        if _is_custom_doc_type(p["docType"]):
            matches, schema, field_map = await _custom_doc_plan(
                ctx, p["caseId"], p.get("cif"), pages, docs, scan_tail)
            if matches:
                res = await ctx.llm.respond(
                    route=ext_route,
                    system="This is a custom support document for a credit-renewal case. "
                           "Extract ONLY the matched report support below. Return ONLY the "
                           "field keys in `fieldMap`, using null where this chunk does not "
                           "state the value. Keys starting `note__` are short prose support "
                           "for that section. Include `_evidence` for every non-null key with "
                           "a short locator label." + scan_tail,
                    input={"docType": p["docType"], "pages": pages,
                           "sectionMatches": matches, "fieldMap": field_map},
                    documents=docs,
                    schema=schema,
                )
                data = {k: v for k, v in (res.json or {}).items()
                        if v is not None and v != ""}
            data["_section_matches"] = matches
            data["_field_map"] = field_map
        else:
            prompt = EXTRACTION_PROMPTS.get(p["docType"], "Extract all financially material data.")
            relevant = True
            # Chunked doc: gate first - but never a scanned one, and never a workbook
            # tab. The gate is a cheap model asked whether a page is worth reading, and
            # on a photographed page that is the same question, asked of the same weak
            # evidence, that dropped the FY2024 statements to begin with. A scan is also
            # already chunked small by pages_per_unit, so the gate has little left to
            # save. Read the pages.
            #
            # A workbook unit is excluded for a different reason, measured: the Glazier
            # pack's prior LA chunks into eight units by TAB, and the gate answered "not
            # relevant" to all eight - including the tab literally named "LA Renewal"
            # and the one holding Structure and security. So the single most useful
            # document in a renewal pack was fetched, converted, chunked and then thrown
            # away, and it reported `extracted: 0`, which reads as "read it, it said
            # nothing". Two reasons it fails here and not on PDF pages: the unit is
            # already a targeted selection - the plan named which tabs it holds, so the
            # gate is a second and weaker judgement over a choice already made - and a
            # spreadsheet reaches the gate as tens of thousands of tokens of grid with
            # the labels scattered across it, which is the shape a cheap model is worst
            # at recognising. The gate saved nothing here either: units are capped at
            # UNIT_SHEET_TOKENS regardless.
            # Gate only a LATER chunk of the same file (part % 1000 - each file
            # reserves a 1000-part block, so part 1000/2000/... is the FIRST and
            # often ONLY chunk of another file) or a very long span. Gating a whole
            # 1-page document threw away every single-page CBRB certificate in the
            # real pack - "no borrowings found" plus the subject name IS the data.
            # "Later chunk" is read off the page span, not the part number: units
            # are numbered sequentially across a docType, so a one-page file can
            # be part 15 - and gating it threw away every single-page CBRB / RB5
            # print of a real pack (the subject name plus "no record" IS the data).
            if ((p["pages"][0] > 1) or p["pages"][1] - p["pages"][0] > 20) \
                    and not page_imgs and not p.get("sheets"):
                gate = await ctx.llm.respond(
                    route="intent",
                    system=f"Task: {prompt} Do these pages contain ANY of that data? "
                           'Respond as JSON {"relevant": true|false}.',
                    input={"pages": pages}, documents=docs,
                    schema={"type": "object", "properties": {"relevant": {"type": "boolean"}},
                            "required": ["relevant"]},
                )
                relevant = bool(gate.json.get("relevant"))
                # A gated-out chunk is recorded as skipped, not as empty. Those are
                # different facts about a document and only one of them is the
                # reviewer's problem: "these pages were never read" is something to
                # check, "these pages state nothing we asked for" is not.
                if not relevant:
                    gate_note = ("pages %s were skipped unread: a relevance check "
                                 "answered that they hold none of the data this "
                                 "document type is read for" % pages)
            if relevant:
                text_docs = [d for d in docs if (d.get("format") or "") not in _IMG_FMTS]
                img_docs = [d for d in docs if (d.get("format") or "") in _IMG_FMTS]
                batches = _img_batches(img_docs)
                if len(batches) <= 1:
                    res = await ctx.llm.respond(
                        route=ext_route,
                        system=prompt + _EVIDENCE_TAIL + scan_tail,
                        input={"docType": p["docType"], "pages": pages}, documents=docs,
                        schema=EXTRACTION_SCHEMAS.get(p["docType"], {"type": "object"}),
                    )
                    data = res.json
                else:
                    # A screenshot deck: more pictures than one request may carry.
                    # Read it in document-order batches and fold the answers together
                    # - every party's print is read, not just the first fifteen.
                    data = {}
                    bi = 0
                    for batch in batches:
                        tail = (f" Pictures {bi + 1}-{bi + len(batch)} of {len(img_docs)} embedded in "
                                "this file are attached to this call; others are read in separate "
                                "calls - report only what THESE pictures show.")
                        res = await ctx.llm.respond(
                            route=ext_route,
                            system=prompt + _EVIDENCE_TAIL + scan_tail + tail,
                            input={"docType": p["docType"], "pages": pages},
                            documents=text_docs + batch,
                            schema=EXTRACTION_SCHEMAS.get(p["docType"], {"type": "object"}),
                        )
                        _merge_extraction(data, res.json or {})
                        bi += len(batch)

    # Arabic-only text the read returned is put into English before it is stored.
    if isinstance(data, dict):
        data = await _english_values(ctx, data)

    # _fileId and _page0 are what make a citation checkable rather than merely
    # printable: they name the exact bytes this chunk was read from and the page
    # number its first page has in the original document, so "page 9" can be
    # opened and the figure found on it. Without them a reviewer is told a page
    # number and has no way to get to that page.
    # An older-format prior LA's Portfolio tables, read exactly over the model's
    # answer for the fields they print (see read_portfolio_la).
    if p["docType"] == "la_prior" and "Portfolio" in (p.get("sheets") or []) and raw.get("bytes"):
        pf = read_portfolio_la(raw["bytes"], p.get("cif"))
        if pf:
            pev = pf.pop("_evidence", {})
            was = _pla_txt(data.get("la_reference_no"))
            if was and pf.get("la_reference_no") and was != pf["la_reference_no"]:
                data["previous_la_reference_no"] = was
            data.update(pf)
            data["_evidence"] = {**(data.get("_evidence") or {}), **pev}
    if p["docType"] in ("cmr", "bank_exposure") and raw.get("bytes"):
        data.update(_cmr_exact_fields(_cmr_text(raw["bytes"])))
    # Last year's facility figures, from the workbook's own cells on every part of it.
    if p["docType"] == "la_prior" and raw.get("bytes"):
        _overlay_prior_exact(data, _prior_exact_figures(raw["bytes"], p.get("fileName") or raw.get("name") or "",
                                                        p.get("cif")), p.get("sheets"))
    # A Perfios or SAS workbook's own figures for the Account Performance Summary,
    # read once per workbook: on the unit holding its Analysis / Summary sheet, or
    # on the single unit of a legacy .xls (see read_account_performance).
    sheets = p.get("sheets") or []
    if p["docType"] == "bank_statement" and raw.get("bytes") and (
            ("Analysis" in sheets or any(re.match(r"^Summary\b", str(s)) for s in sheets))
            or (not sheets and p["pages"][0] == 1)):
        ap = read_account_performance(raw["bytes"], p.get("fileName") or "")
        if ap:
            data["_account_performance"] = ap
    note = "; ".join(n for n in (scan_note, gate_note) if n)
    if memo_key:
        kept = _memo_claim(memo_key, {"data": data, "note": note, "pages": pages, "v": _read_memo_version(),
                                      **({"prior": reference_prior} if p["docType"] == "reference_report" else {})},
                           force=bool(p.get("fresh")))
        data, note, pages = kept["data"], kept.get("note") or "", kept.get("pages") or pages
        if p["docType"] == "reference_report":
            reference_prior = kept.get("prior") or reference_prior
    if p["docType"] == "reference_report":
        await _save_reference_prior(ctx, p, pages, reference_prior)
    await ctx.tools.call("case.save_extraction",
                         {"caseId": p["caseId"],
                          "docType": f"{p['docType']}#part{p['part']}",
                          "data": {"_pages": pages, "_file": p.get("fileName"),
                                   "_fileId": p.get("fileId"), "_page0": p["pages"][0],
                                   **({"_party": p["party"]} if p.get("party") else {}),
                                   **({"_subject": p["subject"]} if p.get("subject") else {}),
                                   **({"_scan_note": note} if note else {}),
                                   **data}}
                         if p["docType"] != "reference_report" else
                         {"caseId": p["caseId"], "docType": "reference_report",
                          "part": p["part"], "data": data})
    return {"docType": p["docType"], "part": p["part"], "pages": pages,
            "extracted": len(data), "codeV": _read_memo_version(),
            **({"skipped": gate_note} if gate_note else {})}


# ---- step 6-8: filter -> cited compose -> grounding -> approval -------------
def _aecb_num(v):
    """Parse an AECB / CBRB scalar into a float. Handles comma grouping and the
    'Mn' / 'million' shorthand the bureau reports use. Returns None if the value
    is not numeric."""
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    n = float(m.group())
    if re.search(r"\b(mn|million|m)\b", s, re.I):
        n *= 1_000_000
    return n


def compute_aecb_analytics(aecb: dict, cbrb: dict) -> list:
    """The AECB flow's 'Python Calculations (MATH)' step, done deterministically.

    Every output is a PERCENTAGE or a COUNT - never a derived currency amount -
    so it is grounding-gate-neutral by construction: we only ratio or count
    figures that were themselves extracted verbatim, and never emit a new money
    figure the reviewer would have to trust. Returns a list of
    {label, value, basis} rows (empty when nothing is computable)."""
    aecb = aecb or {}
    cbrb = cbrb or {}
    rows = []

    # Exposure utilization: how much of the sanctioned bureau limit is drawn.
    cbrb_out = _aecb_num(cbrb.get("total_outstanding_aed"))
    cbrb_lim = _aecb_num(cbrb.get("total_limits_aed"))
    if cbrb_out is not None and cbrb_lim and cbrb_lim > 0:
        rows.append({"label": "Exposure utilization",
                     "value": f"{cbrb_out / cbrb_lim * 100:.1f}%",
                     "basis": "cbrb.total_outstanding_aed / cbrb.total_limits_aed"})

    # Funded-limit share of the total sanctioned limit (funded vs non-funded mix).
    funded = _aecb_num(cbrb.get("funded_limits_aed"))
    if funded is not None and cbrb_lim and cbrb_lim > 0:
        rows.append({"label": "Funded-limit share",
                     "value": f"{funded / cbrb_lim * 100:.1f}%",
                     "basis": "cbrb.funded_limits_aed / cbrb.total_limits_aed"})

    # Primary-borrower default ratio: defaulted vs active facilities.
    defaults = _aecb_num(aecb.get("defaults"))
    active = _aecb_num(aecb.get("active_facilities"))
    if defaults is not None and active and active > 0:
        rows.append({"label": "Default ratio (primary borrower)",
                     "value": f"{defaults / active * 100:.1f}%",
                     "basis": "aecb.defaults / aecb.active_facilities"})

    # Aggregate counts across every bureau party (borrower + co-borrowers +
    # guarantors), so the reviewer sees the whole obligor group, not one row.
    parties = aecb.get("parties") if isinstance(aecb.get("parties"), list) else []
    if parties:
        rows.append({"label": "Bureau parties assessed", "value": str(len(parties)),
                     "basis": "count of aecb.parties"})
        tot_active = sum(int(_aecb_num(p.get("active_facilities")) or 0) for p in parties)
        tot_def = sum(int(_aecb_num(p.get("defaults")) or 0) for p in parties)
        tot_bcq = sum(int(_aecb_num(p.get("bounced_cheques")) or 0) for p in parties)
        rows.append({"label": "Active facilities (all parties)", "value": str(tot_active),
                     "basis": "sum of aecb.parties[].active_facilities"})
        rows.append({"label": "Defaults (all parties)", "value": str(tot_def),
                     "basis": "sum of aecb.parties[].defaults"})
        rows.append({"label": "Bounced cheques (all parties)", "value": str(tot_bcq),
                     "basis": "sum of aecb.parties[].bounced_cheques"})
        if tot_active > 0:
            rows.append({"label": "Portfolio default ratio (all parties)",
                         "value": f"{tot_def / tot_active * 100:.1f}%",
                         "basis": "sum(defaults) / sum(active_facilities)"})
    else:
        bcq = _aecb_num(aecb.get("bounced_cheques"))
        if bcq is not None:
            rows.append({"label": "Bounced cheques", "value": str(int(bcq)),
                         "basis": "aecb.bounced_cheques"})

    # Worst delinquency bucket is a verbatim bureau label (not a computation) but
    # belongs in the analytics summary so the reviewer sees it in one place.
    worst = aecb.get("worst_delinquency_bucket")
    if worst:
        rows.append({"label": "Worst delinquency bucket", "value": str(worst),
                     "basis": "aecb.worst_delinquency_bucket (verbatim)"})

    # Adverse-indicator and provider counts (gate-neutral counts) so the reviewer
    # immediately sees whether the pack carries any red flags and how many other
    # banks the obligor group borrows from.
    adverse = aecb.get("adverse_indicators")
    adverse = adverse if isinstance(adverse, list) else []
    if adverse or parties:
        rows.append({"label": "Adverse indicators flagged", "value": str(len(adverse)),
                     "basis": "count of aecb.adverse_indicators"})
    providers = aecb.get("providers")
    providers = providers if isinstance(providers, list) else []
    if providers:
        rows.append({"label": "Credit providers reported", "value": str(len(providers)),
                     "basis": "count of aecb.providers (other-bank exposure)"})

    return rows


_AECB_WORST_ORDER = ("written off", "write off", "settled", "suspended", "legal", "default",
                     "service disconnected", "180", "150", "120", "90", "over", "60", "30")


def _aecb_badness(label) -> int:
    """Rank of a worst-status label: higher is worse; 0 for 'Active Payments'/blank."""
    s = str(label or "").lower()
    for i, w in enumerate(_AECB_WORST_ORDER):
        if w in s:
            return len(_AECB_WORST_ORDER) - i
    return 0


def aecb_by_party(extractions: dict) -> list:
    """One row per AECB report in the pack, from that report's own parts.

    The analytics table summed or picked from a single merged 'aecb' document, so
    every report said 'Bureau parties assessed 1 ... Adverse indicators 0 ... Active
    Payments' right under a section naming a Suspended co-borrower and a 120-day
    guarantor (UAT 16-17 Nov, all nine reports). Parts are grouped by the party the
    report names (chunks of one report carry different file ids, and a pack often
    holds the same party's report twice); two different scores for one party are
    both shown, not one picked. Counts and labels only - no currency figure - so the
    grounding gate is unaffected."""
    def norm(s):
        s = re.sub(r"[^a-z0-9 ]", " ", str(s or "").lower())
        s = re.sub(r"\bl\s*l\s*c\b", "llc", s)
        return " ".join(s.split())
    groups = {}
    for key, raw in (extractions or {}).items():
        if not str(key).split("#")[0] == "aecb":
            continue
        try:
            d = raw if isinstance(raw, dict) else json.loads(raw or "{}")
        except Exception:
            continue
        nm = ""
        for pt in d.get("parties") if isinstance(d.get("parties"), list) else []:
            if isinstance(pt, dict) and pt.get("name"):
                nm = str(pt["name"]).strip()
                break
        nm = nm or str(d.get("_subject") or "").strip() or str(d.get("_file") or key)
        g = groups.setdefault((norm(nm), str(d.get("_party") or "")), {"parts": [], "name": nm})
        g["parts"].append(d)
    rows = []
    for gk, g in groups.items():
        name, role, scores = g["name"], "", []
        active = defaults = bounced = None
        worst, adverse = "", set()
        for d in g["parts"]:
            role = role or str(d.get("_party") or "")
            sc = _aecb_num(d.get("credit_score"))
            if sc is not None and int(sc) not in scores:
                scores.append(int(sc))
            for attr in ("active_facilities", "defaults", "bounced_cheques"):
                v = _aecb_num(d.get(attr))
                if v is not None:
                    cur = {"active_facilities": active, "defaults": defaults, "bounced_cheques": bounced}[attr]
                    v = max(int(v), cur or 0)
                    if attr == "active_facilities":
                        active = v
                    elif attr == "defaults":
                        defaults = v
                    else:
                        bounced = v
            w = d.get("worst_delinquency_bucket")
            if w and _aecb_badness(w) >= _aecb_badness(worst):
                worst = str(w)
            for a in d.get("adverse_indicators") if isinstance(d.get("adverse_indicators"), list) else []:
                adverse.add(json.dumps(a, sort_keys=True, default=str)[:300])
        if not (name or active is not None or worst):
            continue
        rows.append({"party": name or "Not available", "role": role or "Not available",
                     "score": " / ".join(map(str, scores)) or "Not available",
                     "active": "Not available" if active is None else str(active),
                     "worst": worst or "Not available",
                     "bounced": "Not available" if bounced is None else str(bounced),
                     "adverse": str(len(adverse)), "_bad": _aecb_badness(worst)})
    order = {"borrower": 0, "coborrower": 1, "corp_guarantor": 2, "guarantor": 3}
    rows.sort(key=lambda r: (order.get(r["role"], 4), -r["_bad"], r["party"]))
    return rows


def render_aecb_by_party(rows: list) -> str:
    if not rows:
        return ""
    lines = ["", "## AECB Bureau Summary by Party", "",
             "One row per AECB report in the pack, each from its own report.", "",
             "| Party | Role | Score | Active facilities | Worst status | Bounced cheques | Adverse indicators |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        worst = r["worst"] if not r["_bad"] else "**" + r["worst"] + "**"
        role = {"borrower": "Borrower", "coborrower": "Co-borrower", "guarantor": "Guarantor",
                "corp_guarantor": "Corporate guarantor", "related": "Related party"}.get(r["role"], r["role"])
        lines.append(f"| {r['party']} | {role} | {r['score']} | {r['active']} | {worst} | "
                     f"{r['bounced']} | {r['adverse']} |")
    return "\n".join(lines) + "\n"


def render_aecb_analytics(rows: list) -> str:
    """Render the computed AECB analytics as a clearly-labelled report section.
    Returns an empty string when there is nothing to show."""
    if not rows:
        return ""
    lines = [
        "", "## AECB Bureau Analytics (computed)", "",
        "Calculated from the bureau figures in the documents. "
        "Every value below is a ratio or a count - no derived currency "
        "amount - and is provided for reviewer analysis alongside the verbatim "
        "figures cited above.", "",
        "| Metric | Value | Basis |",
        "| --- | --- | --- |",
    ]
    for r in rows:
        lines.append(f"| {r['label']} | {r['value']} | {r['basis']} |")
    return "\n".join(lines) + "\n"


def locate_figures(report: str, violations: list) -> list:
    """Where in the report each blocked figure was printed.

    The grounding gate names the offending numbers and nothing else, so a failed
    compose reads as "report contains unsourced figures: [61000000.0]" and the only
    way to learn what that figure was FOR is to sum candidate arrays from the pack
    until one matches. It was a receivables ageing total row every time. A figure
    without its sentence is not a diagnosis, so quote the line it sits on.

    Matching is on the digits, not the float: the report prints 'AED 61,000,000' and
    the violation carries 61000000.0, and neither spelling contains the other. Both
    the grouped and the plain form are tried, and the shorthand the report is allowed
    to use ('61 Mn') is not searched for - the gate works on the figures it parsed out
    of the text, so anything it flagged is present in one of these two spellings.
    """
    out, seen = [], []
    lines = report.splitlines()
    for v in violations:
        try:
            n = float(v)
        except (TypeError, ValueError):
            out.append(f"{v}: not a number, cannot be located")
            continue
        # An integral amount is written without a decimal tail; a genuine fraction
        # keeps it. 61000000.0 must be looked up as "61,000,000", not "61,000,000.0".
        whole = int(n)
        forms = ([f"{whole:,}", str(whole)] if n == whole
                 else [f"{n:,}", str(n), f"{whole:,}"])
        # Every line it is printed on: a figure in a table row AND its remark is two
        # places to correct, and naming only the first left the second standing
        # through every repair (UAT 10 Nov, Le Prisme 9745040: the PY CBRB limits).
        hits = []
        for ln in lines:
            if any(f in ln for f in forms) and ln.strip()[:220] not in hits:
                hits.append(ln.strip()[:220])
        if (f"{v}: ", hits) in seen:
            continue
        seen.append((f"{v}: ", hits))
        out.append(f"{v}: " + (" || ".join(hits) if hits
                               else "printed nowhere the line scan could find it, "
                                    "which usually means the gate normalised a "
                                    "spelling this scan does not reproduce"))
    return out


def unscale_thousands(report: str, violations: list) -> str:
    """The report with each blocked figure that is a whole thousand written as the
    thousands figure it was scaled from: 'AED 2,294,000' becomes "AED 2,294 ('000)".

    The composer keeps converting figures a document states in AED '000 into
    dirhams, and the gate rightly blocks the converted number. Restoring the
    printed figure is mechanical, so it is done here rather than asked of a model.
    It proves nothing by itself: the caller re-gates, and keeps this only if every
    figure then passes."""
    out = report
    for v in dict.fromkeys(violations or []):
        try:
            n = float(v)
        except (TypeError, ValueError):
            continue
        if n < 1000 or n != int(n) or int(n) % 1000:
            continue
        k = int(n) // 1000
        for form in (f"{int(n):,}", str(int(n))):
            out = re.sub(r"(AED\s*)?(?<![\d,.])" + re.escape(form) + r"(?![\d,]|\.\d)",
                         lambda m: (m.group(1) or "") + f"{k:,} ('000)", out)
    return out


def keep_thousands_unit(find: str, repl: str, violations: list) -> str:
    """A repair edit's replacement, with any thousands figure it wrote labelled as one.

    Asked to restore 'AED 2,294,000' to the data's figure, the model writes the
    digits back as '2,294' and drops both the currency and the unit, so the remark
    read "increased from 2,294 (PY) to AED 2,422,000 (CY)" - a prior year in
    thousands beside a current year in dirhams, which reads as a thousandfold jump
    (UAT 11 Nov, Le Prisme 9745040). Only edits that took a blocked whole-thousand
    figure out are touched, and only the thousands figure it was scaled from."""
    for v in dict.fromkeys(violations or []):
        try:
            n = float(v)
        except (TypeError, ValueError):
            continue
        if n < 1000 or n != int(n) or int(n) % 1000:
            continue
        big = (f"{int(n):,}", str(int(n)))
        if not any(b in find for b in big) or any(b in repl for b in big):
            continue
        k = int(n) // 1000
        aed = "AED " if re.search(r"AED\s*(?:" + "|".join(map(re.escape, big)) + ")", find) else ""
        for form in (f"{k:,}", str(k)):
            repl = re.sub(r"(AED\s*)?(?<![\d,.])" + re.escape(form)
                          + r"(?![\d,]|\.\d|\s*\('000\))",
                          lambda m: (m.group(1) or aed) + f"{k:,} ('000)", repl)
    return repl


def _warn(ctx, msg, **fields):
    """Log a warning through the runtime's logger, which has `info` and `error` and
    no `warn`.

    Calling ctx.logs.warn raises AttributeError - and every call site was on the
    grounding-repair path, whose FIRST statement it was. So a case whose compose
    tripped the gate did not get a repaired report and a logged warning: it crashed
    after the model had already written the report, retried to maxAttempts, and
    ended with no report at all. Measured on the Learnwell pack (LA-9226029): three
    compose attempts, three E_RUNTIME failures, "'_Logs' object has no attribute
    'warn'", report text present in the trace of all three.
    """
    ctx.logs.info("WARN: " + msg, **fields)


_MN_UNIT = r"(?:\s*(?:Mn|mn|MN|million|Million|M)\b)"


def _grounded_numbers(ctx) -> set:
    """Every number the gate counts as sourced in this run: the same scan of the
    same tool outputs check_grounding makes, so a restoration below can only put
    back a figure the gate will then accept."""
    try:
        from rya.guard import _all_numbers
        out = set()
        for o in ctx.guard._tool_outputs():
            out |= _all_numbers(o)
        return out
    except Exception:
        return set()


def _fmt_exact(g: float) -> str:
    return f"{int(g):,}" if g == int(g) else f"{g:,.2f}"


def restore_exact(report: str, violations: list, grounded: set) -> str:
    """The report with each blocked figure that is a rounding or rescaling of ONE
    sourced figure written as that sourced figure.

    The composer rounds in prose what it printed exactly in the table: the VAT
    quarter 'AED 2,586,198.43' came back as 'AED 2,586,198' and as 'AED 2.6 Mn',
    the in-house sales of 7.9 (millions) as 'AED 7,900,000' - and the gate blocked
    the report each time (UAT 13 Nov, Nebula 9377818-c2: six composes, no report).
    The model's repair then 'corrected' the right table cell and left the prose.
    Putting the exact figure back is mechanical, so it is done here. Only a figure
    with exactly one sourced candidate is touched; anything ambiguous is left for
    the gate to block. The caller re-gates."""
    out = report
    nums = sorted(g for g in (grounded or set()) if g > 0)
    for v in dict.fromkeys(violations or []):
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if v >= 1000 and v == int(v):
            # Whole dirhams of a figure the data states with fils.
            c = {g for g in nums if g != int(g) and abs(g - v) < 1}
            if len(c) == 1:
                g = c.pop()
                for form in (f"{int(v):,}", str(int(v))):
                    out = re.sub(r"(?<![\d,.])" + re.escape(form) + r"(?![\d,]|\.\d)",
                                 _fmt_exact(g), out)
                continue
            # Millions in the data, printed in full ('7.9' -> 'AED 7,900,000').
            m = v / 1e6
            if v >= 1e6 and round(m, 3) == m and m in set(nums):
                short = (f"{m:g}") + " Mn"
                for form in (f"{int(v):,}", str(int(v))):
                    out = re.sub(r"(?<![\d,.])" + re.escape(form) + r"(?![\d,]|\.\d)", short, out)
            continue
        if v < 1000:
            # 'AED 2.6 Mn' for a sourced 2,586,198.43.
            txt = repr(v).rstrip("0").rstrip(".") if v != int(v) else str(int(v))
            d = len(txt.split(".")[1]) if "." in txt else 0
            c = {g for g in nums if g >= 100000 and round(g / 1e6, d) == v}
            if len(c) != 1:
                continue
            g = c.pop()
            out = re.sub(r"(AED\s*)" + re.escape(txt) + r"(?![\d,]|\.\d)" + _MN_UNIT,
                         lambda mm: mm.group(1) + _fmt_exact(g), out)
    return out


GROUNDING_MASK = "[figure removed - not in the documents]"


def mask_unsourced(report: str, violations: list, limit: int = 6) -> str:
    """The report with each money figure the gate still blocks replaced by a
    visible marker - or the report unchanged when more than `limit` figures are
    blocked, because then the report itself is unreliable, not a few phrases.

    Three stray numbers in an eighteen-thousand-character report were throwing the
    whole report away; the RM then had nothing to review. The gate's promise is
    that no unsourced figure is shown, and this keeps it: the figure is gone and the
    reviewer can see that something was taken out and where."""
    bad = set()
    for v in violations or []:
        try:
            bad.add(float(v))
        except (TypeError, ValueError):
            pass
    if not bad or len(bad) > limit:
        return report
    money = re.compile(
        r"(?:\b(?:AED|USD|EUR|GBP|INR)\s?(\d[\d,]*(?:\.\d+)?)" + _MN_UNIT + r"?)"
        r"|(?:\b(\d[\d,]*(?:\.\d+)?)\s?(?:AED|USD|EUR|GBP|INR)\b)"
        r"|(?:[$€£₹]\s?(\d[\d,]*(?:\.\d+)?))")

    def sub(m):
        n = next(g for g in m.groups() if g)
        try:
            return GROUNDING_MASK if float(n.replace(",", "")) in bad else m.group(0)
        except ValueError:
            return m.group(0)
    return money.sub(sub, report)


def settle_grounding(ctx, report: str, verdict: dict):
    """Last step before a blocked report is thrown away: put back exact figures,
    then take out what is still unsourced. Returns (report, verdict); the verdict is
    the gate's own, so a report this cannot clear still fails."""
    v = verdict.get("violations") or []
    fixed = restore_exact(report, v, _grounded_numbers(ctx))
    again = ctx.guard.check_grounding(fixed) if fixed != report else verdict
    if again.get("ok"):
        ctx.logs.info("grounding exact figures restored", ok=True)
        return fixed, again
    masked = mask_unsourced(fixed, again.get("violations") or [])
    if masked == fixed:
        return report, verdict
    final = ctx.guard.check_grounding(masked)
    if final.get("ok"):
        _warn(ctx, "grounding: unsourced figures removed from the report",
              removed=sorted(set(again.get("violations") or [])),
              printedOn=locate_figures(fixed, again.get("violations") or []))
        return masked, final
    return report, verdict


async def repair_grounding(ctx, report: str, verdict: dict, data: dict):
    """Correct the figures the gate blocked, and re-gate. Returns (report, verdict).

    The gate is right and the composer keeps being wrong in the same two ways: it
    prints a total row for a table that has no total field, and now and then it
    states a figure the data does not hold at all - the Glazier run printed 'VAT
    Sales AED 8.93 Mn' where the questionnaire says 42.29. Both are already
    prohibited in the compose prompt at length, and the prohibition is not enough,
    so the whole report was being thrown away over three numbers in an
    eighteen-thousand-character document that was otherwise correctly cited.

    A retry is not a fix here: the job's three attempts each re-compose from the
    same prompt and hit the same instruction the model just ignored. This asks
    instead for a list of exact string edits, and applies them in Python. That
    split matters. The model decides what a figure should say, because that needs
    the data; the substitution is mechanical, so a repair cannot quietly rewrite a
    sentence, drop a section, or lose a citation while it is in there. An edit
    whose `find` is not present verbatim is discarded rather than guessed at.

    Nothing here weakens the gate. The repaired text goes back through
    check_grounding and the caller still hard-fails on the verdict it returns; a
    repair that does not satisfy the gate changes nothing except that the log now
    says what was attempted.
    """
    where = locate_figures(report, verdict.get("violations") or [])
    _warn(ctx, "grounding gate blocked figures, attempting repair",
          violations=verdict.get("violations"), printedOn=where)
    # The usual block is a figure stated in AED '000 and printed in dirhams. Put
    # back mechanically, it reads the same on every line it was printed on; the
    # model's version of the same fix dropped the unit on some of them.
    scaled = unscale_thousands(report, verdict.get("violations") or [])
    if scaled != report:
        first = ctx.guard.check_grounding(scaled)
        if first.get("ok"):
            ctx.logs.info("grounding thousands restored", ok=True, remaining=[])
            return scaled, first
    # A rounded or rescaled sourced figure is put back exactly before the model is
    # asked: left to the model, it edited the correct table cell instead (Nebula).
    exact = restore_exact(report, verdict.get("violations") or [], _grounded_numbers(ctx))
    if exact != report:
        first = ctx.guard.check_grounding(exact)
        if first.get("ok"):
            ctx.logs.info("grounding exact figures restored", ok=True, remaining=[])
            return exact, first
        report, verdict = exact, first
    try:
        fix = await ctx.llm.respond(
            route="compose",
            system="You are correcting a credit report that was rejected because it "
                   "prints figures that do not appear in the source data. For EACH "
                   "blocked figure, decide which of two things happened and emit one "
                   "edit. (a) It is a total or subtotal you calculated by adding up "
                   "rows: the data has no such field, so the total cell must read "
                   "'Not available' - or delete the whole total row. (b) It is a "
                   "field value you stated wrongly (wrong digits, converted scale, "
                   "rounded): find that field in `data` and use its value VERBATIM "
                   "with the same digits and scale the data uses. If you cannot find "
                   "the figure in `data` at all, replace it with 'Not available' - "
                   "never keep a figure the data does not state, and never invent a "
                   "different one. Return JSON {\"edits\": [{\"find\": \"...\", "
                   "\"replace\": \"...\", \"why\": \"...\"}]} where `find` is copied "
                   "EXACTLY from the report - a whole table row, or the smallest "
                   "unique fragment containing the figure - and `replace` is that same "
                   "text with only the figure changed. `replace` may be an empty "
                   "string to delete a row entirely. Change NOTHING else: no "
                   "rewording, no citations removed, no sections touched.",
            input={"blockedFigures": verdict.get("violations"),
                   "printedOn": where, "report": report, "data": data},
            schema={"type": "object", "properties": {"edits": {
                "type": "array", "items": {
                    "type": "object",
                    "properties": {"find": {"type": "string"},
                                   "replace": {"type": "string"},
                                   "why": {"type": "string"}},
                    "required": ["find", "replace"]}}},
                "required": ["edits"]},
        )
        edits = (fix.json or {}).get("edits") or []
    except Exception as exc:  # a failed repair must not mask the gate's verdict
        _warn(ctx, "grounding repair could not be obtained", error=str(exc))
        return report, verdict

    out, applied, missed = report, [], []
    for e in edits if isinstance(edits, list) else []:
        if not isinstance(e, dict):
            continue
        find, repl = str(e.get("find") or ""), str(e.get("replace") or "")
        # An edit that changes nothing is a model agreeing with itself: on Le Prisme the
        # first pass returned the blocked sentence unchanged, as 'verbatim in the data'.
        if find == repl:
            missed.append(find[:120])
            continue
        if not find or find not in out:
            missed.append(find[:120])
            continue
        repl = keep_thousands_unit(find, repl, verdict.get("violations") or [])
        out = out.replace(find, repl)
        applied.append({"find": find[:160], "replace": repl[:160],
                        "why": str(e.get("why") or "")[:160]})
    # Deleting a table row leaves the blank line it sat on.
    out = re.sub(r"\n{3,}", "\n\n", out)

    # A repair that removes a large part of the report has stopped being a repair.
    # The gate cannot catch that: text that is gone cannot carry a bad figure, so a
    # gutted report passes. Length is the check, and the original's verdict is what
    # gets returned - a blocked report is recoverable, a silently truncated one is
    # what a reviewer signs.
    if len(out) < len(report) * 0.9:
        _warn(ctx, "grounding repair rejected: it removed too much of the report",
              before=len(report), after=len(out), edits=applied)
        return report, verdict

    again = ctx.guard.check_grounding(out)
    ctx.logs.info("grounding repair applied", ok=again.get("ok"),
                  applied=applied, notFoundInReport=missed,
                  remaining=again.get("violations"))
    if not again.get("ok"):
        # What is left is most often a thousands figure the composer scaled up.
        scaled = unscale_thousands(out, again.get("violations") or [])
        if scaled != out:
            third = ctx.guard.check_grounding(scaled)
            ctx.logs.info("grounding thousands restored", ok=third.get("ok"),
                          remaining=third.get("violations"))
            if third.get("ok"):
                return scaled, third
    return (out, again) if again.get("ok") else (report, verdict)


def explain_divergence(seen: list, scales: dict) -> str:
    """Why two documents report different numbers for the same measure.

    `seen` is [(docType, field, value), ...] with at least two entries; `scales` is
    docType -> the `_scale_note` the extractor returned for that document.

    Do NOT assert a single cause where the data cannot distinguish one: two figures
    may differ because of the reporting PERIOD (interim vs audited FYE) or the
    reporting SCOPE (a single entity vs the consolidated group). A large gap points
    to scope, a small one to period, and the reviewer confirms which.

    But a ratio sitting on a power of a thousand is neither, and must not be reported
    as either. Two documents describing the same company do not differ by a factor of
    exactly 1000 because one consolidates the group; they differ by that factor
    because one was read against the wrong scale - an "AED 000" heading applied to a
    page that has none, or missed on a page that has one. It happened on this pack:
    the spread reported revenue of 836,360,000 and the audited financials
    850,153,871,000 for the same customer, and the reviewer was sent to check the
    entity scope. Naming it as a unit error sends them to the page where the answer
    is. The band is loose either side of the power of a thousand because the two
    figures are usually also different periods, so the ratio lands near it, not on it.

    Extracted from compose_report so it can be tested against a table of ratios
    instead of by reading it and believing it.
    """
    lo = min(n for _, _, n in seen)
    hi = max(n for _, _, n in seen)
    ratio = (hi / lo) if lo else 0
    # One document reporting zero against another reporting a figure is not a small
    # gap, but the ratio is undefined so it used to fall through to "the values are
    # close, which usually means a different reporting PERIOD" - the most reassuring
    # of the three messages, for the least comparable pair.
    if not lo and hi:
        return ("one document reports zero and the other reports a figure, so the two "
                "cannot be reconciled as a period or scope difference: check whether "
                "the zero is a real nil balance or a field the extractor could not "
                "read on the page")
    scaled = next((p for p in (1000, 1000000)
                   if ratio and 0.8 * p <= ratio <= 1.25 * p), None)
    if not scaled:
        return ("the values differ by more than 2x, which usually means a "
                "different reporting SCOPE (single entity vs consolidated group)"
                if ratio >= 2 else
                "the values are close, which usually means a different "
                "reporting PERIOD (interim vs audited FYE)")
    # Quote the scale each document reported, where it reported one. Telling a
    # reviewer to go and check the scale is weaker than showing them that one
    # document said "AED 000, balance sheet column heading" and the other said "no
    # scale stated" - that pair names the page to open and the figure to distrust.
    said = "; ".join(f"{dt} read the scale as \"{scales[dt]}\""
                     for dt, _, _ in seen if scales.get(dt))
    return ("the values differ by close to " + f"{scaled:,}" + "x, which is a "
            "UNIT SCALE error and not a real difference: one figure has been read "
            "against a thousands/millions heading the other does not carry. Check "
            "the scale printed on each source page before relying on either"
            + (" - " + said if said else
               " (neither extraction reported the scale it read, so both are "
               "suspect until a reviewer opens the pages)"))


#: Reports that are each about ONE party. Several parties' copies of these in one
#: pack are different reports, not versions of one.
_PARTY_SCOPED = ("aecb", "cbrb", "screening", "rb5", "aloc", "networth", "corporate_tax")
_ROLE_ORDER = {"borrower": 0, "coborrower": 1, "corp_guarantor": 2, "guarantor": 3, "related": 4}


def _part_subject(d: dict) -> str:
    """The party one extracted part is about, as it names it ('' when it does not)."""
    if not isinstance(d, dict):
        return ""
    for pt in d.get("parties") if isinstance(d.get("parties"), list) else []:
        if isinstance(pt, dict) and pt.get("name"):
            return str(pt["name"]).strip()
    for k in ("subject_name", "customer_name", "company_name", "name", "_subject"):
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _party_groups(doc_type: str, parts: list) -> list:
    """[((role, subject), parts)] for a party-scoped type that holds more than one
    party's report, borrower first; [] (merge as one) otherwise.

    Every part's `_party` was dropped as pipeline metadata before the merge, so the
    borrower's, the co-borrower's and each guarantor's AECB/CBRB/screening became one
    document: their scores, statuses and alerts were printed as CONFLICT - REVIEW
    REQUIRED, and only one party's value of each field reached the report (UAT 16-17
    Nov: Nebula's own three internal-list alerts dropped, four parties' scores shown
    as one conflict; the same in six of nine reports)."""
    if doc_type not in _PARTY_SCOPED or len(parts) < 2:
        return []
    def norm(s):
        s = re.sub(r"[^a-z0-9 ]", " ", str(s or "").lower())
        s = re.sub(r"\bl\s*l\s*c\b", "llc", s)
        return " ".join(t for t in s.split() if t not in ("llc", "the", "co", "fzc", "fze", "fzco", "est"))
    groups: dict = {}
    names: dict = {}
    for pt in parts:
        role = str(pt.get("party") or "")
        key = (role, norm(pt.get("subject")))
        names.setdefault(key, str(pt.get("subject") or ""))
        groups.setdefault(key, []).append(pt)
    # A part that names nobody joins the one group of its role, when there is one.
    for key in [k for k in groups if not k[1]]:
        same = [k for k in groups if k[0] == key[0] and k[1]]
        if len(same) == 1:
            groups[same[0]].extend(groups.pop(key))
    if len(groups) < 2:
        return []
    order = sorted(groups, key=lambda k: (_ROLE_ORDER.get(k[0], 5), k[1]))
    return [((k[0], names[k]), groups[k]) for k in order]


_CLEAR_RE = re.compile(r"^(n|no|nil|none|not listed|no hit|no hits|no match|no matches|clear|cleared|"
                       r"negated|not blacklisted|no record.*|no data found|not found|search results \(no rows returned\).*)$", re.I)


def screening_alerts(extractions: dict) -> list:
    """Every sanctions / OFAC / Firco / blacklist result that is not a clear, per party.

    The screening table read one merged 'screening' record, while the OFAC/Firco
    results sit in each party's CBRB report (ofac_status_description and
    ofac_match_details), so it printed 'FIRCO / Sanctions: Not available' over a pack
    holding three pending internal-list alerts on the company and a WCO match on a
    partner (UAT 17 Nov, Nebula 9377818-c2; Pole Star's OFAC SDN match the same).
    Rows are the documents' own words; nothing is judged here except clear or not."""
    rows, seen = [], set()

    def add(party, role, check, status, details):
        party = str(party or "Not available").strip()
        status = str(status or "").strip()
        details = str(details or "").strip()
        if not status and not details:
            return
        if _CLEAR_RE.match(status) and not details:
            return
        key = (re.sub(r"[^a-z0-9]", "", party.lower()), check, details.lower()[:200] or status.lower())
        if key in seen:
            return
        seen.add(key)
        s = (status + " " + details).lower()
        is_open = not re.search(r"negat|cleared|not a match|false positive", s)
        rows.append({"party": party, "role": role or "Not available", "check": check,
                     "status": status or "Not stated", "details": details or "Not stated",
                     "open": is_open})

    for key, raw in sorted((extractions or {}).items()):
        dt = str(key).split("#")[0]
        try:
            d = raw if isinstance(raw, dict) else json.loads(raw or "{}")
        except Exception:
            continue
        role = str(d.get("_party") or "")
        if dt == "cbrb":
            st, det = d.get("ofac_status_description"), d.get("ofac_match_details")
            if st or det:
                if not (st and _CLEAR_RE.match(str(st).strip()) and not det):
                    add(d.get("subject_name") or _part_subject(d), role, "OFAC / Firco (CBRB)", st, det)
        elif dt == "screening":
            for fld, label in (("firco_status", "Firco"), ("sanctions_status", "Sanctions"),
                               ("world_check_status", "World-Check")):
                v = d.get(fld)
                if isinstance(v, str) and v.strip() and not _CLEAR_RE.match(v.strip()):
                    add(_part_subject(d), role, label, v, "")
            for pt in d.get("parties") if isinstance(d.get("parties"), list) else []:
                if not isinstance(pt, dict):
                    continue
                bl = pt.get("blacklist")
                if isinstance(bl, str) and bl.strip() and not _CLEAR_RE.match(bl.strip()):
                    why = "; ".join(str(x) for x in (pt.get("blacklist_reason"), pt.get("negation_reason")) if x)
                    add(pt.get("name"), role, "Blacklist", bl, why)
    rows.sort(key=lambda r: (not r["open"], _ROLE_ORDER.get(r["role"], 5), r["party"]))
    return rows


def place_screening_alerts(report: str, rows: list) -> str:
    """The report with the alerts table under its Dedupe / Screening table, and that
    table's FIRCO / Sanctions and Overall Result cells filled where the model left
    them 'Not available'. Unchanged when there is no alert."""
    if not rows:
        return report
    cell = lambda s: str(s).replace("|", "/").replace("\n", " ").strip()
    roles = {"borrower": "Borrower", "coborrower": "Co-borrower", "guarantor": "Guarantor",
             "corp_guarantor": "Corporate guarantor", "related": "Related party"}
    lines = ["", "### Sanctions / Blacklist Alerts by Party", "",
             "| Party | Role | Check | Status | Alert details |", "| --- | --- | --- | --- | --- |"]
    for r in rows:
        st = ("**" + cell(r["status"]) + "**") if r["open"] else cell(r["status"])
        lines.append(f"| {cell(r['party'])} | {roles.get(r['role'], cell(r['role']))} | {cell(r['check'])} | "
                     f"{st} | {cell(r['details'])[:400]} |")
    table = "\n".join(lines) + "\n"
    opened = [r for r in rows if r["open"]]
    names = list(dict.fromkeys(cell(r["party"]) for r in opened))
    summary = (f"{len(opened)} open alert(s) on {', '.join(names)} - see the alerts table below"
               if opened else "No open alert - see the alerts table below")
    out = report
    for label in ("FIRCO / Sanctions", "Overall Result"):
        out = re.sub(r"(\|\s*" + re.escape(label) + r"\s*\|)\s*Not available\s*\|",
                     lambda m: m.group(1) + " " + (summary if label == "FIRCO / Sanctions" else
                                                    ("Open alerts on " + ", ".join(names) +
                                                     " - to be cleared before approval") if opened
                                                    else summary) + " |", out, count=1)
    h = re.search(r"^#{2,3} [^\n]*Dedupe / Screening Checks[^\n]*$", out, re.M)
    if not h:
        return out.rstrip("\n") + "\n" + table
    # After the section's first table: the first blank line that follows a table row.
    rest = out[h.end():]
    m = re.search(r"(\n\|[^\n]*)+\n", rest)
    at = h.end() + (m.end() if m else 0)
    return out[:at] + table + out[at:]


# Fields whose disagreeing values across screening documents are not a conflict.
# Every 'clear' answer means the same thing however it is worded ("Not listed",
# "N", "Search Results (no rows returned)"); separate checks run by different
# people on different days have one checker and one date each, not a dispute
# (UAT 17 Nov, Nebula 9377818-c2: Blacklist, Screened by and Screening Date all
# printed CONFLICT - REVIEW REQUIRED over three clean results).
_SCREEN_STATUS_FIELDS = ("firco_status", "sanctions_status", "world_check_status",
                         "dedupe_status", "blacklist_status", "emcr_status", "aloc_status",
                         "probe_status", "google_web_check", "adverse_media_status",
                         "legal_cases_status", "rb5_checks_status", "overall_screening_result")


_SOFT_CLEAR_RE = re.compile(r"^(n\b(?![-\w])|no (matching|records?|match(es)?|hits?|results?|alerts?)\b|"
                            r"black ?listed flag\s*[:=]?\s*n\b|(search results\W*)?\(?no rows returned)", re.I)


def _is_clear(t: str) -> bool:
    t = str(t).strip()
    return bool(_CLEAR_RE.match(t) or _SOFT_CLEAR_RE.match(t))


def _screen_day(t: str):
    """A screening date as printed, with or without a time or a spelled-out month."""
    t = str(t).strip()
    d = _pla_day(t) or _pla_day(t.split()[0] if t else t)
    if d:
        return d
    m = re.match(r"(\d{1,2})\s+([A-Za-z]{3})[A-Za-z]*,?\s+(\d{4})", t)
    return _pla_day(f"{m.group(1)}-{m.group(2)}-{m.group(3)}") if m else None


# The papers that state a tax return's figures, per document type. A payment slip or a
# receipt filed with the returns prints its own period and TRN - last year's CT payment,
# the CT receipt among the VAT returns - and merged beside the return it turned the
# report's 'FY Dec-2025' into 'FY Dec-2024' and gave the VAT group the corporate-tax TRN
# (UAT 19 Nov, LA-9007889-c3).
_RETURN_FIGURES = {"corporate_tax": ("sales_aed", "net_profit_aed", "taxable_income_aed"),
                   "corporate_tax_coborrower": ("sales_aed", "net_profit_aed", "taxable_income_aed"),
                   "vat_returns": ("quarters",)}


def drop_side_paper_ids(by_doc: dict) -> dict:
    """by_doc with `tax_period` and `trn` taken off the parts of a tax type that state
    none of its figures, where another part of that type does. Parts are copied, never
    edited in place."""
    for dt, figs in _RETURN_FIGURES.items():
        parts = by_doc.get(dt) or []
        has = lambda pt: any((pt.get("data") or {}).get(f) not in (None, "", [], {}) for f in figs)
        if not any(has(pt) for pt in parts):
            continue
        by_doc[dt] = [pt if has(pt) or not isinstance(pt.get("data"), dict) else
                      {**pt, "data": {k: v for k, v in pt["data"].items() if k not in ("tax_period", "trn")}}
                      for pt in parts]
    return by_doc


def settle_soft_conflicts(doc_type: str, m: dict) -> dict:
    """merge_extractions' result with the screening pack's false conflicts settled.

    A status field whose values are all clears keeps the first and is no conflict;
    screened_by lists every checker; screening_date keeps the latest date. A clear
    against a hit, or two different hits, stays a conflict."""
    if doc_type != "screening" or not m.get("conflicts"):
        return m
    keep = []
    for c in m["conflicts"]:
        fld = c.get("field")
        vals = [v.get("value") for v in (c.get("values") or [])]
        txt = [str(v).strip() for v in vals if v is not None and str(v).strip()]
        if fld in _SCREEN_STATUS_FIELDS and txt and all(_is_clear(t) for t in txt):
            continue
        if fld == "screened_by" and txt:
            m["fields"][fld]["value"] = "; ".join(dict.fromkeys(txt))
            continue
        if fld == "screening_date" and txt:
            days = [(_screen_day(t), t) for t in txt]
            if all(d for d, _ in days):
                m["fields"][fld]["value"] = max(days)[1]
                continue
        keep.append(c)
    m["conflicts"] = keep
    return m


def expired_items(extractions: dict, today=None) -> list:
    """Trade licences, credit limits and tenancy contracts whose LATEST expiry in
    the pack is before today - rows {item, party, expiry, file, days}.

    A renewed licence beside its old copy is not expired, so each licence (by
    number, else holder) and the limit are judged on the latest date the pack
    prints. The limit is the CMR's Limit Expiry Date, else the prior LA's."""
    from datetime import datetime, timezone
    today = today or datetime.now(timezone.utc).date()
    lic, lim_cmr, lim_pla, ten = {}, [], [], {}

    def note(store, key, item, party, raw, fname):
        d = _pla_day(raw)
        if not d:
            return
        cur = store.get(key)
        if not cur or d > cur["d"]:
            store[key] = {"d": d, "item": item, "party": party, "raw": str(raw), "file": fname}

    for key, data in (extractions or {}).items():
        if not isinstance(data, dict):
            continue
        dt = key.split("#")[0]
        fname = str(data.get("_file") or "")
        if dt in ("id", "trade_licence"):
            ents = list(data.get("entities") or [])
            if data.get("license_expiry_date"):
                ents.append({"name": data.get("legal_entity_name"),
                             "trade_license_number": data.get("trade_license_number"),
                             "license_expiry_date": data.get("license_expiry_date")})
            for e in ents:
                if not isinstance(e, dict) or not e.get("license_expiry_date"):
                    continue
                name = str(e.get("name") or "").strip()
                num = re.sub(r"\W", "", str(e.get("trade_license_number") or "")).lower()
                k = num or re.sub(r"[^a-z0-9]", "", name.lower())
                if not k:
                    continue
                note(lic, k, "Trade licence" + (f" {e.get('trade_license_number')}" if num else ""),
                     name or "Not available", e["license_expiry_date"], fname)
        elif dt == "cmr" and data.get("limit_expiry_date"):
            lim_cmr.append((data["limit_expiry_date"], str(data.get("customer_name") or ""), fname))
        elif dt == "la_prior" and data.get("current_expiry_date"):
            lim_pla.append((data["current_expiry_date"], str(data.get("customer_name") or ""), fname))
        elif dt == "tenancy_contract" and data.get("expiry_date"):
            note(ten, "t" + str(data.get("expiry_date")), "Tenancy contract",
                 str(data.get("tenant_name") or data.get("tenant") or "Not available"),
                 data["expiry_date"], fname)
    out = []
    lim = {}
    for raw, who, fname in (lim_cmr or lim_pla):
        note(lim, "limit", "Credit limit (Limit Expiry Date)", who or "Borrower", raw, fname)
    # A tenancy renewed in the pack is the later contract; only the latest counts.
    if ten:
        last = max(ten.values(), key=lambda r: r["d"])
        ten = {"t": last}
    for store in (lim, lic, ten):
        for r in store.values():
            if r["d"] < today:
                out.append({"item": r["item"], "party": r["party"], "expiry": r["raw"],
                            "file": r["file"], "days": (today - r["d"]).days})
    return out


def place_expired_items(report: str, rows: list, today=None) -> str:
    """The report with an 'Expired Documents and Limits' table at the end of the
    facility structure section (else after the first table's block). Unchanged when
    nothing expired."""
    if not rows:
        return report
    from datetime import datetime, timezone
    today = today or datetime.now(timezone.utc).date()
    cell = lambda s: str(s).replace("|", "/").replace("\n", " ").strip()
    lines = ["", "### Expired Documents and Limits", "",
             f"Past expiry on {today.strftime('%d-%b-%Y')}. A renewed licence or a limit extension should be on file before approval.", "",
             "| Item | Party | Expiry date | Expired | Source |", "| --- | --- | --- | --- | --- |"]
    for r in rows:
        src = f"[source: {cell(r['file'])}]" if r.get("file") else ""
        lines.append(f"| {cell(r['item'])} | {cell(r['party'])} | **{cell(r['expiry'])}** | "
                     f"{r['days']} days ago | {src} |")
    table = "\n".join(lines) + "\n"
    h = re.search(r"^#{2,3} [^\n]*Facility Structure[^\n]*$", report, re.M | re.I)
    # Placed before the next heading, not straight under the table rows: the
    # table's own [source: ...] line and the Enhancement / Cash Margin lines that
    # follow it belong to the facility table, and an insert under the last row
    # left them reading as the expired table's (UAT 18 Nov, Nebula 9377818-c2).
    def _before_next_heading(start):
        n = re.search(r"^#{1,3} ", report[start:], re.M)
        if not n:
            return report.rstrip("\n") + "\n" + table
        at = start + n.start()
        return report[:at].rstrip("\n") + "\n" + table + "\n" + report[at:]
    if h:
        return _before_next_heading(h.end())
    # Else after the report's first table (its header / identification block).
    m = re.search(r"(^\|[^\n]*\n)+", report, re.M)
    if m:
        return _before_next_heading(m.end())
    return report.rstrip("\n") + "\n" + table


# Report rows the model left 'Not available' although last year's LA prints the
# value (UAT 17 Nov review: Approved Clean Exposure (Existing), Previous Year LA
# Ref #, Current Pricing and Islamic / Conventional blank on cases whose prior LA
# carries each). Existing / previous-year rows only - a proposed figure is this
# year's decision and stays the analyst's.
_PRIOR_LA_ROWS = (
    (r"(approved|existing|current) clean( exposure| limits?)?( \(existing\))?( \(aed\))?", "approved_clean_exposure_aed", "aed"),
    (r"(approved|existing|current) security( exposure| limits?)?( \(existing\))?( \(aed\))?", "approved_security_aed", "aed"),
    (r"(previous|prior|py) (year )?la ref(erence)?( no\.?| #| number)?", "la_reference_no", "t"),
    (r"(current|existing) pricing", "pricing_current", "t"),
    (r"islamic ?/ ?conventional", "islamic_or_conventional", "t"),
    (r"banking relation(ship)? since", "banking_relation_since", "t"),
    (r"borrowing relation(ship)? since", "borrowing_relation_since", "t"),
    (r"(effective )?lob since", "effective_lob_since", "t"),
    (r"(limit expiry date \(existing\)|(current|existing) limit expiry( date)?)", "current_expiry_date", "t"),
)


# The model sometimes cites a stand-in for the file it did not name -
# "AECB Credit Report (aecb docType).credit_score" - and that citation opens
# nothing (UAT 18 Nov review: 56 of them in 2392501, 14 in Nebula).
_DOCTYPE_STANDIN = re.compile(r"\(([a-z0-9_]+?)[ _]docType\)(?:\.([A-Za-z0-9_]+))?(\s*@\s*(p\d+-\d+))?")


def fix_standin_sources(report: str, parts_by_doc: dict) -> str:
    """Each '(<docType> docType)' in a citation replaced by the real file: the one
    file of that type, else the one file whose read holds the cited field at the
    cited pages (or anywhere, when no pages are cited). Left as it is when that
    does not settle it - with seven CBRB files holding the same field, naming the
    first would cite one party's report for another's line."""
    def _files(dt):
        out = []
        for pt in parts_by_doc.get(dt) or []:
            f = pt.get("file")
            if f and f not in out:
                out.append(f)
        return out

    def _sub(m):
        dt, field, at, pages = m.group(1), m.group(2), m.group(3) or "", m.group(4)
        files = _files(dt)
        pick = files[0] if len(files) == 1 else None
        if pick is None and field and len(files) > 1:
            held, held_at = [], []
            for pt in parts_by_doc.get(dt) or []:
                v = (pt.get("data") or {}).get(field)
                if v in (None, "", [], {}):
                    continue
                if pt.get("file") not in held:
                    held.append(pt.get("file"))
                if pages and pt.get("source") == pages and pt.get("file") not in held_at:
                    held_at.append(pt.get("file"))
            if len(held_at) == 1:
                pick = held_at[0]
            elif len(held) == 1:
                pick = held[0]
        if not pick:
            return m.group(0)
        return f"({pick})" + (f".{field}" if field else "") + at
    return _DOCTYPE_STANDIN.sub(_sub, report)


def fill_prior_la(report: str, prior: dict, files: dict, conflicted: set = frozenset()) -> str:
    """'| <row> | Not available |' filled from the prior LA's own value, cited."""
    if not prior:
        return report

    def val(fld, kind):
        v = prior.get(fld)
        if v in (None, "", [], {}) or f"la_prior.{fld}" in conflicted:
            return None
        if kind == "aed":
            try:
                return f"{float(v):,.0f}"
            except (TypeError, ValueError):
                return None
        s = str(v).strip()
        return None if s.lower() in ("na", "n/a", "nil", "not available") else s

    def sub(m):
        label = m.group(2).strip()
        for rx, fld, kind in _PRIOR_LA_ROWS:
            if re.fullmatch(rx, label, re.I):
                v = val(fld, kind)
                if v is None:
                    return m.group(0)
                f = files.get(fld)
                src = f"Prior Year Approved LA ({f}).{fld}" if f else f"Prior Year Approved LA.{fld}"
                return f"{m.group(1)} {v} [source: {src}] |"
        return m.group(0)

    return re.sub(r"^(\|\s*\**([^|*\n]+?)\**\s*\|)\s*Not available\s*\|(?=\s*$)", sub, report, flags=re.M)


def filter_to_schema(extractions: dict, schema: dict) -> dict:
    """Step 6, deterministic: keep only fields the reference report needs.
    Matching is fuzzy-by-name (schema field names vs extraction keys); if the
    schema derivation produced nothing usable, keep everything."""
    wanted = {f.lower().replace(" ", "_") for s in (schema or {}).get("sections", [])
              for f in (s.get("fields") or []) if isinstance(f, str)}
    if not wanted:
        return extractions
    out = {}
    for doc_type, data in extractions.items():
        if not isinstance(data, dict):
            out[doc_type] = data
            continue
        if _is_custom_doc_type(doc_type):
            out[doc_type] = data
            continue
        # The screening pack IS the Dedupe/Screening section - its status fields
        # (firco_status, blacklist_status, ...) rarely substring-match the
        # reference report's labels ("FIRCO Checks", "Blacklist"), so keep the
        # whole pack rather than let the fuzzy filter drop individual checks.
        if doc_type == "screening":
            out[doc_type] = data
            continue
        kept = {k: v for k, v in data.items()
                if isinstance(v, (list, dict))  # structured tables (facilities,
                                                 # borrowers, shareholders) are
                                                 # always kept - their key names
                                                 # rarely match a schema label
                or any(w in k.lower() or k.lower() in w for w in wanted)}
        out[doc_type] = kept or data  # never filter a document to nothing
    return out


def _obligor_name(extractions: dict, cif: str) -> str:
    """The obligor's legal name as the documents state it, or '' if none of them do.

    term_sheet.borrowers is the authority - the compose prompt already treats it as
    overriding the id document, which can be stale - and where a group is borrowing it
    carries a CIF per entity, so the case's own CIF picks the right row rather than
    whichever came first. Ali Baba's term sheet lists two entities and only the CIF
    tells them apart. Falls back to the structure sheet's and questionnaire's
    customer_name, then a legal_entity_name, then the first segment of a comma-joined
    borrower_name. Never invents one: a case whose documents do not name the customer
    keeps saying so.
    """
    want = str(cif or "").strip().lstrip("0")
    first = ""
    # The structure sheet is the bank's own proposal and its customer_name IS the
    # obligor the facility is filed under. It outranks the term sheet's CIF match:
    # on the ARAB pack the case was opened under a co-borrower's CIF (A E GROUP),
    # so the CIF row match crowned the co-borrower while every structure sheet in
    # the pack says A R A B EXHIBITIONS. What the bank proposes for, the case is.
    for _k, data in sorted((extractions or {}).items()):
        if not str(_k).startswith("structure") or not isinstance(data, dict):
            continue
        v = data.get("customer_name")
        if isinstance(v, str) and v.strip():
            return v.strip()
    # Sorted by unit key: dict order is extraction-completion order, and on the ARAB
    # pack term_sheet#part3 (a later page whose table leads with a co-borrower) came
    # back before part0, so the case was titled after A E GROUP. part0 is the term
    # sheet's own first page and its first borrower row is the obligor.
    for _k, data in sorted((extractions or {}).items()):
        if not isinstance(data, dict) or not isinstance(data.get("borrowers"), list):
            continue
        for r in data["borrowers"]:
            if not isinstance(r, dict):
                continue
            nm = str(r.get("name") or "").strip()
            if not nm:
                continue
            if want and str(r.get("cif") or "").strip().lstrip("0") == want:
                return nm
            first = first or nm
    if first:
        return first
    # No borrowers table anywhere (no term sheet in the pack). A group pack holds
    # licences and IDs for SEVERAL entities, so scanning units in dictionary order
    # crowns whichever entity's licence sorts first - Ali Baba's pack was titled
    # after ABST, a related party, because 'id#part0' happened to be ABST's trade
    # licence. Read documents in order of how authoritative they are about WHO the
    # renewal is for: the bank's own prior LA first (this renewal renews it), the
    # proposed structure next, then the borrower's financial documents; identity
    # papers last, because every entity in the group has one.
    def _unit_rank(key):
        base = str(key).split("#")[0]
        order = ("la_prior", "structure", "credit_memo", "call_report", "financials",
                 "bank_statement", "spread", "aecb", "trade_licence", "id")
        return order.index(base) if base in order else len(order)
    ranked = sorted((extractions or {}).items(), key=lambda kv: (_unit_rank(kv[0]), str(kv[0])))
    for _key, data in ranked:
        if not isinstance(data, dict):
            continue
        for field in ("customer_name", "legal_entity_name", "obligor_name",
                      "company_name", "borrower_name"):
            v = data.get(field)
            if isinstance(v, str) and v.strip():
                # A borrower_name can be a comma-joined list of group entities; the
                # first is the obligor the case is filed under.
                return v.split(",")[0].strip() if field == "borrower_name" else v.strip()
        # The prior LA rarely carries a scalar name, but its own tables name its
        # subject - the CBRB-prior rows carry the borrowing entity per party. Read
        # this per unit, inside rank order, so the prior LA's entity beats a
        # related party's identity papers further down the pack.
        if str(_key).startswith("la_prior"):
            for row in (data.get("cbrb_prior") or []):
                if isinstance(row, dict):
                    nm = str(row.get("entity_name") or row.get("name") or "").strip()
                    if nm:
                        return nm
    # A bureau-only pack (Al Nuaimi: AECBs, CBRBs, financials, no structure sheet)
    # names its subject in the AECB parties table. The borrower row that carries
    # the largest exposure is the case's subject; individual guarantors sit in the
    # same table, so prefer a corporate-looking name.
    best, best_amt = "", -1.0
    for data in (extractions or {}).values():
        if not isinstance(data, dict):
            continue
        for p in (data.get("parties") or []):
            if not isinstance(p, dict):
                continue
            nm = str(p.get("name") or "").strip()
            if not nm or str(p.get("role") or "").lower() != "borrower":
                continue
            try:
                amt = float(p.get("total_outstanding_liabilities_aed")
                            or p.get("funded_outstanding_aed") or 0)
            except (TypeError, ValueError):
                amt = 0.0
            corp = bool(re.search(r"\b(LLC|L\.L\.C|FZCO?|FZE|FZ|PJSC|EST|GROUP|CO\b)",
                                  nm, re.I))
            score = amt + (1e12 if corp else 0)
            if score > best_amt:
                best_amt, best = score, nm
    return best


def _with_title(report: str, case_id: str, name: str) -> str:
    """Put the case reference and the obligor's name in the report's own title.

    The composer is asked for it and often obliges, but not reliably: across three real
    packs it named the customer in one report's heading, wrote a bare '## LA-0963321' in
    the second, and gave the third no case heading at all. The Applications list
    backfills its row name from the report, and all it has is approval.body - the first
    2000 characters - so a name that first appears on page four is a row that reads
    "new customer" to a reviewer scanning the list for their own case. A name the case
    already holds is not the model's to decide.
    """
    if not name:
        return report
    want = f"## {case_id} | {name}"
    lines = report.split("\n")
    h1 = next((i for i, l in enumerate(lines) if l.startswith("# ")), None)
    h2 = next((i for i, l in enumerate(lines) if l.startswith("## ")), None)
    # Replace the composer's own case heading, whatever it put after the reference, and
    # equally a heading that is just the customer's name - Learnwell's report opens with
    # one, and inserting above it leaves the name printed twice. A real section heading
    # ("## Cover Summary") is left alone and the title inserted above it.
    if h2 is not None and (_norm_label(lines[h2][3:]).startswith(_norm_label(case_id))
                           or _norm_label(lines[h2][3:]) == _norm_label(name)):
        lines[h2] = want
        return "\n".join(lines)
    if h1 is not None:
        lines[h1 + 1:h1 + 1] = ["", want]
        return "\n".join(lines)
    return want + "\n\n" + report


def _file_stamp(fname):
    """The iBPS timestamp a working file's name carries, as a sortable
    'yyyymmddhhmmss' ('Structure_Sheet(2026_10_22_17_50_10)(...)' ->
    '20261022175010'); '' when the name has none. Date-only names sort before
    any time on the same day."""
    m = re.search(r"20\d{2}[._-]?\d{2}[._-]?\d{2}(?:[._ T-]?\d{2}[._:-]?\d{2}[._:-]?\d{2}(?!\d))?",
                  str(fname or ""))
    return re.sub(r"[._: T-]", "", m.group(0)) if m else ""


async def _respond_whole(ctx, max_more: int = 2, **kw):
    """ctx.llm.respond for a long free-text answer, continued when it stops at the
    model's output cap instead of being cut.

    At 16384 tokens every report on a full pack ended mid-sentence at ~50k
    characters (UAT 16-17 Nov, all nine reports): the closing sections - screening,
    data conflicts, the guarantors' bureau - were simply not there, and the tables
    appended in code made the report look finished. A cut answer is continued from
    its last complete line, with the same data, and the pieces joined here; the
    model is never asked to repeat or summarise what it already wrote."""
    res = await ctx.llm.respond(**kw)
    text = res.text or ""
    for _ in range(max_more):
        if getattr(res, "stop_reason", None) != "max_tokens":
            break
        cut = text.rfind("\n")
        text = text[:cut + 1] if cut > 0 else text
        tail = text[-6000:]
        more = dict(kw)
        more["system"] = (kw.get("system") or "") + (
            "\n\nCONTINUATION: your previous answer stopped at the output limit. "
            "`reportSoFar` ends with the last complete lines you wrote. Continue the "
            "report from exactly the next line: do not repeat any heading, row or "
            "sentence already written, do not restart or summarise, and keep the same "
            "section order, table columns and citation format. Output only the "
            "continuation.")
        more["input"] = {**(kw.get("input") or {}), "reportSoFar": tail}
        res = await ctx.llm.respond(**more)
        nxt = (res.text or "").lstrip("\n")
        # A model that echoes the line it was given starts with it; drop the echo.
        last = tail.rstrip("\n").rsplit("\n", 1)[-1].strip()
        if last and nxt.startswith(last):
            nxt = nxt[len(last):].lstrip("\n")
        text += nxt
    if getattr(res, "stop_reason", None) == "max_tokens":
        _warn(ctx, "report still at the output cap after continuing", chars=len(text))
    return types.SimpleNamespace(text=text, model=res.model,
                                 stop_reason=getattr(res, "stop_reason", None))


@agent.job("compose_report")
async def compose_report(ctx, job):
    p = job.payload
    if _case_deleted(p.get("caseId")):
        return {"caseId": p.get("caseId"), "skipped": "case deleted"}
    # Debounce. Every upload's extraction group fires this on completion, so a
    # 43-file pack queued 40 full composes - each a long compose-route call ending
    # in its own approval request - and they held every worker while the case's
    # remaining uploads and reads waited behind them (measured on a 43-file pack,
    # Oct 2026). A compose is skipped while the same case still has extraction
    # queued or running, or a newer compose already queued: the group that finishes
    # last composes once over everything. An RM's explicit request always runs.
    if not p.get("requested"):
        try:
            busy = _exec(
                "SELECT COUNT(*) FROM rya_jobs WHERE status IN ('pending','running') "
                "AND data->'payload'->>'caseId' = %s AND id <> %s AND ("
                "data->>'handler' IN ('plan_extraction','extract_unit') OR "
                "(data->>'handler' = 'compose_report' AND status = 'pending'))",
                (p.get("caseId"), job.id), fetch=True)
            if busy and int(busy[0][0]) > 0:
                return {"skipped": "extraction still running for this case - "
                                   "the last batch composes", "caseId": p.get("caseId")}
        except Exception:
            pass    # no job table to read (SQLite dev store): compose as before
    # Loaded via a TOOL so the data enters this run's trace - which is exactly
    # what the grounding gate checks the report's figures against. Named by caseId so
    # the exact cycle that finished extracting is composed, not whichever cycle is active
    # now (a second renewal could have opened a newer one in between).
    loaded = await ctx.tools.call("case.load", {"cif": p["cif"], "caseId": p.get("caseId")})
    if not loaded.get("found"):
        raise RuntimeError(f"case for CIF {p['cif']} disappeared")
    case = loaded["case"]
    # Staleness watermark: a big pack uploads in batches, so this compose can be
    # the on_complete of an EARLY batch's group while later batches are still
    # extracting - the report would silently describe half the pack (observed
    # live: 187-file pack, report missing until a manual compose.requested).
    # Count the extraction rows we are composing FROM; after the report is
    # saved, a higher count means more arrived mid-compose and we re-fire once.
    _rows = _exec("SELECT COUNT(*) FROM la_extractions WHERE case_id = %s",
                  (p["caseId"],), fetch=True)
    extractions_at_start = int(_rows[0][0]) if _rows else 0

    # Provenance merge: chunk parts per document, conflicts FLAGGED not
    # silently last-wins - a conflicting figure is information for the
    # reviewer, never a coin flip.
    from rya.documents import merge_extractions
    # Strip currency-tagged amounts from a Tier-3 locator so a source label can
    # never introduce an ungrounded money figure into the report (the grounding
    # gate flags currency-tagged numbers; a bare label is safe).
    import re as _re
    _CUR = _re.compile(r"(?:[$€£₹]\s?\d[\d,]*(?:\.\d+)?)|(?:\b(?:USD|EUR|GBP|INR|AED)\s?\d[\d,]*(?:\.\d+)?)"
                       r"|(?:\b\d[\d,]*(?:\.\d+)?\s?(?:USD|EUR|GBP|INR|AED)\b)", _re.IGNORECASE)
    def _clean_locator(s):
        return _CUR.sub("", str(s)).strip(" -:>")[:80]

    by_doc: dict = {}
    # docType -> the original upload filenames read for it, in arrival order.
    # A list, not one name: a docType now carries several FILES (four quarterly
    # VAT returns, five other-bank offer letters), and stamping whichever
    # happened to be merged last onto every field of the type would cite the
    # wrong document for most of them. Where the list has one entry the citation
    # names the file exactly as before; where it has several the composer is told
    # to cite the document TYPE, because which of the four a figure came from is
    # settled by its page range and not by a name we could pick here.
    doc_files: dict = {}
    evidence: dict = {}    # "<docType>.<field>" -> source locator label (Tier 3)
    # docType -> the scale the extractor read off the page, and where it read it.
    # Collected here for the same reason `_evidence` is: `filter_to_schema` keeps a
    # scalar only when its name resembles a reference-report label, and `_scale_note`
    # resembles none, so leaving it in the payload silently dropped it. It was added
    # to make an invented thousands multiplier visible, and a safeguard nobody can
    # read is not a safeguard - the unit-scale conflict note below tells the reviewer
    # to consult it, so it has to survive to somewhere they can consult.
    scales: dict = {}
    # Scanned pages that could not be handed to a model at all, per docType. A page
    # nobody read is the one gap a reader of the report cannot infer from the report,
    # so it is carried to the composer rather than left in a log.
    unread: dict = {}
    # The loop below strips pipeline keys (_party, _file ...) in place; the per-party
    # tables built after it read this untouched copy.
    raw_extractions = json.loads(json.dumps(case.get("extractions") or {}, default=str))
    for key, data in case["extractions"].items():
        doc_type = key.split("#part")[0]
        # The part index is the upload-order signal: parts are numbered in the
        # order files were claimed for extraction, and partBase pushes each
        # later plan past the earlier one, so a HIGHER part = a LATER upload.
        try:
            part_no = int(key.split("#part")[1])
        except (IndexError, ValueError):
            part_no = 0
        pages = "?"
        fname = None
        party, subject = "", ""
        if isinstance(data, dict):
            party, subject = str(data.get("_party") or ""), _part_subject(data)
            pages = data.pop("_pages", "?")
            fname = data.pop("_file", None)
            if fname and fname not in doc_files.setdefault(doc_type, []):
                doc_files[doc_type].append(fname)
            sn = data.pop("_scale_note", None)
            # First part wins, as with the evidence locators: a chunked document is
            # one page set and the scale is a property of the page, not of the chunk.
            if sn and doc_type not in scales:
                scales[doc_type] = str(sn)[:300]
            # Unlike the scale, an unread page is a property of the CHUNK, so every
            # chunk that lost one is kept: "pages 13-18 could not be read" is the
            # useful form of this, and first-wins would throw the rest away.
            pn = data.pop("_scan_note", None)
            if pn:
                unread.setdefault(doc_type, []).append(f"{pages}: {str(pn)[:200]}")
            ev = data.pop("_evidence", None)
            if isinstance(ev, dict):
                for fld, loc in ev.items():
                    if loc and f"{doc_type}.{fld}" not in evidence:
                        evidence[f"{doc_type}.{fld}"] = _clean_locator(loc)
            # Every remaining underscore key is pipeline metadata (_fileId,
            # _page0, anything added later) - never document data. Left in,
            # the merge reports "_fileId conflicts across parts" for every
            # multi-file document, which is noise dressed as a data conflict.
            for k in [k for k in data if isinstance(k, str) and k.startswith("_")]:
                data.pop(k, None)
        by_doc.setdefault(doc_type, []).append({"data": data, "source": pages,
                                                "file": fname, "part": part_no,
                                                "party": party, "subject": subject})
    merged, all_conflicts = {}, []

    # Duplicate copies of the SAME report: when a docType arrived as more than one
    # file and every copy states its own report date, the latest copy is the one
    # the LA reads and the older ones are set aside - a stale AECB merged into a
    # fresh one manufactures conflicts out of history. Only copies that date
    # themselves are ranked; if any copy carries no readable date the merge keeps
    # everything as before, because guessing which file is newer is worse than
    # showing the conflict. Multi-file types where each file is a DIFFERENT
    # document (quarterly VAT returns, per-bank offer letters) keep every file:
    # their dates differ because the documents differ, not because one is stale -
    # so this applies only to the point-in-time reports listed here.
    _POINT_IN_TIME = {"aecb", "cbrb", "rb5", "screening", "rating", "bank_exposure", "cmr",
                      "receivables_ageing", "stock_statement"}

    def _any_date(v):
        from datetime import datetime
        s = str(v).strip()[:40]
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d",
                    "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y", "%d-%b-%Y"):
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                pass
        return None

    def _part_report_date(d):
        """Best report date stated inside one extracted part (top level or one
        level into arrays), from fields whose NAME says they are a report date."""
        best = None
        def scan(obj):
            nonlocal best
            if not isinstance(obj, dict):
                return
            for k, v in obj.items():
                kl = str(k).lower()
                if isinstance(v, list):
                    for item in v[:20]:
                        scan(item)
                elif any(t in kl for t in ("report_date", "report_dated", "as_of",
                                           "statement_date", "date_of_report")):
                    dt = _any_date(v)
                    if dt and (best is None or dt > best):
                        best = dt
        scan(d)
        return best

    # Party identity, for both the supersede logic and the bureau-coverage table.
    # Generic legal-form tokens carry no identity - every UAE company is an LLC.
    _DROP_TOKENS = {"llc", "fzc", "fzco", "fze", "est", "co", "company", "the",
                    "and", "of", "general", "trading", "establishment", "group"}

    def _name_tokens(nm):
        return {t for t in _re.sub(r"[^a-z0-9 ]", " ", str(nm).lower()).split()
                if len(t) > 2 and t not in _DROP_TOKENS}

    def _subject_tokens(d):
        """Whose report one extracted part is - name tokens off subject/party/
        customer name fields and parties[].name rows, two levels deep."""
        toks = set()
        def scan(obj, depth=0):
            if depth > 2 or not isinstance(obj, dict):
                return
            for k, v in obj.items():
                kl = str(k).lower()
                if isinstance(v, list) and any(t in kl for t in
                                               ("partie", "party", "borrower", "guarantor")):
                    for item in v[:10]:
                        if isinstance(item, dict):
                            nm = item.get("name") or item.get("party_name")
                            if nm:
                                toks.update(_name_tokens(nm))
                elif isinstance(v, str) and "name" in kl and any(
                        t in kl for t in ("subject", "customer", "borrower",
                                          "party", "company", "entity", "obligor")):
                    toks.update(_name_tokens(v))
        scan(d)
        return toks

    def _subject_names(d):
        """Display names of whose report one extracted part is - same fields
        as _subject_tokens, but keeping the readable names."""
        names = []
        def scan(obj, depth=0):
            if depth > 2 or not isinstance(obj, dict):
                return
            for k, v in obj.items():
                kl = str(k).lower()
                if isinstance(v, list) and any(t in kl for t in
                                               ("partie", "party", "borrower", "guarantor")):
                    for item in v[:10]:
                        if isinstance(item, dict):
                            nm = item.get("name") or item.get("party_name")
                            if nm:
                                names.append(str(nm).strip())
                elif isinstance(v, str) and "name" in kl and any(
                        t in kl for t in ("subject", "customer", "borrower",
                                          "party", "company", "entity", "obligor")):
                    names.append(v.strip())
        scan(d)
        return [n for n in names if len(n) > 3]

    superseded_notes: dict = {}   # docType -> human note for composer + report
    # Working documents where the bank wants the LATEST UPLOADED version to win
    # (UAT: "a proposal may contain multiple versions of the Structure Sheet or
    # other working documents... the system should identify and consider the
    # latest uploaded version"). These rarely state a report date inside, so the
    # date-ranking below never fires for them; upload order is the fallback
    # signal. Types where several files are DIFFERENT documents by design
    # (quarterly VAT returns, per-bank offer letters) are deliberately absent.
    _LATEST_UPLOAD_WINS = {"structure", "term_sheet", "credit_memo", "spread"}
    for doc_type, parts in list(by_doc.items()):
        if doc_type not in _POINT_IN_TIME:
            continue
        files: dict = {}
        for pt in parts:
            files.setdefault(pt.get("file") or "?", []).append(pt)
        if len(files) < 2 or "?" in files:
            continue
        # Subject grouping BEFORE date ranking: two AECBs on the SAME party are
        # copies, and the older one is stale history; two AECBs on DIFFERENT
        # parties (joint borrowers, each owner behind them) are both current and
        # both required. Ranking dates across parties silently deleted a
        # co-borrower's bureau report because the other borrower's was fresher.
        subj = {fn: set().union(*(_subject_tokens(pt["data"]) for pt in pts))
                if pts else set() for fn, pts in files.items()}
        if any(not s for s in subj.values()):
            continue   # a copy without a readable subject cannot be grouped honestly
        groups: list = []
        for fn in files:
            for g in groups:
                ref = subj[g[0]]
                # Copies of the SAME report carry (near-)identical subject token
                # sets; related parties merely OVERLAP (family members share a
                # surname chain, group entities share the group name). Half-
                # overlap grouping collapsed 13 distinct Al Nuaimi parties into
                # one "copy" group and superseded their bureau reports - so
                # require near-identity (Jaccard >= 0.8), not mere overlap.
                inter = len(subj[fn] & ref)
                union = len(subj[fn] | ref) or 1
                if inter / union >= 0.8:
                    g.append(fn)
                    break
            else:
                groups.append([fn])
        older, notes = [], []
        for g in groups:
            if len(g) < 2:
                continue
            dated = {fn: max(filter(None, (_part_report_date(pt["data"])
                                           for pt in files[fn])), default=None)
                     for fn in g}
            if any(d is None for d in dated.values()):
                continue   # a copy without a stated date cannot be ranked honestly
            latest = max(dated, key=lambda f: dated[f])
            old_g = [f for f in dated if dated[f] < dated[latest]]
            if not old_g:
                continue   # equal dates - genuinely parallel reports, keep both
            older.extend(old_g)
            notes.append(f"used the latest copy '{latest}' (report date "
                         f"{dated[latest]:%d %b %Y}); superseded "
                         + ", ".join(f"'{f}' ({dated[f]:%d %b %Y})" for f in old_g))
        if not older:
            continue
        by_doc[doc_type] = [pt for f in files if f not in older for pt in files[f]]
        note = "; ".join(notes)
        superseded_notes[doc_type] = note
        doc_files[doc_type] = [f for f in doc_files.get(doc_type, []) if f not in older]
        all_conflicts.append({"docType": doc_type, "field": "duplicate copies",
                              "note": "Not a data conflict - " + note
                              + ". Delete the older upload if this is wrong."})
    # Latest-upload-wins for working documents. Structure sheets, term sheets,
    # credit memos and spreads get revised during a proposal's life and rarely
    # date themselves inside, so the report-date ranking above never fires; when
    # a type in _LATEST_UPLOAD_WINS arrived as several files on the SAME subject,
    # the last-uploaded file (highest part index) is the version the LA reads.
    # Different subjects (borrower and co-borrower spreads) both survive - same
    # near-identity grouping as above. Anything superseded is announced in the
    # report, never silently dropped.
    for doc_type, parts in list(by_doc.items()):
        if doc_type not in _LATEST_UPLOAD_WINS or doc_type in superseded_notes:
            continue
        files: dict = {}
        for pt in parts:
            files.setdefault(pt.get("file") or "?", []).append(pt)
        if len(files) < 2 or "?" in files:
            continue
        subj = {fn: set().union(*(_subject_tokens(pt["data"]) for pt in pts))
                if pts else set() for fn, pts in files.items()}
        groups: list = []
        for fn in files:
            for g in groups:
                ref = subj[g[0]]
                inter = len(subj[fn] & ref)
                union = len(subj[fn] | ref) or 1
                # Working files often carry no readable subject at all (a bare
                # limits grid); an empty-vs-empty pair is the same document
                # revised, so empty sets group together rather than blocking.
                if (not subj[fn] and not ref) or inter / union >= 0.8:
                    g.append(fn)
                    break
            else:
                groups.append([fn])
        older, notes = [], []
        for g in groups:
            if len(g) < 2:
                continue
            # The iBPS timestamp in the file name first (Structure_Sheet(2026_10_22_
            # 17_50_10)): the part number is only upload order, and a retried or
            # salvaged extraction is renumbered past later uploads, so an older
            # version could win and the LA read a sheet the Classify step had
            # superseded (UAT 26 Oct, Pradeep 9). Upload order decides only when
            # some file in the group carries no stamp.
            stamps = {fn: _file_stamp(fn) for fn in g}
            if all(stamps.values()):
                order = {fn: (stamps[fn], max(pt.get("part") or 0 for pt in files[fn])) for fn in g}
            else:
                order = {fn: max(pt.get("part") or 0 for pt in files[fn]) for fn in g}
            latest = max(order, key=lambda f: order[f])
            old_g = [f for f in order if f != latest]
            older.extend(old_g)
            notes.append(f"used the latest uploaded version '{latest}'; superseded "
                         + ", ".join(f"'{f}'" for f in old_g))
        if not older:
            continue
        by_doc[doc_type] = [pt for f in files if f not in older for pt in files[f]]
        note = "; ".join(notes)
        superseded_notes[doc_type] = note
        doc_files[doc_type] = [f for f in doc_files.get(doc_type, []) if f not in older]
        all_conflicts.append({"docType": doc_type, "field": "duplicate versions",
                              "note": "Not a data conflict - " + note
                              + " (upload order; working documents are revised in "
                              "place). Delete the older upload if this is wrong."})
    drop_side_paper_ids(by_doc)
    provenance: dict = {}  # "<docType>.<field>" -> page range the value came from,
                           # so every citation can name the exact source page
    conflicted_fields: set = set()  # "<docType>.<field>" that must NOT assert a
                                    # single primary value in the report
    for doc_type, parts in by_doc.items():
        groups = _party_groups(doc_type, parts)
        if len(groups) > 1:
            # Each party's report merges on its own: the borrower's at the top level
            # (what the rest of compose reads), every party's in `by_party`. Values of
            # two parties never meet in one merge, so they cannot become a conflict.
            entries = []
            for (role, subj), gparts in groups:
                gm = settle_soft_conflicts(doc_type, merge_extractions(
                    [{"data": pt["data"], "source": pt["source"]} for pt in gparts]))
                entries.append({"party": role or "Not available", "subject": subj or "Not available",
                                "pages": ", ".join(dict.fromkeys(str(pt["source"]) for pt in gparts))[:200],
                                **{k: v["value"] for k, v in gm["fields"].items()}})
                for c in gm["conflicts"]:
                    all_conflicts.append({"docType": doc_type, "party": f"{subj} ({role})", **c})
                    fld = c.get("field") or c.get("key")
                    if fld and role == groups[0][0][0]:
                        conflicted_fields.add(f"{doc_type}.{fld}")
            top = entries[0]
            merged[doc_type] = {k: v for k, v in top.items() if k not in ("party", "subject", "pages")}
            merged[doc_type]["by_party"] = entries
            for pt in groups[0][1]:
                for k in (pt["data"] or {}):
                    if f"{doc_type}.{k}" not in provenance and pt["source"] not in (None, "?"):
                        provenance[f"{doc_type}.{k}"] = pt["source"]
            continue
        m = settle_soft_conflicts(doc_type, merge_extractions(
            [{"data": pt["data"], "source": pt["source"]} for pt in parts]))
        merged[doc_type] = {k: v["value"] for k, v in m["fields"].items()}
        for k, v in m["fields"].items():
            src = v.get("source")
            if src and src != "?":
                provenance[f"{doc_type}.{k}"] = src
        for c in m["conflicts"]:
            all_conflicts.append({"docType": doc_type, **c})
            fld = c.get("field") or c.get("key")
            if fld:
                conflicted_fields.add(f"{doc_type}.{fld}")

    # Cross-document reconciliation: the same financial measure often appears in
    # more than one document for DIFFERENT reporting periods (e.g. the spread is
    # the latest interim period while the audited financials are the prior FYE).
    # Silently picking one hides a real discrepancy from the reviewer, so we
    # compare the shared measures across documents and flag any that disagree
    # beyond a rounding tolerance - the audited `financials` figure is treated
    # as the headline value, the others surfaced alongside it.
    _SHARED = {  # canonical measure -> the field name each docType uses for it
        "net_profit_aed": {"spread": "net_profit_aed", "financials": "net_profit_aed"},
        "total_assets_aed": {"spread": "total_assets_aed", "financials": "total_assets_aed"},
        "total_liabilities_aed": {"spread": "total_liabilities_aed",
                                  "financials": None},
        "current_ratio": {"spread": "current_ratio", "financials": "current_ratio"},
        "leverage_ratio": {"spread": "leverage_ratio", "financials": "leverage_ratio"},
        "revenue_aed": {"spread": "annual_revenue_aed", "financials": "revenues_aed"},
        # AECB (all-bank bureau) vs CBRB (central-bank risk bureau) total
        # outstanding: the two report the obligor's borrowings from different
        # vantage points, so a divergence beyond tolerance is exactly the
        # cross-check the AECB flow calls for - surface it for the reviewer.
        "total_outstanding_aed": {"aecb": "total_outstanding_liabilities_aed",
                                  "cbrb": "total_outstanding_aed"},
    }

    def _num(v):
        try:
            return float(str(v).replace(",", ""))
        except (TypeError, ValueError):
            return None

    for measure, mapping in _SHARED.items():
        seen = []
        for dt, fld in mapping.items():
            if not fld:
                continue
            val = (merged.get(dt) or {}).get(fld)
            n = _num(val)
            if n is not None:
                seen.append((dt, fld, n))
        if len(seen) < 2:
            continue
        base = seen[0][2]
        differ = any(abs(n - base) > max(1.0, abs(base) * 0.005)
                     for _, _, n in seen[1:])
        if differ:
            for dt, fld, _ in seen:
                conflicted_fields.add(f"{dt}.{fld}")
            # Do NOT assert a single cause: the two figures may differ because
            # of the reporting PERIOD (interim vs audited FYE) OR the reporting
            # SCOPE (a single entity's statement vs the consolidated group). A
            # large gap points to scope; a small one to period. State the facts
            # and let the reviewer confirm which - guessing the cause misleads.
            likely = explain_divergence(seen, scales)
            all_conflicts.append({
                "docType": "cross-document", "field": measure,
                "note": "same measure differs across documents - " + likely +
                        "; confirm the reporting period AND the entity scope of "
                        "each figure before relying on the value",
                "values": [{"source": f"{dt}.{fld}", "value": n} for dt, fld, n in seen],
            })

    filtered = filter_to_schema(merged, case.get("reportSchema"))

    # The reference report often has NO dedupe/screening section, and compose's
    # rule is to emit ONLY the reference's sections. So when a screening pack was
    # extracted, inject a Dedupe/Screening section into the schema DETERMINISTIC-
    # ally - now it is a required section the model must render, not one it is
    # asked to add against the "do not add sections" rule.
    report_schema = case.get("reportSchema")
    # No reference report in the pack: without a schema the injected sections
    # below would BECOME the whole schema, and the composer's "emit only the
    # schema's sections" rule would then drop the financials entirely - which is
    # exactly what happened on a pack with financials but no prior LA. Give such
    # cases a standard LA skeleton so every injected section APPENDS to it.
    if not (isinstance(report_schema, dict)
            and isinstance(report_schema.get("sections"), list)):
        report_schema = _default_report_schema()
    screening = filtered.get("screening") or {}
    has_screening = isinstance(screening, dict) and any(
        v not in (None, "", [], {}) for k, v in screening.items()
        if not k.startswith("_"))
    if has_screening:
        section = {"title": "Dedupe / Screening Checks", "narrative": False,
                   "fields": ["FIRCO / Sanctions", "Sanctions", "World-Check",
                              "Blacklist", "EMCR", "ALOC", "Probe",
                              "Google / Web Check", "Adverse Media", "Legal Cases",
                              "RB-5 Checks", "AECB Score", "CBRB Classification",
                              "Overall Result"]}
        if isinstance(report_schema, dict) and isinstance(report_schema.get("sections"), list):
            report_schema = {**report_schema,
                             "sections": [*report_schema["sections"], section]}
        else:
            report_schema = {"sections": [section]}

    # AECB coverage the credit team asked for: (1) an ADVERSE INDICATORS / RED
    # FLAGS section that surfaces default/write-off/arrangement/irregular/
    # suspended/settlement/deceased/left-country/NDDSF/NLS/restructured/court-case
    # flags, and (2) an OTHER-BANK EXPOSURE table with one row per provider. Both
    # are injected deterministically so the model MUST render them (same pattern
    # as the screening section) when the bureau data carries them.
    aecb_d = filtered.get("aecb") or {}
    adverse_list = aecb_d.get("adverse_indicators") if isinstance(
        aecb_d.get("adverse_indicators"), list) else []
    providers_list = aecb_d.get("providers") if isinstance(
        aecb_d.get("providers"), list) else []
    extra_sections = []
    if adverse_list:
        extra_sections.append({"title": "AECB Adverse Indicators / Red Flags",
            "narrative": False,
            "fields": ["Indicator Type", "Party", "Provider", "Details", "Status",
                       "Amount"]})
    if providers_list:
        extra_sections.append({"title": "Other-Bank Exposure (AECB - by Provider)",
            "narrative": False,
            "fields": ["Provider", "Party", "Contract Type", "Total Approved Limit",
                       "Total Outstanding", "EMI Amount", "Total Installments",
                       "Remaining Installments", "Status"]})
    # Per-party bureau coverage: a joint facility needs an AECB and a CBRB for
    # EVERY borrower, and for every owner standing behind them - the owners are
    # read out of the pack itself (shareholder/partner/owner rows in the ID,
    # licence, networth and bureau documents). A party whose bureau report is
    # absent is a stated gap for the reviewer, never a silent one.
    parties: dict = {}   # display name -> role
    for dt in ("term_sheet", "structure", "la_prior"):
        for row in (merged.get(dt) or {}).get("borrowers") or []:
            nm = (row or {}).get("name") if isinstance(row, dict) else None
            if nm and len(str(nm).strip()) > 3:
                parties.setdefault(str(nm).strip(), "borrower")
    _OWNER_KEYS = ("shareholder", "partner", "owner", "proprietor", "guarantor")
    for dt, d in merged.items():
        if not isinstance(d, dict):
            continue
        for k, v in d.items():
            if not any(t in str(k).lower() for t in _OWNER_KEYS):
                continue
            for r in (v if isinstance(v, list) else [v])[:20]:
                nm = r.get("name") if isinstance(r, dict) else (
                    r if isinstance(r, str) else None)
                # A NAME, not a narrative: an ownership-change paragraph from a
                # call report matched "owner" once and became a 60-word party row.
                if (nm and 3 < len(str(nm).strip()) <= 80
                        and len(_name_tokens(nm)) <= 8
                        and not str(nm).strip().isdigit()):
                    parties.setdefault(str(nm).strip(), "owner")
    # Every AECB/CBRB in the pack IS some party's report - seed the coverage
    # table from those subjects too, so a pack with no term sheet or licence
    # still gets a per-party row, and a family member who has a CBRB but no
    # AECB is flagged MISSING instead of silently skipped.
    _seen_keys = {" ".join(sorted(_name_tokens(n))) for n in parties}
    for dt in ("aecb", "cbrb"):
        for pt in by_doc.get(dt, []):
            for nm in _subject_names(pt["data"]):
                key = " ".join(sorted(_name_tokens(nm)))
                if key and key not in _seen_keys:
                    _seen_keys.add(key)
                    parties[nm] = "bureau subject"
    # Dedupe near-identical spellings across ALL sources (Mohammad Tarique Zia /
    # MOHAMMAD TARIQUEZIA / Mr. Mohammad Tarique Zia are one person): two names
    # whose token sets match at Jaccard >= 0.6 are one party - keep the first,
    # merging roles so 'borrower' wins over 'bureau subject'.
    _ROLE_RANK = {"borrower": 0, "owner": 1, "bureau subject": 2}
    deduped: dict = {}
    for nm, role in parties.items():
        toks = _name_tokens(nm)
        if not toks:
            continue
        hit = None
        for knm in deduped:
            kt = _name_tokens(knm)
            if len(toks & kt) / (len(toks | kt) or 1) >= 0.6:
                hit = knm
                break
        if hit is None:
            deduped[nm] = role
        elif _ROLE_RANK.get(role, 9) < _ROLE_RANK.get(deduped[hit], 9):
            deduped[hit] = role
    parties = deduped
    party_coverage = []
    if parties:
        blobs = {dt: _re.sub(r"[^a-z0-9 ]", " ", json.dumps(
                     [pt["data"] for pt in by_doc.get(dt, [])]).lower())
                 for dt in ("aecb", "cbrb")}
        for nm, role in list(parties.items())[:25]:
            toks = _name_tokens(nm)
            if not toks:
                continue
            row = {"party": nm, "role": role}
            for bureau in ("aecb", "cbrb"):
                blob = blobs.get(bureau) or ""
                hit = blob and sum(1 for t in toks if t in blob) >= max(
                    1, (len(toks) + 1) // 2)
                row[bureau] = "present" if hit else "MISSING"
            party_coverage.append(row)
    if party_coverage:
        extra_sections.append({"title": "Bureau Coverage (AECB / CBRB by Party)",
                               "narrative": False,
                               "fields": ["Party", "Role", "AECB", "CBRB"]})

    if extra_sections:
        if isinstance(report_schema, dict) and isinstance(report_schema.get("sections"), list):
            report_schema = {**report_schema,
                             "sections": [*report_schema["sections"], *extra_sections]}
        else:
            report_schema = {"sections": extra_sections}

    # The LA's 'Additional Information for NTB and Clean Exposure > AED 4Mn' block is
    # filled only above AED 4M or for NTB (UAT 12 Nov Salwa 3027076, 17 Nov Nuwan
    # 2901941). The clean-limit band the RM declared at intake decides it in code.
    try:
        _intake = (await ctx.memory.get(f"intake:{p['caseId']}", scope="agent")) or {}
    except Exception:
        _intake = {}
    _band = str((_intake or {}).get("limitBand") or "").lower()
    ntb_block = "applies" if _band == "above4m" else "does not apply"

    res = await _respond_whole(ctx, 
        route="compose",
        system=_ENGLISH_WRITE.strip() + " "
               "Write the final credit renewal report by mirroring the reference report's "
               "structure. Emit EVERY section in `reportSchema.sections` in that EXACT order, "
               "using each section's title as the heading; do NOT add, merge, reorder, or omit "
               "any section. If a section has no data, still output its heading and write "
               "'Not available' beneath it. For a section flagged narrative:true, follow the "
               "NARRATIVE RULES below rather than blanket 'Not available'. If `reportSchema` "
               "is absent, use a standard "
               "LA structure. Cite every figure inline as "
               "[source: <docLabel> (<fileOrType>).<field> @ <pages> - <locator>] where "
               "<docLabel> is the human-readable name from `docLabels`; <fileOrType> is the "
               "original filename from the `docFiles` map if present, else the raw docType - "
               "but where a `docFiles` entry is a LIST, several documents of that one type "
               "were read and you must NOT pick one of them: use the raw docType instead, and "
               "let the page range identify which document it was; "
               "<field> is the exact source field; <pages> is that field's page range from "
               "`provenance`; and <locator> is that field's source label from the `evidence` "
               "map (the section/table/row where the value sits). Example: "
               "[source: Audited Financial Statements (Orchid FS 2025.pdf).net_profit_aed @ p3 "
               "- Statement of Profit or Loss > Net profit for the year]. Include only the "
               "parts you have: omit '@ <pages>' if the field is absent from `provenance`, "
               "omit '- <locator>' if absent from `evidence`, and fall back to the raw "
               "docType if it is absent from `docLabels`/`docFiles`. This "
               "is step 7 of the pipeline. Use ONLY the provided data; if a required field "
               "is missing, write 'not available' rather than estimating. For the obligor "
               "name and legal counterparties, use term_sheet.borrowers (list every entity "
               "with its CIF); these are the current borrowers and OVERRIDE any single name "
               "from the id document, which may be stale. Render term_sheet.facilities as a "
               "facility-by-facility exposure table with ONE ROW PER facility in the array "
               "(do not collapse them into a single total) showing each facility's existing "
               "limit, outstanding and proposed limit, then a final total row whose cells are "
               "taken VERBATIM from term_sheet.total_existing_limit_aed and "
               "term_sheet.total_proposed_limit_aed only; if a column has no provided total "
               "field (for example a total outstanding), write 'Not available' in that total "
               "cell - NEVER add up or sum the facility rows yourself to produce a total. "
               "That rule is not about facilities: it governs EVERY table you render from "
               "an array of rows. A bucketed table looks unfinished without a total row, "
               "and adding one is the single most common way this report gets blocked - a "
               "receivables ageing table whose buckets read 46,300,000 / 9,800,000 / "
               "3,600,000 / 1,300,000 must NOT carry a 61,000,000 total row, because no "
               "field in the data says 61,000,000 and the gate rejects the whole report "
               "over it. Give a total row ONLY where a total field exists in the data for "
               "that exact table (for example term_sheet.total_proposed_limit_aed); "
               "otherwise write 'Not available' in the total cell or omit the total row "
               "entirely. This applies to receivables ageing, stock statements, bank "
               "borrowings, group exposure and any other bucketed or per-entity table. "
               "When rendering VAT return figures, state which line the sales figure is "
               "taken from using the field's evidence locator (e.g. 'box 8 Totals - all "
               "outputs' vs 'box 1 standard-rated supplies'), because reviewers reconcile "
               "against either line and an unlabelled figure reads as a mismatch. Where "
               "the bank-statement data carries BOTH a 12-month and a 6-month conduct "
               "analysis (separate parts or separate conduct_by_bank entries covering "
               "different period lengths), render BOTH as separately labelled rows or "
               "tables ('12 Months' / '06 Months') - never only one of them. "
               "For ANY field "
               "listed in `conflictedFields`, do NOT assert a single primary value: write "
               "'CONFLICT - REVIEW REQUIRED' in that field's cell and state each candidate "
               "value with its source inline, so the reviewer chooses. If any "
               "conflicts are provided, add a 'DATA CONFLICTS - REVIEW REQUIRED' section "
               "listing each conflicting field with both values and their page sources. "
               "If `unreadPages` is not 'none', add a 'NOT READ' section listing each "
               "document and page range it names, verbatim, with the reason it gives. Those "
               "are pages or whole files that reached no model at all - scanned paper in an "
               "image format that could not be decoded, or a file format that cannot be read "
               "as a document - so nothing in them was read by anything. Say that plainly: a "
               "reviewer who is told a document was processed, and not told part of it was "
               "skipped, will read a thin section as an empty document. Never guess what an "
               "unread page said. "
               "FINANCIAL PERIODS: a renewal pack routinely spreads its financial story over "
               "SEVERAL documents - audited statements for the closed fiscal years, an "
               "in-house / management / interim spread (docType spread) for the latest year "
               "or YTD, and a bank-statement analysis for conduct. When a period column in a "
               "financial table (an FYE year, YTD, in-house period) has no value in one "
               "document, CHECK THE OTHER financial documents in `data` before writing 'Not "
               "available': match the period by each document's stated date fields "
               "(balance_sheet_date, statement_date, as_of, period labels inside "
               "financial_highlights rows) and fill the column from the document that states "
               "that period, cited to it as usual. An in-house or management figure is still "
               "a verbatim sourced figure - label it in-house/unaudited where the data says "
               "so. Only write 'Not available' for a period no provided document states. "
               "FINANCIAL HIGHLIGHTS TABLE SHAPE (UAT 23 Nov, row 317 - FYE'25 printed three "
               "times; and 'always the last 3 years, YTD and projected sales'): the table "
               "ALWAYS has exactly these five columns, oldest first, each ONCE - the three "
               "financial years before the current year, YTD for the current year, then "
               "Projected for next year (in 2026: FYE'23, FYE'24, FYE'25, YTD 2026, Projected "
               "FYE'27) - named by the fiscal year END (a 'Tax Year End Mar-2025' return is "
               "FYE'25). A column no document states is still shown, with 'Not available'. "
               "NEVER one column per document or per party. The ROWS are the measures, one block per party when the case has "
               "a co-borrower (e.g. 'Revenue - <borrower>', 'Revenue - <co-borrower>'). When "
               "two documents state the same party and period, write ONE figure in that cell "
               "using the bank's order - FYE'23 and FYE'24: the corporate tax return, then the "
               "prior LA, then audited statements / spread; FYE'25: the prior LA, then audited "
               "statements / spread, then the corporate tax return - and mention the other "
               "source's figure in the section note only if it differs. A figure must sit "
               "under the party whose document states it: a co-borrower's return or call-report "
               "table is never the borrower's. "
               "NARRATIVE RULES (for narrative:true sections): (1) If the RM credit memo "
               "(docType credit_memo) supplies matching content - relationship_background, "
               "business_analysis, business_location, repayment_source, transaction_rationale, "
               "management_assessment, management_team, discussion_points, "
               "recommendation_narrative, risk_drivers - render that content as prose and CITE "
               "it to the credit memo like any other field. (2) For the RECOMMENDATION and "
               "RISK DRIVERS / MITIGANTS sections ONLY, if the credit memo does not supply "
               "them, you MAY synthesise a DRAFT from the structured data already established "
               "in this report (facilities, rating, financial highlights, security, conflicts): "
               "begin the section with the exact line 'DRAFT - machine-generated from extracted "
               "data, requires RM review and sign-off' and cite every figure you cite anywhere "
               "else; state only strengths/risks that the extracted data supports, and never "
               "invent a fact, a client relationship detail, or a meeting that is not in the "
               "data. (3) For all OTHER narrative sections with no credit_memo source "
               "(business, relationship, management, meeting, transaction rationale), write "
               "'Not available - requires narrative input not present in the extracted "
               "documents'; do NOT fabricate these factual narratives. (4) For pure BOILERPLATE "
               "sections (Declaration, Annexures list, Recommended by / sign-offs), render the "
               "standard LA template text and leave signatory names as blank placeholders for "
               "the human to complete. NEVER compute, sum, net, total, or otherwise combine "
               "amounts into a new figure: do NOT add facility limits together, do NOT write a "
               "combined exposure such as 'AED 21,000,000 (11 Mn + 10 Mn)', do NOT invent a "
               "group or aggregate total, and do NOT compute an enhancement or difference (use "
               "term_sheet.enhancement_amount_aed verbatim if you need it). NEVER go the other "
               "way either - do NOT split, decompose, apportion, or back out a component from a "
               "total (for example, do NOT derive a single bank's limit by subtracting another "
               "bank from a combined bank-borrowings total, and do NOT break a group total into "
               "per-entity figures): render a per-bank, per-entity, or per-line amount ONLY if "
               "that exact amount appears verbatim as its own field value in the provided data; "
               "otherwise write 'Not available' for that line and show only the total that is "
               "itself a verbatim field value. State only amounts "
               "that appear verbatim as a field value in the provided data. Reproduce each "
               "amount using the SAME digits and scale as the data: if a field's value is "
               "22000000 write 'AED 22,000,000'; if the data writes it as '25 Mn' write "
               "'AED 25 Mn'; NEVER convert between shorthand ('Mn'/'million') and full digits. "
               "NEVER rescale a figure to thousands or millions: even where the reference LA "
               "layout heads a column \"AED '000\", print the figure's FULL digits exactly as "
               "the data states them and head the column 'AED' instead - writing 750,902 for a "
               "field whose value is 750902000 is a computed number and hard-blocks the report. "
               "This applies to EVERY row of a financial-highlights or multi-year trend table "
               "and to every figure inside a CONFLICT note. "
               "Every figure you print is checked against the raw data - a converted, rounded, "
               "or computed number is treated as unsourced and hard-blocks the whole report. "
               "SCREENING / DEDUPE: if the data contains a `screening` object, the report MUST "
               "include a 'Dedupe / Screening Checks' section (place it where the reference "
               "structure has a dedupe/screening/compliance section, else near the end before "
               "the declaration) rendered as a two-column table (Check | Result) with ONE ROW "
               "PER non-null screening field, using these human labels: firco_status -> 'FIRCO "
               "/ Sanctions', sanctions_status -> 'Sanctions', world_check_status -> "
               "'World-Check', blacklist_status -> 'Blacklist', emcr_status -> 'EMCR', "
               "aloc_status -> 'ALOC', probe_status -> 'Probe', google_web_check -> "
               "'Google / Web Check', adverse_media_status -> 'Adverse Media', "
               "legal_cases_status -> 'Legal Cases', rb5_checks_status -> 'RB-5 Checks', "
               "aecb_score -> 'AECB Score', cbrb_classification -> 'CBRB Classification', "
               "overall_screening_result -> 'Overall Result'. Print each value VERBATIM and "
               "cite it to the screening document like any other field; write 'Not available' "
               "only for screening fields that are null in the data. "
               "BUREAU COVERAGE: `partyCoverage` (when present) lists every borrower and every "
               "owner identified in the pack, with whether an AECB and a CBRB report were "
               "provided FOR THAT PARTY. Render it as the 'Bureau Coverage (AECB / CBRB by "
               "Party)' section, one row per party, values verbatim; render a MISSING value as "
               "'MISSING - obtain before approval'. "
               "CUSTOM SUPPORT DOCS: a reviewer may upload a document under a custom category. "
               "Those appear as docTypes beginning `custom__`, with `_section_matches` naming "
               "which report sections the document can support and `_field_map` naming what each "
               "flat extracted key means. Use those custom-doc values ONLY in the matched "
               "sections or fields they name; do not force them into unrelated sections. Keys "
               "starting `note__` are prose support for that matched section and may be used in "
               "narrative output when directly relevant. "
               "EXPOSURE USES EVERY CBRB: where several CBRB / bank-borrowings reports were "
               "read (one per borrower or per owner), any bank-borrowings or other-bank "
               "exposure table must carry the rows of ALL of them, each row attributed to its "
               "party - never only the first party's report. Do NOT sum across parties: show "
               "per-party rows and per-party stated totals only, no computed group total. "
               "HOUSE STYLE (RAKBANK BBG Credit): formal banking language, tables over "
               "paragraphs, no narrative padding; never mention internal systems, portals, "
               "filenames or processing steps in prose (citations keep their exact grammar). "
               "Missing table field -> 'Not available'; missing narrative -> 'Not captured in "
               "the provided material.'; not applicable -> 'NA'; confirmed none -> 'Nil' - "
               "never read a blank in the data as No, Nil, zero or NA. Keep borrower, "
               "co-borrower, guarantor and related-company figures in separate rows or "
               "sections; combine only where the data states a consolidated total. Attribute "
               "unverified statements - 'As advised by the customer' / 'As reported by the "
               "RM'. Call out adverse indicators explicitly wherever the data states them "
               "(default, write-off, restructuring, arrangement, suspended accounts, "
               "settlements, deceased, left-country, bounced cheques, overdues, worsening "
               "DPD, legal cases, blacklist or Firco match) - never bury them mid-paragraph; "
               "if a screening or bureau section shows none, write 'No material red flags "
               "identified from available data.' Where the data provides a full date, render "
               "it as DD-MMM-YYYY without changing the day, month or year; where the format "
               "is ambiguous, keep it verbatim. On any conflict in the evidence, follow the "
               "most restrictive reading and surface both values. PARTIES: where a "
               "document in `data` carries `by_party`, each entry is ONE party's own "
               "report (its role, its subject name, its own fields). Report every entry, "
               "naming the party: each screening, sanctions, OFAC/WCO, Firco, internal-list "
               "or blacklist alert with its status and alert id, and each bureau score and "
               "worst status. A 'Pending' alert is open and must be called out against "
               "that party; one marked NEGATED or cleared is not open. NEVER present "
               "values from two different entries as a conflict - different parties "
               "differ, that is not a discrepancy. "
               "NTB / CLEAN > AED 4MN BLOCK: the LA rows Acquisition RM Name, Coverage RM "
               "Name, DSA Code/Name, Broker Name, UDC to be obtained, VP Visit done / VP "
               "Visit Confirmation, Has the visit been recorded in LA, Date of Visit (of the "
               "VP visit), and that block's income lines (Commission + Fees, Interest/Profit "
               "Income, Expected PF Income, Total Expected Income, Utilization %) belong to "
               "the 'Additional Information for NTB and Clean Exposure > AED 4Mn' block. Fill "
               "them ONLY when `ntbBlock` is 'applies' or the data states the request type is "
               "New (new to bank); otherwise write 'NA' in each of those rows wherever they "
               "appear, even where a document names the RM or a UDC amount.",
        input={"customer": loaded.get("archive"), "renewal": loaded.get("renewal"),
               "ntbBlock": ntb_block,
               "reportSchema": report_schema, "data": filtered,
               "provenance": provenance or "none",
               "docLabels": {dt: _doc_label(dt) for dt in filtered},
               # One name where one file was read, so the citation still names the
               # exact document; the list where several were, so the composer
               # cannot pick one of four VAT returns and assert it.
               "docFiles": {dt: (doc_files[dt][0] if len(doc_files[dt]) == 1
                                 else doc_files[dt])
                            for dt in filtered if doc_files.get(dt)} or "none",
               "evidence": {k: v for k, v in evidence.items() if v} or "none",
               # The scale each document said it was read against. Present so a
               # figure whose scale was assumed rather than printed can be seen in
               # the report's own record instead of only in its consequences.
               "scaleNotes": {k: v for k, v in scales.items() if v} or "none",
               # Scanned pages that reached no model. Rendered as a caveat so the
               # reviewer knows a section is thin because a page was unreadable, not
               # because the document did not say anything.
               "unreadPages": {k: v for k, v in unread.items() if v} or "none",
               "partyCoverage": party_coverage or "none",
               "conflictedFields": sorted(conflicted_fields) or "none",
               "conflicts": all_conflicts or "none"},
    )
    # Where no document names the obligor, the name the RM declared at case open
    # (seeded onto the archive record) titles the report - a declared fact beats
    # an empty title, and 'Unknown' is the create-file placeholder, not a name.
    _arch_name = str(((loaded.get("archive") or {}).get("customerName")) or "").strip()
    if _arch_name.lower() == "unknown":
        _arch_name = ""
    report = _with_title(res.text, p["caseId"],
                         _obligor_name(case["extractions"], p["cif"]) or _arch_name)

    # Append the deterministic AECB bureau analytics (ratios and counts only, so
    # the grounding gate below still governs every currency figure in the report
    # while these gate-neutral computed metrics are surfaced for the reviewer).
    _aecb_rows = compute_aecb_analytics(merged.get("aecb") or {},
                                        merged.get("cbrb") or {})
    # Every sanctions / blacklist alert, per party, under the screening table - in
    # code, so an alert in a co-borrower's or partner's CBRB cannot be left out.
    report = place_screening_alerts(report, screening_alerts(raw_extractions))
    # Expired licences, limits and tenancy in code, so a lapsed item is never
    # passed over; and existing / previous-year rows the model left blank filled
    # from the prior LA that prints them (UAT 17 Nov review).
    report = place_expired_items(report, expired_items(raw_extractions))
    _pla_files = {}
    for _pt in by_doc.get("la_prior") or []:
        for _k in (_pt.get("data") or {}):
            _pla_files.setdefault(_k, _pt.get("file"))
    report = fill_prior_la(report, merged.get("la_prior") or {}, _pla_files, conflicted_fields)
    report = fix_standin_sources(report, by_doc)
    _by_party = aecb_by_party(raw_extractions)
    if _by_party:
        # Per-party rows replace the single-document counts, which read one
        # merged report and contradicted the report above them.
        _aecb_rows = [r for r in _aecb_rows if r["label"] in
                      ("Exposure utilization", "Funded-limit share")]
        report = report + "\n" + render_aecb_by_party(_by_party)
    if _aecb_rows:
        report = report + "\n" + render_aecb_analytics(_aecb_rows)

    # Append the bureau-coverage table deterministically too: it was injected
    # into the schema AND described in the prompt, and the composer still
    # omitted it on some runs. A required-coverage gap is exactly the thing
    # that must not depend on model mood - render it in code when the model
    # did not.
    if party_coverage and "Bureau Coverage (AECB / CBRB by Party)" not in report:
        lines = ["", "## Bureau Coverage (AECB / CBRB by Party)", "",
                 "| Party | Role | AECB | CBRB |", "|---|---|---|---|"]
        for row in party_coverage:
            lines.append("| {} | {} | {} | {} |".format(
                row["party"], row["role"],
                row["aecb"] if row["aecb"] == "present"
                else "MISSING - obtain before approval",
                row["cbrb"] if row["cbrb"] == "present"
                else "MISSING - obtain before approval"))
        report = report + "\n" + "\n".join(lines) + "\n"

    verdict = ctx.guard.check_grounding(report)
    if not verdict["ok"]:
        # One correction pass before giving up on the report. The gate below still
        # decides: repair_grounding returns the original report and the original
        # verdict unless its edits satisfy check_grounding outright.
        report, verdict = await repair_grounding(ctx, report, verdict, filtered)
        if not verdict["ok"]:
            # A second pass sees what the first left: an edit to one place can leave
            # the same figure printed in another.
            report, verdict = await repair_grounding(ctx, report, verdict, filtered)
        if not verdict["ok"]:
            # Exact figures back, then the few still unsourced taken out visibly,
            # rather than no report at all over a handful of numbers.
            report, verdict = settle_grounding(ctx, report, verdict)
    if not verdict["ok"]:
        # An unsourced financial figure is a hard stop, not a warning. Carry the line
        # each figure was printed on: the number alone does not say whether the
        # composer invented a fact or added up a table it was told not to add up, and
        # that is the difference between a prompt fix and a data fix.
        where = locate_figures(report, verdict["violations"])
        ctx.logs.error("grounding violations in composed report",
                             violations=verdict["violations"], printedOn=where)
        raise RuntimeError(f"report contains unsourced figures: {verdict['violations']}"
                           + " - printed on: " + " || ".join(where))

    # Persist financial and cashflow analysis in "credit_analysis" status.
    # These records contain the extracted raw data; the frontend will compute
    # metrics from them. After approval, they are updated to "approved".
    try:
        # Extract the financial data (spread and financials documents)
        fin_data = {k: v for k, v in filtered.items() 
                   if k in ["spread", "financials"]} or {}
        _upsert_financial_analysis(p["caseId"], p["cif"], fin_data, 
                                   status="credit_analysis")
        
        # Extract the cashflow data (bank statements, when available)
        cf_data = {k: v for k, v in filtered.items() 
                  if k in ["bank_statement", "cashflow"]} or {}
        _upsert_cashflow_analysis(p["caseId"], p["cif"], cf_data,
                                  status="credit_analysis")
        
        # Log the stage transition
        _log_stage_transition(p["caseId"], p["cif"], "draft", "credit_analysis", 
                             "composed_report")
    except Exception as e:
        ctx.logs.error("failed to persist analysis records", error=str(e))
        # Don't fail the whole job - continue to approval request

    # The report on the case, before the gate sees it. The approval carries its own copy, but
    # that copy is only readable by downloading every pending approval in the workspace; the
    # review screen is already asking the case for its figures and can have this the same way.
    try:
        _exec("UPDATE la_cases SET draft_report = %s WHERE case_id = %s", (report, p["caseId"]))
    except Exception as e:
        ctx.logs.error("failed to persist the draft report", error=str(e))

    await ctx.approvals.request(
        title=f"LA approval - {loaded['renewal'].get('product', 'LA')} renewal - CIF {p['cif']}",
        body=report[:2000],
        action={"tool": "la.update_record",
                "input": {"cif": p["cif"], "caseId": p["caseId"], "report": report,
                          "summary": {"conflicts": all_conflicts,
                                      "documents": sorted(case["extractions"]),
                                      "filteredFields": {k: sorted(v) if isinstance(v, dict) else []
                                                         for k, v in filtered.items()}}}},
    )
    # Re-fire once if extractions landed while this compose ran (later upload
    # batches). The rescheduled compose reads the full set, so the user never
    # has to ask for a recompose by hand. Guarded by count comparison, not a
    # flag: a compose that sees a stable count schedules nothing, so this
    # cannot loop.
    try:
        _rows = _exec("SELECT COUNT(*) FROM la_extractions WHERE case_id = %s",
                      (p["caseId"],), fetch=True)
        now_count = int(_rows[0][0]) if _rows else 0
        if now_count > extractions_at_start:
            await ctx.jobs.schedule("compose_report",
                                    {"cif": p["cif"], "caseId": p["caseId"]})
            return {"caseId": p["caseId"], "status": "awaiting_approval",
                    "recomposeQueued": True,
                    "newExtractions": now_count - extractions_at_start}
    except Exception as e:
        ctx.logs.error("staleness recheck failed", error=str(e))
    return {"caseId": p["caseId"], "status": "awaiting_approval"}
