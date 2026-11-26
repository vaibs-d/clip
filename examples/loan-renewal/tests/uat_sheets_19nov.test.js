// UAT 19 Nov, Pradeep: every sheet of the bank's LA template shows on the LA screen, either as
// CLIP's own sections or laid out as the template lays it out (List Sheet, New Term Loan
// Schedule, Connected Counterparty / Credit checklists, Rescheduled BRF, Restructuring
// Proposals were missing). node tests/uat_sheets_19nov.test.js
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
const zlib = require('zlib');
const TPL = process.env.LA_TEMPLATE_PATH || path.join(__dirname, '..', 'data', 'la-template.xlsx');
// The bank's template is not in git: without it (public CI) this test says so and skips.
if (!fs.existsSync(TPL)) { console.log('skipped uat_sheets_19nov: needs the bank LA template (data/la-template.xlsx)'); process.exit(0); }
const zip = fs.readFileSync(TPL);
// The workbook part off the zip's central directory.
function entry(name){
  let e = zip.length - 22; while(zip.readUInt32LE(e) !== 0x06054b50) e--;
  let p = zip.readUInt32LE(e + 16);
  for(let i = 0, n = zip.readUInt16LE(e + 10); i < n; i++){
    const m = zip.readUInt16LE(p + 10), cs = zip.readUInt32LE(p + 20), nl = zip.readUInt16LE(p + 28), xl = zip.readUInt16LE(p + 30), cl = zip.readUInt16LE(p + 32), off = zip.readUInt32LE(p + 42);
    const nm = zip.slice(p + 46, p + 46 + nl).toString(); p += 46 + nl + xl + cl;
    if(nm !== name) continue;
    const d = zip.slice(off + 30 + zip.readUInt16LE(off + 26) + zip.readUInt16LE(off + 28)).slice(0, cs);
    return (m ? zlib.inflateRawSync(d) : d).toString();
  }
}
const names = [...entry('xl/workbook.xml').matchAll(/<sheet [^>]*?name="([^"]+)"/g)].map(m => m[1].replace(/&amp;/g, '&'));
assert.ok(names.length >= 16, names.join(', '));
const shown = run(`JSON.stringify([...new Set(LA_SECTIONS.map(s => s.s || 'LA').concat(LINKED_SHEETS))])`);
const missing = names.filter(n => !JSON.parse(shown).includes(n));
assert.deepStrictEqual(missing, [], 'template sheets not on the LA screen: ' + missing.join(', '));
// The server renders the same list.
const calc = fs.readFileSync(path.join(__dirname, '..', 'src', 'la_calc.py'), 'utf8');
for(const n of JSON.parse(run(`JSON.stringify(LINKED_SHEETS)`))) assert.ok(calc.includes('"' + n + '"'), n + ' not in la_calc.LINKED_SHEETS');
assert.strictEqual(run(`SHEET_LABEL['Counterparty 1']`), 'Connected Counterparty Checklist');
console.log('ok uat_sheets_19nov:', names.length, 'template sheets all on the LA screen');
