// Phase 1 (18 Nov): a cell the template marks manual gets nothing from CLIP - no date stamp, no
// value read from a document; Declare answers and template labels stay. node tests/uat_manual_blank_18nov.test.js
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

load({borrowerName: 'ALPHA LLC', productNature: 'islamic'}, {'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower'},
  'la_prior#part0': {_file: 'py.xlsx', po_box: '12345', islamic_or_conventional: 'Conventional'},
  'bank_statement#part0': {_file: 'PERFIOS.xlsx', fcu_indicators: 'Interest Credit Transactions - Y, count 12'},
  'call_report#part0': {_file: 'cr.docx', date_of_visit: '2026-10-15', po_box: '12345'}}, '1000001');
assert.strictEqual(cell('header!A5'), null);                                         // no date stamp
assert.strictEqual(cell('additional_info_ntb!E280'), null);                          // PO Box: Finacle, phase 2
// A128 is filled again (UAT 19 Nov, Pradeep): the label, then what Perfios raised.
assert.ok(/^Comment - Perfios related_FCU Indicators:/.test(String(cell('banking_conduct_comments!A128'))));
assert.strictEqual(cell('header!H8'), 'Islamic');                                    // the Declare answer stays
// The analyst's own entry always shows.
run(`flow.edits['header!A5'] = {value: '18-Nov-26'}; cvInvalidate();`);
assert.strictEqual(cell('header!A5'), '18-Nov-26');
// Nothing manual in the workbook but labels, Declare answers and the analyst's entries.
const bad = JSON.parse(run(`(() => { const out = []; for(const sec of LA_SECTIONS) for(const c of secCells(sec)){
  if(c.it.kd !== 'manual' || _condLock(sec.k + '!' + c.addr) || _MANUAL_FILLED.has(sec.k + '!' + c.addr)) continue; const v = cellValue(sec, c);
  if(v.v != null && v.v !== '' && !v.edited && !v.declared && v.from !== 'formula' && v.from !== 'intake') out.push(sec.k + '!' + c.addr + '=' + v.v); }
  return JSON.stringify(out); })()`));
assert.deepStrictEqual(bad, []);
console.log('manual-blank-ok');
