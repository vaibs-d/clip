// Other Quantitative Info - C. Receivables (UAT 28 Nov): a pack with several ageing
// schedules (a co-borrower's file, a branch's, a second sheet) puts ONE schedule in the
// block - the borrower's own - with its total right after its buckets, and names the
// others in the note. Made-up data.
//   node tests/uat_receivables_28nov.test.js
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
function load(intake, exts, _opts){
  ctx.__i = intake; ctx.__e = exts;
  run(`state = {caseId: 'LA-1', cif: '9007889', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: '9007889'};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cellV = (ref, _row) => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  const col = a.replace(/\\d+/g, ''), r = +a.replace(/\\D+/g, ''); const it = sec.sh === 't' ? sec.it.find(i => i.a === col) : sec.it.find(i => i.a === a);
  return cellValue(sec, {it, addr: a, row: r}); })()`); };
const cell = ref => { const c = cellV(ref); return c && c.v != null && c.v !== '' ? c.v : null; };
const row = r => 'BCDEFGHIJKL'.split('').map(c => cell('receivables!' + c + r));
const sched = (party, subject, file, amts, total, extra) => Object.assign({_file: file, _fileId: 'f_' + file, _party: party, _subject: subject,
  as_at_date: '2026-07-31', layout: 'columns', currency: 'AED', total_label: 'Total', total_aed: total,
  buckets: amts.map((a, i) => ({label: ['0-30', '31-60', '61-90', '91-120', '>120'][i], amount_aed: a}))}, extra || {});

// A borrower and a co-borrower schedule in two files: the block holds the borrower's
// own five buckets and its total right after them - not the co-borrower's buckets run
// on after the borrower's, and no bucket over 100%.
load({borrowerName: 'ALPHA TRADING LLC', coBorrowerNames: 'BETA GENERAL TRADING LLC'}, {
  'receivables_ageing#part0': sched('borrower', 'ALPHA TRADING LLC', 'alpha_ageing.xlsx', [1000000, 2000000, 500000, 300000, 200000], 4000000),
  'receivables_ageing#part1': sched('coborrower', 'BETA GENERAL TRADING LLC', 'beta_ageing.xlsx', [900000, 50000, 30000, 20000, 0], 1000000)});
let r168 = row(168), r169 = row(169), r170 = row(170);
assert.deepStrictEqual(r168, ['0-30', '31-60', '61-90', '91-120', '>120', 'Total', null, null, null, null, null]);
assert.deepStrictEqual(r169, [1000, 2000, 500, 300, 200, 4000, null, null, null, null, null]);
assert.strictEqual(r170[5], 100);
assert.ok(r170.every(p => p == null || p <= 100), JSON.stringify(r170));
assert.strictEqual(cell('receivables!C167'), 4000);
let n = cellV('receivables!G169').note;
assert.ok(/BETA GENERAL TRADING LLC \(co-borrower\), total AED '000 1000/.test(n), n);
assert.strictEqual(cellV('receivables!B169').cite.chunk, 'receivables_ageing#part0');

// The co-borrower's file read first: the borrower's own schedule still takes the block.
load({borrowerName: 'ALPHA TRADING LLC'}, {
  'receivables_ageing#part0': sched('coborrower', 'BETA GENERAL TRADING LLC', 'beta_ageing.xlsx', [900000, 50000, 30000, 20000, 0], 1000000, {as_at_date: '2026-06-30'}),
  'receivables_ageing#part1': sched('borrower', 'ALPHA TRADING LLC', 'alpha_ageing.xlsx', [1000000, 2000000, 500000, 300000, 200000], 4000000)});
assert.deepStrictEqual(row(169).slice(0, 7), [1000, 2000, 500, 300, 200, 4000, null]);
assert.ok(/31\/07\/2026/.test(cell('receivables!A167')), cell('receivables!A167'));
assert.strictEqual(cellV('receivables!B169').cite.chunk, 'receivables_ageing#part1');

// One workbook with a second sheet for another company, returned as other_schedules:
// the main schedule only in the block, the other named with its total (USD at the peg).
load({borrowerName: 'ALPHA TRADING LLC'}, {
  'receivables_ageing#part0': sched('borrower', 'ALPHA TRADING LLC', 'ageing_two_sheets.xlsx', [100000, 200000, 300000, 400000, 0], 1000000,
    {other_schedules: [{entity: 'GAMMA SPARES LLC', currency: 'USD', total_aed: 100000, total_label: 'Total',
      buckets: [{label: '0-30', amount_aed: 60000}, {label: '31-60', amount_aed: 40000}]}]})});
assert.deepStrictEqual(row(169).slice(0, 7), [100, 200, 300, 400, 0, 1000, null]);
n = cellV('receivables!G169').note;
assert.ok(/GAMMA SPARES LLC, total AED '000 367\b/.test(n), n);

// The same schedule uploaded twice is one schedule: no note, block as before.
load({borrowerName: 'ALPHA TRADING LLC'}, {
  'receivables_ageing#part0': sched('borrower', 'ALPHA TRADING LLC', 'alpha_ageing.pdf', [1000000, 2000000, 500000, 300000, 200000], 4000000),
  'receivables_ageing#part1': sched('borrower', 'ALPHA TRADING LLC', 'alpha_ageing copy.pdf', [1000000, 2000000, 500000, 300000, 200000], 4000000)});
assert.deepStrictEqual(row(169).slice(0, 7), [1000, 2000, 500, 300, 200, 4000, null]);
assert.ok(!/more ageing schedule/.test(cellV('receivables!G169').note || ''));

// A single schedule reads exactly as before.
load({borrowerName: 'ALPHA TRADING LLC'}, {
  'receivables_ageing#part0': sched('borrower', 'ALPHA TRADING LLC', 'alpha_ageing.xlsx', [1000000, 3000000], 4000000)});
assert.deepStrictEqual(row(168).slice(0, 4), ['0-30', '31-60', 'Total', null]);
assert.deepStrictEqual(row(170).slice(0, 3), [25, 75, 100]);
console.log('uat_receivables_28nov ok');
