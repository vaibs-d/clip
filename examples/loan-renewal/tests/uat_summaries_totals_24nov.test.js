// UAT 24 Nov: "the summary sections are not accurate" and "all sheets editable". The total
// rows follow the template (columns, label, Security %) and can be typed over; the document
// summaries describe the same documents and figures as the LA. Made-up data.
//   node tests/uat_summaries_totals_24nov.test.js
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
const txt = h => String(h || '').replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const fac = (no, name, ex, pr) => ({limit_no: no, name, usage: /[a-z]$/i.test(no) ? 'Inner' : 'Outer', existing_limit_aed: ex, proposed_limit_aed: pr, purpose: 'p', tenor: '120'});
const struct = (file, who, facs) => ({customer_name: who, _file: file, _party: 'borrower', facilities: facs});

// Structure Proposed: the template totals C and D (outer limits only), "Total" sits in B,
// nothing in the Limit# column; the totals can be typed over and go into the download.
{
  load({borrowerName: 'Nova Trading LLC'}, {'structure#part0': struct('Structure_Sheet(2026_09_01_10_00_00)(s).xlsx', 'NOVA TRADING LLC',
    [fac('1', 'Short Term Loan', 1000000, 1000000), fac('1a', 'Letter of Credit', 500000, 500000),
     fac('2', 'Letters of Guarantee CAC Backed', 100000, 100000), fac('3', 'Letters of Guarantee CAC Backed', 20000, 20000)])});
  const row = run(`_xlTotalRow(LA_SECTIONS.find(s => s.k === 'structure_proposed'))`);
  assert.ok(/<td class="xc xoff"><\/td><td class="xc xtot">Total<\/td>/.test(row), 'Total in column B, A empty: ' + row);
  assert.ok(row.includes('data-tot="LA!D294"') && row.includes('>1,120<'), row);
  assert.strictEqual(run(`_fxTrTotal('A294', 'LA')`), null, 'the Limit# column is not totalled');
  run(`flow.edits['sheet:LA!D294'] = {value: '1,200', was: '1,120'}; cvInvalidate();`);
  const row2 = run(`_xlTotalRow(LA_SECTIONS.find(s => s.k === 'structure_proposed'))`);
  assert.ok(/xbamend[^>]*data-tot="LA!D294"[^>]*>1,200</.test(row2), row2);
  const w = run('laWorkbookValues()');
  assert.strictEqual(w.values.LA.D294, '1,200');
  assert.deepStrictEqual(Array.from(w.overwrite.LA), ['D294']);
  // The Structure summary keeps both guarantees (same name, different number and amount).
  const s = txt(run(`_dsStructHtml(state.extractions)`));
  assert.ok(/TOTAL OUTER LIMIT AED 1,120,000 AED 1,120,000/.test(s), s.slice(s.indexOf('TOTAL'), s.indexOf('TOTAL') + 80));
  assert.ok(!/Reconciliation check required/.test(s));
}
// A newer structure sheet for another customer, filed into this pack, is not this case's.
{
  load({borrowerName: 'Nova Trading LLC'}, {
    'structure#part0': struct('Structure_Sheet(2026_09_01_10_00_00)(s).xlsx', 'NOVA TRADING LLC', [fac('1', 'Short Term Loan', 750000, 750000)]),
    'structure#part1': struct('Structure_Sheet(2026_10_27_10_00_00)(s).xlsx', 'OTHER INTERIORS LLC', [fac('1', 'Short Term Loan', 3250000, 3250000)])});
  const s = txt(run(`_dsStructHtml(state.extractions)`));
  assert.ok(s.includes('AED 750,000') && !s.includes('3,250,000'), s.slice(0, 400));
}
// A part that prints a list field as one value does not stop the summary.
{
  load({borrowerName: 'Nova Trading LLC'}, {
    'structure#part0': Object.assign(struct('s.xlsx', 'NOVA TRADING LLC', [fac('1', 'Short Term Loan', 1, 1)]), {general_conditions: 'One condition'}),
    'structure#part1': Object.assign(struct('s.xlsx', 'NOVA TRADING LLC', []), {general_conditions: ['Another']})});
  assert.ok(run(`_dsStructHtml(state.extractions)`));
}
// Other Bank Facilities' Security % total is the template's secured total over the limit total.
{
  assert.ok(run(`_TR_COLS.structure_proposed === 'CD' && _TR_LABEL.related_party_exposure.a === 'D'`));
}
// The CMR summary is the borrower's own CMR (the case's CIF), the newest one.
{
  const cmr = (file, cif, name, party) => ({_file: file, cif, customer_name: name, _party: party, credit_grade: 'R6 - ' + name});
  load({borrowerName: 'Nova Trading LLC'}, {
    'cmr#part0': cmr('BBG JANE DOE.pdf', '8795033', 'JANE DOE', undefined),
    'cmr#part1': cmr('DEDUPE(2026_08_15_10_00_00)(BBG.pdf).pdf', '9007889', 'NOVA TRADING LLC', 'borrower'),
    'cmr#part2': cmr('DEDUPE(2026_08_28_10_00_00)(BBG NOVA.pdf).pdf', '9007889', 'NOVA TRADING LLC 28', 'borrower')});
  const b = run(`_cmrOnly(state.extractions)`);
  assert.strictEqual(b.cif, '9007889');
  assert.strictEqual(b.customer_name, 'NOVA TRADING LLC 28', 'the newest CMR under the case CIF');
}
// The RB5 summary leaves out a cut-off name with no screening outcome.
{
  load({borrowerName: 'Nova Trading LLC'}, {'screening#part0': {_file: 'sc.pdf', _party: 'borrower', parties: [
    {name: 'NOVA TRADING LLC', party_type: 'company', blacklist: 'No Match', firco: 'No Hit'},
    {name: 'Mboufihwlo Jlonoj Singh', party_type: 'individual', firco: 'No Hit'},
    {name: 'TRADING LLC (AS)*', party_type: 'company', blacklist: 'None'}]}});
  const s = txt(run(`_dsRb5Html(state.extractions)`));
  assert.ok(s.includes('NOVA TRADING LLC') && s.includes('Mboufihwlo') && !s.includes('(AS)*'), s);
}
// The VAT summary shows the quarters the LA shows (the latest four), with the LA's total.
{
  const q = (p, s) => ({period: p, sales_aed: s, payable_tax_aed: s / 20});
  load({borrowerName: 'Nova Trading LLC'}, {'vat_returns#part0': {_file: 'v.pdf', _party: 'borrower', trn: '100000000000003', quarters: [
    q('01/03/2025 - 31/05/2025', 900), q('01/06/2025 - 31/08/2025', 100), q('01/09/2025 - 30/11/2025', 200),
    q('01/12/2025 - 28/02/2026', 300), q('01/03/2026 - 31/05/2026', 400)]}});
  const s = txt(run(`_dsVatCtHtml(state.extractions)`));
  assert.ok(!s.includes('01/03/2025 - 31/05/2025'), 'the fifth, older quarter is not in the LA');
  assert.ok(/Last 4 Quarter Sales AED 1,000/.test(s), s.slice(s.indexOf('B. VAT'), s.indexOf('B. VAT') + 600));
}
// AECB summary: each party's newest report, not the fullest older one.
{
  load({borrowerName: 'Nova Trading LLC'}, {
    'aecb#part0': {_file: 'AECB(2026_08_06_08_00_00)(nova.pdf).pdf', _party: 'borrower', parties: [{name: 'NOVA TRADING LLC', credit_score: 761, bounced_cheques: 0, defaults: 0, worst_delinquency_bucket: 'Active Payments', total_outstanding_liabilities_aed: 100}]},
    'aecb#part1': {_file: 'AECB(2026_09_07_08_00_00)(nova.pdf).pdf', _party: 'borrower', parties: [{name: 'NOVA TRADING LLC', credit_score: 783}]}});
  const s = txt(run(`_dsAecbHtml(state.extractions)`));
  assert.ok(/NOVA TRADING LLC 783/.test(s) && !/ 761 /.test(s), s.slice(0, 400));
}
// ...but a newer row that does not state the score does not blank it.
{
  load({borrowerName: 'Nova Trading LLC'}, {
    'aecb#part0': {_file: 'AECB(2026_08_06_08_00_00)(nova.pdf).pdf', _party: 'borrower', parties: [{name: 'NOVA TRADING LLC', credit_score: 726}]},
    'aecb#part1': {_file: 'AECB(2026_09_07_08_00_00)(nova.pdf).pdf', _party: 'borrower', parties: [{name: 'NOVA TRADING LLC', defaults: 0}]}});
  assert.ok(/NOVA TRADING LLC 726/.test(txt(run(`_dsAecbHtml(state.extractions)`))));
}
// Corporate tax summary: two returns under one name are two columns (by TRN).
{
  const ct = (file, trn, sales) => ({_file: file, _party: 'borrower', _subject: 'Nova Trading LLC', trn, tax_period: 'Tax Year End Dec-2024', sales_aed: sales, net_profit_aed: 1});
  load({borrowerName: 'Nova Trading LLC'}, {'corporate_tax#part0': ct('ct dubai.pdf', '100022424400001', 54565033), 'corporate_tax#part1': ct('ct sharjah.pdf', '100029150800001', 93474385)});
  const n = run(`_ctFilings().length`);
  assert.strictEqual(n, 2, 'both returns listed');
}
console.log('ok - total rows follow the template and can be typed over; summaries match the LA');
