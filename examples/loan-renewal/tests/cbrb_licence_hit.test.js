// UAT 7 Nov (Lily): the CBRB search on the borrower's licence number found it under
// another name, and the bureau read, not knowing the number was the borrower's,
// called it no record: the borrower's row read Nil. It is left for the RM, with a note.
//   node tests/cbrb_licence_hit.test.js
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

const intake = {borrowerName: 'ACME OILFIELD LLC', guarantorNames: 'JOHN DOE'};
const tl = {_file: 'TL.pdf', _fileId: 't1', _party: 'borrower', entities: [{name: 'ACME OILFIELD L.L.C', trade_license_number: '878930'}]};
const cb = ev => ({_file: 'CBRB ss.docx', _fileId: 'c1', subject_name: 'ACME OILFIELD LLC', no_record_found: true,
  _evidence: {no_record_found: ev},
  entities: [{name: 'ACME OILFIELD LLC', relationship: 'borrower', funded_limit_aed: 0, funded_outstanding_aed: 0,
              non_funded_limit_aed: 0, non_funded_outstanding_aed: 0, classification: 'NA', number_of_banks: 0},
             {name: 'JOHN DOE', relationship: 'partner', funded_limit_aed: 0, funded_outstanding_aed: 0,
              non_funded_limit_aed: 0, non_funded_outstanding_aed: 0, classification: 'NA', number_of_banks: 0}]});
const LA = () => run(`laWorkbookValues().values.LA || {}`);
load(intake, {'trade_licence#part0': tl, 'cbrb#part0': cb("Page 8: search by Lic.ID *878930* returns 'Acme Electrical Trading Llc' (different entity)")});
let L = LA();
const r = Object.keys(L).find(k => /^A18\d$/.test(k) && /ACME OILFIELD/i.test(L[k])).slice(1);
assert.ok(!L['D' + r] && !L['J' + r] && !L['K' + r], 'the borrower row is not Nil');
const p = Object.keys(L).find(k => /^A18\d$/.test(k) && /DOE/.test(L[k])).slice(1);
assert.strictEqual(L['D' + p], 'Nil', 'other parties keep their Nil');
assert.strictEqual(run('_cbrbLicenceHit().name'), 'Acme Electrical Trading Llc');
load(intake, {'trade_licence#part0': tl, 'cbrb#part0': cb('Page 8 shows Active Customer for *878930* = Acme Electrical Trading Llc (different entity)')});
assert.ok(!LA()['D' + r], 'the other wording of the same hit');
// A checklist printing the licence number beside its RB5 answer is not a search hit.
load(intake, {'trade_licence#part0': tl, 'cbrb#part0': cb('T/L Number & Emirates 878930 NO NO; RB5 Exp Found NO')});
assert.strictEqual(LA()['D' + r], 'Nil');
// The read's structured searches, with nothing about the licence in its evidence.
load(intake, {'trade_licence#part0': tl, 'cbrb#part0': {...cb('No matching customers were found'),
  searches: [{search_by: 'name', term: 'ACME*OILF', results: []},
             {search_by: 'licence', term: '*878930*', results: [{name: 'Acme Electrical Trading Llc', status: 'Active Customer'}]}]}});
assert.ok(!LA()['D' + r], 'a structured licence search hit');
assert.strictEqual(run('_cbrbLicenceHit().name'), 'Acme Electrical Trading Llc');
// A search on the licence that found nothing keeps Nil.
load(intake, {'trade_licence#part0': tl, 'cbrb#part0': cb('Lic.ID *878930*: No matching customers were found')});
L = LA();
assert.strictEqual(L['D' + r], 'Nil');
// Last year's LA held the borrower's CBRB line under another name: L carries it, and a
// Nil from this year's name searches is not taken as a finding.
const pyLa = {_file: 'Approval 2025.msg / LA.xlsm', _fileId: 'p1', cbrb_prior: [{entity_name: 'Acme Electrical Trading LLC',
  funded_limit: '2,210', funded_outstanding: '2,196', number_of_banks: '2', classification: 'Normal',
  summary: 'FL :2,210 / FO :2,196 / Banks :2 / Normal'}]};
load(intake, {'trade_licence#part0': tl, 'cbrb#part0': cb('No matching customers were found'), 'la_prior#part0': pyLa});
L = LA();
assert.strictEqual(L['L' + r], 'FL :2,210 / FO :2,196 / Banks :2 / Normal', 'PY CBRB line on the borrower row');
assert.ok(!L['D' + r], 'not Nil beside a PY line with exposure');
assert.strictEqual(L['D' + p], 'Nil');
// A PY line for an unrelated name, or one of the declared parties, is not the borrower's.
load(intake, {'trade_licence#part0': tl, 'cbrb#part0': cb('No matching customers were found'),
  'la_prior#part0': {...pyLa, cbrb_prior: [{...pyLa.cbrb_prior[0], entity_name: 'Beta Holdings LLC'}]}});
L = LA();
assert.ok(!L['L' + r] && L['D' + r] === 'Nil');
console.log('cbrb_licence_hit: ok');
