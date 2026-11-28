"""SME LA renewal - the LA sheet field map.

Source of truth: RAKBANK "Trade & Working Capital LA Format (New / Renewal /
Restructure)", sheet `LA`, template version V.03_Jun_2026.

WHY THIS EXISTS
---------------
The SME LA output format is a FIXED, VERSIONED template, not something to be
derived at runtime. The old pipeline inferred its output structure from a
`reference_report` upload via the `schema` model route; for SME that is the
wrong mechanism - there is nothing to infer. This module replaces it.

The `LA` sheet is the only data-entry layer in the workbook. Every other sheet
in the source file (CAM, Credit Tracker, Call Report Scheduler,
System checklist_BU) is pure formula off `LA`, so they are deliberately OUT OF
SCOPE here: fill LA correctly and they fall out for free.

FIELD KINDS
-----------
Every field declares where its value legitimately comes from:

  "extract"  Filled from an uploaded document by the extraction pipeline.
             MUST carry provenance (page range, file, evidence locator) and is
             subject to the grounding gate.
  "fetch"    Read from a bank system of record over the BANK_API_BASE_URL seam
             (iBPS, Finacle/CRM, the LA workflow, the limits and utilisation
             feeds). Machine-sourced and therefore groundable, but it will
             never appear in any uploaded PDF - so it can never be satisfied
             by a better extractor. 49 cells sit here, which is the honest
             ceiling on what document ingestion alone can fill.
  "derive"   Computed by the template's OWN formula, transcribed verbatim into
             `formula`. Auditable by construction: the formula and its inputs
             are shown, so this is NOT a grounding violation.
  "manual"   RM / analyst judgement or narrative prose with no machine source.
             Rendered as "NA" when absent, never fabricated.

Any field declaring source="bank_system" is normalised to kind="fetch" and any
field declaring source="formula" to kind="derive", in _f/_col - the source and
the kind are not independent for those two, and stating the rule once beats
repeating it 115 times.

UNITS
-----
The sheet is NOT unit-consistent and this is the single easiest way to produce a
wrong LA. Facility Snapshot, Corporate Tax, VAT and CROPS are raw AED; Group
Exposure, Banking Conduct, Receivables, Inventory, CBRB, Other Bank Borrowing
and Structure Proposed are AED '000. Every money field states its own `units`.
(Corporate Tax stays raw AED by the business's instruction of 20 Oct 2026, although
two of four analysts' own LAs key it in thousands.)
"""

# The version string the template prints in LA!L2. NOT a layout identifier: the
# July 2026 workbook still prints "V.03_Jun_2026" while carrying ten more rows than
# the June one (a second Corporate Tax block for the co-borrower at rows 154-161),
# so everything from the corporate-tax comment down sits ten rows lower. Two
# workbooks with the same L2 can disagree on where every cell below row 152 is.
TEMPLATE_VERSION = "V.03_Jun_2026"
# The layout the cell references below were transcribed from, and the labels that
# prove a workbook has it. la_workbook checks every anchor before writing a single
# cell and refuses on any mismatch, because a workbook with a different layout
# takes every value and puts it in the wrong place without an error.
TEMPLATE_LAYOUT = "Jul_2026"
LAYOUT_ANCHORS = [
    # (sheet, address, text the cell must start with, case-insensitive)
    ("LA", "A143", "OTHER QUANTITATIVE INFORMATION"),
    ("LA", "A145", "Sales"),
    ("LA", "A155", "Sales"),              # the co-borrower block: Jul 2026 only
    ("LA", "A161", "Audit Opinion"),
    ("LA", "A160", "EQUITY"),             # co-borrower block label (data in B160)
    ("LA", "A166", "C. Receivables"),
    ("LA", "A236", "RB5 Remarks"),
]

# Both LA releases are in circulation (the bank's blank template is the June one;
# a July-format filled LA is in circulation too), so the writer accepts either. The section map above is
# in JULY addresses; a June workbook is the same sheet without the co-borrower
# Corporate Tax block (Jul rows 154-161), so every Jul row from 163 down sits ten
# rows higher in June. Cells of the co-borrower block have nowhere to go in June
# and are reported as skipped, never written into whatever row is there.
JUN_2026_ANCHORS = [
    ("LA", "A143", "OTHER QUANTITATIVE INFORMATION"),
    ("LA", "A145", "Sales"),
    ("LA", "A150", "EQUITY"),
    ("LA", "A151", "Audit Opinion"),
    ("LA", "A156", "C. Receivables"),
    ("LA", "A171", "EXTERNAL BORROWINGS"),
    ("LA", "A226", "RB5 Remarks"),
]


def _jun_row(row):
    """Jul LA row -> Jun LA row, or None where June has no such row (the Jul-only
    co-borrower Corporate Tax block and its spacer rows, 153-162)."""
    if row <= 152:
        return row
    if row <= 162:
        return None
    return row - 10


def jun_coborrower_ct_comment(la):
    """The co-borrower Corporate Tax block (Jul B155:B161) as one line for the
    June workbook's Corporate Tax comment cell (Jun A153 = Jul A163), or None.

    June has no rows for the block, and inserting rows into the bank's template
    shifts every address below it, so the figures the July block holds were
    dropped from a June download (UAT 29 Oct, Brightway 143: "Corporate Tax ...
    details of the co-borrower are to be included"). Only the printed figures
    are written; the two margins are the July block's own formulas (B157 =
    B156/B155, B159 = B158/B155) applied to them. `la` is the LA sheet's values
    in July addresses; the co-borrower's name is Profile row 60."""
    def num(a):
        v = la.get(a)
        try:
            return float(str(v).replace(",", "")) if v not in (None, "") else None
        except ValueError:
            return None

    def aed(n):
        return "AED " + ("{:,.0f}".format(n) if n == int(n) else "{:,.2f}".format(n))

    sales, np_, ebitda, equity = num("B155"), num("B156"), num("B158"), num("B160")
    opinion = str(la.get("B161") or "").strip()
    if sales is None and np_ is None and ebitda is None and equity is None:
        return None
    bits = []
    if sales is not None:
        bits.append("Sales " + aed(sales))
    if np_ is not None:
        bits.append("Net Profit " + aed(np_)
                    + (" (NPM %.2f%%)" % (np_ / sales * 100) if sales else ""))
    if ebitda is not None:
        bits.append("EBITDA " + aed(ebitda)
                    + (" (EBITDA margin %.2f%%)" % (ebitda / sales * 100) if sales else ""))
    if equity is not None:
        bits.append("Equity " + aed(equity))
    if opinion:
        bits.append("Audit Opinion " + opinion)
    who = str(la.get("A60") or "").strip()
    period = str(la.get("A154") or "").strip()
    head = "Co-borrower" + (" " + who if who else "") + " Corporate Tax" + (" " + period if period else "")
    return head + ": " + "; ".join(bits) + "."


def translate_la_addr(addr, layout):
    """A Jul-layout LA address ('C167', merged 'A268:A272') in `layout`, or None
    when that layout has no such cell."""
    import re as _re
    fn = LAYOUTS[layout]["la_row"]
    out = []
    for part in str(addr).split(":"):
        m = _re.match(r"^(\$?[A-Z]+\$?)(\d+)$", part)
        if not m:
            return None
        r = fn(int(m.group(2)))
        if r is None:
            return None
        out.append(m.group(1) + str(r))
    return ":".join(out)


LAYOUTS = {
    "Jul_2026": {"anchors": LAYOUT_ANCHORS, "la_row": lambda r: r},
    "Jun_2026": {"anchors": JUN_2026_ANCHORS, "la_row": _jun_row},
}
TEMPLATE_TITLE = "Trade & Working Capital LA Format (New / Renewal / Restructure)"

# SHEETS
# ------
# Almost every section below is on the workbook's `LA` sheet, and an address like
# "C157" means LA!C157. Three sections are not, and they are declared with their
# own sheet so an address is never ambiguous:
#
#   SHEET_SQ  the workbook's own "Simplified Questionnaire" - the 20-answer
#             instrument that LA!I5 switches a TWC renewal onto. Transcribed
#             from the workbook, addresses are RAKBANK's.
#   SHEET_CRS the workbook's own "Call Report Scheduler". Same - transcribed.
#   SHEET_CR  the Call Report itself. This one is NOT a sheet in the workbook:
#             RAKBANK issues it as a Word form ("Call Report - Supplement to
#             Renewal Format"). The addresses here are a grid THIS SYSTEM
#             defines to hold the form's fields in template order, so they can
#             be extracted, cited, reviewed and counted like any other cell.
#             They are ours, not RAKBANK's; the signed docx remains the artifact
#             of record and these cells are what fills it.
SHEET_LA = "LA"
SHEET_SQ = "Simplified Questionnaire"
SHEET_SICR = "SICR checklist"
SHEET_UTP = "UTP checklist"
SHEET_CRS = "Call Report Scheduler"
SHEET_CR = "Call Report"
SHEET_SC = "System checklist_BU"
SHEET_ROA = "ROA"
SHEET_CAM = "CAM"

# SME product types, per the CROPS block (LA!A327:A329) and the Call Report
# Scheduler. This is the real product axis for SME - NOT the old LA/RBL/TWC
# enum, which conflated the umbrella process with the products inside it.
PRODUCT_TYPES = ["TWC", "CREL", "FIGP"]
# What LA!D5's own dropdown offers (template data validation, UAT 26 Oct 2026:
# "D5 has 3 options in CLIP against 10 in the template").
LA_PRODUCT_TYPES = ["FIGP", "CREI", "POS", "TWC", "ABF", "TERM LOAN",
                    "TWC/CREI", "TWC/CREI/ABF", "TWC/ABF", "CREI/ABF"]

# The SME renewal document set. Keys are docTypes; values are the reviewer-
# facing label used in citations. Ordered roughly by how much of the LA sheet
# each one fills.
DOC_LABELS = {
    "bank_statement": "Bank Statements / Perfios Analysis",
    "financials": "Audited Financial Statements",
    "spread": "Financial Spread / CLR",
    "cbrb": "RB5 Checklist",
    "aecb": "AECB Credit Report",
    "rb5": "RB5 Checks",
    # The print-out of the bank's own systems. Labelled separately from
    # `bank_system` below because they are not the same claim to a reviewer:
    # `bank_system` means "look this up in iBPS", while this means "it is on the
    # exposure report attached to this case". The BBG Customer Monitoring
    # Report classifies separately as `cmr` (same systems, different print):
    # cells annotated `bank_exposure` read whichever of the two the pack holds.
    "bank_exposure": "RAKBANK Exposure Reports",
    "cmr": "BBG Customer Monitoring Report (CMR)",
    "vat_returns": "VAT Returns",
    "corporate_tax": "Corporate Tax Returns",
    "corporate_tax_coborrower": "Corporate Tax Returns (Co-borrower)",
    "financials_coborrower": "Audited Financial Statements (Co-borrower)",
    "trade_licence": "Trade Licence / MOA",
    "other_bank_fol": "Other Bank Facility Offer Letters",
    # The bank's own term sheet for THIS request. Distinct from `structure` in the
    # intake list and the same paper in most packs, which is why each is the
    # other's alternate on the cells that read either. It is named here because a
    # source with no label shows up in the UI and in the gap reports as the raw
    # key, and a reviewer told to upload a "term_sheet" has been told nothing.
    "term_sheet": "Facility Term Sheet / Sanction Letter",
    "structure": "Proposed Structure and Security",
    "rating": "CLR - Credit Rating",
    "receivables_ageing": "Customer Ageing",
    "stock_statement": "Stock / Inventory Statement",
    "screening": "Dedupe / System Checks",
    "aloc": "ALOC Checks",
    "emcr": "EMCR Search Report",
    "facility_request": "Business Banking Facility Request Form",
    "buyer_supplier": "Buyer-Supplier Declaration",
    "id": "Constitutional Docs (Passport / Visa / EID)",
    "la_prior": "Prior Year LA / PY Approval",
    # The RM's site visit report. For SME this is not a nice-to-have: the
    # workshop feedback is explicit that the counterparty split, the terms of
    # trade and the stock position have "no standardized documentation collected
    # with this information, varies with each RM" - the Call Report IS the
    # document. It also carries the whole visit, cross-sell, MOL and
    # geopolitical-impact block, none of which any other document states.
    "call_report": "Call Report / Site Visit Report",
    "avg_balance_report": "Average Balance Report",
    # Renamed at UAT (Mustufa, case 9306450): the same RAKNet / STLI print family
    # carries the Outstanding Report, which had no option of its own.
    "turnover_report": "Outstanding / Turnover Report",
    "invoice": "Invoices",
    "mol": "MOL & MOL Status",
    "wps": "WPS - Salary Proofs & Payments",
    "proof_of_staff": "Proof of Staff / Employee List",
    "insurance": "Insurance Copy",
    "bank_system": "Bank systems (iBPS / Finacle / CRM)",
    "intake": "This case's uploaded document set",
    "formula": "LA template formula",
    "manual": "RM / analyst entry",
}

# Documents the LA requires to be ATTACHED chiefly so a reviewer can audit the
# numbers - they show up in the documents-attached checklist at R315:R320. The
# Financial Spread / MRA is here because every figure it carries is stated
# authoritatively elsewhere (the audited financials and the tax filing), so it is
# not the sole source for any section. It does stand in as a same-figure FALLBACK
# for the Sales / Net Profit / EBITDA cells in the Corporate Tax block ('000)
# (alt_source="spread") on a pack that carries an MRA but no extracted tax filing;
# beyond those three cells a better spread extractor would not fill anything new,
# because the rest of what it holds is either sourced from the audited statements
# already or is a ratio the grounding gate forbids composing here.
ATTACHMENT_ONLY_DOCS = ["spread"]

# Documents that gate an SME TWC renewal case. Chosen as the set without which
# the LA sheet cannot be filled at all rather than the set a complete pack
# happens to contain: each one is the sole source for at least one whole
# section. Note reference_report is absent by design - the template is fixed.
REQUIRED_DOCS = [
    "bank_statement",     # banking conduct 12M + 6M, CTO, returns, utilisation
    "financials",         # financial highlights, equity, audit opinion
    "cbrb",               # external borrowings, classification, no. of banks
    "aecb",               # pre-screening, scores, adverse indicators
    "trade_licence",      # profile, constitution, ownership, ELOB
    "vat_returns",        # VAT quarters, CTO-vs-VAT variance
    "structure",          # proposed limits, security, pricing
    "call_report",        # the visit, cross-sell, MOL and counterparty blocks
    "cmr",                # facility snapshot, past dues, group exposure (bank: every case)
    "la_prior",           # approved limits, covenants, carry-overs (unless declared absent)
    "facility_request",   # the customer's signed request (bank, 20 Nov 2026: mandatory)
]

# Accepted, extracted, and used when present, but not gating. A case without
# these renders the dependent cells "NA".
OPTIONAL_DOCS = [
    "spread", "rb5", "bank_exposure", "corporate_tax",
    "corporate_tax_coborrower", "financials_coborrower", "other_bank_fol", "rating",
    "receivables_ageing", "stock_statement", "screening", "buyer_supplier",
    "id", "avg_balance_report", "turnover_report", "mol", "wps", "proof_of_staff", "insurance",
    "invoice", "aloc", "emcr",
]

# Controlled vocabularies. The workbook drives these off the hidden `List
# Sheet` via data validation; the long ones (sector/activity pairs, the full
# deviation and breach catalogues, bank names, countries, free zones, staff
# rosters) stay in that sheet and are referenced by name, not inlined.
LISTS = {
    # List Sheet column AP ("Request type"), all 11 - column E is an older,
    # shorter copy without the two reschedule types.
    "request_type": ["New", "Renewal", "Renewal/Enhancement",
                     "Mid-Year Enhancement", "New/Additional (RBL Takeover)",
                     "New/Additional (Amal Business Finance Takeover)",
                     "Renewal/Reduction", "Amendment", "Renewal/Exit",
                     "Renewal/Reschedule", "Reschedule"],
    "product_type": LA_PRODUCT_TYPES,
    # LA!G5 and LA!H5 data validations, verbatim and in template order.
    "type_of_la": ["Non-Financial LA", "Financial LA", "Restructure"],
    "strategy": ["New", "Hold", "Grow", "Exit"],
    # Vocabularies below transcribed from the bank template's own data
    # validations (dropdown audit, Oct 2026) so every cell that is a dropdown
    # in the human LA is a dropdown here too.
    "inward_return_type": ["Inward cheque return", "Direct Debit Return"],
    "relationship_role": ["Borrower", "Co-borrower", "Related", "Signatory",
                          "Partner"],
    "conduct_related": ["Satisfactory", "Unsatisfactory", "NA"],
    "ownership_relationship": ["Partner", "POA", "Service Agent"],
    "constitution": ["Individual", "Sole-proprietor", "Partnership", "LLC",
                     "FZE", "FZCO", "Foreign Co Br.", "Off-shore Co", "NA"],
    "islamic_conventional": ["Conventional", "Islamic"],
    "current_position": ["Regular", "Past due"],
    "borrower_role": ["Borrower", "Co-borrower"],
    "industry": ["A - GOVERNMENT", "A & A - AGRICULTURE & ALLIED ACTIVITIES",
                 "B - PERSONAL", "C - OTHERS", "CONST - CONSTRUCTION",
                 "E-COMMERCE", "EWG - ELECTRICITY WATER & GAS",
                 "FI - FINANCIAL INSTITUTIONS", "MFG - MANUFACTURING",
                 "MQ - MINING AND QUARRYING", "SER - SERVICES",
                 "TRADE - TRADE", "TSC - TRANSPORT, STORAGE & COMMUNICATION"],
    "group_clr": ["1", "2+", "2", "2-", "3+", "3", "3-", "4+", "4", "4-",
                  "5+", "5", "5-", "6+", "6 (1)", "6", "6 (2)", "6- (1)",
                  "6-", "6- (2)", "7+", "7", "7-", "7-(O)", "7-(R)"],
    "approvers": ["Pradeep Nambiar", "Ajay Baid", "Krishna Rao", "Vinay Nair",
                  "Mahadevan Radhakanthan"],
    "appraised_by": ["Ashwin Shetty", "Hareesh Bussa", "Levis Raicar Fernandes",
                     "Meera P Ramachandran", "Mustafa Mohammad",
                     "Pradeep Nambiar", "Reshma Rajan", "Sreejith M S Nair",
                     "Fatima Ibrahim Azizallah"],
    # List Sheet column Z ('RM/ARM') - the roster the template's own dropdowns
    # point at. Sorted A-Z (closed at the end of the literal) because the bank
    # asked for the L4-L6 names "sorted in order" (UAT 29 Oct, Brightway).
    "rm_names": sorted([
        "Abhishek Kumar", "Abhishek Sharma", "Abir Shrikant Shirgaonker",
        "Ankit Lohia", "Ajeet Singh Tomer", "Alphin Joseph",
        "Amaresh Kumar Rai", "Ambika Oberoi", "Amjad Chaudhary", "Amna Akram",
        "Anie Antony", "Ankur Tiwari", "Ankush Avinash Sharma", "Anurag Mohta",
        "Asgarali Usmanali Bagalwad", "Azeem Ahmad",
        "Balasubramani Chengalvarayan", "Bennett Francis Thalakkottukara",
        "Bindiya Baldev Sainani", "Manilal Thundathil Reghu",
        "Delilah Azelia Lobato De Faria",
        "Dematagoda Kankanamalage Malaka Vinendra Perera", "Durfishan Arif",
        "Fumei Wu", "Galal Farag Abdelsalam F", "George Thomas", "Guruling",
        "Harish Sreenivasan", "Harshit Singhvi", "Hemansu Mangtani",
        "Hong Wang", "Hui Zhong", "Jahangir Ali", "Jineesh Chandran",
        "Jude Dinesh Thambidurai", "Juli Mari Grace Asuncion Matias",
        "Karlton Bosco Rozario", "Krishna Kumar Gehlot",
        "Lakshmi Krishnan Embranthiri", "Meghana Manishkumar Vadera",
        "Mohamad Tabrez Alam", "Mohamed Mubarak Abdul Cader",
        "Mohamed Sarfaraz Abdul Aziz Chotani", "Mohammad Afsar Alam Khan",
        "Mohammad Iftakhar Khan", "Mohammad Roshan Ansari",
        "Mohammad Tahir Hasan", "Muhammad Azam", "Muhammad Bin Amir",
        "Muhammad Ehtisham", "Muhammad Sulaiman", "Mujeeb Rahman Kappa Chali",
        "Nadeem Ahmad", "Nataraj Gopalakrishnan", "Nikhat Khan",
        "Nikhil Sharma", "Pankaj Kumar Saraf", "Pratima Goyal",
        "Puneet Gambhir", "Qiyu Tian", "Rabaa Saad Salem Hassaan",
        "Rajanikant Ram Chandra Prasad", "Raju Lama", "Rakesh Ramesh Kale",
        "Ramit Raj Sushil Kumar Kapoor", "Rochelle Anabelle Fernandes",
        "Sadique Asharaf", "Sameer Khan", "Sana Urooj Fatima Zaidi",
        "Sanjay Yadav", "Saransh Sharma", "Sayooj Thenammackel Nazarudeen",
        "Shagufta Perveen", "Shameem Karaparambath", "Shanshan Bi",
        "Sharmila Sameer Bondkar", "Soumen Chandra", "Stanwil Cyril Sequeira",
        "Sun Li", "Suresh Kumar Shanmugam", "Syed Mohammed Mehdi",
        "Syed Sajjad Zaidi", "Tanay Sharma", "Thulasi Dass Arumugam",
        "Thushara Lanka Abeydeera Gawasinghe Arachchige", "Varun Mediratta",
        "Vikash Kumar Jha", "Vipin Saji P K", "Wanying Wang",
        "Wilson Kuriyakose Thomas", "Xiaoyi Tai", "Yasir Javed Bhatti",
        "Yu Guo", "Zeeshan Abbas", "Praveen Kumar Lingala", "Faizanul Bari",
        "Inam Ali", "Jasheer Panickaveetil", "Rehan Kadri", "Suresh Devaraj",
        "Sarabjot Singh", "Aabid Majeed Mir", "Sayooj Nazarudeen",
        "Badusha Abdulsalam", "Vidhyut Bhawnani", "Intezar Hussain",
        "Arshad Faiz Faizuddin Ansari", "Vineesh Mathew", "Vinod Chainani",
        "Lan Xu", "Noel Jackson", "LI Sun", "Vivien Roy Thomas",
        "Chris Joseph Philip", "Anurag Misra", "Balasubramaniyan Rajendran",
        "Emad Sheikh", "Aayesha Sheikh", "Mahendra Singh Rawat",
        "Abdulla Salem Hasan Alsharhan Alnuaimi", "Shamil puthenveettil Reji",
        "Yingna Chen", "JAINAM BHAVIK GALANI",
        "Ranith Ishan Hewa Bulath Kandage", "Anil Krishna Nayak",
        "Niaz Ahamed", "Jibu Jacob", "Subi Pappy Chacko", "Avinash Sharma",
        "Avinash Kumar", "Anish Kumar", "Easwar Natraj Raghu",
        "Kartik Balasubramanian", "Nidhin Raj", "Vinay Gupta", "Zahir Abbas",
        "Nitesh Agarwal", "Tarik Abdelrahman Abdalla Ahmed",
        "Lalatendu Mohanty", "Emad Ahmed", "Vishal Shah",
        "Thiagarajan Palanisamy Tamilselvan",
        "Chrishantha Kurukulasuriya Fernando", "Alexander Joseph Thomas",
        "Sajith Rajendran", "Rajeev Baskaran", "Belal Yousry Mostafa",
        "Saed Jamil Mahmoud Alabsi", "Mohammad Imran", "Vinesh Kumar"],
        key=str.casefold),
    # List Sheet column AA ('VP/AVP') and AB ('EVP & Head'), sorted the same
    # way. L5 / L6 offer these when K5 / K6 name an AVP, VP or EVP.
    "vp_names": sorted([
        "Anurag Misra", "Easwar Natraj Raghu", "Kartik Balasubramanian",
        "Nidhin Raj", "Vinay Gupta", "Yingna Chen", "Zahir Abbas",
        "Badusha Abdulsalam", "Amaresh Kumar Rai",
        "Sayooj Thenammackel Nazarudeen", "Ramit Raj Sushil Kumar Kapoor",
        "Nitesh Agarwal", "Tarik Abdelrahman Abdalla Ahmed"],
        key=str.casefold),
    "evp_names": sorted(["Lalatendu Mohanty", "Emad Ahmed", "Vinay Nair",
                         "Vishal Shah"], key=str.casefold),
    # The designation dropdowns beside the names, verbatim from the template's
    # own validations: K4:K5, K6 (same list, "& Head" without "-TWC") and K8.
    # K9:K10 carry no list in the template; approving_authority below is theirs.
    "rm_designation": ["Relationship Manager", "Relationship Officer",
                       "Associate Vice President", "Vice President",
                       "Executive Vice President & Head-TWC",
                       "Managing Director"],
    "vp_designation": ["Relationship Manager", "Relationship Officer",
                       "Associate Vice President", "Vice President",
                       "Executive Vice President & Head",
                       "Managing Director"],
    "credit_designation": ["Assistant Manager", "Credit Analyst",
                           "Sr. Credit Analyst"],
    # K9:K10, from the template's List Sheet column AD (headed APPROVING AUTHORITY).
    # No validation in the template links the two, so this use is ours and is on
    # the UAT tracker for the bank to confirm. The output file stays free text.
    "approving_authority": ["Executive Vice President & Head", "Vice President",
                            "Associate Vice President", "Asst. Manager", "CCO",
                            "CEO", "MCC", "BCC", "Chairman"],
    "ifrs_stage": ["NA", "Stage1", "Stage2", "Stage3"],
    "distress": ["NA", "Distress", "Non-Distress"],
    "yes_no": ["Yes", "No"],
    "y_n": ["Y", "N"],
    "met": ["Yes", "No", "NA"],
    "yes_no_na": ["Yes", "No", "NA"],
    "crel_availed": ["Under Construction", "Completed", "No", "NA"],
    "new_existing": ["New", "Existing"],
    "internal_external": ["Internal", "External"],
    # The vocabularies below are copied verbatim from the bank template's own
    # List Sheet (the columns each named range points at). They were previously
    # declared as sheet references, which the UI cannot render as a dropdown -
    # every one of these cells silently degraded to free text.
    "cl_rating": ["1", "2+", "2", "2-", "3+", "3", "3-", "4+", "4", "4-",
                  "5+", "5"],
    # The bank's R-scale as the exposure print states it ("R6 - BUSINESS -
    # SCORE 20-34"). Reviewer picks the grade; never auto-populated.
    "credit_grade": ["R1", "R2", "R3", "R4", "R5", "R6", "S7", "S8", "S9"],
    "restructure_code": ["NA",
                         "NDB01-NON-DISTRESSED RESTRUCTURE SICR",
                         "NDA01-NON-DISTRESSED RESTRUCTURE",
                         "DAA01-DISTRESSED RESTRUCTURE",
                         "DAB01-DISTRESSED RESTRUCTURE UTP"],
    "real_estate_code": [
        "N/A",
        "Completed Plots (for investment) - 211",
        "Completed Villa - 212",
        "Completed Residential building - 213",
        "Completed Commercial building/tower - 214",
        "Completed Shopping Complex/Malls - 215",
        "Completed Warehouse - 216",
        "Completed Labour complex - 217",
        "Completed Holets (including Hotel Apartment) - 218",
        "Completed Entertainment and Leisure - 219",
        "Completed Hospital - 2110",
        "Completed School - 2111",
        "For Construction Plots (for investment) - 221",
        "For Construction Villa - 222",
        "For Construction Residential building - 223",
        "For Construction Commercial building/tower - 224",
        "For Construction Shopping Complex/Malls - 225",
        "For Construction Warehouse - 226",
        "For Construction Labour complex - 227",
        "For Construction Holets (including Hotel Apartment) - 228",
        "For Construction Entertainment and Leisure - 229",
        "Real Estate Developers (Completed) - 231",
        "Real Estate Developers (For Construction) - 232",
        "For Construction Hospital - 2210",
        "For Construction School - 2211",
        "Loans for infrastructure projects - 12"],
    "sector_activity": ["FEDERAL GOVERNMENT", "EMIRATE GOVERNMENT", "LOCAL GOVERNMENT", "CULTIVATION OF CROPS", "A&A-FORESTRY", "A&A- FISHING HUNTING TRAPPING", "A&A-POULTRY FARMING", "A&A-SHEEP", "A&A-CATTLE", "A&A-OTHER LIVESTOCK", "A&A-OTHER ACTIVITIES", "A&A-CULTIVATION OF CROPS", "AL MOMIAZ - CORPORATE", "AL MOMIAZ - INDIVIDUAL", "BRIDGE FINANCE-HOUSE PURCHASE", "OTHER HOUSE PURCHASE", "INDIVIDUAL", "LOANS FOR CREDIT CARD ADVANCES", "LOANS-PURCH.SHARES/MARGIN LEND", "LOANS TO PURCHASE SHARES", "OTHER PERSONAL LOANS (NEC)", "MORT FIN-UNDER CONST. PROPERTY", "MORTGAGE FINANCE-READY PROPERT", "INVESTMENT & SECURITIES", "TRANSFER TO HEAD OFFICE", "ALL OTHERS", "IMPERSONAL-MEMORANDUM", "CONSTN-GEN CONTRACTORS-RESIDEN", "CONSTN-GEN CONTRACTORS-COMMERC", "CONSTN-GEN CONTRACTORS-RETAIL", "CONSTN-OTHER BUILDING CONT. WO", "CONSTN-ROADS & STREETS", "CONSTN-WATER,SEWERS,GAS PIPELI", "CONSTN-CIVIL WORK", "CONSTN-ELECTRICAL WORK", "CONSTN-OTHER CONSTRUCTION", "ECOM - ONLINE FLOWERS AND GIFTS", "ECOM - ONLINE GROCERIES", "ECOM - ONLINE SHOPPING", "ECOM - CHARITIES & DONATIONS", "ECOM - E-BANKING & LOYALTY CARD SERVICES", "E-COMMERCE-IMITATION JEWELLERY AND CLOTHES RENTAL", "E-COMMERCE-ONLINE AUCTION PORTAL AND SERVICES", "E-COMMERCE-ONLINE EDUCATION, TRAINING", "E-COMMERCE-THERAPY", "E-COMMERCE-ONLINE GAMING/E-SPORTS, DATA SERVICES", "ECOM-ONLINE DIRECTORY,DATA SERVICES,INFO DESK", "E-COMMERCE-ONLINE PUBLIC RELATION SERVICES", "E-COMMERCE-ONLINE CAR RENTAL", "E-COMMERCE-ONLINE HOME AND ACCOMODATION RENTAL", "EWG-ELECTRICITY, GAS & WATER", "EWG-INDUSTRIAL AND CONSUMER GAS, CNG", "EWG-WATER PRODUCTION, INCLDG BOTTLED WATER", "FI - BANKS", "FI - FINANCIAL NON BANKS", "FI - INSURANCE COMPANIES", "FI - REAL ESTATE", "FI - INVESTMENT & TRUSTS", "FI - BROKERS & SERVICES", "FI - STOCK, SHARE & BOND BROKE", "FI - INVESTMENT COMPANIES", "FI - FINANCIAL INSTN & SERV. (", "FI - OTHERS", "IMPERSONAL-BALANCE SHEET", "MFG-MEDICINAL&PHARMA PRODUCTS", "MFG-TRANSPORT EQUIP&PETROL", "MFG-INDUS & AGRI MACH & EQUIPT", "MFG-OPTICALS", "MFG-PERSONAL GOODS", "MFG-ELEC / HOUSEHOLD APPLIANC.", "MFG-STATIONARY", "MFG-RADIO, TV, COMM EQUIPMENT", "MFG-SHIPBUILDING AND REPAIRING", "MFG-FOOD", "MFG-BEVERAGES", "MFG-TOBACCO", "MFG-TEXTILE, FABRIC & CLOTHING", "MFG-LEATHER,LEATHER PROD&FOOTW", "MFG-LUMBER&WOOD PRODUCTS", "MFG-FURNITURE & FIXTURES", "MFG-PAPER & PAPER PRODUCTS", "MFG-PRINTING&PUBLISHING", "MFG-CHEMICAL PROD (EXCL.PETRO)", "MFG-BASIC IND CHEMICAL (EXCEPT-FERTILIZERS)", "MFG-FERTILIZERS AND PESTICIDES", "MFG-SOAPS, PERFUMES, COSMETICS, ETC", "MFG-OTHER CHEMICAL PRODUCTS", "MFG-PETROL. REF & CHEM. PROD.", "MFG-PETROLEUM REFINERY", "MFG-MISCELLANEOUS PRODUCTS OF PETROLEUM", "MFG-TYRE AND TUBES", "MFG-OTHER PETROLEUM (NOT INCLUDED ELSEWHERE)", "MFG-RUBBER& PLASTIC PROD.", "MFG-STONE,CLAY&GLASS PROD.", "MFG-BASIC METAL PRODS.INCL.ALU", "MFG-IRON AND BASIC INDUSTRIES", "MFG-NON-FERROUS METAL BASIC INDUSTRIES", "MFG-CUTLERY, HANDTOOLS AND HARDWARE", "MFG-FABRICATED METAL PROD.", "MFG-MACH&EQUIP EXCEPT ELECT.", "MFG-ELECTRICAL PRODUCTS", "MFG-MOTOR VEHICLES", "MFG-OTHER TRANSPORT. EQUIP.", "MFG-CONSTRUCTION MATERIALS", "MFG-TILES AND STRUCTURAL CLAY PRODUCTS", "MFG-SANITARY, BATHROOM FITTINGS", "MFG-GLASS AND GLASS PRODUCTS", "MFG-PAINTS, VARNISHES, LACQUER", "MFG-PLASTIC PRODUCTS", "MFG-CEMENT", "MFG-JEWELLERY & RELATED ARTS", "MFG-OTHER MANUFACTURING", "MFG-COMPUTER&OFFICE EQUIP", "MFG - EXPLOSIVES, FIREWORKS", "MFG-WEAPONS,TANKS,MILITARY EQUIPMENT & EXPLOSIVES", "MFG-TOYS,GAMING CONSOLES,ROBOTIC &INTERACTIVE TOYS", "MFG - CONSOLES/CDS", "MFG-AIRCRAFT/DRONE/UN-MAN ARIAL VEHICLE/HELICOPTER", "MANUFACTURING-TOY", "MANUFACTURING-GIFT/PERSONAL REQUISITIES", "MANUFACTURING-RIGS & OILFIELD PLATFORMS", "MANUFACTURING-SOLAR/GREEN/RENEWABLE ENERGY", "MANUFACTURING-IN-FLIGHT ITEMS", "MANUFACTURING-DISPOSIBLE HOUSEHOLD PAPER", "MANUFACTURING-PLASTIC AND PLASTIC PRODUCTS", "MANUFACTURING-ALUMINIUM", "MANUFACTURING -MEDICAL/SURGICAL DEVICES", "MANUFACTURING -ADVERTISING REQUISITES", "MANUFACTURING-COTTON & METAL NETS & ROPES", "MFG-SATELLITE AND TELECOMMUNICATION EQUIPMENT", "M&Q-CRUDE PET & NATURAL GAS", "M&Q-COAL EXTRACTION", "M&Q-METAL MINING", "M&Q-NON METALLIC MINING", "M&Q-OTHER MINING", "SERVICES-FURNITRE& FURNSHINGS", "SERVICES - PACKING & PACKAGING", "SERVICES - MOTOR VEHICLES", "SERVICES-METAL PRODS.INCL.ALU", "SERVICES-STONE,CLAY&GLASS PROD", "ARCHITECTURAL, CONSULTING ENGINEERING", "SERVICES - ADVERTISING", "SERVICES - ACCOUNTING AND CONSULTING", "PUBLIC ADMIN - ADMINISTRATIVE", "PUBLIC ADMIN - UTILITIES", "PUBLIC ADMIN - SERVICES", "MANPOWER & RECRUITMENT COMPANY", "SERVICES - MOTELS,HOTELS&RESTA", "SERVICES - PERSONAL", "SERVICES - BUSINESS", "SERVICES - REPAIR", "SERVICES - MEDICAL", "SERVICES - EDUCATIONAL", "SERVICES - RECREATION", "SERVICES - REAL EST. DEV.(RES)", "SERVICES - REAL EST. DEV (IND)", "SERVICES - SOCIAL WELFARE", "SERVICES - COMMUNITY", "SERVICES - TRAVEL AGENTS", "SERVICES - SOCIAL WELFARE & RE", "SERVICES - OTHERS", "SERVICES-  GEN CONTRACTORS", "SERVICES  -PETRO REF&CHEM PROD", "SERVICES-PRINTING&PUBLISHING", "SERVICES-TRANSPORT EQUIP&PETRO", "SERVICES-INDUS&AGRI MACH EQUIP", "SERVICES - ENTERTAINMENT", "SERVICES-CUMPUTER&IT INDUSTRY", "SERVICES-CARGO LOGSTCS&FWRDNG", "TOURISM & TRAVEL COMPANY", "SERVICES-  GEN CONTRACTORS", "SERVICES  -PETRO REF&CHEM PROD", "SERVICES - REAL EST. DEV.(COMM)", "SERVICES - DATA GATHERING,ANALYSIS,INTERPRETATION", "SRV-ENTERTAIN. ACTOR/ARTISTE/JOURNALIST/PRESENTER", "SRV-CREATIVE ARTS/FINE ARTS/ HANDICRAFTS/SCULPTING", "SERVICES - EDUCATION AND SKILL BASED OTHERS", "SERVICES - MEDIA SKILL BASED-OTHERS", "SRV-CINEMATGRPY,ART AND TECH.OF MOTION,PIC.PHTGRPY", "SERVICES - DESIGNING SERVICES", "SERVICES - PHOTOGRAPHY/VIDEOGRAPHY SERVICES", "SERVICES - PUBLIC RELATIONS", "SRV-PHOTOCOPYING,PRINTING AND TRANSLATION SRVS", "SRV-DESIGNING AND DECORATION-SKILL BASED OTHERS", "SERVICES - WEB DESIGNER, WEB DEVELOPER", "SERVICES - PERSONAL CARE SERVICES", "SERVICES - SKILL BASED TECHNICAL SERVICES -OTHERS", "SERVICES - EVENT MANAGEMENT & DECORATION SERVICES", "SRV-NETWORKING, CABLING, INSTALL OFFICE EQUIPMENT", "SERVICES - PEST CONTROL & CLEANING SERVICES", "SERVICES - ARCHITECTURAL AND LANDSCAPING", "SRV-AGRIBUSINESS/AGRO/AGRICULTURE CONSULTANCY", "SERVICES - SKILL BASED MARITIME SERVICES", "SRV-LIFESTYLE,FITNESS AND SPORTS SKILL BASED OTHS", "SERVICES-CLOTHES", "SER - UNMANNED AERIAL VEHICLE (DRONE) SERVICE", "SER - AIRCRAFT/DRONES AND UN-MANED ARIAL VEHICLES", "SER-MILITARY AIRCRAFTS SAFETY & PROTECTION SYSTEM", "SER - MILITARY BASED TRAINING", "SER-AIRCRAFT/DRONE/UN-MAN ARIAL VEHICLE/HELICOPTER", "SER - AIRCRAFT & TRAIN SPARE PARTS", "SER-WEAPONS,TANKS,MILITARY EQUIPMENT & EXPLOSIVES", "SER-FUND MANAGEMENT,CHARITY & DONATION MANAGEMENT", "SER - PAWN CONSULTANT AND RELATED", "SER - REAL ESTATE BROKER, AGENT, TRUSTEE", "SER - RENTAL (RESIDENTIAL)", "SER - REPRESENTATIVE OFFICE", "SER - SMART CARD SERVICES (FINANCE)", "SER - SPORTS EQUIPMENT RENTAL", "SER-SATELLITE/TELECOMMUNICATION EQUIPMENT TRADING", "SER - VETERINARY CLINIC", "SER - ANIMAL TRAINING", "SER - RECYCLING", "SER-ADMINISTRATIVE AND SUPPORT SERVICE ACTIVITIES", "SERVICES-ONLINE HOUSE HELP SERVICES", "SERVICES-POSTAL SERVICES", "SERVICES-AIRCRAFTS PRECISION SYSTEMS", "SERVICES-CRUDE PETROL AND NATURAL GAS", "SERVICES-RECYCLING AND WASTE PROCESSING", "SERVICES-REPRESENTATIVE OFFICE/BUSINESS CENTER", "SERVICES-SEEDS, PLANTS, FLOWERS, PLANTING SOIL", "SERVICES-USED CLOTHES AND PERSONAL ARTICLES", "SERVICES-IMITATION JEWELLERY AND CLOTHES RENTAL", "SERVICES-SALON, SPA, PERSONAL GROOMING", "SERVICES-TAILORING", "SERVICES-TOBACCO PACKING", "SERVICES-RECREATION ANIMALS", "SRV-VIDEO, RECORDINGS, MEDIA DISTRIBUTION/STUDIO", "SERVICES-BUSINESS CENTER", "SERVICES-SKILL BASED ENGINEERING", "SERVICES-SKILL BASED SURVEILLANCE", "SERVICES-METAL SCRAP", "SRV-DISMANT&RECYC AIRCRFT,TRAIN,HVY STRUCT PLATFRM", "SERVICES-MACHINES AND EQUIPMENT - RENTAL", "SERVICES-WASTE PROCESSING", "SRV-QUALITY,PRECISION SYSTEM&CALIBRATION&TESTING", "SR-FORFAIT/CLAIM/RESTRUCT/COLLATRL MNGNT/VALUATION", "SERVICES-ELECTRIC APPLIANCES RENTAL", "SERVICES-IMITATION JEWELLERY SMITHING", "SERVICES-GOLDSMITH, SILVERSMITH, STONESMITH", "SERVICES-LOCKER/STORAGE", "SERVICES-VALLET PARKING", "SERVICES-LIBRARY, INFORMATION PROVISION SERVICES", "SERVICES-LAUNDRY", "SRV-PETS GROOMING/CONFISCATION OF STRAY ANIMALS", "SERVICES-NURSERY", "SERVICES-IN-FLIGHT ITEMS", "SERVICES-CARPENTRY", "SRV-BUILDING MAINTAINANCE AND CLEANING SERVICES", "SERVICES-SURVEILLANCE", "SERVICES-E COMMERCE - MEDIA", "RT-LUMBER&WOOD PRODUCTS", "RT-MACH&EQUIP EXCEPT ELCTRICAL", "RT-MOTOR VEHICLES", "RT-PAINT,VARNISH,LACQUERS ETC", "RT-PAPER & PAPER PRODUCTS", "RT-RUBBER& PLASTIC PRODUCTS", "RT-STONE,CLAY&GLASS PROD", "RT-TOBACCO", "RT-OPTICALS", "RT-ELEC / HOUSEHOLD APPLIANC.", "RT-STATIONARY", "RT-LEATHER,LEATHER PROD&FOOTW", "RT-COAL EXTRACTION", "RT - PLANTS & FLOWERS", "RT-MOBILE PHONES & ACCESSORIES", "WST-LUMBER&WOOD PRODUCTS", "WST-PAINT,VARNISH,LACQUERS ETC", "WST-RUBBER& PLASTIC PRODUCTS", "WST-STONE,CLAY&GLASS PROD", "WST-TEXTILE, FABRIC & CLOTHING", "WST-COMPUTER&OFFICE EQUIP", "WST-HARDWARE&BUILDRS MATERIALS", "WST-SUPERMRKTS,DEPT.STORES,ETC", "WST-OPTICALS", "WST-PERSONAL GOODS", "WST - MOBILE PHONES", "WST - PLANTS & FLOWERS", "RT-BOOKS, MAGAZINES&PAPER PROD", "GENERAL TRADING COMPANY", "WST-CONSTRUCTION MATERIALS", "WST-MOTOR VEHICLES", "WST-FOOD, DRINK & TOBACCO", "WST-FURNITURE, HOME FURNG, ETC", "WST-MEDICINAL&PHARMA PROD.", "WST-INDUST, AGRI MACH & EQUIP.", "WST-TRANSPORT EQUIP.", "WST-MACHINES & EQUIP.", "WST-ELECTRICAL GOODS", "WST-ELEC / HOUSEHOLD APPLIANC.", "WST-PAPER,PAPER PROD & STY.", "WST-SPECIFIC COMMODITIES (NEC)", "WST-GEN IMPORTERS&EXPORTERS", "WST-WHOLESALE TRADE-OTHERS(NEC", "WST-FISHING HUNTING TRAPPING", "WST-LIVESTOCK", "WST-SHEEP", "WST-CATTLE", "WST-COAL EXTRACTION", "WST-CRUDE PETRO & NATURAL GAS", "WST-BASIC METAL PRODS.INCL.ALU", "WST-CEMENT", "WST-CHEMICAL PROD (EXCL.PETRO)", "WST-FABRICATED METAL PRODUCTS", "WST-JEWELLERY & RELATED ARTS", "WST-LEATHER,LEATHR PROD&FOOTWR", "RT-FOOD & BEVERAGES", "RT-TEXTILES & WEARING APPAREL", "RT-PERSONAL GOODS / JEWELLERY", "RT-FURNITURE,FURNISHINGS&H.HOL", "RT-TRANSPORT EQUIP&PETROL", "RT-COMPUTER&OFFICE EQUIP.", "RT-HARDWARE & BUILDERS MAT.", "RT-SPECIFIC COMMODITIES (NEC)", "RT-SUPERMARKETS,DEPT. STORES,E", "RT-PHARMACIES, DRUG STORES, ET", "RT-HOTELS,LODGING&BOARDING HOU", "RT-RESTAURANTS & CATERING", "RT-AUTOMOTIVE", "RT-OTHER RETAIL TRADE", "RT-FISHING HUNTING TRAPPING", "RENT A CAR", "RT-CATTLE", "RT IN ELECTRONIC & ELECT.EQUIP", "RT-CRUDE PETRO & NATURAL GAS", "RT-BASIC METAL PRODS.INCL.ALU", "RT-CEMENT", "RT-CHEMICAL PROD (EXCL.PETRO)", "RT-ELECTRICAL PRODUCTS", "RT-FABRICATED METAL PRODUCTS", "WHOLESALE TRADING-CLEANING, PEST CONTROL EQUIPMENT", "WHOLESALE TRADING-EMERGENCY/RELIEF TRADING", "RT - DOMESTIC GAS DISTRIBUTION", "WST-AIRCRAFT/DRONE/UN-MAN ARIAL VEHICLE/HELICOPTER", "WST - GENERAL IMPORTERS AND EXPORTERS", "WST -MILITARY AIRCRAFTS SAFETY & PROTECTION SYSTEM", "WST - SHIPS & BOATS TRADING", "WST-WEAPONS,TANKS, MILITARY EQUIPMENT & EXPLOSIVES", "WST - BICYCLES/SCOOTER", "WST-SATELLITE/TELECOMMUNICATION EQUIPMENT TRADING", "WST - AIRCRAFT & TRAIN SPARE PARTS", "WST - USED CLOTHES AND PERSONAL ARTICLES", "WST-RECYCLING AND WASTE PROCESSING EQUIPMENT", "WST-AUTHENTIC ANTIQUES,ARTEFACTS&ARTWORKS TRADING", "WHOLESALE TRADING-COTTON & METAL NETS & ROPES", "WST-SHIP/BOATS AND SPARE PARTS&COMPONENTS TRADING", "WHOLESALE TRADING-TOBACCO AND SMOKING ACCESSORIES", "WHOLESALE TRADING-TOY/GIFT/PERSONAL REQUISITIES", "WHOLESALE TRADING-GIFT/PERSONAL REQUISITIES", "WST-VIDEO, RECORDINGS, MEDIA DISTRIBUTION/STUDIO", "WST-TOYS,GAMING CONSOLES, ROBOTIC&INTERACTIVE TOYS", "WHOLESALE TRADING-CONSOLES/CDS", "WST-QUALITY,PRECISION SYSTEM&CALIBRATION&TESTING", "WST-RECORDED MEDIA, PHOTOGRAPHIC EQUIPMENT", "WHOLESALE TRADING-PLASTIC / USED BOTTLES", "RETAIL TRADING-SEEDS, PLANTING SOIL", "RETAIL TRADING-PLANTS, FLOWERS", "WHOLESALE TRADING-RUBBER", "WHOLESALE TRADING-ELECTRONIC SCRAP", "RETAIL TRADING-NURSERY", "WHOLESALE TRADING-SEWING REQUISITES", "WHOLESALE TRADING-SPORTS EQUIPMENTS", "RETAIL TRADING-PETS GROOMING", "RETAIL TRADING-PET FODDER AND TRADING", "WHOLESALE TRADING-METAL SCRAP", "WHOLESALE TRADING-PAINTINGS, PICTURE AND ARTWORKS", "WST-HORSE EQUESTRIAN EQUIPMENT & REQUISITES", "WHOLESALE TRADING-IMITATION JEWELLERY", "WHOLESALE TRADING-IN-FLIGHT ITEMS", "WST-ANIMAL SKIN, HORNS, HOOVES & ANIMAL BONES", "WST-ANIMAL AND BIRD FEED, FERTILIZERS, FODDER", "WHOLESALE TRADING-COTTON & ROPES", "WHOLESALE TRADING-METAL NETS", "RT-SEEDS, PLANTS, FLOWERS, PLANTING SOIL", "RETAIL TRADING-PACKING AND PACKAGING MATERIALS", "TSC - TAXIS & OTHER LAND TRANS", "TSC - FREIGHT TRANSPORT BY ROA", "TSC - SUPPORT SERVICE LAND TRA", "TSC - WATER TRANSPORTATION", "TSC - SUPPORT SERV. WATER TRAN", "TSC - SUPPORT SERV.WATER TRANS", "TSC - AIR TRANSPORTATION", "TSC - SUPPORT SERVICE AIR TRAN", "TSC - SERVICE ALLIED TRANSP (N", "TSC - POSTAL SERVICES", "TSC - COMMUNICATION SERVICES", "TSC - WATEHOUSING & STORAGE", "TSC - OTHERS", "TSC -  INFORMATION TECHNOLOGY", "TSC -  INFORMATION TECHNOLOGY", "TSC-TRANSPORT NUCLEAR/BIO-WEAPON, DANGEROUS ANIMAL", "TRANSPORT-OPERATIONS AND SUPPLY CHAIN MANAGEMENT"],
    "deviations": [
        "NA - Within policy parameters",
        "> 2 inward cheque/direct debit returns in the past 6 months",
        "Outward cheque return more than 10%",
        "Clean exposure exceeds 25% / 50% of annual / 6 months credit turnover",
        "Minimum credit turnover criteria not met",
        "Annual turnover exceeds BBG threshold",
        "Maximum facility amount exceeds threshold",
        "AFS not available",
        "Clean exposure > AED 4MN without audited financials",
        "Promissory note instead of security cheque",
        "LTV exceeds stipulated policy parameters",
        "CREI not for selfuse",
        "CREI loan for construction of property used for rental purpose",
        "CREI - Loan amount > AED 5MN and non-submission of AFS",
        "CREI  - Semi annual CTO <  AED 2MN for Non-Financial backed",
        "CREI  - Moratorium period more than 3 months",
        "CREI for property under construction, where related party is contractor",
        "CREI - Residual lease < 5 years beyond loan tenor",
        "CREI - Criteria for eligibility based on Bank Statement not met",
        "LAP criteria not met",
        "Documents not provided as per policy",
        "Borrower operating from porta cabin / flexi desks",
        "First degree registered mortgage not available"],
    "breaches": [
        "NA - Within policy parameters",
        "Credit Rating",
        "Target Market",
        "Business Vintage",
        "Age of De-facto owner",
        "Facility tenor",
        "Facility Amount",
        "Property Type",
        "Loan to Value",
        "Debt service coverage"],
    "pricing": [
        "SME Prime Rate",
        "1% per annum below SME Prime Rate",
        "1.25% per annum below SME Prime Rate",
        "1.5% per annum below SME Prime Rate",
        "1.75% per annum below SME Prime Rate",
        "2% per annum below SME Prime Rate",
        "2.25% per annum below SME Prime Rate",
        "2.5% per annum below SME Prime Rate",
        "2.75% per annum below SME Prime Rate",
        "3% per annum below SME Prime Rate",
        "3.25% per annum below SME Prime Rate",
        "3.5% per annum below SME Prime Rate"],
    "banks": ["ADCB", "ADIB", "Bank of Baroda", "Banque Misr", "CBD", "CBI",
              "Citi", "DIB", "Doha Bank", "EIB", "ENBD", "FGB", "FAB", "HSBC",
              "HBL", "HBAGZ", "Invest Bank", "Janatha Bank", "Mashreq", "NBAD"],
    # The template's List Sheet column T, transcribed (was a sheet reference
    # the UI could not render as a dropdown).
    "countries": [
        "Afghanistan", "Albania", "Algeria", "Andorra", "Angola", "Argentina",
        "Armenia", "Australia", "Austria", "Azerbaijan", "Bahamas", "Bahrain",
        "Bangladesh", "Barbados", "Belarus", "Belgium", "Belize", "Benin",
        "Bhutan", "Bolivia", "Bosnia-Herzegovina", "Botswana", "Brazil",
        "Britain", "Brunei", "Bulgaria", "Burkina", "Burma (official name Myanmar)",
        "Burundi", "Cambodia", "Cameroon", "Canada", "Cape Verde Islands",
        "Chad", "Chile", "China", "Colombia", "Congo", "Costa Rica", "Croatia",
        "Cuba", "Cyprus", "Czech Republic", "Denmark", "Djibouti", "Dominica",
        "Dominican Republic", "Ecuador", "Egypt", "El Salvador", "England",
        "Eritrea", "Estonia", "Ethiopia", "Fiji", "Finland", "France", "Gabon",
        "Gambia, the", "Georgia", "Germany", "Ghana", "Greece", "Grenada",
        "Guatemala", "Guinea", "Guyana", "Haiti", "Holland (also Netherlands)",
        "Honduras", "Hungary", "Iceland", "India", "Indonesia", "Iran", "Iraq",
        "Ireland, Republic of", "Italy", "Jamaica", "Japan", "Jordan",
        "Kazakhstan", "Kenya", "Kuwait", "Laos", "Latvia", "Lebanon", "Libya",
        "Liechtenstein", "Lithuania", "Luxembourg", "Macedonia", "Madagascar",
        "Malawi", "Malaysia", "Maldives", "Mali", "Malta", "Mauritania",
        "Mauritius", "Mexico", "Moldova", "Monaco", "Mongolia", "Montenegro",
        "Morocco", "Mozambique", "Myanmar see Burma", "Namibia", "Nepal",
        "Netherlands, the (see Holland)", "New Zealand", "Nicaragua", "Niger",
        "Nigeria", "North Korea", "Norway", "Oman", "Pakistan", "Panama",
        "Papua New Guinea", "Paraguay", "Peru", "the Philippines", "Poland",
        "Portugal", "Qatar", "Romania", "Russia", "Rwanda", "Saudi Arabia",
        "Scotland", "Senegal", "Serbia", "Seychelles, the", "Sierra Leone",
        "Singapore", "Slovakia", "Slovenia", "Solomon Islands", "Somalia",
        "South Africa", "South Korea", "Spain", "Sri Lanka", "Sudan",
        "Suriname", "Swaziland", "Sweden", "Switzerland", "Syria", "Taiwan",
        "Tajikistan", "Tanzania", "Thailand", "Togo", "Trinidad and Tobago",
        "Tunisia", "Turkey", "Turkmenistan", "Tuvalu", "Uganda", "Ukraine",
        "United Arab Emirates (UAE)", "United Kingdom (UK)",
        "United States of America (USA)", "Uruguay", "Uzbekistan", "Vanuatu",
        "Vatican City", "Venezuela", "Vietnam", "Wales", "Western Samoa",
        "Yemen", "Yugoslavia", "Zaire", "Zambia", "Zimbabwe"],
    "emirates": ["Dubai", "Sharjah", "Abu Dhabi", "Fujairah", "RAK", "UAQ",
                 "Ajman"],
    "free_zones": ["NA", "Abu Dhabi Airport Free Zone",
                   "Abu Dhabi Ports Company", "Ahmed Bin Rashid FZ",
                   "Ajman Free Zone Authority", "Dubai Academic City",
                   "Dubai Airport Freezone"],
}


def _kind_for(kind, source):
    """Normalise kind where the source dictates it. See module docstring."""
    if source in ("bank_system", "intake"):
        return "fetch"
    if source == "formula":
        return "derive"
    return kind


def _f(cell, label, type_, kind, source=None, units=None, formula=None,
       enum=None, note=None, alt_source=None):
    """One input cell.

    cell       A1-style reference on the section's sheet (`LA` unless stated).
    type_      text | prose | money | number | percent | date | flag | enum
    kind       extract | fetch | derive | manual  (see module docstring)
    source     docType the value comes from, for kind="extract".
    units      "AED" or "AED" for money fields. The sheet mixes both.
    formula    The template's own formula, verbatim, for kind="derive".
    alt_source A second docType that also states this value, read only when the
               first is absent. Exists because several SME cells have a
               documentary source AND an RM-declared one - average stock is in a
               stock statement when there is one and in the Call Report when
               there is not - and calling such a cell "source document not
               uploaded" while the Call Report sits in the pack would be wrong.
    """
    return {"cell": cell, "label": label, "type": type_,
            "kind": _kind_for(kind, source), "source": source,
            "alt_source": alt_source, "units": units,
            "formula": formula, "enum": enum, "note": note}


def _col(col, label, type_, kind, source=None, units=None, formula=None,
         enum=None, note=None, alt_source=None, row_sources=None):
    """One column of a repeating-row table. Same contract as _f, minus the row.

    row_sources: {row: (source, alt_source)} where one row of the column reads
    from a different document order than the rest (the FY'25 row of Financial
    Highlights comes off the prior LA first, the other years off the corporate
    tax return first).
    """
    out = {"col": col, "label": label, "type": type_,
           "kind": _kind_for(kind, source), "source": source,
           "alt_source": alt_source, "units": units,
           "formula": formula, "enum": enum, "note": note}
    if row_sources:
        out["row_sources"] = {int(k): tuple(v) for k, v in row_sources.items()}
    return out


def _fields(key, title, rows, fields, note=None, sheet=SHEET_LA):
    """A section of discrete named cells."""
    return {"key": key, "title": title, "shape": "fields", "rows": rows,
            "sheet": sheet, "fields": fields, "note": note}


def _table(key, title, rows, header_row, first_row, last_row, columns,
           total_row=None, note=None, sheet=SHEET_LA):
    """A section of repeating rows sharing one column layout.

    first_row..last_row is the writable band. total_row, when present, is a
    formula row and must never be written directly.
    """
    return {"key": key, "title": title, "shape": "table", "rows": rows,
            "sheet": sheet, "header_row": header_row, "first_row": first_row,
            "last_row": last_row, "columns": columns, "total_row": total_row,
            "note": note}


# ---------------------------------------------------------------------------
# The LA sheet, in sheet order.
# ---------------------------------------------------------------------------

SECTIONS = [

    _fields("header", "Cover Summary", "R1:R21", [
        _f("L2", "Template version", "text", "derive", "formula",
           note="Constant for the template release; assert it matches "
                "TEMPLATE_VERSION before writing any other cell."),
        _f("A2", "Cover title", "text", "derive", "formula",
           formula='="COVER SUMMARY - "&A59&" , CIF#"&C59'),
        _f("A5", "Date", "date", "manual", "manual"),
        _f("B5", "LA Ref No.", "text", "manual", "bank_system",
           note="e.g. ER/SME/2026/795. Allocated by the LA workflow."),
        _f("C5", "Request Type", "enum", "manual", "manual",
           enum="request_type",
           note="Renewal for this path. Gates SICR/UTP (B10/E10 return "
                "'Not applicable' when New) and the CAM reference check."),
        _f("D5", "Product Type", "enum", "manual", "manual",
           enum="product_type"),
        _f("E5", "iBPS Work Item No.", "text", "manual", "bank_system"),
        _f("F5", "PY LA Reference No.", "text", "extract", "la_prior",
           alt_source="correspondence",
           note="e.g. SFR/SME/2025/213. Renewals only. Read from the prior "
                "LA itself, the PY LA approval email chain, or the SCC "
                "document - never from this year's workflow reference."),
        _f("G5", "Type of LA", "enum", "manual", "manual", enum="type_of_la"),
        _f("H5", "Strategy", "enum", "manual", "manual",
           enum="strategy",
           note="New, Hold, Grow or Exit - picked from the dropdown, the "
                "same vocabulary the bank template's List Sheet carries."),
        _f("I5", "Simplified Questionnaire", "flag", "manual", "manual",
           enum="yes_no",
           note="Yes routes the case through the Simplified Questionnaire "
                "for TWC renewals instead of the full assessment."),
        # The exposure print-out names the RM in its header, under this cell's own
        # wording. Left `manual` in kind because the AVP and VP above it are not on
        # any document and the reviewer confirms the trio together, but naming the
        # source stops the one name the pack does state being retyped from it.
        # K4:K6 hold the designation the template prints beside each name and
        # lets the RM change from its dropdown (UAT 29 Oct, Brightway: "K4-K6 to
        # be made available on the CLIP Platform"). Left blank, the template's
        # own label (Relationship Manager / AVP / VP) stays in the file. The
        # name list offered in L follows the designation picked in K.
        _f("K4", "Designation (Relationship Manager)", "enum", "manual",
           "manual", enum="rm_designation",
           note="Blank keeps the template's 'Relationship Manager'."),
        _f("K5", "Designation (Associate Vice President)", "enum", "manual",
           "manual", enum="rm_designation",
           note="Blank keeps the template's 'Associate Vice President'."),
        _f("K6", "Designation (Vice President)", "enum", "manual", "manual",
           enum="vp_designation",
           note="Blank keeps the template's 'Vice President'."),
        _f("L4", "Relationship Manager", "enum", "manual", "bank_system",
           alt_source="bank_exposure", enum="rm_names"),
        _f("L5", "Associate Vice President", "enum", "manual", "bank_system",
           enum="vp_names"),
        _f("L6", "Vice President", "enum", "manual", "bank_system",
           enum="vp_names"),
        _f("A8", "Account Restructure", "flag", "manual", "manual",
           enum="yes_no"),
        _f("B8", "Restructure Code", "enum", "manual", "manual",
           enum="restructure_code"),
        _f("C8", "Distress/Non-Distress", "enum", "manual", "manual",
           enum="distress"),
        _f("D8", "IFRS Stage", "enum", "manual", "manual", enum="ifrs_stage"),
        _f("E8", "DPD", "number", "extract", "cmr"),
        _f("G8", "Big Nudge Ref #", "text", "manual", "bank_system"),
        _f("H8", "Islamic / Conventional", "enum", "manual", "manual",
           enum="islamic_conventional",
           note="Stated in the Previous Year LA (bank annotation). Renewals "
                "carry it over; manual for NTB."),
        # K8:K10, the designation of the appraiser / supporter / approver
        # beside the J8:J10 labels (UAT 29 Oct, Brightway: "The K8-K10 section is
        # to be added to the CLIP Platform"). The template's only list here is
        # K8's; K9 and K10 are free text in the template, and offer the List
        # Sheet's Approving Authority values here.
        _f("K8", "Designation (Appraised By)", "enum", "manual", "manual",
           enum="credit_designation"),
        _f("K9", "Designation (Supported By)", "enum", "manual", "manual",
           enum="approving_authority"),
        _f("K10", "Designation (Approving Authority)", "enum", "manual",
           "manual", enum="approving_authority"),
        _f("L8", "Appraised By", "enum", "manual", "manual",
           enum="appraised_by"),
        _f("L9", "Supported By", "enum", "manual", "manual",
           enum="approvers"),
        _f("L10", "Approving Authority", "enum", "manual", "manual",
           enum="approvers"),
        _f("B10", "Qualifies under SICR", "enum", "derive", "formula",
           formula='=IF(C5="New","Not applicable",'
                   'IF(OR(COUNTBLANK(\'SICR checklist\'!D11:D13)>0,'
                   "COUNTBLANK('SICR checklist'!D15:D29)>0),"
                   '"kindly fill the SICR checklist",'
                   'IF(OR(COUNTIF(\'SICR checklist\'!D11:D13,"Y")>0,'
                   'COUNTIF(\'SICR checklist\'!D15:D29,"Y")>0),"Yes","No")))',
           note="Any single Y across the 3 deferral + 15 wholesale SICR "
                "criteria flips this to Yes. Blanks are an error state, not No."),
        _f("E10", "Qualifies under UTP", "enum", "derive", "formula",
           formula='=IF(C5="New","Not applicable",'
                   'IF(OR(COUNTBLANK(\'UTP checklist\'!D8:D17)>0,'
                   "COUNTBLANK('UTP checklist'!D21:D34)>0),"
                   '"kindly fill the UTP checklist",'
                   'IF(OR(COUNTIF(\'UTP checklist\'!D8:D17,"Y")>0,'
                   'COUNTIF(\'UTP checklist\'!D21:D34,"Y")>0),"Yes","No")))',
           note="Any single Y across the 10 general + 14 wholesale UTP "
                "criteria flips this to Yes."),
        _f("B11", "SICR Code", "text", "derive", "formula",
           formula='=IF(B10="YES","SICR-SIGNIFICANT INCREASE IN CREDIT RISK","NA")'),
        _f("I13", "Credit Policy Breach/Deviation for proposed request",
           "flag", "manual", "manual", enum="yes_no"),
        _f("E14", "Risk Approval (for Policy Breaches)", "enum", "manual",
           "manual", enum="met"),
        _f("L13", "Proposed Limit", "money", "derive", "formula",
           units="AED", formula="=E25"),
        _f("L14", "Proposed Security", "money", "derive", "formula",
           units="AED", formula="=F25"),
        _f("L15", "Proposed Clean Exp", "money", "derive", "formula",
           units="AED", formula="=G25"),
        _f("L16", "CL rating", "text", "derive", "formula", formula="=J59"),
        _f("B21", "Expat Risk", "flag", "manual", "manual", enum="yes_no"),
        _f("E21", "Overseas Risk", "flag", "manual", "manual", enum="yes_no"),
        _f("H21", "Name Lending", "flag", "manual", "manual", enum="yes_no",
           note="Bank rule (meeting decision): the bank does not do name "
                "lending - the answer is always No. Kept as a manual "
                "dropdown so the RM confirms it."),
    ]),

    _table("policy_breaches", "Credit Policy Breaches and Deviations",
           "R15:R19", 15, 15, 19, [
               _col("B", "Credit Policy Breach", "enum", "manual", "manual",
                    enum="breaches"),
               _col("D", "Breach New/Existing", "enum", "manual", "manual",
                    enum="new_existing"),
               _col("E", "Risk Approval", "enum", "manual", "manual",
                    enum="met"),
               _col("G", "Credit Policy Deviation", "enum", "manual", "manual",
                    enum="deviations"),
               _col("I", "Deviation New/Existing", "enum", "manual", "manual",
                    enum="new_existing"),
           ],
           note="Defaults to 'NA - Within policy parameters' when I13 is No. "
                "The Credit Tracker carries only the first three breaches "
                "(T2:V2), so a fourth or fifth breach is invisible to MIS."),

    _fields("facility_snapshot", "Facility Snapshot", "R23:R29", [
        _f("A25", "Approved Limit", "money", "derive", "formula", units="AED",
           formula="=B25+C25"),
        # CMR first, prior LA second (bank feedback, Oct 2026). The CMR's split is
        # used only where Tangible + Intangible reconciles to its Parent limit.
        _f("B25", "Approved Security", "money", "extract", "la_prior",
           units="AED", alt_source="cmr",
           note="As per PY LA (bank, 22 Oct): what last year's LA proposed "
                "is what was approved, so this reads the prior LA's Proposed "
                "Security. The CMR's tangible figure stands in without one."),
        _f("C25", "Approved Clean Exp", "money", "extract", "la_prior",
           units="AED", alt_source="cmr",
           note="As per PY LA: the prior LA's Proposed Clean Exposure; the "
                "CMR's intangible figure stands in."),
        _f("D25", "Current Expiry Date", "date", "extract", "la_prior",
           alt_source="cmr",
           note="As per PY LA: the prior LA's Proposed Limit Expiry Date; "
                "the CMR's limit expiry stands in."),
        # The template's own arithmetic: E25 is =F25+G25 and F25 / G25 are the
        # inputs. Declared the other way round (E25 extracted, G25 =E25-F25) the
        # extracted limit could never be written - the workbook writer leaves a
        # template formula alone - and the snapshot's E25 was a figure no cell of
        # the downloaded LA held (UAT 27 Oct).
        _f("E25", "Proposed Limit", "money", "derive", "formula", units="AED",
           formula="=F25+G25",
           note="The template's formula: security plus clean, which gives back "
                "the structure sheet's Total [Sought] - every outer limit, a "
                "credit card, CREL or term loan included (UAT 27 Oct)."),
        _f("F25", "Proposed Security", "money", "extract", "structure",
           units="AED",
           note="The security block's TOTAL row, FSV column (the tangible "
                "security at forced-sale value), of the latest structure "
                "sheet - not the Value column (UAT 26 Oct, Pradeep 8)."),
        _f("G25", "Proposed Clean Exp", "money", "extract", "structure",
           units="AED",
           note="The structure sheet prints the Total Sought and the security, "
                "never the clean portion: composed deterministically as Total "
                "Sought less F25, both as printed, and the cell's note says "
                "so. Excel's E25 (=F25+G25) then shows the Total Sought."),
        _f("H25", "Proposed Limit Expiry Date", "date", "manual", "manual",
           note="Drives the Call Report Scheduler's Next Review Date."),
        _f("I25", "Pricing Current", "text", "extract", "la_prior",
           note="Free text - pricing wordings vary (e.g. '1% per annum below "
                "SME Prime Rate', 'EIBOR + 3%'). From the Previous Year LA's "
                "proposed pricing, or the amended pricing where its approval "
                "remark changed it (UAT 27 Oct, Lalitha 2; manual by the 8 Oct "
                "meeting until then)."),
        _f("K25", "Pricing Proposed", "text", "extract", "structure",
           alt_source="term_sheet",
           note="From the Current Year Structure sheet's interest cell "
                "(bank annotation). Rates vary by facility; free text, not a "
                "dropdown."),
        # Credit Grade is NEVER auto-populated (user decision, Oct 2026): the
        # grade the bank holds moves after any print-out was taken, so the cell
        # stays blank in the fill-manually colour until the reviewer types it.
        _f("L25", "Credit Grade", "enum", "manual", "manual",
           enum="credit_grade",
           note="Always picked by the reviewer from the R-scale dropdown - no "
                "document populates this cell."),
        _f("B26", "Approved Security %", "percent", "derive", "formula",
           formula="=B25/A25"),
        _f("F26", "Proposed Security %", "percent", "derive", "formula",
           formula="=F25/E25"),
        _f("A29", "OD Limit", "money", "extract", "bank_exposure",
           units="AED"),
        _f("B29", "Avg Utilization", "money", "extract", "bank_statement",
           units="AED"),
        _f("C29", "Avg Usable Bal", "money", "derive", "formula", units="AED",
           formula="=A29-B29"),
        _f("D29", "Avg Credit Bal (last 6 Months - all Banks) (AED)", "money",
           "extract", "bank_statement",
           units="AED",
           note="Bank, 29 Oct (Pradeep): the average balance for ALL banks over the "
                "last 6 months as per the 6-month SAS - the same figure as C126, the "
                "total of the 6-month conduct table's Avg Balance column (C111:C125), "
                "shown here in AED. A SAS split across two workbooks for its account "
                "count is all in that table. Never an average computed from monthly "
                "closing balances."),
        _f("E29", "Avg Cash Margin", "money", "manual", "manual",
           units="AED"),
        _f("F29", "Total Usable Bal", "money", "derive", "formula",
           units="AED", formula="=C29+D29+E29"),
        _f("G29", "Total O/s", "money", "extract", "cmr", units="AED",
           note="From the borrower's BBG Customer Monitoring Report only: "
                "the Limit Details 'limit Utilization' figure as printed."),
        _f("H29", "Limit Utilization %", "percent", "derive", "formula",
           formula="=IFERROR(G29/A25,0)"),
        _f("I29", "Current Position", "enum", "manual", "manual",
           alt_source="bank_system", enum="current_position",
           note="e.g. Regular, Irregular. From the Customer Monitoring "
                "Report's own wording (bank annotation) - closed past-dues "
                "read Regular, open/uncleared read Past due. A position is "
                "a status the bank records, not a conclusion to be drawn "
                "from a balance."),
        # These three were manual only because nothing in the pack was read for
        # them. All three are printed on the Call Report the RM already files:
        # the visit date in its header, the ownership/signatory answer in its
        # "Any Change in Ownership / Signatory" cell, and the legal case in the
        # collections/remedial confirmation line.
        _f("J29", "Satisfactory Site/VP Visit Date", "date", "extract",
           "call_report"),
        _f("K29", "Ownership/Signatory Change?", "flag", "manual", "manual", alt_source="bank_exposure", enum="yes_no",
           note="The bank's own method is a COMPARISON: the CMR's recorded "
                "shareholding against the current Trade Licence. The Call "
                "Report's 'Any Change in Ownership / Signatory' answer is "
                "read where present; a mismatch between CMR and TL "
                "shareholding is the reviewer's cue to override."),
        _f("L29", "Legal Case?", "flag", "manual", "manual",
           enum="yes_no"),
    ]),

    _table("group_exposure", "Group Exposure Details", "R31:R44", 33, 34, 43, [
        _col("A", "Facility / Product Type", "text", "derive", "formula",
             note="Fixed ladder: SME, CREL, ABF, Term Loan/Finance, RBL/RIF, "
                  "Mortgage/Home Finance, Auto Loan/Finance, Credit card, "
                  "Leverage Loan/Finance, FIGP. Rows are positional - do not "
                  "reorder or the Total and CAM references break."),
             _col("B", "Borrowing entity Clean", "money", "extract",
                  "bank_exposure", units="AED",
                  note="From the Customer Monitoring Report (bank "
                       "annotation). Figures in the CMR limit details print "
                       "in AED 000. ABF split rule: EMI tenor under 2 years "
                       "-> 50% of total O/s clean; 2 years on -> 70% clean "
                       "(vehicle depreciation). Term loans and RBL/RIF are "
                       "fully clean; mortgage is fully secured. Credit "
                       "cards: the LIMIT, primary card only, every status "
                       "except CLSB counts."),
             _col("C", "Borrowing entity Security", "money", "extract",
                  "bank_exposure", units="AED",
                  note="CMR limit details - the tangible/security figure. "
                       "ABF complement of the clean split above."),
             _col("D", "Borrowing entity Total", "money", "derive", "formula",
                  units="AED", formula="=+C{row}+B{row}"),
             _col("E", "Borrowing entity Regular?", "flag", "extract",
                  "bank_exposure", enum="yes_no",
                  note="Per the CMR's conduct wording for this product's "
                       "accounts - never inferred from a balance."),
             _col("F", "Related entity Clean", "money", "extract",
                  "bank_exposure", units="AED",
                  note="From the related parties' own CMR / BBG reports, "
                       "cumulative across all shareholders and related "
                       "CIFs. Shareholder credit cards land here, not on "
                       "the borrowing entity."),
             _col("G", "Related entity Security", "money", "extract",
                  "bank_exposure", units="AED"),
             _col("H", "Related entity Total", "money", "derive", "formula",
                  units="AED", formula="=+G{row}+F{row}"),
             _col("I", "Related entity Regular?", "flag", "extract",
                  "bank_exposure", enum="yes_no"),
             _col("J", "Group Clean", "money", "derive", "formula",
                  units="AED", formula="=+F{row}+B{row}"),
             _col("K", "Group Security", "money", "derive", "formula",
                  units="AED", formula="=+G{row}+C{row}"),
             _col("L", "Group Total", "money", "derive", "formula",
                  units="AED", formula="=+K{row}+J{row}"),
           ],
           total_row=44,
           note="Total row 44 sums B34:B43 etc, EXCEPT J44 which is "
                "=SUM(J34:J41) and silently omits Leverage and FIGP. "
                "Transcribed as-is - do not 'fix' it, the CAM and Credit "
                "Tracker reconcile against the template's own number."),

    _fields("exposure_summary", "Group and Clean Exposure Summary",
            "R45:R55", [
        _f("C45", "Details on Group Exposure", "prose", "extract", "bank_exposure",
           alt_source="cmr",
           note="One line per party and product the Group Exposure table counts - "
                "whose exposure, which product, the amount (bank call 23 Nov). Low "
                "confidence: the reviewer confirms."),
        _f("B48", "RAKBANK Group Exposure", "money", "derive", "formula",
           units="AED", formula="=L44"),
        _f("B49", "RAKBANK Clean Exposure", "money", "derive", "formula",
           units="AED", formula="=J44"),
        _f("E48", "Total Other Bank Clean Exposure", "money", "derive",
           "formula", units="AED", formula="=I224"),
        _f("E49", "No of banks (other)", "number", "manual", "manual"),
        _f("E51", "Clean Exposure as % of 12 Months CTO", "percent", "derive",
           "formula", formula="=IFERROR(ROUNDUP((G25/1000)/B107,2),\"-\")",
           note="POLICY GATE: must not exceed 20% of annualised CTO per the "
                "Credit Underwriting Approach Checklist."),
        _f("G51", "Clean Exposure as % of 6 Months CTO", "percent", "derive",
           "formula", formula="=IFERROR(ROUNDUP((G25/1000)/B126,2),\"-\")"),
        # Was declared extract-from-manual, which is a contradiction: `manual` is
        # a person typing, not a document, so the cell counted as an extraction
        # gap against a source no extractor can ever read. The audited statements
        # state the headcount in the notes and the extractor already asks for it,
        # so that is the source. The MOL establishment list is the bank's own
        # mandated SME upload for the same figure and is the better one, but it is
        # not yet a declared docType, so it is named here rather than pretended.
        _f("C53", "Number of Employees", "text", "extract", "mol",
           alt_source="wps",
           note="Shown as 'Borrower: n; Branch: n; Co-Borrower: n' - the "
                "number of employees on each party's own MOL list, the "
                "borrower's branch establishments counted separately "
                "(bank, 23 Oct). The WPS / proof-of-staff list stands in "
                "where no MOL list is in the pack."),
        _f("H53", "Legal Case (collections/remedial confirmation)", "flag",
           "manual", "manual", enum="yes_no"),
        _f("C54", "CREL availed for real estate", "enum", "manual", "manual",
           enum="crel_availed"),
        _f("H54", "Re-pricing Flag", "flag", "manual", "manual",
           enum="yes_no",
           note="Yes if any product is linked to a floating or bank lending rate."),
        _f("C55", "Real Estate Code", "enum", "manual", "manual",
           enum="real_estate_code"),
    ]),

    _table("profile", "Profile", "R57:R63", 58, 59, 63, [
        _col("A", "Customer Name", "text", "extract", "trade_licence"),
        _col("C", "CIF#", "text", "extract", "cmr",
             note="The BBG / CRM report states it (bank annotation) when no "
                  "system feed is wired."),
        _col("D", "Constitution", "enum", "extract", "trade_licence",
             enum="constitution",
             note="LLC, FZE, Sole-proprietor, ... FZE and Sole-proprietor "
                  "change how CAM computes related-party RBL exposure. Read "
                  "off each party's licence legal form (UAT 27 Oct: captured "
                  "for borrower and co-borrower); blank when the form maps "
                  "to no dropdown entry."),
        _col("E", "Emirate", "enum", "extract", "trade_licence",
             enum="emirates"),
        _col("F", "Name of the FZ", "enum", "extract", "trade_licence",
             enum="free_zones"),
        _col("G", "Date of est.", "date", "extract", "trade_licence"),
        _col("H", "Banking Relation since", "date", "extract",
             "la_prior", alt_source="bank_exposure",
             note="Previous Year LA first (bank annotation); otherwise the "
                  "CIF Opened Date as the BBG Customer Monitoring Report "
                  "states it - never an account-opening or licence date."),
        _col("I", "Borrowing/Financing Relation since", "date", "extract",
             "la_prior",
             note="From the Previous Year LA's same cell (meeting decision "
                  "8 Oct): a 1-2 month disbursement drift is acceptable; do "
                  "not re-derive from account history."),
        _col("J", "CL rating", "text", "extract", "spread",
             alt_source="rating", enum="cl_rating",
             note="From the MRA sheet, filled for the borrower row and each "
                  "co-borrower row that has its own MRA. Credit Lens output "
                  "is the fallback when no MRA is in the pack."),
        _col("K", "Credit Grade", "enum", "manual", "manual",
             enum="credit_grade",
             note="Always picked by the reviewer - never auto-populated."),
        _col("L", "Borrower / Co-borrower", "enum", "manual", "manual",
             enum="borrower_role",
             note="Row 59 is the borrower. Rows 60-63 are co-borrowers, each "
                  "with its own trade licence, CBRB and personal AECB."),
    ],
           note="Up to 5 parties. Every downstream sheet keys off row 59 for "
                "the primary borrower."),

    _table("industry", "Industry and Activity", "R65:R70", 65, 66, 70, [
        _col("A", "Customer Name", "text", "derive", "formula",
             formula="=IF(A{offset}>0,A{offset},\"\")",
             note="Mirrors the matching profile row (66 -> 59, 67 -> 60, ...)."),
        _col("C", "Industry", "enum", "extract", "cmr", enum="industry",
             note="From the BBG Customer Monitoring Report, not the TL/MOA - "
                  "the bank's recorded industry is the one the LA reports."),
        _col("E", "Sector", "enum", "extract", "cmr", enum="sector_activity",
             note="From the BBG Customer Monitoring Report, not the TL/MOA."),
        _col("G", "Activity", "text", "derive", "formula",
             formula="=IF(E{row}>0,VLOOKUP(E{row},'List Sheet'!B:C,2,0),\" \")",
             note="Derived from Sector by lookup. Never entered directly."),
        _col("I", "Activity in Detail", "prose", "extract", "la_prior",
             alt_source="trade_licence",
             note="From the Previous Year LA's same field (bank annotation): "
                  "the customer-described activity, not the TL's list of ten "
                  "licensed activities of which the customer does two."),
        _col("L", "Effective LOB since", "date", "extract", "la_prior",
             alt_source="trade_licence",
             note="Renewals: from the Previous Year LA (meeting decision - "
                  "phase 1). NTB: left blank; deriving it means reading "
                  "possibly multiple MOAs for when the signatory joined, "
                  "deferred to phase 2."),
    ]),

    _fields("group", "Group", "R72:R73", [
        # All three group-system cells read the exposure print-out where the pack
        # holds one. It states the related CIFs outright, which is the whole point
        # of D73 - a related party is joined on its CIF, and a list of names is not
        # something the rest of the LA can key on. Group name and code come back
        # null when the print-out names no group, which is the correct answer for a
        # standalone obligor rather than a gap.
        _f("A73", "Group Name", "text", "extract", "cmr",
           note="Previous Year LA first (bank annotation); the GROUP CRM "
                "report where the pack holds one. Left BLANK when neither "
                "names a group - never inferred from name similarity or "
                "shared shareholders."),
        _f("B73", "Group Code", "text", "extract", "la_prior",
           alt_source="bank_exposure"),
        _f("C73", "Group CLR", "enum", "manual", "manual",
           enum="group_clr"),
        _f("D73", "Related CIFs", "text", "extract", "bank_exposure",
           note="Previous Year LA first (bank annotation), unless new "
                "shareholders; plus every CIF appearing in any uploaded "
                "exposure report OUTSIDE the borrower and co-borrowers - "
                "each related party's own CRM print states its CIF. The "
                "borrower's own CIF never appears here."),
    ]),

    _table("ownership", "Ownership Structure", "R75:R84", 76, 77, 84, [
        _col("A", "Name", "text", "extract", "trade_licence",
             alt_source="id",
             note="Trade Licence / Passport / MOA (bank annotation) - the "
                  "passport names partners some licences omit."),
        _col("C", "Relationship Type", "enum", "extract", "trade_licence",
             alt_source="la_prior", enum="ownership_relationship"),
        _col("D", "Nationality", "enum", "extract", "id", enum="countries"),
        _col("E", "% of Shareholding", "percent", "extract", "trade_licence",
             alt_source="la_prior",
             note="Trade Licence (or MOA); the Previous Year LA stands in "
                  "when no new MOA changes it (bank annotation). Abu Dhabi "
                  "and most non-Dubai/Ajman licences do not print "
                  "shareholding - MOA fallback, blank when neither has it."),
        _col("F", "Signatory", "flag", "manual", "manual", enum="yes_no",
             note="Yes where the BBG Customer Monitoring Report's "
                  "shareholding section marks the holder AUTH SIGNATORY. "
                  "EXCEPTION: when a new MOA is attached, the MOA's signing "
                  "authority governs instead - the monitoring report may "
                  "not have caught up."),
        _col("G", "Age", "number", "extract", "id"),
        _col("H", "Active", "flag", "manual", "manual", enum="yes_no"),
        _col("I", "Change in shareholding since past 12 months", "flag",
             "manual", "manual", enum="yes_no",
             note="Yes ONLY if an MOA addressing a shareholding change is "
                  "attached to this pack (bank annotation); no such MOA "
                  "means No. An attachment fact, not an extraction."),
        _col("J", "Visa Sponsor", "text", "extract", "id"),
        _col("K", "Mob. # [Signatory]", "text", "manual", "manual"),
    ],
           note="BORROWER's owners only - a co-borrower's owners seat here "
                "only when the case declares a co-borrower (meeting decision, "
                "20 Oct). The pack's related-entity and guarantor licences "
                "must not populate this table. Manual columns (Active, "
                "Mobile) stay EMPTY until the reviewer answers - never "
                "defaulted."),

    _table("financial_highlights", "Financial Highlights", "R85:R93", 86, 87,
           91, [
               _col("A", "Period", "text", "derive", "formula",
                    note="Fixed ladder: FYE'23, FYE'24, FYE'25, YTD, "
                         "Projected FYE'26. Positional. Rows 90 (YTD) and 91 "
                         "(Projected FYE'26) fill from the financial statements or "
                         "spread like FYE'25 (bank, 25 Oct; before that the YTD row "
                         "was left to the reviewer)."),
               _col("B", "Sales", "money", "extract", "corporate_tax",
                    alt_source="la_prior", units="AED '000",
                    row_sources={89: ("la_prior", "financials")},
                    note="The block is headed [AED in '000]: the figure is "
                         "thousands, as the analysts fill it. FY'23 and "
                         "FY'24: the corporate tax return of that year "
                         "first, then the prior LA, then the audited "
                         "statements / spread. FY'25: the prior LA first, "
                         "then the audited statements / spread, then the "
                         "corporate tax return (bank, 22 Oct)."),
               _col("C", "NP Margin % (before Tax)", "percent", "extract",
                    "corporate_tax", alt_source="la_prior",
                    row_sources={89: ("la_prior", "financials")},
                    note="Corporate tax first: taxable income / revenue - "
                         "taxable income is the margin before tax (bank, "
                         "23 Oct). Same year order as Sales."),
               _col("D", "NP Margin % (after Tax)", "percent", "derive",
                    "formula",
                    formula="=IFERROR((((B{row}*C{row})-(B{row}*C{row})*9%)"
                            "/B{row}),0)",
                    note="UAE corporate tax at 9%. Per the sheet note, DSCR "
                         "and ICR must be based on the PAT figure. Reduces to "
                         "C*0.91, but keep the formula as written so the "
                         "rendered LA matches the workbook."),
               _col("E", "Comments", "prose", "manual", "manual",
                    note="Sales period covered, e.g. 'Sales period Jan25 to "
                         "December25'."),
           ],
           note="Row 92 carries the standing instruction to quote NPM as per "
                "the latest Corporate Tax filed. Row 93 is free-text comment "
                "on any drop or spike in sales or profitability. In the live "
                "sample C88 is the text `0.70 rather than a number, which "
                "silently zeroes D88 - worth a validation warning. "
                "NON-FINANCIAL CASES (meeting decision): when the pack holds "
                "no financial statements, leave every figure BLANK in phase 1 "
                "- the RM supplies the figures (his Excel); never estimate "
                "from bank statements or other documents. In practice the "
                "analyst's non-financial LA carries the RM's own figures "
                "(Green Mode, Jul 2026), so the spread - the RM's sheet - "
                "fills the block on such packs too."),

    _table("banking_conduct_12m", "Banking Conduct - 12 Months Performance",
           "R95:R107", 96, 97, 106, [
               _col("A", "Bank Name", "text", "extract", "bank_statement",
                    enum="banks",
                    note="Includes the currency, e.g. 'RAK AED'."),
               _col("B", "CTO", "money", "extract", "bank_statement",
                    units="AED",
                    note="Credit turnover. Per the sheet footnote this "
                         "EXCLUDES returned cheques, margin refunds and "
                         "reversals, inter-account movement, currency "
                         "transfers and related-party non-sales receipts."),
               _col("C", "Avg Balance", "money", "extract", "bank_statement",
                    units="AED",
                    note="For an OD, state the OD limit and average "
                         "utilisation instead."),
               _col("D", "Inward Returns - No.", "number", "extract",
                    "bank_statement"),
               _col("E", "Inward Returns - Amt", "money", "extract",
                    "bank_statement", units="AED"),
               _col("F", "Inward Returns Re-presented - No.", "number",
                    "extract", "bank_statement"),
               _col("G", "Inward Returns Re-presented - Amt", "money",
                    "extract", "bank_statement", units="AED"),
               _col("H", "Outward Returns - No.", "number", "extract",
                    "bank_statement"),
               _col("I", "Outward Returns - Amt", "money", "extract",
                    "bank_statement", units="AED"),
               _col("J", "Outward Returns Re-presented - No.", "number",
                    "extract", "bank_statement"),
               _col("K", "Outward Returns Re-presented - Amt", "money",
                    "extract", "bank_statement", units="AED"),
               _col("L", "Outward Return %", "percent", "derive", "formula",
                    formula="=IFERROR((I{row}-K{row})/B{row},0)",
                    note="Net of re-presentations. POLICY GATE: >10% is a "
                         "listed breach."),
           ],
           total_row=107,
           note="Period is stated in E95 (from) and G95 (till). B107 is the "
                "12M group CTO and feeds the clean-exposure ratio at E51. "
                "One row per bank from the Perfios / SAS analysis. The "
                "inward and outward return counts and amounts include ONLY "
                "returns whose stated reason is NON-TECHNICAL (insufficient "
                "funds, account closed, account frozen/blocked). Technical "
                "returns - signature mismatch, date or amount discrepancy, "
                "presentation or clearing errors - are excluded from every "
                "figure in this block."),

    _fields("banking_conduct_periods", "Banking Conduct Periods", "R95:R109", [
        _f("E95", "12M period from", "date", "extract", "bank_statement"),
        _f("G95", "12M period till", "date", "extract", "bank_statement"),
        _f("E109", "6M period from", "date", "extract", "bank_statement"),
        _f("G109", "6M period till", "date", "extract", "bank_statement"),
    ]),

    # The Total rows of the two conduct blocks. The template sums only column
    # B (CTO) for itself; analysts hand-key C through L on both live memos,
    # and the keyed figures equal SUM over the band exactly (verified in the
    # camtotals work - CAM rows 84/100 mirror these cell for cell). Declared
    # as derive cells so the totals stand on the same extracted rows the band
    # carries. L is the outward-return % net of re-presentations over the
    # totals, the same arithmetic as the band's per-row L-column formula.
    _fields("la_conduct_totals", "Banking Conduct - Total Rows",
            "R107:R126", [
        _f("B107", "12M Total - CTO", "money", "derive", "formula",
           units="AED '000", formula="=SUM(LA!B97:B106)"),
        _f("C107", "12M Total - Avg Balance", "money", "derive", "formula",
           units="AED '000", formula="=SUM(LA!C97:C106)"),
        _f("D107", "12M Total - Inward Returns No.", "number", "derive",
           "formula", formula="=SUM(LA!D97:D106)"),
        _f("E107", "12M Total - Inward Returns Amt", "money", "derive",
           "formula", units="AED", formula="=SUM(LA!E97:E106)"),
        _f("F107", "12M Total - Inward Re-presented No.", "number", "derive",
           "formula", formula="=SUM(LA!F97:F106)"),
        _f("G107", "12M Total - Inward Re-presented Amt", "money", "derive",
           "formula", units="AED", formula="=SUM(LA!G97:G106)"),
        _f("H107", "12M Total - Outward Returns No.", "number", "derive",
           "formula", formula="=SUM(LA!H97:H106)"),
        _f("I107", "12M Total - Outward Returns Amt", "money", "derive",
           "formula", units="AED", formula="=SUM(LA!I97:I106)"),
        _f("J107", "12M Total - Outward Re-presented No.", "number",
           "derive", "formula", formula="=SUM(LA!J97:J106)"),
        _f("K107", "12M Total - Outward Re-presented Amt", "money", "derive",
           "formula", units="AED", formula="=SUM(LA!K97:K106)"),
        _f("L107", "12M Total - Outward Return %", "percent", "derive",
           "formula",
           formula="=IFERROR((SUM(LA!I97:I106)-SUM(LA!K97:K106))"
                   "/SUM(LA!B97:B106),0)"),
        _f("B126", "6M Total - CTO", "money", "derive", "formula",
           units="AED '000", formula="=SUM(LA!B111:B125)"),
        _f("C126", "6M Total - Avg Balance", "money", "derive", "formula",
           units="AED '000", formula="=SUM(LA!C111:C125)"),
        _f("D126", "6M Total - Inward Returns No.", "number", "derive",
           "formula", formula="=SUM(LA!D111:D125)"),
        _f("E126", "6M Total - Inward Returns Amt", "money", "derive",
           "formula", units="AED", formula="=SUM(LA!E111:E125)"),
        _f("F126", "6M Total - Inward Re-presented No.", "number", "derive",
           "formula", formula="=SUM(LA!F111:F125)"),
        _f("G126", "6M Total - Inward Re-presented Amt", "money", "derive",
           "formula", units="AED", formula="=SUM(LA!G111:G125)"),
        _f("H126", "6M Total - Outward Returns No.", "number", "derive",
           "formula", formula="=SUM(LA!H111:H125)"),
        _f("I126", "6M Total - Outward Returns Amt", "money", "derive",
           "formula", units="AED", formula="=SUM(LA!I111:I125)"),
        _f("J126", "6M Total - Outward Re-presented No.", "number", "derive",
           "formula", formula="=SUM(LA!J111:J125)"),
        _f("K126", "6M Total - Outward Re-presented Amt", "money", "derive",
           "formula", units="AED", formula="=SUM(LA!K111:K125)"),
        _f("L126", "6M Total - Outward Return %", "percent", "derive",
           "formula",
           formula="=IFERROR((SUM(LA!I111:I125)-SUM(LA!K111:K125))"
                   "/SUM(LA!B111:B125),0)"),
    ],
            note="B107/B126 are declared as the template's own SUM so the page "
                 "computes them too: the bank's CTO/VAT and CTO/Sales variance "
                 "(I151, I152) and the clean-exposure ratios read them. The "
                 "workbook keeps the template formula as written."),

    # Last year's figures under this year's (UAT 29 Oct, Brightway 5): the spacer
    # row 108 below the 12-month Total takes the prior LA's own 12M Total CTO and
    # Avg Balance, labelled "PY figures". It sits outside SUM(B97:B106), so B107
    # and every ratio reading it are unchanged. The 6-month block has no free row
    # for the same: 127 holds the other-bank comment, and inserting a row would
    # move every address below it - left for the bank to decide.
    _fields("py_conduct", "Banking Conduct - PY figures", "R108:R108", [
        _f("A108", "PY figures label", "text", "extract", "la_prior",
           note="Reads 'PY figures' when the prior LA states either figure."),
        _f("B108", "PY 12M Total - CTO", "money", "extract", "la_prior",
           units="AED '000",
           note="The prior LA's own 12-month conduct Total CTO, as printed."),
        _f("C108", "PY 12M Total - Avg Balance", "money", "extract",
           "la_prior", units="AED '000",
           note="The prior LA's own 12-month conduct Total Avg Balance."),
    ]),

    _table("banking_conduct_6m", "Banking Conduct - 06 Months Performance",
           "R109:R126", 110, 111, 125, [
               _col("A", "Bank Name", "text", "extract", "bank_statement",
                    enum="banks"),
               _col("B", "CTO", "money", "extract", "bank_statement",
                    units="AED"),
               _col("C", "Avg Balance", "money", "extract", "bank_statement",
                    units="AED"),
               _col("D", "Inward Returns - No.", "number", "extract",
                    "bank_statement"),
               _col("E", "Inward Returns - Amt", "money", "extract",
                    "bank_statement", units="AED"),
               _col("F", "Inward Returns Re-presented - No.", "number",
                    "extract", "bank_statement"),
               _col("G", "Inward Returns Re-presented - Amt", "money",
                    "extract", "bank_statement", units="AED"),
               _col("H", "Outward Returns - No.", "number", "extract",
                    "bank_statement"),
               _col("I", "Outward Returns - Amt", "money", "extract",
                    "bank_statement", units="AED"),
               _col("J", "Outward Returns Re-presented - No.", "number",
                    "extract", "bank_statement"),
               _col("K", "Outward Returns Re-presented - Amt", "money",
                    "extract", "bank_statement", units="AED"),
               _col("L", "Outward Return %", "percent", "derive", "formula",
                    formula="=IFERROR((I{row}-K{row})/B{row},0)"),
           ],
           total_row=126,
           note="B126 is the 6M group CTO. It feeds the clean-exposure ratio "
                "at G51, the CTO-vs-VAT variance at I151 and the CTO-vs-sales "
                "variance at I152 - the three hardest policy gates in the LA. "
                "The band is 15 rows deep versus 10 for the 12M table. "
                "Return counts and amounts carry NON-TECHNICAL reasons only, "
                "same rule as the 12M table."),

    _fields("banking_conduct_comments", "Banking Conduct Comments",
            "R127:R128", [
        _f("A127", "Comment on other bank details", "prose", "manual",
           "manual",
           note="Why another bank shows minimal activity: EMI servicing only, "
                "inter-bank transfers only, secondary bank, and so on."),
        _f("A128", "Comment - Perfios FCU Indicators", "prose", "manual",
           "manual",
           note="Fraud-control-unit indicators raised by Perfios and why they "
                "do or do not affect business CTO."),
    ]),

    _table("inward_return_detail",
           "Inward cheque / direct debit returns re-presented and cleared",
           "R130:R141", 131, 132, 141, [
               _col("A", "Type", "enum", "extract", "bank_statement",
                    enum="inward_return_type"),
               _col("B", "Date of Return", "date", "extract",
                    "bank_statement"),
               _col("C", "Cheque #", "text", "extract", "bank_statement"),
               _col("D", "Amount", "money", "extract", "bank_statement",
                    units="AED"),
               _col("F", "Date of clearance", "date", "extract",
                    "bank_statement"),
               _col("H", "EOD available usable balance", "prose", "extract",
                    "bank_statement",
                    note="Free text, per bank, e.g. 'RAK : AED 547,132'."),
               _col("J", "Remarks", "prose", "manual", "manual"),
           ]),

    _fields("corporate_tax", "Other Quantitative Info - A. Corporate Tax",
            "R143:R163", [
        _f("A144", "Corporate Tax period", "text", "extract", "corporate_tax",
           note="Section heading carries the FYE, e.g. \"FYE'2024\"."),
        _f("B145", "Sales", "money", "extract", "corporate_tax", units="AED",
           alt_source="spread",
           note="EXACT figure as the tax return prints it - raw AED, never "
                "rescaled to thousands (business instruction, 20 Oct 2026)."),
        _f("B146", "Net Profit", "money", "extract", "corporate_tax",
           units="AED", alt_source="spread"),
        _f("B147", "NPM", "percent", "derive", "formula", formula="=B146/B145"),
        _f("B148", "EBITDA", "money", "extract", "corporate_tax", units="AED",
           alt_source="spread"),
        _f("B149", "EBITDA Margin", "percent", "derive", "formula",
           formula="=B148/B145"),
        _f("B150", "EQUITY", "money", "extract", "financials", units="AED"),
        _f("B151", "Audit Opinion", "text", "extract", "financials",
           note="Qualified, Unqualified, and so on. A qualified opinion is a "
                "risk flag the credit comments must address."),
        _f("A163", "Comment on Corporate Tax", "prose", "manual", "manual"),
    ],
            note="Raw AED here, unlike most of the sheet: exact figures as filed, "
                 "never scaled to thousands (business instruction, 20 Oct 2026; "
                 "confirmed for production 21 Oct)."),

    # Jul 2026 layout: the co-borrower's own corporate tax filing, directly under
    # the VAT block. Same rows and order as block A, offset by ten. The workbook
    # ships these cells without the NPM / EBITDA-margin formulas block A has, so
    # the formulas are declared here and the blank template carries them.
    _fields("corporate_tax_coborrower",
            "Other Quantitative Info - A. Corporate Tax (Co-borrower)",
            "R154:R161", [
        _f("A154", "Corporate Tax period", "text", "extract",
           "corporate_tax_coborrower",
           note="Heading carries the co-borrower's FYE, e.g. \"FYE'2024\"."),
        _f("B155", "Sales", "money", "extract", "corporate_tax_coborrower",
           units="AED"),
        _f("B156", "Net Profit", "money", "extract", "corporate_tax_coborrower",
           units="AED"),
        _f("B157", "NPM", "percent", "derive", "formula", formula="=B156/B155"),
        _f("B158", "EBITDA", "money", "extract", "corporate_tax_coborrower",
           units="AED"),
        _f("B159", "EBITDA Margin", "percent", "derive", "formula",
           formula="=B158/B155"),
        _f("B160", "EQUITY", "money", "extract", "corporate_tax_coborrower",
           units="AED", alt_source="financials_coborrower"),
        _f("B161", "Audit Opinion", "text", "extract", "financials_coborrower",
           alt_source="corporate_tax_coborrower"),
    ],
            note="Filled only when the case has a co-borrower and its corporate "
                 "tax return is in the pack. Raw AED, exact figures as filed."),

    _table("vat", "Other Quantitative Info - B. Value Added Tax", "R144:R151",
           145, 146, 149, [
               _col("D", "Quarter label", "text", "derive", "formula",
                    note="Fixed: 1st, 02nd, 03rd, 04th Quarter."),
               _col("E", "Period", "text", "extract", "vat_returns",
                    note="e.g. '01/06/2025 - 31/08/2025'."),
               _col("F", "Sales", "money", "extract", "vat_returns",
                    units="AED",
                    note="Bank rule (UAT 26-27 Oct): standard-rated supplies "
                         "1a-1g + zero-rated (box 4) + exempt (box 5). Not box 8, "
                         "which also carries reverse charge, imports and "
                         "adjustments. Each box is read as printed and added on "
                         "save; a quarter whose 1a-1g lines were not read stays "
                         "blank."),
               _col("G", "Payable Tax", "money", "extract", "vat_returns",
                    units="AED"),
               _col("H", "Paid on", "date", "extract", "vat_returns"),
           ],
           note="Four rolling quarters, oldest first."),

    _fields("vat_variance", "VAT and CTO Variance", "R150:R164", [
        _f("F150", "Last 4 Quarter Sales", "money", "derive", "formula",
           units="AED", formula="=SUM(F146:F149)"),
        _f("F151", "Last 2 Quarter Sales", "money", "derive", "formula",
           units="AED", formula="=F148+F149"),
        _f("I151", "CTO VAT Variance (06 Mths)", "percent", "derive",
           "formula", formula='=IFERROR((F151/1000)/(B126)-1,"")',
           note="POLICY GATE: variance beyond 20% must be explained at A164. "
                "Compares VAT-declared sales for the last 2 quarters against "
                "the 6M group CTO."),
        _f("I152", "CTO Sales Variance (06 Mths)", "percent", "derive",
           "formula", formula="=((B126/6)*12-B89)/B89",
           note="Annualises the 6M CTO and compares it to FYE'25 sales. "
                "Structurally not like-for-like when the periods differ, "
                "which is exactly the objection A164 has to answer."),
        _f("A164", "Comment on VAT and CTO, including variance if >20%",
           "prose", "manual", "manual"),
    ]),

    _fields("receivables", "Other Quantitative Info - C. Receivables",
            "R166:R171", [
        _f("A167", "Receivables as at (date)", "date", "extract",
           "receivables_ageing"),
        # The single figure the template's "Current Receivables as at ..." line
        # carries (Jun LA!C157; UAT 27 Oct: "Receivables table - total should
        # show in Cell C157"). The schedule's own total, as the total column on
        # row 169 shows it.
        _f("C167", "Current Receivables - total", "money", "extract",
           "receivables_ageing", units="AED '000"),
        # The customer's own ageing buckets, left to right, then a Total column
        # straight after the last one (bank, 23 Oct: "ageing days has to follow
        # the format the customer gives in the ageing report"). Row 168 carries
        # the schedule's labels as printed, row 169 the amounts in AED '000, row
        # 170 each bucket's share of the total. Eleven columns, B to L.
        _f("B168", "Ageing bucket 1 - label", "text", "extract",
           "receivables_ageing"),
        _f("C168", "Ageing bucket 2 - label", "text", "extract",
           "receivables_ageing"),
        _f("D168", "Ageing bucket 3 - label", "text", "extract",
           "receivables_ageing"),
        _f("E168", "Ageing bucket 4 - label", "text", "extract",
           "receivables_ageing"),
        _f("F168", "Ageing bucket 5 - label", "text", "extract",
           "receivables_ageing"),
        _f("G168", "Ageing bucket 6 - label", "text", "extract",
           "receivables_ageing"),
        _f("H168", "Ageing bucket 7 - label", "text", "extract",
           "receivables_ageing"),
        _f("I168", "Ageing bucket 8 - label", "text", "extract",
           "receivables_ageing"),
        _f("J168", "Ageing bucket 9 - label", "text", "extract",
           "receivables_ageing"),
        _f("K168", "Ageing bucket 10 - label", "text", "extract",
           "receivables_ageing"),
        _f("L168", "Ageing bucket 11 - label", "text", "extract",
           "receivables_ageing"),
        _f("B169", "Ageing bucket 1 - amount", "money", "extract",
           "receivables_ageing", units="AED '000"),
        _f("C169", "Ageing bucket 2 - amount", "money", "extract",
           "receivables_ageing", units="AED '000"),
        _f("D169", "Ageing bucket 3 - amount", "money", "extract",
           "receivables_ageing", units="AED '000"),
        _f("E169", "Ageing bucket 4 - amount", "money", "extract",
           "receivables_ageing", units="AED '000"),
        _f("F169", "Ageing bucket 5 - amount", "money", "extract",
           "receivables_ageing", units="AED '000"),
        _f("G169", "Ageing bucket 6 - amount", "money", "extract",
           "receivables_ageing", units="AED '000"),
        _f("H169", "Ageing bucket 7 - amount", "money", "extract",
           "receivables_ageing", units="AED '000"),
        _f("I169", "Ageing bucket 8 - amount", "money", "extract",
           "receivables_ageing", units="AED '000"),
        _f("J169", "Ageing bucket 9 - amount", "money", "extract",
           "receivables_ageing", units="AED '000"),
        _f("K169", "Ageing bucket 10 - amount", "money", "extract",
           "receivables_ageing", units="AED '000"),
        _f("L169", "Ageing bucket 11 - amount", "money", "extract",
           "receivables_ageing", units="AED '000"),
        _f("B170", "Ageing bucket 1 - % of total", "percent", "extract",
           "receivables_ageing"),
        _f("C170", "Ageing bucket 2 - % of total", "percent", "extract",
           "receivables_ageing"),
        _f("D170", "Ageing bucket 3 - % of total", "percent", "extract",
           "receivables_ageing"),
        _f("E170", "Ageing bucket 4 - % of total", "percent", "extract",
           "receivables_ageing"),
        _f("F170", "Ageing bucket 5 - % of total", "percent", "extract",
           "receivables_ageing"),
        _f("G170", "Ageing bucket 6 - % of total", "percent", "extract",
           "receivables_ageing"),
        _f("H170", "Ageing bucket 7 - % of total", "percent", "extract",
           "receivables_ageing"),
        _f("I170", "Ageing bucket 8 - % of total", "percent", "extract",
           "receivables_ageing"),
        _f("J170", "Ageing bucket 9 - % of total", "percent", "extract",
           "receivables_ageing"),
        _f("K170", "Ageing bucket 10 - % of total", "percent", "extract",
           "receivables_ageing"),
        _f("L170", "Ageing bucket 11 - % of total", "percent", "extract",
           "receivables_ageing"),
        _f("A171", "Comment on recoverability / concentration / >365 days",
           "prose", "extract", "call_report",
           note="The Call Report's 'Comments on receivables details / ageing' "
                "line. Extracted as the RM wrote it - the recoverability view "
                "is the RM's, not the agent's."),
    ],
            note="The buckets are the customer's own, as the ageing report "
                 "prints them, in its order - however many it has, up to ten - "
                 "with the schedule's own total in the column after the last "
                 "bucket. % = each bucket's share of that total (x100, the way "
                 "the analysts fill it)."),

    _fields("inventory", "Other Quantitative Info - D. Inventory (Stock)",
            "R173:R176", [
        # A stock statement is optional on an SME renewal and often absent. When
        # it is, the figure still exists - the RM records it at the visit ("How
        # much stock was noted advised? 15Mn" in the sample Call Report, against
        # C164 = 15,000 in the sample LA). So the stock statement is read first
        # and the Call Report second, rather than the cell reading as a gap.
        _f("C174", "Average Stock holding (value)", "money", "extract",
           "stock_statement", units="AED '000", alt_source="call_report"),
        _f("D174", "Comments on stock", "prose", "manual", "manual",
           note="Left blank for manual entry (20 Oct instruction); the Call "
                "Report's return/rejection and obsolescence lines stay on "
                "the Call Report sheet."),
        _f("C175", "Insurance (from, amount, validity)", "text", "extract",
           "insurance", alt_source="call_report"),
        _f("C176", "Comment if Insurance not available", "prose", "manual",
           "manual",
           note="Required whenever C175 is NA. Must justify why the stock is "
                "not practically insurable."),
    ]),

    _fields("projects_orders", "Projects / Orders in Hand", "R178:R179", [
        _f("A179", "Projects / orders in hand (value)", "text", "manual",
           "manual"),
        _f("D179", "Comment in brief", "prose", "manual", "manual",
           note="Project details themselves belong in the Call Report."),
    ]),

    _fields("external_borrowings_heading", "External Borrowings - heading", "R181:R181", [
        _f("D181", "CBRB report date heading", "text", "extract", "cbrb",
           note="'CBRB EXPOSURE AS PER CBRB REPORT DATED dd-MMM-yyyy' - the date "
                "as per the RB5 / CBRB checklist (bank, 22 Oct)."),
    ]),
    _table("external_borrowings", "External Borrowings - CBRB Exposure",
           "R181:R193", 182, 183, 192, [
               # CBRB only (bank feedback, Oct 2026): the bureau and RAKBANK's own
               # exposure report are NOT sources for this table, even where no
               # CBRB report was filed - the cells then stay empty for the RM.
               _col("A", "Name of borrower / related entity / partner", "text",
                    "extract", "cbrb"),
               _col("C", "Relationship", "enum", "extract", "intake",
                    enum="relationship_role"),
               _col("D", "Funded Limit", "money", "extract", "cbrb",
                    units="AED",
                    note="A party the CBRB / RB5 checklist carries with no "
                         "exposure reads 'Nil', not 0 (bank, 23 Oct)."),
               _col("E", "Funded Outstanding", "money", "extract", "cbrb",
                    units="AED", note="'Nil' where the CBRB shows no exposure."),
               _col("F", "Non Funded Limit", "money", "extract", "cbrb",
                    units="AED", note="'Nil' where the CBRB shows no exposure."),
               _col("G", "Non Funded Outstanding", "money", "extract", "cbrb",
                    units="AED", note="'Nil' where the CBRB shows no exposure."),
               _col("H", "Total Limit", "money", "derive", "formula",
                    units="AED", formula="=D{row}+F{row}"),
               _col("I", "Total O/S", "money", "derive", "formula",
                    units="AED", formula="=E{row}+G{row}"),
               _col("J", "Classification", "text", "extract", "cbrb",
                    note="POLICY GATE: must be unclassified / Normal."),
               _col("K", "No. of Banks", "number", "extract", "cbrb"),
               _col("L", "CBRB as per PY LA", "prose", "extract", "la_prior",
                    note="Free text carrying prior-year Funded Limit, Funded "
                         "O/S, bank count and classification, e.g. "
                         "'FL :6,052 / FO :5,968 / Banks :3 / Normal'. The "
                         "year-on-year comparison a reviewer reads first. "
                         "Built from the party's CBRB figures the prior LA "
                         "reported, never that LA's own 'CBRB as per PY LA' "
                         "column (UAT 26 Oct, Pradeep 17)."),
           ],
           note="The CBRB report date is stated in the D181 heading and must "
                "be carried into the rendered LA. A193 takes remarks "
                "reconciling the bank count against the named facilities."),
    # The template's 'Remarks if any on the above:' line under the CBRB table (A193 is
    # the label, C193:L193 the box), for the RM to type into (UAT 22 Nov).
    _fields("external_borrowings_remarks", "External Borrowings - Remarks", "R193:R193", [
        _f("C193", "Remarks if any on the above", "prose", "manual", "manual",
           note="The RM's remarks on the CBRB exposure above, e.g. the bank "
                "count against the named facilities."),
    ]),

    _table("other_bank_facilities",
           "Other Bank Borrowing - A. Facilities", "R195:R208", 197, 198, 207, [
               _col("A", "Bank Name", "text", "extract", "other_bank_fol", enum="banks"),
               _col("C", "Type of facility", "text", "extract",
                    "other_bank_fol"),
               _col("E", "Aggregate Limits", "money", "extract",
                    "other_bank_fol", units="AED"),
               _col("F", "Clean", "money", "derive", "formula",
                    units="AED", formula="=E{row}-G{row}"),
               _col("G", "Security", "money", "extract", "other_bank_fol",
                    units="AED"),
               _col("H", "Security %", "percent", "derive", "formula",
                    formula='=IF(E{row}>0,G{row}/E{row}," ")'),
               _col("I", "Interest/Profit Rate", "percent", "extract",
                    "other_bank_fol"),
               _col("J", "PY Total", "money", "extract", "la_prior",
                    units="AED"),
               _col("K", "PY Clean", "money", "extract", "la_prior",
                    units="AED"),
               _col("L", "PY Security", "money", "derive", "formula",
                    units="AED",
                    formula='=IF(J{row}>0,J{row}-K{row}," ")'),
           ],
           total_row=208,
           note="A209 takes remarks. F208 feeds the other-bank clean exposure "
                "total at I224. Limits come from the attached FOLs and are "
                "CROSS-REFERENCED against the AECB report - a facility on the "
                "AECB with no FOL in the pack is still disclosed here (from "
                "AECB) and flagged in remarks as FOL-not-obtained. Only bank "
                "FACILITIES belong here; term/business loans go in the next "
                "block and retail products in neither. FOL reading rules "
                "(bank workshop): Security = the FOL's stated cash margin "
                "percentage applied to the aggregate limit (e.g. 20% margin "
                "on 700K = 140K security, 560K clean); Interest/Profit Rate "
                "= the FOL's base rate plus stated margin (e.g. '2% above "
                "bank rate of 18.5%' = 20.5%). FOL formats differ by bank - "
                "when a margin, rate or limit is not CLEARLY stated, leave "
                "the cell BLANK for manual entry; never infer or guess. The "
                "A209 remarks must summarise ALL securities each FOL names "
                "per bank (personal guarantees, mortgages, assignments, "
                "collateral) so credit sees additional securities given to "
                "other banks at a glance."),

    # Declared as a cell in its own right because the bank workshop asked the
    # SYSTEM to write this summary, not the RM: the remarks row under the
    # other-bank facilities table carries the per-bank security digest from
    # the FOLs so credit can weigh additional securities without opening them.
    _fields("other_bank_facilities_remarks",
            "Other Bank Facilities - Securities Summary", "R209", [
        _f("A209", "Remarks (securities summary per FOL)", "prose", "manual",
           "manual",
           note="Left blank for manual entry (20 Oct instruction). The "
                "reviewer summarises every security each FOL names per bank "
                "(personal guarantees, mortgages, assignments, collateral).")]),

    _table("other_bank_term_loans",
           "Other Bank Borrowing - B. Term Loans / Business Loans",
           "R210:R225", 211, 212, 221, [
               _col("A", "Bank Name", "text", "extract", "other_bank_fol", enum="banks"),
               _col("C", "Type of loan/finance", "text", "extract",
                    "other_bank_fol"),
               _col("D", "Amount", "money", "extract", "other_bank_fol", units="AED"),
               _col("E", "EMI", "money", "extract", "other_bank_fol",
                    units="AED"),
               _col("F", "Security if any", "money", "extract",
                    "other_bank_fol", units="AED"),
               _col("G", "No. of EMIs serviced / total tenor", "text",
                    "extract", "other_bank_fol",
                    note="Text, not a number, e.g. '14/24'."),
               _col("H", "EMIs serviced from", "text", "extract",
                    "bank_statement",
                    note="Which bank account the EMIs are debited from."),
               _col("I", "Clean Exposure", "money", "extract",
                    "other_bank_fol", units="AED"),
               _col("J", "Current O/s.", "money", "extract", "other_bank_fol",
                    units="AED"),
               _col("K", "PY Amount", "money", "extract", "la_prior",
                    units="AED"),
               _col("L", "PY Clean", "money", "extract", "la_prior",
                    units="AED"),
           ],
           total_row=222,
           note="ABF facilities from other banks appear here too, not in the "
                "Facilities table above. A225 takes the variance / personal "
                "borrowing / recent-loan-purpose comment. Amounts come from "
                "the term/business loan schedules and the AECB report. ONLY "
                "commercial/business loans are addressed here - retail "
                "products (personal loans, auto, cards, mortgages) are "
                "disclosed on the AECB remarks, never in this block. When a "
                "figure is not clearly stated in the FOL/schedule, leave the "
                "cell blank for manual entry rather than inferring."),

    _fields("other_bank_clean", "Other Bank Clean Exposure", "R223:R224", [
        _f("I224", "Other Bank clean Exposure - Current Year", "money",
           "derive", "formula", units="AED", formula="=+I222+F208"),
        _f("K224", "Other Bank clean Exposure - Previous Year", "money",
           "derive", "formula", units="AED", formula="=+L222+K208"),
    ]),

    _table("related_party_exposure",
           "Related Party Exposure (other banks)", "R227:R232", 228, 229, 231, [
               _col("A", "Entity Name", "text", "manual", "manual", note="From the Facility Letters of related parties where "
                         "any exist (bank annotation); the CBRB rows "
                         "otherwise."),
               _col("C", "Bank Name", "text", "manual", "manual", enum="banks"),
               _col("D", "Facility Type", "text", "manual", "manual"),
               _col("F", "Amount", "money", "manual", "manual", units="AED"),
               _col("G", "Tenor", "text", "manual", "manual"),
               _col("H", "Security", "money", "manual", "manual", units="AED"),
               _col("I", "EMI (if any)", "money", "manual", "manual", units="AED"),
               _col("J", "Serviced from", "text", "manual", "manual"),
               _col("K", "Current O/s", "money", "manual", "manual", units="AED"),
               _col("L", "Clean Exposure", "money", "manual", "manual", units="AED"),
           ],
           total_row=232,
           note="Render 'NIL' in A229 when there is none, per the sample. "
                "Note the total row sums H, which is Security, into a cell "
                "labelled as if it were a count - transcribed as-is."),

    _fields("pre_screening",
            "Pre-Screening (RB5 / AECB / Dedupe / ALOC / Past Dues)",
            "R234:R251", [
        # There is no rb5 extractor and no rb5 docType: RB5 is a screen run inside
        # the bank, and where a pack carries its result at all it is inside the
        # compliance screening pack. So the screening report is the alternate, and
        # naming it is what stops this cell reading as "upload the RB5 report" when
        # the thing to upload does not exist as a document.
        _f("C236", "RB5 Remarks", "prose", "extract", "rb5",
           alt_source="cbrb",
           note="Must carry the report date. The bank sources this from the "
                "Blacklist screenshots and ENC documents in the CBRB Checks "
                "pack (annotation); a standalone RB5 output is read first "
                "where one exists. AFI comment format (bank workshop): where "
                "the checklist marks Blacklist Yes for a party, write "
                "'<party> - Blacklist noted - <blacklist reason and negation "
                "reason from the blacklist report screenshot>'. Where FIRCO "
                "is Yes, write '<party> - FIRCO hit noted - <ENC number> - "
                "<OFAC ID> - <additional information>' taken ONLY from the "
                "ENC entry whose name EXACTLY matches the party (the ENC "
                "sheet lists 10-15 near-miss comments; only the perfect "
                "name match counts, cross-checked against TL/passport where "
                "needed)."),
        _f("C237", "AECB Remarks", "prose", "extract", "aecb",
           note="One block per party (borrower, each partner, each "
                "guarantor): score and range, total outstanding, overdue, "
                "bounced cheques with cheque number and reason, active "
                "facilities, repayment conduct, and the report date. "
                "POLICY GATE: minimum AECB score 541, and none of default, "
                "write-off, arrangement, irregular, suspended, settlement, "
                "deceased, left-country, NDDSF, NLS, restructure or court "
                "case may be present."),
        _f("C238", "Dedupe / System Checks Remarks", "prose", "extract",
           "screening",
           note="The system-checks pack is screenshots from multiple bank "
                "systems. Record adverse findings per party ONLY where the "
                "screenshot is clearly legible; when unreadable or "
                "ambiguous leave BLANK for manual entry. NEVER default to "
                "'no adverse remarks' - a blank is safe, a false all-clear "
                "is not."),
        _f("C239", "ALOC Checks Remarks", "prose", "extract", "aloc",
           alt_source="screening",
           note="The ALOC clearance email / check result (its own document "
                "type, 23 Oct); the dedupe pack's ALOC line stands in. "
                "Capture the company name and remarks only when clearly "
                "readable; otherwise leave BLANK for manual entry. Never "
                "default to no-adverse-remarks."),
        _f("C240", "Past Dues - borrower", "flag", "extract",
           "cmr", enum="yes_no_na",
           note="As the BBG Customer Monitoring Report states it."),
        _f("D240", "Past Dues - borrower resolution text", "text", "derive",
           "formula",
           formula='=IF(TRIM(C240)="","",IF(UPPER(TRIM(C240))="YES",'
                   '"Comment on the reason for past dues transaction '
                   'captured in Customer Monitoring Report",'
                   'IF(UPPER(TRIM(C240))="NO","No past dues","")))'),
        _f("F240", "Past Dues - borrower comments", "prose", "manual",
           "manual"),
        _f("C241", "Past Dues - related party / partners / signatories / "
                   "guarantors", "flag", "extract", "cmr", enum="yes_no_na",
           note="As the BBG Customer Monitoring Report states it."),
        _f("D241", "Past Dues - related party resolution text", "text",
           "derive", "formula",
           formula='=IF(TRIM(C241)="","",IF(UPPER(TRIM(C241))="YES",'
                   '"Comment on PD transaction captured in CMR and share '
                   'details of retail products (such as Mortgage loan/Home '
                   'Finance, Personal Finance, Auto loan/finance, credit '
                   'card, etc.)",IF(UPPER(TRIM(C241))="NO","No past '
                   'dues","")))'),
        _f("F241", "Past Dues - related party comments", "prose", "manual",
           "manual"),
    ],
            note="The AECB block at C237 is the single densest extraction "
                 "target in the LA and the one the credit team reads first."),

    _table("past_dues", "Past Dues Detail", "R243:R250", 244, 245, 250, [
        _col("A", "Facility Type", "text", "extract", "bank_exposure",
             alt_source="bank_system"),
        _col("B", "No. of Instances", "number", "extract", "bank_exposure",
             alt_source="bank_system"),
        _col("C", "Amount", "money", "extract", "bank_exposure",
             alt_source="bank_system", units="AED"),
        _col("D", "Due On", "date", "extract", "bank_exposure",
             alt_source="bank_system"),
        _col("E", "Settled on", "date", "extract", "bank_exposure",
             alt_source="bank_system"),
        _col("F", "Ageing", "text", "extract", "bank_exposure",
             alt_source="bank_system"),
    ],
           note="From the BBG Customer Monitoring Report. Includes "
                "related-party past dues. 'NIL' when none. One row per "
                "facility type; the facility type is identified from the "
                "CMR reference numbers, No. of Instances is the COUNT of "
                "distinct reference numbers for that facility type, and "
                "Amount is per individual reference line. Due On = the "
                "report's 'due on' date, Settled on = 'settled on', Ageing "
                "copied verbatim. Row 241 "
                "carries the standing '*** Details captured in CMR ***' note. "
                "There is no per-row Remarks column: the template merges "
                "G245:L251 into one commentary box for the whole block, "
                "declared as past_dues_remarks."),

    # Not a column of the table above, which is what this was until the section
    # map was checked against the bank's own workbook. G235:L241 is a single
    # merged box covering all six rows, so a Remarks column would have declared
    # six cells of which five are swallowed by the merge and can never show a
    # value - the reviewer types one comment about the block, not one per line.
    _fields("past_dues_remarks", "Past Dues - Commentary", "R245:R251", [
        _f("G245:L251", "Remarks", "prose", "manual", "manual",
           note="One box for the whole past-dues block. The template's own "
                "prompt asks for the CMR comment plus any retail products "
                "(mortgage, personal finance, auto, cards) in overdue state, "
                "which is why it is prose and not a per-facility field."),
    ]),

    _table("existing_covenants", "Existing Covenants / Conditions",
           "R253:R265", 254, 255, 265, [
               _col("A", "Existing Covenant / Condition", "prose", "extract",
                    "la_prior",
                    note="From the PY structure (the structure-and-security "
                         "section of the prior-year LA), verbatim: only the "
                         "conditions under 'Special Covenants / Conditions "
                         "[Internal] - PROPOSED LIMIT' and '[External] - "
                         "PROPOSED LIMIT' (UAT 26 Oct, Pradeep 19; again 19 Nov, "
                         "replacing the 17 Nov structure-sheet rule)."),
               _col("G", "Met", "enum", "manual", "manual", enum="met"),
               _col("H", "Internal/External", "enum", "extract", "la_prior",
                    enum="internal_external"),
               _col("I", "Reasons if not met", "prose", "manual", "manual",
                    note="Mandatory whenever Met is No. Feeds the Credit "
                         "Tracker's covenant-breach MIS column (AR2)."),
           ],
           note="Covenant text comes from the prior-year LA; compliance "
                "status is an analyst judgement against the conduct data. "
                "The cash-flow-routing covenant is the one that most often "
                "fails on a TWC renewal, and the reason must reconcile "
                "against the per-bank CTO split in the 6M conduct table."),

    _fields("top_counterparties", "Top Customers / Suppliers", "R266:R274", [
        # One name per template row, the way the bank's own filled LAs write
        # them - a newline-joined block in the first row read as one giant
        # cell against five human-filled cells in the comparison workbook.
        _f("A268", "Top 5 Customers (1)", "text", "extract", "buyer_supplier"),
        _f("A269", "Top 5 Customers (2)", "text", "extract", "buyer_supplier"),
        _f("A270", "Top 5 Customers (3)", "text", "extract", "buyer_supplier"),
        _f("A271", "Top 5 Customers (4)", "text", "extract", "buyer_supplier"),
        _f("A272", "Top 5 Customers (5)", "text", "extract", "buyer_supplier"),
        _f("E268", "Top 5 Suppliers (1)", "text", "extract", "buyer_supplier"),
        _f("E269", "Top 5 Suppliers (2)", "text", "extract", "buyer_supplier"),
        _f("E270", "Top 5 Suppliers (3)", "text", "extract", "buyer_supplier"),
        _f("E271", "Top 5 Suppliers (4)", "text", "extract", "buyer_supplier"),
        _f("E272", "Top 5 Suppliers (5)", "text", "extract", "buyer_supplier"),
        _f("B273", "% of Local sales", "percent", "extract", "buyer_supplier",
           alt_source="call_report"),
        _f("D273", "% of Exports", "percent", "extract", "buyer_supplier",
           alt_source="call_report"),
        _f("F273", "% of Local Purchase", "percent", "extract",
           "buyer_supplier", alt_source="call_report"),
        _f("H273", "% of Imports", "percent", "extract", "buyer_supplier",
           alt_source="call_report"),
        _f("B274", "Countries Exports", "text", "extract", "buyer_supplier",
           enum="countries", alt_source="call_report"),
        _f("F274", "Countries Imports", "text", "extract", "buyer_supplier",
           enum="countries", alt_source="call_report"),
    ],
            note="Names only, with the country appended, e.g. "
                 "'AL JAWHARA GENERAL TRADING LLC - UAE'. The percentages "
                 "and countries drive the CAM's supplier and customer "
                 "country-risk acceptability lines. The Top 5 name lists are "
                 "LEFT BLANK unless the pack holds a document stating the top "
                 "customers / suppliers outright (a buyer-supplier declaration "
                 "or equivalent list) - counterparty names are never assembled "
                 "from invoices, statements or the Call Report's anecdotes. "
                 "The sales/purchase split percentages may still fall back to "
                 "the Call Report, which records them at the visit; terms of "
                 "trade and per-counterparty detail land in "
                 "call_report_counterparties."),

    _fields("additional_info_ntb",
            "Additional Information for NTB and Clean Exposure > AED 4Mn",
            "R276:R294", [
        _f("A280", "Acquisition RM Name", "text", "manual", "bank_system",
           note="Bank rule: when the request type is New (NTB) the "
                "relationship manager's name goes here and Coverage RM "
                "stays blank; for Renewal / Enhancement / Reduction / "
                "Restructure this stays BLANK and the RM goes under "
                "Coverage RM. Pick from the List Sheet RM roster."),
        _f("B280", "Coverage RM Name", "text", "extract", "call_report",
           alt_source="cmr",
           note="The Relationship Manager named on the Call Report / Site "
                "Visit Report, else the BBG CMR / RAKBANK Exposure Report; "
                "manual when neither names one (bank, 22 Oct - replaces "
                "the template's =L4)."),
        _f("C280", "DSA Code/Name", "text", "manual", "bank_system"),
        _f("D280", "Broker Name", "text", "manual", "manual"),
        _f("E280", "PO Box", "text", "manual", "manual",
           note="Manual in phase 1 (bank workshop): the registered PO Box "
                "lives in Finacle, not reliably in the TL or AECB, so it is "
                "not extracted until the Finacle lookup lands in phase 2."),
        _f("F280", "UDC to be obtained", "text", "extract", "structure",
           alt_source="term_sheet",
           note="From the CURRENT Year Structure sheet's signed-undated-"
                "cheque rows (bank annotation) - never the previous-year "
                "structure, which only arrives inside the previous-approval "
                "email; when duplicate structure sheets exist use the "
                "latest. Where both borrower and co-borrower carry a UDC, "
                "state both in this one cell as 'Company A: <value>; "
                "Company B: <value>' per the structure-and-security sheet. "
                "Must equal the Security sheet figure, and drives the Call "
                "Report Scheduler's call tiering (<=2M / <=4M / above)."),
        # I269 is the block heading "VP Visit Confirmation (if any)" and I270,
        # I271 and I272 are its three question LABELS, with the answers in
        # column K. I270 was declared as a data cell fed by the Call Report's
        # bank-representative line; in the workbook it is the static word
        # "Visit done", so writing there overwrote a template label. The
        # representative names already have their home at call_report!B4.
        _f("K280", "VP Visit done", "flag", "manual", "manual",
           enum="yes_no_na",
           note="Manual (bank workshop): the Call Report rarely "
                "distinguishes a VP visit from the RM's own, so this is "
                "not auto-filled in phase 1."),
        _f("K281", "Has the visit been recorded in LA", "flag", "manual",
           "manual", enum="yes_no_na"),
        # Manual, and specifically NOT the Call Report's date of visit. This
        # block is the VP's visit, and the template proves it: the Call Report
        # Scheduler's VP row reads =IF(ISBLANK(LA!K272),"",LA!K272). The Call
        # Report is the RM's site visit, so putting its date here would assert
        # that a VP attended on a day no document mentions a VP. The RM's date
        # goes on the RM's row of the scheduler instead.
        _f("K282", "Date of Visit", "date", "manual", "manual",
           note="Manual (bank workshop) - this is the VP's visit date, and "
                "the Call Report does not reliably say whether a VP "
                "attended. NOT the RM's site-visit date. Flows to Call "
                "Report Scheduler!D14."),
        _f("G283", "Commission + Fees", "money", "derive", "formula",
           units="AED",
           formula="=ROA!F35+SUM(ROA!F31:F33)",
           note="Cross-sheet into ROA. In the live file this is an EXTERNAL "
                "workbook link ([4]ROA!...), so the value can be stale. "
                "Recompute rather than trusting the cached number."),
        _f("G284", "Interest/Profit Income", "money", "derive", "formula",
           units="AED", formula="=SUM(ROA!F5:F29)"),
        _f("G285", "Expected PF Income", "money", "derive", "formula",
           units="AED", formula="=ROA!F36"),
        _f("G286", "Total Expected Income", "money", "derive", "formula",
           units="AED", formula="=SUM(G283:G285)"),
        _f("G287", "Utilization %", "percent", "derive", "formula",
           formula="=ROA!D37/ROA!B37"),
    ],
            note="Filled ONLY when the request dropdown selects NTB or clean "
                 "exposure exceeds AED 4Mn, in which case the ROA sheet must "
                 "also be filled; for every other request the whole block "
                 "stays blank. The sample qualifies on clean exposure of "
                 "AED 3.75Mn plus NTB-style disclosure."),

    _table("structure_proposed", "Structure Proposed", "R282:R293", 283, 284,
           293, [
               _col("A", "Limit#", "number", "derive", "formula",
                    note="Fixed 1..10. Classify outer vs inner limits by the "
                         "numbering: an outer limit is a whole number ('1') "
                         "and its inner limits carry the letter suffix "
                         "('1a', '1b')."),
               _col("B", "Facility Proposed", "text", "extract", "structure"),
               _col("C", "Existing Limit", "money", "extract", "structure",
                    alt_source="la_prior",
                    units="AED",
                    note="The Existing column of this year's Proposed "
                         "Structure and Security sheet (bank, 22 Oct), the "
                         "prior LA's structure when no sheet is in the pack. "
                         "Negative entries represent facilities being "
                         "cancelled, and the total at C294 uses "
                         'SUMIF(">0") so they are excluded from the total '
                         "while still being disclosed."),
               _col("D", "Limit Sought", "money", "extract", "structure",
                    units="AED"),
           ],
           total_row=294,
           note="C294 =SUMIF(C284:C293,\">0\") and D294 =SUMIF(D284:D293,"
                "\">0\"). Must reconcile to the Facility Snapshot. Source "
                "is the uploaded CURRENT-year structure Excel sheet ONLY - "
                "never the revised-rate/reduction PDF; when duplicate "
                "structure sheets exist use the latest. Figures are in "
                "thousands. Sub-limits (inner limits) are entered as "
                "NEGATIVE figures and the SUMIF totals deliberately add "
                "only the positive (outer) limits."),

    _table("related_party_details", "Related Party Details", "R296:R304", 297,
           298, 304, [
               _col("A", "Company Name (UAE and Overseas)", "text", "extract",
                    "intake", alt_source="financials",
                    note="EVERY related party declared at intake appears "
                         "here by name, whether or not a trade licence was "
                         "uploaded (overseas entities have none). Related "
                         "parties disclosed in the audited financials but "
                         "NOT declared are ADDED as extra rows - dedupe "
                         "against the declared names allowing for "
                         "Arabic-to-English spelling variants. Shareholding "
                         "% and activity fill only where a TL exists; "
                         "otherwise those cells stay blank for the RM."),
               _col("C", "Names of shareholder / signatory", "text", "extract",
                    "trade_licence", alt_source="la_prior",
                    note="Every partner the related entity's own trade "
                         "licence / MOA lists; the prior LA's row when no "
                         "licence for it is in the pack; else manual "
                         "(bank, 22 Oct)."),
               _col("E", "% of shareholding", "percent", "extract",
                    "trade_licence", alt_source="la_prior",
                    note="Same order as the names: licence / MOA, prior "
                         "LA, manual."),
               _col("F", "Nature of activity", "prose", "extract",
                    "trade_licence"),
               _col("H", "% of inter company dealings with borrowing entity",
                    "percent", "manual", "manual"),
               _col("J", "Remarks", "prose", "manual", "manual",
                    note="Sales, net profit and borrowings of the related "
                         "party, plus its interest in the borrower."),
           ],
           note="Scope is any entity where the borrower's shareholders or "
                "signatories - or their parents, siblings or spouse - hold "
                "shares or sign. Each such entity also needs its own row in "
                "the system-checks matrix."),

    _fields("account_conduct", "Account Conduct", "R305:R307", [
        _f("A305", "Account conduct in conformity with business model",
           "prose", "manual", "manual"),
        _f("C306", "Account conduct in deviation with business model", "flag",
           "manual", "manual", enum="yes_no"),
        _f("H306", "Can WPS be sighted in the bank statement", "flag",
           "manual", "manual", enum="yes_no",
           note="Manual (bank workshop): statements sometimes label bonus "
                "as salary, so this yes/no is an RM judgement."),
        _f("K306", "If no, through which exchange", "text", "extract",
           "bank_statement"),
        _f("C307", "Conduct of related accounts", "enum", "manual", "manual",
           enum="conduct_related"),
        _f("H307", "Recurring debits in the last 2 months or review period",
           "flag", "extract", "bank_statement", enum="yes_no"),
        _f("I307", "Details of recurring debits", "prose", "manual", "manual",
           note="From the Perfios analysis: read the 'Recurring Debits' AND "
                "'Loan Repayment' tabs of EVERY statement in the pack, not "
                "just one. List DEBIT transactions that repeat monthly and "
                "continue through the latest month (include ones that "
                "started in the last couple of months; exclude ones that "
                "stopped 3-4 months before period end, and exclude "
                "transfers-to-self). Loan repayments are always included. "
                "The RM then vets each item."),
    ]),

    _table("conduct_of_loans",
           "Conduct of Loans/Finance [Existing RBL/RIF takeover]",
           "R309:R311", 310, 311, 311, [
               _col("A", "Product", "text", "extract", "cmr",
                    note="From the Customer Monitoring Report, which lists "
                         "only OPEN loans (closed ones never appear). Only "
                         "RBL / Amal business finance products belong here. "
                         "The AECB report's B01 small/salam business loan "
                         "rows are the alternate source for every column "
                         "except the agreement match."),
               _col("C", "No of EMI Serviced", "number", "extract", "cmr",
                    note="The CMR does not carry the origination date: match "
                         "the CMR's loan/agreement number against the SOA "
                         "whose agreement number is identical and take its "
                         "disbursal (value) date. Packs hold SOAs for CLOSED "
                         "loans too - only the agreement-number match "
                         "identifies the right one. The AECB B01 row's "
                         "availed date is the fallback."),
               _col("D", "Amount Availed", "money", "extract", "cmr",
                    units="AED"),
               _col("E", "Current Outstanding", "money", "extract", "cmr",
                    units="AED"),
               _col("F", "EMI", "money", "extract", "cmr", units="AED"),
               _col("G", "Total Tenor", "text", "extract", "cmr"),
               _col("H", "Remarks if any", "prose", "manual", "manual",
                    note="EMIs paid so far and any past dues - RM judgement."),
           ],
           note="'NIL' when not a takeover. Row 302 carries the standing "
                "'*** Details captured in CMR ***' note. Applies to "
                "RBL/Amal takeovers AND whenever clean exposure exceeds "
                "AED 4Mn and such a loan exists."),

    _table("facility_utilization",
           "Facility Utilization [Existing SME facilities]", "R314:R319", 315,
           316, 319, [
               _col("A", "Product", "text", "extract", "turnover_report",
                    note="One row per facility (STL, LAI, ...). Each product "
                         "has its own Turnover Report; the report names the "
                         "product."),
               _col("D", "Beneficiary", "text", "extract", "turnover_report",
                    note="The counterparties the facility was utilised "
                         "against, read from that product's Turnover "
                         "Report's beneficiary lines."),
               _col("F", "Average Utilization [last 12 months]", "money",
                    "extract", "avg_balance_report", units="AED",
                    note="The facility's average utilised AMOUNT over the last "
                         "12 months, from the Average Utilization report, each "
                         "holder's own account (UAT 23 Nov, row 299: amount, "
                         "not %, for the borrower and the co-borrower)."),
               _col("H", "Average Utilization [last 6 months]", "money",
                    "extract", "avg_balance_report", units="AED",
                    note="The same over the last 6 months."),
               _col("J", "Remarks", "prose", "manual", "manual",
                    note="Left blank for manual entry (20 Oct instruction) - "
                         "no auto-composed current/peak utilisation text."),
           ],
           note="SOURCE RULE (bank workshop, post-lunch session): when the "
                "RM's own utilisation Excel sheet is uploaded, copy from it "
                "verbatim. Otherwise compute from the RAKNet TURNOVER "
                "REPORT(s) - one report per product, each carrying the "
                "customer name and CIF, the beneficiaries and the monthly "
                "utilisation. The bank will TEST with turnover reports "
                "only. Party split: rows whose customer name / CIF matches "
                "the declared borrower or co-borrower are the borrower "
                "block; turnover reports for a DECLARED related party fill "
                "the related-entity rows (rare - blank when no such report "
                "is uploaded). Islamic products have no turnover report - "
                "those stay manual."),

    _table("utilization_summary", "Utilization Summary", "R321:R323", 321, 322,
           323, [
               _col("A", "Entity", "text", "derive", "formula",
                    note="Two fixed rows: Borrowing/Financing Entity, "
                         "Related entity."),
               _col("C", "Average Utilization %", "percent", "extract",
                    "avg_balance_report",
                    note="Borrower row = average across ALL that entity's "
                         "facilities (total utilised / total limits) from "
                         "the Turnover Reports; related-entity row only "
                         "when a related party's turnover report is in the "
                         "pack."),
               _col("E", "Peak Utilization %", "percent", "extract",
                    "avg_balance_report"),
               _col("G", "Past dues if any", "text", "extract",
                    "bank_exposure",
                    note="From the Customer Monitoring Report's past-dues "
                         "statement (bank annotation)."),
               _col("I", "One off if any", "text", "manual", "manual"),
               _col("J", "Remarks", "prose", "manual", "manual"),
           ],
           note="Same source rule as the Facility Utilization table: RM "
                "utilisation Excel when uploaded, else computed from the "
                "Turnover Reports."),

    _table("local_sponsor", "Local Sponsor's Borrowing/Financing with us",
           "R325:R331", 326, 327, 330, [
               _col("A", "Product", "text", "derive", "formula",
                    note="Fixed: Auto Loan/Finance, Credit Card, Personal "
                         "Loan/Finance, Mortgage Loan/Home Finance."),
               _col("C", "Total", "money", "extract", "bank_exposure",
                    alt_source="bank_system", units="AED",
                    note="From the LOCAL SPONSOR's own Customer Monitoring / "
                         "CRM exposure report (bank annotation), not the "
                         "borrower's, matched by the sponsor's name."),
           ],
           total_row=331,
           note="Filled ONLY when the ownership structure marks a local "
                "national as SERVICE AGENT (bank workshop): a local partner "
                "who actively signs is a partner per the trade licence and "
                "his exposure belongs in group/related-party exposure, not "
                "here. Service agent = holds the licence for the namesake "
                "only (silent, not a signatory). Rare - blank when no such "
                "agent, or no exposure found under his name."),

    _fields("documents_attached", "Documents Attached", "R325:R333", [
        _f("G326", "Executive Summary attached", "enum", "manual", "manual",
           enum="met"),
        _f("G327", "ROA attached", "enum", "manual", "manual", enum="met"),
        _f("G328", "RB5 attached", "enum", "manual", "manual", enum="met"),
        _f("G329", "Variance in reported borrowing vs RB5/AECB", "enum",
           "manual", "manual", enum="met",
           note="The only judgement call in this block: reconciles what the "
                "customer declared at R198/R212 against what RB5 and AECB "
                "report. NA when they agree."),
        _f("G330", "Other Bank Statements attached", "enum", "manual", "manual",
           enum="met"),
        _f("J326", "Other Bank FOLs attached", "enum", "manual", "manual",
           enum="met"),
        _f("J327", "Financials attached", "enum", "manual", "manual",
           enum="met"),
        _f("J328", "Spread + Analysis attached", "enum", "manual", "manual",
           enum="met"),
        _f("J329", "MRA attached", "enum", "manual", "manual", enum="met"),
        _f("J330", "Any other documents attached", "enum", "manual", "manual",
           enum="met"),
        _f("C333", "Market Feedback [in case of NTB]", "enum", "extract",
           "call_report", enum="met",
           note="Only for NTB - the workshop feedback is explicit that customer "
                "feedback is not taken on renewals. The referee-by-referee "
                "detail behind this summary is in call_report_referees."),
    ],
            note="Answered from the case's own file manifest, not asked of "
                 "the RM - the agent already knows what was uploaded. "
                 "PREFILL RULE (bank workshop): Yes when the document type "
                 "is present in the pack; when absent leave BLANK (never "
                 "auto-write No or NA) so the gap draws the RM's eye. All "
                 "answers stay editable. Row 246 "
                 "makes attaching the filled checklist to iBPS a standing "
                 "pre-disbursal covenant, so getting this block right has "
                 "downstream consequences."),

    _table("crops", "For CROPS - Processing Fees", "R335:R340", 336, 337, 339, [
        _col("A", "Product Type", "text", "derive", "formula",
             note="Fixed: TWC, CREL (New/Enhancement), FIGP "
                  "(New/Enhancement)."),
        _col("D", "Limits", "money", "extract", "structure", units="AED"),
        # Was =D*1.1%, a rate the bank's sheets do not use (1% to 2% on the UAT
        # packs, 27 Oct). The structure sheet prints the fee itself.
        _col("F", "Processing Fee", "money", "extract", "structure", units="AED",
             note="The structure sheet's Expected Processing Fees (including "
                  "VAT) net of the 5% VAT in column G, so Total PF equals the "
                  "printed fee. Placed on the TWC row while that is the only "
                  "product row with a limit."),
        _col("G", "VAT %", "percent", "derive", "formula", formula="0.05"),
        _col("H", "VAT Amount", "money", "derive", "formula", units="AED",
             formula="=F{row}*G{row}"),
        _col("I", "Total PF", "money", "derive", "formula", units="AED",
             formula="=F{row}+H{row}"),
    ],
           total_row=340,
           note="TWC limits are the proposed outer working-capital limits; a "
                "credit card, a CAC (cash) backed line and the standalone "
                "loans carry no TWC fee (UAT 27 Oct, Lalitha 23). The fee is "
                "the structure sheet's own, plus 5% VAT. The total must match "
                "the amount in iBPS, and the Call Report Scheduler mirrors "
                "this whole block."),

    _fields("forex", "Forex and Confirmations", "R342", [
        _f("D342", "Forex Rate Offered USD [Buy/Sell]", "text", "manual",
           "manual"),
        _f("F342", "Confirmation to trade finance", "prose", "manual",
           "manual",
           note="Required when facilities are proposed for cancellation."),
        _f("L342", "Forex NA flag", "text", "manual", "manual"),
    ]),

    _table("keyman", "Keyman Details (group insurance / CROPS data entry)",
           "R344:R350", 345, 346, 350, [
               _col("A", "CIF", "text", "extract", "la_prior",
                    alt_source="bank_system",
                    note="Previous Year LA (bank annotation); bank systems "
                         "otherwise."),
               _col("C", "Name", "text", "extract", "la_prior"),
               _col("G", "Nationality", "text", "extract", "la_prior"),
               _col("I", "DOB", "date", "extract", "la_prior"),
               _col("J", "Waived / Collected", "text", "manual", "manual",
                    note="NEVER defaulted to 'Collected'. Collected is a fact "
                         "about a policy document in hand; it is written only "
                         "when the RM confirms the insurance was actually "
                         "collected or waived."),
           ],
           note="The rows of the Previous Year LA's own Keyman table, carried "
                "forward (UAT 27 Oct, Lalitha 21, Mustufa 12): that table is "
                "where the bank recorded the designation. DELIBERATELY not "
                "wired to the KYC pack's list of individuals - that list is "
                "everyone the pack holds an identity document for, and a "
                "keyman is the person the bank designates as key to the "
                "business for insurance purposes. Without a prior LA the "
                "columns stay unfilled."),

    _table("guarantors",
           "Notes for CROPS / Trade - Personal and Corporate Guarantors",
           "R351:R356", 352, 353, 356, [
               # The term sheet, not the `structure` docType this used to name:
               # `structure` has no extraction schema at all, so declaring it
               # here pointed the reviewer at an upload that would be read as
               # free text and fill nothing. The term sheet is the document that
               # names the guarantors in its security clauses and is the one the
               # extractor now returns them from; `structure` remains the
               # alternate because it is the same paper under another name in
               # some packs.
               _col("A", "Name", "text", "extract", "structure",
                    alt_source="term_sheet",
                    note="From the CURRENT-year structure-and-security "
                         "sheet's security section ONLY (bank workshop, "
                         "post-lunch session) - guarantors change year to "
                         "year, so the previous LA's roster must never be "
                         "carried over. Blank + manual when no current "
                         "structure is uploaded."),
               _col("D", "CIF #", "text", "extract", "bank_exposure",
                    alt_source="bank_system",
                    note="From the CRM / exposure report matched by "
                         "guarantor name."),
               _col("E", "Address", "text", "manual", "manual",
                    note="Manual (bank workshop) - addresses and mobiles "
                         "change; Finacle API fills these in phase 2."),
               _col("H", "Mobile #", "text", "manual", "manual"),
           ],
           note="ONLY the individuals and companies actually being considered "
                "to PROVIDE a guarantee for the proposed facilities - not "
                "every partner, shareholder or signatory in the pack. Each "
                "guarantor also needs a personal AECB and an RB5, and a "
                "row in the system-checks matrix."),

    # -----------------------------------------------------------------------
    # The Call Report, on its own sheet. See SHEET_CR above for why these
    # addresses are ours and not RAKBANK's.
    #
    # Everything below was previously nowhere: the LA sheet has no cell for the
    # visit, the cross-sell asks, the MOL status, the geopolitical impact or the
    # customer's own grievances, and the workshop feedback asks for "fields
    # available to capture the call report data" precisely because Credit reads
    # these and Customer Fulfilment acts on them. Nearly every cell is one
    # extraction from one document, which is why a block this size is worth
    # declaring rather than leaving to a free-text note.
    # -----------------------------------------------------------------------

    _fields("call_report", "Call Report - Visit and Renewal Supplement",
            "R2:R38", [
        _f("B2", "Borrower/Customer Name", "text", "derive", "formula",
           formula="=LA!A59"),
        _f("D2", "CIF", "text", "derive", "formula", formula="=LA!C59"),
        _f("B3", "Purpose of Visit", "text", "extract", "call_report",
           note="e.g. Renewal, NTB, Enhancement. Not the same as LA!C5 Request "
                "Type - a renewal case can be visited for another reason."),
        _f("D3", "Date of Visit", "date", "extract", "call_report",
           note="Also fills LA!J29 and the RM's row of the Call Report "
                "Scheduler (D12). NOT LA!K272, which is the VP's visit."),
        _f("F3", "Place of Visit", "text", "extract", "call_report"),
        _f("B4", "Bank Representative(s)", "text", "extract", "call_report"),
        _f("D4", "Company Rep / Designation", "text", "extract",
           "call_report"),
        _f("B5", "Any Change in Location", "flag", "extract", "call_report",
           enum="yes_no"),
        _f("D5", "Any Change in Ownership / Signatory", "flag", "extract",
           "call_report", enum="yes_no",
           note="Also fills LA!K29 and every row of LA!I77:I84."),
        _f("F5", "Any Change in Product Line", "flag", "extract",
           "call_report", enum="yes_no"),
        _f("B6", "PO Box", "text", "extract", "call_report"),
        _f("D6", "Nearest Land Mark", "text", "extract", "call_report"),
        _f("F6", "Emirate", "enum", "extract", "call_report",
           enum="emirates"),
        _f("B7", "Visit address (office / showroom / warehouse)", "text",
           "extract", "call_report"),
        _f("B8", "Location Map / Google pin", "text", "extract",
           "call_report",
           note="Latitude,longitude as the RM recorded it. Kept as text - a "
                "pin is evidence of the visit, not a number to compute with."),
        _f("B9", "Change in shareholding anticipated (BU check)", "text",
           "extract", "call_report"),
        _f("A11", "Business Activity / Business Model", "prose", "extract",
           "call_report",
           note="The RM's description of what the business does now. On a "
                "renewal this is the only statement of whether the model "
                "changed, and it is what LA!A295 is judged against."),
        _f("A13", "Account strategy / recommendation", "prose", "extract",
           "call_report",
           note="The RM's own recommendation, including any limit the RM is "
                "declining to recommend and why. Extracted verbatim: this is "
                "the RM's position, and the agent must not restate it."),
        _f("B15", "No. of one-offs taken (last 6 months)", "text", "extract",
           "call_report"),
        _f("B16", "Stock noted / advised at visit", "money", "extract",
           "call_report", units="AED",
           note="The figure behind LA!C164 when no stock statement was filed."),
        _f("B17", "Return / rejection of stocks visible from visit", "text",
           "extract", "call_report"),
        _f("B18", "Increase in bank borrowings vs data point "
                  "(Simplified Renewal)", "flag", "extract", "call_report",
           enum="yes_no",
           note="A Yes makes a credit noting a pre-disbursal condition, so this "
                "cell has a downstream consequence and must not be defaulted."),
        _f("B19", "MOL Status", "text", "extract", "call_report",
           note="Private / Non-Private. The workshop feedback names the MOL "
                "document a mandatory SME upload; anything other than Private "
                "requires the D19 explanation plus three months of salary "
                "receipts."),
        _f("D19", "Comment if MOL is Non Private", "prose", "extract",
           "call_report"),
        _f("B20", "Personal NW statement of PG providers provided", "flag",
           "extract", "call_report", enum="yes_no",
           note="Required where clean exposure on a personal guarantor exceeds "
                "AED 1Mn."),
        _f("D20", "EMCR attached", "flag", "extract", "emcr",
           alt_source="call_report", enum="yes_no",
           note="Yes when an EMCR search report is in the pack (its own "
                "document type, 23 Oct); else the Call Report's own tick."),
        _f("A21", "Comfort Factors", "prose", "extract", "call_report"),
        _f("B23", "ABF required", "flag", "extract", "call_report",
           enum="yes_no",
           note="A Yes obliges the RM to work it into the TWC proposal."),
        _f("B24", "Forex required", "flag", "extract", "call_report",
           enum="yes_no"),
        _f("B25", "RAK insurance required", "flag", "extract", "call_report",
           enum="yes_no"),
        _f("B26", "Other cross-sell products sold to client", "text",
           "extract", "call_report"),
        _f("B27", "Any DDR pending > 60 days", "flag", "extract",
           "call_report", enum="yes_no"),
        _f("B28", "Changes to CROPS standard terms in iBPS", "flag", "extract",
           "call_report", enum="yes_no",
           note="A Yes requires credit approval, which is why the reason at D28 "
                "is not optional."),
        _f("D28", "Comment if CROPS terms changed", "prose", "extract",
           "call_report"),
        _f("B30", "Impact of Russia/Ukraine conflict", "text", "extract",
           "call_report"),
        _f("B31", "Impact of Israel/Palestine conflict", "text", "extract",
           "call_report"),
        _f("B32", "Impact of Red Sea conflict", "text", "extract",
           "call_report"),
        _f("B33", "Impact of new tariffs imposed by US", "text", "extract",
           "call_report"),
        _f("B34", "Impact of current geopolitical situation", "text", "extract",
           "call_report",
           note="A free slot for whatever is current. The four above are the "
                "named conflicts on the issued form; this one is where the RM "
                "records anything the form has not caught up with."),
        _f("B36", "RM Name (signing the Call Report)", "text", "extract",
           "call_report"),
        _f("B38", "Customer grievances", "prose", "extract", "call_report"),
        _f("D38", "Action points against grievances", "prose", "extract",
           "call_report",
           note="Paired with B38 line for line. Customer Fulfilment works this "
                "column, which is why it is a cell and not a paragraph."),
    ],
            sheet=SHEET_CR,
            note="The renewal supplement, which every SME renewal files. Cells "
                 "the LA sheet also carries are cross-referenced in the notes "
                 "so a reviewer can see the two agree rather than filling them "
                 "twice."),

    _fields("call_report_visit", "Call Report - Field Visit Details",
            "R42:R57", [
        _f("B42", "Name of the person met", "text", "extract", "call_report"),
        _f("D42", "Designation", "text", "extract", "call_report"),
        _f("F42", "Operation seen at the visit", "text", "extract",
           "call_report"),
        _f("B43", "RM Name", "text", "extract", "call_report"),
        _f("D43", "AVP Name", "text", "extract", "call_report"),
        _f("F43", "VP Name", "text", "extract", "call_report"),
        _f("H43", "Head SME Name", "text", "extract", "call_report"),
        _f("B45", "Other locations / branches", "text", "extract",
           "call_report"),
        _f("B46", "Description of office set up (furniture, assets)", "prose",
           "extract", "call_report"),
        _f("B47", "Total number of employees (including labourers)", "number",
           "extract", "call_report",
           note="The workshop feedback: this number is sourced from the MOL "
                "document, a mandatory SME upload. The Call Report records what "
                "the RM was told; F47 says whether the MOL list backs it."),
        _f("D47", "Number of employees seen during the visit", "number",
           "extract", "call_report"),
        _f("F47", "MOL List Provided", "flag", "extract", "call_report",
           enum="yes_no"),
        _f("B48", "Salaries paid to staff on time", "flag", "extract",
           "call_report", enum="yes_no"),
        _f("D48", "Date of salary payment", "date", "extract", "call_report"),
        _f("F48", "Mode of salary payment", "text", "extract", "call_report"),
        _f("B50", "Average stock held", "money", "extract", "call_report",
           units="AED"),
        _f("D50", "Average stock - no. of days to sales", "number", "extract",
           "call_report",
           note="As the RM recorded it. Not computed from B50 and sales here - "
                "the LA reviewer compares the RM's stated days against the "
                "financials, and a number calculated at compose time would "
                "agree with itself and prove nothing."),
        _f("F50", "Obsolescence risk if any", "text", "extract",
           "call_report"),
        _f("B51", "Stock insurance availed", "flag", "extract", "call_report",
           enum="yes_no"),
        _f("D51", "Stock insurance details", "text", "extract", "call_report",
           note="Also fills LA!C165 when no stock statement was filed. When "
                "insurance is not availed this holds the reason instead, which "
                "is what LA!C166 has to justify."),
        _f("B53", "Any legal case (collections / remedial confirmation)",
           "flag", "extract", "call_report", enum="yes_no",
           note="Also fills LA!L29."),
        _f("B55", "YTD VAT returns attached", "flag", "extract", "call_report",
           enum="yes_no"),
        _f("D55", "Justification if VAT returns not attached", "prose",
           "extract", "call_report"),
        _f("B56", "Corporate Tax certificate attached", "flag", "extract",
           "call_report", enum="yes_no"),
        _f("D56", "First Corporate Tax return filing due date", "date",
           "extract", "call_report"),
        _f("B57", "Comment if Corporate Tax certificate not attached", "prose",
           "extract", "call_report"),
    ],
            sheet=SHEET_CR,
            note="The site-visit block. Printed on the NTB form in full and "
                 "abridged on the renewal supplement, so on a renewal several "
                 "of these come back empty - which is the correct answer, not a "
                 "gap: a renewal visit does not re-describe the furniture."),

    _fields("call_report_ownership",
            "Call Report - Ownership, Sponsor and Succession", "R62:R67", [
        _f("A62", "Background of all Owners / Partners / Directors", "prose",
           "extract", "call_report"),
        _f("A63", "Comment on Local Sponsor's reputation", "prose", "extract",
           "call_report"),
        _f("B64", "Any negative feedback on reputation from expat partner",
           "flag", "extract", "call_report", enum="yes_no"),
        _f("B65", "Any known involvement in illegal activities", "flag",
           "extract", "call_report", enum="yes_no",
           note="A Yes stops the case. Left blank rather than defaulted to No - "
                "an unasked question and a negative answer are not the same "
                "finding."),
        _f("A66", "Management / succession risk", "prose", "extract",
           "call_report",
           note="Key staff and the back-up in the signatory's absence."),
        _f("B67", "Successor to the business - Name", "text", "extract",
           "call_report"),
        _f("D67", "Successor - Designation / Relationship with signatory",
           "text", "extract", "call_report"),
    ],
            sheet=SHEET_CR,
            note="NTB-weighted. The workshop feedback confirms a manager who is "
                 "neither shareholder nor personal guarantor is out of scope on "
                 "a renewal, so on renewals this block is thin by rule."),

    _table("call_report_counterparties",
           "Call Report - Counterparty Detail (customers and suppliers)",
           "R71:R81", 71, 72, 81, [
               _col("A", "Name", "text", "extract", "call_report"),
               _col("B", "Country", "text", "extract", "call_report",
                    enum="countries"),
               _col("C", "Customer / Supplier", "enum", "extract",
                    "call_report",
                    note="Which side of the trade. The Word form prints four "
                         "blocks of five (export sales, local sales, "
                         "international suppliers, local suppliers); this table "
                         "is their union with the block carried on C and D, so "
                         "no slot is lost and no empty block is counted."),
               _col("D", "Local / International", "enum", "extract",
                    "call_report"),
               _col("E", "% of sales or purchases", "percent", "extract",
                    "call_report",
                    note="Out of 100. Reads against the same side named in C, "
                         "so a supplier's share is a share of purchases."),
               _col("F", "Terms of trade", "text", "extract", "call_report",
                    note="e.g. 60 days credit, LC at sight, advance. Nothing "
                         "else in the pack states this, and it is what the "
                         "debtor and creditor day assumptions rest on."),
               _col("G", "Relationship since", "text", "extract",
                    "call_report"),
               _col("H", "Products", "text", "extract", "call_report"),
               _col("J", "Concentration remark", "prose", "extract",
                    "call_report"),
           ],
           sheet=SHEET_CR,
           note="Ten rows, because the form offers ten counterparty slots per "
                "side and the LA's own Top 5 blocks cannot hold terms of trade, "
                "relationship since or products. Feeds LA!A258:A262 and "
                "LA!E268:E262 as a fallback when no buyer-supplier declaration "
                "was filed."),

    _table("call_report_referees", "Call Report - Market Feedback (NTB)",
           "R83:R86", 83, 84, 86, [
               _col("A", "Name of the referee", "text", "extract",
                    "call_report"),
               _col("B", "Relationship with our borrower/customer", "text",
                    "extract", "call_report"),
               _col("C", "Opinion", "prose", "extract", "call_report"),
               _col("D", "RAKBANK customer", "flag", "extract", "call_report",
                    enum="yes_no"),
               _col("E", "CIF # (if RAKBANK customer)", "text", "extract",
                    "call_report"),
               _col("F", "Any negative reference", "flag", "extract",
                    "call_report", enum="yes_no"),
               _col("G", "Remarks", "prose", "extract", "call_report"),
           ],
           sheet=SHEET_CR,
           note="NTB only - the workshop feedback states customer feedback is "
                "not taken on renewals, and web search substitutes for it. "
                "Summarised into LA!C323."),

    # -----------------------------------------------------------------------
    # The workbook's own Call Report Scheduler and Simplified Questionnaire.
    # Both are sheets of the SME LA that the format did not carry at all, and
    # LA!I5 explicitly routes a TWC renewal through the questionnaire.
    # -----------------------------------------------------------------------

    _fields("call_report_scheduler", "Call Report Scheduler", "R4:R14", [
        _f("C4", "CIF", "text", "derive", "formula", formula="=LA!C59"),
        _f("C5", "Company Name", "text", "derive", "formula",
           formula="=LA!A59"),
        _f("C8", "Next Review Date", "date", "derive", "formula",
           formula="=LA!H25",
           note="The proposed limit expiry date. Manually typed in the sample, "
                "but it is the same date as LA!H25 and disagreeing with it is "
                "always an error."),
        _f("F8", "UDC Value", "money", "derive", "formula", units="AED",
           formula="=LA!F280",
           note="Undated cheque value. Drives call tiering: <=2M, <=4M, above."),
    ],
            sheet=SHEET_CRS,
            note="The product / limit / processing-fee block at B16:G20 of this "
                 "sheet mirrors LA!A327:I330 cell for cell and is written from "
                 "the crops section. It is deliberately NOT redeclared here - "
                 "the same figure counted twice would flatter the coverage "
                 "number without filling anything new."),

    _table("call_report_calls", "Call Report Scheduler - Calls Recorded",
           "R11:R14", 11, 12, 14, [
               _col("A", "Role", "text", "derive", "formula",
                    note="Fixed ladder: RM, AVP, VP. Positional - the row is "
                         "what says whose call it was."),
               # Not manual: the template computes all three rows off the tier
               # at F8. Row 12 is the literal "Next Review Date", rows 13 and 14
               # step back 6/8 and 4 months from C8 or return N/A below the
               # threshold. Declaring it manual asked the reviewer to retype a
               # date the workbook already knows, and would have written over
               # the ladder.
               _col("C", "Call details", "text", "derive", "formula",
                    formula='=IF($F$8<=2000000,...,IF($F$8<=4000000,'
                            'EDATE($C$8,-6),EDATE($C$8,-8)))',
                    note="The tier at F8 (the UDC value from LA!F270) decides "
                         "how many of the three calls are required at all."),
               # Manual, not extract, even though the RM's row is prefilled from
               # the Call Report's date of visit. The AVP's call is the AVP's own
               # entry, and row 14 is a template formula off LA!K272 that must
               # never be written - so calling the whole column an extraction
               # would report two cells as an extractor gap when one is the
               # senior's own entry and the other is not ours at all.
               _col("D", "Visit Date", "date", "manual", "manual",
                    note="Row 12 (the RM) is filled from the Call Report's date "
                         "of visit, which is the visit it reports. Row 13 is the "
                         "AVP's own. Row 14 is =IF(ISBLANK(LA!K282),\"\","
                         "LA!K282) in the template and is left to it."),
               _col("E", "Whether call recorded in the approved LA", "enum",
                    "manual", "manual", enum="met"),
               # Also the template's, not the reviewer's: each row turns E into
               # an instruction ("Validate with LA" / "Call to be done").
               _col("F", "Remarks", "prose", "derive", "formula",
                    formula='=IF(E12="Yes","Validate with LA",'
                            'IF(E12="No","Call to be done",""))',
                    note="Rows 13 and 14 carry this in the sample LA and row 12 "
                         "is empty there, which reads as a cleared cell rather "
                         "than a different design - the three rows are otherwise "
                         "identical. Confirm against a pristine template before "
                         "treating row 12 as the reviewer's to type."),
           ],
           sheet=SHEET_CRS,
           note="Three rows, one per role, and the tier at F8 decides how many "
                "must be filled."),

    _fields("simplified_questionnaire",
            "Simplified Questionnaire - LA Questionnaire for TWC Renewals",
            "R2:R38", [
        _f("A3", "Customer Name", "text", "derive", "formula",
           formula='=IF(LA!A59="","",LA!A59)'),
        _f("G3", "CIF #", "text", "derive", "formula",
           formula='=IF(LA!C59="","",LA!C59)'),
        _f("H3", "CLR", "text", "derive", "formula",
           formula='=IF(LA!J59="","",LA!J59)'),
        _f("I3", "Banking Relation Since", "date", "derive", "formula",
           formula='=IF(LA!H59="","",LA!H59)'),
        _f("J3", "Borrowing Relation Since", "date", "derive", "formula",
           formula='=IF(LA!I59="","",LA!I59)'),

        # 1. Change in Shareholding / Signatory, including intra-shareholder.
        _f("G11", "1.1 No Change", "flag", "extract", "call_report",
           enum="yes_no",
           note="Yes when the Call Report answers No to any change in ownership "
                "or signatory. The two questions are the same question asked in "
                "opposite polarity, which is why this reads off one cell rather "
                "than being typed twice and allowed to disagree."),
        _f("H11", "1.1 Remarks", "prose", "manual", "manual"),
        _f("G12", "1.2 Change in local (silent partner), if applicable",
           "flag", "manual", "manual", enum="yes_no",
           note="Which holder changed is not on the Call Report - it answers at "
                "company level. Judged against LA!A77:I84 against last year's."),
        _f("H12", "1.2 Remarks", "prose", "manual", "manual"),
        _f("G13", "1.3 Change in other non-signatory shareholders / silent "
                  "investors", "flag", "manual", "manual", enum="yes_no"),
        _f("H13", "1.3 Remarks", "prose", "manual", "manual"),
        _f("G14", "1.4 Change in signatory / key decision makers", "flag",
           "extract", "call_report", enum="yes_no",
           note="Yes when the Call Report answers Yes to a change in ownership "
                "or signatory."),
        _f("H14", "1.4 Remarks", "prose", "manual", "manual"),

        # 2. Change in business model. The >25%-of-sales tests need the
        # counterparty and product splits, which is why the Call Report's
        # narrative is the source for the headline and the sub-tests are not.
        _f("G16", "2.1 No material change", "flag", "extract", "call_report",
           enum="yes_no",
           note="Yes when the Call Report answers No to a change in product "
                "line."),
        _f("H16", "2.1 Remarks", "prose", "manual", "manual"),
        _f("G17", "2.2 Material change in main products / services offered "
                  "(>=25% of turnover)", "flag", "extract", "call_report",
           enum="yes_no",
           note="Reads No when the Call Report answers No to a change in product "
                "line - nothing changed, so nothing changed materially. It does "
                "NOT read Yes off a Yes there: whether the change reaches 25% of "
                "turnover is judged against the product split at "
                "call_report_counterparties!H, so a Yes leaves this blank for the "
                "reviewer rather than asserting a threshold nobody tested."),
        _f("H17", "2.2 Remarks", "prose", "manual", "manual"),
        _f("G18", "2.3 Material change in core markets / clientele "
                  "(>=25% of turnover)", "flag", "manual", "manual",
           enum="yes_no",
           note="Needs the counterparty share split at "
                "call_report_counterparties!E compared against last year's. "
                "The threshold test is the analyst's."),
        _f("H18", "2.3 Remarks", "prose", "manual", "manual"),
        _f("G19", "2.4 Material change in payment/credit terms "
                  "(debtor/creditor days +/-25%)", "flag", "manual", "manual",
           enum="yes_no",
           note="Judged against call_report_counterparties!F terms of trade and "
                "the financials' debtor and creditor days."),
        _f("H19", "2.4 Remarks", "prose", "manual", "manual"),

        # 3. Conduct since last renewal, across every exposure of the borrower
        # and its related parties.
        _f("G22", "3.1.1 Inward / Outward cheque returns within policy", "flag",
           "manual", "manual", enum="yes_no",
           note="The counts and amounts are extracted into the 12M and 6M "
                "conduct tables; whether they are within policy is a threshold "
                "call against the return percentage at LA!L107 and LA!L126."),
        _f("H22", "3.1.1 Remarks", "prose", "manual", "manual"),
        _f("G23", "3.1.2 Within past dues criteria for downgrade", "flag",
           "manual", "manual", enum="yes_no",
           note="Two successive instances over two successive months of past "
                "dues > 15 days. The instances are in the past_dues table; "
                "counting them into a downgrade is the credit decision."),
        _f("H23", "3.1.2 Remarks", "prose", "manual", "manual"),
        _f("G25", "3.2.1 Currently regular and not in Bucket 2 in last "
                  "6 months", "flag", "manual", "manual", enum="yes_no",
           note="Covers RFL, ABF and retail products - personal, auto, "
                "mortgage and cards - which the AECB report carries but the LA "
                "sheet does not tabulate."),
        _f("H25", "3.2.1 Remarks", "prose", "manual", "manual"),

        # 4. Credit turnover against last renewal.
        _f("G27", "4.1 Stable (+/- 10%) from last year's levels", "flag",
           "manual", "manual", enum="yes_no",
           note="Read against the CTO variance the template already computes at "
                "LA!I152. Left manual because a percentage either side of a "
                "threshold is a judgement the reviewer signs, and because that "
                "variance annualises a 6-month CTO against a full year."),
        _f("H27", "4.1 Remarks", "prose", "manual", "manual"),
        _f("G28", "4.2 Decline up to <=25%", "flag", "manual", "manual",
           enum="yes_no"),
        _f("H28", "4.2 Remarks", "prose", "manual", "manual"),
        _f("G29", "4.3 VAT statements obtained as per BAU process", "enum",
           "fetch", "intake", enum="yes_no",
           note="An attachment fact, answered from the case's own manifest."),
        _f("H29", "4.3 Remarks", "prose", "manual", "manual"),

        # 5. Policy compliance.
        _f("G31", "5.1 No Deviation", "flag", "manual", "manual",
           enum="yes_no",
           note="Judged against the policy_breaches table at LA!R15:R19."),
        _f("H31", "5.1 Remarks", "prose", "manual", "manual"),
        _f("G32", "5.2 Deviation continuing from last renewal", "flag",
           "manual", "manual", enum="yes_no",
           note="Needs last year's breaches, which come from the prior LA, "
                "compared to this year's."),
        _f("H32", "5.2 Remarks", "prose", "manual", "manual"),

        # 6. Covenants of the last sanction.
        _f("G34", "6.1 Compliant with PY covenants / terms and conditions",
           "flag", "manual", "manual", enum="yes_no",
           note="The same judgement as the Met column of existing_covenants, "
                "rolled up. The covenants themselves are extracted from the "
                "prior LA; whether each still holds is the analyst's call."),
        _f("H34", "6.1 Remarks", "prose", "manual", "manual"),

        # 7. AECB / RB5 / CBRB acceptability.
        _f("G36", "7.1 AECB of borrower, shareholder and guarantors in green "
                  "OK category in past 12 months", "flag", "manual", "manual",
           enum="yes_no",
           note="The scores are extracted into pre_screening; 'green OK' is a "
                "category call across every person and entity in scope, and a "
                "missing AECB for one guarantor is not a Yes."),
        _f("H36", "7.1 Remarks", "prose", "manual", "manual"),
        _f("G37", "7.2 RB5 shows no new negation or blacklisting in last one "
                  "year", "flag", "manual", "manual", enum="yes_no"),
        _f("H37", "7.2 Remarks", "prose", "manual", "manual"),
        _f("G38", "7.3 CBRB classification NORMAL for borrower, shareholder / "
                  "signatory and related party", "flag", "manual", "manual",
           enum="yes_no",
           note="Per-party classification is extracted to "
                "external_borrowings!J. This cell asks whether EVERY party in "
                "scope is Normal, and the workshop feedback adds that a "
                "UAE-based company must have CBRB run even where the exposure "
                "is nil - so a party with no CBRB row is not automatically a "
                "Yes."),
        _f("H38", "7.3 Remarks", "prose", "manual", "manual"),
    ],
            sheet=SHEET_SQ,
            note="Switched on by LA!I5. Twenty answers, and most are threshold "
                 "judgements over figures this system already extracts rather "
                 "than facts sitting in a document - so they are declared "
                 "manual with the note naming the cells each is judged against, "
                 "which is the honest state. The four wired to the Call Report "
                 "are the ones the RM answers there in as many words. The "
                 "certification at A40 and the four signature blocks are not "
                 "declared: a signature is not a cell this system fills."),

    _fields("sicr_checklist",
            "SICR Checklist - Significant Increase in Credit Risk (Wholesale)",
            "R9:R29", [
        _f("D11", "1. Any individual credit facility, subject to 3 or more deferrals of instalments due in a rolling 24-month period", "enum",
           "manual", "manual", enum="y_n"),
        _f("E11", "1. Comments if Yes", "prose", "manual", "manual"),
        _f("D12", "2. Obligor has 3 or more deferrals of consecutive instalments, then the days-past-due counter commences from the original due date of the first deferred instalment.", "enum", "manual", "manual", enum="y_n"),
        _f("E12", "2. Comments if Yes", "prose", "manual", "manual"),
        _f("D13", "3. Days Past Due: Credit facilities with repayments more than 30 days past due must be identified as deteriorating assets",
           "enum", "manual", "manual", enum="y_n",
           note="The instances are in the past_dues table; whether any "
                "crosses 30 DPD is read there."),
        _f("E13", "3. Comments if Yes", "prose", "manual", "manual"),
        _f("D15", "4. Deterioration of financial performance, including but not limited to, actual or expected decline in revenues or margins, increase in operating risks, deficiencies in working capital, breaching/deterioration of quantitative Credit facility covenants and/or rising liquidity risks.",
           "enum", "manual", "manual", enum="y_n",
           note="Judged against financial_highlights and existing_covenants."),
        _f("E15", "4. Comments if Yes", "prose", "manual", "manual"),
        _f("D16", "5. Deterioration in the value, quality or income-producing ability of the obligor's assets, increase in balance sheet leverage and/or negative equity. Deterioration in the ability of the obligor to utilize its assets, for instance caused by the loss or damage of these assets.",
           "enum", "manual", "manual", enum="y_n"),
        _f("E16", "5. Comments if Yes", "prose", "manual", "manual"),
        _f("D17", "6. Deterioration in the competitive position of the obligor. Disruption in the position of the obligor vis-a-vis its clients and/or suppliers. Disruption in the business and/or economic conditions, in particular, bankruptcy of a counterparty, economic difficulty in the sector in which the obligor operates, particularly when taking into account the obligor's position in that sector.", "enum", "manual", "manual",
           enum="y_n"),
        _f("E17", "6. Comments if Yes", "prose", "manual", "manual"),
        _f("D18", "7. Ineffective governance, sudden management changes, sudden change in the scope of business or organizational structure (such as the discontinuance of a segment of the business) that can result in a significant change in the obligor’s ability to meet its obligations", "enum",
           "manual", "manual", enum="y_n"),
        _f("E18", "7. Comments if Yes", "prose", "manual", "manual"),
        _f("D19", "8. Downgrade of the credit facility in publically available information from external parties, such as rating agencies and/or a credit bureau.", "enum", "manual", "manual",
           enum="y_n",
           note="The AECB score and CBRB classification are extracted into "
                "pre_screening and external_borrowings; a downgrade against "
                "last year's is the analyst's comparison."),
        _f("E19", "8. Comments if Yes", "prose", "manual", "manual"),
        _f("D20", "9. Unavailable/inadequate financial information and/or financial statements", "enum", "manual", "manual",
           enum="y_n"),
        _f("E20", "9. Comments if Yes", "prose", "manual", "manual"),
        _f("D21", "10. Qualified report by external auditors", "enum",
           "manual", "manual", enum="y_n",
           note="The audit opinion is extracted with the financials; qualified "
                "or not is read there."),
        _f("E21", "10. Comments if Yes", "prose", "manual", "manual"),
        _f("D22", "11. Significant contingent liabilities", "enum", "manual",
           "manual", enum="y_n"),
        _f("E22", "11. Comments if Yes", "prose", "manual", "manual"),
        _f("D23", "12. Pending litigation resulting in a detrimental impact",
           "enum", "manual", "manual", enum="y_n"),
        _f("E23", "12. Comments if Yes", "prose", "manual", "manual"),
        _f("D24", "13. Loss of key staff critical to the organization",
           "enum", "manual", "manual", enum="y_n"),
        _f("E24", "13. Comments if Yes", "prose", "manual", "manual"),
        _f("D25", "14. Increase in operational risk and higher occurrence of fraudulent activities which are material to impact repayment of facilities", "enum", "manual", "manual",
           enum="y_n"),
        _f("E25", "14. Comments if Yes", "prose", "manual", "manual"),
        _f("D26", "15. Continued delay and non-cooperation by the obligor in providing key relevant documentation", "enum", "manual", "manual", enum="y_n"),
        _f("E26", "15. Comments if Yes", "prose", "manual", "manual"),
        _f("D27", "16. Any other evidence that full repayment of interest and principal without realization of collateral is unlikely", "enum", "manual", "manual",
           enum="y_n"),
        _f("E27", "16. Comments if Yes", "prose", "manual", "manual"),
        _f("D28", "17. Where the majority owning parent is showing stress such as SICR or worse, then there is a risk of diversion of funds from the obligor, who should also be considered as subject to SICR.",
           "enum", "manual", "manual", enum="y_n"),
        _f("E28", "17. Comments if Yes", "prose", "manual", "manual"),
        _f("D29", "18. Economic Environment: Analyze and document the relation between macroeconomic conditions and obligors’ credit risk drivers for the purpose of SICR assessment. Include implications of a material geopolitical, environmental and operating risks", "enum",
           "manual", "manual", enum="y_n"),
        _f("E29", "18. Comments if Yes", "prose", "manual", "manual"),
    ],
            sheet=SHEET_SICR,
            note="Every answer is a credit judgement, not a document fact, so "
                 "all 18 are declared manual - the template ships with every "
                 "cell at N and the reviewer flips the ones that apply. "
                 "Comments are required only where Criteria Met is Y, and an "
                 "exception (criteria triggered but no SICR concluded) needs "
                 "CCO and CRO agreement per the sheet's own preamble."),

    _fields("utp_checklist",
            "UTP Checklist - Unlikeliness to Pay",
            "R7:R34", [
        # General indicators, rows 8-17.
        _f("D8", "a. The LFI makes an account-specific provision due to a significant decline in credit worthiness of the Obligor, subsequent to the origination of the Credit Facility.", "enum",
           "manual", "manual", enum="y_n"),
        _f("E8", "a. Comments", "prose", "manual", "manual"),
        _f("D9", "b. The Interest and/or fee relating to the Credit Facility is Past Due more than 90 days.", "enum",
           "manual", "manual", enum="y_n",
           note="DPD instances are in the past_dues table."),
        _f("E9", "b. Comments", "prose", "manual", "manual"),
        _f("D10", "c. The bank sells part of a Credit Facility at an economic loss exceeding 30% of the amount which is the greater of the current outstanding balance and the net present value of the Credit Facility.",
           "enum", "manual", "manual", enum="y_n"),
        _f("E10", "c. Comments", "prose", "manual", "manual"),
        _f("D11", "d. The bank has filed for the Obligor’s bankruptcy or a similar order with respect to the Obligor’s obligation to the bank. Alternatively, the Obligor has become insolvent, has sought voluntary liquidation, or has been placed into bankruptcy by any other party", "enum",
           "manual", "manual", enum="y_n"),
        _f("E11", "d. Comments", "prose", "manual", "manual"),
        _f("D12", "e. The Obligor is classified as defaulted by another bank. In this case, move to Stage 3 after 30 days (to give time to see if there are any reporting errors)", "enum", "manual",
           "manual", enum="y_n",
           note="Other-bank classifications are extracted into "
                "external_borrowings from the CBRB."),
        _f("E12", "e. Comments", "prose", "manual", "manual"),
        _f("D13", "f. There is evidence that the Obligor is capable but unwilling to meet its contractual credit obligations", "enum", "manual", "manual",
           enum="y_n"),
        _f("E13", "f. Comments", "prose", "manual", "manual"),
        _f("D14", "g. The bank has to liquidate collateral due to a decline in the Obligor’s credit worthiness", "enum", "manual", "manual", enum="y_n"),
        _f("E14", "g. Comments", "prose", "manual", "manual"),
        _f("D15", "h. The Obligor is classified in the default grade by approved credit rating agencies included in the Capital Adequacy Regulations", "enum", "manual", "manual", enum="y_n"),
        _f("E15", "h. Comments", "prose", "manual", "manual"),
        _f("D16", "i. Material concessions to the Credit Facility’s original contractual obligations have been granted formally in writing, or informally, in the context of a restructuring, including but not limited to a bullet Repayment, significant grace periods, payment holidays or low Repayment at the beginning of the Repayment schedule [This point is not applicable for FIGP product for which Sr. no. (h) of the subsequent table would be applicable instead of above].", "enum", "manual",
           "manual", enum="y_n"),
        _f("E16", "i. Comments", "prose", "manual", "manual"),
        _f("D17", "j. For Wholesale Obligors based in the UAE, one of the owners of the company has left the UAE without a clear rationale, for a period greater than 6 months. Unless a Power of Attorney (POA) is held by another person or other shareholders who are in the country.", "enum", "manual", "manual", enum="y_n"),
        _f("E17", "j. Comments", "prose", "manual", "manual"),

        # Additional criteria for Wholesale obligors, rows 21-34.
        _f("D21", "a. A significant deterioration in financial performance of the Obligor leading to financial difficulty,", "enum", "manual",
           "manual", enum="y_n"),
        _f("E21", "a. Comments", "prose", "manual", "manual"),
        _f("D22", "b. A high likelihood that the Obligor will enter bankruptcy or other material financial reorganisation,", "enum", "manual", "manual", enum="y_n"),
        _f("E22", "b. Comments", "prose", "manual", "manual"),
        _f("D23", "c. Crisis in the Obligor’s sector,", "enum", "manual",
           "manual", enum="y_n"),
        _f("E23", "c. Comments", "prose", "manual", "manual"),
        _f("D24", "d. A breach of a material covenant included in the Credit Facility structure,", "enum", "manual", "manual", enum="y_n",
           note="Judged against the Met column of existing_covenants."),
        _f("E24", "d. Comments", "prose", "manual", "manual"),
        _f("D25", "e. Repeated restructurings granted to the Obligor due to financial difficulties faced by the Obligor,", "enum", "manual", "manual", enum="y_n"),
        _f("E25", "e. Comments", "prose", "manual", "manual"),
        _f("D26", "f. The Obligor’s sources of income to repay the Obligor’s Credit Facility are no longer existent or are distressed,", "enum", "manual", "manual", enum="y_n"),
        _f("E26", "f. Comments", "prose", "manual", "manual"),
        _f("D27", "g. A significant deterioration in the quality of Obligor’s operating assets leading to an inability to operate these assets efficiently. For asset-based Lending, this should include the ability of the assets to generate sufficient cash flows,",
           "enum", "manual", "manual", enum="y_n"),
        _f("E27", "g. Comments", "prose", "manual", "manual"),
        _f("D28", "h. A significant deterioration in the value of collateral, • LTV > 100%, • Rental coverage falling below 1x (for FIGP customers) • past dues remaining over 60 days for more than 6 months All 3 conditions to be met for considering under UTP.",
           "enum", "manual", "manual", enum="y_n"),
        _f("E28", "h. Comments", "prose", "manual", "manual"),
        _f("D29", "i. Pending litigations or regulatory changes resulting in material negative consequences,", "enum", "manual",
           "manual", enum="y_n"),
        _f("E29", "i. Comments", "prose", "manual", "manual"),
        _f("D30", "j. The Default of a Subsidiary for which the Obligor provides a guarantee,", "enum", "manual", "manual",
           enum="y_n"),
        _f("E30", "j. Comments", "prose", "manual", "manual"),
        _f("D31", "k. A loss of key staff to the Obligor’s organisation,",
           "enum", "manual", "manual", enum="y_n"),
        _f("E31", "k. Comments", "prose", "manual", "manual"),
        _f("D32", "l. Breach of major terms and conditions of the Facility and/or practice of non-payment on due dates,", "enum", "manual", "manual",
           enum="y_n"),
        _f("E32", "l. Comments", "prose", "manual", "manual"),
        _f("D33", "m. For Wholesale Obligors, maintaining a material overdraft constantly up to or above limits with limited and irregular inflows, or", "enum", "manual",
           "manual", enum="y_n",
           note="Utilization against limits is in facility_utilization; "
                "'constantly up to or above' is the reviewer's reading of it."),
        _f("E33", "m. Comments", "prose", "manual", "manual"),
        _f("D34", "n. Other circumstances and external factor that would affect the Obligor’s ability to repay.", "enum", "manual", "manual", enum="y_n"),
        _f("E34", "n. Comments", "prose", "manual", "manual"),
    ],
            sheet=SHEET_UTP,
            note="UTP classification is not automatic - it is a holistic "
                 "creditworthiness call backed by factual evidence, and an "
                 "account exhibiting UTP moves to Stage 3. All 24 answers are "
                 "declared manual; the template ships every cell at N. For "
                 "not considering as UTP where a criterion fires, the business "
                 "unit justifies and the DLA holder approves, per the sheet's "
                 "own preamble."),

    # -----------------------------------------------------------------------
    # The workbook's own System checklist - one row per screened party, one
    # column per bank system checked. B1/B2/B3 are the template's own formulas
    # off LA!A59/C59/B5 and are left to it.
    # -----------------------------------------------------------------------

    _table("system_checklist", "System Checks - per party", "R11:R26",
           11, 12, 26, [
               _col("A", "S.No", "number", "derive", "formula",
                    note="Ordinal. Positional - the row number is the answer, "
                         "not a fact any document states."),
               _col("B", "Company / Individual Name", "text", "extract",
                    "screening"),
               # Every check column records whether the check WAS PERFORMED for
               # the party (YES / NA), not the check's outcome - the outcome
               # cells live in the LA sheet's screening block (C227:C231). The
               # screening pack's own per-party grids (RB5 checklist Company /
               # Individual Checks, the dedupe system-checks table) are the
               # evidence a check ran: a recorded disposition maps to YES, an
               # explicit not-applicable to NA, nothing recorded stays blank.
               _col("C", "BBG monitoring report", "flag", "extract",
                    "screening"),
               _col("D", "Turnover report", "flag", "extract", "screening"),
               _col("E", "Outstanding report", "flag", "extract", "screening"),
               _col("F", "Finacle (CRM)", "flag", "extract", "screening"),
               _col("G", "AECB", "flag", "extract", "screening",
                    alt_source="aecb"),
               _col("H", "RB5 checks (CBRB)", "flag", "extract", "screening"),
               _col("I", "Blacklisting", "flag", "extract", "screening"),
               _col("J", "Raknet Reject (FCY block)", "flag", "extract",
                    "screening"),
               _col("K", "RFL Case History (Crystal Report)", "flag",
                    "extract", "screening"),
               _col("L", "RLS Collection / Intellect", "flag", "extract",
                    "screening"),
               _col("M", "ALOC", "flag", "extract", "screening"),
               _col("N", "UID Clearance", "flag", "extract", "screening"),
               _col("O", "SAS - AML checks", "flag", "extract", "screening"),
               _col("P", "Google checks", "prose", "extract", "screening",
                    note="Narrative, verbatim from the screening pack's web / "
                         "adverse-media note - the one column here that is a "
                         "finding rather than a YES."),
           ],
           sheet=SHEET_SC,
           note="Checks to be performed on all parties - borrower, "
                "co-borrowers, promoters, signatories, corporates linked in "
                "AECB / CRM. One row per party from the screening pack's "
                "per-party check grids, coalesced across the pack's several "
                "checklist files by party name."),

    # -----------------------------------------------------------------------
    # The workbook's own ROA sheet. A fixed product ladder like CROPS - each
    # row IS a product, so values are seated by matching the facility's NAME,
    # never by array position. Only the input columns are declared: D/F/H..N
    # are the template's own formulas (and the new-term-loan rows read the
    # New Term Loan Schedule sheet), and the roll-up at R37-R51 is likewise
    # Excel's. The ten existing / ten new term-loan rows are NOT declared:
    # "Term Loan - 3" is a slot, not a product, and no extracted name can say
    # which slot a given loan belongs in.
    # -----------------------------------------------------------------------

    _fields("roa_inputs", "ROA - Facility Inputs", "R5:R33", [
        _f("B5", "Overdraft - Limit", "money", "extract", "term_sheet",
           units="AED", alt_source="structure"),
        _f("C5", "Overdraft - Expected utilisation %", "percent", "manual",
           "manual", note="The RM's assumption, not a documented fact."),
        _f("E5", "Overdraft - Int./Com. rate", "percent", "extract",
           "term_sheet", alt_source="structure",
           note="Only an ABSOLUTE quoted rate fills ('at 15.5% per annum'). "
                "A spread over or under a base rate ('1.75% below SME Prime') "
                "is not a rate and stays blank for the RM."),
        _f("G5", "Overdraft - Cost of funds", "percent", "fetch",
           "bank_system", note="Treasury's figure, not in any pack document."),
        _f("B6", "Trust Receipts - Limit", "money", "extract", "term_sheet",
           units="AED", alt_source="structure"),
        _f("C6", "Trust Receipts - Expected utilisation %", "percent",
           "manual", "manual"),
        _f("E6", "Trust Receipts - Int./Com. rate", "percent", "extract",
           "term_sheet", alt_source="structure"),
        _f("G6", "Trust Receipts - Cost of funds", "percent", "fetch",
           "bank_system"),
        _f("B7", "Local Bills Discounting (PDC) - Limit", "money", "extract",
           "term_sheet", units="AED", alt_source="structure"),
        _f("C7", "Local Bills Discounting - Expected utilisation %", "percent",
           "manual", "manual"),
        _f("E7", "Local Bills Discounting - Int./Com. rate", "percent",
           "extract", "term_sheet", alt_source="structure"),
        _f("G7", "Local Bills Discounting - Cost of funds", "percent",
           "fetch", "bank_system"),
        _f("B8", "Loan against Invoices - Limit", "money", "extract",
           "term_sheet", units="AED", alt_source="structure"),
        _f("C8", "Loan against Invoices - Expected utilisation %", "percent",
           "manual", "manual"),
        _f("E8", "Loan against Invoices - Int./Com. rate", "percent",
           "extract", "term_sheet", alt_source="structure"),
        _f("G8", "Loan against Invoices - Cost of funds", "percent", "fetch",
           "bank_system"),
        _f("B9", "STL against pro-forma invoices - Limit", "money", "extract",
           "term_sheet", units="AED", alt_source="structure"),
        _f("C9", "STL - Expected utilisation %", "percent", "manual",
           "manual"),
        _f("E9", "STL - Int./Com. rate", "percent", "extract", "term_sheet",
           alt_source="structure"),
        _f("G9", "STL - Cost of funds", "percent", "fetch", "bank_system"),
        _f("B31", "Letters of Credit - Limit", "money", "extract",
           "term_sheet", units="AED", alt_source="structure"),
        _f("C31", "Letters of Credit - Expected utilisation %", "percent",
           "manual", "manual"),
        _f("E31", "Letters of Credit - Commission rate", "percent", "extract",
           "term_sheet", alt_source="structure"),
        _f("G31", "Letters of Credit - Cost of funds", "percent", "fetch",
           "bank_system"),
        # The two LG rows split on cash security, which a facility NAME states
        # about as often as not. A generic "Guarantee Facility" fills neither -
        # seating it on either row would assert a security position no document
        # stated - so these two fill only when the letter itself says cash
        # secured or unsecured.
        _f("B32", "LG (Cash Secured) - Limit", "money", "extract",
           "term_sheet", units="AED", alt_source="structure"),
        _f("E32", "LG (Cash Secured) - Commission rate", "percent", "extract",
           "term_sheet", alt_source="structure"),
        _f("B33", "LG (Non Cash Unsecured) - Limit", "money", "extract",
           "term_sheet", units="AED", alt_source="structure"),
        _f("E33", "LG (Non Cash Unsecured) - Commission rate", "percent",
           "extract", "term_sheet", alt_source="structure"),
    ],
            sheet=SHEET_ROA,
            note="Row = product, matched on the extracted facility name. "
                 "Expected utilisation and cost of funds are the RM's and "
                 "treasury's respectively and are declared, not filled. "
                 "D, F and H..N are the template's own formulas."),

    # -----------------------------------------------------------------------
    # The workbook's own CAM (Credit Assessment Memo) sheet. Almost every CAM
    # cell is the template's own formula off the LA sheet and is left to Excel.
    # The exception is the Total row of each banking-conduct block: the
    # template sums only column B (CTO) for itself, and analysts hand-key the
    # other totals - Avg Balance, the return counts and amounts, and the
    # outward-return % - on both live memos. Declared here as derive cells
    # whose formulas sum the LA conduct band directly (CAM rows 74-83 mirror
    # LA 97-106 and 90-99 mirror LA 111-125 cell for cell), so the figures
    # stand on the same extracted rows the LA sheet carries and nothing is
    # keyed twice. H is the outward-return %, net of re-presentations, same
    # arithmetic as the LA L-column policy formula but over the totals.
    # -----------------------------------------------------------------------

    _fields("cam_conduct_totals", "CAM - Banking Conduct Totals", "R84:R100", [
        _f("C84", "12M Total - Avg Balance", "money", "derive", "formula",
           units="AED", formula="=SUM(LA!C97:C106)"),
        _f("D84", "12M Total - Inward Returns No.", "number", "derive",
           "formula", formula="=SUM(LA!D97:D106)"),
        _f("E84", "12M Total - Inward Returns Amt", "money", "derive",
           "formula", units="AED", formula="=SUM(LA!E97:E106)"),
        _f("F84", "12M Total - Outward Returns No.", "number", "derive",
           "formula", formula="=SUM(LA!H97:H106)"),
        _f("G84", "12M Total - Outward Returns Amt", "money", "derive",
           "formula", units="AED", formula="=SUM(LA!I97:I106)"),
        _f("H84", "12M Total - Outward Return %", "percent", "derive",
           "formula",
           formula="=IFERROR((SUM(LA!I97:I106)-SUM(LA!K97:K106))"
                   "/SUM(LA!B97:B106),0)"),
        _f("C100", "6M Total - Avg Balance", "money", "derive", "formula",
           units="AED", formula="=SUM(LA!C111:C125)"),
        _f("D100", "6M Total - Inward Returns No.", "number", "derive",
           "formula", formula="=SUM(LA!D111:D125)"),
        _f("E100", "6M Total - Inward Returns Amt", "money", "derive",
           "formula", units="AED", formula="=SUM(LA!E111:E125)"),
        _f("F100", "6M Total - Outward Returns No.", "number", "derive",
           "formula", formula="=SUM(LA!H111:H125)"),
        _f("G100", "6M Total - Outward Returns Amt", "money", "derive",
           "formula", units="AED", formula="=SUM(LA!I111:I125)"),
        _f("H100", "6M Total - Outward Return %", "percent", "derive",
           "formula",
           formula="=IFERROR((SUM(LA!I111:I125)-SUM(LA!K111:K125))"
                   "/SUM(LA!B111:B125),0)"),
    ],
            sheet=SHEET_CAM,
            note="The only hand-keyed cells on the CAM sheet. B84/B100 are "
                 "the template's own SUM and are not declared. Verified "
                 "against both live memos: the analyst-keyed totals equal "
                 "these sums exactly."),
]


# ---------------------------------------------------------------------------
# Policy gates. Thresholds transcribed from the Credit Underwriting Approach
# Checklist and the Simplified Questionnaire in the source workbook. These are
# deterministic checks over LA cells, NOT prose for a model to assert.
# ---------------------------------------------------------------------------

POLICY_GATES = [
    {"key": "cto_vat_variance", "cell": "I151",
     "rule": "abs(CTO vs VAT variance over 6 months) <= 20%",
     "on_breach": "Explain at A164."},
    {"key": "clean_to_cto", "cell": "E51",
     "rule": "Clean exposure <= 20% of annualised credit turnover"},
    {"key": "cto_stability", "cell": "B107/B126",
     "rule": "CTO stable within +/-10%; any decline <= 25%"},
    {"key": "aecb_score", "cell": "C237", "rule": "AECB score >= 541"},
    {"key": "aecb_adverse", "cell": "C237",
     "rule": "No default, write-off, arrangement, irregular, suspended, "
             "settlement, deceased, left-country, NDDSF, NLS, restructure or "
             "court case on any party"},
    {"key": "cbrb_classification", "cell": "J183:J192",
     "rule": "CBRB classification unclassified / Normal"},
    {"key": "outward_returns", "cell": "L107/L126",
     "rule": "Outward return % <= 10% net of re-presentations"},
    {"key": "inward_returns", "cell": "D107",
     "rule": "No more than 2 inward cheque or direct debit returns in the "
             "past 6 months"},
    {"key": "watchlist", "cell": "J59",
     "rule": "Not downgraded to internal watchlist per Credit Lens"},
    {"key": "fol_coverage", "cell": "A198:A207",
     "rule": "FOLs obtained for all other-bank TWC facilities except ABF"},
]


def sections_by_source(source):
    """Which sections a given docType feeds. Drives intake gating messages."""
    out = []
    for s in SECTIONS:
        items = s["fields"] if s["shape"] == "fields" else s["columns"]
        if any(i["source"] == source for i in items):
            out.append(s["key"])
    return out


def nil_totals_of_row(row):
    """{H, I} for one External Borrowings row given as {col: value}: see nil_row_totals."""
    vals = {"%s183" % c: v for c, v in (row or {}).items()}
    return {k[0]: v for k, v in nil_row_totals(vals).items()}


def nil_row_totals(la_values):
    """{addr: total} for the External Borrowings rows where a 'Nil' would break the
    template's =D+F and =E+G. Both inputs 'Nil' stays 'Nil' (bank, 23 Oct); a figure
    beside a 'Nil' is that figure. Rows are the section map's (R183:R192)."""
    out = {}
    def text_nil(v):
        return isinstance(v, str) and v.strip().lower() == "nil"
    def num(v):
        try:
            return float(str(v).replace(",", ""))
        except (TypeError, ValueError):
            return 0.0
    for row in range(183, 193):
        for total, a, b in (("H", "D", "F"), ("I", "E", "G")):
            x, y = la_values.get("%s%d" % (a, row)), la_values.get("%s%d" % (b, row))
            if not (text_nil(x) or text_nil(y)):
                continue
            out["%s%d" % (total, row)] = "Nil" if text_nil(x) and text_nil(y) else num(x) + num(y)
    return out


def coverage():
    """Physical LA cell counts by kind.

    A table column is ONE declaration but (last_row - first_row + 1) real
    cells, so counting declarations badly understates tables - which is where
    most of the extraction work actually is. This counts the writable band.
    """
    out = {}
    for s in SECTIONS:
        if s["shape"] == "fields":
            for f in s["fields"]:
                out[f["kind"]] = out.get(f["kind"], 0) + 1
        else:
            depth = s["last_row"] - s["first_row"] + 1
            for c in s["columns"]:
                out[c["kind"]] = out.get(c["kind"], 0) + depth
    return out


def cells_of_kind(kind):
    """Every (section_key, cell_or_col, label) of a given kind."""
    out = []
    for s in SECTIONS:
        if s["shape"] == "fields":
            out += [(s["key"], f["cell"], f["label"]) for f in s["fields"]
                    if f["kind"] == kind]
        else:
            out += [(s["key"], c["col"], c["label"]) for c in s["columns"]
                    if c["kind"] == kind]
    return out


def label_for(section_key, cell_or_col, fields_only=True):
    """The template's label for one cell, or None. Lets a reviewer edit made against
    a cell address be found again in the composed report, which is written in labels
    and knows nothing about cell addresses.

    `fields_only` by default, and that is the safe setting for anything that then
    goes looking for the label in the report: a table column's label identifies a
    COLUMN, not a row, and several of them collide with a field label elsewhere in
    the template ("Customer Name" is both a Profile column and a Customer Information
    field). Resolving those would rewrite an unrelated row, so they return None.
    """
    for s in SECTIONS:
        if s["key"] != section_key:
            continue
        if s["shape"] == "fields":
            for f in s["fields"]:
                if f["cell"] == cell_or_col:
                    return f["label"]
        elif not fields_only:
            # A table cell address is a column letter plus a row number ("D31"); the
            # column alone identifies which of the table's columns was edited.
            col = "".join(ch for ch in str(cell_or_col) if ch.isalpha()).upper()
            for c in s["columns"]:
                if str(c["col"]).upper() in (str(cell_or_col).upper(), col):
                    return c["label"]
    return None
