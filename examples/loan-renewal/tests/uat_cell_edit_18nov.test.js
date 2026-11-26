// UAT 17 Nov (Shamira 9572275 C236 / C239): a remark cell opens in a multi-line box so its
// one-line-per-party breaks survive an edit; Save with nothing changed stores no entry.
// node tests/uat_cell_edit_18nov.test.js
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
(async () => {
  run(`flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: {}};`);
  const sec = run(`LA_SECTIONS.find(s => s.k === 'pre_screening')`);
  const c236 = run(`secCells(LA_SECTIONS.find(s => s.k === 'pre_screening')).find(c => c.addr === 'C236')`);
  assert.ok(c236 && c236.it.ty === 'prose');
  // Which cells get the multi-line box.
  assert.strictEqual(run(`_multiLineCell({ty: 'prose'}, '')`), true);
  assert.strictEqual(run(`_multiLineCell({ty: 'text'}, 'a\\nb')`), true);
  // Every text cell edits in a box that takes Shift+Enter (UAT 26 Nov), short ones too.
  assert.strictEqual(run(`_multiLineCell({ty: 'text'}, 'short')`), true);
  assert.strictEqual(run(`_multiLineCell({ty: 'money'}, '1200')`), false);

  // Saves: stub the store and the machine value.
  const machine = 'As per CBRB Reports Dated 15/10/2026:\n\nSHALIMAR - NIL Adverse Findings\nSALMAN - NIL Adverse Findings';
  ctx.__m = machine; ctx.__log = [];
  run(`_machineValue = () => ({v: __m});
       putEdit = async (s, a, v, was) => { __log.push(['put', s + '!' + a, v]); flow.edits[s + '!' + a] = {value: v}; };
       clearEdit = async (s, a) => { __log.push(['clear', s + '!' + a]); delete flow.edits[s + '!' + a]; };`);
  const save = async v => { ctx.__v = v; return await run(`_saveCellValue(LA_SECTIONS.find(s => s.k === 'pre_screening'),
      secCells(LA_SECTIONS.find(s => s.k === 'pre_screening')).find(c => c.addr === 'C236'), __v)`); };

  // Unchanged text (as a textarea returns it, trimmed): nothing stored.
  assert.strictEqual(await save(machine.trim()), 'No change');
  assert.strictEqual(ctx.__log.length, 0);
  // A real change keeps its line breaks.
  const edited = machine.replace('SALMAN - NIL', 'SALMAN - ENC match, cleared by RM');
  assert.strictEqual(await save(edited), 'Saved');
  assert.deepStrictEqual(JSON.parse(JSON.stringify(ctx.__log[0])), ['put', 'pre_screening!C236', edited]);
  assert.ok(ctx.__log[0][2].includes('\nSALMAN'));
  // Typed back to the machine text: the entry is cleared, not re-pinned.
  assert.strictEqual(await save(machine), 'Cleared - machine value restored');
  assert.deepStrictEqual(JSON.parse(JSON.stringify(ctx.__log[1])), ['clear', 'pre_screening!C236']);
  // Emptied: cleared as before (nothing to clear now).
  assert.strictEqual(await save(''), 'Cleared - machine value restored');
  assert.strictEqual(ctx.__log.length, 2);
  console.log('cell-edit-ok');
})().catch(e => { console.error(e); process.exit(1); });
