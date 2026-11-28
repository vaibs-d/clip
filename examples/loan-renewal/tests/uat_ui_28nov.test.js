// UAT 16-23 Nov, workbook UI: Delete row beside Add row (Ownership Structure, Credit Policy
// Breaches & Deviations); Ownership rows past the template's sixth go in as copies of its
// table rows; the 'Remarks if any on the above' box under the CBRB table; the classify bar
// counts skipped files as done. Made-up data.
//   node tests/uat_ui_28nov.test.js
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
const J = code => JSON.parse(run(`JSON.stringify(${code})`));
run(`state = {caseId: 'LA-1', cif: '1234567', extractions: {}, rawExtractions: {}, citations: {}, files: []};
     flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: {borrowerName: 'Test Trading LLC'}, declaredName: 'Test Trading LLC', declaredCif: '1234567'};
     apiFetch = async () => ({json: async () => ({})}); renderLaSheet = () => {}; renderCellLineage = () => {}; ackSave = () => {}; flowSave = () => {};
     cvInvalidate();`);
const typed = (k, a, v) => run(`flow.edits[${JSON.stringify(k + '!' + a)}] = {value: ${JSON.stringify(v)}}; cvInvalidate();`);
const shown = k => run(`_xlShownRows(LA_SECTIONS.find(s => s.k === '${k}')).join(',')`);

// ---- Delete row: Ownership Structure ----
['Owner One', 'Owner Two', 'Owner Three', 'Owner Four'].forEach((n, i) => { typed('ownership', 'A' + (77 + i), n); typed('ownership', 'G' + (77 + i), String(30 + i)); });
assert.strictEqual(shown('ownership'), '77,78,79,80,81');
run(`laDelRow('ownership', 78)`);
assert.strictEqual(J(`flow.edits['rowdel:ownership!78'].value`), 'deleted');
assert.strictEqual(shown('ownership'), '77,79,80,81', 'the deleted row leaves the screen');
assert.ok(!J(`secCells(LA_SECTIONS.find(s => s.k === 'ownership')).map(c => c.addr)`).includes('A78'));
// The rows under it move up in the download.
let la = J(`laWorkbookValues().values.LA`);
assert.strictEqual(la.A77, 'Owner One');
assert.strictEqual(la.A78, 'Owner Three');
assert.strictEqual(la.A79, 'Owner Four');
assert.strictEqual(la.G79, '33');
assert.ok(!('A80' in la), 'nothing left on the last row');
// The screen numbers the rows as the download writes them, and offers the delete.
const own = run(`_xlTableSection(LA_SECTIONS.find(s => s.k === 'ownership'))`);
assert.ok(/laDelRow\('ownership', 79\)/.test(own) && /\+ Add row/.test(own));
assert.ok(/<th class="xg tnum">78<button class="xdelbtn"[^>]*laDelRow\('ownership', 79\)/.test(own), 'row 79 shows as 78');
// Add row skips the deleted number; Undo (clearing the entry) puts the row back.
run(`flow.edits['rowdel:ownership!82'] = {value: 'deleted'}; laAddRow('ownership')`);
assert.strictEqual(J(`flow.addRows.ownership`), 83);
run(`delete flow.edits['rowdel:ownership!82']; delete flow.edits['rowdel:ownership!78']; flow.addRows = {}; cvInvalidate();`);
assert.strictEqual(shown('ownership'), '77,78,79,80,81');
assert.strictEqual(J(`laWorkbookValues().values.LA.A78`), 'Owner Two');
// Only the two tables the testers named offer it.
assert.ok(!/laDelRow/.test(run(`_xlTableSection(LA_SECTIONS.find(s => s.k === 'past_dues'))`)));

// ---- Delete row: Credit Policy Breaches & Deviations ----
typed('header', 'I13', 'Yes');
typed('policy_breaches', 'B15', 'Breach A'); typed('policy_breaches', 'B16', 'Breach B'); typed('policy_breaches', 'B17', 'Breach C');
assert.strictEqual(shown('policy_breaches'), '15,16,17,18');
assert.ok(/laDelRow\('policy_breaches', 15\)/.test(run(`_xlTableSection(LA_SECTIONS.find(s => s.k === 'policy_breaches'))`)));
run(`laDelRow('policy_breaches', 15)`);
assert.strictEqual(shown('policy_breaches'), '16,17,18');
la = J(`laWorkbookValues().values.LA`);
assert.strictEqual(la.B15, 'Breach B');
assert.strictEqual(la.B16, 'Breach C');
assert.ok(!la.B17, 'the third row is empty once the first is deleted');

// ---- Ownership rows past the template's sixth: added under row 82, like it ----
run(`flow.edits = {}; cvInvalidate();`);
for(let r = 77; r <= 85; r++) typed('ownership', 'A' + r, 'Holder ' + r);
const w = J(`laWorkbookValues()`);
assert.strictEqual(w.values.LA.A82, 'Holder 82');
assert.ok(!('A83' in w.values.LA) && !('A84' in w.values.LA), 'not written on the spacer rows');
const ot = w.overflow.find(o => o.rows && o.rows[83] && o.rows[83].A === 'Holder 83');
assert.ok(ot, JSON.stringify(w.overflow));
assert.strictEqual(ot.r1, 82);
assert.strictEqual(ot.below, true);
assert.deepStrictEqual(Object.keys(ot.rows), ['83', '84', '85']);
// Other tables keep their own last row.
run(`flow.edits = {}; flow.edits['policy_breaches!B20'] = {value: 'X'}; flow.edits['header!I13'] = {value: 'Yes'}; cvInvalidate();`);
const pb = J(`laWorkbookValues().overflow.find(o => o.r1 === 19)`);
assert.ok(pb && !pb.below, JSON.stringify(pb));

// ---- CBRB: 'Remarks if any on the above' under the table, the RM's to type ----
run(`flow.edits = {}; cvInvalidate();`);
const rm = J(`(() => { const s = LA_SECTIONS.find(x => x.k === 'external_borrowings_remarks'); const c = secCells(s)[0];
  return {addr: c.addr, kd: c.it.kd, l: c.it.l, v: cellValue(s, c).v, at: LA_SECTIONS.indexOf(s) - LA_SECTIONS.findIndex(x => x.k === 'external_borrowings')}; })()`);
assert.deepStrictEqual(rm, {addr: 'C193', kd: 'manual', l: 'Remarks if any on the above', v: null, at: 1});
assert.ok(!('C193' in (J(`laWorkbookValues().values.LA`) || {})), 'blank until typed');
typed('external_borrowings_remarks', 'C193', 'Two banks; facilities as named.');
assert.strictEqual(J(`laWorkbookValues().values.LA.C193`), 'Two banks; facilities as named.');

// ---- Classify bar: a skipped file counts as done ----
const el = () => ({style: {}, title: '', innerHTML: '', textContent: '', classList: {s: new Set(), toggle(c, on){ on ? this.s.add(c) : this.s.delete(c); }, contains(c){ return this.s.has(c); }},
  insertAdjacentHTML(){}, firstElementChild: {style: {}}});
const bar = el(), cts = el(), cov = el();
ctx.__els = {classBar: bar, classCounts: cts, fCov: cov};
const doc0 = ctx.document;
ctx.document = new Proxy({}, {get: (t, k) => k === 'getElementById' ? (id => ctx.__els[id] || doc0.getElementById(id))
  : k === 'querySelectorAll' ? (() => []) : doc0[k]});
run(`flow = {step: 'classify', aiRun: true, aiBusy: false, edits: {}, quiz: {}, intake: {borrowerName: 'Test Trading LLC'}, declaredCif: '1234567', files: [
  {name: 'a.pdf', key: 'aecb', src: 'ai', conf: 0.9, fileId: 'a'},
  {name: 'b.pdf', key: 'trade_licence', src: 'ai', conf: 0.9, fileId: 'b'},
  {name: 'c.pdf', key: '', skipped: true, src: 'human', fileId: 'c'}]};
  renderCoverage();`);
assert.strictEqual(bar.firstElementChild.style.width, '100%', bar.firstElementChild.style.width);
assert.ok(bar.classList.contains('done'));
assert.ok(/2 classified, 1 skipped/.test(cts.innerHTML), cts.innerHTML);
// An undecided file still keeps it short of 100%.
run(`flow.files[2].skipped = undefined; renderCoverage();`);
assert.strictEqual(bar.firstElementChild.style.width, '67%');
assert.ok(!bar.classList.contains('done'));
console.log('uat-ui-28nov-ok');
