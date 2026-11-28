// UAT catch-up call 26 Nov: pasting a list of related entity names did not capture them all.
// A list copied with tabs (a spreadsheet row) or old-style line breaks pasted as one run-on
// name, and a name with a bracket never closed took every later name into it.
// node tests/uat_paste_names_28nov.test.js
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
run(`renderQuiz = () => {}; flowSave = () => {};`);
const J = c => JSON.parse(JSON.stringify(run(c)));
const paste = (text, key = 'relatedPartyNames') => {
  ctx.__t = text;
  run(`flow = {step: 'declare', files: [], quiz: {}, intake: {}};
       flowPasteParty({clipboardData: {getData: () => __t}, preventDefault(){}}, '${key}')`);
  return J(`_partyNames('${key}')`);
};
const three = ['Alpha Trading LLC', 'Beta Metals FZE', 'Gamma Foods LLC'];
// Every kind of line break separates names, and so does a tab (cells copied from a row).
assert.deepStrictEqual(paste('Alpha Trading LLC\r\nBeta Metals FZE\r\nGamma Foods LLC'), three, 'CRLF');
assert.deepStrictEqual(paste('Alpha Trading LLC\rBeta Metals FZE\rGamma Foods LLC'), three, 'CR');
assert.deepStrictEqual(paste('Alpha Trading LLC\tBeta Metals FZE\tGamma Foods LLC'), three, 'tabs');
assert.deepStrictEqual(paste('Alpha Trading LLC Beta Metals FZE Gamma Foods LLC'), three, 'unicode breaks');
// A name with its CIF in the next column stays one party, the CIF beside it.
assert.deepStrictEqual(paste('Alpha Trading LLC\t1234567\r\nBeta Metals FZE\t7654321'), ['Alpha Trading LLC', 'Beta Metals FZE']);
assert.strictEqual(run(`flow.intake.partyCifs[_nameKey('Beta Metals FZE')]`), '7654321');
// A bracket opened and never closed keeps its own name; the names after it stay names.
assert.deepStrictEqual(paste('Alpha Trading LLC (Dubai\nBeta Metals FZE\nGamma Foods LLC'),
  ['Alpha Trading LLC (Dubai', 'Beta Metals FZE', 'Gamma Foods LLC'], 'open bracket');
assert.deepStrictEqual(paste('Alpha Trading LLC (Dubai; Beta Metals FZE; Gamma Foods LLC; Delta Steel LLC'),
  ['Alpha Trading LLC (Dubai', 'Beta Metals FZE', 'Gamma Foods LLC', 'Delta Steel LLC'], 'open bracket, semicolons');
// A name the split cut at its bracket still comes back whole (as before).
assert.deepStrictEqual(paste('Beta LLC, Right Source (Branch -, Qusais), Gamma LLC'),
  ['Beta LLC', 'Right Source (Branch - Qusais)', 'Gamma LLC'], 'cut bracket');
// A single name with no separator still pastes into the box as usual.
ctx.__p = false;
run(`flowPasteParty({clipboardData: {getData: () => 'Alpha Trading LLC'}, preventDefault(){ __p = true; }}, 'relatedPartyNames')`);
assert.strictEqual(ctx.__p, false);
console.log('uat_paste_names_28nov: ok');
