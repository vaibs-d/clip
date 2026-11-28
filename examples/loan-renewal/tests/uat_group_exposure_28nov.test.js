// UAT 28 Nov: Group Exposure (LA rows 31-45). Made-up data.
// - CREL is split facility by facility like SME: security = the FSV of the securities the
//   structure sheet lists against the CREL limit, clean = limit less security (negative
//   where the FSV is above the limit, as the bank writes it: clean (2,300), security 14,800).
// - A loan's statement of account (SOA) is not one of the reports the table reads (the CMR,
//   else the customer exposure report): repaid auto loans with a fee balance on their SOAs
//   are no auto loan in the table or in Details on Group Exposure.
//   node tests/uat_group_exposure_28nov.test.js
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

function load(intake, exts, _opts){
  ctx.__i = intake; ctx.__e = exts;
  run(`state = {caseId: 'LA-1', cif: '9007889', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: '9007889'};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cell = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  let c = secCells(sec).find(x => x.addr === a); const v = cellValue(sec, c); return v ? v.v : null; })()`); };



const F = 'Structure_Sheet(2026_11_16_17_20_49)(Structure_Sheet).xlsx';
const sheet = {_file: F, _fileId: 'file_s1', _pages: 'rows 1-40', _party: 'borrower', customer_name: 'NOVA TRADING LLC',
  total_proposed_limit_aed: 17500000, facilities: [
    {limit_no: '1', name: 'Short Term Loan - (Local/Import)', proposed_limit_aed: 5000000, existing_limit_aed: 5000000, purpose: 'Advance payments to suppliers.'},
    {limit_no: '1a', name: 'Cheque Discounting', proposed_limit_aed: 2000000, existing_limit_aed: 2000000, purpose: 'Working capital.'},
    {limit_no: '2', name: 'Term Loan (One-off)', proposed_limit_aed: 12500000, existing_limit_aed: 0, purpose: 'To purchase warehouse.'}],
  security_items: [
    {security_type: 'Fixed Deposit lien AED 1,000,000', limits_covered: '1,1a', fsv_aed: 1000000, value_aed: 1000000, tangible_or_intangible: 'T'},
    {security_type: 'Continuing Personal Guarantee', limits_covered: 'All', fsv_aed: 'NA', value_aed: 'All Monies', tangible_or_intangible: 'I'},
    {security_type: 'First degree Mortgage over the property in the name of the co-borrower', limits_covered: '2', fsv_aed: 14800000, value_aed: 18500000, tangible_or_intangible: 'I'},
    {security_type: 'Assignment of Insurance Policy over the property', limits_covered: '2', fsv_aed: 'NA', value_aed: 12500000, tangible_or_intangible: 'I'}]};
load({borrowerName: 'Nova Trading LLC'}, {'structure#part0': sheet});
assert.strictEqual(cell('group_exposure!C35'), 14800, 'CREL security: the mortgage FSV listed against limit 2');
assert.strictEqual(cell('group_exposure!B35'), -2300, 'CREL clean: limit less security, negative as the bank writes it');
assert.strictEqual(cell('group_exposure!D35'), 12500);
assert.strictEqual(cell('group_exposure!B34'), 4000, 'SME clean unchanged: 5,000 less the FD');
assert.strictEqual(cell('group_exposure!C34'), 1000);
assert.strictEqual(cell('group_exposure!B37'), null, 'the warehouse loan is CREL, not a term loan');

// SOAs of repaid auto loans: no auto loan.
{
  const crm = {_file: 'CRM_Report_9007889_04082026.pdf', _party: 'borrower', cif: '9007889', customer_name: 'NOVA TRADING LLC',
    accounts: [{account_number: '0359007889001', account_type: 'CURRENT ACCOUNT', balance_aed: 120000, holder_cif: '9007889'}]};
  const soa = (no, rem) => ({_file: 'SOA_' + no + '_20260804.044826.pdf', _party: 'borrower', customer_name: 'NOVA TRADING LLC',
    accounts: [{account_number: no, account_type: 'AUTO CREDIT APPROVED', outstanding_aed: -210, balance_aed: -210}],
    loans: [{agreement_number: no, product: 'AUTO CREDIT APPROVED', amount_aed: 70000, outstanding_aed: -210, tenor_months: 36, remarks: rem}]});
  load({borrowerName: 'Nova Trading LLC'}, {'bank_exposure#part0': crm, 'bank_exposure#part1': soa('20111111', 'Loan fully serviced'),
       'bank_exposure#part2': soa('20222222', 'Balance as at statement date')});
  assert.strictEqual(cell('group_exposure!B40'), null);
  assert.strictEqual(cell('group_exposure!C40'), null);
  assert.ok(!/auto/i.test(String(cell('exposure_summary!C45') || '')), 'no auto loan in Details on Group Exposure');
  // The same loan on the CMR is still read.
  const cmr = {_file: 'BBG Customer Monitoring.pdf', _party: 'borrower', cif: '9007889', customer_name: 'NOVA TRADING LLC',
    loans: [{agreement_number: '20333333', product: 'AUTO CREDIT APPROVED', amount_aed: 90000, outstanding_aed: -54000, tenor_months: 48, remarks: 'REGULAR'}]};
  load({borrowerName: 'Nova Trading LLC'}, {'cmr#part0': cmr, 'bank_exposure#part1': soa('20111111', 'Loan fully serviced')});
  assert.strictEqual(cell('group_exposure!C40'), 54);
  assert.ok(/Auto Loan\/Finance: AED 54,000$/m.test(String(cell('exposure_summary!C45'))), cell('exposure_summary!C45'));
}
console.log('uat_group_exposure_28nov ok');
