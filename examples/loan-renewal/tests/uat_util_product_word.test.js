// UAT backlog: a facility utilisation row joins the Average Utilization report's line for
// its own product only. 'STLI' is its own facility, not 'STL' with a letter added (the
// STLI row took the STL averages on two cases); 'STL - <co-borrower>' still finds 'STL'.
// Made-up data.
//   node tests/uat_util_product_word.test.js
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
run(`state = {caseId: 'LA-1', extractions: {}, rawExtractions: {}, citations: {}, files: []};
     flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: {borrowerName: 'Test Trading LLC'}};`);
ctx.__ex = {avg_balance_report: {accounts: [
  {product: 'STL', account_number: '0331112223002', average_balance_12m_aed: 1000, average_balance_6m_aed: 900}]}};
const join = product => { ctx.__p = product; return run(`(() => {
  const sec = LA_TABLE_MAP.facility_utilization.srcs[0], col = sec.cols.F;
  const r = _joinEl(col, {product: __p}, __ex); const el = Array.isArray(r) ? r[0] : r;
  return el ? el.average_balance_12m_aed : null; })()`); };
assert.strictEqual(join('STL'), 1000, 'STL joins its own line');
assert.strictEqual(join('STLI'), null, 'STLI does not take the STL line');
assert.strictEqual(join('STL - Second Co LLC'), 1000, "a co-borrower's 'STL - <name>' row still joins STL");
assert.strictEqual(run(`LA_TABLE_MAP.facility_utilization.srcs.every(s => s.cols.F.joinOn.word && s.cols.H.joinOn.word)`), true);
console.log('ok - facility utilisation joins whole product codes');
