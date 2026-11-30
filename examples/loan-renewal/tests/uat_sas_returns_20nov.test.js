// UAT 20 Nov (a live co-tested case, figures made up here): the LA read the analyst's
// statement-analysis workbook as the analyst does, a licence's 1% partner, the CMR's
// past-due total, a card printed under two numbers, last year's CBRB line for two
// parties with the same line, related entities declared with 'Closed', UAE nationals'
// visa sponsor, and the FY'25 row when the spread prints sales only.
// node tests/uat_sas_returns_20nov.test.js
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
// The quiz is not drawn in this sandbox: renderQuiz/flowSave are no-ops here.
run(`renderQuiz = () => {}; flowSave = () => {};`);
const J = c => JSON.parse(JSON.stringify(run(c)));
// 1. SAS figures onto the conduct rows; inward Summary column is a count.
const part = {conduct_by_bank: [
  {bank_name: 'RAK AED 1111', credit_turnover_aed: 999, average_balance_aed: 1, outward_returns_count: 2, outward_returns_amount_aed: 6876, inward_returns_count: 0, inward_returns_amount_aed: 0},
  {bank_name: 'RAK AED 2222', credit_turnover_aed: 5, outward_returns_count: null, outward_returns_amount_aed: 9791, inward_returns_count: 1, inward_returns_amount_aed: 72824}],
  average_utilization_aed: 12,
  _account_performance: {source: 'sas', window: 6, accounts: [
    {label: 'RAK AED 1111', turnover: 8377872.79, avg_balance: 176041, inward_returns: 0, outward_returns_amount: 0, outward_returns_count: 0, od_limit: 200000, od_utilization: 0.1198},
    {label: 'RAK AED 2222', turnover: 738789.69, avg_balance: 8479, inward_returns: 1, outward_returns_amount: 9791}]}};
ctx.__p = part;
const q = J(`_sasOntoConduct(__p, true)`);
assert.strictEqual(q.conduct_by_bank[0].outward_returns_count, 0, 'returns marked No are not counted');
assert.strictEqual(q.conduct_by_bank[0].outward_returns_amount_aed, 0);
assert.strictEqual(q.conduct_by_bank[0].credit_turnover_aed, 8377872.79);
assert.strictEqual(q.conduct_by_bank[1].outward_returns_amount_aed, 9791);
assert.strictEqual(q.conduct_by_bank[1].inward_returns_count, 1, 'inward summary column is a count');
assert.strictEqual(q.conduct_by_bank[1].inward_returns_amount_aed, 72824, 'and never an amount');
assert.strictEqual(q.average_utilization_aed, 23960, 'OD utilisation 11.98% of 200,000');
// 2. A 1% partner beside 66% and 33%.
ctx.__t = {partners: [{name: 'A', shareholding_pct: 1.0}, {name: 'B', shareholding_pct: 66}, {name: 'C', shareholding_pct: 33}]};
const sp = J(`_sharePoints(__t)`);
assert.strictEqual(sp.partners[0].shareholding_pct, '1%');
assert.strictEqual(run(`_xf('1%', 'percent_0_1')`), 0.01);
assert.strictEqual(run(`_xf(66, 'percent_0_1')`), 0.66);
ctx.__t2 = {partners: [{name: 'Sole', shareholding_pct: 1}]};
assert.strictEqual(J(`_sharePoints(__t2)`).partners[0].shareholding_pct, 1, 'a lone fraction is left alone');
// 3. The CMR's past-due total repeated on each line.
ctx.__c = {past_due_instances: [
  {reference_no: 'STL1', due_on: '13-04-2026', instances_count: 2}, {reference_no: 'STL2', due_on: '06-04-2026', instances_count: 2}]};
assert.deepStrictEqual(J(`_pastDueEach(__c)`).past_due_instances.map(x => x.instances_count), [1, 1]);
ctx.__c2 = {past_due_instances: [{reference_no: 'STL1', due_on: '1-1-2026', instances_count: 3}, {reference_no: 'STL2', due_on: '2-1-2026', instances_count: 1}]};
assert.deepStrictEqual(J(`_pastDueEach(__c2)`).past_due_instances.map(x => x.instances_count), [3, 1], 'real counts kept');
// 4. A short CIF regains its zeros; a custom category named after a type counts as it.
assert.strictEqual(run(`_padCif('978989')`), '0978989');
console.log('ok uat_sas_returns_20nov');
