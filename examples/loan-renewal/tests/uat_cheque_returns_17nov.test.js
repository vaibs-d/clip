// UAT 17 Nov (Salwa 3027076 / 2896127): with no SAS, Perfios' own Bounced Inward Analysis decides the
// inward returns - technical ones are not conduct, and a raw statement's RETURNED CHEQUE debit (a
// deposit bouncing) never lists as inward.  node tests/uat_cheque_returns_17nov.test.js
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
function load(intake, exts, opts){
  ctx.__i = intake; ctx.__e = exts;
  run(`state = {caseId: 'LA-1', cif: '9007889', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: '9007889'};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cell = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  let c = secCells(sec).find(x => x.addr === a); const v = cellValue(sec, c); return v ? v.v : null; })()`); };
const cellHtml = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  return _xlCellHtml(sec, secCells(sec).find(x => x.addr === a)); })()`); };


const months = ['2025-08','2025-09','2025-10','2025-11','2025-12','2026-01','2026-02','2026-03','2026-04','2026-05','2026-06','2026-07']
  .map(m => ({month: m, inward_count: 0, inward_amount: 0}));
months[6] = Object.assign({}, months[6], {inward_count: 1, inward_amount: 5000});                         // technical
months[10] = Object.assign({}, months[10], {inward_count: 1, inward_amount: 7000, inward_nontech_count: 1, inward_nontech_amount: 7000});
const perfios = {_file: 'PERF123.xlsx', _party: 'borrower', _pages: 'sheet Analysis',
  _account_performance: {source: 'perfios', accounts: [{bank: 'RAKBANK, UAE', account_no: '01', inward_nontech_read: true, months,
    inward_returns_detail: [{date: '2026-02-11', amount: 5000, reason: 'Technical'}, {date: '2026-06-16', amount: 7000, reason: 'Non-Technical'}]}]},
  conduct_by_bank: [{bank_name: 'RAKBANK, UAE', months_covered: 12, period_from: '2025-08-01', period_to: '2026-07-31',
    credit_turnover_aed: 12000000, inward_returns_count: 2, inward_returns_amount_aed: 12000, outward_returns_count: 3, outward_returns_amount_aed: 30000}],
  inward_return_detail: [{instrument_type: 'Cheque', amount_aed: 5000}, {instrument_type: 'Cheque', amount_aed: 7000}]};
const rawStmt = {_file: 'RAK 0001 Report.xlsx', _party: 'borrower', _pages: 'sheet StatementReaderReport rows 1-300',
  conduct_by_bank: [{bank_name: 'RAKBANK', months_covered: 3, period_from: '2025-08-01', period_to: '2025-10-31', inward_returns_count: 1, inward_returns_amount_aed: 9100}],
  inward_return_detail: [{instrument_type: 'RETURNED CHEQUE', return_date: '2025-09-15', cheque_number: '000072', amount_aed: 9100}]};
const intake = {laType: 'nonfinancial', structure: 'borrower', borrowerName: 'TEST TRADING LLC', productNature: 'conventional'};
load(intake, {'bank_statement#part0': perfios, 'bank_statement#part1': rawStmt});
assert.strictEqual(cell('banking_conduct_12m!D97'), 1, 'only the non-technical inward return counts');
assert.strictEqual(cell('banking_conduct_12m!E97'), 7, 'its amount, AED 000');
assert.strictEqual(cell('banking_conduct_12m!H97'), 3, 'outward count unchanged');
assert.strictEqual(cell('inward_return_detail!D132'), 7000, 'the non-technical return lists');
assert.ok(cell('inward_return_detail!D133') == null, 'neither the technical return nor the raw deposit bounce lists');
// Perfios read no inward return at all: NIL, not the raw statement's deposit bounce.
const none = JSON.parse(JSON.stringify(perfios));
none._account_performance.accounts[0].months = months.map(m => ({month: m.month, inward_count: 0, inward_amount: 0}));
none._account_performance.accounts[0].inward_returns_detail = [];
none.conduct_by_bank[0].inward_returns_count = 0; none.conduct_by_bank[0].inward_returns_amount_aed = 0; none.inward_return_detail = [];
load(intake, {'bank_statement#part0': none, 'bank_statement#part1': rawStmt});
assert.strictEqual(cell('banking_conduct_12m!D97'), 0);
assert.ok(cell('inward_return_detail!C132') == null, 'deposit bounce off a raw statement is not an inward return');
console.log('uat_cheque_returns_17nov: ok');
