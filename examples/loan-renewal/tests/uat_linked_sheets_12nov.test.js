// UAT 12 Nov: CAM, ROA, Credit Tracker, Call Report Scheduler and the Simplified
// Questionnaire are formulas over the LA and must show in the bank's format, and the
// LA tab numbers its rows as the bank's June template does.
//   node tests/uat_linked_sheets_12nov.test.js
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

// June row numbers: rows to 152 as they are, the July-only block has none, the rest -10.
assert.strictEqual(run(`laJunRow(25)`), 25);
assert.strictEqual(run(`laJunRow(152)`), 152);
assert.strictEqual(run(`laJunRow(155)`), null);
assert.strictEqual(run(`laJunRow(309)`), 299);
assert.strictEqual(run(`_xaddr({}, 'R309:R311')`), 'R299:R301');
assert.strictEqual(run(`_xaddr({s: 'CAM'}, 'R84:R100')`), 'R84:R100');
assert.strictEqual(run(`_xr({}, 158)`), '–');

// Every linked sheet has a tab, Credit Tracker included (it has no cells of its own).
run(`flow = {files: [], edits: {}, intake: {}, quiz: {}}; state = {caseId: 'LA-1', cif: '1', extractions: {}}; laSheetTab = 'LA';
     laWorkbookValues = () => ({values: {LA: {B5: 'X'}}, overflow: [], held: 1});`);
const tabs = run(`_laSheetHtml()`);
for(const n of ['CAM', 'ROA', 'Credit Tracker', 'Call Report Scheduler', 'Simplified Questionnaire'])
  assert.ok(tabs.includes(`>${n}</button>`), 'no tab for ' + n);

// A linked tab shows the calculated bank sheet, editable since 24 Nov, with a way back to its cells.
run(`laSheetTab = 'CAM'; bankSheets = {key: _bankKey(), sheets: {CAM: '<table><tr><td>CREDIT ASSESSMENT MEMO</td></tr></table>'}, busy: false, err: '', want: null, at: 0};`);
const cam = run(`_laSheetHtml()`);
assert.ok(/class="xbank" data-sheet="CAM"><table><tr><td>CREDIT ASSESSMENT MEMO/.test(cam), cam.slice(0, 400));
assert.ok(/Click any cell to edit it/.test(cam));
assert.ok(/bank’s own formulas/.test(cam));
assert.ok(/laSheetCellsToggle\(\)">Cells to fill/.test(cam), 'CAM has cells of its own to reach');
run(`laSheetTab = 'Credit Tracker'`);
assert.ok(!/Cells to fill/.test(run(`_laSheetHtml()`)), 'Credit Tracker has no cells of its own');
// Changing the LA marks the sheet stale.
run(`laWorkbookValues = () => ({values: {LA: {B5: 'Y'}}, overflow: [], held: 1}); laSheetTab = 'CAM';`);
assert.ok(/LA changed since this was calculated/.test(run(`_laSheetHtml()`)));

// The sheets come from the server, calculated from the same payload the download sends.
assert.ok(/type: 'la\.sheets', payload: \{\s*caseId: state\.caseId, cif: state\.cif, customerName: caseName\(\), values, overflow,/.test(html));
console.log('ok uat_linked_sheets_12nov: June row numbers, linked sheet tabs, bank sheet view, stale marker');
