// UAT 25 Nov (Pradeep, row 2): FYE'24 Sales taken from the previous LA though the corporate tax return
// states it. The return comes first (UAT 24 Nov ruling), matched on the year its period ENDS - not on
// "2024" appearing somewhere in the period text.  node tests/uat_ct_period_end_29nov.test.js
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
const ct = (file, period, sales, np, more) => Object.assign({_file: file, _fileId: file, _party: 'borrower', _subject: 'NOVA LLC',
  trn: '100000000000003', tax_period: period, sales_aed: sales == null ? null : String(sales), net_profit_aed: np == null ? null : String(np)}, more || {});
const prior = {_file: 'LA last.xlsm', _fileId: 'LA last.xlsm', _pages: 'sheet LA', _party: 'borrower', la_reference_no: 'ER/SME/2025/101',
  financial_highlights: [{period: "FYE'23", revenues_aed: 31000000, net_profit_margin_pct: 4},
                         {period: "FYE'24", revenues_aed: 39000000, net_profit_margin_pct: 5}]};
const st = {customer_name: 'NOVA LLC', _file: 'Structure_Sheet(2026_11_05_10_00_00).xlsx', _party: 'borrower', structure_date: '05-Nov-2026'};
const B88 = () => cell('financial_highlights!B88');

// 1. The return's P&L column reads "Current Period"; its own cover says the tax year ends Dec-2024.
load({borrowerName: 'NOVA LLC'}, {'structure#part0': st, 'la_prior#part0': prior,
  'corporate_tax#part0': ct('CT return.pdf', 'Tax Year End Dec-2024', null, null),
  'corporate_tax#part1': ct('CT return.pdf', 'Current Period', 41250000, 2100000)});
assert.strictEqual(B88(), 41250);

// 2. No year on any part: the period in the return's file name.
load({borrowerName: 'NOVA LLC'}, {'structure#part0': st, 'la_prior#part0': prior,
  'corporate_tax#part0': ct('corporate tax 01-01-2024 to 31-12-2024.pdf', 'Current Period', 41250000, 2100000)});
assert.strictEqual(B88(), 41250);

// 3. A return for April 2024 - March 2025 ends in 2025: it is not FYE'24, so the previous LA answers.
load({borrowerName: 'NOVA LLC'}, {'structure#part0': st, 'la_prior#part0': prior,
  'corporate_tax#part0': ct('CT return.pdf', '01/04/2024 - 31/03/2025', 52000000, 2600000)});
assert.strictEqual(B88(), 39000);

// 4. A comparative column carries no year of its own: not this return's figure.
load({borrowerName: 'NOVA LLC'}, {'structure#part0': st, 'la_prior#part0': prior,
  'corporate_tax#part0': ct('CT return.pdf', 'Tax Year End Dec-2025', null, null),
  'corporate_tax#part1': ct('CT return.pdf', 'Prior Period', 40000000, 2000000)});
assert.strictEqual(B88(), 39000);

// 5. Stated plainly: unchanged.
load({borrowerName: 'NOVA LLC'}, {'structure#part0': st, 'la_prior#part0': prior,
  'corporate_tax#part0': ct('CT return.pdf', 'Tax Year End Dec-2024', 41250000, 2100000)});
assert.strictEqual(B88(), 41250);
console.log('uat_ct_period_end_29nov ok');
