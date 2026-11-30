// UAT Nov (Almadar): a CBRB deck filed under the borrower held a related company's
// screens, and that company's consolidated totals seated as the borrower's. Runs the
// page's own script in a sandbox (DOM stubbed):  node tests/cbrb_subject.test.js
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

// Almadar Rest's own sheets, tagged as the borrower's paper and merged first.
const rest = {_file: 'CBRB Checks(TWC-0001015096 SS.docx).docx', _fileId: 'c1', _party: 'borrower',
  _subject: 'Almadar Trading DMCC', subject_name: 'Almadar Rest Equip & Supplies Tr',
  report_date: '2026-09-11', funded_limits_aed: 6794000, non_funded_limits_aed: 0,
  total_limits_aed: 6794000, total_outstanding_aed: 6356000, cbrb_classification: 'Normal',
  number_of_other_banks: 1, ofac_status_description: 'No Hit',
  entities: [{name: 'Almadar Rest Equip & Supplies Tr', relationship: 'related entity',
              funded_limit_aed: 6794000, funded_outstanding_aed: 6356000}]};
// The borrower's own report, spelled the bureau's way.
const own = {_file: 'CBRB Checks(TWC-0001015096).pdf', _fileId: 'c2', _party: 'borrower',
  subject_name: 'Almadar Trdg DMCC', report_date: '2026-10-15', funded_limits_aed: 4024000,
  non_funded_limits_aed: 0, total_limits_aed: 4024000, total_outstanding_aed: 2986000,
  cbrb_classification: 'Normal'};

load({borrowerName: 'Almadar Trading DMCC'}, {'cbrb#part0': rest, 'cbrb#part1': own});
const c = () => run('JSON.parse(JSON.stringify(state.extractions.cbrb))');
let cb = c();
// The borrower's totals are its own report's, whichever merged first.
assert.strictEqual(cb.total_limits_aed, 4024000);
assert.strictEqual(cb.total_outstanding_aed, 2986000);
assert.strictEqual(cb.subject_name, 'Almadar Trdg DMCC');
assert.strictEqual(cb.report_date, '2026-10-15');
// Rest keeps its own row, and the screening result still reads.
assert.ok(cb.entities.some(e => e.name === 'Almadar Rest Equip & Supplies Tr' && e.funded_limit_aed === 6794000));
assert.strictEqual(cb.ofac_status_description, 'No Hit');

// With only Rest's sheets in the pack, the borrower's totals stay blank, not Rest's.
load({borrowerName: 'Almadar Trading DMCC'}, {'cbrb#part0': rest});
cb = c();
assert.strictEqual(cb.total_limits_aed, undefined);
assert.strictEqual(cb.subject_name, undefined);

// A branch's report is not its head office's.
load({borrowerName: 'Dravon Used Cars Trading LLC'}, {'cbrb#part0': Object.assign({}, own,
  {subject_name: 'Dravon Used Cars Tr Llc Dubai Branch', total_limits_aed: 4567000})});
assert.strictEqual(c().total_limits_aed, undefined);
// The head office under the bureau's abbreviation is.
load({borrowerName: 'Dravon Used Cars Trading LLC'}, {'cbrb#part0': Object.assign({}, own,
  {subject_name: 'Dravon Used Cars Tr LLC', total_limits_aed: 4567000})});
assert.strictEqual(c().total_limits_aed, 4567000);

// A read with no printed subject keeps the old behaviour.
load({borrowerName: 'Almadar Trading DMCC'}, {'cbrb#part0': Object.assign({}, own, {subject_name: undefined})});
assert.strictEqual(c().total_limits_aed, 4024000);
// Brightway's checklist deck: the borrower's request, labelled with the borrower,
// but its top-level totals are Said Al Sabir's row on the same deck. It merges
// ahead of Brightway's own report and must not supply the totals.
const checklist = {_file: 'CBRB Checklist(TWC_0001015058_1.docx).docx', _fileId: 'k1', _party: 'shared',
  subject_name: 'Brightway Middle East General Trading LLC', total_limits_aed: 2541000, total_outstanding_aed: 2107000,
  entities: [{name: 'Brightway Middle East General Trading LLC', relationship: 'borrower'},
             {name: 'Said Al Sabir Gen. Trdg. Co. LLC', relationship: 'related entity', funded_limit_aed: 1141000,
              funded_outstanding_aed: 707000, non_funded_limit_aed: 1400000, non_funded_outstanding_aed: 1400000},
             {name: 'Bluedot Environmental Cleaning Services LLC', relationship: 'co-borrower', funded_limit_aed: 463000,
              funded_outstanding_aed: 463000, non_funded_limit_aed: 500000, non_funded_outstanding_aed: 500000}]};
const brightway = {_file: 'CBRB Checks(TWC-0001015058 SS.docx).docx', _fileId: 'k2', _party: 'borrower',
  subject_name: 'Brightway Middle Easr General Trading', total_limits_aed: 8478000, total_outstanding_aed: 5775000,
  entities: [{name: 'Brightway Middle Easr General Trading', relationship: 'borrower', funded_limit_aed: 6870000,
              funded_outstanding_aed: 5705000, non_funded_limit_aed: 1608000, non_funded_outstanding_aed: 70000}]};
load({borrowerName: 'Brightway Middle East General Trading LLC'}, {'cbrb#part0': checklist, 'cbrb#part1': brightway});
cb = c();
assert.strictEqual(cb.total_limits_aed, 8478000);
assert.strictEqual(cb.total_outstanding_aed, 5775000);
// Both decks keep their party rows.
assert.ok(cb.entities.some(e => /Said Al Sabir/.test(e.name) && e.funded_limit_aed === 1141000));
// Totals that ARE the borrower's own row on the deck stand.
load({borrowerName: 'Brightway Middle East General Trading LLC'}, {'cbrb#part0': Object.assign({}, checklist,
  {total_limits_aed: 8478000, total_outstanding_aed: 5775000,
   entities: checklist.entities.concat([Object.assign({}, brightway.entities[0], {name: 'Brightway Middle East General Trading LLC'})])})});
assert.strictEqual(c().total_limits_aed, 8478000);
// A zero total is a "no record" print's, never matched to a Nil row.
load({borrowerName: 'Brightway Middle East General Trading LLC'}, {'cbrb#part0': Object.assign({}, checklist,
  {total_limits_aed: 0, total_outstanding_aed: 0, no_record_found: true,
   entities: [{name: 'Said Al Sabir Gen. Trdg. Co. LLC', funded_limit_aed: 0, non_funded_limit_aed: 0}]})});
assert.strictEqual(c().total_limits_aed, 0);
console.log('ok cbrb_subject: another party\'s CBRB totals never seat as the borrower\'s');
