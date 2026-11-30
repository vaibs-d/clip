// UAT 22-23 Nov: on a case with no previous-year LA, Activity (industry G) stayed blank
// after the RM picked a Sector, because the no-PY rule treated Activity as manual. The
// template derives Activity from Sector by its List Sheet VLOOKUP, so it follows Sector
// with or without a PY LA, on screen and in the workbook values.
//   node tests/uat_activity_sector_28nov.test.js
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
function load(intake, exts){
  ctx.__i = intake; ctx.__e = exts;
  run(`state = {caseId: 'LA-1', cif: '1000001', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: '1000001'};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cell = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  const c = secCells(sec).find(x => x.addr === a); const v = cellValue(sec, c); return v ? v.v : null; })()`); };
const cellHtml = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  return _xlCellHtml(sec, secCells(sec).find(x => x.addr === a)); })()`); };
const put = (ref, v) => { ctx.__r = ref; ctx.__v = v; run(`flow.edits[__r] = {value: __v}; cvInvalidate();`); };
const wb = () => JSON.parse(run(`JSON.stringify(laWorkbookValues().values.LA || {})`));

const cmr = {'cmr#part0': {_file: 'c.pdf', industry: 'TRADE - TRADE', sector: 'CULTIVATION OF CROPS',
  customer_name: 'SAMPLE TRADING LLC', cif: 1000001}};
const lookup = run(`LA_SECTOR_ACTIVITY['FEDERAL GOVERNMENT']`);
assert.strictEqual(lookup, 'GOVERNMENT');

// No PY LA: Industry and Sector stay the RM's (blank, marked) ...
load({borrowerName: 'SAMPLE TRADING LLC', priorLa: 'no'}, cmr);
assert.ok(!cell('industry!C66') && !cell('industry!E66') && !cell('industry!G66'));
assert.ok(/Manual update required/.test(cellHtml('industry!E66')));
// ... and once the RM picks a Sector, Activity follows it by the template's lookup.
put('industry!E66', 'FEDERAL GOVERNMENT');
assert.strictEqual(cell('industry!G66'), 'GOVERNMENT');
assert.strictEqual(wb().G66, 'GOVERNMENT');
assert.ok(!/Manual update required/.test(cellHtml('industry!G66')));
// A reviewer's spacing / case in the Sector still finds the List Sheet row.
put('industry!E66', '  federal   government ');
assert.strictEqual(cell('industry!G66'), 'GOVERNMENT');
// A Sector the List Sheet does not hold derives nothing: nothing is invented.
put('industry!E66', 'NOT A LISTED SECTOR');
assert.ok(!cell('industry!G66'));

// With a PY LA it is unchanged: Sector from the CMR, Activity from Sector.
load({borrowerName: 'SAMPLE TRADING LLC', priorLa: 'yes'}, cmr);
assert.strictEqual(cell('industry!E66'), 'CULTIVATION OF CROPS');
assert.strictEqual(cell('industry!G66'), 'AGRICULTURE');

console.log('uat_activity_sector_28nov: ok');
