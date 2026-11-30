// UAT 16 Nov (Anith, LA-9152726-c2): B25:D25 are the current approved position - the newest LA in
// the pack, never last year's when a newer approval exists.  node tests/uat_current_approved_18nov.test.js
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
function load(intake, exts, cif){
  ctx.__i = intake; ctx.__e = exts; ctx.__c = cif;
  run(`state = {caseId: 'LA-1', cif: __c, extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: __c};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cell = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  const c = secCells(sec).find(x => x.addr === a); const v = c && cellValue(sec, c); return v ? v.v : null; })()`); };
const lp = (file, ref, appr, exp, snap, sexp) => ({_file: file, _fileId: file, _pages: 'sheet LA', _party: 'borrower', la_reference_no: ref,
  approved_security_aed: appr[0], approved_clean_exposure_aed: appr[1], current_expiry_date: exp,
  snapshot_approved_security_aed: snap[0], snapshot_approved_clean_exposure_aed: snap[1], snapshot_current_expiry_date: sexp});
const st = (file, date, ex, prop) => ({customer_name: 'NOVA LLC', _file: file, _party: 'borrower', structure_date: date,
  facilities: [{limit_no: '1', name: 'Short Term Loan', usage: 'Outer', existing_limit_aed: ex, proposed_limit_aed: prop},
               {limit_no: '1a', name: 'Loan Against Invoices', usage: 'Inner', existing_limit_aed: 0, proposed_limit_aed: 1000000}]});
const last = lp('LA(2025_09_09)(Limit Application).xlsm', 'ER/SME/2025/101', [800000, 3200000], '30-Jun-26', [700000, 2800000], '30-Jun-25');

// 1. The application being prepared (declared at intake) prints the current approval - a mid-year
//    enhancement - in its own snapshot: that, not last year's LA.
load({borrowerName: 'NOVA LLC', laRef: 'ER/SME/2026/202'}, {
  'structure#part0': st('Structure_Sheet(2026_11_05_10_00_00).xlsx', '05-Nov-2026', 5000000, 6000000),
  'la_prior#part0': last,
  'la_prior#part1': lp('New LA v.03 (Enhancement).xlsx', 'ER/SME/2026/202', [1200000, 4800000], '31-Oct-27', [1000000, 4000000], '30-Aug-26')});
assert.strictEqual(cell('facility_snapshot!B25'), 1000000);
assert.strictEqual(cell('facility_snapshot!C25'), 4000000);
assert.strictEqual(cell('facility_snapshot!D25'), '30-Aug-26');

// 2. A newer approved LA (the mid-year enhancement itself) beside last year's, the application not in the
//    pack: the newer LA's own proposed figures and expiry.
load({borrowerName: 'NOVA LLC', laRef: 'ER/SME/2026/909'}, {
  'structure#part0': st('Structure_Sheet(2026_11_05_10_00_00).xlsx', '05-Nov-2026', 5000000, 6000000),
  'la_prior#part0': last,
  'la_prior#part1': lp('LA(2026_03_01)(Enhancement).xlsx', 'ER/SME/2026/150', [1000000, 4000000], '30-Aug-26', [800000, 3200000], '30-Jun-26')});
assert.strictEqual(cell('facility_snapshot!B25'), 1000000);
assert.strictEqual(cell('facility_snapshot!C25'), 4000000);
assert.strictEqual(cell('facility_snapshot!D25'), '30-Aug-26');

// 3. Only last year's LA, reconciling: unchanged.
load({borrowerName: 'NOVA LLC', laRef: 'ER/SME/2026/909'}, {
  'structure#part0': st('Structure_Sheet(2026_11_05_10_00_00).xlsx', '05-Nov-2026', 4000000, 6000000),
  'la_prior#part0': last});
assert.strictEqual(cell('facility_snapshot!B25'), 800000);
assert.strictEqual(cell('facility_snapshot!C25'), 3200000);
assert.strictEqual(cell('facility_snapshot!D25'), '30-Jun-26');

// 4. A newer LA whose figures do not add up to the existing limits is not taken.
load({borrowerName: 'NOVA LLC', laRef: 'ER/SME/2026/909'}, {
  'structure#part0': st('Structure_Sheet(2026_11_05_10_00_00).xlsx', '05-Nov-2026', 4000000, 6000000),
  'la_prior#part0': last,
  'la_prior#part1': lp('LA(2026_03_01)(Other).xlsx', 'ER/SME/2026/150', [1000000, 4000000], '30-Aug-26', [900000, 3600000], '30-Jun-26')});
assert.strictEqual(cell('facility_snapshot!B25'), 800000);
assert.strictEqual(cell('facility_snapshot!C25'), 3200000);
console.log('uat_current_approved_18nov ok');
