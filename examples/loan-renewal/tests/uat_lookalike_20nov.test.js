// UAT 20 Nov: a co-borrower whose name looks like the borrower's (Al Tamim Elect. Ware Tr.
// / Al Tamani Switchgear) is called out on Declare and Classify, and each file whose party
// disagrees with the name or CIF it prints is marked "check party".
// node tests/uat_lookalike_20nov.test.js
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
run(`renderQuiz = () => {}; flowSave = () => {}; renderCoverage = () => {};`);
// Which pairs look alike
const like = (a, b) => run(`_lookAlikeNames(${JSON.stringify(a)}, ${JSON.stringify(b)})`);
assert.ok(like('Al Tamim Elect. Ware Tr. LLC', 'Al Tamani Switchgear Assembly LLC – Sole Proprietorship'), 'tamim/tamani');
assert.ok(like('NEBULA MIDDLE EAST TR', 'Nebula Extruplast Polymer Industry L.L.C'), 'nebula sister');
assert.ok(like('Lumora Lighting Sharjah', 'Lumora Lighting Dubai'), 'same name two emirates');
assert.ok(like('Bluedot Enviromental Cleaning Services LLC', 'BLUEDOT ENVIRONMENTAL CLEANING SERVICES L.L.C'), 'near spelling');
assert.ok(!like('Bluedot Enviromental Cleaning Services LLC', 'Lavorini Trading LLC'), 'unrelated');
assert.ok(!like('Grantix Technical Services LLC', 'Pole Star General Trading LLC'), 'unrelated 2');
assert.ok(!like('Al Tamim Elect. Ware Tr. LLC', 'Al Noor Building Materials Trading'), 'only Al shared');
assert.ok(!like('Brightway Gen. Trdg. LLC', 'Okavia FZE'), 'unrelated 3');
// The Al Tamim case as declared
const intake = {structure: 'joint', borrowerName: 'Al Tamim Elect. Ware Tr. LLC',
  coBorrowerNames: 'Al Tamani Switchgear Assembly LLC – Sole Proprietorship',
  partyCifs: {altamaniswitchgearassemblysoleproprietorship: '9094029'},
  relatedPartyNames: 'Al Tamim Elect. Ware Tr. LLC  Branch 1; Eco Fibrecore Industry LLC'};
const files = [
  {name: 'TL tamim.pdf', key: 'trade_licence', party: 'borrower', subject: 'Al Tamim Elect. Ware Tr. LLC', src: 'ai'},
  {name: 'TL tamani.pdf', key: 'trade_licence', party: 'borrower', subject: 'AL TAMANI SWITCHGEAR ASSEMBLY LLC - SOLE PROPRIETORSHIP', src: 'ai'},
  {name: 'cmr co.pdf', key: 'cmr', party: 'coborrower', subject: 'Al Tamim Elect. Ware Tr. LLC', cif: '9007889', src: 'ai'},
  {name: 'cmr co2.pdf', key: 'cmr', party: 'coborrower', subject: 'Al Tamani Switchgear Assembly LLC – Sole Proprietorship', cif: '9094029', src: 'ai'},
  {name: 'aecb.pdf', key: 'aecb', party: 'borrower', subject: 'AL TAMIM ELECT WARE TR LLC BRANCH 2', src: 'ai'},
  {name: 'TL tamani hand.pdf', key: 'trade_licence', party: 'borrower', subject: 'Al Tamani Switchgear Assembly LLC – Sole Proprietorship', src: 'human', partySetByHand: true},
  {name: 'eco.pdf', key: 'cbrb', party: 'related', subject: 'Eco Fibrecore Industry LLC', src: 'ai'},
];
run(`flow = {step: 'classify', declaredCif: '9007889', files: ${JSON.stringify(files)}, quiz: {limit: 'joint'}, intake: ${JSON.stringify(intake)}};`);
const look = J(`_borrowerLookAlikes()`);
assert.ok(look && look.like.length === 1 && look.b.cif === '9007889' && look.like[0].cif === '9094029', 'lookalikes with CIFs');
const flags = J(`flow.files.map(f => _partyLookAlikeFlag(f, _borrowerLookAlikes()))`);
assert.strictEqual(flags[0], '', 'borrower licence on the borrower side');
assert.ok(/Tagged Borrower, but this document is .*a co-borrower/i.test(flags[1]), 'co-borrower licence tagged borrower: ' + flags[1]);
assert.ok(/Tagged Co-borrower, but this document is .*the borrower/.test(flags[2]), 'borrower CIF tagged co-borrower: ' + flags[2]);
assert.strictEqual(flags[3], '', 'co-borrower CMR on its side');
assert.ok(/neither the borrower nor the co-borrower/.test(flags[4]), 'undeclared branch: ' + flags[4]);
assert.strictEqual(flags[5], '', 'a party the analyst picked by hand stays unflagged');
assert.strictEqual(flags[6], '', 'related entity not checked');
// Classify tray: the banner names both, with CIFs, and counts the flagged files.
const tray = {innerHTML: '', contains: () => false};
const doc0 = ctx.document;
ctx.document = new Proxy({}, {get: (t, k) => k === 'getElementById' ? (id => id === 'cTray' ? tray : doc0.getElementById(id))
  : k === 'querySelectorAll' ? (() => []) : k === 'activeElement' ? null : doc0[k]});
run(`renderClassify()`);
assert.ok(/names look alike/.test(tray.innerHTML), 'banner');
assert.ok(/Al Tamim Elect\. Ware Tr\. LLC<\/span> \(CIF 9007889\)/.test(tray.innerHTML), 'borrower named with CIF');
assert.ok(/\(CIF 9094029\)/.test(tray.innerHTML), 'co-borrower CIF');
// 23 Nov: every file of the look-alike pair is Low confidence until its party is
// confirmed - not only the three whose tag contradicts the name or CIF printed.
assert.ok(/4 files are marked <i>Low<\/i> below/.test(tray.innerHTML), 'count');
assert.strictEqual((tray.innerHTML.match(/<span class="fcf low"[^>]*>Low \u00b7 names alike<\/span>/g) || []).length, 4, 'four Low pills');
assert.strictEqual((tray.innerHTML.match(/>Party is right<\/button>/g) || []).length, 4, 'each can be confirmed');
// No co-borrower that looks alike: no banner, no chips.
// (23 Nov: a related entity named like the borrower is flagged too, so the branch goes.)
run(`flow.intake.coBorrowerNames = 'Eco Fibrecore Industry LLC'; flow.intake.partyCifs = {ecofibrecoreindustry: '1234567'}; flow.intake.relatedPartyNames = 'Blue Harbour Foods LLC';`);
run(`renderClassify()`);
assert.ok(!/<div>Co-borrower: <span class="flookn">/.test(tray.innerHTML), 'unrelated co-borrower: not flagged');
console.log('ok uat_lookalike_20nov');
