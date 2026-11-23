// UAT 19 Nov, Pradeep, LA-9502116 (Grantix, single borrower).
// 1 Banking Relationship Since (H59) is the BBG CMR's CIF Opened Date before the PY LA's.
// 2 RB5 Remarks say per party whether the CBRB found a match, per the RB5 checklist
//   (a person's longer CBRB name is the same person; a company's branch is not its head office).
// 3 Dedupe remarks drop Raknet's 'Click on Back to search another record'.
// 4 ALOC remarks list only this case's parties, not the ALOC list's neighbouring rows.
// node tests/uat_pradeep_9502116_19nov.test.js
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

const mval = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  const c = secCells(sec).find(x => x.addr === a); const v = c && _machineValue(sec, c); return v ? v.v : null; })()`); };
const B = 'GRANTIX GENERAL TRADING LLC';
const intake = {borrowerName: B, structure: 'borrower', guarantorNames: 'Zulumb Mohdolo Holosohoh; Locimb Mohdolo Holosohoh; Hiiloc Mochohu',
  relatedPartyNames: 'SWALLOW INTERIORS DESIGN BUILD LLC'};
const enc = (n, nm) => ({_file: 'CBRB Checks(2026_11_16_15_59_41)(ENC17922897663' + n + '.pdf).pdf', _party: 'borrower', parties: [{name: nm, firco: 'No Hit'}]});
const ex = {
  'structure#part0': {_file: 'Structure_Sheet(2026_11_18_10_39_19)(Structure_Sheet.xlsx).xlsx', _party: 'borrower', customer_name: B, structure_date: '18-Nov-2026'},
  'cmr#part0': {_file: 'BBG Customer Monitoring.docx', _party: 'borrower', customer_name: B, cif: 9502116, cif_opened_date: '21-10-2018'},
  'la_prior#part0': {_file: 'PY LA.xlsm', _party: 'borrower', party_profiles: [{name: B, cif: '9502116', banking_relation_since: '3-Aug-08'}]},
  'trade_licence#part0': {_file: 'TL.pdf', _party: 'borrower', entities: [{name: B}]},
  'cbrb#part0': {_file: 'CBRB Checks(2026_11_16_15_59_40)(CBRB Checklist(2026_10_06_17_04_24)(TWC_0001015223.pdf).pdf', _party: 'borrower',
    entities: [{name: 'ZULUMB MOHDOLO HOLOSOHOH', relationship: 'partner', funded_limit_aed: 0, number_of_banks: 0},
               {name: 'HIILOC MOCHOHU', relationship: 'partner', funded_limit_aed: 0, number_of_banks: 0}]},
  'cbrb#part1': {_file: 'CBRB Checks(2026_11_16_15_59_41)(TWC_0001015223_SS.docx).docx', _party: 'borrower',
    entities: [{name: 'Grantix General Trading Llc', relationship: 'borrower', number_of_banks: 3, funded_limit_aed: 3215000, non_funded_limit_aed: 2000000},
               {name: 'Locimb Mohdolo Holosohoh Holosohoh Mohdolo Holosohoh', relationship: 'partner', number_of_banks: 1, funded_limit_aed: 337000, non_funded_limit_aed: 0}]},
  'screening#part1': enc('36', B), 'screening#part2': enc('39', 'ZULUMB MOHDOLO HOLOSOHOH'),
  'screening#part3': enc('45', 'HIILOC MOCHOHU'), 'screening#part4': enc('50', 'LOCIMB MOHDOLO HOLOSOHOH'),
  'screening#part0': {_file: 'system checks.docx', _party: 'borrower', parties: [
    {name: B, blacklist: 'N', raknet_reject: 'No record found, Click on Back to search another record'},
    {name: 'ZULUMB MOHDOLO HOLOSOHOH', blacklist: 'N', raknet_reject: 'No record found, Click on Back to search another record'}]},
  'aloc#part0': {_file: 'DEDUPE(2026_10_29_10_57_41)(ALOC check.docx).docx', _party: 'borrower', parties: [
    {name: B, aloc: 'CNOAL / NOT LISTED / NOT LISTED / NOT LISTED'},
    {name: 'RAWAQ ALFAJR GENERAL TRADING', aloc: 'CNOAL / NMF / NMF / NMF', remarks: 'FRAUD FORUM / FPU / INTEL SHARING FEEDBACK'},
    {name: 'SWALLOW INTERIORS', aloc: 'Adobe Acrobat Reader has finished searching the document. No matches were found.'}]},
};
load(intake, ex, '9502116');
assert.strictEqual(mval('profile!H59'), '21-Oct-18');
console.log('ok 1 banking since');
const rb5 = String(mval('pre_screening!C236'));
assert.ok(/GRANTIX GENERAL TRADING LLC - Blacklist: no match; Firco: no match; RB5 exposure: match found \(3 banks, limits AED 5,215,000\)/.test(rb5), rb5);
assert.ok(/LOCIMB MOHDOLO HOLOSOHOH - Blacklist: no match; Firco: no match; RB5 exposure: match found \(1 bank, limits AED 337,000\)/.test(rb5), rb5);
assert.ok(/ZULUMB MOHDOLO HOLOSOHOH - Blacklist: no match; Firco: no match; RB5 exposure: no match/i.test(rb5), rb5);
console.log('ok 2 rb5 cbrb match');
const dd = String(mval('pre_screening!C238'));
assert.ok(!/click on back/i.test(dd) && /Raknet reject: No record found/.test(dd), dd);
console.log('ok 3 dedupe');
const al = String(mval('pre_screening!C239'));
assert.ok(/GRANTIX/.test(al) && !/RAWAEA|FRAUD/.test(al), al);
assert.ok(/SWALLOW INTERIORS; ALOC: No match in ALOC list/.test(al) && !/acrobat/i.test(al), al);
console.log('ok uat_pradeep_9502116_19nov');
// A company's branch is not its head office.
ctx.__f = run(`_cbrbMatchByParty({'cbrb#part0': {_file: 'x(2026_09_30_10_00_00).pdf', entities: [{name: 'POLE STAR PRINTING MATERIAL TRADING LLC', number_of_banks: 1, funded_limit_aed: 1000000}]}})`);
assert.strictEqual(ctx.__f('POLE STAR PRINTING MATERIAL TRADING LLC BRANCH OF ABU DHABI 1'), '');
