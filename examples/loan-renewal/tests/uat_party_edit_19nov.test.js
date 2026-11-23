// UAT 19 Nov: a declared co-borrower, guarantor, corporate guarantor or related entity
// can be edited in place (name, CIF, licence), not only removed and typed again.
// node tests/uat_party_edit_19nov.test.js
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
for(const key of ['guarantorNames', 'corpGuarantorNames', 'relatedPartyNames', 'coBorrowerNames']){
  run(`flow = {step: 'declare', files: [], quiz: {}, intake: {}};`);
  run(`flowAddParty('${key}', 'ALPHA LLC CIF 1111111; BETA TRADNG TL 55555 CIF 2222222; GAMMA FZE')`);
  assert.deepStrictEqual(J(`_partyNames('${key}')`), ['ALPHA LLC', 'BETA TRADNG', 'GAMMA FZE'], key);
  // Click the name: an edit box opens with the name, licence and CIF as typed.
  run(`flowEditParty('${key}', 1)`);
  const html = run(`_partyListHtml('${key}', 'L', 'Add')`);
  assert.ok(/id="fpedit-/.test(html), key + ' edit box');
  const want = (key === 'coBorrowerNames' || key === 'relatedPartyNames') ? 'BETA TRADNG TL 55555' : 'BETA TRADNG TL 55555 CIF 2222222';
  assert.strictEqual(run(`_partyEditText('${key}', 'BETA TRADNG')`), want, key);
  // Fix the spelling and the CIF: it stays second, the old name's CIF goes.
  const nv = (key === 'coBorrowerNames' || key === 'relatedPartyNames') ? 'BETA TRADING TL 55555' : 'BETA TRADING TL 55555 CIF 3333333';
  run(`flowCommitPartyEdit('${key}', 1, ${JSON.stringify(nv)})`);
  assert.deepStrictEqual(J(`_partyNames('${key}')`), ['ALPHA LLC', 'BETA TRADING', 'GAMMA FZE'], key);
  const cifs = J(`flow.intake.partyCifs`), lics = J(`flow.intake.partyLicences`);
  assert.strictEqual(cifs[run(`_nameKey('BETA TRADING')`)], (key === 'coBorrowerNames' || key === 'relatedPartyNames') ? '2222222' : '3333333', key + ' cif');
  assert.strictEqual(lics[run(`_nameKey('BETA TRADING')`)], '55555', key + ' licence');
  assert.ok(!(run(`_nameKey('BETA TRADNG')`) in cifs), key + ' old cif dropped');
  assert.strictEqual(run(`flow.partyEdit`), null);
  // A blur after Enter does nothing more.
  run(`flowCommitPartyEdit('${key}', 1, 'SOMETHING ELSE')`);
  assert.deepStrictEqual(J(`_partyNames('${key}')`), ['ALPHA LLC', 'BETA TRADING', 'GAMMA FZE'], key);
  // Esc leaves it as it was.
  run(`flowEditParty('${key}', 0); flowEditParty(null); flowCommitPartyEdit('${key}', 0, 'ZZZ')`);
  assert.deepStrictEqual(J(`_partyNames('${key}')`), ['ALPHA LLC', 'BETA TRADING', 'GAMMA FZE'], key);
  // A party declared by CIF alone gets its name.
  run(`flow.intake.partyCifs = {}; flow.intake['${key}'] = ''; flowAddParty('${key}', 'CIF 9835906')`);
  run(`flowEditParty('${key}', 0); flowCommitPartyEdit('${key}', 0, 'DELTA LLC CIF 9835906')`);
  assert.deepStrictEqual(J(`_partyNames('${key}')`), ['DELTA LLC'], key);
  assert.strictEqual(J(`flow.intake.partyCifs`)[run(`_nameKey('DELTA LLC')`)], '9835906', key);
  run(`flow.intake['${key}'] = 'ALPHA LLC; BETA TRADING; GAMMA FZE; DELTA LLC'`);
  // Clearing the text removes the party.
  run(`flowEditParty('${key}', 2); flowCommitPartyEdit('${key}', 2, '')`);
  assert.deepStrictEqual(J(`_partyNames('${key}')`), ['ALPHA LLC', 'BETA TRADING', 'DELTA LLC'], key);
}
// A name on two lists keeps its CIF on the other when edited on one.
run(`flow = {step: 'declare', files: [], quiz: {}, intake: {}};`);
run(`flowAddParty('relatedPartyNames', 'OMEGA LLC CIF 9724201'); flowAddParty('corpGuarantorNames', 'OMEGA LLC')`);
run(`flowEditParty('corpGuarantorNames', 0); flowCommitPartyEdit('corpGuarantorNames', 0, 'OMEGA HOLDING LLC')`);
assert.strictEqual(J(`flow.intake.partyCifs`)[run(`_nameKey('OMEGA LLC')`)], '9724201');
console.log('ok uat_party_edit_19nov');
