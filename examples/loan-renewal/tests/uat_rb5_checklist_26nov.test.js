// UAT 26 Nov, LA-9341946: the RB5 Remarks (C236) are read from the RB5 checklist first and
// cite it, not one party's ENC page. The checklist's Blacklist Match / FIRCO / RB5 Exp Found
// answer each row; an ENC print adds a FIRCO hit's details. Made-up parties.
// node tests/uat_rb5_checklist_26nov.test.js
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
const mval = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  const c = secCells(sec).find(x => x.addr === a); const v = c && _machineValue(sec, c); return v ? v.v : null; })()`); };
const cite = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  const c = secCells(sec).find(x => x.addr === a); const v = c && _machineValue(sec, c); return v ? JSON.stringify({from: v.from, cite: v.cite}) : null; })()`); };
const B = 'BRIGHTWAY HARBOUR TRADING LLC', R = 'NOVA CRATE PACKAGING LLC', P1 = 'OMAR FAIZAL KADER', P2 = 'LENA MARIS TOVE';
const intake = {borrowerName: B, structure: 'borrower', guarantorNames: P1 + '; ' + P2, relatedPartyNames: R};
const enc = (n, nm, st, det) => ({_file: 'CBRB Checks(2026_10_21_12_00_01)(ENC17922897016' + n + '-' + nm + '.pdf).pdf', _party: 'related',
  subject_name: nm, ofac_status_description: st, ofac_match_details: det || null, entities: []});
const ex = {
  'trade_licence#part0': {_file: 'TL.pdf', _party: 'borrower', entities: [{name: B}]},
  // The checklist itself.
  'cbrb#part1': {_file: 'CBRB Checklist(2026_10_21_12_00_00)(TWC_0009990001.pdf).pdf', _fileId: 'file_ck', _pages: 'p1-2', _party: 'borrower',
    report_date: '10/21/2026', entities: [
      {name: B, relationship: 'borrower', blacklist_match: 'NO', firco_match: 'NO', rb5_exp_found: 'YES'},
      {name: R, relationship: 'related entity', blacklist_match: 'NO', firco_match: 'YES', rb5_exp_found: 'NO',
       funded_limit_aed: 0, non_funded_limit_aed: 0, number_of_banks: 0, classification: 'NA'},
      {name: P1, relationship: 'partner', blacklist_match: 'YES', firco_match: 'NO', rb5_exp_found: 'NO',
       funded_limit_aed: 0, non_funded_limit_aed: 0, number_of_banks: 0, classification: 'NA'},
      {name: P2, relationship: 'partner', blacklist_match: 'NO', firco_match: 'NO', rb5_exp_found: 'NO',
       funded_limit_aed: 0, non_funded_limit_aed: 0, number_of_banks: 0, classification: 'NA'}]},
  // ENC pages: the related party's carries the hit; filed BEFORE the checklist on purpose.
  'cbrb#part0': enc('86', R, 'Pending', 'INTERNAL_LIST - NOVA CRATES LLC (Ofac ID: BLC0000001)'),
  'cbrb#part2': enc('97', B, 'No Hit'),
};
load(intake, ex, '9990001');
const v = String(mval('pre_screening!C236'));
assert.ok(/^As per CBRB Reports Dated 21\/10\/2026:/.test(v), v);
assert.ok(new RegExp(B + ' - Blacklist: no match; Firco: no match; RB5 exposure: match found').test(v), v);
assert.ok(new RegExp(R + ' - Blacklist: no match; Firco: match found, status Pending \\(INTERNAL_LIST - NOVA CRATES LLC \\(Ofac ID: BLC0000001\\)\\) - BU / RM to investigate and update; RB5 exposure: no match').test(v), v);
assert.ok(new RegExp(P1 + ' - Blacklist: match found per the RB5 checklist - BU / RM to investigate and update; Firco: no match; RB5 exposure: no match').test(v), v);
assert.ok(new RegExp(P2 + ' - Blacklist: no match; Firco: no match; RB5 exposure: no match').test(v), v);
console.log('ok 1 every checklist row, its three answers, ENC detail for the FIRCO hit');
const c = JSON.parse(cite('pre_screening!C236'));
assert.strictEqual(c.from, 'cbrb', JSON.stringify(c));
assert.ok(/CBRB Checklist/.test(c.cite.file) && c.cite.fileId === 'file_ck', JSON.stringify(c));
console.log('ok 2 cites the RB5 checklist');
// The checklist says FIRCO YES but no ENC print was read: still a match, never "no match".
delete ex['cbrb#part0'];
load(intake, ex, '9990001');
const v2 = String(mval('pre_screening!C236'));
assert.ok(new RegExp(R + ' - Blacklist: no match; Firco: match found per the RB5 checklist \\(details on the ENC print\\) - BU / RM to investigate and update').test(v2), v2);
console.log('ok 3 checklist FIRCO YES without an ENC print');
// No checklist: the ENC prints lead and are cited, as before.
delete ex['cbrb#part1']; ex['cbrb#part0'] = enc('86', R, 'Pending', 'X');
load(intake, ex, '9990001');
const c3 = JSON.parse(cite('pre_screening!C236'));
assert.ok(c3.from === 'screening' && /ENC/.test(c3.cite.file), JSON.stringify(c3));
console.log('ok uat_rb5_checklist_26nov');
