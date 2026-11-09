// Re-run 9 Nov (Corvix, LA-9301537-c2): the co-borrower's exposure print lists the
// borrower "CORVIX LLC" among its related parties, whose name is a prefix of
// "CORVIX UNITED FZCO", and the borrower's CIF seated on the co-borrower's profile
// row. Runs the page's own script in a sandbox (DOM stubbed):  node tests/join_exact_cif.test.js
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

const cifOf = name => run(`_joinEl({doc: 'bank_exposure', arr: 'related_parties', path: 'cif', joinOn: {rowPath: 'name', elPath: 'name'}},
  {name: ${JSON.stringify(name)}}, state.extractions)`);
const ctyOf = name => run(`(_joinEl({doc: 'bank_exposure', arr: 'related_parties', path: 'country', joinOn: {rowPath: 'name', elPath: 'name'}},
  {name: ${JSON.stringify(name)}}, state.extractions) || {}).country`);

const intake = {borrowerName: 'CORVIX LLC', coBorrowerNames: 'CORVIX UNITED FZCO'};
// The co-borrower's print, read first: the borrower is listed ahead of the co-borrower's own line.
const united = {_file: 'CRM CORVIX UNITED FZCO.pdf', _fileId: 'e1', _party: 'coborrower', customer_name: 'CORVIX UNITED FZCO', cif: '8731040',
  related_parties: [{name: 'CORVIX LLC', cif: '9301537', country: 'AE'}]};
const own = {_file: 'CRM CORVIX LLC.pdf', _fileId: 'e2', _party: 'borrower', customer_name: 'CORVIX LLC', cif: '9301537',
  related_parties: [{name: 'CORVIX UNITED FZCO', cif: '8731040'}]};
load(intake, {'bank_exposure#part0': united, 'bank_exposure#part1': own});

let el = cifOf('CORVIX UNITED FZCO');
assert.strictEqual(el && el.cif, '8731040', 'the co-borrower row takes its own CIF, not the borrower\'s');
el = cifOf('CORVIX LLC');
assert.strictEqual(el && el.cif, '9301537', 'the borrower row keeps its CIF');
// A shortened name with no exact line still finds its party by prefix.
load(intake, {'bank_exposure#part0': {...own, related_parties: [{name: 'CORVIX UNITED', cif: '8731040'}]}});
el = cifOf('CORVIX UNITED FZCO');
assert.strictEqual(el && el.cif, '8731040', 'a prefix still answers when no line carries the full name');
// Fields other than the CIF keep the prefix match as before.
load(intake, {'bank_exposure#part0': united, 'bank_exposure#part1': own});
assert.strictEqual(ctyOf('CORVIX UNITED FZCO'), 'AE', 'non-CIF lookups are unchanged');
console.log('join_exact_cif: ok');
