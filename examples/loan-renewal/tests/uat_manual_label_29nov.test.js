// UAT 19 / 23 Nov: every empty cell the bank template marks manual says "Manual update
// required" on screen - not only YTD / Projected and the no-PY-LA Industry cells. The label
// is display only: the cell stays blank, in the values and in the download. Made-up data.
//   node tests/uat_manual_label_29nov.test.js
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
const wb = () => JSON.parse(run(`JSON.stringify(laWorkbookValues().values || {})`));
const LABEL = /Manual update required/;

load({borrowerName: 'SAMPLE TRADING LLC', priorLa: 'yes'}, {});
// Empty manual cells, a typed one and a dropdown, form and table sections: labelled.
for(const ref of ['facility_snapshot!E29', 'facility_snapshot!H25', 'facility_snapshot!L25', 'facility_snapshot!L29',
                  'header!B21']){
  assert.ok(!cell(ref), ref + ' is blank');
  assert.ok(LABEL.test(cellHtml(ref)), ref + ' says manual update required');
}
// A table row the reviewer opened (I13 Yes) is labelled too; while I13 holds it, it is not.
assert.ok(!LABEL.test(cellHtml('policy_breaches!B15')), 'held by I13: greyed, not labelled');
put('header!I13', 'Yes');
assert.ok(!cell('policy_breaches!B15') && LABEL.test(cellHtml('policy_breaches!B15')), 'policy_breaches!B15');
run(`flow.edits = {}; cvInvalidate();`);
// The dropdown's label is its blank option's text: nothing is picked.
const dd = cellHtml('facility_snapshot!L29');
assert.ok(/<option value="">Manual update required/.test(dd) && !/selected/.test(dd), 'blank dropdown, nothing picked');
// Not a manual cell: no label. A blank Designation keeps the template's own title: no label.
assert.ok(!LABEL.test(cellHtml('header!E8')), 'an extract cell is not labelled');
assert.ok(!LABEL.test(cellHtml('header!K4')), 'a blank designation is an answer');
// Never a value: not in the cells, not in the download.
assert.ok(!LABEL.test(JSON.stringify(wb())), 'the label never reaches the download');
assert.ok(!('E29' in (wb().LA || {})) && !('H25' in (wb().LA || {})), 'the manual cells stay blank in the download');
// Once the RM enters it, the label goes and the value is the RM's.
put('facility_snapshot!E29', '12500');
assert.ok(!LABEL.test(cellHtml('facility_snapshot!E29')));
assert.strictEqual(String(wb().LA.E29), '12500');
put('facility_snapshot!L29', 'No');
assert.ok(!LABEL.test(cellHtml('facility_snapshot!L29').replace(/<option value="">[^<]*<\/option>/, '')));
assert.ok(/<option selected>No<\/option>/.test(cellHtml('facility_snapshot!L29')));
console.log('uat_manual_label_29nov: ok');
