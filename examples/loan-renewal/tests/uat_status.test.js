// Testing status page: renders the tracker with each point's retest result, and the
// server-side replay runner gives the page's own LA values for stored case data.
//   node tests/uat_status.test.js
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
const cp = require('child_process'), os = require('os');

// The page: one row per point, tiles counting each result, the failing checks named.
ctx.__els = {};
const realDoc = ctx.document;
ctx.document = new Proxy({}, {get: (t, k) => k === 'getElementById' ? (id => (ctx.__els[id] = ctx.__els[id] || {innerHTML: '', hidden: true})) : realDoc[k]});
ctx.__d = {admin: true, release: 'release104', tracker: {at: '2026-11-10T10:00:00Z', by: 'admin@x', file: 'tracker.xlsx'},
  baseline: {at: '2026-11-10T11:00:00Z', by: 'admin@x', release: 'release104'},
  issues: [{key: 'k1', date: '10-Nov-2026', by: 'Pradeep', cif: '9095276', point: 'C8', obs: 'OD limit 0', status: 'Fixed', remark: 'A29 400,000'},
           {key: 'k2', date: '10-Nov-2026', by: 'Pradeep', cif: '9095276', point: 'C3', obs: 'Add rows', status: 'Fixed', remark: ''},
           {key: 'k3', date: '09-Nov-2026', by: 'Ruwani', cif: '0956930', point: '2', obs: 'Mortgage', status: 'Please check', remark: ''}],
  last: {at: '2026-11-10T12:00:00Z', by: 'admin@x', release: 'release104', suite: [{file: 'a.test.js', ok: true}, {file: 'b.test.js', ok: false, error: 'x'}],
    results: {k1: {r: 'changed', cells: ['A29'], diffs: [{cell: 'A29', was: 400000, now: 0}], case: 'LA-9095276'},
              k2: {r: 'pass_case', case: 'LA-9095276'}, k3: {r: 'open_same', cells: [], changed: 0, diffs: []}}}};
run(`_uatData = __d; _uatFilter = 'all'; _uatQ = ''; uatRender();`);
const page = ctx.__els.uatBody.innerHTML;
assert.ok(page.includes('A29: 400000 &rarr; 0'), 'the changed cell, was and now');
assert.ok(page.includes('whole case unchanged') && page.includes('1 fixed point changed'));
assert.ok(page.includes('Automated checks 1 of 2 passing'));
assert.ok(page.includes('Please check') && page.includes('Open points'));
assert.strictEqual((page.match(/<tr class="[a-z]*">/g) || []).length, 3);
run(`_uatFilter = 'bad'; uatRender();`);
assert.strictEqual((ctx.__els.uatBody.innerHTML.match(/<tr class="uatbad">/g) || []).length, 1);
run(`_uatFilter = 'all'; _uatTester = 'Ruwani'; uatRender();`);
assert.strictEqual((ctx.__els.uatBody.innerHTML.match(/<tr class="[a-z]*">/g) || []).length, 1);
run(`_uatTester = ''; uatRender();`);
assert.strictEqual(run(`_uatDate('10/26/2026') + ' ' + _uatDate('11/3/2026') + ' ' + _uatDate('09-Nov-2026')`), '26-Oct-26 3-Nov-26 9-Nov-26');

ctx.document = realDoc;

// The runner: synthetic case data in, the page's own LA values out.
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'uat-'));
const inp = path.join(dir, 'in.json'), out = path.join(dir, 'out.json');
fs.writeFileSync(inp, JSON.stringify({cases: {'LA-1234567': {intake: {borrowerName: 'ALPHA LLC'},
  extractions: {'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower'},
    'cmr#part0': {_file: 'cmr.pdf', _party: 'borrower', customer_name: 'ALPHA LLC',
      accounts: [{account_number: '0331234567001', account_type: 'Current Account', limit_aed: 250000}]}}}}}));
cp.execFileSync('node', [path.join(__dirname, '..', 'tools', 'uat_replay.js'), inp, out]);
const got = JSON.parse(fs.readFileSync(out, 'utf8')).cases['LA-1234567'];
assert.ok(!got.error, got.error);
assert.strictEqual(got.values.A29, 250000);
fs.rmSync(dir, {recursive: true, force: true});
// A stale filter from an older page resets rather than emptying the list.
run(`_uatFilter = 'na'; uatRender();`);
assert.strictEqual((ctx.__els.uatBody.innerHTML.match(/<tr class="[a-z]*">/g) || []).length, 3);
console.log('ok uat_status: page rows and tiles, retest results, replay runner');
