// Re-run 9 Nov (PQRS, LA-9874995-c4): a person's ENC print handed back the date of
// birth as its report date, and 30/06/1948 read as 2048 headed the CBRB table.
// Runs the page's own script in a sandbox (DOM stubbed):  node tests/cbrb_heading_date.test.js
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

const iso = ms => { const d = new Date(ms); return String(d.getDate()).padStart(2, '0') + '/' + String(d.getMonth() + 1).padStart(2, '0') + '/' + d.getFullYear(); };
const run_ = iso(Date.now() - 30 * 864e5);
const heading = () => run(`(() => { const s = LA_SECTIONS.find(x => x.k === 'external_borrowings_heading'); const c = secCells(s).find(x => x.addr === 'D181'); return (cellValue(s, c) || {}).v || null; })()`);
const label = s => { const [d, m, y] = s.split('/'); return d + '-' + ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][+m - 1] + '-' + y; };
const intake = {borrowerName: 'ALPHA TRADING LLC'};
const checklist = {_file: 'CBRB Checks(2026_01_01_10_00_00)(TWC-1 SS).docx', _fileId: 'a', _party: 'borrower', report_date: run_};
const dob = {_file: 'CBRB Checks(2026_01_01_10_00_00)(ENC1765021747293 Some Person).pdf', _fileId: 'b', _party: 'guarantor', report_date: '30/06/1948'};
load(intake, {'cbrb#part0': checklist, 'cbrb#part1': dob});
assert.strictEqual(heading(), 'CBRB EXPOSURE AS PER CBRB REPORT DATED ' + label(run_), 'a date of birth does not head the table');
const future = {...dob, report_date: '01/01/2099'};
load(intake, {'cbrb#part0': future, 'cbrb#part1': checklist});
assert.strictEqual(heading(), 'CBRB EXPOSURE AS PER CBRB REPORT DATED ' + label(run_), 'a future date does not head the table');
load(intake, {'cbrb#part0': dob});
assert.strictEqual(heading(), null, 'only an implausible date: the heading stays blank');
console.log('cbrb_heading_date: ok');
