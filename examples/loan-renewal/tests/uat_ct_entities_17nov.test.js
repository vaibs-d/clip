// UAT 17 Nov (Lumora, Pet Corner): every borrowing entity's corporate tax return in its own block, a
// co-borrower that shares the borrower's name told apart by TRN, and a total of all of them. Runs the
// page's own script in a sandbox:  node tests/uat_ct_entities_17nov.test.js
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


const ct = (file, party, subject, trn, yr, sales, np, more) => Object.assign({_file: file, _fileId: file, _party: party, _subject: subject,
  trn, tax_period: 'Tax Year End Dec-' + yr, sales_aed: String(sales), net_profit_aed: String(np), ebitda_aed: String(np + 100), equity_aed: String(sales / 2),
  audit_opinion: 'Unqualified'}, more || {});
const base = {'structure#part0': {customer_name: 'NOVA LIGHTING TRADING L.L.C', _file: 's.xlsx', _party: 'borrower'},
  'trade_licence#part0': {_file: 'tl.pdf', _party: 'borrower', emirate: 'Sharjah'}};
const intake = {borrowerName: 'Nova Lighting Trading L.L.C', structure: 'joint',
  coBorrowerNames: 'Nova Lighting Trading L.L.C; Lucida Lighting Trading L.L.C'};

// Three taxpayers: the Sharjah borrower, a Dubai co-borrower under the same name (tagged borrower by
// the classifier), and a second co-borrower filed under the ordinary corporate_tax type.
load(intake, Object.assign({}, base, {
  'corporate_tax#part0': ct('Nova Dubai - CT 2024.pdf', 'borrower', 'Nova Lighting Trading L.L.C', '100022424400001', 2024, 500000, 20000),
  'corporate_tax#part1': ct('Nova Sharjah - CT 2024.pdf', 'borrower', 'Nova Lighting Trading L.L.C', '100029150800001', 2024, 900000, 90000),
  'corporate_tax#part2': ct('Luce - CT 2024.pdf', 'coborrower', 'Lucida Lighting Trading L.L.C', '100312166000001', 2024, 100000, -3000),
  'corporate_tax#part3': {_file: 'reg.pdf', _party: 'borrower', tax_period: 'January - December 2024'}}));
assert.strictEqual(+cell('corporate_tax!B145'), 900000);              // the Sharjah borrower's own return
assert.strictEqual(+cell('corporate_tax!B146'), 90000);
assert.strictEqual(+cell('corporate_tax_coborrower!B155'), 500000);   // the declared-first co-borrower: Dubai
assert.strictEqual(cell('corporate_tax!B151'), 'Unqualified');
const extra = run('_ctExtraRows()');
const rows = Object.values(extra);
assert.ok(rows.some(r => /^Co-borrower: Lucida Lighting/.test(r.A)));
const ti = rows.findIndex(r => /^Total - all borrowing entities/.test(r.A));
assert.ok(ti > 0 && /\(Sharjah\) \+ Nova Lighting Trading L\.L\.C \(Dubai\) \+ Luce/.test(rows[ti].A), rows[ti] && rows[ti].A);
assert.strictEqual(rows[ti + 2].A, 'Sales');
assert.strictEqual(rows[ti + 2].B, 1500000);
assert.strictEqual(rows[ti + 3].B, 107000);
assert.strictEqual(+Object.keys(extra)[0], 162);
// The workbook gets them under row 161.
const wv = run('laWorkbookValues()');
const ov = wv.overflow.find(o => o.r1 === 161);
assert.ok(ov && ov.below && ov.plain && Object.keys(ov.rows).length === rows.length);
console.log('uat_ct_entities three taxpayers ok');

// A co-borrower with no return for the borrower's year: not totalled, and it says whose is missing.
load(intake, Object.assign({}, base, {
  'corporate_tax#part1': ct('Nova Sharjah - CT 2025.pdf', 'borrower', 'Nova Lighting Trading L.L.C', '100029150800001', 2025, 900000, 90000),
  'corporate_tax#part2': ct('Luce - CT 2024.pdf', 'coborrower', 'Lucida Lighting Trading L.L.C', '100312166000001', 2024, 100000, -3000)}));
const r2 = Object.values(run('_ctExtraRows()'));
assert.ok(r2.some(r => /^Total - all borrowing/.test(r.A || '') && /Not totalled: no FYE'25 return for Lucida Lighting/.test(r.B)), JSON.stringify(r2));
assert.ok(!r2.some(r => r.D), 'no VAT rows without VAT returns');
console.log('uat_ct_entities missing year ok');

// VAT: the borrower's block reads its own TRN; the co-borrower that shares its name gets its own quarters
// beside its corporate tax block, and the total adds every entity's last four.
const vq = (file, party, subject, trn, qs) => ({_file: file, _fileId: file, _party: party, _subject: subject, trn,
  quarters: qs.map(([period, sales]) => ({period, sales_aed: sales, payable_tax_aed: sales / 20}))});
load(intake, Object.assign({}, base, {
  'corporate_tax#part0': ct('Nova Dubai - CT 2024.pdf', 'borrower', 'Nova Lighting Trading L.L.C', '100022424400001', 2024, 500000, 20000),
  'corporate_tax#part1': ct('Nova Sharjah - CT 2024.pdf', 'borrower', 'Nova Lighting Trading L.L.C', '100029150800001', 2024, 900000, 90000),
  'vat_returns#part0': vq('DXB Q.pdf', 'borrower', 'Nova Lighting Trading L.L.C', '100022424400003',
    [['01/01/2026 - 31/03/2026', 300], ['01/04/2026 - 30/06/2026', 400]]),
  'vat_returns#part1': vq('SHJ Q.pdf', 'borrower', 'Nova Lighting Trading L.L.C', '100029150800003',
    [['01/01/2026 - 31/03/2026', 1000], ['01/04/2026 - 30/06/2026', 2000]])}));
assert.deepStrictEqual([+cell('vat!F146'), +cell('vat!F147')], [1000, 2000]);     // the Sharjah borrower's own
const r3 = Object.values(run('_ctExtraRows()'));
assert.ok(r3.some(r => r.D === 'Co-borrower VAT: Nova Lighting Trading L.L.C (Dubai)'));
assert.ok(r3.some(r => r.D === 'Last 2 Quarter Sales' && r.F === 700));
assert.strictEqual(r3.find(r => /^Total VAT sales/.test(r.D || '')).F, 3700);
console.log('uat_ct_entities vat ok');

// One taxpayer: the cell map answers as it always has, and nothing is added.
load({borrowerName: 'Nova Lighting Trading L.L.C'}, Object.assign({}, base, {
  'corporate_tax#part1': ct('ct.pdf', 'borrower', 'Nova Lighting Trading L.L.C', '100029150800001', 2025, 900000, 90000)}));
assert.strictEqual(run('_ctExtraRows()'), null);
assert.strictEqual(+cell('corporate_tax!B145'), 900000);
console.log('uat_ct_entities single entity ok');
