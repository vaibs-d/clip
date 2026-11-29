// UAT 29 Nov, AECB theme: the AECB remarks (C237) print each party's overdue amount and its
// telecom / utility outstanding when the bureau read returns them.  node tests/uat_aecb_29nov.test.js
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
function load(intake, exts, cif){
  ctx.__i = intake; ctx.__e = exts; ctx.__c = cif;
  run(`state = {caseId: 'LA-1', cif: __c, extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: __c};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const c237 = () => run(`(() => { cvInvalidate(); const sec = LA_SECTIONS.find(x => x.k === 'pre_screening');
  const it = sec.it.find(i => i.a === 'C237'); const v = cellValue(sec, {it, addr: 'C237', row: null});
  return v.v == null ? null : String(v.v); })()`);

const B = 'ALPHA WIDGETS TRADING LLC', G = 'RAVI KUMAR MENON';
const intake = {borrowerName: B, guarantorNames: G};
const aecb = parties => ({'aecb#part0': {_file: 'AECB(2026_11_01_10_00_00)(report.pdf).pdf', _party: 'borrower', parties}});

// Both figures printed: each party's own line carries them, labelled, verbatim.
load(intake, aecb([
  {name: B, role: 'borrower', credit_score: 701, total_outstanding_liabilities_aed: 250000,
   overdue_amount_aed: 12500, telecom_outstanding_aed: 1840, report_date: '01 Nov 2026'},
  {name: G, role: 'guarantor', credit_score: 655, total_outstanding_liabilities_aed: 40000,
   overdue_amount_aed: 0, report_date: '01 Nov 2026'}]), '1234567');
let lines = String(c237()).split('\n');
assert.strictEqual(lines.length, 2, c237());
assert.ok(lines[0].indexOf(B) === 0, lines[0]);
assert.ok(/; Overdue \(AED\): 12500(;|$)/.test(lines[0]), 'borrower overdue: ' + lines[0]);
assert.ok(/; Telecom outstanding \(AED\): 1840(;|$)/.test(lines[0]), 'borrower telecom: ' + lines[0]);
// A printed zero is the report's own figure and prints as one.
assert.ok(/; Overdue \(AED\): 0(;|$)/.test(lines[1]), 'guarantor overdue zero: ' + lines[1]);
// No telecom figure for that party: no clause, never an empty label or a made-up nil.
assert.ok(!/Telecom/.test(lines[1]), 'guarantor has no telecom clause: ' + lines[1]);

// A report with neither figure: no overdue or telecom clause at all.
load(intake, aecb([{name: B, role: 'borrower', credit_score: 701, total_outstanding_liabilities_aed: 250000}]), '1234567');
assert.ok(!/Overdue|Telecom/.test(String(c237())), c237());

console.log('uat_aecb_29nov: ok');
