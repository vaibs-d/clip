// (harness copied from group_exposure.test.js)
// Theme 7 UAT fixes (26/27 Oct): group exposure per party, the CREL row, the SME
// security cap, the visa-sponsor join, establishment date off the licence, the
// CROPS guarantor order / own-report CIF, CMR past-dues nil and ALOC remarks.
// (Each case declares its borrower name, as the Declare step does: with no name
// and no structure sheet, caseName() and _entityOrder() call each other.)
// Loads the whole page script into a vm with a permissive DOM stub and resolves
// cells over SYNTHETIC extractions:  node tests/group_exposure.test.js
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function stub(){ const f = function(){ return stub(); };
  return new Proxy(f, {get(t, k){ if(k === Symbol.toPrimitive) return () => ''; if(k === 'length') return 0;
    if(k === Symbol.iterator) return function*(){}; if(k === 'then') return undefined; return stub(); },
    set(){ return true; }, apply(){ return stub(); }, construct(){ return stub(); }}); }
const store = {getItem(){ return null; }, setItem(){}, removeItem(){}};
const ctx = {console: {log(){}, warn(){}, error(){}, info(){}, debug(){}}, setTimeout: () => 0, clearTimeout(){},
  setInterval: () => 0, clearInterval(){}, document: stub(), localStorage: store, sessionStorage: store,
  navigator: {userAgent: 'node'}, location: {search: '', hash: '', href: 'http://x/', pathname: '/'}, history: stub(),
  fetch: () => new Promise(() => {}), requestAnimationFrame: () => 0, matchMedia: () => ({matches: false, addEventListener(){}}),
  getComputedStyle: () => stub(), addEventListener(){}, removeEventListener(){},
  MutationObserver: function(){ return {observe(){}, disconnect(){}}; }, ResizeObserver: function(){ return {observe(){}, disconnect(){}}; },
  IntersectionObserver: function(){ return {observe(){}, disconnect(){}}; }, URL, URLSearchParams, TextEncoder, TextDecoder,
  Blob: function(){}, FileReader: function(){}, atob: s => Buffer.from(s, 'base64').toString('binary'),
  btoa: s => Buffer.from(s, 'binary').toString('base64'), performance: {now: () => Date.now()}, Intl};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(script, ctx);
vm.runInContext('globalThis.__t = {get state(){ return state; }, set state(v){ state = v; }, get flow(){ return flow; }, set flow(v){ flow = v; }, applyExtractions, _machineValue, LA_SECTIONS};', ctx);
const T = ctx.__t;
vm.runInContext('globalThis.__f = {ensureCaseFilesIndexed, fileIdForCite, set api(fn){ apiJson = fn; }};', ctx);
const F = ctx.__f;
(async () => {
  // Let the page's own start-up (boot -> route) settle before staging the case.
  for(let i = 0; i < 20; i++) await new Promise(r => setImmediate(r));
  // The Brightway case lists its own 'PY LA.xlsm'; the workspace also holds Panavex's
  // (another customer, CIF 9644793) under the same name, listed after it.
  T.state = Object.assign(T.state || {}, {cif: '9626856', fileIds: {}, filesByName: {'PY LA.xlsm': 'file_brightway'}, _filesIndexedAt: 0});
  F.api = async () => ({files: [
    {id: 'file_brightway', name: 'PY LA.xlsm', tags: {cif: '9626856'}},
    {id: 'file_panavex', name: 'PY LA.xlsm', tags: {cif: '9644793'}},
    {id: 'file_staged', name: 'Structure.xlsx', tags: {cif: 'stg1730000000'}},
  ]});
  await F.ensureCaseFilesIndexed();
  assert.strictEqual(T.state.filesByName['PY LA.xlsm'], 'file_brightway');
  assert.strictEqual(F.fileIdForCite('Prior LA', 'PY LA.xlsm'), 'file_brightway');
  // A citation that carries its own file id never goes through the name index.
  assert.strictEqual(F.fileIdForCite('Prior LA', 'PY LA.xlsm', 'file_exact'), 'file_exact');
  // Index cold and the case does not list the name: another CIF's file is still refused.
  T.state = Object.assign(T.state, {filesByName: {}, _filesIndexedAt: 0});
  await F.ensureCaseFilesIndexed();
  assert.strictEqual(T.state.filesByName['PY LA.xlsm'], 'file_brightway');
  console.log('ok file_index: a same-named file of another customer never replaces the case\'s own');
})().catch(e => { console.error(e); process.exit(1); });
