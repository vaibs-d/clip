// UAT 6 Nov (Nuwan, Ruwani): one pack must give one LA; owners, past dues, dates. Runs the page's own script
// in a sandbox with the DOM stubbed:  node tests/uat_repeatable.test.js
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function stub(){
  const f = function(){ return P; };
  const P = new Proxy(f, {get(t, k){
    if(k === Symbol.toPrimitive) return () => ''; if(k === 'length') return 0;
    if(k === Symbol.iterator) return function*(){}; if(k === 'then') return undefined; return P; },
    set(){ return true; }, apply(){ return P; }, construct(){ return P; }});
  return P;
}
const S = stub();
const ctx = {console, setTimeout: () => 0, clearTimeout(){}, setInterval: () => 0, clearInterval(){},
  requestAnimationFrame: () => 0, document: S, location: {hash: '', search: '', pathname: '/', href: 'http://x/'},
  navigator: {userAgent: 'node', clipboard: S},
  localStorage: {getItem: () => null, setItem(){}, removeItem(){}}, sessionStorage: {getItem: () => null, setItem(){}, removeItem(){}},
  fetch: () => new Promise(() => {}), getComputedStyle: () => S, matchMedia: () => ({matches: false, addEventListener(){}, addListener(){}}),
  history: S, MutationObserver: function(){ return S; }, ResizeObserver: function(){ return S; }, IntersectionObserver: function(){ return S; },
  addEventListener(){}, removeEventListener(){}, performance: {now: () => Date.now()}, URL, URLSearchParams,
  TextEncoder, TextDecoder, Blob: function(){ return S; }, FileReader: function(){ return S; }, Event: function(){ return S; },
  CustomEvent: function(){ return S; }, HTMLElement: function(){}, atob: s => Buffer.from(s, 'base64').toString('binary'),
  btoa: s => Buffer.from(s, 'binary').toString('base64'), crypto: require('crypto').webcrypto, Intl, structuredClone: x => JSON.parse(JSON.stringify(x))};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(script, ctx, {filename: 'index.js'});
const run = code => vm.runInContext(code, ctx);
ctx.__j = null;
function load(intake, exts, opts){
  ctx.__i = intake; ctx.__e = exts;
  run(`state = {caseId: 'LA-1', cif: '9007889', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: '9007889'};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cell = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  let c = secCells(sec).find(x => x.addr === a); const v = cellValue(sec, c); return v ? v.v : null; })()`); };
const cellHtml = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  return _xlCellHtml(sec, secCells(sec).find(x => x.addr === a)); })()`); };

const lic = (file, party, partners, more) => Object.assign({_file: file, _fileId: file, _party: party, partners}, more || {});
const ex = {
  'structure#part0': {customer_name: 'ALPHA CONTRACTING LLC', _file: 's.xlsx', _party: 'borrower'},
  'cmr#part0': {_file: 'BBGCMR_Borrower.pdf', _party: 'borrower', customer_name: 'ALPHA CONTRACTING LLC', cif: '9007889',
    group_code: 'GRP1', past_dues: 'STL1 | 100.00', limit_utilization_aed: 0,
    shareholders: [{name: 'SARA ONE', share_pct: 51, auth_signatory: true}, {name: 'OMAR TWO', share_pct: 49, auth_signatory: false}],
    past_due_instances: [{facility_type: 'SHORT TERM LOAN', reference_no: 'STL1', amount_aed: 100, party: 'ALPHA CONTRACTING LLC'}]},
  'cmr#part1': {_file: 'BBGCMR_Co-Borrower.pdf', _party: 'coborrower', customer_name: 'ALPHA GENERAL TRADING LLC', past_due_instances: [],
    shareholders: [{name: 'OMAR TWO', share_pct: 70, auth_signatory: false}, {name: 'SARA ONE', share_pct: 30, auth_signatory: false}]},
  'bank_exposure#part0': {_file: 'CRM_Report.pdf', _party: 'borrower', cif: '9007889', total_outstanding_aed: 900,
    accounts: [{account_type: 'TRADEFINANCE', facility_type: 'SHORT TERM LOAN', outstanding_aed: -300}, {account_type: 'CURRENT ACCOUNT', outstanding_aed: 5}],
    loans: [{product: 'AUTO CREDIT APPROVED', agreement_number: '1', outstanding_aed: 900, amount_aed: 1000, emi_aed: 10}]},
  'la_prior#part0': {_file: 'LA.xlsx', _pages: 'sheet LAF', la_reference_no: 'PY/1', group_code: 'NA'},
  'trade_licence#part0': lic('moa-old.pdf', 'borrower', [{name: 'First Party', entity_name: 'ALPHA CONTRACTING - L L C', shareholding_pct: 20},
    {name: 'Second Party', entity_name: 'ALPHA CONTRACTING - L L C', shareholding_pct: 80}]),
  'trade_licence#part1': lic('moa-amended.pdf', 'borrower', [{name: 'Sara One', entity_name: 'Alpha Contracting L L C', shareholding_pct: 51},
    {name: 'Omar Two', entity_name: 'Alpha Contracting L L C', shareholding_pct: 49}, {name: 'Old Founder', entity_name: 'Alpha Contracting L L C', relationship_type: 'Partner'}]),
  'trade_licence#part2': lic('tl-co.pdf', 'coborrower', [{name: 'OMAR TWO TWO', entity_name: 'ALPHA GENERAL TRADING LLC'}, {name: 'SARA ONE', entity_name: 'ALPHA GENERAL TRADING LLC'}]),
  'corporate_tax#part0': {_file: 'ct24.pdf', _party: 'borrower', tax_period: 'Tax Year End Dec-2024', sales_aed: 1000000, net_profit_aed: 30000, taxable_income_aed: 28000},
  'corporate_tax#part1': {_file: 'ct25.pdf', _party: 'borrower', tax_period: 'Tax Year End Dec-2025', sales_aed: 2000000, net_profit_aed: 40000, taxable_income_aed: 60000},
  'cbrb#part0': {_file: 'CBRB Checklist(2026_10_09_20_16_30).pdf', _party: 'borrower', report_date: '09/10/2026'},
  'cbrb#part1': {_file: 'HDReq_1.pdf', _party: 'shared', report_date: '10/13/2026'},
  'cbrb#part2': {_file: 'CBRB Checks(2026_10_09_20_16_31)(ENC1786961729751.pdf).pdf', _party: 'borrower', subject_name: 'SARA ONE', ofac_status_description: 'Pending', ofac_match_details: 'INTERNAL_LIST: S ONE'},
  'receivables_ageing#part0': {_file: 'age.pdf', ageing: [{bucket: '1 - 30', amount_aed: 10}]},
};
load({borrowerName: 'ALPHA CONTRACTING - L L C', structure: 'joint', coBorrowerNames: 'ALPHA GENERAL TRADING LLC'}, ex);

// A re-load is not a second copy of the case (the past due printed 4 times, then twice).
const past = () => [245, 246, 247].map(r => cell('past_dues!A' + r)).filter(Boolean).length;
assert.strictEqual(past(), 1);
run(`applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
assert.strictEqual(past(), 1);

// Owners: one block per company, no clause parties, no founder the amendment dropped;
// shares from the licence only - the CMR's 70% is not copied in (bank call 23 Nov).
const owners = [77, 78, 79, 80, 81, 82, 83].map(r => cell('ownership!A' + r));
assert.ok(!owners.some(n => /party|founder/i.test(String(n))), JSON.stringify(owners));
const co = owners.findIndex(n => /GENERAL TRADING/i.test(String(n)));
assert.ok(co > 0, JSON.stringify(owners));
assert.strictEqual(cell('ownership!E' + (77 + co + 1)), null);
// Signatory is a dropdown: left for the reviewer in phase 1 (UAT call 10 Nov).
assert.strictEqual(cell('ownership!F78'), null);

// The past-due lines answer Yes / No / NA; the detail is in the table.
assert.strictEqual(cell('pre_screening!C240'), 'Yes');
assert.strictEqual(cell('pre_screening!C241'), null);   // a dropdown: the reviewer's in phase 1
// A helpdesk request's later date is not the checklist's.
assert.ok(/09-Oct-2026$/.test(cell('external_borrowings_heading!D181')), cell('external_borrowings_heading!D181'));
// Group code: this year's report over last year's NA.
assert.strictEqual(cell('group!B73'), 'GRP1');
// Total O/s: the borrower's CMR first; where it prints nothing, the borrower's exposure
// report total (UAT 23 Nov, row 313 - replaces the CMR-only rule of 19 Nov).
assert.strictEqual(cell('facility_snapshot!G29'), 900);
// Corporate Tax: the newest filing; the margin is net profit over sales.
assert.ok(/2025/.test(cell('corporate_tax!A144')));
assert.strictEqual(cell('corporate_tax!B145'), 2000000);
assert.strictEqual(cell('financial_highlights!C88'), 0.03);
assert.strictEqual(cell('financial_highlights!C89'), 0.02);
// An auto loan is not an RBL / RIF takeover.
assert.ok(!cell('conduct_of_loans!A311'));
// An ENC match names the party and the match, and hands it to the BU / RM.
assert.ok(/SARA ONE - Blacklist: no match; Firco: match found, status Pending \(INTERNAL_LIST: S ONE\) - BU \/ RM to investigate/.test(cell('pre_screening!C236')), cell('pre_screening!C236'));
// Additional Information applies only above AED 4 Mn clean (once the UAT switch is off, 24 Nov).
run(`_NTB_OPEN_FOR_UAT = false; flow.edits['facility_snapshot!G25'] = {value: 1500000}; cvInvalidate();`);
assert.ok(run(`_condLock('additional_info_ntb!F280')`));
run(`flow.edits['facility_snapshot!G25'] = {value: 5000000}; cvInvalidate();`);
assert.ok(!run(`_condLock('additional_info_ntb!F280')`));
run(`_NTB_OPEN_FOR_UAT = true; cvInvalidate();`);
console.log('uat_repeatable ok');

// More rows than the template holds: on screen and sent as overflow, not over the next section.
{
  const many = ['ADAM', 'BASIL', 'CAREEM', 'DAWOOD', 'EHSAN', 'FARID', 'GHAZI', 'HAMZA', 'IDRIS', 'JAMAL', 'KHALID', 'LUTFI']
    .map(n => ({name: n + ' WALKER', entity_name: 'BIG CO LLC', shareholding_pct: 100 / 12}));
  load({borrowerName: 'BIG CO LLC'}, {'structure#part0': {customer_name: 'BIG CO LLC', _file: 's.xlsx', _party: 'borrower'},
    'trade_licence#part0': {_file: 'tl.pdf', _fileId: 'tl', _party: 'borrower', partners: many}});
  const out = run(`laWorkbookValues()`);
  assert.ok(!out.values.LA['A85'], 'row 85 belongs to the next section');
  const t = out.overflow.find(x => x.r1 === 84);
  assert.ok(t && t.sheet === 'LA', JSON.stringify(out.overflow));
  assert.strictEqual(Object.keys(t.rows).length, 12 - 8);
  assert.ok(/LUTFI/i.test(t.rows['88'].A), JSON.stringify(t.rows));
  // Fixed ladders stay fixed.
  assert.strictEqual(run(`_secR1(LA_SECTIONS.find(s => s.k === 'group_exposure'))`), 43);
}
console.log('uat_repeatable rows ok');

// Financial Highlights: the ladder is the borrower's; each co-borrower repeats it, then a group total.
{
  load({borrowerName: 'ALPHA CONTRACTING LLC', structure: 'joint', coBorrowerNames: 'ALPHA GENERAL TRADING LLC'}, {
    'structure#part0': {customer_name: 'ALPHA CONTRACTING LLC', _file: 's.xlsx', _party: 'borrower'},
    'corporate_tax#part0': {_file: 'ct25.pdf', _party: 'borrower', tax_period: 'Dec-2025', sales_aed: 2000000, net_profit_aed: 40000},
    'corporate_tax#part1': {_file: 'co25.pdf', _party: 'coborrower', _subject: 'ALPHA GENERAL TRADING LLC', tax_period: 'Dec-2025', sales_aed: 1000000, net_profit_aed: 50000},
  });
  assert.strictEqual(cell('financial_highlights!B89'), 2000);
  const out = run(`laWorkbookValues().overflow.find(t => t.r1 === 91)`);
  assert.strictEqual(out.below, true);
  const rows = Object.keys(out.rows).sort((a, b) => a - b).map(r => out.rows[r]);
  // The blocks follow the ladder (UAT 12 Nov): its three years, its labels, a year the
  // co-borrower has no filing for left empty, and a total that adds the ladder's rows.
  assert.strictEqual(rows[0].A, 'Co-borrower: ALPHA GENERAL TRADING LLC');
  const lad = [87, 88, 89].map(r => cell('financial_highlights!A' + r));
  assert.deepStrictEqual(rows.slice(1, 4).map(r => r.A), lad);
  assert.deepStrictEqual([rows[1].B, rows[2].B], [undefined, undefined]);
  assert.deepStrictEqual([rows[3].B, rows[3].C], [1000, 0.05]);
  // YTD and Projected close every block, for the RM to type (UAT call 24 Nov).
  const proj = cell('financial_highlights!A91');
  assert.deepStrictEqual([rows[4].A, rows[5].A, rows[4].B, rows[5].B], ['YTD', proj, undefined, undefined]);
  assert.strictEqual(rows[6].A, 'Group total (Borrower + Co-borrower)');
  assert.deepStrictEqual(rows.slice(7, 10).map(r => r.A), lad);
  assert.deepStrictEqual([rows[7].B, rows[8].B], [undefined, undefined]);
  assert.deepStrictEqual([rows[9].B, rows[9].C], [3000, 0.03]);
  assert.deepStrictEqual([rows[10].A, rows[11].A], ['YTD', proj]);
  // The CTO Sales Variance takes the group total's last year, not the borrower's row (Rowan,
  // Pradeep, 24 Nov): in the download a formula pointing at that added row.
  const fx = run('laWorkbookValues().formulas');
  assert.strictEqual(fx.LA.I152, '=((B126/6)*12-B{{91:101}})/B{{91:101}}');
  assert.strictEqual(Object.keys(out.rows).sort((a, b) => a - b)[9], '101');
  assert.ok(!rows.some(r => /FYE'20\d\d/.test(r.A || '')), 'a four-digit year label');
  // An added row's number is not the next section's cell: the 12M total still reads its own rows.
  assert.ok(!run(`addrIndex()['B92'] && addrIndex()['B92'].sec.k === 'financial_highlights'`));
  // A single borrower: nothing added.
  load({borrowerName: 'ALPHA CONTRACTING LLC'}, {'structure#part0': {customer_name: 'ALPHA CONTRACTING LLC', _file: 's.xlsx', _party: 'borrower'},
    'corporate_tax#part0': {_file: 'ct25.pdf', _party: 'borrower', tax_period: 'Dec-2025', sales_aed: 2000000, net_profit_aed: 40000}});
  assert.ok(!run(`laWorkbookValues().overflow.find(t => t.r1 === 91)`));
}
console.log('uat_repeatable highlights ok');

// Cheque returns: one account's 0 does not blank another's, one cheque is one row, the SAS list leads.
{
  load({borrowerName: 'ALPHA LLC'}, {'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower'},
    'bank_statement#part0': {_file: 'Report.xlsx', conduct_by_bank: [{bank: 'RAK', inward_returns_count: 0}], inward_return_detail: []},
    'bank_statement#part1': {_file: 'Perfios.xlsx', conduct_by_bank: [{bank: 'RAK', inward_returns_count: 9}],
      inward_return_detail: [{instrument_type: 'Cheque', return_date: '2026-01-31', cheque_number: '001488', amount_aed: 48222}, {instrument_type: 'Cheque', return_date: '2026-05-05', cheque_number: '777', amount_aed: 10}]},
    'bank_statement#part2': {_file: 'SAS- 12 months.xls', conduct_by_bank: [{bank: 'RAK', inward_returns_count: 2}],
      inward_return_detail: [{instrument_type: 'Cheque', return_date: '31/01/26', cheque_number: '001488', amount_aed: 48222}, {instrument_type: 'Cheque', return_date: '24/03/26', cheque_number: '001515', amount_aed: 86625}, {instrument_type: 'Cheque', return_date: '2026-03-24', cheque_number: '1515', amount_aed: 86625}]},
  });
  // Type of return is a dropdown: the reviewer's in phase 1 (UAT call 10 Nov); the row still holds the cheque.
  assert.strictEqual(cell('inward_return_detail!A132'), null);
  assert.strictEqual(cell('inward_return_detail!C132'), '001488');
  assert.strictEqual(cell('inward_return_detail!C133'), '001515');
  assert.ok(!cell('inward_return_detail!C134'));
  run(`state.extractions.bank_statement.inward_return_detail = []; cvInvalidate();`);
  assert.strictEqual(cell('inward_return_detail!A132'), null);   // NIL is a pick for the reviewer; the note keeps it
}
// The SAS counts none: raw statement lines stay out of the table, and the NIL's note names them.
{
  const pack = sas => ({'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower'},
    'bank_statement#part0': {_file: 'pivot aed.xlsx', conduct_by_bank: [{bank_name: 'RAKBANK', inward_returns_count: 3}],
      inward_return_detail: [{instrument_type: 'CHEQUE', return_date: '2026-05-13', cheque_number: '000131', amount_aed: 4700}]},
    'bank_statement#part1': {_file: 'Standard Account Statement - 12M.xls', months_covered: 12,
      conduct_by_bank: [{bank_name: 'RAK AED', months_covered: 12, inward_returns_count: sas}], inward_return_detail: []}});
  load({borrowerName: 'ALPHA LLC'}, pack(0));
  assert.strictEqual(cell('inward_return_detail!A132'), null);   // NIL is a pick for the reviewer; the note keeps it
  assert.ok(!cell('inward_return_detail!D132'));
  const note = run(`cellValue(LA_SECTIONS.find(s => s.k === 'inward_return_detail'), {it: LA_SECTIONS.find(s => s.k === 'inward_return_detail').it.find(i => i.a === 'A'), addr: 'A132', row: 132}).note`);
  assert.ok(/000131/.test(note), note);
  load({borrowerName: 'ALPHA LLC'}, pack(2));                    // the SAS counts some: the rows stay
  assert.strictEqual(cell('inward_return_detail!C132'), '000131');
}
// A group code equal to the CIF is no group, however the zeros print.
assert.strictEqual(run(`(() => { state.cif = '0950446'; return _xf('950446', 'group_or_na', null, {}); })()`), 'NA');
// Unless the exposure report names a group other than the customer; a name that is only the CIF is no name.
{
  load({borrowerName: 'STACK LINE LLC'}, {'bank_exposure#part0': {_file: 'CRM GROUP.pdf', group_name: 'FONTS GENERAL TRADING', group_code: '950446'}}, {});
  assert.strictEqual(run(`(() => { state.cif = '0950446'; cvInvalidate(); return _xf('950446', 'group_or_na', null, state.extractions); })()`), '950446');
  load({borrowerName: 'STACK LINE LLC'}, {'bank_exposure#part0': {_file: 'CRM.pdf', group_name: '950446', group_code: '950446'}}, {});
  assert.strictEqual(run(`(() => { state.cif = '0950446'; cvInvalidate(); return _xf('950446', 'group_or_na', null, state.extractions); })()`), 'NA');
}
// A misread name and the bureau's short form still reach their party's row.
assert.ok(run(`_coNameNear('Brightway Middle Easr General Trading', 'Brightway Middle East General Trading LLC')`));
assert.ok(run(`_coNameNear('Said Al Sabir Gen. Trdg. Co. Llc', 'Said Al Sabir GENERAL Trading CO LLC')`));
assert.ok(!run(`_coNameNear('Winter Crescent Trading LLC', 'Winter Crescent Foodstuff Trading LLC')`));
assert.ok(!run(`_coNameNear('Noor Gold Trading', 'Noor Gulf Trading')`));
{
  load({borrowerName: 'Brightway Middle East General Trading LLC'}, {'structure#part0': {customer_name: 'Brightway Middle East General Trading LLC', _file: 's.xlsx', _party: 'borrower'},
    'cbrb#part0': {_file: 'SS.docx', entities: [{name: 'Brightway Middle Easr General Trading', relationship: 'borrower', funded_limit_aed: 6870000, funded_outstanding_aed: 5705000}]},
    'cbrb#part1': {_file: 'c1.docx', entities: [{name: 'Brightway Middle East General Trading LLC', relationship: 'borrower', funded_limit_aed: 0, funded_outstanding_aed: 0}]},
    'cbrb#part2': {_file: 'c2.docx', entities: [{name: 'Brightway Middle East General Trading LLC', relationship: 'borrower', funded_limit_aed: null}]}});
  assert.strictEqual(String(cell('external_borrowings!D183')), '6870');
  assert.ok(!/Brightway/i.test(String(cell('external_borrowings!A184') || '')));
}
// Regular? is Yes on a report showing nothing adverse, and left to the RM on one showing past dues.
{
  ctx.__x = {cmr: {_party: 'borrower', current_position: 'REGULAR', past_due_instances: []}};
  const flag = rel => JSON.parse(run(`(() => { state.rawExtractions = __x; return JSON.stringify(_regularFlag(${rel})); })()`));
  assert.strictEqual(flag(false).v, 'Yes');
  assert.strictEqual(flag(true), null);                          // no report read for a related party
  ctx.__x = {'cmr#part0': {_party: 'borrower', past_due_instances: [{amount_aed: 100}]}};
  assert.strictEqual(flag(false).v, null);
  ctx.__x = {'cmr#part0': {_party: 'borrower', past_dues: 'No past dues rows printed', loans: [{remarks: 'Past Dues: 0.00; Next Due 23-08-2026'}]}};
  assert.strictEqual(flag(false).v, 'Yes');
  ctx.__x = {'cmr#part0': {_party: 'guarantor', loans: [{remarks: 'IRREGULAR'}]}, 'cmr#part1': {_party: 'borrower'}};
  assert.strictEqual(flag(true).v, null);
  assert.strictEqual(flag(false).v, 'Yes');
}
// A clause misread as a loan goes; an unsized loan alone at its bank stays; "0 of 12" counts the months since.
{
  const fol = rows => ({'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower'}, 'other_bank_fol#part0': {_file: 'CBD.pdf', term_loans: rows}});
  load({borrowerName: 'ALPHA LLC'}, fol([{bank_name: 'CBD', loan_type: 'Term Loan Facility', sanctioned_amount_aed: 400000}, {bank_name: 'CBD', loan_type: 'Term Loan', emi_aed: 133612}]));
  assert.strictEqual(String(cell('other_bank_term_loans!D212')), '400');
  assert.strictEqual(String(cell('other_bank_term_loans!I212')), '400');
  assert.ok(!cell('other_bank_term_loans!C213'));
  load({borrowerName: 'ALPHA LLC'}, fol([{bank_name: 'NBF', loan_type: 'Term Loan', emi_aed: 5000}]));
  assert.strictEqual(cell('other_bank_term_loans!C212'), 'Term Loan');
  ctx.__e2 = {conduct_by_bank: [{_file: 'SAS 12M.xls', period_to: '2026-07-31'}]};
  assert.strictEqual(run(`_emisServed('0 of 12', 'May 2026', {bank_statement: __e2})`), '3 of 12');
  assert.strictEqual(run(`_emisServed('5 of 12', 'May 2026', {bank_statement: __e2})`), null);
}
// A receipt with no quarter dates the return with exactly its tax; "Past Dues: 0.00" is a nil.
{
  load({borrowerName: 'ALPHA LLC'}, {'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower'},
    'vat_returns#part0': {_file: 'r.pdf', _party: 'borrower', quarters: [{period: '01/04/2026 - 30/06/2026', sales_aed: 500, payable_tax_aed: 60320.68}, {period: '01/01/2026 - 31/03/2026', sales_aed: 400, payable_tax_aed: 146145.04}]},
    'vat_returns#part1': {_file: 'p.pdf', _party: 'borrower', quarters: [{payable_tax_aed: 60320.68, paid_on: '27/07/2026'}]}});
  const rows = JSON.parse(run(`JSON.stringify(_tabRows(LA_TABLE_MAP.vat, state.extractions))`));
  assert.strictEqual(rows.find(r => r.payable_tax_aed === 60320.68 && r.period).paid_on, '27/07/2026');
  assert.ok(!rows.find(r => r.payable_tax_aed === 146145.04).paid_on);
  assert.strictEqual(rows.filter(r => !r.period).length, 0, 'the receipt is not a VAT row of its own');
  ctx.__x = {'cmr#part0': {cif: '9007889', dpd: 0, _file: 'c.pdf', loans: [{product: 'TERM', remarks: 'Past Dues: 0.00; Next Due', outstanding_aed: 900}]}};
  assert.ok(run(`(() => { state.rawExtractions = __x; return !!_cmrPastDueNil(); })()`));
}
// No co-borrower declared: a licence under another name is not a second party, and its row has no rating.
{
  load({borrowerName: 'STACK LINE LLC', structure: 'borrower'}, {'structure#part0': {customer_name: 'STACK LINE LLC', _file: 's.xlsx', _party: 'borrower'},
    'trade_licence#part0': {_file: 'tl.pdf', _party: 'borrower', _subject: 'STACK LINE LLC', entities: [{name: 'STACK LINE LLC'}]},
    'trade_licence#part1': {_file: 'moa.pdf', _party: 'borrower', _subject: 'FONTS TRADING LLC', entities: [{name: 'FONTS TRADING LLC'}]},
    'rating#part0': {_file: 'mra.pdf', _party: 'borrower', current_rating: '6'}});
  assert.strictEqual(cell('profile!A59'), 'STACK LINE LLC');
  assert.ok(!cell('profile!A60'));
  assert.ok(!cell('profile!J60'));
  assert.strictEqual(String(cell('profile!J59')), '6');
}
// A schedule split across reads joins only if the figures add up to the printed total.
{
  const pack = note => ({'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower'},
    'receivables_ageing#part0': {_file: 'a.xls', layout: 'columns', as_at_date: '2026-10-09', buckets: [{label: '< 30 days', amount_aed: null}, {label: '30 to 60 days', amount_aed: null}]},
    'receivables_ageing#part1': {_file: 'a.xls', layout: 'invoice_list', buckets: [], total_aed: 300.5, amount_note: note}});
  load({borrowerName: 'ALPHA LLC'}, pack('The total row shows (100.25 / 200.25) summing to 300.5'));
  assert.strictEqual(run(`_receivablesBands(state.extractions) && _receivablesBands(state.extractions).rows ? _receivablesBands(state.extractions).rows[1].amt : (cvInvalidate(), JSON.stringify(_receivablesBands(state.extractions)))`), 200.25);
  load({borrowerName: 'ALPHA LLC'}, pack('The total row shows (100.25 / 999.25)'));
  assert.strictEqual(run(`_receivablesBands(state.extractions)`), null);
}
// Last year's LA stands whichever structure sheet was read first.
{
  const pack = order => Object.assign({}, ...order.map((f, i) => ({['structure#part' + i]: {customer_name: 'ALPHA LLC', _file: f[0], _party: 'borrower', structure_date: f[1]}})),
    {'la_prior#part0': {_file: 'LAF.xlsm', la_reference_no: 'ER/SME/2025/712', current_expiry_date: '2026-12-31'}});
  for(const order of [[['old.xlsx', '30-Dec-2025'], ['new.xlsx', '21-Jan-2026']], [['new.xlsx', '21-Jan-2026'], ['old.xlsx', '30-Dec-2025']]]){
    load({borrowerName: 'ALPHA LLC'}, pack(order));
    assert.strictEqual(cell('header!F5'), 'ER/SME/2025/712');
  }
}
// This cycle's working LA is no prior LA, but its PY reference and keyman are kept.
{
  load({borrowerName: 'ALPHA LLC'}, {'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower', structure_date: '2026-07-16'},
    'la_prior#part0': {_file: 'LA.xlsx', la_reference_no: 'PM/JULY/2026/0928', current_expiry_date: '31-Jul-27', approved_clean_exposure_aed: 999},
    'la_prior#part1': {_file: 'LA.xlsx', la_reference_no: 'PM/JUL/2025/598', keyman: [{cif: '8706411', name: 'GOBGAAW', nationality: 'Pakistan', dob: '30-Mar-79'}]}});
  assert.strictEqual(cell('header!F5'), 'PM/JUL/2025/598');
  assert.strictEqual(String(cell('keyman!A346')), '8706411');
  assert.strictEqual(cell('keyman!C346'), 'GOBGAAW');
  assert.ok(!cell('keyman!A347'));
  assert.ok(!cell('facility_snapshot!C25'));                     // its figures still are not last year's
}
// The visa sponsor reaches a two-word licence name, but not past the person's own visa.
{
  const owners = (who, ids) => ({'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower'},
    'trade_licence#part0': {_file: 'tl.pdf', _subject: 'ALPHA LLC', _party: 'borrower', entities: [{name: 'ALPHA LLC'}], partners: [{name: who, share_pct: 100}]},
    'id#part0': {_file: 'ids.pdf', _party: 'guarantor', individuals: ids}});
  load({borrowerName: 'ALPHA LLC'}, owners('Laajimb Jenbusoloddof', [{name: 'Laajimb Jenbusoloddof'}, {name: 'Laajimb Jenbusoloddof Vbuloggofi Pofojjuf Holosohoh', visa_sponsor: 'Coco Craft'}]));
  assert.strictEqual(cell('ownership!J77'), 'Coco Craft');
  load({borrowerName: 'ALPHA LLC'}, owners('Ogtufu Mehufdegol Oybupofojjuf', [{name: 'OGTUFU MEHUFDEGOL', visa_sponsor: 'MEHUFDEGOL DEHCOH'}, {name: 'OGTUFU MEHUFDEGOL OYBUPOFOJJUF HOLOSOHOH', visa_sponsor: 'Self Sponsor'}]));
  assert.strictEqual(cell('ownership!J77'), 'Self Sponsor');
  load({borrowerName: 'ALPHA LLC'}, owners('Mohammed Ibrahim', [{name: 'Mohammed Ibrahim Khan', visa_sponsor: 'Someone Else'}]));
  assert.ok(!cell('ownership!J77'));
}
// The 6-month row takes the returns the 12-month SAS dates inside its window, where the rest of it prints none.
{
  load({borrowerName: 'ALPHA LLC'}, {'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower'},
    'bank_statement#part0': {_file: 'SAS 12M.xls',
      conduct_by_bank: [{bank_name: 'RAK', months_covered: 12, credit_turnover_aed: 900, average_balance_aed: 90, inward_returns_count: 2, period_from: '2025-08-01', period_to: '2026-07-31'},
                        {bank_name: 'RAK', months_covered: 6, credit_turnover_aed: 400, average_balance_aed: 40, _mom_basis: 'x', period_from: '2026-02-01', period_to: '2026-07-31'}],
      inward_return_detail: [{instrument_type: 'Cheque', return_date: '22/04/26', cheque_number: '1', amount_aed: 255750},
                             {instrument_type: 'Cheque', return_date: '13/01/26', cheque_number: '2', amount_aed: 55168}]}});
  const s6 = 'banking_conduct_6m', r = [0, 1, 2, 3].map(i => run(`LA_SECTIONS.find(s => s.k === '${s6}').r0`) + i).find(i => cell(s6 + '!A' + i) === 'RAK');
  assert.strictEqual(String(cell(s6 + '!D' + r)), '1');
  assert.strictEqual(String(cell(s6 + '!E' + r)), '256');
}
console.log('uat_repeatable returns ok');

// UAT 2-4 Nov: a licence with no shares, one group word, two SAS files, a chunked VAT return, screening ticks.
{
  load({borrowerName: 'NOVA LLC', structure: 'joint', coBorrowerNames: 'NOVA UNITED FZCO'}, {
    'structure#part0': {customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower'},
    'cmr#part0': {_file: 'c.pdf', _party: 'borrower', customer_name: 'NOVA LLC', shareholders: [{name: 'GIBEF PATEL', share_pct: 60, auth_signatory: true}, {name: 'CUSO PATEL', share_pct: 40, auth_signatory: true}]},
    'trade_licence#part0': {_file: 'tl.pdf', _fileId: 'a', _party: 'borrower', partners: [{name: 'Gibef Patel', entity_name: 'Nova LLC'}]},
    'trade_licence#part1': {_file: 'tl2.pdf', _fileId: 'b', _party: 'coborrower', partners: [{name: 'GIBEF PATEL', entity_name: 'NOVA UNITED FZCO', shareholding_pct: 100}]},
    'bank_statement#part0': {_file: 'SAS 12M NOVA.xls', _party: 'borrower', _subject: 'NOVA LLC', _pages: 'sheet Summary', conduct_by_bank: [{bank_name: 'RAK AED', months_covered: 12, credit_turnover_aed: 14000000, average_balance_aed: 100000}]},
    'bank_statement#part1': {_file: 'SAS 12M NOVA UNITED.xls', _party: 'coborrower', _subject: 'NOVA UNITED FZCO', _pages: 'sheet Summary', conduct_by_bank: [{bank_name: 'RAK AED', months_covered: 12, credit_turnover_aed: 500000, average_balance_aed: 4000}]},
    'vat_returns#part0': {_file: 'v.pdf', _party: 'borrower', quarters: [{period: '01/01/2026 - 31/03/2026', sales_aed: 0, payable_tax_aed: 50}]},
    'vat_returns#part1': {_file: 'v.pdf', _party: 'borrower', quarters: [{period: '01/01/2026 - 31/03/2026', sales_aed: 900}]},
    'screening#part0': {_file: 's.docx', _party: 'shared', parties: [{name: 'NOVA LLC', blacklist: 'YES', finacle_crm: 'YES', rls_collection: 'NA'}]},
  });
  const own = [77, 78, 79, 80, 81].map(r => cell('ownership!A' + r));
  assert.ok(/NOVA LLC/i.test(own[0]), JSON.stringify(own));
  // Ownership from the trade licence only (bank call 23 Nov): the CMR's other holder is not added.
  assert.ok(!own.some(n => /CUSO/i.test(String(n))), JSON.stringify(own));
  assert.strictEqual(own[2], 'NOVA UNITED FZCO', JSON.stringify(own));
  const conduct = [97, 98, 99, 100].map(r => [cell('banking_conduct_12m!A' + r), cell('banking_conduct_12m!B' + r)]);
  assert.deepStrictEqual(conduct.map(x => x[1]).filter(Boolean), [14000, 500], JSON.stringify(conduct));
  assert.strictEqual(cell('vat!F149') || cell('vat!F146'), 900);
  assert.strictEqual(run(`_tickRemarks('NOVA; Blacklist: YES; Finacle: YES; RLS: NA')`), 'NOVA; Checks run: Blacklist, Finacle; no finding stated on the checklist');
  assert.strictEqual(run(`_tickRemarks('NOVA; Blacklist: Y - name match; Finacle: YES')`), 'NOVA; Blacklist: Y - name match; Finacle: YES');
}
console.log('uat_repeatable batch ok');

// CBRB as per PY LA: one party's own line, under its other printing too, and no group-word matches.
assert.ok(run(`_samePerson('Almadar Rest Equip & Supplies Tr', 'AlMakaan Rest. Equip. Supplies Tr LLC SP (AR)')`));
assert.ok(!run(`_samePerson('CORVIX UNITED FZCO', 'Corvix LLC')`));
assert.ok(!run(`_samePerson('ALMADAR GENERAL TRADING LLC', 'AlMakaan Trading DMCC')`));
load({borrowerName: 'NOVA LLC'}, {'structure#part0': {customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower'},
  'la_prior#part0': {_file: 'LA.xlsx', _pages: 'sheet LA', expat_risk: 'No', overseas_risk: 'Yes', name_lending: 'No'}});
// Expat / Overseas / Name Lending are dropdowns: the reviewer's in phase 1 (UAT call 10 Nov).
assert.strictEqual(cell('header!B21'), null);
assert.strictEqual(cell('header!E21'), null);
assert.strictEqual(cell('header!H21'), null);
console.log('uat_repeatable party names ok');

// Names read back on themselves, the KYC summary's one line per person, the 6-month PY row, fee rows.
assert.strictEqual(run(`_cleanPersonName('Gobgaaw Abdul Bodiig Gigah Abdul Bodiig Gigah')`), 'Gobgaaw Abdul Bodiig Gigah');
assert.strictEqual(run(`_cleanPersonName('Mohammed Ahmed Mohammed Ali')`), 'Mohammed Ahmed Mohammed Ali');
{
  const ppl = run(`JSON.stringify(_kycPeople([{name: 'PUTUHWOM PUCOSOH', role: 'PARTNER', id_number: '784'}, {name: 'Putuhwom Pucosoh', role: 'Partner', nationality: 'India'}, {name: 'Laajimb Jenbusoloddof', role: 'Partner|Manager'}, {name: 'LAAJIMB JENBUSOLODDOF VBULOGGOFI', nationality: 'India'}]))`);
  const p = JSON.parse(ppl);
  assert.strictEqual(p.length, 2, ppl);
  assert.strictEqual(p[0].nationality, 'India');
  assert.strictEqual(p[0].id_number, '784');
  load({borrowerName: 'NOVA LLC'}, {'structure#part0': {customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower',
      facilities: [{limit_no: '1', name: 'Short Term Loan', proposed_limit_aed: 1000000}, {limit_no: '2', name: 'Term Financing (One-off)', purpose: 'For Construction of Warehouses cum offices', proposed_limit_aed: 500000}]},
    'la_prior#part0': {_file: 'LA.xlsx', _pages: 'sheet LA', conduct_6m_cto_aed: 2500000, conduct_6m_avg_balance_aed: 40000}});
  const t = run(`laWorkbookValues().overflow.find(t => t.r1 === 126)`);
  assert.deepStrictEqual(JSON.parse(JSON.stringify(t.rows['127'])), {A: 'PY figures', B: 2500, C: 40});
  assert.strictEqual(t.below, true);
  assert.strictEqual(cell('crops!D337'), 1000000);
  assert.strictEqual(cell('crops!D338'), 500000);
}
console.log('uat_repeatable leftovers ok');

// Summaries: one RB5 line per party with what each read stated; each tax filing with its own figures.
{
  load({borrowerName: 'NOVA LLC'}, {'structure#part0': {customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower'},
    'screening#part0': {_file: 'a.docx', parties: [{name: 'SARA AHMED ONE', party_type: 'individual'}, {name: 'NOVA LLC', blacklist: 'YES'}]},
    'screening#part1': {_file: 'b.docx', parties: [{name: 'Sara Ahmed One', blacklist: 'N'}, {name: 'NOVA L.L.C', blacklist: 'No Data Found'}]},
    'cbrb#part0': {_file: 'CBRB Checks(2026_10_09_20_16_31)(ENC1786961729751.pdf).pdf', subject_name: 'SARA AHMED ONE', ofac_status_description: 'Pending'},
    'corporate_tax#part0': {_file: 'reg.pdf', _party: 'borrower', tax_period: 'January - December 2024'},
    'corporate_tax#part1': {_file: 'ct24.pdf', _party: 'borrower', tax_period: 'Dec-2024', sales_aed: 100, net_profit_aed: 5},
    'corporate_tax#part2': {_file: 'ct25.pdf', _party: 'borrower', tax_period: 'Dec-2025', sales_aed: 200, net_profit_aed: 8},
    'bank_statement#part0': {_file: 'SAS 12.xls', _party: 'borrower', _pages: 'sheet Summary', conduct_by_bank: [{bank_name: 'RAK', months_covered: 12, credit_turnover_aed: 1000, average_balance_aed: 10, outward_returns_amount_aed: 5000}]},
  });
  const p = JSON.parse(run(`JSON.stringify(_rb5Parties(state.extractions.screening.parties))`));
  assert.strictEqual(p.length, 2, JSON.stringify(p));
  assert.strictEqual(p.find(x => /sara/i.test(x.name)).firco, 'Pending');
  assert.strictEqual(p.find(x => /sara/i.test(x.name)).blacklist, 'N');
  const f = JSON.parse(run(`JSON.stringify(_ctFilings().map(x => [x.yr, x.sales_aed]))`));
  assert.deepStrictEqual(f, [[2025, 200], [2024, 100]]);
  const html = run(`_dsVatCtHtml(state.extractions)`);
  assert.ok(html.indexOf('January - December 2024') < 0 && html.indexOf('Dec-2025') > 0);
  assert.strictEqual(cell('banking_conduct_12m!H97'), null);
}
console.log('uat_repeatable summaries ok');

// Approved exposure: a flat renewal keeps the prior LA's approval; only this cycle's own LA gives way to its snapshot.
{
  const lp = (appr, snap) => ({_file: 'LA.xlsx', _pages: 'sheet LA', approved_security_aed: appr[0], approved_clean_exposure_aed: appr[1],
    snapshot_approved_security_aed: snap[0], snapshot_approved_clean_exposure_aed: snap[1]});
  const st = (ex, prop) => ({customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower', facilities: [{limit_no: '1', name: 'Short Term Loan', existing_limit_aed: ex, proposed_limit_aed: prop}],
    security_items: [{security_type: 'Cash Margin', value_aed: 500000, fsv_aed: 500000}]});
  load({borrowerName: 'NOVA LLC'}, {'structure#part0': st(2000000, 2000000), 'la_prior#part0': lp([500000, 1500000], [500000, 1000000])});
  run(`flow.edits['facility_snapshot!G25'] = {value: 1500000}; cvInvalidate();`);
  assert.strictEqual(cell('facility_snapshot!C25'), 1500000);
  load({borrowerName: 'NOVA LLC'}, {'structure#part0': st(2917376, 4065914), 'la_prior#part0': lp([760000, 3305914], [455000, 2462376])});
  run(`flow.edits['facility_snapshot!G25'] = {value: 3305914}; cvInvalidate();`);
  assert.strictEqual(cell('facility_snapshot!C25'), 2462376);
  assert.strictEqual(cell('facility_snapshot!B25'), 455000);
}
console.log('uat_repeatable approved ok');

// Prior LA parts that disagree on approved exposure: the one adding up to the existing limits.
{
  load({borrowerName: 'NOVA LLC'}, {'structure#part0': {customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower', facilities: [{limit_no: '1', name: 'Short Term Loan', existing_limit_aed: 1000000, proposed_limit_aed: 2000000}, {limit_no: '2', name: 'Letter of Guarantee', existing_limit_aed: 1000000, proposed_limit_aed: 0}]},
    'la_prior#part0': {_file: 'LA.xlsx', _pages: 'sheet LAF', approved_security_aed: 500000, approved_clean_exposure_aed: 1000000},
    'la_prior#part7': {_file: 'LA.xlsx', _pages: 'sheet Note', approved_security_aed: 500000, approved_clean_exposure_aed: 1500000}});
  assert.strictEqual(cell('facility_snapshot!C25'), 1500000);
  assert.strictEqual(cell('facility_snapshot!B25'), 500000);
}
console.log('uat_repeatable prior parts ok');

// A real run's FCU indicators reach A128 under its label; a status of No Records Found leaves the ENC lines to speak.
load({borrowerName: 'NOVA LLC'}, {'structure#part0': {customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower'},
  'bank_statement#part0': {_file: 'PERFIOS.xlsx', fcu_indicators: 'Interest Credit Transactions - Y, count 12'},
  'screening#part0': {_file: 's.docx', rb5_checks_status: 'No Records Found', parties: []},
  'cbrb#part0': {_file: 'CBRB Checks(2026_10_09_20_16_31)(ENC1786961729751.pdf).pdf', subject_name: 'SARA ONE', ofac_status_description: 'Pending', ofac_match_details: 'OFAC: S ONE'}});
// A128 is filled (UAT 19 Nov, Pradeep: 'Perfios Related FCU Indicators is not commented'): the label, then what Perfios raised.
assert.ok(/^Comment - Perfios related_FCU Indicators: .*Interest Credit Transactions - Y, count 12/.test(String(cell('banking_conduct_comments!A128'))), String(cell('banking_conduct_comments!A128')));
assert.ok(/SARA ONE - Blacklist: no match; Firco: match found, status Pending \(OFAC: S ONE/.test(cell('pre_screening!C236')), cell('pre_screening!C236'));
console.log('uat_repeatable real run ok');

// A covenant row holding only a line number is not a covenant.
assert.strictEqual(run(`_pyCovenantRows([{covenant: 1}, {covenant: '2.'}, {covenant: 'To route 35% of turnover'}]).length`), 1);
console.log('uat_repeatable covenants ok');

// FCU indicators answered as a table per account still read as a line, never [object Object].
assert.strictEqual(run(`_fcuText({account_1: {'Interest Credit': {identified: 'Y', count: 12}, 'Cash': {identified: 'N'}}})`),
  'account 1: Interest Credit: identified Y, count 12; Cash: identified N');
assert.strictEqual(run(`_fcuText(' Interest Credit - Y ')`), 'Interest Credit - Y');
assert.strictEqual(run(`_fcuText(['A - Y', {b: 'N'}])`), 'A - Y; b N');
assert.strictEqual(run(`_fcuText(null)`), '');
console.log('uat_repeatable fcu ok');

// One company however each document spells it; two companies stay two.
for(const s of ['ALPHA CONTRACTING L. L. C', 'ALPHA CONTRACTING L.L.C.', 'ALPHA CONTRACTING - L L C', 'ALPHA CONTRACTING LLC'])
  assert.strictEqual(run(`_nameKey(${JSON.stringify(s)})`), 'alphacontracting', s);
{
  const lic = (name, part, party, subject) => ({_file: part + '.pdf', _party: party, _subject: subject, entities: [{name, legal_form: 'Limited Liability Company'}]});
  load({borrowerName: 'ALPHA CONTRACTING - L L C', structure: 'joint', coBorrowerNames: 'ALPHA GENERAL TRADING LLC'}, {
    'trade_licence#part0': lic('ALPHA CONTRACTING - L L C', 'tl', 'borrower', 'ALPHA CONTRACTING - L L C'),
    'trade_licence#part1': lic('ALPHA CONTRACTINGG L L C', 'moa', 'borrower', 'ALPHA CONTRACTING - L L C'),
    'trade_licence#part2': lic('ALPHA GENERAL TRADING LLC', 'tl2', 'coborrower', 'ALPHA GENERAL TRADING LLC')});
  assert.ok(/ALPHA CONTRACTING/.test(cell('profile!A59')), cell('profile!A59'));
  assert.ok(/ALPHA GENERAL TRADING/.test(cell('profile!A60')), cell('profile!A60'));
  assert.ok(!cell('profile!A61'), cell('profile!A61'));
}
console.log('uat_repeatable one party ok');

// Total O/s: the borrower's CMR Limit Details 'limit Utilization' only (UAT 19 Nov).
// An exposure report's printed total or its lines never fill it.
{
  const cer = {cif: '1234567', customer_name: 'NOVA LLC', _file: 'c.pdf', _party: 'borrower', total_outstanding_aed: 500000,
    accounts: [{account_type: 'TRADEFINANCE', facility_type: 'SHORT TERM LOAN AGAINST INVOICE', outstanding_aed: -331929.77}]};
  const cmr = (cif, party, P, U, date) => ({cif, customer_name: 'X', _file: 'BBG CMR ' + cif + '.pdf', _party: party,
    parent_limit_aed: P, limit_utilization_aed: U, report_date: date});
  const it = {borrowerName: 'NOVA LLC'}, st = {'structure#part0': {customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower'}};
  const g29 = bank => { load(it, {...st, ...bank}); run(`state.cif = '1234567'; if(typeof cvInvalidate === 'function') cvInvalidate();`); return cell('facility_snapshot!G29'); };
  assert.strictEqual(g29({'bank_exposure#part0': cer}), null);
  assert.strictEqual(g29({'bank_exposure#part0': cer, 'cmr#part0': cmr('1234567', 'borrower', '1150000.0', '703344.45', '04/06/2026')}), 703344.45);
  // A co-borrower's CMR is not the borrower's.
  assert.strictEqual(g29({'cmr#part0': cmr('7654321', 'coborrower', '900000', '400000', '04/06/2026'),
                          'cmr#part1': cmr('1234567', 'borrower', '1150000', '700000', '04/06/2026')}), 700000);
  assert.strictEqual(g29({'bank_exposure#part0': cer, 'cmr#part0': cmr('7654321', 'coborrower', '900000', '400000', '04/06/2026')}), null);
  // Two of the borrower's: the latest report.
  assert.strictEqual(g29({'cmr#part0': cmr('1234567', 'borrower', '8210587.6', '8869236.53', '11/10/2026'),
                          'cmr#part1': cmr('1234567', 'borrower', '8210587.6', '8107367.1', '11/04/2026')}), 8869236.53);
  // Limit Details printing 0.00 throughout: the borrower's exposure report total stands in
  // (UAT 23 Nov, row 313, Arrow); without one, blank, not 0.
  assert.strictEqual(g29({'bank_exposure#part0': cer, 'cmr#part0': cmr('1234567', 'borrower', '0.0', '0.0', '04/06/2026')}), 500000);
  assert.strictEqual(g29({'cmr#part0': cmr('1234567', 'borrower', '0.0', '0.0', '04/06/2026')}), null);
}
console.log('uat_repeatable total os ok');

// A return the CMR calls a direct debit is one, whatever the summary sheet lists it as.
{
  const bs = rows => ({_file: 'analysis.xlsx', inward_return_detail: rows});
  load({borrowerName: 'NOVA LLC'}, {'structure#part0': {customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower'},
    'bank_statement#part0': bs([{instrument_type: 'Cheque', return_date: '2025-12-05', amount_aed: 2300},
                                {instrument_type: 'Cheque', return_date: '2026-08-01', amount_aed: 33600},
                                {instrument_type: 'Cheque', return_date: '2026-03-01', amount_aed: 900, cheque_number: '000123'}]),
    'bank_exposure#part0': {_file: 'CMR.pdf', direct_debit_returns: [{instrument_type: 'Direct Debit Return', amount_aed: 2300},
                                                                     {instrument_type: 'Direct Debit Return', amount_aed: 900}]}});
  const rows = {};
  // Type of return is a dropdown left to the reviewer (phase 1); what CLIP reads for it still sorts DD from cheque.
  const typ = r => run(`(() => { const s = LA_SECTIONS.find(x => x.k === 'inward_return_detail'); return _machineValue(s, {it: s.it.find(i => i.a === 'A'), addr: 'A${r}', row: ${r}}).v; })()`);
  for(const r of [132, 133, 134]) rows[cell('inward_return_detail!D' + r)] = typ(r);
  assert.strictEqual(rows[2300], 'Direct Debit Return');
  assert.strictEqual(rows[33600], 'Cheque');
  assert.strictEqual(rows[900], 'Cheque');
}
console.log('uat_repeatable direct debit ok');

// Existing Covenants come from last year's LA (UAT 19 Nov, Pradeep, LA-9502116, reversing the
// 17 Nov structure-sheet rule): its PROPOSED LIMIT special covenants, each marked. This year's
// structure sheet does not fill them; no prior LA, no rows.
{
  const py = {'la_prior#part0': {_file: 'LA.xlsx', _pages: 'sheet Structure and security', covenants: [
    {covenant: 'No drawdowns for related parties.', internal_or_external: 'Internal', section: 'Special Covenants / Conditions [Internal] - PROPOSED LIMIT'},
    {covenant: 'To route minimum 50% of annual credit turnover.', internal_or_external: 'External', section: 'Special Covenants / Conditions [External] - PROPOSED LIMIT'},
    {covenant: 'An older condition.', internal_or_external: 'Internal', section: 'Existing Covenants / Conditions'}]}};
  const sheet = (file, covenants) => ({_file: file, _fileId: file, _party: 'borrower', _pages: 'sheet Structure', covenants});
  const rows = () => [255, 256, 257, 258].map(r => [cell('existing_covenants!A' + r), cell('existing_covenants!H' + r)]).filter(x => x[0]);
  const cy = {'structure#part0': sheet('Structure_Sheet(2026_11_18_10_39_19)(S.xlsx)', [{covenant: 'This year routing 70%.', internal_or_external: 'External'}])};
  load({borrowerName: 'NOVA LLC'}, {...py, ...cy});
  assert.deepStrictEqual(rows(), [['No drawdowns for related parties.', 'Internal'], ['To route minimum 50% of annual credit turnover.', 'External']]);
  // This year's sheet alone: blank.
  load({borrowerName: 'NOVA LLC'}, cy);
  assert.deepStrictEqual(rows(), []);
}
console.log('uat_repeatable routing covenant ok');

// Details on Group Exposure leaves closed cards out and keeps the rest.
{
  load({borrowerName: 'NOVA LLC'}, {'structure#part0': {customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower'},
    'bank_exposure#part0': {_file: 'c.pdf', customer_name: 'SARA ONE', accounts: [
      {account_number: '5001', account_type: 'Credit Card', status: 'CLSB'}, {account_number: '5002', account_type: 'Credit Card', status: 'CLSC'},
      {account_number: '5003', account_type: 'Credit Card', status: 'NORM'}, {account_number: '5004', account_type: 'Credit Card', status: 'PICK'},
      {account_number: '5005', account_type: 'Credit Card'}],
      loans: [{agreement_number: '777', product: 'AUTO CREDIT APPROVED', status: 'CLSB'}]}});
  // C45 is filled from 23 Nov (bank call): the open and unknown-status cards count, closed ones do not.
  const c45 = String(cell('exposure_summary!C45') || '');
  assert.ok(/SARA ONE - Credit card limits?/.test(c45) || c45 === '', c45);
  for(const no of ['5001', '5002']) assert.ok(!c45.includes(no), no);   // closed cards never named
}
console.log('uat_repeatable closed cards ok');

// Group Exposure on screen adds up as the file does: blank inputs count as 0.
{
  const cer = {_file: 'c.pdf', _party: 'borrower', customer_name: 'NOVA LLC', cif: '9007889',
    loans: [{agreement_number: '1', product: 'ASSET BACKED FINANCE', amount_aed: 200000, outstanding_aed: 100000, tenor_months: 36}]};
  load({borrowerName: 'NOVA LLC'}, {'structure#part0': {customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower'}, 'bank_exposure#part0': cer});
  const g = a => cell('group_exposure!' + a);
  const B = Number(g('B36')), C = Number(g('C36'));
  assert.ok(B > 0 && C > 0, 'ABF split ' + B + '/' + C);
  assert.strictEqual(Number(g('D36')), B + C);
  assert.strictEqual(Number(g('J36')), B);
  assert.strictEqual(Number(g('K36')), C);
  assert.strictEqual(Number(g('L36')), B + C);
  assert.strictEqual(Number(g('H36')), 0);
  assert.strictEqual(Number(g('D39')), 0);                     // an empty row keeps its zero
  assert.strictEqual(Number(cell('exposure_summary!B48')), B + C);
  assert.strictEqual(Number(cell('exposure_summary!B49')), B);
}
console.log('uat_repeatable group totals ok');

// Avg Cash Margin stays blank for the reviewer (Phase 1, UAT 12-17 Nov), whatever the CMR prints.
{
  const cmr = (party, cif, n) => ({_file: cif + '.pdf', _party: party, cif, customer_name: cif, cmr_cash_margin_aed: n});
  const st = {'structure#part0': {customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower'}};
  const e29 = x => { load({borrowerName: 'NOVA LLC'}, {...st, ...x}); return cell('facility_snapshot!E29'); };
  assert.ok([null, undefined, ''].includes(e29({'cmr#part0': cmr('borrower', '1', 82982.45)})));
}
console.log('uat_repeatable cash margin ok');

// A return read only to the month takes its day from Perfios' list of returns.
{
  load({borrowerName: 'NOVA LLC'}, {'structure#part0': {customer_name: 'NOVA LLC', _file: 's.xlsx', _party: 'borrower'},
    'bank_statement#part0': {_file: 'PERFIOS.xlsx', inward_return_detail: [
      {instrument_type: 'Cheque', return_date: 'Aug 2026', amount_aed: 33600},
      {instrument_type: 'Cheque', return_date: 'Mar 2026', amount_aed: 700},
      {instrument_type: 'Cheque', return_date: '2026-02-09', amount_aed: 900}],
      _account_performance: {source: 'perfios', accounts: [{inward_returns_detail: [
        {date: '2026-08-03', amount: 33600, reason: 'Technical'}, {date: '2026-02-11', amount: 900, reason: 'Non-Technical'}]}]}}});
  const rows = {};
  for(const r of [132, 133, 134]) rows[cell('inward_return_detail!D' + r)] = cell('inward_return_detail!B' + r);
  assert.strictEqual(rows[33600], '3-Aug-26');
  assert.strictEqual(rows[900], '9-Feb-26');        // a full date already read stays
  assert.strictEqual(rows[700], '1-Mar-26');        // no exact date known: as before
}
console.log('uat_repeatable return dates ok');

// A sector code as the CMR prints it is not reworded; licence wording still is.
assert.strictEqual(run(`_xf('WST-HARDWARE&BUILDRS MATERIALS', 'sector_code', {}, {})`), 'WST-HARDWARE&BUILDRS MATERIALS');
assert.strictEqual(run(`_xf('Trading in steel and hardware', 'sector_code', {}, {})`), 'WST-BASIC METAL PRODS.INCL.ALU');
console.log('uat_repeatable sector code ok');

// One blank analysis format reading "false" does not answer for the statements (Tecbuild c25).
{
  const parts = {'bank_statement#part4': {_file: 'BANK STATEMENT ANALYSIS Format - 12M.xlsx', recurring_debits_present: false},
    'bank_statement#part9': {_file: 'PERFIOS.xlsx', recurring_debits_present: true}};
  load({borrowerName: 'ALPHA CONTRACTING LLC'}, parts);
  assert.strictEqual(cell('account_conduct!H307'), 'Yes');
  load({borrowerName: 'ALPHA CONTRACTING LLC'}, {'bank_statement#part4': parts['bank_statement#part4']});
  assert.strictEqual(cell('account_conduct!H307'), 'No');
  load({borrowerName: 'ALPHA CONTRACTING LLC'}, {'bank_statement#part4': parts['bank_statement#part4'],
    'bank_statement#part9': {_file: 'PERSONAL.pdf', _party: 'guarantor', recurring_debits_present: true}});
  assert.strictEqual(cell('account_conduct!H307'), 'No');   // a guarantor's own loan is not the borrower's conduct
}
console.log('uat_repeatable recurring debits ok');

// A name search's other customers are not this case's blacklist hits; its own parties stay.
{
  load({borrowerName: 'TECBUILD CONTRACTING - L L C', coBorrowerNames: 'TECBUILD GENERAL TRADING LLC', guarantorNames: 'Otbufomb Mewbodoloh'},
    {'screening#part1': {_file: 'ENC1.pdf', _subject: 'AHMED SAIF OFMBOGMU', parties: [{name: 'AHMED SAIF OFMBOGMU', blacklist: 'name-match alerts only'}]},
     'screening#part7': {_file: 'HD.docx', _subject: 'TECBUILD CONTRACTING - L L C', parties: [
       {name: 'TECBUILD CONTRACTING LLC', blacklist: 'N'}, {name: 'MEWBODOLOH OTBUFOMB', blacklist: 'N'},
       {name: 'PINNACLE MEDICAL SERVICES L.L.C.', blacklist: 'Y (External, Court Order)'},
       {name: 'TECBUILD MEDICAL SERVICES', blacklist: 'Y'}]}});
  const t = cell('pre_screening!C238');
  assert.ok(!/PIONEER/.test(t), t);
  assert.ok(/TECBUILD CONTRACTING/.test(t) && /AHMED SAIF/.test(t) && /MEWBODOLOH/.test(t), t);
  assert.ok(/TECBUILD MEDICAL/.test(t), t);    // shares the group's name: kept, an RM can rule it out
}
console.log('uat_repeatable screening parties ok');

// YTD and Projected are the RM's to type since 24 Nov (UAT call: "YTD figures will be manually
// filled... projected sales, right now this will be manual"): even a spread's own YTD line,
// with sales of its own, stays out; the label is the template's.
{
  const fh = ytd => ({'spread#part2': {_file: 'Spread.xlsx', financial_highlights: [
    {period: "FYE'23", revenues_aed: 33000000, net_profit_margin_pct: 4.55},
    {period: "FYE'24", revenues_aed: 32000000, net_profit_margin_pct: 0.2},
    {period: "FYE'25", revenues_aed: 40000000, net_profit_margin_pct: 4.55}, ytd,
    {period: "Projected FYE'26", revenues_aed: 28000000, net_profit_margin_pct: 4.55}]}});
  load({borrowerName: 'SILVER BAY FOODSTUFF TRADING LLC'}, fh({period: "YTD (Jan-Jun'2026)", revenues_aed: 16500000, net_profit_margin_pct: 4.55}));
  assert.ok(cell('financial_highlights!B90') == null && cell('financial_highlights!C90') == null);
  assert.ok(cell('financial_highlights!B91') == null && cell('financial_highlights!C91') == null);
  assert.strictEqual(cell('financial_highlights!A90'), 'YTD');
  load({borrowerName: 'SILVER BAY FOODSTUFF TRADING LLC'}, fh({period: "YTD (Dec'2025)", revenues_aed: 40000000, net_profit_margin_pct: 4.55}));
  assert.ok(cell('financial_highlights!B90') == null && cell('financial_highlights!C90') == null);
}
console.log('uat_repeatable ytd margin ok');

// FY'25: the corporate tax return first, then the prior LA (UAT call 24 Nov, Arrow: the return's
// sales over the prior LA's figure for the same year).
{
  const py = {'la_prior#part0': {_file: 'PY LA.xlsx', financial_highlights: [
    {period: "FYE'25 (Last year)", revenues_aed: 29778000, net_profit_margin_pct: 4}]}};
  const ct = {'corporate_tax#part0': {_file: 'CT 2025.pdf', _party: 'borrower', _subject: 'VEGA AVIATION FZE',
    tax_period: 'Tax Year End Mar-2025', sales_aed: 29065259, net_profit_aed: 964020}};
  load({borrowerName: 'VEGA AVIATION FZE'}, Object.assign({}, py, ct));
  assert.strictEqual(cell('financial_highlights!B89'), 29065);
  assert.strictEqual(cell('financial_highlights!C89'), 0.0332);
  load({borrowerName: 'VEGA AVIATION FZE'}, py);
  assert.ok(cell('financial_highlights!B89') != null && cell('financial_highlights!B89') !== 29065, 'the prior LA without a return');
}
console.log('uat_repeatable fy25 tax first ok');

// Import countries from the call report's international suppliers when no country list
// was read; a branch licence does not give its head office's activities (Brightway).
{
  load({borrowerName: 'BRIGHTWAY MIDDLE EAST GENERAL TRADING LLC'}, {'call_report#part0': {_file: 'Call Report.docx', counterparties: [
    {side: 'Supplier', locality: 'International', name: 'Brightway group LTD UK', country: 'United Kingdom'},
    {side: 'Supplier', locality: 'International', name: null, country: 'China'},
    {side: 'Supplier', locality: 'Local', name: 'Local Co', country: 'UAE'},
    {side: 'Customer', locality: 'Local', name: 'Hotel', country: 'UAE'}]}});
  assert.strictEqual(cell('top_counterparties!F274'), 'UK, China');
  assert.ok(cell('top_counterparties!B274') == null);
  load({borrowerName: 'BRIGHTWAY MIDDLE EAST GENERAL TRADING LLC', relatedPartyNames: 'Al Sumayer Trading CO LLC'}, {
    'trade_licence#part1': {_file: 'BR.pdf', entities: [{name: 'AL SUMAYER TRADING CO. (L.L.C) BR', activity_detail: 'Food & Beverages Trading'}]},
    'trade_licence#part2': {_file: 'HO.pdf', entities: [{name: 'AL SUMAYER TRADING CO. (L.L.C)', activity_detail: 'Dates Trading; Potatoes Trading'}]}});
  const rows = [298, 299, 300].map(r => [cell('related_party_details!A' + r), cell('related_party_details!F' + r)]);
  const ho = rows.find(r => /sumayer/i.test(String(r[0])));
  assert.ok(ho && /Dates Trading/.test(String(ho[1])), JSON.stringify(rows));
}
console.log('uat_repeatable import countries and branch activity ok');

// More CBRB parties than the ten-row band: a related company with borrowings is seated
// ahead of the Nil ones rather than pushed to the extra sheet (Brightway, Said Al Sabir).
{
  const rel = Array.from({length: 10}, (_, i) => 'NIL CO ' + String.fromCharCode(65 + i) + ' LLC');
  const nil = n => ({name: n, relationship: 'related entity', funded_limit_aed: 0, funded_outstanding_aed: 0,
    non_funded_limit_aed: 0, non_funded_outstanding_aed: 0, number_of_banks: 0});
  load({borrowerName: 'ALPHA TRADING LLC', relatedPartyNames: rel.concat('OWING CO LLC').join('; ')}, {'cbrb#part0': {_file: 'CBRB.docx',
    entities: [{name: 'ALPHA TRADING LLC', relationship: 'borrower', funded_limit_aed: 500000, funded_outstanding_aed: 400000, number_of_banks: 1}]
      .concat(rel.map(nil), [{name: 'OWING CO LLC', relationship: 'related entity', funded_limit_aed: 1141000,
        funded_outstanding_aed: 707000, non_funded_limit_aed: 1400000, non_funded_outstanding_aed: 1400000, number_of_banks: 1}])}});
  const band = Array.from({length: 10}, (_, i) => [cell('external_borrowings!A' + (183 + i)), cell('external_borrowings!D' + (183 + i))]);
  const at = band.findIndex(r => /OWING/.test(String(r[0])));
  assert.ok(at > 0 && String(band[at][1]) === '1141', JSON.stringify(band));
}
console.log('uat_repeatable cbrb exposure seated ok');
