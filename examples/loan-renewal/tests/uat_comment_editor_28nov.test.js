// UAT 25-26 Nov (rows on comment formatting and the editing pop-up): a comment cell edits in
// an editor docked at the side, not over the cell, and the bold and colour a reviewer puts on
// its text show in the sheet and reach the download as the same runs. Made-up data.
// node tests/uat_comment_editor_28nov.test.js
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
const J = c => JSON.parse(JSON.stringify(run(c)));
run(`state = {caseId: 'LA-1', cif: '1000001', extractions: {}, rawExtractions: {}, citations: {}, files: []};
     flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: {}, declaredName: 'ALPHA TRADING LLC', declaredCif: '1000001'};
     cvInvalidate(); renderLaSheet = () => {}; renderCellLineage = () => {}; ackSave = () => {}; apiFetch = () => Promise.resolve({json: () => ({})});`);
const ID = 'banking_conduct_comments!A127';
const val = () => run(`(() => { const sec = LA_SECTIONS.find(s => s.k === 'banking_conduct_comments');
  const c = secCells(sec).find(x => x.addr === 'A127'); return cellValue(sec, c).v; })()`);
const cellHtml = () => run(`(() => { const sec = LA_SECTIONS.find(s => s.k === 'banking_conduct_comments');
  return _xlCellHtml(sec, secCells(sec).find(x => x.addr === 'A127')); })()`);

// The manual comment cell starts blank, and no formatting puts anything in it.
assert.ok(val() == null || val() === '');
assert.ok(!J(`laWorkbookValues().rich`).LA);

// Runs: bold and colour on a stretch, toggled off again, merged and trimmed.
const T = 'Alpha LLC - returns noted\nBeta FZE - none';
let r = J(`_runsApply([{t: ${JSON.stringify(T)}}], 0, 9, {b: true})`);
assert.deepStrictEqual(r, [{t: 'Alpha LLC', b: true}, {t: ' - returns noted\nBeta FZE - none'}]);
ctx.__r = r;
r = J(`_runsApply(__r, 26, 34, {c: 'c00000'})`);
assert.deepStrictEqual(r.map(x => x.t), ['Alpha LLC', ' - returns noted\n', 'Beta FZE', ' - none']);
assert.strictEqual(r[2].c, 'C00000');
ctx.__r = r;
assert.strictEqual(run(`_runsAllBold(__r, 0, 9)`), true);
assert.deepStrictEqual(J(`_runsApply(__r, 0, 9, {b: false})`)[0], {t: 'Alpha LLC - returns noted\n'});
assert.deepStrictEqual(J(`_runsTrim([{t: '  Alpha', b: true}, {t: ' end \\n'}])`), [{t: 'Alpha', b: true}, {t: ' end'}]);
assert.deepStrictEqual(J(`_runsSplice([{t: 'AlphaBeta', b: true}], 5, 5, '\\n')`), [{t: 'Alpha', b: true}, {t: '\n'}, {t: 'Beta', b: true}]);
assert.deepStrictEqual(J(`_wordAt('one two three', 5)`), [4, 7]);
// The editing box read back: bold from <b>, colour from the span, a <br> as a line break.
const el = (nodeName, kids, attrs = {}, style = {}) => ({nodeType: 1, nodeName, childNodes: kids, style, getAttribute: k => attrs[k] || null});
const tx = t => ({nodeType: 3, nodeValue: t});
ctx.__box = el('DIV', [el('B', [tx('Alpha')]), tx(' ok'), el('BR', []), el('SPAN', [tx('Beta')], {}, {color: 'rgb(0, 112, 192)'}), el('BR', [], {'data-end': '1'})]);
assert.deepStrictEqual(J(`_domRuns(__box)`), [{t: 'Alpha', b: true}, {t: ' ok\n'}, {t: 'Beta', c: '0070C0'}]);

// Saved with the value: the sheet shows the runs, and the download gets the same runs.
run(`flow.edits['${ID}'] = {value: ${JSON.stringify(T)}, was: null, enteredBy: 'r'}; flow.cellFmt = {'${ID}': __r}; cvInvalidate();`);
const h = cellHtml();
assert.ok(/<b>Alpha LLC<\/b>/.test(h) && /<span style="color:#C00000">Beta FZE<\/span>/.test(h), h);
const wb = J(`laWorkbookValues()`);
assert.strictEqual(wb.values.LA.A127, T);
assert.deepStrictEqual(wb.rich.LA.A127, r);
// The text changed another way: the cell is plain again, on screen and in the file.
run(`flow.edits['${ID}'].value = 'Alpha LLC - reworded'; cvInvalidate();`);
assert.ok(!/<b>|<span style="color/.test(cellHtml()));
assert.ok(!(J(`laWorkbookValues().rich`).LA || {}).A127);
// A formatting record never reaches the report as a value; it loads back into flow.cellFmt.
run(`flow.cellFmt = {}; flow.edits = {};`);
ctx.__e = [{key: 'fmt:' + ID, value: JSON.stringify(r), sectionKey: null, cell: null}];
run(`apiFetch = (u) => Promise.resolve({json: () => (/runs/.test(u) ? {output: {edits: __e}} : {runId: 'x'})});`);
run(`loadReviewState()`).then(() => {
  assert.deepStrictEqual(J(`flow.cellFmt['${ID}']`), r);
  assert.ok(!J(`flow.edits`)[ID] && !J(`flow.edits`)['fmt:' + ID]);

  // A comment cell opens the docked editor; the cell itself is left as it is (no in-cell box).
  ctx.__td = {innerHTML: 'kept', querySelector: () => null, classList: {add(){}, remove(){}},
              getBoundingClientRect: () => ({left: 0, right: 100})};
  run(`flow.edits['${ID}'] = {value: ${JSON.stringify(T)}, was: null, enteredBy: 'r'}; cvInvalidate(); laSheetEdit(__td, '${ID}')`);
  assert.strictEqual(ctx.__td.innerHTML, 'kept');
  assert.strictEqual(run(`_xed && _xed.id`), ID);
  assert.strictEqual(run(`_xed.ok`), true);
  assert.ok(/xediting/.test(cellHtml()));
  run(`_xedClose()`);
  assert.strictEqual(run(`_xed`), null);
  console.log('uat_comment_editor_28nov: ok');
}).catch(e => { console.error(e); process.exit(1); });
