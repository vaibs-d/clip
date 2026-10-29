// Facility Snapshot, Structure Proposed and CROPS off the structure sheet (UAT
// 26-27 Oct: Pradeep 8-9, Nuwan 3d/3e/3q, Lalitha 1/19/23, Mustufa 1/10). Runs
// the real browser mapping out of web/index.html on a made-up pack:
//   node tests/structure_snapshot.test.js
const fs = require('fs'), path = require('path'), assert = require('assert'), vm = require('vm');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');

// Just enough of a browser for the page script to load: every DOM call is a no-op.
function stub(){
  const f = function(){ return stub(); };
  return new Proxy(f, {get(t, k){
    if(k === Symbol.toPrimitive) return () => '';
    if(k === Symbol.iterator) return function*(){};
    if(k === 'then') return undefined;
    if(k === 'length') return 0;
    return stub();
  }, set(){ return true; }, apply(){ return stub(); }, construct(){ return stub(); }});
}
const store = {getItem: () => null, setItem(){}, removeItem(){}};
const ctx = {console, URL, URLSearchParams, Intl, TextEncoder, TextDecoder, atob, btoa,
  setTimeout: () => 0, clearTimeout(){}, setInterval: () => 0, clearInterval(){},
  document: stub(), localStorage: store, sessionStorage: store, navigator: {userAgent: 'node'},
  location: {search: '', hash: '', href: 'http://x/', pathname: '/'}, history: {replaceState(){}, pushState(){}},
  fetch: () => new Promise(() => {}), addEventListener(){}, requestAnimationFrame: () => 0,
  matchMedia: () => ({matches: false, addEventListener(){}}), performance: {now: () => Date.now()},
  MutationObserver: function(){ return {observe(){}}; }, ResizeObserver: function(){ return {observe(){}}; },
  IntersectionObserver: function(){ return {observe(){}}; }, getComputedStyle: () => stub(),
  Event: function(){}, CustomEvent: function(){}, HTMLElement: function(){}, Node: function(){}, Blob: function(){}};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(script + '\n;globalThis.__get = n => eval(n);', ctx);
const g = ctx.__get;

// ---- which prior-LA file is this cycle's own ---------------------------------
const isCur = g('_laIsThisCycle'), cyc = g('_laCycleDate');
const oct = cyc('22-Oct-2026');
assert.strictEqual(isCur(['PM/JULY/2026/0100'], '31-Jul-27', oct), false, 'a July LA is the prior LA of an October review');
assert.strictEqual(isCur(['ER/SME/2026/0700'], '30-Oct-26', oct), false, 'limits expiring now are the ones being renewed');
assert.strictEqual(isCur(['ER/SME/2025/0500'], null, oct), false);
assert.strictEqual(isCur(['PM/OCT/2026/0900'], '31-Oct-27', oct), true, "this month's LA is this cycle's");
assert.strictEqual(isCur(['ER/SME/2026/0900'], null, oct), true, 'no month, no expiry: the year rule stands');

// ---- a made-up pack ------------------------------------------------------------
const NEW = 'Structure_Sheet(2026_10_22_17_50_10)(Structure_Sheet).xlsx';
const OLD = 'Structure_Sheet(2026_10_22_10_30_47)(Structure_Sheet).xlsx';
const fac = (no, usage, name, ex, pr) => ({limit_no: no, usage, name, existing_limit_aed: ex, proposed_limit_aed: pr});
const exts = {
  // The newer version has the LOWER part number: version order is the file stamp.
  'structure#part2': {_file: NEW, _fileId: 'f_new', _party: 'borrower', _subject: 'ACME TRADING LLC',
    cif: 1234567, customer_name: 'ACME TRADING LLC', structure_date: '22-Oct-2026',
    total_proposed_limit_aed: 2150000, proposed_security_aed: 500000, processing_fees_aed: 21000,
    _quotes: {proposed_security_aed: 'TOTAL\t\t500,000.00\t\t400,000.00'},
    facilities: [fac('1', 'Outer', 'Short Term Loan - (Local/Import)', 1500000, 2000000),
                 fac('1a', 'Inner', 'Letter of Credit (Sight) (Imports)', 1000000, 1000000),
                 fac('2', 'Outer', 'Corporate Credit Card', 100000, 100000),
                 fac('3', 'Outer', 'Letters of Guarantee CAC Backed', 30000, 50000)]},
  'structure#part5': {_file: OLD, _fileId: 'f_old', _party: 'borrower', _subject: 'ACME TRADING LLC',
    cif: 1234567, customer_name: 'ACME TRADING LLC', structure_date: '22-Oct-2026',
    total_proposed_limit_aed: 1650000, proposed_security_aed: 450000, processing_fees_aed: 15750,
    facilities: [fac('1', 'Outer', 'Short Term Loan - (Local/Import)', 1500000, 1500000),
                 fac('2', 'Outer', 'Corporate Credit Card', 100000, 150000)]},
  // Another customer's sheet, newest of all: never this case's.
  'structure#part7': {_file: 'Structure_Sheet(2026_10_27_09_00_00)(Structure_Sheet).xlsx', _fileId: 'f_other',
    _party: 'borrower', cif: 7654321, customer_name: 'OTHER CONTRACTING LLC', total_proposed_limit_aed: 9000000,
    facilities: [fac('1', 'Outer', 'Short Term Loan - (Local/Import)', 9000000, 9000000)]},
  'la_prior#part0': {_file: 'LA.xlsx', _fileId: 'f_py', la_reference_no: 'PM/JULY/2026/0100',
    approved_security_aed: 300000, approved_clean_exposure_aed: 1300000, current_expiry_date: '31-Jul-27'},
  'other_bank_fol#part0': {_file: 'DSA.pdf', _fileId: 'f_dsa', _party: 'borrower',
    bank_summaries: [{bank_name: 'Dubai Islamic Bank PJSC', facility_types: 'Deferred Sale Agreement', overall_limit_aed: 900000}],
    term_loans: [{bank_name: 'Dubai Islamic Bank PJSC', loan_type: 'Deferred Sale Agreement', sanctioned_amount_aed: 900000}]},
  'other_bank_fol#part1': {_file: 'ADCB.pdf', _fileId: 'f_adcb', _party: 'borrower',
    bank_summaries: [{bank_name: 'Abu Dhabi Commercial Bank PJSC', facility_types: 'PIF', overall_limit_aed: 2500000}],
    facilities: [{bank_name: 'Abu Dhabi Commercial Bank PJSC', facility_type: 'Invoice Financing', limit_aed: 2500000}]},
};
vm.runInContext(`state = {cif: '1234567', caseId: 'LA-1234567', uploaded: {}, filenames: {}, sizes: {}, fileIds: {},
  filesByName: {}, extractions: {}, rawExtractions: {}, extractionsLoaded: true};
  flow = {edits: {}, intake: {}, quiz: null};`, ctx);
g('applyExtractions')(JSON.parse(JSON.stringify(exts)));
const LA = g('LA_SECTIONS'), secCells = g('secCells'), cellValue = g('cellValue');
const val = (k, a) => { const s = LA.find(x => x.k === k); const c = secCells(s).find(x => x.addr === a); return c ? cellValue(s, c) : {}; };
const v = (k, a) => val(k, a).v;

// Facility Snapshot. E25 is the template's =F25+G25 and gives back the Total
// Sought, the credit card included (Lalitha 1, Nuwan 3d).
assert.strictEqual(LA.find(s => s.k === 'facility_snapshot').it.find(i => i.a === 'E25').fx, '=F25+G25');
assert.strictEqual(v('facility_snapshot', 'F25'), 400000, 'FSV total of the security block, not its Value total');
assert.strictEqual(v('facility_snapshot', 'G25'), 1750000);
assert.strictEqual(v('facility_snapshot', 'E25'), 2150000);
assert.ok(/less the Proposed Security/.test(val('facility_snapshot', 'G25').note), 'the composed clean figure says how');
// The prior LA approved in July is last cycle's LA for an October review (Mustufa 1).
assert.strictEqual(v('facility_snapshot', 'B25'), 300000);
assert.strictEqual(v('facility_snapshot', 'C25'), 1300000);

// Structure Proposed: the newest version only, numbered as the sheet numbers it.
assert.deepStrictEqual([284, 285, 286, 287, 288].map(r => v('structure_proposed', 'A' + r) || null), ['1', '1a', '2', '3', null]);
assert.strictEqual(v('structure_proposed', 'D284'), 2000);
assert.strictEqual(v('structure_proposed', 'D285'), -1000);
assert.ok(/17_50_10/.test(String((val('structure_proposed', 'B284').cite || {}).file)), 'cites the newest version');

// CROPS: the working-capital limit only; the printed fee net of VAT (Lalitha 23, Nuwan 3q).
assert.strictEqual(v('crops', 'D337'), 2000000);
assert.strictEqual(v('crops', 'F337'), 20000);
assert.strictEqual(Math.round(v('crops', 'I337')), 21000);

// Other banks: a loan-only letter fills the Term Loans block alone (Mustufa 10).
const banks = [198, 199, 200].map(r => v('other_bank_facilities', 'A' + r)).filter(Boolean);
assert.strictEqual(banks.length, 1);
assert.ok(!/Dubai Islamic/i.test(banks[0]));
assert.ok(/Dubai Islamic|DIB/i.test(String(v('other_bank_term_loans', 'A212'))));

console.log('ok structure_snapshot: snapshot, structure proposed, CROPS fee, prior-LA cycle, other-bank blocks');
