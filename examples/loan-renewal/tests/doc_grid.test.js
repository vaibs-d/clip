// Classify step, UAT Nov: the document availability grid (Pradeep) and upload failures
// that now say why (Lalitha). Runs the page's own script in a sandbox with the DOM
// stubbed:  node tests/doc_grid.test.js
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
const S = stub(), listeners = {};
const ctx = {console, setTimeout: () => 0, clearTimeout(){}, setInterval: () => 0, clearInterval(){},
  requestAnimationFrame: () => 0, document: S, location: {hash: '', search: '', pathname: '/', href: 'http://x/'},
  navigator: {userAgent: 'node', clipboard: S},
  localStorage: {getItem: () => null, setItem(){}, removeItem(){}}, sessionStorage: {getItem: () => null, setItem(){}, removeItem(){}},
  fetch: () => new Promise(() => {}), getComputedStyle: () => S, matchMedia: () => ({matches: false, addEventListener(){}, addListener(){}}),
  history: S, MutationObserver: function(){ return S; }, ResizeObserver: function(){ return S; }, IntersectionObserver: function(){ return S; },
  addEventListener(t, h){ listeners[t] = h; }, removeEventListener(){}, performance: {now: () => Date.now()}, URL, URLSearchParams,
  TextEncoder, TextDecoder, Blob: function(){ return S; }, FileReader: function(){ return S; }, Event: function(){ return S; },
  CustomEvent: function(){ return S; }, HTMLElement: function(){}, atob: s => Buffer.from(s, 'base64').toString('binary'),
  btoa: s => Buffer.from(s, 'binary').toString('base64'), crypto: require('crypto').webcrypto, Intl, structuredClone: x => JSON.parse(JSON.stringify(x))};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(script + `
;globalThis.__t = {get flow(){return flow}, set flow(v){flow=v}, set state(v){state=v}, _docGridModel, _partiesTableHtml, flowAddFiles,
  applyExtractions, get raw(){return state.rawExtractions}, get lists(){return LA_LISTS}, dropFiles, _uploadWhy, _apiRefusal, uploadForClassify, setApi(f){ apiJsonReq = f; }};`, ctx, {filename: 'index.js'});
const T = ctx.__t;
const boxes = {};
T.state = {caseId: 'LA-1', cif: '1', extractions: {}, rawExtractions: {}};
const pack = () => ({step: 'classify', declaredName: 'Alpha Trading LLC', files: [], clsParty: 'all', quiz: {},
  intake: {borrowerName: 'Alpha Trading LLC', coBorrowerNames: 'Beta Foods LLC', guarantorNames: 'Sam Lee', structure: 'joint', limitBand: 'above4m'}});
const file = (name, key, party, subject, extra) => Object.assign({name, key, party, subject, size: 1, src: 'ai'}, extra || {});
const cellOf = (m, key, party) => {
  const r = m.groups.flatMap(g => g.rows).find(x => x.key === key);
  assert.ok(r, 'no row ' + key);
  return r.cells[m.cols.findIndex(c => c.party === party)];
};

// --- the grid
let f = pack();
f.files = [file('tl.pdf', 'trade_licence', 'borrower', 'Alpha Trading LLC'),
  file('aecb.pdf', 'aecb', 'borrower', 'Alpha Trading LLC'),
  file('passport.pdf', 'id', 'guarantor', 'Sam Lee'),
  file('nw.pdf', 'networth', 'guarantor', 'Sam Lee'),
  file('beta afs.pdf', 'financials_coborrower', 'coborrower', 'Beta Foods LLC'),
  file('cbrb.pdf', 'cbrb', 'borrower', 'Alpha Trading LLC'),
  file('memo.pdf', 'credit_memo', 'shared', ''),
  file('photo.jpg', 'photographs', 'borrower', 'Alpha Trading LLC'),
  file('gamma.pdf', 'aecb', 'related', 'Gamma Holdings')];
T.flow = f;
let m = T._docGridModel();
assert.deepStrictEqual(Array.from(m.cols, c => c.role), ['Borrower', 'Co-borrower', 'Personal guarantor', 'Related entity', 'Whole case']);
assert.strictEqual(cellOf(m, 'aecb', 'borrower').state, 'have');
assert.deepStrictEqual(Array.from(cellOf(m, 'aecb', 'borrower').names), ['aecb.pdf']);
assert.strictEqual(cellOf(m, 'aecb', 'coborrower').state, 'miss');           // required, missing: red
assert.strictEqual(cellOf(m, 'photographs', 'coborrower').state, '');        // blank, not required: no colour
assert.strictEqual(cellOf(m, 'networth', 'guarantor').state, 'have');
assert.strictEqual(cellOf(m, 'aecb', 'guarantor').state, 'miss');
// A person's passport / visa / EID has its own row: on the licence row the guarantor read
// as holding a trade licence and MOA (UAT call 10 Nov, Pradeep).
assert.strictEqual(cellOf(m, 'trade_licence', 'borrower').state, 'have');
assert.strictEqual(cellOf(m, 'trade_licence', 'coborrower').state, 'miss');
assert.strictEqual(cellOf(m, 'trade_licence', 'guarantor').state, '');
assert.strictEqual(cellOf(m, 'personal_id', 'guarantor').state, 'have');
assert.ok(!m.groups.flatMap(g => g.rows).some(r => r.key === 'id'));
// A co-borrower's financials sit on the one Financials row, in its own column.
assert.strictEqual(cellOf(m, 'financials', 'coborrower').state, 'have');
assert.ok(!m.groups.flatMap(g => g.rows).some(r => r.key === 'financials_coborrower'));
// A case-wide CBRB is not called missing for the co-borrower (UAT 27 Oct, Nuwan).
assert.strictEqual(cellOf(m, 'cbrb', 'coborrower').state, 'case');
// An undeclared entity gets a column, and is never marked as owing anything.
assert.strictEqual(cellOf(m, 'aecb', 'related').state, 'have');
assert.strictEqual(cellOf(m, 'cbrb', 'related').state, '');
assert.strictEqual(m.cols.find(c => c.party === 'shared').files.length, 1);
assert.ok(m.missing > 0);
const h = T._partiesTableHtml();
assert.ok(/Document availability by party/.test(h) && /class="have"/.test(h) && /class="miss"/.test(h));
// Escaped: a name read off a document cannot inject markup.
f.files.push(file('x.pdf', 'aecb', 'related', '<img src=x>'));
assert.ok(T._partiesTableHtml().indexOf('<img') < 0);
f.files.pop();
// The bank's template, row for row and in its order, plus the personal ID row under the licence.
const TEMPLATE = {'Entity / Legal': ['Trade Licence / MOA', 'Passport / Visa / Emirates ID', 'MOL & MOL Status', 'WPS Report (Salary Proofs & Payments)', 'Ejari / Tenancy Contract', 'Photographs of Premises', 'Call Report / Site Visit Report', 'Key Fact Statement (KFS)', 'Account Opening Application (Barcode)', 'Customer Consent Form', 'FTS Statement'],
  'Financial': ['Financial Spread / CLR', 'CLR - Credit Rating', 'Audited Financial Statements', 'Bank Statements / Perfios Analysis', 'Corporate Tax Returns', 'VAT Returns', 'VAT Registration Certificate', 'Invoices', 'Receivables Ageing', 'Inventory Ageing', 'Insurance'],
  'Checks & Reports': ['Dedupe / System Checks', 'AECB Consent Form', 'AECB Credit Report', 'RB5 Checklist', 'RB5 Report', 'ALOC Clearance', 'BBG Customer Monitoring Report (CMR)', 'RAKBANK Exposure Reports'],
  'Individual / Structure': ['Personal Net Worth Statement', 'Proposed Structure and Security Sheet']};
for(const title in TEMPLATE) assert.deepStrictEqual(Array.from(m.groups.find(g => g.title === title).rows, r => r.label), TEMPLATE[title]);
// A type the template does not list gets a row only when someone holds it or owes it.
const otherRows = m.groups.find(g => g.title === 'Other documents').rows.map(r => r.key);
assert.ok(otherRows.includes('credit_memo') && otherRows.includes('reference_report'));
assert.ok(!otherRows.includes('title_deed'));
// The count column and the totals row.
assert.strictEqual(m.groups.flatMap(g => g.rows).find(r => r.key === 'aecb').count, 2);
assert.strictEqual(m.total, m.totals.reduce((a, n) => a + n, 0));
assert.strictEqual(m.totals[m.cols.findIndex(c => c.party === 'guarantor')], 2);
assert.ok(/Total documents available/.test(h) && /No\. of parties with document/.test(h));
// Rows CLIP holds as custom categories, or as the iBPS folder in the file name.
f = pack();
f.files = [file('b.pdf', 'custom__barcode', 'borrower', 'Alpha Trading LLC'),
  file('c.pdf', 'custom__customer_consent_form_for_release_of_statement', 'borrower', 'Alpha Trading LLC'),
  file('FTS_Statement(2026_09_30_15_57_54)(AE17 ARAB AED.pdf).pdf', 'bank_statement', 'borrower', 'Alpha Trading LLC'),
  file('m.pdf', 'custom__mortgage', 'borrower', 'Alpha Trading LLC')];
T.flow = f;
m = T._docGridModel();
assert.strictEqual(cellOf(m, 'account_opening', 'borrower').state, 'have');
assert.strictEqual(cellOf(m, 'customer_consent', 'borrower').state, 'have');
assert.strictEqual(cellOf(m, 'fts_statement', 'borrower').state, 'have');
assert.strictEqual(cellOf(m, 'bank_statement', 'borrower').state, 'have');
assert.strictEqual(cellOf(m, 'custom__mortgage', 'borrower').state, 'have');
// No declared parties: one borrower column, still judged against the required set.
f = pack(); f.declaredName = ''; f.intake = {}; f.files = [file('a.pdf', 'aecb', 'borrower', '')];
T.flow = f;
m = T._docGridModel();
assert.strictEqual(m.cols[0].party, 'borrower');
assert.strictEqual(cellOf(m, 'aecb', 'borrower').state, 'have');
assert.strictEqual(cellOf(m, 'cmr', 'borrower').state, 'miss');

// Reopened without the saved session: files have no party or subject, the parts do.
f = pack(); f.declaredName = ''; f.intake = {guarantorNames: 'Sam Lee; Ann Roe'};
f.files = [file('tl.pdf', 'trade_licence', '', '', {fileId: 'f1'}), file('a1.pdf', 'aecb', '', '', {fileId: 'f2'}),
  file('n.pdf', 'networth', '', '', {fileId: 'f3'}), file('a2.pdf', 'aecb', 'guarantor', '')];
T.flow = f;
T.state = {caseId: 'LA-1', cif: '1', extractions: {}, rawExtractions: {
  'id#part0': {_file: 'tl.pdf', _fileId: 'f1', _party: 'borrower', _subject: 'Alpha'}, 'aecb#part0': {_file: 'a1.pdf', _fileId: 'f2', _party: 'guarantor', _subject: 'Sam Lee'},
  'networth#part0': {_file: 'n.pdf', _fileId: 'f3', _party: 'guarantor', _subject: 'Ann Roe'}}};
m = T._docGridModel();
assert.strictEqual(m.cols[0].role, 'Borrower');
const gc = name => m.cols.findIndex(c => c.name === name);
const rowOf = k => m.groups.flatMap(g => g.rows).find(r => r.key === k);
assert.strictEqual(rowOf('trade_licence').cells[0].state, 'have');
assert.strictEqual(rowOf('aecb').cells[gc('Sam Lee')].state, 'have');
assert.strictEqual(rowOf('networth').cells[gc('Ann Roe')].state, 'have');
// A guarantor AECB with no readable name: Ann Roe is not called missing for it.
assert.strictEqual(rowOf('aecb').cells[gc('Ann Roe')].state, 'case');
assert.strictEqual(rowOf('networth').cells[gc('Sam Lee')].state, 'miss');
// Reopened: the tray lists a file under one type, its split parts say what it also is
// (real case: an audited statement and a Structure sheet came back as 'spread' alone).
f = pack(); f.intake = {}; f.declaredName = 'Alpha Trading LLC';
f.files = [file('AUDITED.pdf', 'spread', '', '', {fileId: 'orig1'}), file('Structure.xlsx', 'spread', '', '', {fileId: 'orig2'}),
  file('Retyped.pdf', 'aecb', '', '', {fileId: 'orig3', src: 'human'})];
T.flow = f;
T.state = {caseId: 'LA-1', cif: '1', extractions: {}, rawExtractions: {
  'financials#part3': {_file: 'AUDITED.p1-25.pdf', _fileId: 'chunk1', _party: 'borrower', _subject: 'Alpha Trading LLC'},
  'spread#part4': {_file: 'AUDITED.p1-25.pdf', _fileId: 'chunk1'},
  'structure#part1': {_file: 'Structure.xlsx', _fileId: 'orig2', _party: 'borrower'}, 'term_sheet#part1': {_file: 'Structure.xlsx', _fileId: 'orig2'},
  'financials#part9': {_file: 'Retyped.pdf', _fileId: 'orig3'}}};
m = T._docGridModel();
assert.strictEqual(cellOf(m, 'financials', 'borrower').state, 'have');
assert.ok(cellOf(m, 'financials', 'borrower').names.indexOf('AUDITED.pdf') >= 0);
assert.strictEqual(cellOf(m, 'term_sheet', 'borrower').state, 'have');
// A type picked by hand wins: old parts of a retyped file do not tick its old row.
assert.ok(cellOf(m, 'financials', 'borrower').names.indexOf('Retyped.pdf') < 0);
T.state = {caseId: 'LA-1', cif: '1', extractions: {}, rawExtractions: {}};

// CMR and Exposure Reports are required wherever a CIF exists (UAT Nov, Pradeep).
f = pack(); f.declaredCif = '9007889'; f.declaredName = 'Alpha Trading LLC';
f.intake = {coBorrowerNames: 'Beta Foods LLC; CIF 9094029; Gamma LLC', guarantorNames: 'Sam Lee', corpGuarantorNames: 'Delta Corp', partyCifs: {deltacorp: '777888'}};
f.files = [file('alpha cmr.pdf', 'cmr', 'borrower', 'Alpha Trading LLC'),
  file('beta exposure.pdf', 'bank_exposure', 'coborrower', 'Beta Foods LLC')];
T.flow = f;
T.state = {caseId: 'LA-9007889', cif: '9007889', extractions: {}, rawExtractions: {
  'cmr#part0': {_file: 'alpha cmr.pdf', cif: 9007889}, 'bank_exposure#part0': {_file: 'beta exposure.pdf', cif: '09094029'}}};
m = T._docGridModel();
const atCol = (k, name) => m.groups.flatMap(g => g.rows).find(r => r.key === k).cells[m.cols.findIndex(c => c.name === name)].state;
assert.strictEqual(atCol('cmr', 'Alpha Trading LLC'), 'have');
assert.strictEqual(atCol('bank_exposure', 'Alpha Trading LLC'), 'miss');   // the borrower always has a CIF
assert.strictEqual(atCol('bank_exposure', 'Beta Foods LLC'), 'have');      // its CIF is on its own report...
assert.strictEqual(atCol('cmr', 'Beta Foods LLC'), 'miss');                // ...so its CMR is owed
assert.strictEqual(atCol('bank_exposure', 'CIF 9094029'), 'have');         // declared twice: found by the CIF printed
assert.strictEqual(atCol('cmr', 'CIF 9094029'), 'miss');
assert.strictEqual(atCol('cmr', 'Delta Corp'), 'miss');                    // a CIF declared against the name
assert.strictEqual(atCol('cmr', 'Gamma LLC'), '');                         // no CIF known: not owed
assert.strictEqual(atCol('bank_exposure', 'Sam Lee'), '');
// One party declared twice: a licence filed under the name is not owed by the CIF column.
f.files.push(file('beta tl.pdf', 'trade_licence', 'coborrower', 'Beta Foods LLC'));
T.raw['id#part0'] = {_file: 'beta tl.pdf'};
m = T._docGridModel();
assert.strictEqual(atCol('trade_licence', 'Beta Foods LLC'), 'have');
assert.strictEqual(atCol('trade_licence', 'CIF 9094029'), 'case');
assert.strictEqual(atCol('aecb', 'CIF 9094029'), 'miss');                  // held by neither: still owed
assert.strictEqual(atCol('financials', 'Beta Foods LLC'), 'miss');
f.intake.laType = 'nonfinancial';                                          // non-financial: nobody owes audited financials
m = T._docGridModel();
assert.strictEqual(atCol('financials', 'Beta Foods LLC'), '');
// The % of the bank's wildcard search is not part of a name, in the Dedupe remarks or anywhere.
T.state = {caseId: 'LA-1', cif: '1', extractions: {}, rawExtractions: {}};
T.flow = pack();
T.applyExtractions({'screening#part0': {_subject: '%AI %Noor', parties: [{name: '%AI %Noor %Elect.% Ware %Tr.% LLC', blacklist: 'N'}, {name: 'Techno% Plus %Tech.%Sole% Proprietorship'}, {name: 'Plain LLC'}]},
  'aecb#part0': {parties: [{name: '100% Owner LLC'}]}});
assert.deepStrictEqual(Array.from(T.raw['screening#part0'].parties, x => x.name), ['AI Noor Elect. Ware Tr. LLC', 'Techno Max Tech. Sole Proprietorship', 'Plain LLC']);
assert.strictEqual(T.raw['screening#part0']._subject, 'AI Noor');
assert.strictEqual(T.raw['aecb#part0'].parties[0].name, '100% Owner LLC');  // other documents are untouched
// N/A heads the Real Estate Code list.
assert.strictEqual(T.lists.real_estate_code[0], 'N/A');
T.state = {caseId: 'LA-1', cif: '1', extractions: {}, rawExtractions: {}};

// --- upload failures say why
assert.ok(/open in another program/.test(T._uploadWhy({name: 'NotReadableError', message: 'x'})));
assert.ok(/upload limit/.test(T._uploadWhy(new Error('HTTP 413'))));
assert.strictEqual(T._apiRefusal({detail: {code: 'E_VALIDATION', message: 'file exceeds 20MB'}}), 'file exceeds 20MB');
const box = id => boxes[id] || (boxes[id] = new Proxy({}, {get(t, k){ return k in t ? t[k] : S[k]; },
  set(t, k, v){ if(k === 'innerHTML') t.html = v; if(k === 'textContent') t.text = v; t[k] = v; return true; }}));
ctx.document = new Proxy(S, {get(t, k){ return k === 'getElementById' ? box : S[k]; }});
(async () => {
  T.setApi(async () => ({detail: {message: 'file exceeds 20MB'}}));
  await assert.rejects(T.uploadForClassify('big.pdf', new ArrayBuffer(1), 'application/pdf', true), /file exceeds 20MB/);
  const bytes = () => new ArrayBuffer(1);
  const F = (name, size, buf) => ({name, size, arrayBuffer: buf || (async () => bytes())});
  f = pack(); T.flow = f;
  await T.flowAddFiles([F('good.pdf', 1), F('empty.pdf', 0), F('~$open.xlsx', 1), F('Thumbs.db', 1), F('locked.pdf', 1, async () => { const e = new Error('x'); e.name = 'NotReadableError'; throw e; }), F('good.pdf', 1)]);
  assert.deepStrictEqual(Array.from(f.files, x => x.name), ['good.pdf']);
  const shown = boxes.fIssues.html;
  for(const s of ['empty.pdf', '~$open.xlsx', 'locked.pdf', 'already in the list', '4 files were not added']) assert.ok(shown.indexOf(s) >= 0, s);
  assert.ok(shown.indexOf('Thumbs.db') < 0);                                 // OS litter stays quiet
  assert.ok(/Added 1 file/.test(boxes.intakeNote.text));
  await T.flowAddFiles([]);                                                  // a drag that carried no file
  assert.ok(/held no files/.test(boxes.fIssues.html));
  await T.flowAddFiles([F('next.pdf', 1)]);                                  // and a clean add clears the box
  assert.strictEqual(boxes.fIssues.html, '');
  // A file dropped outside the upload area is stopped, not opened over the page.
  let stopped = false;
  listeners.drop({dataTransfer: {types: ['Files']}, defaultPrevented: false, preventDefault(){ stopped = true; }});
  assert.ok(stopped);
  console.log('ok doc_grid: availability grid, upload failures named');
})().catch(e => { console.error(e); process.exit(1); });
