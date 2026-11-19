// UAT 16-17 Nov (Pradeep 9011441, Ruwani 3607164, Nuwan 2901941): every declared co-borrower
// seats its own Profile row with its own CIF, a co-borrower sharing the borrower's name told apart by
// party and CIF, and its partners make their own Ownership block.  node tests/uat_cob_rows_17nov.test.js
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
const lic = (file, party, subject, name, emirate, issued, partners) => ({_file: file, _fileId: file, _party: party, _subject: subject, _pages: 'p1-1',
  entities: [{name, emirate, license_issue_date: issued, trade_license_number: String(issued).replace(/\D/g, ''), legal_form: 'Limited Liability Company'}],
  partners: (partners || []).map(([n, pct]) => ({name: n, entity_name: name, shareholding_pct: pct, nationality: 'Jordan'}))});
const cmr = (file, party, subject, cif, name, opened) => ({_file: file, _fileId: file, _party: party, _subject: subject, _pages: 'p1-1',
  cif, customer_name: name, cif_opened_date: opened});

// 1. A co-borrower with the borrower's very name (Sharjah borrower, Dubai co-borrower),
//    and a second co-borrower whose CMR prints a status suffix after its name.
load({borrowerName: 'Alpha Lamps Trading L.L.C', structure: 'joint',
      coBorrowerNames: 'Alpha Lamps Trading L.L.C; Beta Lights Trading L.L.C',
      partyCifs: {alphalampstrading: '9625640', betalightstrading: '1000003'}}, {
  'trade_licence#part0': lic('Borrower - Alpha Sharjah - Trade License.pdf', 'borrower', 'Alpha Lamps Trading L.L.C',
                             'ALPHA LAMPS TRADING  L.L.C', 'Sharjah', '2005-05-01', [['Omar Test Partner', 60], ['Sami Test Partner', 40]]),
  'trade_licence#part1': lic('Co Borrower - Alpha Dubai - Trade License.pdf', 'borrower', 'Alpha Lamps Trading L.L.C',
                             'ALPHA LAMPS TRADING L.L.C', 'Dubai', '2011-01-10', [['Omar Test Partner', 100]]),
  'trade_licence#part2': lic('Co Borrower - Beta - Trade License.pdf', 'coborrower', 'Beta Lights Trading L.L.C',
                             'BETA LIGHTS TRADING L.L.C', 'Dubai', '2017-09-12', [['Sami Test Partner', 100]]),
  'cmr#part0': cmr('BBG CMR 1000001.docx', 'borrower', 'Alpha Lamps Trading LLC', '1000001', 'ALPHA LAMPS TRADING LLC', '23-08-2017'),
  'cmr#part1': cmr('BBG CMR 9625640.docx', 'borrower', 'Alpha Lamps Trading LLC', '9625640', 'ALPHA LAMPS TRADING LLC', '30-09-2018'),
  'cmr#part2': cmr('BBG CMR 1000003.docx', 'coborrower', 'Beta Lights Trading LLC', '1000003', 'BETA LIGHTS TRADING LLC UNSGN', '30-09-2019'),
  'bank_exposure#part0': Object.assign(cmr('CRM 1000001.pdf', 'borrower', 'Alpha Lamps Trading LLC', '1000001', 'ALPHA LAMPS TRADING LLC'),
    {related_parties: [{name: 'ALPHA LAMPS TRADING LLC', cif: '1000001'}]}),
  // Last year's LA: one value the read took off the co-borrower's line, and each party's own line.
  'la_prior#part0': {_file: 'PY LA.xlsm', _fileId: 'py', _party: 'borrower', _subject: 'Alpha Lamps Trading L.L.C', _pages: 'sheet LA',
    banking_relation_since: '30-Sep-18', party_profiles: [
      {name: 'ALPHA ELEC WARE TR LLC', cif: '1000001', role: 'Borrower', banking_relation_since: '18-Sep-17', borrowing_relation_since: '18/09/2017'},
      {name: 'ALPHA LAMPS TRADING LLC (ALT)', cif: '9625640', role: 'Co-borrower', banking_relation_since: '30-Sep-18', borrowing_relation_since: '18/10/2024'}]},
}, '1000001');
const row = r => ['A', 'C', 'E', 'G', 'H', 'L'].map(c => cell('profile!' + c + r));
// H59 is the borrower's own CMR (by the case CIF) first since UAT 19 Nov (Pradeep, LA-9502116);
// never the namesake's 30-Sep-18.
assert.deepStrictEqual(row(59), ['ALPHA LAMPS TRADING LLC', '1000001', 'Sharjah', cell('profile!G59'), '23-Aug-17', 'Borrower']);
assert.ok(/2005/.test(String(cell('profile!G59'))) || /May-05/.test(String(cell('profile!G59'))), 'G59 the Sharjah licence: ' + cell('profile!G59'));
assert.strictEqual(cell('profile!A60'), 'ALPHA LAMPS TRADING LLC');
assert.strictEqual(cell('profile!C60'), '9625640', 'the namesake co-borrower takes its declared CIF, not the borrower\'s');
assert.strictEqual(cell('profile!E60'), 'Dubai');
assert.ok(/Jan-11/.test(String(cell('profile!G60'))), 'G60 the Dubai licence: ' + cell('profile!G60'));
assert.strictEqual(cell('profile!H60'), '30-Sep-18');
assert.strictEqual(cell('profile!A61'), 'BETA LIGHTS TRADING LLC', 'a CMR name with a status suffix does not unseat the declared co-borrower');
assert.strictEqual(cell('profile!C61'), '1000003');
assert.strictEqual(cell('profile!L61'), 'Co-borrower');
assert.strictEqual(cell('profile!I59'), '18-Sep-17', 'I59 the borrower\'s own line of last year\'s LA');
// Three Ownership blocks: the borrower's, its namesake co-borrower's, the second co-borrower's.
const heads = [77, 78, 79, 80, 81, 82, 83, 84, 85].map(r => cell('ownership!A' + r));
assert.deepStrictEqual(heads.filter(Boolean), ['Alpha Lamps Trading L.L.C', 'Omar Test Partner', 'Sami Test Partner',
  'Alpha Lamps Trading L.L.C', 'Omar Test Partner', 'Beta Lights Trading L.L.C', 'Sami Test Partner']);
console.log('uat_cob_rows same-name co-borrower ok');

// 2. A co-borrower that is the borrower's own branch: the exposure print lists it under
//    the borrower's CIF; the Declare step's CIF stands, and its date is its own CMR's.
load({borrowerName: 'Gamma Print Trading L L C', structure: 'joint',
      coBorrowerNames: 'GAMMA PRINT TRADING LLC - BRANCH OF ABU DHABI 1',
      partyCifs: {gammaprinttradingbranchabudhabi1: '2000002'}}, {
  'trade_licence#part0': lic('TL borrower.pdf', 'borrower', 'Gamma Print Trading L L C', 'GAMMA PRINT TRADING L L C', 'Sharjah', '2022-09-08'),
  'trade_licence#part1': lic('TL branch.pdf', 'coborrower', 'GAMMA PRINT TRADING LLC - BRANCH OF ABU DHABI 1',
                             'GAMMA PRINT TRADING LLC - BRANCH OF ABU DHABI 1', 'Abu Dhabi', '2023-11-06'),
  'cmr#part0': cmr('CMR 2000001.docx', 'borrower', 'Gamma Print Trading L L C', '2000001', 'GAMMA PRINT TRADING L L C', '15-09-2025'),
  'cmr#part1': cmr('CMR 2000002.docx', 'coborrower', 'GAMMA PRINT TRADING LLC - BRANCH OF ABU DHABI 1', '2000002', 'GAMMA PRINT TRADING LLC - BRANCH OF ABU DHABI 1', '17-09-2025'),
  'bank_exposure#part0': Object.assign(cmr('CRM 2000001.pdf', 'borrower', 'Gamma Print Trading L L C', '2000001', 'GAMMA PRINT TRADING L L C'),
    {related_parties: [{name: 'GAMMA PRINT TRADING LLC - BRANCH OF ABU DHABI 1', cif: '2000001'}]}),
}, '2000001');
assert.strictEqual(cell('profile!C60'), '2000002', 'C60 is the branch\'s declared CIF, not the borrower\'s');
assert.strictEqual(cell('profile!H60'), '17-Sep-25', 'H60 the branch\'s own CIF date');
console.log('uat_cob_rows branch co-borrower ok');
