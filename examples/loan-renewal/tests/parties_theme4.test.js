// UAT theme 4 (27 Oct 2026): co-borrowers and parties in the Profile, Industry and
// Ownership bands. Runs the page's own script in a sandbox (DOM stubbed) against a
// synthetic pack:  node tests/parties_theme4.test.js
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
function cell(ref){
  ctx.__ref = ref;
  return run(`(() => { const [s, a] = __ref.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
    const c = secCells(sec).find(x => x.addr === a); const v = cellValue(sec, c); return v ? v.v : null; })()`);
}
const lic = (file, party, subject, ent, partners, extra) => Object.assign({_file: file, _fileId: 'f_' + file, _party: party, _subject: subject,
  entities: [ent], partners}, extra || {});

// ---- Lalitha: the co-borrower and PGs declared by CIF ------------------------------
// The co-borrower's licence and MOL list were classified 'related'; the declared CIF
// resolves to its name off its own CMR, and its papers seat as the co-borrower's.
const cifPack = {
  'cmr#part0': {_file: 'BBG Borrower.pdf', _fileId: 'c0', _party: 'borrower', _subject: 'ALPHA ENTERPRISES FZC', cif: 1000001,
                customer_name: 'ALPHA ENTERPRISES FZC', industry: 'SER - SERVICES', sector: 'SERVICES-CUMPUTER&IT INDUSTRY'},
  'cmr#part1': {_file: 'BBG CoBorrower.pdf', _fileId: 'c1', _party: 'coborrower', _subject: 'ALPHA TECHNOLOGIES LLC', cif: 2000002,
                customer_name: 'ALPHA TECHNOLOGIES LLC', industry: 'TRADE - TRADE', sector: 'RT-AUTOMOTIVE', cif_opened_date: '4-Apr-19'},
  'trade_licence#part0': lic('Service License FZC.pdf', 'borrower', 'ALPHA ENTERPRISES (FZC)',
    {name: 'ALPHA ENTERPRISES (FZC)', legal_form: 'Free Zone Co. with Limited Liability', emirate: 'Sharjah', license_expiry_date: '08/12/2026'},
    [{name: 'Person One', entity_name: 'ALPHA ENTERPRISES (FZC)', shareholding_pct: 50, relationship_type: 'partner'},
     {name: 'Person Two', entity_name: 'ALPHA ENTERPRISES (FZC)', shareholding_pct: 50, relationship_type: 'partner'}]),
  'trade_licence#part1': lic('Trade license Alpha Technologies LLC.pdf', 'related', 'ALPHA TECHNOLOGIES L.L.C',
    {name: 'ALPHA TECHNOLOGIES L.L.C', legal_form: 'Limited Liability Company - Single Owner(LLC - SO)', emirate: 'Dubai', license_expiry_date: '05/09/2026'},
    [{name: 'ALPHA ENTERPRISES FZC', entity_name: 'ALPHA TECHNOLOGIES L.L.C', shareholding_pct: 100, relationship_type: 'Shares Owner'}]),
  'trade_licence#part2': lic('Branch licence.pdf', 'shared', 'ALPHA TECHNOLOGIES BRANCH OF ABU DHABI',
    {name: 'ALPHA TECHNOLOGIES - BRANCH OF ABU DHABI', legal_form: 'UAE Branch', emirate: 'Abu Dhabi'}, []),
  'mol#part0': {_file: 'Employee List - LLC.pdf', _fileId: 'm0', _party: 'related', _subject: 'ALPHA TECHNOLOGIES L.L.C',
                establishments: [{name: 'ALPHA TECHNOLOGIES L.L.C', employee_count: 46, relation: 'subject'}]},
  'proof_of_staff#part0': {_file: 'Employee list-FZC.pdf', _fileId: 'p0', _party: 'borrower', _subject: 'ALPHA ENTERPRISES (FZC)',
                establishments: [{name: 'ALPHA ENTERPRISES', employee_count: 9, relation: 'subject'}]},
};
load({structure: 'joint', borrowerName: 'ALPHA ENTERPRISES (FZC)', coBorrowerNames: 'CIF 2000002',
      guarantorNames: 'CIF 9067636', partyCifs: {cif2000002: '2000002', cif9067636: '9067636'}}, cifPack);
assert.strictEqual(run(`JSON.stringify(_rosterNames('coBorrowerNames'))`), '["ALPHA TECHNOLOGIES LLC"]');
assert.strictEqual(run(`state.rawExtractions['trade_licence#part1']._party`), 'coborrower');
assert.strictEqual(cell('profile!A60'), 'ALPHA TECHNOLOGIES LLC');
// The branch licence (tagged shared, not declared) does not seat as a co-borrower.
assert.strictEqual(cell('profile!A61'), null);
assert.strictEqual(cell('exposure_summary!C53'), 'Borrower: 9; Co-Borrower: 46');
// Constitution is a dropdown: left for the reviewer in phase 1 (UAT call 10 Nov).
assert.strictEqual(cell('profile!D59'), null);
assert.strictEqual(cell('profile!D60'), null);
// The co-borrower row reads its own CMR: relation since, industry, sector.
assert.strictEqual(cell('profile!H60'), '4-Apr-19');
assert.strictEqual(cell('industry!C67'), 'TRADE - TRADE');
assert.strictEqual(cell('industry!E67'), 'RT-AUTOMOTIVE');
// Ownership is split per company, each under a heading row that carries the name only.
assert.strictEqual(cell('ownership!A77'), 'ALPHA ENTERPRISES (FZC)');
assert.strictEqual(cell('ownership!C77'), null);
assert.strictEqual(cell('ownership!E78'), 0.5);
assert.strictEqual(cell('ownership!A80'), 'ALPHA TECHNOLOGIES LLC');
assert.strictEqual(cell('ownership!E81'), 1);
console.log('ok CIF-declared co-borrower seats its profile, headcount and ownership rows');

// ---- Nuwan: a named co-borrower whose manager also owns the borrower ---------------
// The roster string was iterated character by character, and a pack-wide dedupe
// folded the co-borrower's only listed person into the borrower's partner.
const namedPack = {
  'trade_licence#part0': lic('TL Borrower.pdf', 'borrower', 'BETA USED CARS TRADING LLC',
    {name: 'BETA USED CARS TRADING L.L.C', legal_form: 'Limited Liability Company(LLC)', emirate: 'Dubai', license_expiry_date: '01/09/2028'},
    [{name: 'OMAR ZED KAY', entity_name: 'BETA USED CARS TRADING L.L.C', shareholding_pct: 60, relationship_type: 'partner'},
     {name: 'SAM ZED KAY', entity_name: 'BETA USED CARS TRADING L.L.C', shareholding_pct: 40, relationship_type: 'partner'}]),
  'trade_licence#part1': lic('TL Co Borrower.pdf', 'coborrower', 'BETA MOTORS FZCO',
    {name: 'Beta Motors FZCO', legal_form: 'FZCO (Limited Liability)', emirate: 'Dubai', license_expiry_date: '28/11/2026'},
    [{name: 'Mr. Omar Zed Kay Al Emm', entity_name: 'Beta Motors FZCO', shareholding_pct: null, relationship_type: 'manager'}]),
  'la_prior#part0': {_file: 'PY LAF.xlsx', _fileId: 'l0', la_reference_no: 'ER/SME/2025/1',
    party_profiles: [{name: 'BETA USED CARS TRADING LLC', banking_relation_since: '12-Jan-23', borrowing_relation_since: 'Nov-23'},
                     {name: 'Beta Motors FZCO', banking_relation_since: '27-Nov-23', borrowing_relation_since: 'Dec-23',
                      effective_lob_since: 'Nov-10', activity_in_detail: 'Trading in new automobiles'}]},
};
load({structure: 'joint', borrowerName: 'BETA USED CARS TRADING LLC', coBorrowerNames: 'BETA MOTORS FZCO'}, namedPack);
assert.strictEqual(cell('ownership!A80'), 'BETA MOTORS FZCO');
// Its licence names only a manager: the heading stays, the manager is no holder (UAT 17 Nov, Salwa 3608679).
assert.ok(!/omar/i.test(String(cell('ownership!A81') || '')));
assert.strictEqual(cell('profile!D60'), null);   // a dropdown: the reviewer's in phase 1
// Co-borrower carry-overs from ITS row of the prior LA.
assert.strictEqual(cell('profile!H60'), '27-Nov-23');
assert.strictEqual(cell('profile!I60'), 'Dec-23');
assert.strictEqual(cell('industry!L67'), 'Nov-10');
assert.strictEqual(cell('industry!I67'), 'Trading in new automobiles');
console.log('ok named co-borrower keeps its own owners and prior-LA row');

// ---- Mustufa 4: the most recent licence decides the owners -------------------------
const histPack = {
  'trade_licence#part0': lic('COMMERCIAL LICENSE 2027.pdf', 'borrower', 'GAMMA FOODSTUFF TRADING LLC',
    {name: 'GAMMA FOODSTUFF TRADING L.L.C', legal_form: 'Limited Liability Company - Single Owner(LLC - SO)', license_expiry_date: '19/05/2027'},
    [{name: 'ONE OWNER', entity_name: 'GAMMA FOODSTUFF TRADING L.L.C', shareholding_pct: 100, relationship_type: 'Shares Owner'}]),
  'trade_licence#part1': lic('M O A.pdf', 'borrower', 'GAMMA FOODSTUFF TRADING LLC',
    {name: 'GAMMA FOODSTUFF TRADING LLC', legal_form: 'Limited Liability Company'},
    [{name: 'ONE OWNER', entity_name: 'GAMMA FOODSTUFF TRADING LLC', shareholding_pct: 49, relationship_type: 'partner'},
     {name: 'FORMER PARTNER', entity_name: 'GAMMA FOODSTUFF TRADING LLC', shareholding_pct: 51, relationship_type: 'partner'}]),
};
load({structure: 'borrower', borrowerName: 'GAMMA FOODSTUFF TRADING LLC'}, histPack);
assert.strictEqual(cell('ownership!E77'), 1);
assert.strictEqual(cell('ownership!A78'), null);
// A latest licence that prints no shareholding does not decide: the MOA stands.
histPack['trade_licence#part0'].partners = [{name: 'ONE OWNER', entity_name: 'GAMMA FOODSTUFF TRADING L.L.C', relationship_type: 'Manager'}];
load({structure: 'borrower', borrowerName: 'GAMMA FOODSTUFF TRADING LLC'}, histPack);
assert.ok(cell('ownership!A78'));
console.log('ok ownership follows the most recent licence that states shareholding');

// ---- constitution vocabulary -------------------------------------------------------
const con = s => run(`_xf(${JSON.stringify(s)}, 'constitution', null, {})`);
assert.strictEqual(con('FZE (Limited Liability)'), 'FZE');
assert.strictEqual(con('Free Zone Establishment with Limited Liability'), 'FZE');
assert.strictEqual(con('Free Zone Company With Limited Liability'), 'FZCO');
assert.strictEqual(con('ONE PERSON LIMITED LIABILITY COMPANY'), 'LLC');
assert.strictEqual(con('Sole Establishment'), 'Sole-proprietor');
assert.strictEqual(con('UAE Branch - Dubai'), null);
console.log('ok constitution maps the printed legal form onto the dropdown');
