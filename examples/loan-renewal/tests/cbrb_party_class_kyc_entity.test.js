// UAT 26 Oct (Pradeep 18): a CBRB screenshot pack's reader filed Joloz's
// "Facility Classification : Normal" as the document's, leaving his row's J blank.
// UAT 4 Nov (Lalitha 1): the KYC shareholding table did not say which licence
// each share was held in.   node tests/cbrb_party_class_kyc_entity.test.js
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

const intake = {borrowerName: 'ACME TRADING LLC', guarantorNames: 'JOHN ARUN DOE'};
const pack = {_file: 'CBRB Checks (SS).docx', _fileId: 'k1', subject_name: 'Acme Trading L.L.C', cbrb_classification: 'Normal',
  _quotes: {subject_name: 'Name in English    John Arun Doe', cbrb_classification: 'Facility Classification : Normal'},
  entities: [{name: 'Acme Trading L.L.C', relationship: 'borrower', funded_limit_aed: 3619000, classification: 'Normal', number_of_banks: 3},
             {name: 'John Arun Doe', relationship: 'borrower', funded_limit_aed: 616000, funded_outstanding_aed: 616000, classification: null, number_of_banks: 1}]};
load(intake, {'cbrb#part0': pack});
const LA = run(`laWorkbookValues().values.LA || {}`);
const rowOf = _n => Object.keys(LA).find(k => /^A1(8[3-9]|9[0-2])$/.test(k) && /doe/i.test(LA[k]));
const r = rowOf();
assert.ok(r, 'the party has a CBRB row');
assert.strictEqual(LA['J' + r.slice(1)], 'Normal', 'the party\'s own page classification fills J');
// A page quoted for someone else does not lend its classification.
load(intake, {'cbrb#part0': {...pack, _quotes: {...pack._quotes, subject_name: 'Name in English  Acme Trading'}}});
const LA2 = run(`laWorkbookValues().values.LA || {}`);
assert.ok(!LA2['J' + r.slice(1)], 'no classification borrowed from another party\'s page');

const kyc = run(`_dsKycHtml({trade_licence: {entities: [{name: 'ACME TRADING LLC'}, {name: 'ACME UNITED LLC'}], partners: [
  {name: 'B PARTNER', entity_name: 'ACME UNITED LLC', shareholding_pct: 10},
  {name: 'A PARTNER', entity_name: 'ACME TRADING LLC', shareholding_pct: 50},
  {name: 'B PARTNER', entity_name: 'ACME TRADING LLC', shareholding_pct: 50}]}})`);
const sec3 = kyc.slice(kyc.indexOf('Section 3'));
assert.ok(/<th>Entity<\/th>/.test(sec3), 'the shareholding table has an Entity column');
assert.ok(/ACME UNITED LLC<\/td><td>B PARTNER<\/td>[\s\S]*?10%/.test(sec3), 'each share is named against its entity');
assert.ok(sec3.indexOf('ACME UNITED') > sec3.lastIndexOf('ACME TRADING LLC</td>'), 'shares are grouped by entity');
console.log('cbrb_party_class_kyc_entity: ok');
