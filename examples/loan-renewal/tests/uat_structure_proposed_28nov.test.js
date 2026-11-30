// UAT 28 Nov: Structure Proposed lists the limits the structure sheet lists. A second
// read of the same sheet as a term sheet (no limit numbers, the inner limits as rows of
// their own, an extra aggregate line) no longer wins because it has one row more.
// Made-up data.
//   node tests/uat_structure_proposed_28nov.test.js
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

function load(intake, exts, _opts){
  ctx.__i = intake; ctx.__e = exts;
  run(`state = {caseId: 'LA-1', cif: '9007889', extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: '9007889'};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cell = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  let c = secCells(sec).find(x => x.addr === a); const v = cellValue(sec, c); return v ? v.v : null; })()`); };



const F = 'Structure_Sheet(2026_09_29_14_31_13)(Structure_Sheet.xlsx).xlsx';
const sheet = {_file: F, _fileId: 'file_a1', _pages: 'rows 1-33', _party: 'borrower', customer_name: 'NOVA TRADING LLC', total_proposed_limit_aed: 11500000, facilities: [
  {limit_no: '1', name: 'Financing Against Trust Receipt', existing_limit_aed: 6000000, proposed_limit_aed: 6500000},
  {limit_no: '1a', name: 'Letter of Credit (Sight/Usance)', existing_limit_aed: 6000000, proposed_limit_aed: 6500000},
  {limit_no: '1b', name: 'Murabaha Short Term Financing', existing_limit_aed: 6000000, proposed_limit_aed: 6500000},
  {limit_no: '2', name: 'Letters of Guarantee (Open Ended / Close Ended)', existing_limit_aed: 2500000, proposed_limit_aed: 5000000}]};
const asTerm = {_file: F, _fileId: 'file_a1', _pages: 'rows 1-33', _party: 'borrower', customer_name: 'NOVA TRADING LLC', total_proposed_limit_aed: 11500000, facilities: [
  {limit_no: null, name: 'Financing Against Trust Receipt', existing_limit_aed: 6000000, proposed_limit_aed: 6500000},
  {limit_no: null, name: 'Letter of Credit (Sight/Usance) [Inner sub-limit of Facility 1]', existing_limit_aed: 6000000, proposed_limit_aed: 6500000},
  {limit_no: null, name: 'Murabaha Short Term Financing [Inner sub-limit of Facility 1]', existing_limit_aed: 6000000, proposed_limit_aed: 6500000},
  {limit_no: null, name: 'Letters of Guarantee (Open Ended / Close Ended)', existing_limit_aed: 2500000, proposed_limit_aed: 5000000}]};
const asTerm2 = {_file: F, _fileId: 'file_a1', _pages: 'rows 63-95', _party: 'borrower', total_proposed_limit_aed: 2660000, facilities: [
  {limit_no: null, name: 'Letters of Guarantee / Trade Facilities (aggregate)', proposed_limit_aed: 2660000}]};
load({borrowerName: 'Nova Trading LLC'}, {'structure#part0': sheet, 'term_sheet#part0': asTerm, 'term_sheet#part1': asTerm2});
const col = c => [284, 285, 286, 287, 288].map(r => cell('structure_proposed!' + c + r));
assert.deepStrictEqual(col('A'), ['1', '1a', '1b', '2', null], 'the limit numbers the sheet prints, nothing more');
assert.deepStrictEqual(col('D'), [6500, -6500, -6500, 5000, null], 'inner limits negative, no extra aggregate row');
assert.deepStrictEqual(col('C'), [6000, -6000, -6000, 2500, null]);
// With no structure-sheet read the term-sheet read still fills the block.
load({borrowerName: 'Nova Trading LLC'}, {'term_sheet#part0': asTerm});
assert.strictEqual(cell('structure_proposed!B284'), 'Financing Against Trust Receipt');
assert.strictEqual(cell('structure_proposed!D287'), 5000);
console.log('uat_structure_proposed_28nov ok');
