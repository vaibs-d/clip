// UAT 27 Oct (Mustufa), 12 Nov (Salwa 3027076), 17 Nov (Nuwan 2901941): the 'Additional Information for NTB
// and Clean Exposure > AED 4.0 Mn' block stays blank unless Request Type is New or clean exceeds AED 4 Mn.
// node tests/uat_ntb_block_18nov.test.js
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

const exts = {
  'call_report#part0': {_file: 'cr.docx', _fileId: 'cr', _party: 'borrower', _pages: 'p1-1', customer_name: 'ACME TOOLS LLC', rm_name: 'JANE TESTER'},
  'la_prior#part0': {_file: 'LA.xlsx', _fileId: 'la', _party: 'borrower', _pages: 'sheet LA', po_box: '12345', approved_clean_exposure_aed: 2000000},
  'structure#part0': {customer_name: 'ACME TOOLS LLC', _file: 's.xlsx', _fileId: 's', _party: 'borrower', facilities: [{limit_no: '1', name: 'Short Term Loan', existing_limit_aed: 2500000, proposed_limit_aed: 2500000}]},
};
const BLOCK = ['A280', 'B280', 'C280', 'D280', 'E280', 'F280', 'K280', 'K281', 'K282'];
const wbBlock = () => { const v = run(`laWorkbookValues()`).values.LA || {}; return BLOCK.filter(a => v[a] != null && v[a] !== ''); };
const reviewHtml = () => run(`secFieldRows(LA_SECTIONS.find(s => s.k === 'additional_info_ntb'))`);
const set = (id, v) => { ctx.__id = id; ctx.__v = v; run(v == null ? `delete flow.edits[__id]; cvInvalidate();` : `flow.edits[__id] = {value: __v}; cvInvalidate();`); };

load({borrowerName: 'ACME TOOLS LLC'}, exts, '1234567');
assert.strictEqual(cell('additional_info_ntb!B280'), 'JANE TESTER');   // the extraction is there...
// While the bank tests it the block is open on every case (UAT call 24 Nov, Pradeep); the rule
// below is what applies once _NTB_OPEN_FOR_UAT is switched off at sign-off.
set('facility_snapshot!G25', 2000000);
assert.strictEqual(run(`_condLock('additional_info_ntb!B280')`), null);
assert.ok(wbBlock().includes('B280'));
run(`_NTB_OPEN_FOR_UAT = false; cvInvalidate();`);

// 1. Renewal, proposed clean 2 Mn: every cell held blank, on screen, in review rows and in the workbook.
set('facility_snapshot!G25', 2000000);
for(const a of BLOCK){
  const lk = run(`_condLock('additional_info_ntb!${a}')`);
  assert.ok(lk && lk.v === '', a + ' ' + JSON.stringify(lk));
}
assert.deepStrictEqual(wbBlock(), []);
assert.ok(!/JANE TESTER|12345/.test(reviewHtml()), 'review rows show the held block blank');

// 2. Exactly 4 Mn is not above 4 Mn.
set('facility_snapshot!G25', 4000000);
assert.deepStrictEqual(wbBlock(), []);

// 3. Proposed clean above 4 Mn (also when printed with separators): the block fills, dropdowns still blank.
set('facility_snapshot!G25', '5,240,000');
assert.ok(!run(`_condLock('additional_info_ntb!B280')`));
assert.ok(wbBlock().indexOf('B280') >= 0, JSON.stringify(wbBlock()));
assert.ok(/JANE TESTER/.test(reviewHtml()));
for(const a of ['K280', 'K281']) assert.ok(!cell('additional_info_ntb!' + a), a + ' dropdown starts blank');

// 4. Proposed clean unknown: falls back to approved clean (C25).
const both = (g, c) => { set('facility_snapshot!G25', g); set('facility_snapshot!C25', c); };
both('', 4500000);
assert.ok(!run(`_condLock('additional_info_ntb!B280')`), 'approved clean 4.5 Mn opens it');
both('', 3000000);
assert.ok(run(`_condLock('additional_info_ntb!B280')`), 'approved clean 3 Mn keeps it closed');
// Both unknown: closed.
both('', '');
assert.ok(run(`_condLock('additional_info_ntb!B280')`), 'unknown clean keeps it closed');

// 5. NTB (Request Type New) opens it whatever the clean exposure.
set('facility_snapshot!G25', 1000000);
set('header!C5', 'New');
assert.ok(!run(`_condLock('additional_info_ntb!B280')`));
set('header!C5', 'Renewal');
assert.ok(run(`_condLock('additional_info_ntb!B280')`));
console.log('uat_ntb_block_18nov ok');
