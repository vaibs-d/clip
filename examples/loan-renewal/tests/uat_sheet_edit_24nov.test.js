// UAT 24 Nov: every sheet of the LA report can be edited. A cell typed on one of the bank's
// own sheets (CAM, ROA, ...) is kept with the case as 'sheet:<name>!<cell>', goes into the
// workbook values for that sheet, and is listed so the writer may replace the template's
// formula there. Long text wraps instead of being cut off. Made-up data.
//   node tests/uat_sheet_edit_24nov.test.js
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
function load(intake, exts, opts){
  ctx.__i = intake; ctx.__e = exts;
  run(`state = {caseId: 'LA-1', cif: '9007889', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: '9007889'};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cell = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  let c = secCells(sec).find(x => x.addr === a); const v = cellValue(sec, c); return v ? v.v : null; })()`); };
const cellHtml = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  return _xlCellHtml(sec, secCells(sec).find(x => x.addr === a)); })()`); };


const ct = (file, party, subject, trn, yr, sales, np, more) => Object.assign({_file: file, _fileId: file, _party: party, _subject: subject,
  trn, tax_period: 'Tax Year End Dec-' + yr, sales_aed: String(sales), net_profit_aed: String(np), ebitda_aed: String(np + 100), equity_aed: String(sales / 2),
  audit_opinion: 'Unqualified'}, more || {});
const base = {'structure#part0': {customer_name: 'NOVA LIGHTING TRADING L.L.C', _file: 's.xlsx', _party: 'borrower'},
  'trade_licence#part0': {_file: 'tl.pdf', _party: 'borrower', emirate: 'Sharjah'}};

load({borrowerName: 'Nova Trading LLC'}, {'structure#part0': {customer_name: 'NOVA TRADING LLC', _file: 's.xlsx', _party: 'borrower'}});
run(`flow.edits['sheet:CAM!B84'] = {value: '12,500', was: '28,949'};
     flow.edits['sheet:ROA!C5'] = {value: '0.6', was: ''};
     flow.edits['sheet:CAM!C9'] = {value: '', was: 'x'};`);
const se = run('_sheetEdits()');
assert.strictEqual(se.CAM.B84, '12,500');
assert.strictEqual(se.ROA.C5, '0.6');
assert.ok(!('C9' in se.CAM), 'a cleared edit is not written');
const wv = run('laWorkbookValues()');
assert.strictEqual(wv.values.CAM.B84, '12,500');
assert.strictEqual(wv.values.ROA.C5, '0.6');
assert.deepStrictEqual([...wv.overwrite.CAM], ['B84']);
assert.ok(!wv.overwrite.LA, 'the LA sheet\'s own formulas are never listed');
// The bank sheets recalculate when an edit changes (their key holds the values).
const k1 = run('_bankKey()');
run(`flow.edits['sheet:CAM!B84'].value = '13,000'`);
assert.notStrictEqual(run('_bankKey()'), k1);
// LA keys are untouched by sheet edits.
assert.ok(!Object.keys(wv.values.LA || {}).some(a => a === 'B84' && wv.values.LA[a] === '12,500'));
// Column names past Z.
assert.deepStrictEqual(['A', 'Z', 'AA', 'AT'].map(x => x), [1, 26, 27, 46].map(n => run('_xlColName(' + n + ')')));
// Long text wraps on the Workbook and on the bank sheets; figures stay on one line.
const css = html.match(/<style>([\s\S]*?)<\/style>/)[1];
assert.ok(/\.xc\{[^}]*white-space:pre-wrap/.test(css), 'Workbook cells wrap');
assert.ok(/\.xc\.xnum\{white-space:nowrap\}/.test(css));
assert.ok(/\.xbank td\{[^}]*white-space:pre-wrap/.test(css), 'bank sheet cells wrap');
assert.ok(!/\.xc\{[^}]*text-overflow:ellipsis/.test(css), 'no cell is cut off with an ellipsis');
// Screening remarks: each party's name leads its line in bold, the findings in normal weight;
// the heading line and a remark with no party separator stay as they are (UAT call 24 Nov).
const h = run(`_boldLeadHtml('As per CBRB Reports Dated 26/09/2026:\\nNOVA FZE - Blacklist: no match; Firco: no match\\nSAM LEE; Role: guarantor\\nfree text <x>')`);
assert.strictEqual(h, 'As per CBRB Reports Dated 26/09/2026:\n<b>NOVA FZE</b> - Blacklist: no match; Firco: no match\n<b>SAM LEE</b>; Role: guarantor\nfree text &lt;x>');
run(`flow.edits['pre_screening!C237'] = {value: 'NOVA FZE; Role: borrower', was: ''}; cvInvalidate();`);
assert.deepStrictEqual([...run('laWorkbookValues().boldLead').LA], ['C237']);
// Structure Proposed's total row counts the outer limits only, as the template's SUMIF(">0") does:
// inner limits (1a, 1b) are negative and left out (UAT call 24 Nov, Arrow: 3,194 on screen
// against 5,194 in the file). Other total rows still add every row.
load({borrowerName: 'Nova Trading LLC'}, {'structure#part0': {customer_name: 'NOVA TRADING LLC', _file: 's.xlsx', _party: 'borrower'}});
run(`for(const [r, a, c] of [[284, '1', 5000], [285, '1a', -1000], [286, '1b', -1000], [287, '2', 178], [288, '3', 16]]){
       flow.edits['structure_proposed!A' + r] = {value: a}; flow.edits['structure_proposed!C' + r] = {value: String(c)}; }
     flow.edits['local_sponsor!C317'] = {value: '10'}; flow.edits['local_sponsor!C318'] = {value: '-4'}; cvInvalidate();`);
assert.strictEqual(run('_fxTrTotal("C294")'), 5194);
// Total O/s: the CMR, else the customer exposure report's printed total - never a Guarantees
// Outstanding or Margin OS print (UAT call 24 Nov, Pradeep: "only these two documents").
{
  const cmr = {_file: 'BBG Customer Monitoring.docx', _party: 'borrower', cif: '9007889', limit_utilization_aed: 0, parent_limit_aed: 0};
  const gua = {_file: 'Outstanding_9007889_Guarantees Outstanding_20260713.pdf', _party: 'borrower', cif: '9007889', total_outstanding_aed: 193115.32};
  const mar = {_file: 'Margin OS Report 9007889.pdf', _party: 'borrower', cif: '9007889', total_outstanding_aed: 82699.64};
  const crm = {_file: 'CRM 9007889.pdf', _party: 'borrower', cif: '9007889', total_outstanding_aed: 6206780.89, accounts: []};
  load({borrowerName: 'Nova Trading LLC'}, {'cmr#part0': cmr, 'bank_exposure#part0': gua, 'bank_exposure#part1': mar});
  assert.strictEqual(cell('facility_snapshot!G29'), null);
  load({borrowerName: 'Nova Trading LLC'}, {'cmr#part0': cmr, 'bank_exposure#part0': gua, 'bank_exposure#part1': mar, 'bank_exposure#part2': crm});
  assert.strictEqual(cell('facility_snapshot!G29'), 6206780.89);
}
// Notes for CROPS: a guarantor's Address and Mobile stay blank in phase 1 even when the
// licence or the term sheet prints them (UAT call 24 Nov: "it has to be blank for phase one").
load({borrowerName: 'Nova Trading LLC'}, {
  'term_sheet#part0': {_file: 'ts.pdf', guarantors: [{name: 'SAM LEE', guarantor_kind: 'personal', address: 'Villa 9, Dubai', mobile: '0501234567'}]},
  'trade_licence#part0': {_file: 'tl.pdf', _party: 'borrower', entities: [{name: 'SAM LEE', address: 'Office 1, Dubai'}]}});
assert.ok(/sam lee/i.test(cell('guarantors!A353')));
assert.strictEqual(cell('guarantors!E353'), null);
assert.strictEqual(cell('guarantors!H353'), null);
console.log('uat_sheet_edit ok');
