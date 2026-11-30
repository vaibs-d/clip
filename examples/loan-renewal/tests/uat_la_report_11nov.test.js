// UAT 11 Nov change log, item 9: the LA sheet step left the guided flow. The rail is
// Declare, Upload, Classify, Extract, Summaries, LA report - the LA report is the old
// Approve step (the filled sheet, sign-off and download), and anything that still
// names the old step (a saved flow, a button, a stale link) lands on the LA report.
//   node tests/uat_la_report_11nov.test.js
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

assert.deepStrictEqual(JSON.parse(run(`JSON.stringify(FLOW_STEPS.map(s => s.t))`)),
  ['Declare', 'Upload', 'Classify', 'Extract', 'Summaries', 'LA report']);
assert.ok(!/LA sheet/.test(run(`JSON.stringify(FLOW_STEPS)`)));
// The deep-dive screens and an old saved step light up the LA report.
for(const k of ['review', 'extracted', 'calcs', 'trace'])
  assert.strictEqual(run(`RAIL_ALIAS['${k}']`), 'report', k);
// flowGo('review') opens the LA report.
run(`flow = {step: 'summaries', files: [{}], committed: true}; flowSave = () => {}; flowReachable = () => true;
  renderFlowRail = () => {}; renderReportStage = () => { globalThis._rep = 1; };`);
run(`flowGo('review')`);
assert.strictEqual(run(`flow.step`), 'report');
assert.strictEqual(run(`globalThis._rep`), 1);
// No button on the page still points at the old step, or names it.
assert.ok(!/flowGo\('review'\)/.test(html), 'a button still opens the LA sheet step');
assert.ok(!/(Open|back to) the LA sheet/i.test(html), 'a button still names the LA sheet step');
assert.ok(/id="fstep-report"[\s\S]{0,120}LA report/.test(html), 'the report step is titled LA report');

console.log('ok uat_la_report_11nov: rail without the LA sheet step, LA report, old step redirected');
