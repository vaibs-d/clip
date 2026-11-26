// UAT 26 Nov: an Undo beside Refresh; the Perfios FCU comment lists only the indicators
// marked Y; a document read after the reviewer started never changes what they typed and
// says which values it reads differently or changed. Made-up parties.
// node tests/uat_undo_newdoc_26nov.test.js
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
const mval = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  const c = secCells(sec).find(x => x.addr === a); const v = c && _machineValue(sec, c); return v ? v.v : null; })()`); };
const cell = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  const c = secCells(sec).find(x => x.addr === a); const v = c && cellValue(sec, c); return v ? v.v : null; })()`); };
// Only the edit events answer; every other call (polls, snapshots) stays pending as in the other tests.
run(`apiFetch = (u, o) => /overrides\\.submitted/.test(String(o && o.body)) ? Promise.resolve({ok: true, json: async () => ({})}) : new Promise(() => {}); say = () => {};`);
const B = 'BRIGHTWAY HARBOUR TRADING LLC';
const intake = {borrowerName: B, structure: 'borrower'};
const base = {
  'trade_licence#part0': {_file: 'TL.pdf', _fileId: 'f1', _party: 'borrower', entities: [{name: B}]},
  'la_prior#part0': {_file: 'PY LA.xlsm', _fileId: 'f2', _party: 'borrower', party_profiles: [{name: B, cif: '9990001', banking_relation_since: '3-Aug-08'}]},
  'bank_statement#part0': {_file: 'Perfios.xlsx', _fileId: 'f3', _party: 'borrower',
    fcu_indicators: 'Xns1 (A/c 0240000001): Account with Low vintage N; Interest Credit Transactions Y - 12; Rotation of Money N; Suspicious salary debits - Identified Y, Count of Triggers 7; all other behavioural indicators marked N'},
};
const cmr = {'cmr#part0': {_file: 'BBG Customer Monitoring.docx', _fileId: 'f9', _party: 'borrower', customer_name: B, cif: 9990001, cif_opened_date: '21-10-2018'}};
// 1 FCU: Y only.
load(intake, base, '9990001');
const fcu = String(mval('banking_conduct_comments!A128'));
assert.ok(/Interest Credit Transactions Y - 12/.test(fcu) && /Suspicious salary debits - Identified Y/.test(fcu), fcu);
assert.ok(!/Low vintage|Rotation of Money|marked N/.test(fcu), fcu);
assert.ok(/Xns1 \(A\/c 0240000001\): Interest Credit/.test(fcu), fcu);
console.log('ok 1 FCU comment lists only the Y indicators');
// 2 A new document that changes a read value says so.
const h59 = () => String(cell('profile!H59'));
const was = h59();
run(`flow.step = 'report'; applyExtractions(JSON.parse(JSON.stringify(__e2)))`.replace('__e2', JSON.stringify(Object.assign({}, base, cmr))));
assert.notStrictEqual(h59(), was, 'the CMR should move H59 for this test to mean anything');
let w = JSON.parse(run('JSON.stringify(state.newDocWarn)'));
assert.ok(w && w.files.includes('BBG Customer Monitoring.docx'), JSON.stringify(w));
assert.ok(w.changed.some(r => r.id === 'profile!H59'), JSON.stringify(w.changed));
console.log('ok 2 changed read values are listed');
// 3 A typed entry is never changed by a new document, and is listed as kept.
load(intake, base, '9990001');
run(`flow.step = 'report'; state.newDocWarn = null`);
run(`putEdit('profile', 'H59', '01-Jan-05', _machineValue(LA_SECTIONS.find(s => s.k === 'profile'), secCells(LA_SECTIONS.find(s => s.k === 'profile')).find(c => c.addr === 'H59')).v)`);
run(`applyExtractions(${JSON.stringify(Object.assign({}, base, cmr))})`);
assert.strictEqual(h59(), '01-Jan-05');
w = JSON.parse(run('JSON.stringify(state.newDocWarn)'));
assert.ok(w.kept.some(r => r.id === 'profile!H59' && r.mine === '01-Jan-05'), JSON.stringify(w.kept));
assert.ok(!w.changed.some(r => r.id === 'profile!H59'), 'a typed cell is not in the changed list');
console.log('ok 3 typed entries kept and listed');
// 4 Re-reading the same files is not a new document: no warning.
run(`state.newDocWarn = null; applyExtractions(${JSON.stringify(Object.assign({}, base, cmr))})`);
assert.strictEqual(run('state.newDocWarn'), null);
console.log('ok 4 no warning without a new file');
// 6 A new line inside a cell: Shift+Enter or Alt+Enter; Enter alone saves. Every text
// cell edits in a box that can take one.
assert.ok(run(`_nlKey({key: 'Enter', shiftKey: true}) && _nlKey({key: 'Enter', altKey: true})`));
assert.ok(run(`!_nlKey({key: 'Enter'}) && !_nlKey({key: 'Enter', shiftKey: true, ctrlKey: true}) && !_nlKey({key: 'Tab', shiftKey: true})`));
assert.strictEqual(run(`(() => { const ta = {value: 'Item 1Item 2', selectionStart: 6, selectionEnd: 6, style: {}, scrollHeight: 40,
  setRangeText(t, a, b){ this.value = this.value.slice(0, a) + t + this.value.slice(b); } }; _insertNl(ta); return ta.value; })()`), 'Item 1\nItem 2');
assert.ok(run(`_multiLineCell({ty: 'text'}, 'short') && _multiLineCell({ty: 'prose'}, '') && !_multiLineCell({ty: 'money'}, '100')`));
console.log('ok 6 Shift+Enter / Alt+Enter add a line; Enter saves');
// 5 Undo: the last change goes back, one per click. The page's own start-up finishes
// first (it resets the case once its awaits settle), then the case is loaded again.
const ask = code => new Promise((res, rej) => { ctx.__ok = res; ctx.__no = rej; run(`(async () => { ${code} })().then(__ok, __no)`); });
(async () => {
  await new Promise(r => setTimeout(r, 50)); await new Promise(r => setImmediate(r));
  load(intake, base, '9990001');
  run(`flow.step = 'none'`);   // no screen to redraw here
  await ask(`await putEdit('profile', 'H59', '01-Jan-05', null)`);
  await ask(`await putEdit('profile', 'H59', '02-Feb-06', null)`);
  assert.strictEqual(h59(), '02-Feb-06');
  await ask(`await flowUndo(null)`);
  assert.strictEqual(h59(), '01-Jan-05');
  await ask(`await flowUndo(null)`);
  assert.ok(!run(`!!flow.edits['profile!H59']`));
  assert.notStrictEqual(h59(), '01-Jan-05');
  await ask(`await flowUndo(null)`);   // nothing left: no change, no error
  assert.ok(!run(`!!flow.edits['profile!H59']`));
  console.log('ok 5 undo steps back through entries to the read value');
  console.log('ok uat_undo_newdoc_26nov');
})().catch(e => { console.error(e); process.exit(1); });
