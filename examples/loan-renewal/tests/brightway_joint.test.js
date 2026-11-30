// UAT 29 Oct 2026, the Brightway / Bluedot joint case (items 4 and 6): a co-borrower
// declared under a misspelt name and by CIF, sister companies' licences tagged as the
// borrower's, a licence file whose register page carries a later date, MOL vs WPS
// headcounts, managers who hold no share, two margins in one prior-LA cell and the
// co-borrower's VAT returns. Synthetic pack, page script in a sandbox:
//   node tests/brightway_joint.test.js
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
const S = stub(), store = {};
const ctx = {console, setTimeout: () => 0, clearTimeout(){}, setInterval: () => 0, clearInterval(){},
  requestAnimationFrame: () => 0, document: S, location: {hash: '', search: '', pathname: '/', href: 'http://x/'},
  navigator: {userAgent: 'node', clipboard: S},
  localStorage: {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; }},
  sessionStorage: {getItem: () => null, setItem(){}, removeItem(){}}, fetch: () => new Promise(() => {}),
  getComputedStyle: () => S, matchMedia: () => ({matches: false, addEventListener(){}, addListener(){}}), history: S,
  MutationObserver: function(){ return S; }, ResizeObserver: function(){ return S; }, IntersectionObserver: function(){ return S; },
  addEventListener(){}, removeEventListener(){}, performance: {now: () => Date.now()}, URL, URLSearchParams,
  TextEncoder, TextDecoder, Blob: function(){ return S; }, FileReader: function(){ return S; }, Event: function(){ return S; },
  CustomEvent: function(){ return S; }, HTMLElement: function(){}, atob: s => Buffer.from(s, 'base64').toString('binary'),
  btoa: s => Buffer.from(s, 'binary').toString('base64'), structuredClone};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(script, ctx, {filename: 'index.js'});
const run = code => vm.runInContext(code, ctx);

function load(intake, exts){
  ctx.__intake = intake; ctx.__exts = exts;
  run(`state = {caseId: 'T', cif: '1000001', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__intake)), declaredName: __intake.borrowerName || ''};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__exts))); cvInvalidate();`);
}
function cell(ref){
  ctx.__ref = ref;
  return run(`(() => { const [s, a] = __ref.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
    const c = secCells(sec).find(x => x.addr === a); const v = cellValue(sec, c); return v ? v.v : null; })()`);
}

const lic = (file, party, subject, ents, partners) => ({_file: file, _fileId: 'f_' + file, _party: party, _subject: subject,
  entities: ents, partners: partners || []});
const vq = (file, party, subject, period, sales) => ({_file: file, _fileId: 'f_' + file, _party: party, _subject: subject,
  quarters: [{period, sales_aed: sales, payable_tax_aed: Math.round(sales * 0.05)}]});

const pack = {
  'cmr#part0': {_file: 'BBGCMR 1000001.pdf', _fileId: 'c0', _party: 'borrower', _subject: 'ACME TRADING LLC', cif: 1000001,
                customer_name: 'ACME TRADING LLC'},
  'cmr#part1': {_file: 'BBGCMR 2000002.pdf', _fileId: 'c1', _party: 'coborrower', _subject: 'Clearspot Enviromental Cleaning LLC',
                cif: 2000002, customer_name: 'CLEARSPOT ENVIRONMENTAL CLEANING', cif_opened_date: '13-06-2022'},
  // One licence file, three page reads: the licence (Issue Date 2011), the Commercial
  // Register (Reg. Date 2015) and the chamber certificate.
  'trade_licence#part0': lic('ACME DXB - TRADE LICENSE.pdf', 'borrower', 'ACME TRADING L.L.C',
    [{name: 'ACME TRADING L.L.C', license_issue_date: '01/11/2011', emirate: 'Dubai', legal_form: 'Limited Liability Company'}],
    [{name: 'HOLDCO INVESTMENT L.L.C', entity_name: 'ACME TRADING L.L.C', relationship_type: 'Shares Owner', shareholding_pct: 100},
     {name: 'SAMI KAMAL HADDAD', entity_name: 'ACME TRADING L.L.C', relationship_type: 'Manager'}]),
  'trade_licence#part1': lic('ACME DXB - TRADE LICENSE.pdf', 'borrower', 'ACME TRADING L.L.C',
    [{name: 'ACME TRADING L.L.C', date_of_establishment: '05/07/2015', emirate: 'Dubai'}]),
  // The co-borrower's licence prints the correct spelling of the name the RM misspelt.
  'trade_licence#part2': lic('CLEARSPOT TRADE LICENSE.pdf', 'coborrower', 'Clearspot Enviromental Cleaning LLC',
    [{name: 'CLEARSPOT ENVIRONMENTAL CLEANING L.L.C', license_issue_date: '29/09/2014', emirate: 'Dubai', legal_form: 'Limited Liability Company'}],
    [{name: 'HOLDCO INVESTMENT L.L.C', entity_name: 'CLEARSPOT ENVIRONMENTAL CLEANING L.L.C', relationship_type: 'Shares Owner', shareholding_pct: 100},
     {name: 'SAMI KAMAL HADDAD', entity_name: 'CLEARSPOT ENVIRONMENTAL CLEANING L.L.C', relationship_type: 'Manager'}]),
  // A sister company's licence the classifier tagged as the borrower's.
  'trade_licence#part3': lic('LABCO TRADE LICENSE.pdf', 'borrower', 'LABCO LABORATORY L.L.C',
    [{name: 'LABCO LABORATORY L.L.C', license_issue_date: '09/08/2022', emirate: 'Dubai'}]),
  // The manager holds 60% of the HOLDING company only: not a partner of the borrower.
  'trade_licence#part4': lic('HOLDCO TRADE LICENSE.pdf', 'corp_guarantor', 'HOLDCO INVESTMENT LLC',
    [{name: 'HOLDCO INVESTMENT L.L.C', emirate: 'Dubai'}],
    [{name: 'SAMI KAMAL HADDAD', entity_name: 'HOLDCO INVESTMENT L.L.C', relationship_type: 'partner', shareholding_pct: 60}]),
  // MOL list and WPS summary for the co-borrower, the WPS typed with the RM's spelling.
  'mol#part0': {_file: 'ACME MOL.pdf', _fileId: 'm0', _party: 'borrower', _subject: 'ACME TRADING LLC',
                establishments: [{name: 'ACME TRADING L L C', employee_count: 34, relation: 'subject'}]},
  'mol#part1': {_file: 'CLEARSPOT MOL.pdf', _fileId: 'm1', _party: 'coborrower', _subject: 'Clearspot Enviromental Cleaning LLC',
                establishments: [{name: 'CLEARSPOT ENVIRONMENTAL CLEANING L L C', employee_count: 43, relation: 'subject'}]},
  'wps#part0': {_file: 'CLEARSPOT WPS 202607.pdf', _fileId: 'w0', _party: 'coborrower', _subject: 'Clearspot Enviromental Cleaning LLC',
                establishments: [{name: 'Clearspot Enviromental Cleaning LLC', employee_count: 35, relation: 'subject'}]},
  // Both parties' VAT returns for the same quarters.
  'vat_returns#part0': vq('ACME VAT MAY-JUL.pdf', 'borrower', 'ACME TRADING LLC', '01/05/2025 - 31/07/2025', 8000000),
  'vat_returns#part1': vq('ACME VAT AUG-OCT.pdf', 'borrower', 'ACME TRADING LLC', '01/08/2025 - 31/10/2025', 6000000),
  'vat_returns#part2': vq('ACME VAT NOV-JAN.pdf', 'borrower', 'ACME TRADING LLC', '01/11/2025 - 31/01/2026', 8400000),
  'vat_returns#part3': vq('ACME VAT FEB-APR.pdf', 'borrower', 'ACME TRADING LLC', '01/02/2026 - 30/04/2026', 7100000),
  'vat_returns#part4': vq('CLEARSPOT VAT NOV-JAN.pdf', 'coborrower', 'Clearspot Enviromental Cleaning LLC', '01/11/2025 - 31/01/2026', 3400000),
  'vat_returns#part5': vq('CLEARSPOT VAT FEB-APR.pdf', 'coborrower', 'Clearspot Enviromental Cleaning LLC', '01/02/2026 - 30/04/2026', 2100000),
  // CBRB: the co-borrower's row was read with every amount blank.
  'cbrb#part0': {_file: 'CBRB Checklist.pdf', _fileId: 'b0', _party: 'borrower', _subject: 'ACME TRADING LLC',
    entities: [{name: 'ACME TRADING LLC', relationship: 'borrower', funded_limit_aed: 6870000, funded_outstanding_aed: 5705000,
                non_funded_limit_aed: 0, non_funded_outstanding_aed: 0, classification: 'Normal', number_of_banks: 2},
               {name: 'CLEARSPOT ENVIRONMENTAL CLEANING LLC', relationship: 'related entity'},
               {name: 'SAMI KAMAL HADDAD', relationship: 'partner', funded_limit_aed: 0, funded_outstanding_aed: 0,
                non_funded_limit_aed: 0, non_funded_outstanding_aed: 0, classification: 'NA', number_of_banks: 0}]},
  // A joint case's prior LA printing one margin per entity in a single cell.
  'la_prior#part0': {_file: 'PY LA.xlsm', _fileId: 'py', financial_highlights: [{period: 'FYE 2023', revenues_aed: 35041000, net_profit_margin_pct: '7%/ 9%'}]},
};
load({structure: 'joint', borrowerName: 'ACME TRADING LLC', coBorrowerNames: 'Clearspot Enviromental Cleaning LLC',
      guarantorNames: 'Sami Kamal Haddad', corpGuarantorNames: 'Holdco Investment LLC',
      partyCifs: {clearspotenviromentalcleaning: '2000002'}}, pack);

// A60: the declared co-borrower (near spelling, and its CIF), not the sister company.
assert.strictEqual(run(`_coNameNear('Clearspot Enviromental Cleaning LLC', 'CLEARSPOT ENVIRONMENTAL CLEANING L.L.C')`), true);
assert.strictEqual(run(`_coNameNear('ACME TRADING LLC', 'ACME HOLDING LLC')`), false);
assert.strictEqual(cell('profile!A60'), 'CLEARSPOT ENVIRONMENTAL CLEANING LLC');
assert.strictEqual(cell('profile!A61'), null);
// G59: the licence's 2011 issue date, not the register page's 2015.
assert.strictEqual(cell('profile!G59'), '1-Nov-11');
assert.strictEqual(cell('profile!G60'), '29-Sep-14');
// C53: the co-borrower's MOL figure only; its WPS under another spelling does not add.
assert.strictEqual(cell('exposure_summary!C53'), 'Borrower: 34; Co-Borrower: 43');
// Ownership: both companies' blocks; a manager with no share is not a shareholder and
// takes no row (UAT 17 Nov, Salwa 3608679).
assert.strictEqual(cell('ownership!A77'), 'ACME TRADING LLC');
assert.strictEqual(cell('ownership!A79'), 'Clearspot Enviromental Cleaning LLC');
for(let r = 77; r <= 84; r++) assert.ok(!/SAMI/i.test(String(cell('ownership!A' + r) || '')), 'manager seated at A' + r);
// Relationship type is a dropdown: left for the reviewer in phase 1 (UAT call 10 Nov).
assert.strictEqual(cell('ownership!C78'), null);
// External borrowings: the co-borrower keeps its row; the manager is a Signatory.
const eb = [183, 184, 185].map(r => [cell('external_borrowings!A' + r), cell('external_borrowings!C' + r)]);
assert.deepStrictEqual(eb.map(x => x[1]), ['Borrower', 'Signatory', 'Co-borrower'], JSON.stringify(eb));
// VAT block is the borrower's; the co-borrower's quarters go in the VAT comment.
assert.strictEqual(cell('vat!F148'), 8400000);
// Comments are the RM's (UAT Nov, LA-9007889 item 23): nothing composed into A164.
assert.ok(!cell('vat_variance!A164'));
// "7%/ 9%" is two margins, not 79%.
assert.ok(!cell('financial_highlights!C87'));

// A pack whose only VAT returns are the co-borrower's keeps them in the block.
const coOnly = Object.assign({}, pack);
for(const k of ['vat_returns#part0', 'vat_returns#part1', 'vat_returns#part2', 'vat_returns#part3']) delete coOnly[k];
load({structure: 'joint', borrowerName: 'ACME TRADING LLC', coBorrowerNames: 'Clearspot Enviromental Cleaning LLC'}, coOnly);
assert.strictEqual(cell('vat!F146'), 3400000);
assert.ok(!/VAT sales/.test(cell('vat_variance!A164') || ''));
console.log('brightway_joint: ok');
