// Replays stored case data through this release's own LA logic, for the Testing status
// page's retest: node tools/uat_replay.js IN.json OUT.json
//   IN:  {cases: {caseId: {extractions: {docType: data}, intake: {...}}}}
//   OUT: {cases: {caseId: {values: {addr: value}}} | {error}}}
// The page's script runs in a sandbox with the DOM stubbed - the same code that paints the
// review grid, so a retest checks what the reviewer sees, not a second copy that drifts.
const fs = require('fs'), path = require('path'), vm = require('vm');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function sandbox(){
  const f = function(){ return P; };
  const P = new Proxy(f, {get(t, k){
    if(k === Symbol.toPrimitive) return () => ''; if(k === 'length') return 0;
    if(k === Symbol.iterator) return function*(){}; if(k === 'then') return undefined; return P; },
    set(){ return true; }, apply(){ return P; }, construct(){ return P; }});
  const ctx = {console: {log(){}, error(){}, warn(){}}, setTimeout: () => 0, clearTimeout(){}, setInterval: () => 0,
    clearInterval(){}, requestAnimationFrame: () => 0, document: P, location: {hash: '', search: '', pathname: '/', href: 'http://x/'},
    navigator: {userAgent: 'node', clipboard: P}, localStorage: {getItem: () => null, setItem(){}, removeItem(){}},
    sessionStorage: {getItem: () => null, setItem(){}, removeItem(){}}, fetch: () => new Promise(() => {}),
    getComputedStyle: () => P, matchMedia: () => ({matches: false, addEventListener(){}, addListener(){}}), history: P,
    MutationObserver: function(){ return P; }, ResizeObserver: function(){ return P; }, IntersectionObserver: function(){ return P; },
    addEventListener(){}, removeEventListener(){}, performance: {now: () => Date.now()}, URL, URLSearchParams,
    TextEncoder, TextDecoder, Blob: function(){ return P; }, FileReader: function(){ return P; }, Event: function(){ return P; },
    CustomEvent: function(){ return P; }, HTMLElement: function(){}, atob: s => Buffer.from(s, 'base64').toString('binary'),
    btoa: s => Buffer.from(s, 'binary').toString('base64'), crypto: require('crypto').webcrypto, Intl,
    structuredClone: x => JSON.parse(JSON.stringify(x))};
  ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
  vm.createContext(ctx);
  vm.runInContext(script, ctx);
  return ctx;
}
const [inPath, outPath] = process.argv.slice(2);
const input = JSON.parse(fs.readFileSync(inPath, 'utf8'));
const out = {cases: {}};
for(const [caseId, c] of Object.entries(input.cases || {})){
  try{
    const ctx = sandbox();
    const intake = JSON.parse(JSON.stringify(c.intake || {}));
    try{ vm.runInContext('_healPartyNames', ctx)(intake); }catch(e){}
    ctx.__r = c.extractions || {}; ctx.__i = intake; ctx.__id = caseId;
    vm.runInContext(`state = {caseId: __id, cif: __id.split('-')[1], extractions: {}, rawExtractions: {}, citations: {}, files: [], extractionsLoaded: true};
      flow = {step: 'review', files: [], quiz: {}, edits: {}, clsParty: 'all', declaredName: __i.borrowerName || '', intake: __i};
      cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__r))); cvInvalidate();`, ctx);
    const values = JSON.parse(vm.runInContext('JSON.stringify(laWorkbookValues().values.LA || {})', ctx));
    out.cases[caseId] = {values};
  }catch(e){
    out.cases[caseId] = {error: String(e && e.message || e).slice(0, 300)};
  }
}
fs.writeFileSync(outPath, JSON.stringify(out));
