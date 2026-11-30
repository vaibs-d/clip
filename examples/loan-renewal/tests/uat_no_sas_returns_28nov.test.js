// UAT 18 Nov: with no SAS in the pack, inward cheque returns were listed although none
// occurred. Without an SAS the conduct rows count Perfios' non-technical returns only
// (17 Nov); the return list beside them now follows the same counts, so where every
// account counts none, nothing is listed. Made-up figures.
//   node tests/uat_no_sas_returns_28nov.test.js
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
const cell = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  let c = secCells(sec).find(x => x.addr === a); const v = cellValue(sec, c); return v ? v.v : null; })()`); };

let n = 0; const ok = (c, m) => { assert.ok(c, m); n++; };
const months = ['2025-08','2025-09','2025-10','2025-11','2025-12','2026-01','2026-02','2026-03','2026-04','2026-05','2026-06','2026-07']
  .map(m => ({month: m, inward_count: 0, inward_amount: 0, inward_nontech_count: 0, inward_nontech_amount: 0}));
months[3] = Object.assign({}, months[3], {inward_count: 2, inward_amount: 8000});   // both technical
const perfios = {_file: 'PERF900.xlsx', _party: 'borrower', _pages: 'sheet Analysis',
  _account_performance: {source: 'perfios', accounts: [{bank: 'RAKBANK, UAE', account_no: '01', inward_nontech_read: true, months,
    inward_returns_detail: [{date: '2025-11-03', amount: 3000, reason: 'Technical'}, {date: '2025-11-20', amount: 5000, reason: 'Technical'}]}]},
  conduct_by_bank: [{bank_name: 'RAKBANK, UAE', months_covered: 12, period_from: '2025-08-01', period_to: '2026-07-31',
    credit_turnover_aed: 9000000, inward_returns_count: 2, inward_returns_amount_aed: 8000, outward_returns_count: 0, outward_returns_amount_aed: 0}]};
// Another bank's statement, read by the model: no inward return counted, one line listed anyway.
const other = {_file: 'Dune Bank statement Jul26.pdf', _party: 'borrower', _pages: 'p1-6',
  conduct_by_bank: [{bank_name: 'Dune Bank', months_covered: 12, period_from: '2025-08-01', period_to: '2026-07-31', inward_returns_count: 0, inward_returns_amount_aed: 0}],
  inward_return_detail: [{instrument_type: 'Cheque', return_date: '2026-01-12', cheque_number: '000311', amount_aed: 4200}]};
const intake = {laType: 'nonfinancial', structure: 'borrower', borrowerName: 'TEST TRADING LLC', productNature: 'conventional'};
load(intake, {'bank_statement#part0': perfios, 'bank_statement#part1': other});
ok(cell('banking_conduct_12m!D97') === 0, 'Perfios: no non-technical inward return');
ok(cell('inward_return_detail!D132') == null, 'nothing is listed when every account counts none');
ok(cell('inward_return_detail!A132') == null && cell('inward_return_detail!C132') == null, 'row 132 stays blank (NIL is the reviewer\'s pick)');
// A real non-technical return still lists.
months[5] = Object.assign({}, months[5], {inward_count: 1, inward_amount: 6100, inward_nontech_count: 1, inward_nontech_amount: 6100});
perfios._account_performance.accounts[0].inward_returns_detail.push({date: '2026-01-09', amount: 6100, reason: 'Non-Technical'});
perfios.inward_return_detail = [{instrument_type: 'Cheque', return_date: '2026-01-09', cheque_number: '000207', amount_aed: 6100}];
load(intake, {'bank_statement#part0': perfios, 'bank_statement#part1': other});
ok(cell('banking_conduct_12m!D97') === 1, 'the non-technical return counts');
ok(cell('inward_return_detail!D132') === 6100, 'and lists');
console.log('uat_no_sas_returns_28nov: ' + n + ' checks passed');
