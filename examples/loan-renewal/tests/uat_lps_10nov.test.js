// Pradeep, 10 Nov, Le Prisme Societe (LA-9095276): the EMI account bank, the utilisation off the
// Turnover Report, an invoice list aged, last year's 6-month row on screen, the CMR summary from the
// CMR alone, a re-uploaded Call Report read newest first, one co-borrower for "Name, CIF n", joined
// cells cited at their own licence, lone remarks spanning their row, and the grid full screen.
//   node tests/uat_lps_10nov.test.js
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
function load(intake, exts, _opts){
  ctx.__i = intake; ctx.__e = exts;
  run(`state = {caseId: 'LA-1', cif: '9007889', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: '9007889'};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cellV = (ref, _row) => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  const col = a.replace(/\\d+/g, ''), r = +a.replace(/\\D+/g, ''); const it = sec.sh === 't' ? sec.it.find(i => i.a === col) : sec.it.find(i => i.a === a);
  return cellValue(sec, {it, addr: a, row: r}); })()`); };
const cell = ref => { const c = cellV(ref); return c && c.v != null && c.v !== '' ? c.v : null; };

// 26: "EMIs serviced from" names the bank whose statement carries the debit, not the month.
load({borrowerName: 'ALPHA LLC'}, {
  'other_bank_fol#part0': {_file: 'fol.pdf', term_loans: [{bank_name: 'Beehive', loan_type: 'P2P', sanctioned_amount_aed: 2000000, emi_aed: 53000, emis_serviced_of_tenor: '3 of 36'}]},
  'bank_statement#part0': {_file: 'Bank Statement(2026_10_12_22_28_02)(BS-RAK-ALPHA.xlsx).xlsx',
    emi_debits: [{beneficiary: 'Beehive loan EMI', monthly_amount_aed: 53000, serviced_from: 'Jul 2026'}]}});
let h = cellV('other_bank_term_loans!H212');
assert.strictEqual(h.v, 'RAKBANK');
assert.ok(/Jul 2026/.test(h.note), h.note);
// A read covering one bank names it, ahead of the file name; several banks and no clue leave it blank.
assert.strictEqual(run(`state.rawExtractions['bank_statement#part0'].banks = ['Banque Misr UAE (RAK branch / DTB)']; _debitBank({chunk: 'bank_statement#part0', file: 'x.xlsx'}, state.extractions)`), 'Banque Misr');
assert.strictEqual(run(`state.rawExtractions['bank_statement#part0'].banks = ['ADCB, UAE', 'Dubai Islamic Bank, UAE']; _debitBank({chunk: 'bank_statement#part0', file: '7C6Z.xlsx', locator: 'transfers to Dubai Islamic Bank'}, state.extractions)`), null);

// 29: average utilisation off the Turnover Report, against the structure sheet's limits for the product.
load({borrowerName: 'ALPHA LLC'}, {
  'structure#part0': {_file: 's.xlsx', facilities: [{name: 'Short Term Loan - (Local/Import)', limit_no: '2', existing_limit_aed: 350000},
                                                    {name: 'Short Term Loan (Revolving)', limit_no: '3', existing_limit_aed: 650000},
                                                    {name: 'Overdraft', limit_no: '1', existing_limit_aed: 400000}]},
  'structure#part1': {_file: 's.xlsx', facilities: [{name: 'Short Term Loan - (Local/Import)', limit_no: '2', existing_limit_aed: 350000}]},
  'turnover_report#part0': {_file: 'STLI Turnover.pdf', report_kind: 'turnover', period_from: '01-Oct-2025', period_to: '30-Sep-2026',
    products: [{product: 'STL', beneficiaries_text: 'ALPHA LLC'}],
    transactions: [{reference: 'A', product: 'STL', amount_aed: 500000, start_date: '01-Oct-2025', maturity_date: '31-Mar-2026'},
                   {reference: 'B', product: 'STL', amount_aed: 500000, start_date: '01-Apr-2026', maturity_date: '30-Sep-2026'}]},
  'turnover_report#part1': {_file: 'STLI Outstanding.pdf', report_kind: 'outstanding', products: [{product: 'STLI Outstanding'}],
    transactions: [{reference: 'B', product: 'STLI Outstanding', amount_aed: 500000, start_date: '01-Apr-2026', maturity_date: '30-Sep-2026'}]}});
assert.strictEqual(cell('facility_utilization!A316'), 'STL');
assert.strictEqual(cell('facility_utilization!A317'), null);           // the outstanding print is not a product row
const f12 = cellV('facility_utilization!F316'), h6 = cellV('facility_utilization!H316');
assert.ok(Math.abs(f12.v - 0.5) < 0.01, f12.v);                          // ~500,000 open all year / 1,000,000
assert.ok(Math.abs(h6.v - 0.5) < 0.01, h6.v);
assert.ok(/1,000,000/.test(f12.note) && !/Overdraft/.test(f12.note), f12.note);

// 23: an invoice list is aged into 30-day bands when its lines add up to its total; else blank.
const aged = d => { ctx.__d = d; return run(`JSON.stringify(_ageInvoices(__d))`); };
let a = JSON.parse(aged({layout: 'invoice_list', as_at_date: '08-Oct-2026', total_aed: 300,
  invoices: [{date: '01-Oct-2026', amount_aed: 100}, {date: '15-Jul-2026', amount_aed: 150}, {date: '01-Jan-2026', amount_aed: 40, age_days: 10}, {date: '01-Jan-2025', amount_aed: 10}]}));
assert.deepStrictEqual(a.rows.map(r => r.amt), [140, 0, 150, 0, 10]);  // a printed age wins over the date
assert.strictEqual(aged({layout: 'invoice_list', as_at_date: '08-Oct-2026', total_aed: 999, invoices: [{date: '01-Oct-2026', amount_aed: 100}]}), 'null');
assert.strictEqual(aged({layout: 'invoice_list', as_at_date: '08-Oct-2026', invoices: []}), 'null');

// 22: last year's 6-month CTO and balance show under the 6-month table, as on download.
load({borrowerName: 'ALPHA LLC'}, {'la_prior#part0': {_file: 'PY LA.xlsm', conduct_6m_cto_aed: 8201000, conduct_6m_avg_balance_aed: 1042000}});
const py = run(`_xlPy6mRow(LA_SECTIONS.find(s => s.k === 'banking_conduct_6m'))`);
assert.ok(/PY figures/.test(py) && /8,201/.test(py) && /1,042/.test(py), py);
assert.strictEqual(run(`JSON.stringify(laWorkbookValues().overflow.find(o => o.r1 === 126).rows[127])`), '{"A":"PY figures","B":8201,"C":1042}');
assert.strictEqual(run(`_xlPy6mRow(LA_SECTIONS.find(s => s.k === 'banking_conduct_12m'))`), '');

// 31: the CMR summary reads the borrower's CMR only, not the exposure reports sharing its slot.
load({borrowerName: 'ALPHA LLC'}, {
  'cmr#part0': {_file: 'downloadCustMoniRept.pdf', _party: 'borrower', customer_name: 'ALPHA LLC', industry: 'SER - SERVICES', sector: 'SERVICES - ADVERTISING',
                accounts: [{account_number: '0331', facility_type: 'Current Account'}]},
  'cmr#part1': {_file: 'downloadCustMoniRept-OF.pdf', _party: 'coborrower', customer_name: 'BETA FZE', accounts: [{account_number: '0999'}]},
  'bank_exposure#part0': {_file: 'CRM-ALPHA.pdf', _party: 'borrower', customer_name: 'ALPHA LLC', accounts: [{account_number: '7777', facility_type: 'STL'}]}});
run(`state.uploaded = {cmr: 1}`);
const cmr = run(`_dsCmrHtml(state.extractions)`);
assert.ok(/0331/.test(cmr) && !/7777/.test(cmr) && !/0999/.test(cmr), 'CMR accounts only');
assert.ok(/SERVICES - ADVERTISING/.test(cmr));
assert.ok(!/Exposure Reports/.test(run(`DOC_SUMMARIES.find(d => d.k === 'cmr').from`)));

// 6: three uploads of one Call Report: the newest answers first and alone gives the lists.
load({borrowerName: 'ALPHA LLC'}, {
  'call_report#part1': {_file: 'Limit Application Form(2026_10_14_16_33_57)(Call Report-ALPHA 2026.docx).docx', _party: 'borrower',
                        visit_date: '14/10/2026', local_sales_pct: 100, top_customers: [{name: 'Old Co'}]},
  'call_report#part2': {_file: 'Limit Application Form(2026_10_28_11_22_50)(Call Report-ALPHA 2026.docx).docx', _party: 'borrower',
                        visit_date: '28/10/2026', top_customers: [{name: 'New Co'}]}});
assert.strictEqual(run(`_exDoc(state.extractions, 'call_report').visit_date`), '28/10/2026');
assert.strictEqual(run(`_exDoc(state.extractions, 'call_report').local_sales_pct`), 100);   // a gap the older read fills
assert.strictEqual(run(`JSON.stringify(_exDoc(state.extractions, 'call_report').top_customers.map(c => c.name))`), '["New Co"]');

// 7: "Name, CIF n" is one party, and a stored roster split in two is folded back.
run(`flow = {intake: {}}; flowSave = () => {}; renderQuiz = () => {};`);
run(`flowAddParty('coBorrowerNames', 'OKAVIA FZ, CIF 9598308'); flowAddParty('relatedPartyNames', 'Plexum Inc, LLC')`);
assert.strictEqual(run(`flow.intake.coBorrowerNames`), 'OKAVIA FZ');
assert.strictEqual(run(`flow.intake.partyCifs.okaviafz`), '9598308');
assert.strictEqual(run(`flow.intake.relatedPartyNames`), 'Plexum Inc LLC');
assert.strictEqual(run(`(() => { const it = {coBorrowerNames: 'OKAVIA FZ; CIF 9598308', partyCifs: {}}; _healPartyNames(it); return it.coBorrowerNames + '|' + it.partyCifs.okaviafz; })()`), 'OKAVIA FZ|9598308');
// The document grid: a file whose subject is the CIF lands in that party's one column.
run(`flow = {intake: {coBorrowerNames: 'OKAVIA FZ', partyCifs: {okaviafz: '9598308'}}, files: []}`);
assert.strictEqual(run(`(_fileRow({subject: 'CIF 9598308', party: 'coborrower', name: 'SC-OF.docx', key: 'screening'}, _declaredRows()) || {}).id`), 'coborrower|okaviafz');

// 28: a joined licence column cites the licence it was read off, not the type's first file.
load({borrowerName: 'ALPHA LLC', relatedParties: 'yes', relatedPartyNames: 'GAMMA LLC'}, {
  'trade_licence#part0': {_file: 'ALPHA-TL.pdf', _party: 'borrower', entities: [{name: 'ALPHA LLC', activity_detail: 'Trading'}],
                          partners: [{name: 'Mr A', entity_name: 'ALPHA LLC', shareholding_pct: 100}]},
  'trade_licence#part1': {_file: 'GAMMA-TL.pdf', _party: 'related', entities: [{name: 'GAMMA LLC', activity_detail: 'Holding'}],
                          partners: [{name: 'Mr G', entity_name: 'GAMMA LLC', shareholding_pct: 100}]}});
const rel = run(`(() => { const s = LA_SECTIONS.find(x => x.k === 'related_party_details'); const out = [];
  for(const r of _xlShownRows(s)){ const a = cellValue(s, {it: s.it.find(i => i.a === 'A'), addr: 'A' + r, row: r});
    for(const it of s.it.filter(i => i.a !== 'A')){ const c = cellValue(s, {it, addr: it.a + r, row: r});
      if(c && c.v != null && c.v !== '' && c.cite && c.cite.file) out.push(a.v + '>' + c.cite.file); } } return out.join(';'); })()`);
assert.ok(/GAMMA LLC>GAMMA-TL\.pdf/.test(rel) && !/GAMMA LLC>ALPHA-TL\.pdf/.test(rel), 'citations: ' + rel);

// 24 / 27: a remark alone on its row spans the row and wraps. The screen numbers
// rows as the bank's June template does (Jul A171 is June row 161, UAT 12 Nov).
const rec = run(`_xlFormSection(LA_SECTIONS.find(s => s.k === 'receivables'))`);
assert.ok(/<th class="xg tnum">161<\/th><td colspan="12" class="xc xwide/.test(rec), 'A171 spans');
const pre = run(`_xlFormSection(LA_SECTIONS.find(s => s.k === 'pre_screening'))`);
assert.ok(/<th class="xg tnum">226<\/th>(<td class="xc xoff"><\/td>)*<td colspan="\d+" class="xc xwide/.test(pre), 'C236 spans (June row 226)');

// 2: the document grid has a full-screen switch.
run(`_dgFull = false; docGridFull()`);
assert.strictEqual(run(`_dgFull`), true);
run(`docGridFull(false)`);
assert.strictEqual(run(`_dgFull`), false);
// Full screen lifts the grid above the sticky case tabs: the tab's fade-in is off meanwhile.
assert.ok(/body\.dgfull \.tabpanel\.on\{animation:none\}/.test(html));

// Sweep S7: a company named with another country's tag never takes a UAE print's figures.
assert.strictEqual(run(`['LE PRISME SOCIETE MARKETING LLCKSA', 'X Trading LLC (Oman)', 'Ajmal Perfume (UK) Limited', 'LE PRISME SOCIETE MARKETING L.L.C'].map(_ctryTail).join(',')`), 'KSA,OMAN,,');
load({borrowerName: 'ALPHA LLC', relatedParties: 'yes', relatedPartyNames: 'ALPHA LLCKSA'}, {
  'trade_licence#part0': {_file: 'ALPHA-TL.pdf', _party: 'borrower', entities: [{name: 'ALPHA L.L.C', activity_detail: 'Trading'}],
                          partners: [{name: 'Mr A', entity_name: 'ALPHA L.L.C', shareholding_pct: 100}]}});
const ksa = run(`(() => { const s = LA_SECTIONS.find(x => x.k === 'related_party_details'); const r = _xlShownRows(s).find(r => /KSA/.test(cellValue(s, {it: s.it.find(i => i.a === 'A'), addr: 'A' + r, row: r}).v || ''));
  return ['C', 'F'].map(a => (cellValue(s, {it: s.it.find(i => i.a === a), addr: a + r, row: r}) || {}).v || '').join('|'); })()`);
assert.strictEqual(ksa, '|', 'KSA row: ' + ksa);
// A foreign company with no UAE namesake declared still reads its own foreign papers.
load({borrowerName: 'ALPHA LLC', relatedParties: 'yes', relatedPartyNames: 'Zen Tech Private Limited India'}, {
  'trade_licence#part0': {_file: 'ZEN-COI.pdf', _party: 'related', entities: [{name: 'Zen Tech Private Limited', activity_detail: 'Software'}]}});
assert.strictEqual(run(`_ctrySibling('Zen Tech Private Limited India')`), false);

// Sweep S4: a joint limit cannot continue past Declare, or have its pack approved, with no co-borrower.
run(`flow = {quiz: {limit: 'joint'}, intake: {}, files: [{key: 'trade_licence', fileId: 'f1'}], committed: false}`);
assert.ok(/co-borrower/.test(run(`_declareGap()`)));
run(`window.__started = 0; ensureCaseStarted = async () => { window.__started++; }`);
run(`flowApproveDocs()`);
assert.strictEqual(run(`window.__started`), 0);
run(`flow.intake.coBorrowerNames = 'BETA FZE'; flow.intake.partyCifs = {[_nameKey('BETA FZE')]: '2700001'}`);
assert.strictEqual(run(`_declareGap()`), '');
run(`flow.quiz.limit = 'individual'; flow.intake.coBorrowerNames = ''`);
assert.strictEqual(run(`_declareGap()`), '');

console.log('ok uat_lps_10nov: EMI bank, utilisation, ageing, PY 6m, CMR-only summary, call report versions, roster, citations, layout');
