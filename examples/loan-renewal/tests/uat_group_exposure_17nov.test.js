// UAT 12-17 Nov, Group Exposure (Nuwan 2160102-c2 / 2901941, Salwa 3608679, Ruwani 3607164): a collateral-
// mortgage SME loan is CREL not home finance, an auto loan is all security, a supplementary card is no
// exposure, C45 lists RBL loans and drops paid-off ones, and the RBL takeover table holds RBL only.
// Runs the page's own script in a sandbox:  node tests/uat_group_exposure_17nov.test.js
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


const st = {'structure#part0': {customer_name: 'ACME TRADING LLC', _file: 's.xlsx', _party: 'borrower', total_proposed_limit_aed: 1000000,
  facilities: [{limit_no: '1', name: 'Short Term Loan - (Local/Import)', proposed_limit_aed: 1000000}]}};
const intake = {borrowerName: 'ACME TRADING LLC'};
load(intake, Object.assign({}, st, {
  'cmr#part0': {_file: 'cmr.pdf', _party: 'borrower', customer_name: 'ACME TRADING LLC', cif: '9007889',
    accounts: [{account_type: 'SME LOAN', facility_type: 'COLLATERAL MORTGAGE NON EI-SME-03', account_number: '0189007889004', limit_aed: 500000, outstanding_aed: -400000}],
    loans: [{agreement_number: '0189007889004', product: 'COLLATERAL MORTGAGE NON EI-SME-03', amount_aed: 500000, outstanding_aed: -400000, tenor_months: 72},
            {agreement_number: '20700001', product: 'AUTO CREDIT APPROVED', amount_aed: 120000, outstanding_aed: -100000, tenor_months: 60, remarks: 'REGULAR'},
            {agreement_number: '20700004', product: 'AMAL BUSINESS FINANCE', amount_aed: 400000, outstanding_aed: -300000, tenor_months: 48, emis_serviced: 12}]},
  'bank_exposure#part0': {_file: 'crm_owner.pdf', _party: 'guarantor', customer_name: 'JOHN Q OWNER', cif: '0111111',
    accounts: [{account_type: 'Credit Card', facility_type: 'Credit Card', account_number: '5239260000001004', limit_aed: 8000, status: 'NORR'},
               {account_type: 'Credit Card', facility_type: 'Credit Card', account_number: '5239260000001103', limit_aed: 7500, status: 'NORR'},
               {account_type: 'Credit Card', facility_type: 'Credit Card', account_number: '5239260000001202', limit_aed: 5000, status: 'NORI'}],
    // A signatory's CRM lists the company's loans at O/s 0; one RBL is paid off everywhere.
    loans: [{agreement_number: '20700001', product: 'AUTO CREDIT APPROVED', amount_aed: 120000, outstanding_aed: 0, tenor_months: 60},
            {agreement_number: '20700002', product: 'AMAL BUSINESS FINANCE', amount_aed: 700000, outstanding_aed: 0, tenor_months: 48}]},
  'bank_exposure#part1': {_file: 'crm_rel.pdf', _party: 'related', customer_name: 'BETA SPORTS LLC', cif: '0222222',
    loans: [{agreement_number: '20700003', product: 'PERSONAL RAK FINANCE', amount_aed: 600000, outstanding_aed: 450000, tenor_months: 54, emis_serviced: 10}]},
}));
// Collateral mortgage: not Mortgage / Home Finance (Salwa 3608679, Nuwan 2160102-c2 1); seated as CREL.
assert.ok([null, 0].includes(cell('group_exposure!B39')) && [null, 0].includes(cell('group_exposure!C39')), 'no home finance');
assert.strictEqual(cell('group_exposure!B35'), 400);
// Auto loan: all security, no 70/30 split (Nuwan 2160102-c2 2).
assert.strictEqual(cell('group_exposure!B40'), 0);
assert.strictEqual(cell('group_exposure!C40'), 100);
// Add-on cards ...103 / ...202 of primary ...004 are not exposure (Ruwani 3607164): 8, not 20.5.
assert.strictEqual(cell('group_exposure!F41'), 8);
// RBL of the related party on F38 and in C45; the paid-off Amal loan is in neither (Nuwan 2901941, 2160102-c2).
assert.strictEqual(cell('group_exposure!F38'), 450);
// C45 is a manual cell (phase 1, 18 Nov): blank, with the lines CLIP read as a hint in its note.
assert.strictEqual(cell('exposure_summary!C45'), null);
const c45 = String(run(`(() => { const s = LA_SECTIONS.find(x => x.k === 'exposure_summary'); return cellValue(s, secCells(s).find(c => c.addr === 'C45')).note; })()`));
assert.ok(/RBL 20700003 - BETA SPORTS LLC/.test(c45), c45);
assert.ok(!/20700002/.test(c45), c45);
// The auto loan is the holder's that prints its O/s, as B40 counts it.
assert.ok(/Auto loan 20700001 - ACME TRADING LLC/.test(c45), c45);
assert.strictEqual(cell('group_exposure!B38'), 300);
// RBL takeover table: the borrower's live Amal loan - not the collateral mortgage, not the paid-off Amal line.
const tk = ctx => run(`(() => { const sec = LA_SECTIONS.find(x => x.k === 'conduct_of_loans'); const c = secCells(sec).find(x => x.addr === '${ctx}'); const v = cellValue(sec, c); return v ? v.v : null; })()`);
assert.strictEqual(tk('A311'), 'AMAL BUSINESS FINANCE');
assert.strictEqual(tk('E311'), -300);
console.log('uat_group_exposure_17nov ok');
