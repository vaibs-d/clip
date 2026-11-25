// The 6-month conduct table is the 6-month figures. A 12-month SAS's Summary sheet fills only
// its own 12-month lines (the 6-month line worked out from its M-O-M sheet kept its own
// figures, not the 12-month ones), and two accounts a workbook labels alike stay two rows,
// each with its own figures. Made-up data.
//   node tests/uat_sas_6m_rows_25nov.test.js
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
const L = () => run('laWorkbookValues().values.LA');
// 12-month workbook: the Summary's 12-month figures, and a 6-month stand-in from its M-O-M sheet.
load({borrowerName: 'Nova Trading LLC'}, {'bank_statement#part0': {_file: 'Standard Account Statement - 12M.xls', _party: 'borrower',
  number_of_months: 12, _account_performance: {source: 'sas', accounts: [{label: 'RAK AED', turnover: 12000000, avg_balance: 400000}]},
  conduct_by_bank: [
    {bank_name: 'RAK AED', months_covered: 12, credit_turnover_aed: 11990000, average_balance_aed: 399000},
    {bank_name: 'RAK AED', months_covered: 6, credit_turnover_aed: 6500000, average_balance_aed: 450000, _mom_basis: 'last 6 months of the M-O-M sheet'}]}});
let v = L();
assert.strictEqual(v.B97, 12000, '12-month line from the Summary');
assert.strictEqual(v.B111, 6500, 'the 6-month line keeps its own turnover, not the 12-month one');
assert.strictEqual(v.C111, 450);
// 6-month workbook: two accounts labelled alike, the Summary has one entry for the label.
load({borrowerName: 'Nova Trading LLC'}, {'bank_statement#part0': {_file: 'Standard Account Statement - 6M.xls', _party: 'borrower',
  number_of_months: 6, _account_performance: {source: 'sas', accounts: [{label: 'RAKBANK', turnover: 5000000, avg_balance: 80000}, {label: 'EIB', turnover: 700000, avg_balance: 20000}]},
  conduct_by_bank: [
    {bank_name: 'RAKBANK', months_covered: 6, credit_turnover_aed: 1100000, average_balance_aed: 70000},
    {bank_name: 'RAKBANK', months_covered: 6, credit_turnover_aed: 5000000, average_balance_aed: 80000},
    {bank_name: 'EIB', months_covered: 6, credit_turnover_aed: 700000, average_balance_aed: 20000}]}});
v = L();
assert.deepStrictEqual([v.B111, v.B112, v.B113], [1100, 5000, 700], JSON.stringify([v.A111, v.B111, v.A112, v.B112, v.A113, v.B113]));
assert.strictEqual(v.B126, 6800, 'the 6-month total counts every account');
console.log('ok - 6-month rows are the 6-month figures, one row per account');
