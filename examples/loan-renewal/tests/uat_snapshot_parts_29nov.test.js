// UAT 3 Nov (Mustufa 1), re-run: Approved and Proposed exposure the same on an enhancement. This
// cycle's LA filed as the prior one, read in parts that disagree on its Facility Snapshot: the part
// whose snapshot pair adds up to the structure sheet's existing limits is last cycle's approval.
// node tests/uat_snapshot_parts_29nov.test.js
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
const st = {customer_name: 'NOVA LLC', _file: 'Structure_Sheet(2026_11_05_10_00_00).xlsx', _party: 'borrower', structure_date: '05-Nov-2026',
  total_proposed_limit_aed: 5000000,
  facilities: [{limit_no: '1', name: 'Short Term Loan', usage: 'Outer', existing_limit_aed: 3000000, proposed_limit_aed: 4000000},
               {limit_no: '2', name: 'Overdraft', usage: 'Outer', existing_limit_aed: 1000000, proposed_limit_aed: 1000000}],
  security_total_value_aed: 800000, proposed_security_aed: 800000};
// One LA workbook, this cycle's (its approved column repeats this proposal: 800,000 + 4,200,000),
// read in three parts: part0 misread the snapshot clean, parts 1 and 2 read it right (500,000 + 3,500,000).
const part = (clean, snapClean) => ({_file: 'LA Nova final.xlsm', _fileId: 'f1', _pages: 'sheet LA', _party: 'borrower',
  la_reference_no: 'ER/SME/2025/301', approved_security_aed: 800000, approved_clean_exposure_aed: clean,
  snapshot_approved_security_aed: 500000, snapshot_approved_clean_exposure_aed: snapClean});
const mail = {_file: 'FW Approval Nova.msg', _fileId: 'm1', _pages: 'p1', _party: 'borrower', la_reference_no: 'ER/SME/2025/301',
  approved_security_aed: 800000, approved_clean_exposure_aed: 4200000, snapshot_approved_security_aed: 600000, snapshot_approved_clean_exposure_aed: 3400000};
const prop = () => [cell('facility_snapshot!F25'), cell('facility_snapshot!G25')];

load({borrowerName: 'NOVA LLC'}, {'structure#part0': st,
  'la_prior#part0': part(4200000, 4200000), 'la_prior#part1': part(4200000, 3500000), 'la_prior#part2': part(4200000, 3500000)});
const [F, G] = prop();
assert.deepStrictEqual([F, G], [800000, 4200000]);
assert.strictEqual(cell('facility_snapshot!B25'), 500000);
assert.strictEqual(cell('facility_snapshot!C25'), 3500000);

// No part reconciles: nothing is guessed from the snapshot (the approved pair stays the merged read's).
load({borrowerName: 'NOVA LLC'}, {'structure#part0': st,
  'la_prior#part0': part(4200000, 4200000), 'la_prior#part1': part(4200000, 3900000)});
assert.notStrictEqual(cell('facility_snapshot!C25'), 3900000);

// An approval email filed as the prior LA never supplies the snapshot pair (UAT 23 Nov: the previous
// LA Excel only), even when its figures would reconcile.
load({borrowerName: 'NOVA LLC'}, {'structure#part0': st,
  'la_prior#part0': part(4200000, 4200000), 'la_prior#part1': mail});
assert.notStrictEqual(cell('facility_snapshot!C25'), 3400000);
console.log('uat_snapshot_parts_29nov ok');
