// UAT 20 Nov: the Business Banking Facility Request Form is a document type of its own
// and a mandatory one - every route's required set gates on it.
// node tests/uat_facility_request_20nov.test.js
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
assert.strictEqual(run(`docLabel('facility_request')`), 'Business Banking Facility Request Form');
assert.ok(J(`LA_REQUIRED_DOCS`).includes('facility_request'), 'LA required list');
// Every route and declaration keeps it: LA, TWC, CREL, non-financial, no prior LA.
for(const p of ['LA', 'TWC', 'TWC+CREL', 'RBL'])
  for(const intake of [null, {laType: 'nonfinancial', priorLa: 'no'}, {laType: 'financial', limitBand: 'above4m', structure: 'joint', relatedParties: 'yes'}]){
    run(`flow = ${JSON.stringify(intake ? {files: [], intake} : {files: []})};`);
    assert.ok(J(`requiredKeysFor(${JSON.stringify(p)})`).includes('facility_request'), p + ' ' + JSON.stringify(intake));
  }
// Filenames find it; the KFS and the AECB consent form keep their own types.
const cls = n => run(`_classifyDocTypeBare(${JSON.stringify(n)})`);
assert.strictEqual(cls('BUSINESS BANKING FACILITY REQUEST FORM 1026-ED.pdf'), 'facility_request');
assert.strictEqual(cls('facility_request.pdf'), 'facility_request');
assert.strictEqual(cls('KFS Key Fact Statement.pdf'), 'kfs');
assert.strictEqual(cls('AECB consent form.pdf'), 'aecb_consent');
// The type picker offers it, and a label sent back by the server maps to it.
assert.ok(J(`laDocKeys()`).includes('facility_request'), 'type picker');
assert.strictEqual(run(`DOC_TYPE_BY_LABEL['Business Banking Facility Request Form']`), 'facility_request');
// UAT 20 Nov (United 0978989): the form filed as 'BUSINESS BANKING FACILITY.pdf' under a
// hand-made custom category with a doubled letter still counts as the required form.
assert.strictEqual(cls('Additional Documents(2026_11_12_13_24_35)(BUSINESS BANKING FACILITY.pdf).pdf'), 'facility_request');
assert.deepStrictEqual(J(`commitDocTypes('custom__businesss_banking_facility_request_form', 'BUSINESS BANKING FACILITY.pdf')`),
  ['custom__businesss_banking_facility_request_form', 'facility_request']);
assert.deepStrictEqual(J(`commitDocTypes('custom__site_visit_notes', 'x.pdf')`), ['custom__site_visit_notes']);
assert.ok(J(`commitDocTypes('correspondence', 'BUSINESS BANKING FACILITY.pdf')`).includes('facility_request'));
// A CIF typed without its leading zero takes it back (LA-978989 vs LA-0978989).
assert.strictEqual(run(`_padCif('978989')`), '0978989');
assert.strictEqual(run(`_padCif('0978989')`), '0978989');
assert.strictEqual(run(`_padCif('175036120')`), '175036120');
assert.strictEqual(run(`_padCif('123')`), '123');
console.log('ok uat_facility_request_20nov');
