// Classify step, UAT Nov: the document availability grid (Pradeep) and upload failures
// that now say why (Lalitha). Runs the page's own script in a sandbox with the DOM
// stubbed:  node tests/doc_grid.test.js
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
const S = stub(), listeners = {};
const ctx = {console, setTimeout: () => 0, clearTimeout(){}, setInterval: () => 0, clearInterval(){},
  requestAnimationFrame: () => 0, document: S, location: {hash: '', search: '', pathname: '/', href: 'http://x/'},
  navigator: {userAgent: 'node', clipboard: S},
  localStorage: {getItem: () => null, setItem(){}, removeItem(){}}, sessionStorage: {getItem: () => null, setItem(){}, removeItem(){}},
  fetch: () => new Promise(() => {}), getComputedStyle: () => S, matchMedia: () => ({matches: false, addEventListener(){}, addListener(){}}),
  history: S, MutationObserver: function(){ return S; }, ResizeObserver: function(){ return S; }, IntersectionObserver: function(){ return S; },
  addEventListener(t, h){ listeners[t] = h; }, removeEventListener(){}, performance: {now: () => Date.now()}, URL, URLSearchParams,
  TextEncoder, TextDecoder, Blob: function(){ return S; }, FileReader: function(){ return S; }, Event: function(){ return S; },
  CustomEvent: function(){ return S; }, HTMLElement: function(){}, atob: s => Buffer.from(s, 'base64').toString('binary'),
  btoa: s => Buffer.from(s, 'binary').toString('base64'), crypto: require('crypto').webcrypto, Intl, structuredClone: x => JSON.parse(JSON.stringify(x))};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(script + `
;globalThis.__t = {get flow(){return flow}, set flow(v){flow=v}, set state(v){state=v}, _docGridModel, _partiesTableHtml, flowAddFiles,
  dropFiles, _uploadWhy, _apiRefusal, uploadForClassify, setApi(f){ apiJsonReq = f; }};`, ctx, {filename: 'index.js'});
const T = ctx.__t;
const boxes = {};
T.state = {caseId: 'LA-1', cif: '1', extractions: {}, rawExtractions: {}};
const pack = () => ({step: 'classify', declaredName: 'Alpha Trading LLC', files: [], clsParty: 'all', quiz: {},
  intake: {borrowerName: 'Alpha Trading LLC', coBorrowerNames: 'Beta Foods LLC', guarantorNames: 'Sam Lee', structure: 'joint', limitBand: 'above4m'}});
const file = (name, key, party, subject, extra) => Object.assign({name, key, party, subject, size: 1, src: 'ai'}, extra || {});
const cellOf = (m, key, party) => {
  const r = m.groups.flatMap(g => g.rows).find(x => x.key === key);
  assert.ok(r, 'no row ' + key);
  return r.cells[m.cols.findIndex(c => c.party === party)];
};

// --- the grid
let f = pack();
f.files = [file('tl.pdf', 'trade_licence', 'borrower', 'Alpha Trading LLC'),
  file('aecb.pdf', 'aecb', 'borrower', 'Alpha Trading LLC'),
  file('passport.pdf', 'id', 'guarantor', 'Sam Lee'),
  file('nw.pdf', 'networth', 'guarantor', 'Sam Lee'),
  file('beta afs.pdf', 'financials_coborrower', 'coborrower', 'Beta Foods LLC'),
  file('cbrb.pdf', 'cbrb', 'borrower', 'Alpha Trading LLC'),
  file('memo.pdf', 'credit_memo', 'shared', ''),
  file('photo.jpg', 'photographs', 'borrower', 'Alpha Trading LLC'),
  file('gamma.pdf', 'aecb', 'related', 'Gamma Holdings')];
T.flow = f;
let m = T._docGridModel();
assert.deepStrictEqual(Array.from(m.cols, c => c.role), ['Borrower', 'Co-borrower', 'Personal guarantor', 'Related entity', 'Whole case']);
assert.strictEqual(cellOf(m, 'aecb', 'borrower').state, 'have');
assert.deepStrictEqual(Array.from(cellOf(m, 'aecb', 'borrower').names), ['aecb.pdf']);
assert.strictEqual(cellOf(m, 'aecb', 'coborrower').state, 'miss');           // required, missing: red
assert.strictEqual(cellOf(m, 'photographs', 'coborrower').state, '');        // blank, not required: no colour
assert.strictEqual(cellOf(m, 'networth', 'guarantor').state, 'have');
assert.strictEqual(cellOf(m, 'aecb', 'guarantor').state, 'miss');
// Licence and personal ID are separate rows, and an ID meets the same gate.
assert.strictEqual(cellOf(m, 'trade_licence', 'borrower').state, 'have');
assert.strictEqual(cellOf(m, 'id', 'borrower').state, '');
assert.strictEqual(cellOf(m, 'trade_licence', 'coborrower').state, 'miss');
assert.strictEqual(cellOf(m, 'id', 'guarantor').state, 'have');
// A co-borrower's financials sit on the one Financials row, in its own column.
assert.strictEqual(cellOf(m, 'financials', 'coborrower').state, 'have');
assert.ok(!m.groups.flatMap(g => g.rows).some(r => r.key === 'financials_coborrower'));
// A case-wide CBRB is not called missing for the co-borrower (UAT 27 Oct, Nuwan).
assert.strictEqual(cellOf(m, 'cbrb', 'coborrower').state, 'case');
// An undeclared entity gets a column, and is never marked as owing anything.
assert.strictEqual(cellOf(m, 'aecb', 'related').state, 'have');
assert.strictEqual(cellOf(m, 'cbrb', 'related').state, '');
assert.strictEqual(m.cols.find(c => c.party === 'shared').files.length, 1);
assert.ok(m.missing > 0);
const h = T._partiesTableHtml();
assert.ok(/Document availability by party/.test(h) && /class="have"/.test(h) && /class="miss"/.test(h));
// Escaped: a name read off a document cannot inject markup.
f.files.push(file('x.pdf', 'aecb', 'related', '<img src=x>'));
assert.ok(T._partiesTableHtml().indexOf('<img') < 0);
f.files.pop();
// Entity / Legal opens the grid in the order of the bank's template.
assert.deepStrictEqual(Array.from(m.groups[0].rows.slice(0, 6), r => r.key), ['trade_licence', 'mol', 'wps', 'tenancy_contract', 'photographs', 'call_report']);
// Every type the classifier can pick has a row.
const keys = new Set(m.groups.flatMap(g => g.rows.map(r => r.key)));
for(const k of ['kfs', 'title_deed', 'bank_statement', 'term_sheet', 'reference_report', 'invoice']) assert.ok(keys.has(k), k);
// No declared parties: one borrower column, still judged against the required set.
f = pack(); f.declaredName = ''; f.intake = {}; f.files = [file('a.pdf', 'aecb', 'borrower', '')];
T.flow = f;
m = T._docGridModel();
assert.strictEqual(m.cols[0].party, 'borrower');
assert.strictEqual(cellOf(m, 'aecb', 'borrower').state, 'have');
assert.strictEqual(cellOf(m, 'cmr', 'borrower').state, 'miss');

// --- upload failures say why
assert.ok(/open in another program/.test(T._uploadWhy({name: 'NotReadableError', message: 'x'})));
assert.ok(/upload limit/.test(T._uploadWhy(new Error('HTTP 413'))));
assert.strictEqual(T._apiRefusal({detail: {code: 'E_VALIDATION', message: 'file exceeds 20MB'}}), 'file exceeds 20MB');
const box = id => boxes[id] || (boxes[id] = new Proxy({}, {get(t, k){ return k in t ? t[k] : S[k]; },
  set(t, k, v){ if(k === 'innerHTML') t.html = v; if(k === 'textContent') t.text = v; t[k] = v; return true; }}));
ctx.document = new Proxy(S, {get(t, k){ return k === 'getElementById' ? box : S[k]; }});
(async () => {
  T.setApi(async () => ({detail: {message: 'file exceeds 20MB'}}));
  await assert.rejects(T.uploadForClassify('big.pdf', new ArrayBuffer(1), 'application/pdf', true), /file exceeds 20MB/);
  const bytes = () => new ArrayBuffer(1);
  const F = (name, size, buf) => ({name, size, arrayBuffer: buf || (async () => bytes())});
  f = pack(); T.flow = f;
  await T.flowAddFiles([F('good.pdf', 1), F('empty.pdf', 0), F('~$open.xlsx', 1), F('Thumbs.db', 1), F('locked.pdf', 1, async () => { const e = new Error('x'); e.name = 'NotReadableError'; throw e; }), F('good.pdf', 1)]);
  assert.deepStrictEqual(Array.from(f.files, x => x.name), ['good.pdf']);
  const shown = boxes.fIssues.html;
  for(const s of ['empty.pdf', '~$open.xlsx', 'locked.pdf', 'already in the list', '4 files were not added']) assert.ok(shown.indexOf(s) >= 0, s);
  assert.ok(shown.indexOf('Thumbs.db') < 0);                                 // OS litter stays quiet
  assert.ok(/Added 1 file/.test(boxes.intakeNote.text));
  await T.flowAddFiles([]);                                                  // a drag that carried no file
  assert.ok(/held no files/.test(boxes.fIssues.html));
  await T.flowAddFiles([F('next.pdf', 1)]);                                  // and a clean add clears the box
  assert.strictEqual(boxes.fIssues.html, '');
  // A file dropped outside the upload area is stopped, not opened over the page.
  let stopped = false;
  listeners.drop({dataTransfer: {types: ['Files']}, defaultPrevented: false, preventDefault(){ stopped = true; }});
  assert.ok(stopped);
  console.log('ok doc_grid: availability grid, upload failures named');
})().catch(e => { console.error(e); process.exit(1); });
