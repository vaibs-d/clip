// UAT 20 Nov: skipping a file is the analyst's decision. The type picker offers "Skip this
// file"; a skipped file is marked, needs no check and is left out of extraction; approval
// waits until every untyped file is typed or skipped (one click skips them all).
// node tests/uat_skip_file_20nov.test.js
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
// The quiz is not drawn in this sandbox: renderQuiz/flowSave are no-ops here.
run(`renderQuiz = () => {}; flowSave = () => {}; renderCoverage = () => {}; ensureCaseStarted = async () => { state = {cif: '1234567', uploaded: {}, filenames: {}, sizes: {}, fileIds: {}}; };`);
const J = c => JSON.parse(JSON.stringify(run(c)));
const tray = {innerHTML: '', contains: () => false}, note = {textContent: '', innerHTML: ''};
const doc0 = ctx.document;
ctx.document = new Proxy({}, {get: (t, k) => k === 'getElementById' ? (id => id === 'cTray' ? tray : id === 'classNote' ? note : doc0.getElementById(id))
  : k === 'querySelectorAll' ? (() => []) : k === 'activeElement' ? null : doc0[k]});
run(`flow = {step: 'classify', aiRun: true, files: [
  {name: 'aecb.pdf', key: 'aecb', src: 'ai', conf: 0.9, fileId: 'a'},
  {name: 'scan001.pdf', key: '', src: 'ai', fileId: 'b'},
  {name: 'brochure.pdf', key: '', src: 'ai', fileId: 'c'}], quiz: {}, declaredCif: '1234567', declaredName: 'Test LLC', intake: {borrowerName: 'Test LLC'}};`);
run(`renderClassify()`);
assert.ok(/value="__skip__">Skip this file/.test(tray.innerHTML), 'skip option offered');
// Approval waits for a decision on the two untyped files.
let posted = 0; run(`apiJsonReq = async () => { globalThis.__posted = 1; return {runId: 'r'}; }`);
run(`flowApproveDocs()`);
assert.ok(/2 files have no type/.test(note.innerHTML) && /flowSkipUndecided\(\)/.test(note.innerHTML), 'blocked: ' + note.innerHTML);
assert.ok(!ctx.__posted, 'nothing sent');
// The analyst skips one by hand: marked, not checked, not unclassified.
run(`flowSetType(1, '__skip__')`);
const f1 = J(`flow.files[1]`);
assert.ok(f1.skipped && f1.key === '' && f1.src === 'human' && f1.was === 'not typed', JSON.stringify(f1));
assert.ok(!run(`_flowNeedsCheck(flow.files[1])`), 'no check');
run(`flow.clsFilter = 'all'; renderClassify()`);
assert.ok(/value="__skip__" selected/.test(tray.innerHTML) && />skipped</.test(tray.innerHTML), 'row shows skipped');
assert.deepStrictEqual(J(`_flowUndecided().map(f => f.name)`), ['brochure.pdf']);
// One click skips the rest; approval then goes ahead with the typed file only.
run(`flowSkipUndecided()`);
assert.strictEqual(J(`_flowUndecided()`).length, 0);
run(`runResult = async () => ({output: {status: 'extracting'}}); say = () => {}; setStep = () => {}; flowGo = () => {}; renderDocs = () => {}; state = {cif: "1234567", uploaded: {}}; state.uploaded = {}; state.filenames = {}; state.sizes = {}; state.fileIds = {};`);
let body = null;
run(`apiJsonReq = async (u, o) => { globalThis.__body = JSON.parse(o.body); return {runId: 'r'}; }`);
(async () => {
  // let the app's own start-up settle first: it resets the case state
  await new Promise(r => setTimeout(r, 200));
  await run(`flowApproveDocs()`);
  body = ctx.__body;
  assert.ok(body && body.payload.assignments.length === 1 && body.payload.assignments[0].fileId === 'a', JSON.stringify(body));
  // Picking a type again un-skips the file.
  run(`flowSetType(2, 'invoice')`);
  assert.ok(!run(`flow.files[2].skipped`) && run(`flow.files[2].key`) === 'invoice', 'un-skip');
  console.log('ok uat_skip_file_20nov');
})().catch(e => { console.error(e); process.exit(1); });
