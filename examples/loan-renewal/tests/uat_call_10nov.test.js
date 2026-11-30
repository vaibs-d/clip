// UAT call 10 Nov (Pradeep) - the asks that were waiting on the bank, built: rows added to a
// table, typed dates checked, the checklists as the template lays them out, a one-line-per-item
// fill list, the document page's history and download, and party headings in the conduct blocks.
//   node tests/uat_call_10nov.test.js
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

load({borrowerName: 'ALPHA LLC'}, {'structure#part0': {customer_name: 'ALPHA LLC', _file: 's.xlsx', _party: 'borrower'}});
// Deviations: an empty table shows one row; 'Add row' opens the next, past the template's five.
const shown = () => run(`_xlShownRows(LA_SECTIONS.find(s => s.k === 'policy_breaches')).join(',')`);
assert.strictEqual(shown(), '15');
for(let i = 0; i < 5; i++) run(`laAddRow('policy_breaches')`);
assert.strictEqual(shown(), '15,16,17,18,19,20');
run(`flow.edits['policy_breaches!B20'] = {value: 'Credit Rating'}; cvInvalidate();`);
const ov = JSON.parse(run(`JSON.stringify(laWorkbookValues().overflow.filter(o => o.r1 === 19))`));
assert.deepStrictEqual(ov[0].rows, {20: {B: 'Credit Rating'}});
// A row typed into below the template counts as added on another browser too.
run(`flow.addRows = {}; cvInvalidate();`);
assert.ok(shown().split(',').includes('20'));

// Typed dates: D-MMM-YY, a real day, the month alone for Effective LOB, NA allowed.
const din = (a, v) => JSON.parse(run(`JSON.stringify(_laDateIn({addr: '${a}'}, ${JSON.stringify(v)}))`));
assert.deepStrictEqual(din('H25', '10/11/2026'), {ok: true, v: '10-Nov-26'});
assert.strictEqual(din('H25', '31-02-2026').ok, false);
assert.strictEqual(din('H25', 'next month').ok, false);
assert.deepStrictEqual(din('L66', '05/2021').ok, false);
assert.deepStrictEqual(din('L66', '1 May 2021'), {ok: true, v: "May'21"});
assert.deepStrictEqual(din('H25', 'na'), {ok: true, v: 'NA'});

// Fill list: one line per open item, grouped by section, editable like the sheet.
const fl = run(`(() => { laFillMode = true; laSheetTab = 'LA'; const h = _laSheetHtml(); laFillMode = false; return h; })()`);
assert.ok(/class="xtab xchk xfill"/.test(fl) && fl.includes('data-cid="facility_snapshot!H25"'));

// Checklists: the template's guidance, its groups and numbering.
const sicr = run(`_xlFormSection(LA_SECTIONS.find(s => s.k === 'sicr_checklist'))`);
assert.ok(sicr.includes('Deferral indicator') && sicr.includes('Other Indicators for Wholesale Banking') && sicr.includes('Criteria Met (Y/N)'));

// Document page: a passport is not a licence; history by upload day; one-click download.
run(`flow.files = [{name: 'AASIM-PP 2035.pdf', key: 'id', party: 'guarantor', subject: 'A'},
  {name: 'CO-TL 05-2027.pdf', key: 'trade_licence', party: 'borrower'}, {name: 'MOA.pdf', key: 'trade_licence', party: 'borrower'}];
  state.fileAdded = {'AASIM-PP 2035.pdf': '2026-09-23T10:00:00Z', 'CO-TL 05-2027.pdf': '2026-09-23T10:00:00Z', 'MOA.pdf': '2026-10-12T10:00:00Z'};`);
assert.deepStrictEqual(JSON.parse(run(`JSON.stringify([..._docGridTypes(flow.files[0])])`)), ['personal_id']);
const hist = run(`_docHistoryHtml()`);
assert.ok(hist.includes('12-Oct-26 (latest)') && hist.includes('23-Sep-26 (first upload)'));
let csv = '';
run(`URL.createObjectURL = () => 'blob:x'; URL.revokeObjectURL = () => {};`);
ctx.Blob = function(p){ csv = p[0]; };
run(`docGridDownload()`);
// An Excel workbook since the 11 Nov change log (item 7): the strings sit in its sheet XML.
const xl = Buffer.from(csv).toString('utf8');
const row = '<t xml:space="preserve">12-Oct-26</t></is></c><c r="B4" s="3" t="inlineStr"><is><t xml:space="preserve">MOA.pdf</t></is></c><c r="C4" s="3" t="inlineStr"><is><t xml:space="preserve">Trade Licence / MOA</t></is></c><c r="D4" s="3" t="inlineStr"><is><t xml:space="preserve">Borrower';
assert.ok(xl.includes('Passport / Visa / Emirates ID') && xl.includes(row), xl.slice(0, 300));

// Conduct blocks: account codes that spell a declared party's initials head their block.
load({borrowerName: 'LE PRISME SOCIETE MARKETING LLC', coBorrowerNames: 'OKAVIA FZ'}, {
  'trade_licence#part0': {_file: 'tl.pdf', _party: 'borrower', entities: [{name: 'LE PRISME SOCIETE MARKETING L.L.C'}]},
  'trade_licence#part1': {_file: 'tl2.pdf', _party: 'coborrower', entities: [{name: 'Okavia - FZE'}]},
  'bank_statement#part0': {_file: 'SAS-12M.XLS', _party: 'borrower', conduct_by_bank: [
    {bank_name: 'RAK-LPS', months_covered: 12, credit_turnover_aed: 5000000, average_balance_aed: 100000},
    {bank_name: 'RAK-OF', months_covered: 12, credit_turnover_aed: 900000, average_balance_aed: 20000}]}});
const heads = [97, 98, 99, 100].map(r => cell('banking_conduct_12m!A' + r));
assert.ok(/-Borrower$/.test(heads[0]) && heads[1] === 'RAK-LPS' && /-Co-Borrower$/.test(heads[2]) && heads[3] === 'RAK-OF', JSON.stringify(heads));
// Enter / Tab let go of the editor before saving: its blur saved again after focus had moved
// and the redraw dropped the focus (live check, release 102).
ctx.__c = [];
run(`laSheetPut = (id, v) => { __c.push([id, v]); };`);
const inp = run(`(() => { const i = {value: '123', onblur: () => __c.push(['blur']), blur(){ if(this.onblur) this.onblur(); }}; laSheetKeyInInput({key: 'Tab', shiftKey: false, preventDefault(){}}, 'facility_snapshot!G25', i); return i; })()`);
assert.deepStrictEqual(JSON.parse(JSON.stringify(ctx.__c)), [['facility_snapshot!G25', '123']]);
assert.strictEqual(inp.onblur, null);
console.log('ok uat_call_10nov: rows, dates, checklists, fill list, documents page, conduct headings');
