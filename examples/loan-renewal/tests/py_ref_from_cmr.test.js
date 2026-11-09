// UAT 2 Nov (Corvix 1): last year's LA workbook printed no reference of its own,
// only its Portfolio sheet's "PY LA Reference No." - the LA before it - and that
// seated at F5. That read is two years old, so it is set aside, and F5 takes the
// LA the borrower's BBG report says the current limits were approved on.
//   node tests/py_ref_from_cmr.test.js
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
const S = stub(), store = {};
const ctx = {console, setTimeout: () => 0, clearTimeout(){}, setInterval: () => 0, clearInterval(){},
  requestAnimationFrame: () => 0, document: S, location: {hash: '', search: '', pathname: '/', href: 'http://x/'},
  navigator: {userAgent: 'node', clipboard: S},
  localStorage: {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; }},
  sessionStorage: {getItem: () => null, setItem(){}, removeItem(){}}, fetch: () => new Promise(() => {}),
  getComputedStyle: () => S, matchMedia: () => ({matches: false, addEventListener(){}, addListener(){}}), history: S,
  MutationObserver: function(){ return S; }, ResizeObserver: function(){ return S; }, IntersectionObserver: function(){ return S; },
  addEventListener(){}, removeEventListener(){}, performance: {now: () => Date.now()}, URL, URLSearchParams,
  TextEncoder, TextDecoder, Blob: function(){ return S; }, FileReader: function(){ return S; }, Event: function(){ return S; },
  CustomEvent: function(){ return S; }, HTMLElement: function(){}, atob: s => Buffer.from(s, 'base64').toString('binary'),
  btoa: s => Buffer.from(s, 'binary').toString('base64'), structuredClone};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(script, ctx, {filename: 'index.js'});
const run = code => vm.runInContext(code, ctx);

function load(intake, exts){
  ctx.__intake = intake; ctx.__exts = exts;
  run(`state = {caseId: 'T', cif: '1000001', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__intake)), declaredName: __intake.borrowerName || ''};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__exts))); cvInvalidate();`);
}

const f5 = () => run(`laWorkbookValues().values.LA || {}`).F5;
const intake = {borrowerName: 'ACME TRADING LLC'};
const struct = {_file: 'Structure.pdf', _fileId: 's1', structure_date: '09-Sep-2026'};
const prior = {_file: 'LA 2025.xlsm', _fileId: 'p1', la_reference_no: 'PM/JUL/2024/2098',
  _evidence: {la_reference_no: "Portfolio sheet > Sr# row, col 32 'PY LA Reference No.'"}};
const cmrOwn = {_file: 'BBG ACME TRADING LLC.pdf', _fileId: 'c1', la_reference_no: 'PM/SEP/2025/826'};
const cmrRel = {_file: 'BBG ACME UNITED FZCO.pdf', _fileId: 'c2', la_reference_no: 'PM/MAR/2025/111'};

load(intake, {'structure#part0': struct, 'la_prior#part0': prior, 'cmr#part0': cmrRel, 'cmr#part1': cmrOwn});
assert.strictEqual(f5(), 'PM/SEP/2025/826', 'F5 is the borrower\'s BBG LA reference, not the PY LA\'s predecessor');

// Last year's PY-labelled reference (the working LA's own PY column) still stands.
load(intake, {'structure#part0': struct, 'cmr#part1': cmrOwn,
  'la_prior#part0': {...prior, la_reference_no: 'PM/JUL/2025/598'}});
assert.strictEqual(f5(), 'PM/JUL/2025/598', 'a PY reference from last year is kept');

// A BBG reference from this cycle is not last year's LA.
load(intake, {'structure#part0': struct, 'la_prior#part0': prior, 'cmr#part1': {...cmrOwn, la_reference_no: 'TWC/2026/0032'}});
assert.ok(!f5(), 'no F5 from a reference of this cycle');
console.log('py_ref_from_cmr: ok');
