// Theme 7 UAT fixes (26/27 Oct): group exposure per party, the CREL row, the SME
// security cap, the visa-sponsor join, establishment date off the licence, the
// CROPS guarantor order / own-report CIF, CMR past-dues nil and ALOC remarks.
// (Each case declares its borrower name, as the Declare step does: with no name
// and no structure sheet, caseName() and _entityOrder() call each other.)
// Loads the whole page script into a vm with a permissive DOM stub and resolves
// cells over SYNTHETIC extractions:  node tests/group_exposure.test.js
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function stub(){ const f = function(){ return stub(); };
  return new Proxy(f, {get(t, k){ if(k === Symbol.toPrimitive) return () => ''; if(k === 'length') return 0;
    if(k === Symbol.iterator) return function*(){}; if(k === 'then') return undefined; return stub(); },
    set(){ return true; }, apply(){ return stub(); }, construct(){ return stub(); }}); }
const store = {getItem(){ return null; }, setItem(){}, removeItem(){}};
const ctx = {console: {log(){}, warn(){}, error(){}, info(){}, debug(){}}, setTimeout: () => 0, clearTimeout(){},
  setInterval: () => 0, clearInterval(){}, document: stub(), localStorage: store, sessionStorage: store,
  navigator: {userAgent: 'node'}, location: {search: '', hash: '', href: 'http://x/', pathname: '/'}, history: stub(),
  fetch: () => new Promise(() => {}), requestAnimationFrame: () => 0, matchMedia: () => ({matches: false, addEventListener(){}}),
  getComputedStyle: () => stub(), addEventListener(){}, removeEventListener(){},
  MutationObserver: function(){ return {observe(){}, disconnect(){}}; }, ResizeObserver: function(){ return {observe(){}, disconnect(){}}; },
  IntersectionObserver: function(){ return {observe(){}, disconnect(){}}; }, URL, URLSearchParams, TextEncoder, TextDecoder,
  Blob: function(){}, FileReader: function(){}, atob: s => Buffer.from(s, 'base64').toString('binary'),
  btoa: s => Buffer.from(s, 'binary').toString('base64'), performance: {now: () => Date.now()}, Intl};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(script, ctx);
vm.runInContext('globalThis.__t = {get state(){ return state; }, set state(v){ state = v; }, get flow(){ return flow; }, set flow(v){ flow = v; }, applyExtractions, _machineValue, LA_SECTIONS};', ctx);
const T = ctx.__t;
function load(cif, raw, intake){
  T.state = Object.assign(T.state || {}, {extractions: {}, rawExtractions: {}, citations: {}, cif, extractionsLoaded: true, docFiles: {}});
  T.flow = Object.assign(T.flow || {}, {intake: Object.assign({}, intake || {})});
  T.applyExtractions(JSON.parse(JSON.stringify(raw)));
}
function cell(key){
  const [sk, addr] = key.split('!'); const sec = T.LA_SECTIONS.find(s => s.k === sk);
  const m = addr.match(/^([A-Z]+)(\d+)$/);
  const it = sec.it.find(i => i.a === addr) || sec.it.find(i => i.a === m[1]);
  const r = T._machineValue(sec, {it, addr, row: sec.sh === 't' ? +m[2] : null});
  return r ? r.v : null;
}

// 1. Related-party credit card (primary, not CLSB) lands in F41; the borrower's
//    B41 no longer takes a guarantor's card; the borrower's CMR auto loan is split
//    70/30 on a 48-month tenor; a line both reports print counts once.
load('1000001', {
  'structure#part0': {_file: 'Structure_Sheet(2026_10_01_10_00_00).xlsx', _party: 'borrower', customer_name: 'ACME TRADING LLC',
    structure_date: '01-Oct-2026', total_proposed_limit_aed: 1000000, proposed_security_aed: 200000,
    facilities: [{limit_no: '1', name: 'Short Term Loan - (Local/Import)', proposed_limit_aed: 1000000}]},
  'cmr#part0': {_file: 'BBG BORR.pdf', _party: 'borrower', customer_name: 'ACME TRADING LLC', cif: 1000001, dpd: 0, past_due_instances: [],
    loans: [{product: 'AUTO CREDIT APPROVED', agreement_number: '20705490', outstanding_aed: -50000, tenor_months: 48}]},
  'bank_exposure#part0': {_file: 'CRM BORR.pdf', _party: 'borrower', customer_name: 'ACME TRADING LLC', cif: 1000001,
    accounts: [{account_type: 'TRADEFINANCE', facility_type: 'SHORT TERM LOAN AGAINST INVOICE', outstanding_aed: -500000}]},
  'bank_exposure#part1': {_file: 'CRM OWNER.pdf', _party: 'guarantor', _subject: 'John Q Owner', customer_name: 'JOHN Q OWNER', cif: '0222222',
    accounts: [{account_number: '522125******2389', account_type: 'Credit Card - Primary', limit_aed: 75000, status: 'NORM'},
               {account_number: '559580******2006', account_type: 'Credit Card - Primary', limit_aed: 75000, status: 'CLSB'},
               {account_number: '522125******7459', account_type: 'Credit Card - Secondary', limit_aed: 25000, status: 'NORM'}],
    loans: [{product: 'AUTO CREDIT APPROVED', agreement_number: '20705490', amount_aed: 81480}]},
}, {borrowerName: 'ACME TRADING LLC'});
assert.strictEqual(cell('group_exposure!F41'), 75);
assert.strictEqual(cell('group_exposure!G41'), 0);
assert.strictEqual(cell('group_exposure!B41'), null);
assert.strictEqual(cell('group_exposure!B40'), 35);
assert.strictEqual(cell('group_exposure!C40'), 15);
assert.strictEqual(cell('group_exposure!F40'), null);
assert.strictEqual(cell('group_exposure!B38'), null);   // trade finance is the SME row, not RBL
assert.strictEqual(cell('pre_screening!C240'), 'No');
assert.strictEqual(cell('past_dues!A245'), 'NIL');

// 2. A term finance whose purpose is a building is CREL (row 35) - on its own row
//    when the facilities do not share a security.
load('9625640', {
  'structure#part0': {_file: 'Structure_Sheet(2026_10_01_10_00_00).xlsx', _party: 'borrower', customer_name: 'BETA CARS LLC',
    structure_date: '01-Oct-2026', total_proposed_limit_aed: 23500000, proposed_security_aed: 5000000,
    facilities: [{limit_no: '1', usage: 'Outer', name: 'Murabaha Short Term Financing - (Local/Import)', proposed_limit_aed: 13500000},
                 {limit_no: '2', usage: 'Outer', name: 'Murabaha Term Financing (One-off)', purpose: 'For Construction of Warehouses cum offices', proposed_limit_aed: 10000000}]},
}, {borrowerName: 'BETA CARS LLC'});
assert.strictEqual(cell('group_exposure!B35'), 10000);
assert.strictEqual(cell('group_exposure!B37'), null);

// 2b. A common tangible security (an FSV-bearing mortgage covering ALL limits): the
//     whole exposure goes under SME, security = the FSV total, and the RM splits it
//     in the Group Exposure details (bank, 29 Oct - Nuwan's 23.5M / 9.91M / 13.59M).
load('1000004', {
  'structure#part0': {_file: 'Structure_Sheet(2026_10_01_10_00_00).xlsx', _party: 'borrower', customer_name: 'BETA CARS LLC',
    structure_date: '01-Oct-2026', total_proposed_limit_aed: 23500000, proposed_security_aed: 27050000,
    _quotes: {proposed_security_aed: 'TOTAL 27,050,000 9,910,000'},
    security_items: [{security_type: 'First degree mortgage', value_aed: '26290000', fsv_aed: '9500000', limits_covered: 'ALL'},
                     {security_type: 'Continuing personal guarantee', value_aed: 'All Monies', fsv_aed: 'NA', limits_covered: 'ALL'}],
    facilities: [{limit_no: '1', usage: 'Outer', name: 'Murabaha Short Term Financing - (Local/Import)', proposed_limit_aed: 13500000},
                 {limit_no: '2', usage: 'Outer', name: 'Murabaha Term Financing (One-off)', purpose: 'For Construction of Warehouses cum offices', proposed_limit_aed: 10000000}]},
}, {borrowerName: 'BETA CARS LLC'});
assert.strictEqual(cell('group_exposure!B34'), 13590);
assert.strictEqual(cell('group_exposure!C34'), 9910);
assert.strictEqual(cell('group_exposure!B35'), null);

// 2c. D29 = the 6-month conduct table's Avg Balance total (= C126), in AED, all
//     banks - a 6-month SAS split across two workbooks is all in it (bank, 29 Oct).
load('1000006', {
  'bank_statement#part0': {_file: 'BANK STATEMENT ANALYSIS Format - 06M.xlsx', _fileId: 'a', _party: 'borrower', _pages: 'sheet Summary',
    number_of_months: 6, average_closing_balance_aed: 1500000,
    conduct_by_bank: [{bank_name: 'DU_RAK_AED_7001', months_covered: 6, period_from: '2026-03-01', period_to: '2026-08-31', credit_turnover_aed: 9000000, average_balance_aed: 1000000},
                      {bank_name: 'DU_ENBD_AED_1001', months_covered: 6, period_from: '2026-03-01', period_to: '2026-08-31', credit_turnover_aed: 3000000, average_balance_aed: 500000}]},
  'bank_statement#part1': {_file: 'BANK STATEMENT ANALYSIS Format - 06M 2.xlsx', _fileId: 'b', _party: 'borrower', _pages: 'sheet Summary',
    number_of_months: 6, average_closing_balance_aed: 250000,
    conduct_by_bank: [{bank_name: 'DU_FAB_AED_7012', months_covered: 6, period_from: '2026-03-01', period_to: '2026-08-31', credit_turnover_aed: 800000, average_balance_aed: 250000}]},
}, {borrowerName: 'GAMMA LLC'});
assert.strictEqual(cell('facility_snapshot!D29'), 1750000);
load('1000007', {}, {borrowerName: 'DELTA LLC'});
assert.strictEqual(cell('facility_snapshot!D29'), null);

// 3. Visa sponsor joins the visa page's shorter spelling of the licence name;
//    establishment date comes off the licence, not the MOA amendment.
load('1000003', {
  'trade_licence#part0': {_file: 'Trade License 2026.pdf', _party: 'borrower', _subject: 'GAMMA TECH LLC',
    entities: [{name: 'GAMMA TECH LLC', date_of_establishment: null}],
    partners: [{name: 'JOLOZ ARUN POWAWOLUO ARUN COZCUPOHWOM POWAWOLUO', relationship_type: 'Partner', shareholding_pct: 100}]},
  'trade_licence#part1': {_file: 'MOA UPDATE AND AMENDMENT.pdf', _party: 'borrower', _subject: 'GAMMA TECH LLC',
    entities: [{name: 'GAMMA TECH LLC', date_of_establishment: '22/12/2020'}]},
  'id#part0': {_file: 'COMMERCIAL LICENSE 2027.pdf', _party: 'borrower', legal_entity_name: 'GAMMA TECH LLC', date_of_establishment: '20/05/2019', individuals: []},
  'id#part1': {_file: 'EID.pdf', _party: 'guarantor', _subject: 'Joloz Arun Powawoluo',
    individuals: [{name: 'Joloz Arun Powawoluo Arun Cozcupohwom Powawoluo', date_of_birth: '06/09/1967', id_type: 'Emirates ID'}]},
  'id#part2': {_file: 'Visa Copy.pdf', _party: 'guarantor', _subject: 'Joloz Arun Powawoluo',
    individuals: [{name: 'JOLOZ ARUN POWAWOLUO', id_type: 'visa', visa_sponsor: 'Self Sponsor'}]},
}, {borrowerName: 'GAMMA TECH LLC'});
assert.strictEqual(cell('ownership!J77'), 'Self Sponsor');
assert.strictEqual(cell('profile!G59'), '20-May-19');

// 4. CROPS guarantor block: personal guarantors first, the borrower's own cross
//    guarantee last; a PG's CIF off his own CRM header.
load('9185451', {
  'structure#part0': {_file: 'Structure_Sheet(2026_07_16_12_10_46).xlsx', _party: 'borrower', customer_name: 'DELTA ENTERPRISES FZC', structure_date: '16-Jul-2026',
    guarantors: [{name: 'Delta Technologies L.L.C', guarantor_type: 'corporate'}, {name: 'Mr. Ram Hopiih Gohudonb', guarantor_type: 'personal'},
                 {name: 'Delta Enterprises (FZC)', guarantor_type: 'corporate'}, {name: 'Mr. Gohac Kumar Pillai', guarantor_type: 'personal'},
                 {name: 'Mr. Narendran Gohudonb Nair', guarantor_type: 'personal'}]},
  'bank_exposure#part0': {_file: 'CRM Borrower.pdf', _party: 'borrower', customer_name: 'DELTA ENTERPRISES FZC', cif: 9185451, related_parties: []},
  'bank_exposure#part1': {_file: 'CRM RAM.pdf', _party: 'related', customer_name: 'RAM HOPIIH GOHUDONB', cif: 9080765},
}, {borrowerName: 'DELTA ENTERPRISES FZC', coBorrowerNames: 'Delta Technologies L.L.C'});
assert.strictEqual(cell('guarantors!A353'), 'Mr Ram Hopiih Gohudonb');
assert.strictEqual(cell('guarantors!D353'), '9080765');
assert.strictEqual(cell('guarantors!A355'), 'Mr Narendran Gohudonb Nair');
assert.ok(/Delta/i.test(String(cell('guarantors!A356'))));

// 5. ALOC remarks ride along with the category.
load('1000005', {
  'aloc#part0': {_file: 'ALOC Checks.docx', _party: 'borrower', parties: [{name: 'EPSILON LLC', aloc: 'CAT D', remarks: 'REQUIRED STL CONFIRMATION EMAIL FROM HR'}]},
}, {borrowerName: 'EPSILON LLC'});
assert.ok(/Remarks: REQUIRED STL CONFIRMATION/.test(String(cell('pre_screening!C239'))));
console.log('ok group_exposure: theme 7 group exposure / people / screening / CROPS cells');
