// UAT 2-16 Nov (Anith LA-9152726-c2, Ruwani LA-9377818-c2, Pradeep 10 Nov): other-bank rows.
// Security above the limit never makes clean negative; a term loan takes its EMI, balance and
// instalments paid off the borrower's AECB line, a closed one drops; 'EMIs serviced from' is a bank.
// node tests/uat_other_bank_18nov.test.js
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

// 1. A security cheque above the limit, with the letter's 20% cash margin elsewhere.
load({borrowerName: B}, {
  'other_bank_fol#part0': Object.assign(meta('Bank A FOL.pdf', 'borrower', B), {borrower_name: B,
    facilities: [{bank_name: 'Abu Dhabi Commercial Bank PJSC', facility_type: 'Sales Invoice Financing (SIF)', limit_aed: 2000000,
                  security_value_aed: null, security_description: '20% cash margin; assignment of receivables'}],
    term_loans: [], bank_summaries: [{bank_name: 'Abu Dhabi Commercial Bank PJSC', overall_limit_aed: 2000000, facility_types: 'SIF',
                  security_value_aed: null, security_pct: 20, security_description: '20% cash margin; assignment of receivables'}]}),
  'other_bank_fol#part1': Object.assign(meta('Bank A FOL.pdf', 'borrower', B), {borrower_name: B, facilities: [], term_loans: [],
    bank_summaries: [{bank_name: 'Abu Dhabi Commercial Bank PJSC', overall_limit_aed: null, facility_types: 'SIF',
                      security_value_aed: 2200000, security_description: 'Security cheque AED 2,200,000'}]}),
}, '1000001');
assert.strictEqual(cell('other_bank_facilities!E198'), 2000);
assert.strictEqual(cell('other_bank_facilities!G198'), 400, 'cash margin, not the cheque');
assert.strictEqual(cell('other_bank_facilities!F198'), 1600);
assert.strictEqual(cell('other_bank_clean!I224'), 1600);

// 2. The same without any margin: security held at the limit, clean nil, never negative.
load({borrowerName: B}, {
  'other_bank_fol#part0': Object.assign(meta('Bank B FOL.pdf', 'borrower', B), {borrower_name: B, facilities: [], term_loans: [],
    bank_summaries: [{bank_name: 'Mashreq Bank PSC', overall_limit_aed: 1000000, facility_types: 'OD',
                      security_value_aed: 1500000, security_description: 'Fixed deposit under lien AED 1,500,000'}]}),
}, '1000001');
assert.strictEqual(cell('other_bank_facilities!G198'), 1000);
assert.strictEqual(cell('other_bank_facilities!F198'), 0);
assert.ok(cell('other_bank_clean!I224') >= 0);

// 3. Term loans: EMI, balance and instalments off the borrower's AECB line; the closed
//    loan drops; a related company's same-sized loan is not the borrower's.
//    'EMIs serviced from' read as "Oct-25" is the statement's bank.
const prov = (provider, party, lim, os, emi, tot, rem, status) => ({provider, party, contract_type: 'Commercial SME Loan (Installment)',
  total_approved_limit_aed: lim, total_outstanding_aed: os, emi_amount_aed: emi, total_installments: tot, remaining_installments: rem, status});
load({borrowerName: B}, {
  'other_bank_fol#part0': Object.assign(meta('Bank C FOL.pdf', 'borrower', B), {borrower_name: B, facilities: [], bank_summaries: [],
    term_loans: [{bank_name: 'Commercial Bank of Dubai PSC', loan_type: 'Term Loan', sanctioned_amount_aed: 300000, emi_aed: null,
                  security_value_aed: null, emis_serviced_of_tenor: '24 equated monthly instalments', outstanding_aed: null, clean_exposure_aed: null},
                 {bank_name: 'Commercial Bank of Dubai PSC', loan_type: 'Goods Finance', sanctioned_amount_aed: 15000, emi_aed: null,
                  security_value_aed: null, emis_serviced_of_tenor: '12 months', outstanding_aed: null, clean_exposure_aed: null}]}),
  'aecb#part0': Object.assign(meta('AECB Test Widgets.pdf', 'borrower', 'TEST WIDGETS TRADING LLC'), {providers: [
    prov('B03', 'TEST WIDGETS TRADING', 300000, 74500, 13600, 24, 6, 'Active'),
    prov('B03', 'TEST WIDGETS TRADING', 15000, 0, 700, 24, 0, 'Closed')]}),
  'aecb#part1': Object.assign(meta('AECB Test Sister.pdf', 'related', 'TEST SISTER INDUSTRY LLC'), {providers: [
    prov('B04', 'TEST SISTER INDUSTRY LLC', 300000, 280000, 13600, 24, 22, 'Active')]}),
  'bank_statement#part0': Object.assign(meta('ENBD statement.pdf', 'borrower', B), {banks: ['Emirates NBD'],
    emi_debits: [{beneficiary: 'Commercial Bank of Dubai', monthly_amount_aed: 13600, serviced_from: 'Oct-25'}]}),
}, '1000001');
assert.strictEqual(cell('other_bank_term_loans!D212'), 300);
assert.strictEqual(cell('other_bank_term_loans!E212'), 14);
assert.strictEqual(cell('other_bank_term_loans!G212'), '18 of 24');
assert.strictEqual(cell('other_bank_term_loans!J212'), 75);
assert.strictEqual(cell('other_bank_term_loans!I212'), 75, 'clean is the balance less security');
const h = cell('other_bank_term_loans!H212');
assert.ok(h === null || !/\d/.test(String(h)), 'H is a bank, not a date: ' + h);
assert.strictEqual(h, 'ENBD');
assert.ok(!cell('other_bank_term_loans!A213'), 'the closed loan drops');
console.log('uat_other_bank_18nov: ok');
