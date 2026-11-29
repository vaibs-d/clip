// UAT 16 Nov (Anith): Existing Covenants printed as the 2025 renewal's beside a newer approval.
// Existing covenants come from last year's LA (UAT 19 Nov), and that is the newest approved LA
// workbook by its own reference, the LA Excel only (UAT 23 Nov).  node tests/uat_py_covenants_29nov.test.js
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
const cov = (t, sec) => ({covenant: t, internal_or_external: 'Internal', section: sec || 'Special Covenants / Conditions [Internal] - PROPOSED LIMIT'});
const lp = (file, ref, appr, exp, covs) => ({_file: file, _fileId: file, _pages: 'sheet LA', _party: 'borrower', la_reference_no: ref,
  approved_security_aed: appr[0], approved_clean_exposure_aed: appr[1], current_expiry_date: exp, covenants: covs});
const st = ex => ({customer_name: 'NOVA LLC', _file: 'Structure_Sheet(2026_11_05_10_00_00).xlsx', _party: 'borrower', structure_date: '05-Nov-2026',
  facilities: [{limit_no: '1', name: 'Short Term Loan', usage: 'Outer', existing_limit_aed: ex, proposed_limit_aed: 6000000}]});
const rows = () => [255, 256, 257, 258].map(r => cell('existing_covenants!A' + r)).filter(Boolean);
const OLD = 'Stock statement to be submitted quarterly by the borrower.';
const NEW = 'Valid credit bureau reports to be provided prior to each disbursal.';
const ROUTE = 'To route 60% of annual credit turnover through the account held with the bank.';

// 1. A mid-year enhancement LA (newer reference, its approval adds up to the existing limits) beside
//    last year's renewal LA: the enhancement LA's covenants.
load({borrowerName: 'NOVA LLC', laRef: 'ER/SME/2026/909'}, {
  'structure#part0': st(5000000),
  'la_prior#part0': lp('LA(2025_09_09)(Limit Application).xlsm', 'ER/SME/2025/101', [800000, 3200000], '30-Jun-26', [cov(OLD), cov(ROUTE)]),
  'la_prior#part1': lp('LA(2026_03_01)(Enhancement).xlsx', 'ER/SME/2026/150', [1000000, 4000000], '30-Aug-26', [cov(NEW), cov(ROUTE)])});
assert.deepStrictEqual(rows(), [NEW, ROUTE]);

// 2. Two earlier LAs in the prior-LA merge, the older read first: the newer LA's covenants.
load({borrowerName: 'NOVA LLC', laRef: 'ER/SME/2026/909'}, {
  'structure#part0': st(4000000),
  'la_prior#part0': lp('LA old.xlsm', 'ER/SME/2024/077', [800000, 2200000], '30-Jun-25', [cov(OLD)]),
  'la_prior#part1': lp('LA last.xlsm', 'ER/SME/2025/101', [800000, 3200000], '30-Nov-26', [cov(NEW), cov(ROUTE)])});
assert.deepStrictEqual(rows(), [NEW, ROUTE]);

// 3. Only last year's LA: unchanged.
load({borrowerName: 'NOVA LLC', laRef: 'ER/SME/2026/909'}, {
  'structure#part0': st(4000000),
  'la_prior#part0': lp('LA last.xlsm', 'ER/SME/2025/101', [800000, 3200000], '30-Nov-26', [cov(OLD), cov(ROUTE)])});
assert.deepStrictEqual(rows(), [OLD, ROUTE]);
console.log('uat_py_covenants_29nov ok');
