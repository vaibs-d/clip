// UAT 29 Oct (Brightway / Bluedot): the PY LA reference, the PY conduct figures and
// the Related Party band's overflow. Runs the page's own script in a sandbox (DOM
// stubbed) against synthetic packs:  node tests/brightway_r2.test.js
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
const S = stub(), store = {};
const ctx = {console, setTimeout: () => 0, clearTimeout(){}, setInterval: () => 0, clearInterval(){},
  requestAnimationFrame: () => 0, document: S, location: {hash: '', search: '', pathname: '/', href: 'http://x/'},
  navigator: {userAgent: 'node', clipboard: S},
  localStorage: {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; }},
  sessionStorage: {getItem: () => null, setItem(){}, removeItem(){}}, fetch: () => new Promise(() => {}),
  getComputedStyle: () => S, matchMedia: () => ({matches: false, addEventListener(){}, addListener(){}}), history: S,
  MutationObserver: function(){ return S; }, ResizeObserver: function(){ return S; }, IntersectionObserver: function(){ return S; },
  addEventListener(){}, removeEventListener(){}, performance: {now: () => Date.now()}, URL, URLSearchParams,
  TextEncoder, TextDecoder, Blob: function(){ return S; }, FileReader: function(){ return S; }, Event: function(){ return S; },
  CustomEvent: function(){ return S; }, HTMLElement: function(){}, atob: s => Buffer.from(s, 'base64').toString('binary'),
  btoa: s => Buffer.from(s, 'binary').toString('base64'), structuredClone};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(script, ctx, {filename: 'index.js'});
const run = code => vm.runInContext(code, ctx);

function load(intake, exts){
  ctx.__intake = intake; ctx.__exts = exts;
  run(`state = {caseId: 'T', cif: '1000001', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__intake)), declaredName: __intake.borrowerName || ''};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__exts))); cvInvalidate();`);
}
function cell(ref){
  ctx.__ref = ref;
  return run(`(() => { const [s, a] = __ref.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
    const c = secCells(sec).find(x => x.addr === a); const v = cellValue(sec, c); return v ? v.v : null; })()`);
}

const struct = {_file: 'Structure_Sheet.xlsx', _fileId: 's0', _party: 'borrower', structure_date: '13-Oct-2026'};

// ---- 1a: the PY LA's own LAF#, not its "PY LA Reference No." column ----------------
// One prior-LA workbook, two chunks: the Portfolio sheet's PY column (the LA before
// it) merges first; the Assessment Note's LAF No. is the workbook's own reference.
const pyPack = {
  'structure#part0': struct,
  'la_prior#part0': {_file: 'PY LA.xlsm', _fileId: 'p0', _pages: 'sheet Portfolio', la_reference_no: 'PM/MAY/2024/1863',
    _evidence: {la_reference_no: 'Portfolio sheet > col 32 PY LA Reference No.'},
    _quotes: {la_reference_no: 'PY LA Reference No. PM/MAY/2024/1863'}},
  'la_prior#part2': {_file: 'PY LA.xlsm', _fileId: 'p0', _pages: 'sheet Assessement Note', la_reference_no: 'PM/JUL/2025/610',
    _evidence: {la_reference_no: 'Assessment Note > Type of request row > LAF No.'}},
};
load({}, pyPack);
assert.strictEqual(cell('header!F5'), 'PM/JUL/2025/610');
assert.strictEqual(run('state.extractions.la_prior.previous_la_reference_no'), 'PM/MAY/2024/1863');
// The RM's working LA for THIS cycle (own reference 2026) keeps its PY column read:
// there the PY reference is exactly what F5 asks for.
load({}, {
  'structure#part0': struct,
  'la_prior#part0': {_file: 'New LA.xlsx', _fileId: 'w0', la_reference_no: 'ER/SME/2025/523', current_expiry_date: '30-Jul-26',
    _evidence: {la_reference_no: 'COVER SUMMARY > PY LA Reference No.'}},
  'la_prior#part1': {_file: 'New LA.xlsx', _fileId: 'w0', la_reference_no: 'PM/JULY/2026/0916',
    _evidence: {la_reference_no: 'System checklist_BU > LA REF NUMBER'}},
});
assert.strictEqual(cell('header!F5'), 'ER/SME/2025/523');
// A PY-labelled read alone (no own reference in that file) from two years before
// this cycle is the LA before last year's too (UAT 2 Nov, Corvix 1): set aside.
load({}, {'structure#part0': struct, 'la_prior#part0': pyPack['la_prior#part0']});
assert.ok(!cell('header!F5'));
assert.strictEqual(run('state.extractions.la_prior.previous_la_reference_no'), 'PM/MAY/2024/1863');
// From last year it stands.
load({}, {'structure#part0': struct, 'la_prior#part0': {...pyPack['la_prior#part0'], la_reference_no: 'PM/MAY/2025/1863'}});
assert.strictEqual(cell('header!F5'), 'PM/MAY/2025/1863');

// ---- 5: PY 12M conduct Total on the spacer row 108 ---------------------------------
load({}, Object.assign({}, pyPack, {'la_prior#part3': {_file: 'PY LA.xlsm', _fileId: 'p0',
  conduct_12m_cto_aed: 9876000, conduct_12m_avg_balance_aed: 412000}}));
assert.strictEqual(cell('py_conduct!A108'), 'PY figures');
assert.strictEqual(cell('py_conduct!B108'), 9876);
assert.strictEqual(cell('py_conduct!C108'), 412);
// Nothing stated, nothing written - not even the label.
load({}, pyPack);
assert.strictEqual(cell('py_conduct!A108'), null);
assert.strictEqual(cell('py_conduct!B108'), null);
// Row 108 is outside the 12M band's SUM, so the Total does not move.
const sec = run("LA_SECTIONS.find(s => s.k === 'la_conduct_totals').it.find(i => i.a === 'B107').fx");
assert.ok(/B97:B106/.test(sec));

// ---- 7c: more related entities than the band's 7 rows ------------------------------
const names = ['Rel One LLC', 'Rel Two LLC', 'Rel Three LLC', 'Rel Four LLC', 'Rel Five LLC',
               'Rel Six LLC', 'Rel Seven LLC', 'Rel Eight LLC', 'Rel Nine LLC'];
load({relatedPartyNames: names.join('; ')}, {'structure#part0': struct});
for(let i = 0; i < 7; i++) assert.strictEqual(cell('related_party_details!A' + (298 + i)), names[i]);
// More than the template's seven rows: they run on, for the workbook to add rows.
assert.strictEqual(cell('related_party_details!A305'), 'Rel Eight LLC');
assert.strictEqual(cell('related_party_details!A306'), 'Rel Nine LLC');
const rpOver = run(`laWorkbookValues().overflow.find(t => t.r1 === 304)`);
assert.deepStrictEqual(Object.keys(rpOver.rows), ['305', '306']);
// Seven or fewer: no note.
load({relatedPartyNames: names.slice(0, 7).join('; ')}, {'structure#part0': struct});
const note2 = run(`(() => { const sec = LA_SECTIONS.find(x => x.k === 'related_party_details');
  const c = secCells(sec).find(x => x.addr === 'A304'); return cellValue(sec, c).note || ''; })()`);
assert.ok(!/more related/.test(note2), note2);
console.log('ok brightway_r2: PY LA reference, PY conduct row 108, related-party overflow');
