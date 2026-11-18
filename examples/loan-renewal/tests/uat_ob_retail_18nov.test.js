// UAT 18 Nov (LA-9572275): the other-bank term-loan block holds only the borrower's and declared
// co-borrowers' business loans. A retail car / personal loan, a card, a guarantor's or related
// party's loan drops; the company's own auto finance stays.
// node tests/uat_ob_retail_18nov.test.js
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
const meta = (file, party, subject) => ({_file: file, _fileId: file, _party: party, _subject: subject, _pages: 'p1-3'});
const B = 'Test Widgets Trading LLC';

const tl = (bank, type, amt, os) => ({bank_name: bank, loan_type: type, sanctioned_amount_aed: amt, emi_aed: null,
  security_value_aed: null, emis_serviced_of_tenor: null, outstanding_aed: os, clean_exposure_aed: null});
const fol = (file, party, subj, holder, loans) => Object.assign(meta(file, party, subj),
  {borrower_name: holder, facilities: [], bank_summaries: [], term_loans: loans});
const prov = (provider, party, lim) => ({provider, party, contract_type: 'Loan (Installment)', total_approved_limit_aed: lim,
  total_outstanding_aed: lim / 2, emi_amount_aed: 5000, total_installments: 48, remaining_installments: 24, status: 'Active'});
const C = 'Test Partner Trading LLC';
load({borrowerName: B, structure: 'joint', coBorrowerNames: C, guarantorNames: 'Ravi Kumar Test',
      relatedParties: 'yes', relatedPartyNames: 'Test Sister Clinic LLC'}, {
  // The company's letter lists a retail car loan beside its business loan, and its own auto finance.
  'other_bank_fol#part0': fol('Bank A FOL.pdf', 'borrower', B, B, [
    tl('Abu Dhabi Commercial Bank PJSC', 'CARS PERSONAL OTHER RETAIL', null, 150000),
    tl('Abu Dhabi Commercial Bank PJSC', 'Credit Card', 50000, 20000),
    tl('Abu Dhabi Commercial Bank PJSC', 'Term Loan secured by personal guarantee', 900000, 600000),
    tl('Mashreq Bank PSC', 'Auto Loan (fleet)', 400000, 250000)]),
  // A guarantor's own letter and a related company's balance confirmation.
  'other_bank_fol#part1': fol('Bank B letter.pdf', 'guarantor', 'Ravi Kumar Test', 'Ravi Kumar Test', [
    tl('Emirates NBD Bank PJSC', 'Home Loan', 1200000, 1000000)]),
  'other_bank_fol#part2': fol('Bank C letter.pdf', 'related', 'Test Sister Clinic LLC', 'Test Sister Clinic LLC', [
    tl('First Abu Dhabi Bank PJSC', 'Relationship Based Lending', null, 1400000)]),
  // The co-borrower's business loan stays; a 'Term Loan' AECB prints on the guarantor alone drops.
  'other_bank_fol#part3': fol('Bank D FOL.pdf', 'coborrower', C, C, [
    tl('Dubai Islamic Bank PJSC', 'Business Finance', 700000, 500000),
    tl('Dubai Islamic Bank PJSC', 'Term Loan', 333000, 200000)]),
  'aecb#part0': Object.assign(meta('AECB guarantor.pdf', 'guarantor', 'Ravi Kumar Test'), {providers: [prov('B05', 'RAVI KUMAR TEST', 333000)]}),
}, '1000001');
const rows = [];
for(let r = 212; r <= 221; r++){ const a = cell('other_bank_term_loans!A' + r); if(a) rows.push(a + ' / ' + cell('other_bank_term_loans!C' + r)); }
const has = re => rows.some(x => re.test(x));
assert.ok(!has(/RETAIL/), 'retail car loan drops: ' + rows.join('; '));
assert.ok(!has(/Credit Card/), 'card drops');
assert.ok(!has(/Home Loan/), "guarantor's home loan drops");
assert.ok(!has(/Relationship Based/), "related party's loan drops");
assert.ok(!has(/\/ Term Loan$/), 'loan AECB puts on the guarantor alone drops');
assert.ok(has(/personal guarantee/), 'a business loan backed by a personal guarantee stays');
assert.ok(has(/Auto Loan \(fleet\)/), "the company's own auto finance stays");
assert.ok(has(/Business Finance/), "the co-borrower's loan stays");
assert.strictEqual(rows.length, 3, rows.join('; '));
console.log('uat_ob_retail_18nov: ok');
