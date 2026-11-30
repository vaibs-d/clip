// UAT 16-17 Nov (Pradeep 9011441, Salwa 3608679, Anith 9152726): a manager the licence names with no share
// and no stated signing authority is not a shareholder - not in Ownership, not in Related Party column C.
// node tests/uat_manager_not_holder_18nov.test.js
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
const tl = (file, party, ent, people) => ({_file: file, _fileId: file, _party: party, _subject: ent, _pages: 'p1-1',
  entities: [{name: ent, emirate: 'Dubai', legal_form: 'Limited Liability Company'}],
  partners: people.map(([n, rel, pct, sig]) => ({name: n, entity_name: ent, relationship_type: rel, shareholding_pct: pct, is_signatory: sig}))});
const ownNames = () => { const o = []; for(let r = 77; r <= 84; r++){ const a = cell('ownership!A' + r); if(a) o.push(String(a).toUpperCase()); } return o; };

// 1. Borrower licence: two partners, one of them also manager, plus a manager-only person.
//    A related FZCO licence names only its manager; the prior LA states its holder.
load({borrowerName: 'Gamma Pets Trading L.L.C', relatedPartyNames: 'Delta Lights FZCO; Epsilon Tech FZCO'}, {
  'trade_licence#part0': tl('Gamma licence.pdf', 'borrower', 'GAMMA PETS TRADING L.L.C', [
    ['Arun Kumar Test', 'partner', 51, null], ['Bina Rao Test', 'partner', 49, null],
    ['ARUN KUMAR TEST', 'manager', null, null], ['Chetan Manager Only', 'manager', null, null]]),
  'trade_licence#part1': tl('Delta licence.pdf', 'related', 'DELTA LIGHTS - FZCO', [['Dora Manager Test', 'manager', null, null]]),
  'trade_licence#part2': tl('Epsilon licence.pdf', 'related', 'Epsilon Tech FZCO', [
    ['Eva Owner Test', 'Shares Owner', 100, null], ['Femi Signer Test', 'Manager', null, true], ['Gil Manager Test', 'manager', null, null]]),
  'la_prior#part0': {_file: 'PY LA.xlsm', _fileId: 'PY LA.xlsm', _party: 'borrower', _pages: 'p1-1',
    related_party_details: [{name: 'Delta Lights FZCO', shareholders: 'Mr. Hari Holder', shareholding_pct: 'POA'}]},
}, '1000001');
const own = ownNames();
assert.ok(own.some(n => n.startsWith('ARUN KUMAR')) && own.some(n => n.startsWith('BINA RAO')), own.join(' | '));
assert.ok(!own.some(n => n.indexOf('CHETAN') >= 0), 'manager-only person seated in Ownership: ' + own.join(' | '));
let rpDelta = null, rpEps = null;
for(let r = 298; r <= 304; r++){
  const a = String(cell('related_party_details!A' + r) || '');
  if(/delta/i.test(a)) rpDelta = [cell('related_party_details!C' + r), cell('related_party_details!E' + r)];
  if(/epsilon/i.test(a)) rpEps = [cell('related_party_details!C' + r), cell('related_party_details!E' + r)];
}
// The manager is not the holder: the prior LA's row answers both columns, aligned.
assert.deepStrictEqual(rpDelta, ['Mr. Hari Holder', 'POA'], JSON.stringify(rpDelta));
// The owner stays, a manager the licence states signs stays, a manager-only entry goes.
assert.ok(rpEps && /Eva Owner Test/.test(rpEps[0]) && /Femi Signer Test/.test(rpEps[0]) && !/Gil/.test(rpEps[0]), JSON.stringify(rpEps));
assert.strictEqual(String(rpEps[1]), '100 / -', JSON.stringify(rpEps));
console.log('uat_manager_not_holder_18nov: ok');
