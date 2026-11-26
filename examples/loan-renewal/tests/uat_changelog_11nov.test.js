// UAT 11 Nov change log, items 1, 3, 4 and 6.
//   1  a new case does not leave Declare without the customer's name;
//   3  the Classify counts say when the upload itself is complete;
//   4  one Unclassified option replaces Unassigned and Skip;
//   6  a committed file takes its type and party from the case, not this browser.
//   node tests/uat_changelog_11nov.test.js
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

// 1. Customer name.
assert.ok(!/Customer name <small>optional<\/small>/.test(html), 'customer name still marked optional');
run(`state = {}; flow = {quiz: {}, intake: {}, files: [], committed: false};`);
assert.ok(/customer name/i.test(run(`_declareGap()`)), run(`_declareGap()`));
run(`flow.declaredName = 'Acme Trading LLC'`);
assert.strictEqual(run(`_declareGap()`), '');
run(`flow.declaredName = ''; flow.intake.borrowerName = 'Acme Trading LLC'`);
assert.strictEqual(run(`_declareGap()`), '');
// An open case already has its name: no gate.
run(`flow.intake = {}; state = {caseId: 'c1'}`);
assert.strictEqual(run(`_declareGap()`), '');

// 4. One Unclassified option.
assert.ok(!/>Skipped</.test(html) && !/>Unassigned</.test(html), 'old filter chips still on the page');
// The old blank "- Skip this file -" option duplicated Unclassified. Since 20 Nov a
// skip is the analyst's recorded decision (value __skip__), not a second blank option.
assert.ok(!/<option value=""[^>]*>- Skip this file -/.test(html), 'blank Skip option still offered');
// The filter buttons went on 13 Nov (two labels at most); the 'N unclassified'
// label filters to them instead.
assert.ok(/unclassified<\/span>/.test(html) && /setClsFilter\(flow.clsFilter === 'unassigned'/.test(html));
run(`flow = {files: []}; renderClassify = () => {};`);
run(`setClsFilter('skip')`);
assert.strictEqual(run(`flow.clsFilter`), 'unassigned');

// 3. Upload complete.
assert.ok(/<b>Upload complete<\/b>/.test(html), 'no upload-complete toast');
// The chip itself went on 13 Nov: the main label reads 'N of M uploaded' until all are stored.
assert.ok(/of \$\{total\} uploaded/.test(html), 'no upload count while files are still going up');

// 6. The case wins over this browser's saved copy for committed files.
assert.ok(/UAT 11 Nov change log, item 6/.test(html));
const sync = html.match(/if\(flow && state\.caseId && srv\.length\)\{[\s\S]*?\n {4}\}\r?\n {2}\}catch/);
assert.ok(sync, 'sync block not found');
run(`flowSave = () => {}; renderClassify = () => {}; state = {caseId: 'c1'};
  flow = {files: [
    {name: 'a.pdf', fileId: 'f1', key: 'vat_return', conf: 0.4, src: 'ai', party: 'related', subject: 'Beta LLC'},
    {name: 'b.pdf', fileId: 'f2', key: 'bank_statement', conf: 0.5, src: 'ai', party: 'borrower'},
    {name: 'c.pdf', fileId: 'f3', key: 'tl', conf: 0.3, src: 'ai', party: 'borrower'}]};
  var srv = [{docType: 'bank_statement', fileId: 'f1', name: 'a.pdf', party: 'coborrower', subject: 'Beta LLC'},
             {docType: 'bank_statement', fileId: 'f2', name: 'b.pdf'}];`);
run(sync[0].replace(/\r?\n {2}\}catch$/, ''));
const f = JSON.parse(run(`JSON.stringify(flow.files)`));
assert.deepStrictEqual([f[0].key, f[0].conf, f[0].party], ['bank_statement', null, 'coborrower']);
assert.deepStrictEqual([f[1].key, f[1].conf, f[1].party], ['bank_statement', null, 'borrower']);
// A file the case has not committed keeps what this browser has.
assert.deepStrictEqual([f[2].key, f[2].conf], ['tl', 0.3]);
// A copy from an earlier upload (another file id, same name) is matched by name (UAT 12 Nov).
run(`flow = {files: [{name: 'b.pdf', fileId: 'old2', key: 'aecb_consent', conf: 0.72, src: 'ai', party: 'borrower'}]};`);
run(sync[0].replace(/\r?\n {2}\}catch$/, ''));
assert.deepStrictEqual(JSON.parse(run(`JSON.stringify([flow.files[0].fileId, flow.files[0].key, flow.files[0].conf])`)), ['f2', 'bank_statement', null]);
assert.strictEqual(run(`flow.files.filter(_flowNeedsCheck).length`), 0);

// 2. 205 uploaded, 206 shown: a file sent to the CIF the day before keeps its first
// date for the history, and its latest date says it was not in today's upload.
run(`state = {}`);
run(`_noteFileDate('a.pdf', '2026-11-11T08:59:16Z'); _noteFileDate('a.pdf', '2026-11-12T12:21:28Z');
  _noteFileDate('a.pdf', '2026-11-11T09:00:00Z'); _noteFileDate('note.docx', '2026-11-11T08:57:28Z');`);
assert.deepStrictEqual(JSON.parse(run(`JSON.stringify([state.fileAdded, state.fileLast])`)),
  [{'a.pdf': '2026-11-11T08:59:16Z', 'note.docx': '2026-11-11T08:57:28Z'},
   {'a.pdf': '2026-11-12T12:21:28Z', 'note.docx': '2026-11-11T08:57:28Z'}]);
assert.ok(/in the latest upload \(\$\{_docDay\(latest\)\}\)/.test(html), 'no latest-upload note');

// "205 of 235 uploaded" on a case of 205 (UAT 12 Nov): on an open case a row with no
// stored file and no bytes is dropped, on restore and when the case loads.
assert.ok(/s\.files\.filter\(f => !\(state && state\.caseId\) \|\| f\.fileId\)/.test(html), 'restore keeps dead rows');
const drop = html.match(/flow\.files = flow\.files\.filter\(f => !notHere\.has\(f\.name\) && \(f\.fileId \|\| f\.buf \|\| f\.src === 'work'\)\);/);
assert.ok(drop, 'the snapshot merge keeps dead rows');
run(`var notHere = new Set(['old.docx']); flow = {files: [{name: 'a.pdf', fileId: 'f1'}, {name: 'b.pdf', fileId: null, buf: null},
  {name: 'c.pdf', fileId: null, buf: {}}, {name: 'old.docx', fileId: 'f0'}, {name: 'd.pdf', src: 'work'}]};`);
run(drop[0]);
assert.deepStrictEqual(JSON.parse(run(`JSON.stringify(flow.files.map(f => f.name))`)), ['a.pdf', 'c.pdf', 'd.pdf']);

console.log('ok uat_changelog_11nov: customer name, earlier uploads, upload complete, Unclassified, case wins over the browser');
