// UAT 7 Nov (Lily): last year's approval email attached the LA workbook, whose own
// structure tab is a draft (50% routing), and the approved structure sheet (80% and
// two more conditions). The approved sheet's covenants are the existing ones.
//   node tests/py_covenants_attached_structure.test.js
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

const cov = (t, file, pages) => ({covenant: t, internal_or_external: 'External', _file: file, _pages: pages,
  section: 'Special Covenants / Conditions [External] - PROPOSED LIMIT'});
const rows = run(`_pyCovenantRows(${JSON.stringify([
  cov('To route minimum 50% of the annual credit turnover', 'Approval 2025.msg / LA.xlsm', 'sheet Structure and security rows 1-347'),
  cov('To route minimum 80% of the annual credit turnover', 'Approval 2025.msg / Structure_Sheet.xlsx', 'p1-1'),
  cov('Initially Facility Limits up to AED 2,000,000/- to be released', 'Approval 2025.msg / Structure_Sheet.xlsx', 'p1-1'),
])})`).map(r => r.covenant);
assert.deepStrictEqual([...rows], ['To route minimum 80% of the annual credit turnover',
  'Initially Facility Limits up to AED 2,000,000/- to be released']);
// As the page holds them: the attachment's own name, the email's for the body.
const rows3 = run(`_pyCovenantRows(${JSON.stringify([
  cov('To route minimum 80% through RAK Bank counters', 'Limit Application Form(2026_07_20_09_01_07)(Approval 2025.msg).msg', 'p1-1'),
  cov('To route minimum 80% of the annual credit turnover', ' Structure_Sheet.xlsx', 'p1-1')])})`).map(r => r.covenant);
assert.deepStrictEqual([...rows3], ['To route minimum 80% of the annual credit turnover']);
// Without an attached structure sheet the LA's structure tab still wins over the rest.
const rows2 = run(`_pyCovenantRows(${JSON.stringify([
  cov('A', 'LA 2025.xlsm', 'sheet Structure and security'), cov('B', 'LA 2025.xlsm', 'sheet LA Renewal')])})`).map(r => r.covenant);
assert.deepStrictEqual([...rows2], ['A']);
console.log('py_covenants_attached_structure: ok');
