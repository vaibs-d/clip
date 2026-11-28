// UAT 28 Nov: Facility Utilization's average utilisation is the amount utilised. The Average
// Balance Report prints a loan account's debit balance negative; the cell shows the amount.
// Made-up data.
//   node tests/uat_facility_util_28nov.test.js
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

function load(intake, exts, _opts){
  ctx.__i = intake; ctx.__e = exts;
  run(`state = {caseId: 'LA-1', cif: '9007889', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: '9007889'};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cell = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  let c = secCells(sec).find(x => x.addr === a); const v = cellValue(sec, c); return v ? v.v : null; })()`); };



const tor = {_file: 'Turnover Report STL 9007889.pdf', _party: 'borrower', products: [{product: 'STL', beneficiaries_text: 'ALPHA SUPPLIES LLC'}]};
const abr = (a, b) => ({_file: 'Average Balance Report 9007889.xlsx', _party: 'borrower',
  accounts: [{product: 'STL', account_number: '0339007889003', average_balance_12m_aed: a, average_balance_6m_aed: b}]});
load({borrowerName: 'Nova Trading LLC'}, {'turnover_report#part0': tor, 'avg_balance_report#part0': abr(-186043.45, -131063)});
assert.strictEqual(cell('facility_utilization!A316'), 'STL');
assert.strictEqual(cell('facility_utilization!F316'), 186043.45, 'the 12-month amount utilised, not negative');
assert.strictEqual(cell('facility_utilization!H316'), 131063);
load({borrowerName: 'Nova Trading LLC'}, {'turnover_report#part0': tor, 'avg_balance_report#part0': abr(596007.53, 802525.26)});
assert.strictEqual(cell('facility_utilization!F316'), 596007.53, 'a positive print is unchanged');
console.log('uat_facility_util_28nov ok');
