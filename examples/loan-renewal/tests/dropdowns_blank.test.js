// UAT call 10 Nov (Pradeep): in phase 1 every dropdown in the LA starts unselected - a
// pre-picked Yes / No reads as an assessment CLIP made. Only the reviewer's own answers on
// the Declare step carry over, and a value the reviewer picks always stands.
//   node tests/dropdowns_blank.test.js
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
function load(intake, exts, _opts){
  ctx.__i = intake; ctx.__e = exts;
  run(`state = {caseId: 'LA-1', cif: '9007889', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: '9007889'};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cell = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  let c = secCells(sec).find(x => x.addr === a); const v = cellValue(sec, c); return v ? v.v : null; })()`); };

// Every list-validated cell of the template is known, on every sheet.
assert.ok(run(`_LA_DD_SET.has('LA!K29') && _LA_DD_SET.has('LA!I77') && _LA_DD_SET.has('LA!D5') && _LA_DD_SET.has('SICR checklist!D11')`));
assert.ok(!run(`_LA_DD_SET.has('LA!A29')`));   // OD limit is a figure, not a list

load({borrowerName: 'ALPHA LLC'}, {'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower'},
  'trade_licence#part0': {company_name: 'ALPHA LLC', legal_form: 'Limited Liability Company', _file: 'tl.pdf', _party: 'borrower',
    partners: [{name: 'John Smith', nationality: 'India', share_percentage: 100, role: 'Partner'}]},
  'la_prior#part0': {_file: 'py.xlsx', expat_risk: 'Yes', overseas_risk: 'No', name_lending: 'No'}});
// Product type no longer defaults to TWC; Expat / Overseas / Name Lending are not carried from the PY LA.
for(const ref of ['header!D5', 'header!B21', 'header!E21', 'header!H21', 'profile!D59', 'ownership!C77'])
  assert.strictEqual(cell(ref), null, ref);
// What CLIP read stays as a hint in the note.
assert.ok(/left unselected/.test(run(`(() => { const s = LA_SECTIONS.find(x => x.k === 'header'); return cellValue(s, secCells(s).find(c => c.addr === 'B21')).note; })()`)));
// The reviewer's pick stands.
run(`flow.edits['header!B21'] = {value: 'Yes'}; cvInvalidate();`);
assert.strictEqual(cell('header!B21'), 'Yes');
// A Declare-step answer carries over.
run(`flow.quiz = {latype: 'nonfinancial', simplified: 'yes'}; flow.intake.productType = 'TWC'; cvInvalidate();`);
assert.strictEqual(cell('header!G5'), 'Non-Financial LA');
assert.strictEqual(cell('header!I5'), 'Yes');
assert.strictEqual(cell('header!D5'), 'TWC');
// The workbook writes none of the blanked dropdowns.
const wb = JSON.parse(run(`JSON.stringify(laWorkbookValues().values.LA || {})`));
for(const a of ['E21', 'H21', 'D59', 'C77']) assert.ok(!(a in wb), a);
// Mobile numbers are manual until Finacle (phase 2): not read off an ID or licence.
load({borrowerName: 'ALPHA LLC'}, {'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower',
    guarantors: [{name: 'John Smith', guarantor_kind: 'personal'}]},
  'trade_licence#part0': {company_name: 'ALPHA LLC', _file: 'tl.pdf', _party: 'borrower',
    partners: ['Omar Haddad', 'Priya Menon', 'Liang Zhao', 'Fatima Noor', 'Ravi Kumar', 'Elena Petrova', 'Tariq Aziz'].map((name, i) => ({name, share_percentage: i ? 10 : 40, role: 'Partner', signatory: 'Yes'}))},
  'id#part0': {_file: 'eid.pdf', individuals: [{name: 'John Smith', mobile: '0501234567'}, {name: 'Omar Haddad', mobile: '0507654321'}]}});
assert.strictEqual(cell('guarantors!H353'), null);
assert.strictEqual(cell('ownership!K77'), null);
// A seventh owner runs past the template's last dropdown row (82): still the reviewer's.
assert.ok(cell('ownership!A83'), 'seventh owner seated');
assert.strictEqual(cell('ownership!F83'), null);
assert.strictEqual(cell('ownership!C83'), null);
console.log('ok dropdowns_blank: LA dropdowns start unselected; declared answers and picks stand');
