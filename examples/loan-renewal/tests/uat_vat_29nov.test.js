// UAT 16-25 Nov, VAT block (Other Quantitative Info - B. Value Added Tax, E146:H149):
// monthly returns are added up into quarters; a payment receipt with a worded period dates
// its return and is never a quarter of its own; the Paid-on cell opens the receipt.
//   node tests/uat_vat_29nov.test.js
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
function load(exts){
  ctx.__e = exts;
  run(`state = {caseId: 'LA-1', cif: '1000001', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: {borrowerName: 'SAMPLE TRADING LLC'}, declaredName: 'SAMPLE TRADING LLC', declaredCif: '1000001'};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const hit = a => { ctx.__a = a; return JSON.parse(run(`(() => { const sec = LA_SECTIONS.find(x => x.k === 'vat');
  const v = cellValue(sec, secCells(sec).find(x => x.addr === __a)) || {};
  return JSON.stringify({v: v.v == null ? null : v.v, file: v.cite ? v.cite.file : null, note: v.note || ''}); })()`)); };
const val = a => hit(a).v;

// 1. Monthly returns are added into the calendar quarters they fall in; a quarter the
//    pack holds two months of covers those two and says so (UAT 16 Nov; 24 Nov).
const months = [['01/04/2026 - 30/04/2026', 100000.10, 1000.01], ['01/05/2026 - 31/05/2026', 200000.20, -500.5],
                ['01/06/2026 - 30/06/2026', 300000.30, 2000], ['01/07/2026 - 31/07/2026', 400000, 3000],
                ['01/08/2026 - 31/08/2026', 500000, 4000.25]];
const mx = {};
months.forEach(([period, s, t], i) => { mx['vat_returns#part' + i] = {_file: 'month' + i + '.pdf',
  quarters: [{period, sales_aed: s, payable_tax_aed: t, paid_on: i === 4 ? '28/09/2026' : null}]}; });
load(mx);
assert.strictEqual(val('E146'), '01/04/2026 - 30/06/2026');
assert.strictEqual(val('F146'), 600000.6);
assert.strictEqual(val('G146'), 2499.51);
assert.ok(/added up: 100,000.10 \(Apr 2026\) \+ 200,000.20 \(May 2026\) \+ 300,000.30 \(Jun 2026\) = 600,000.60/.test(hit('F146').note));
assert.strictEqual(val('E147'), '01/07/2026 - 31/08/2026');
assert.strictEqual(val('F147'), 900000);
assert.ok(/Only 2 of the quarter's 3 monthly returns/.test(hit('E147').note), 'a short quarter is flagged');
assert.ok(/not padded/.test(hit('F147').note));
assert.strictEqual(val('H147'), '28-Sep-26');
assert.strictEqual(hit('H147').file, 'month4.pdf');
assert.strictEqual(val('E148'), null, 'two quarters, not five months');

// 2. A receipt whose period is worded and which prints no sales only dates the return
//    with its tax; it is never a quarter (UAT 17 Nov; 26 Oct ruling). 3. The paid-on
//    cell cites that receipt, the other cells the return (UAT 25 Nov).
const q = (period, s, t) => ({period, sales_aed: s, payable_tax_aed: t, paid_on: null});
load({
  'vat_returns#part0': {_file: 'return1.pdf', quarters: [q('01/09/2025 - 30/11/2025', 1000000, 50000.5)]},
  'vat_returns#part1': {_file: 'return2.pdf', quarters: [q('01/12/2025 - 28/02/2026', 1100000, 55000.25)]},
  'vat_returns#part2': {_file: 'return3.pdf', quarters: [q('01/03/2026 - 31/05/2026', 1200000, 60000)]},
  'vat_returns#part3': {_file: 'return4.pdf', quarters: [q('01/06/2026 - 31/08/2026', 1300000, 65000.75)]},
  'vat_returns#part4': {_file: 'receipt1.pdf', quarters: [{period: 'JUNE TO AUG 2026', sales_aed: null, payable_tax_aed: 65000.75, paid_on: '23/09/2026'}]},
  'vat_returns#part5': {_file: 'receipt2.pdf', quarters: [{period: 'FOR SEPT TO NOV FTA TAX PAYMENT', sales_aed: null, payable_tax_aed: 50000.5, paid_on: '2025-12-24'}]},
});
assert.deepStrictEqual(['E146', 'E147', 'E148', 'E149'].map(val),
  ['01/09/2025 - 30/11/2025', '01/12/2025 - 28/02/2026', '01/03/2026 - 31/05/2026', '01/06/2026 - 31/08/2026']);
assert.strictEqual(val('H146'), '24-Dec-25');
assert.strictEqual(val('H149'), '23-Sep-26');
assert.strictEqual(val('H147'), null);
assert.strictEqual(hit('H146').file, 'receipt2.pdf');
assert.strictEqual(hit('H149').file, 'receipt1.pdf');
assert.strictEqual(hit('G149').file, 'return4.pdf');
assert.strictEqual(hit('F149').file, 'return4.pdf');

// A receipt for a slightly different amount dates the return its worded period names;
// the tax cell keeps the return's own figure and cite.
load({
  'vat_returns#part0': {_file: 'return.pdf', quarters: [q('01/10/2025 - 31/12/2025', 900000, 46142.85)]},
  'vat_returns#part1': {_file: 'receipt.pdf', quarters: [{period: 'Stagger 3 Period 3 - Oct 2025 to Dec 2025', sales_aed: null, payable_tax_aed: 46176, paid_on: 'Jan 22, 2026'}]},
});
assert.strictEqual(val('E146'), '01/10/2025 - 31/12/2025');
assert.strictEqual(val('G146'), 46142.85);
assert.strictEqual(hit('G146').file, 'return.pdf');
assert.strictEqual(hit('H146').file, 'receipt.pdf');
assert.strictEqual(val('E147'), null, 'the receipt is no quarter of its own');

console.log('uat_vat_29nov: ok');
