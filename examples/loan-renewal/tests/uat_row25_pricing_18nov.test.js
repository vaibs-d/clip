// UAT 12 Nov (Zafira 0978989, Anith 2936088), 27 Oct (Lalitha 2): LA row 25 pricing.
// K25 Pricing Proposed = the structure sheet's main working-capital (TWC) line, not its first row.
// I25 Pricing Current = the previous year LA's own pricing, never a placeholder or the structure sheet.
// Synthetic data only.  node tests/uat_row25_pricing_18nov.test.js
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

const intake = {borrowerName: 'ALPHA TOOLS TRADING LLC', priorLa: 'yes', laType: 'financial', structure: 'borrower'};
const OD = '2% per annum over the highest interest rate payable on fixed deposits under lien';
const STL = '4% per annum below SME Prime Rate or as varied by notice';
const TL = '0.75% per annum above SME Prime Rate';
const sheet = facilities => ({_file: 'Structure_Sheet(2026_11_10_10_00_00)(Structure_Sheet).xlsx', _fileId: 'f-st', _party: 'borrower',
  _subject: 'ALPHA TOOLS TRADING LLC', _pages: 'p1-1', customer_name: 'ALPHA TOOLS TRADING LLC', structure_date: '10-Nov-2026', facilities});
const fac = (limit_no, name, proposed_limit_aed, pricing, purpose) => ({limit_no, name, proposed_limit_aed, existing_limit_aed: proposed_limit_aed, pricing, purpose: purpose || 'For Working capital requirements.'});
const pla = (file, ref, pricing, ev, extra) => Object.assign({_file: file, _fileId: file, _party: 'borrower', _subject: 'ALPHA TOOLS TRADING LLC',
  _pages: 'sheet X', la_reference_no: ref, pricing_current: pricing, _evidence: {pricing_current: ev}, _quotes: {}}, extra || {});
const PY = 'ALPHA-LA-2025.xlsm', CY = 'ALPHA-LA-2026-working.xlsx';

// 1. An FD-backed overdraft listed first, then the STL with its inner lines, then a term loan:
//    K25 is the STL's pricing (it was the overdraft's). I25 is the prior LA's Assessment Note
//    working-capital rate; the placeholder and the structure header's bare base rate are skipped.
const st1 = sheet([fac('1', 'Overdraft', 200000, OD), fac('2', 'Short Term Loan - (Local/Import)', 4200000, STL),
  fac('2a', 'Letter of Credit (Sight) (Imports)', 4200000, null), fac('2b', 'Loan Against Trust Receipt (Import)', 4200000, STL),
  fac('3', 'Term Loan (One-off)', 400000, TL)]);
load(intake, {'structure#part0': st1,
  'la_prior#part0': pla(PY, 'ER/SME/2025/100', 'Refer Structure Sheet', 'CAM sheet > RAK Bank Limits > Proposed > Interest rate (W.C)'),
  'la_prior#part1': pla(PY, 'ER/SME/2025/100', 'SME Prime Rate', 'Structure and security sheet header: ROI field'),
  'la_prior#part2': pla(PY, 'ER/SME/2025/100', '3.5% per annum below SME Prime Rate', 'Assessment Note > RAK Bank Limits > Proposed > Interest rate (W.C)')}, '1000001');
assert.strictEqual(cell('facility_snapshot!K25'), STL);
assert.strictEqual(cell('facility_snapshot!I25'), '3.5% per annum below SME Prime Rate');

// 2. The largest TWC outer line prints no rate: its first inner sub-limit's rate. The Facility
//    Snapshot's Pricing Proposed outranks the ROA rate read first.
const st2 = sheet([fac('1', 'Overdraft', 300000, '3% per annum above EIBOR'), fac('2', 'Short Term Loan - (Local)', 5000000, null),
  fac('2a', 'Loan Against Invoices', 3000000, '5% per annum below SME Prime Rate')]);
load(intake, {'structure#part0': st2,
  'la_prior#part0': pla(PY, 'ER/SME/2025/100', '12.50%', 'ROA sheet > STL > Int./Com. Rate'),
  'la_prior#part1': pla(PY, 'ER/SME/2025/100', '4.5% per annum below SME Prime Rate', 'Cover Summary > FACILITY SNAPSHOT > Pricing Proposed column')}, '1000001');
assert.strictEqual(cell('facility_snapshot!K25'), '5% per annum below SME Prime Rate');
assert.strictEqual(cell('facility_snapshot!I25'), '4.5% per annum below SME Prime Rate');

// 3. The prior LA prints only a placeholder and an ROA rate; this cycle's working LA prints
//    last cycle's pricing in its own Pricing Current column: that is taken over the ROA rate.
load(intake, {'structure#part0': st1,
  'la_prior#part0': pla(PY, 'ER/SME/2025/100', 'Refer Structure Sheet', 'CAM sheet > RAK Bank Limits > Proposed > Interest rate (W.C)'),
  'la_prior#part1': pla(PY, 'ER/SME/2025/100', '12.50%', 'ROA sheet > STL > Int./Com. Rate'),
  'la_prior#part2': pla(CY, 'ER/SME/2026/900', '4% per annum below SME Prime Rate', 'Cover Summary > FACILITY SNAPSHOT > Pricing Proposed column',
    {current_expiry_date: '31-Oct-27', snapshot_pricing_current: '5% per annum below SME Prime Rate'})}, '1000001');
assert.strictEqual(cell('facility_snapshot!I25'), '5% per annum below SME Prime Rate');

// 4. Nothing but placeholders: blank, never the structure sheet's pricing.
load(intake, {'structure#part0': st1,
  'la_prior#part0': pla(PY, 'ER/SME/2025/100', 'As per structure sheet', 'CAM sheet > Interest rate (W.C)'),
  'la_prior#part1': pla(PY, 'ER/SME/2025/100', 'SME Prime Rate', 'Structure and security sheet header: ROI field')}, '1000001');
assert.strictEqual(cell('facility_snapshot!I25'), null);
assert.strictEqual(cell('facility_snapshot!K25'), STL);

console.log('uat_row25_pricing_18nov: ok');
