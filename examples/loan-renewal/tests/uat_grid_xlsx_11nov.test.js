// UAT 11 Nov change log, items 7 and 10.
//   7  the document grid downloads as an Excel workbook laid out like the screen;
//   10 once extraction is done, the Extract step drops its parts / documents counts.
//   node tests/uat_grid_xlsx_11nov.test.js [out.xlsx]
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

// 10. The parts and documents counts only while extraction runs.
assert.ok(/\$\{\(live \|\| reconnecting\) \? `<div class="exhero-meta">/.test(html), 'counts still shown after extraction');

// 7. The download is an .xlsx with the grid's own rows and colours.
assert.ok(/Download \(Excel\)/.test(html));
let saved = null;
ctx.Blob = function(parts){ saved = parts[0]; };
run(`URL.createObjectURL = () => 'blob:x'; URL.revokeObjectURL = () => {};`);
ctx.document = new Proxy(S, {get(t, k){ if(k === 'createElement') return () => ({click(){}, remove(){}}); if(k === 'body') return {appendChild(){}};
  if(k === 'querySelectorAll') return () => []; return S[k]; }});
run(`state = {caseId: 'LA-1', cif: '2500001', fileAdded: {}}; flow = {files: [{name: 'a.pdf', key: 'tl', party: 'borrower'}]};
  caseName = () => 'Acme Trading LLC';
  _docGridModel = () => ({cols: [{role: 'Borrower', name: 'Acme Trading LLC', declared: true}, {role: 'Co-borrower', name: 'Beta & Sons <FZE>', declared: true}],
    groups: [{title: 'Constitutional', rows: [{label: 'Trade licence', cells: [{state: 'have', names: ['a.pdf', 'b.pdf']}, {state: 'miss'}], count: 1},
                                          {label: 'MOA', cells: [{state: ''}, {state: 'case'}], count: 0}]}],
    missing: 1, totals: [1, 0], total: 1});
  _docAddedRows = () => [{f: {name: 'a.pdf', party: 'borrower'}, at: '2026-11-11T08:57:28Z', types: ['tl']}];`);
run(`docGridDownload()`);
ctx.document = S;   // the page's async boot still runs after this
assert.ok(saved && saved.length > 500, 'no workbook bytes');
const buf = Buffer.from(saved);
assert.strictEqual(buf.readUInt32LE(0), 0x04034b50, 'not a zip');
const txt = buf.toString('latin1');
for(const part of ['[Content_Types].xml', 'xl/workbook.xml', 'xl/styles.xml', 'xl/worksheets/sheet1.xml', 'xl/worksheets/sheet2.xml'])
  assert.ok(txt.includes(part), part);
assert.ok(/Available \(2\)/.test(txt) && /Required, missing/.test(txt) && /In case - check/.test(txt));
assert.ok(txt.includes('Beta &amp; Sons &lt;FZE&gt;'), 'names are escaped');
assert.ok(/FFC8102E/.test(txt) && /FFD7EEEA/.test(txt), 'grid colours');
if(process.argv[2]) fs.writeFileSync(process.argv[2], buf);

console.log('ok uat_grid_xlsx_11nov: Excel download laid out like the grid, counts gone after extraction');
