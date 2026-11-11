// UAT 11 Nov, Lumora Lighting (LA-9011441): the borrower and a co-borrower share one
// legal name (Sharjah and Dubai), and only the CIF tells their papers apart. The
// Declare step asks for each co-borrower's CIF in a box of its own, does not continue
// without one, and sends it to the classifier with the roster.
//   node tests/uat_cocif_11nov.test.js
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
const gap = () => run(`_declareGap()`);
const fresh = () => run(`flow = {quiz: {limit: 'joint'}, intake: {}, files: [], committed: false, declaredCif: '2500001', declaredName: 'Acme Lighting Trading L.L.C'};
  flowSave = () => {}; renderQuiz = () => {};`);

// A named co-borrower with no CIF holds the Declare step, and the message names it.
fresh();
run(`flow.intake.coBorrowerNames = 'Acme Lighting Trading L.L.C; Beta Lighting Trading L.L.C'`);
assert.ok(/CIF/.test(gap()) && /Acme Lighting/.test(gap()) && /Beta Lighting/.test(gap()), gap());

// The CIF box sets it beside the name; one still missing is named alone.
run(`flowSetPartyCif('coBorrowerNames', 0, '2700001')`);
assert.strictEqual(run(`flow.intake.partyCifs[_nameKey('Acme Lighting Trading L.L.C')]`), '2700001');
assert.ok(/co-borrower Beta Lighting/.test(gap()), gap());
run(`flowSetPartyCif('coBorrowerNames', 1, ' 2700-002 ')`);
assert.strictEqual(gap(), '');

// The borrower's own CIF, or one CIF twice, is caught.
run(`flowSetPartyCif('coBorrowerNames', 0, '02500001')`);
assert.ok(/borrower's own CIF/.test(gap()), gap());
run(`flowSetPartyCif('coBorrowerNames', 0, '2700002')`);
assert.ok(/same CIF/.test(gap()), gap());

// Clearing the box removes the CIF; a party declared by CIF alone needs no box.
run(`flowSetPartyCif('coBorrowerNames', 0, '')`);
assert.strictEqual(run(`_coCif('Acme Lighting Trading L.L.C')`), '');
fresh();
run(`flow.intake.coBorrowerNames = 'CIF 9598308'`);
assert.strictEqual(gap(), '');

// Name and CIF typed in their two boxes land as one party with its CIF.
fresh();
run(`document = {getElementById: id => id === 'fpadd-coBorrowerNames' ? {value: 'Gamma Trading LLC', focus(){}} : id === 'fpaddcif-coBorrowerNames' ? {value: '2700003'} : null,
                 querySelector: () => null, querySelectorAll: () => []}`);
run(`flowAddParty('coBorrowerNames')`);
ctx.__S = S; run(`document = __S`);
assert.strictEqual(run(`flow.intake.coBorrowerNames`), 'Gamma Trading LLC');
assert.strictEqual(run(`_coCif('Gamma Trading LLC')`), '2700003');

// The classifier's roster carries every co-borrower's CIF beside its name.
fresh();
run(`flow.intake.coBorrowerNames = 'Acme Lighting Trading L.L.C; Beta Lighting Trading L.L.C';
     flow.intake.partyCifs = {[_nameKey('Acme Lighting Trading L.L.C')]: '2700001', [_nameKey('Beta Lighting Trading L.L.C')]: '2700002'}`);
const r = run(`_clsRoster()`);
assert.deepStrictEqual(JSON.parse(JSON.stringify(r.cifs.coBorrowerNames)), {'Acme Lighting Trading L.L.C': '2700001', 'Beta Lighting Trading L.L.C': '2700002'});
assert.strictEqual(r.caseCif, '2500001');

// The chip shows a CIF box per co-borrower (marked while empty), and other lists keep the plain tag.
run(`flow.intake.partyCifs = {[_nameKey('Acme Lighting Trading L.L.C')]: '2700001'}`);
const row = run(`_partyListHtml('coBorrowerNames', 'Co-borrowers', 'Add co-borrower')`);
assert.strictEqual((row.match(/class="fpcifin/g) || []).length, 2, row);
assert.strictEqual((row.match(/fpcifin need/g) || []).length, 1, row);
assert.ok(/fpaddcif-coBorrowerNames/.test(row) && /Each co-borrower needs its CIF/.test(row), row);
run(`flow.intake.guarantorNames = 'John Doe'; flow.intake.partyCifs[_nameKey('John Doe')] = '1234567'`);
const g = run(`_partyListHtml('guarantorNames', 'Guarantors', 'Add guarantor')`);
assert.ok(!/fpcifin|fpaddcif/.test(g) && /CIF 1234567/.test(g), g);

// A committed case is never held: the gate is for a new declaration only.
fresh();
run(`flow.committed = true; flow.intake.coBorrowerNames = 'Beta Lighting Trading L.L.C'; flow.files = [{key: 'trade_licence', fileId: 'f1'}]`);
run(`window.__started = 0; ensureCaseStarted = async () => { window.__started++; }`);
assert.ok(/CIF/.test(gap()));
assert.strictEqual(run(`!flow.committed && _declareGap()`), false);

// The Classify grid: a borrower and a co-borrower of one name are two rows. The borrower
// row carries the case CIF (not the namesake's), and a file's CIF, then its tag, picks the row.
fresh();
run(`flow.intake.coBorrowerNames = 'Acme Lighting Trading L.L.C; Beta Lighting Trading L.L.C';
     flow.intake.partyCifs = {[_nameKey('Acme Lighting Trading L.L.C')]: '2700001'}`);
const rows = JSON.parse(JSON.stringify(run(`_declaredRows()`)));
assert.strictEqual(rows.find(r => r.k === 'borrower').cif, '2500001');
assert.strictEqual(rows.find(r => r.k === 'coborrower' && /Acme/.test(r.name)).cif, '2700001');
const rowOf = f => { ctx.__f = f; return run(`(() => { const r = _fileRow(__f, _declaredRows()); return r ? r.k + '|' + r.name : null; })()`); };
assert.strictEqual(rowOf({name: 'TL.pdf', key: 'trade_licence', party: 'borrower', subject: 'ACME LIGHTING TRADING LLC', cif: '2700001'}), 'coborrower|Acme Lighting Trading L.L.C');
assert.strictEqual(rowOf({name: 'TL.pdf', key: 'trade_licence', party: 'coborrower', subject: 'ACME LIGHTING TRADING LLC'}), 'coborrower|Acme Lighting Trading L.L.C');
assert.strictEqual(rowOf({name: 'AFS.pdf', key: 'financials', party: 'borrower', subject: 'Acme Lighting Trading LLC'}), 'borrower|Acme Lighting Trading L.L.C');
assert.strictEqual(rowOf({name: 'AFS.pdf', key: 'financials', party: 'borrower', subject: 'Acme Lighting Trading LLC', cif: '2500001'}), 'borrower|Acme Lighting Trading L.L.C');
// One company declared as co-borrower AND related keeps its co-borrower row, whatever the tag.
run(`flow.intake.relatedPartyNames = 'Beta Lighting Trading LLC'`);
assert.strictEqual(rowOf({name: 'VAT.pdf', key: 'vat_returns', party: 'related', subject: 'Beta Lighting Trading LLC'}), 'coborrower|Beta Lighting Trading L.L.C');

// A case reopened from the server gets each file's AI party, subject and CIF back.
assert.ok(/f\.party = it\.aiParty/.test(script) && /f\.subject = it\.aiSubject/.test(script) && /f\.cif = String\(it\.aiCif\)/.test(script));
const py = fs.readFileSync(path.join(__dirname, '..', 'src', 'agent.py'), 'utf8');
assert.ok(/"aiParty": ai\.get\("party"\)/.test(py) && /"aiSubject": ai\.get\("subjectName"\)/.test(py));

console.log('ok uat_cocif_11nov: co-borrower CIF box, Declare gate, roster CIFs, namesake rows, reopened party');
