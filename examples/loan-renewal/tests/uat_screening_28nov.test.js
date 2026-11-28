// UAT 28 Nov, screening theme: RB5 classification, CBRB rows, dedupe remarks.  node tests/uat_screening_28nov.test.js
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
function load(intake, exts, cif){
  ctx.__i = intake; ctx.__e = exts; ctx.__c = cif;
  run(`state = {caseId: 'LA-1', cif: __c, extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: __c};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cell = id => { const [s, a] = id.split('!'); return JSON.parse(run(`(() => { cvInvalidate(); const sec = LA_SECTIONS.find(x => x.k === '${s}');
  const it = sec.it.find(i => i.a === '${a}') || sec.it.find(i => i.a === '${a}'.replace(/\\d+/g, ''));
  const c = {it, addr: '${a}', row: it.a === '${a}' ? null : +'${a}'.replace(/\\D/g, '')}; const v = cellValue(sec, c);
  let cf = null; try{ cf = _cellConf(sec, c); }catch(e){}
  return JSON.stringify({v: v.v == null ? null : v.v, note: v.note || '', conf: cf && cf.lv, file: v.cite && v.cite.file || null}); })()`)); };
const checks = () => JSON.parse(run('cvInvalidate(); JSON.stringify(_laChecks())'));

// --- RB5 classification: an ENC page in the CBRB Checks folder is the RB5 check -------------
assert.strictEqual(run(`classifyDocType('CBRB Checks(2026_11_09_10_19_32)(ENC1700000000001.pdf).pdf')`), 'rb5');
assert.strictEqual(run(`classifyDocType('CBRB_Checks(2025_07_22_10_42_44)(ENC1700000000002.pdf).pdf')`), 'rb5');
assert.strictEqual(run(`classifyDocType('CBRB Checklist(2026_11_09_10_19_32)(TWC_0000000001.pdf).pdf')`), 'cbrb');
assert.strictEqual(run(`classifyDocType('CBRB Checks(2026_11_09_10_19_33)(TWC_0000000001_ss.docx).docx')`), 'cbrb');

// --- Dedupe / System Checks remarks (C238) read the System Checks files, concisely ----------
{
  const B = 'ALPHA WIDGETS TRADING LLC', G = 'RAVI KUMAR MENON';
  const enc = {_file: 'CBRB Checks(2026_11_01_10_00_00)(ENC1700000000001.pdf).pdf', _party: 'borrower', parties: [
    {name: B, blacklist: 'Sr.1: NEGATED (NG001 - OTHER WIDGETS LLC, INTERNAL_LIST); Sr.2-50: BLACKLISTED profiles on INTERNAL_LIST', firco: 'Pending - 19 alerts generated'}]};
  const sys = parties => ({_file: 'DEDUPE(2026_11_01_10_00_00)(1234567_SystemCheck.docx).docx', _party: 'borrower', parties});
  const intake = {borrowerName: B, guarantorNames: G};
  load(intake, {'screening#part0': enc, 'screening#part1': sys([
    {name: B, blacklist: 'N', negation_reason: 'N', raknet_reject: 'RFL IC UNIT - PROPOSED ON 01/01/2020 - DECLINED DUE TO NRS.'},
    {name: G, blacklist: 'N', raknet_reject: 'No record found, Click on Back to search another record', rls_collection: 'No Records Found',
     rfl_case_history: 'Company Name:- Signatory:- Status:- Remarks:-'}])}, '1234567');
  let c = cell('pre_screening!C238');
  assert.strictEqual(c.v, B + '; Raknet reject: RFL IC UNIT - PROPOSED ON 01/01/2020 - DECLINED DUE TO NRS.', c.v);
  assert.ok(/SystemCheck\.docx/.test(c.file), 'cites the System Checks file: ' + c.file);
  // Every check clear: the bank's nil line.
  load(intake, {'screening#part0': enc, 'screening#part1': sys([{name: B, blacklist: 'N', negation_reason: 'N', raknet_reject: 'No record found'},
    {name: G, blacklist: 'OK', rfl_case_history: 'Ok- applicable for NTB'}])}, '1234567');
  assert.strictEqual(cell('pre_screening!C238').v, 'Nil adverse remarks on borrower,signatory and related entities in Dedupe/System checks');
  // No System Checks file in the pack: the screening reads answer as before.
  load(intake, {'screening#part0': enc}, '1234567');
  assert.ok(/Sr\.2-50/.test(String(cell('pre_screening!C238').v)));
}
console.log('ok uat_screening_28nov');
