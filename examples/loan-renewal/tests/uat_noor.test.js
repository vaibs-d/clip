// UAT Nov, LA-9007889 tracker (Pradeep): the LA sheet items. Runs the page's own script
// in a sandbox with the DOM stubbed:  node tests/uat_noor.test.js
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
const cellHtml = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  return _xlCellHtml(sec, secCells(sec).find(x => x.addr === a)); })()`); };
const base = {'structure#part0': {customer_name: 'ALPHA TRADING LLC', _file: 's.xlsx', _party: 'borrower'}};

// Items 32-33: the declared roster survives the extractions arriving before the answers.
load({}, base);
assert.ok(!cell('related_party_details!A298'));
run(`flow.intake = {relatedPartyNames: 'Beta LLC; Right Source (Branch –; Qusais); Gamma LLC –; Branch 1'};
     _healPartyNames(flow.intake); _refreshDeclaredDoc();`);
assert.strictEqual(cell('related_party_details!A298'), 'Beta LLC');
assert.strictEqual(cell('related_party_details!A299'), 'Right Source (Branch – Qusais)');
assert.strictEqual(cell('related_party_details!A300'), 'Gamma LLC – Branch 1');
assert.ok(!cell('related_party_details!A301'));
// Unchanged names are left exactly as typed.
ctx.__n = 'A LLC; B (Dubai); C-D LLC'; assert.strictEqual(run(`(() => { const i = {relatedPartyNames: __n}; _healPartyNames(i); return i.relatedPartyNames; })()`), 'A LLC; B (Dubai); C-D LLC');

// Items 5-9, 14: template formulas as Excel reads them. A blank is 0 in + and -...
load({borrowerName: 'ALPHA TRADING LLC'}, base);
run(`flow.edits['facility_snapshot!D29'] = {value: 2015742}; flow.edits['facility_snapshot!C29'] = {value: 0};
     flow.edits['group_exposure!B34'] = {value: 2000}; flow.edits['group_exposure!C34'] = {value: 500};
     flow.edits['group_exposure!B35'] = {value: 300}; flow.edits['profile!A59'] = {value: 'ALPHA TRADING LLC'}; cvInvalidate();`);
assert.strictEqual(cell('facility_snapshot!F29'), 2015742);
assert.strictEqual(cell('group_exposure!J34'), 2000);
assert.strictEqual(cell('group_exposure!L34'), 2500);
// ...and with no input at all the cell stays blank: nothing is invented.
assert.ok(!cell('facility_snapshot!A25'));
assert.ok(!cell('group_exposure!H34'));
// Total rows the section map has no cell for (B48 =L44, B49 =J44).
assert.strictEqual(cell('exposure_summary!B48'), 2800);
assert.strictEqual(cell('exposure_summary!B49'), 2300);
// Text ranks above a number in Excel: =IF(A59>0,A59,"") mirrors the name.
assert.strictEqual(cell('industry!A66'), 'ALPHA TRADING LLC');
// The total row sits in its own table.
const groupHtml = run(`_xlTableSection(LA_SECTIONS.find(s => s.k === 'group_exposure'))`);
assert.ok(/>Total</.test(groupHtml) && />2,300</.test(groupHtml) && />2,800</.test(groupHtml), 'group total row');
assert.ok(/1 *<\/th>|<\/table>/.test(groupHtml));

// Item 26: a reported limit is totalled, from row 186 on as above it; item 27: highlighted.
ctx.__e2 = null;
run(`for(const [a, v] of [['A186', 'Al Tamani'], ['D186', 297], ['E186', 297], ['F186', 0], ['G186', 0], ['A187', 'Eco'], ['D187', 'Nil']]) flow.edits['external_borrowings!' + a] = {value: v}; cvInvalidate();`);
assert.strictEqual(cell('external_borrowings!H186'), 297);
assert.strictEqual(cell('external_borrowings!I186'), 297);
assert.ok(/xexp/.test(cellHtml('external_borrowings!D186')));
assert.ok(!/xexp/.test(cellHtml('external_borrowings!D187')));

// Item 13: an amended value is marked, an untouched one is not.
assert.ok(/xamend/.test(cellHtml('facility_snapshot!D29')));
assert.ok(!/xamend/.test(cellHtml('facility_snapshot!F29')));
// Item 17: Related CIFs wrap rather than clip.
run(`flow.edits['group!D73'] = {value: '1 - A\\n2 - B'}; cvInvalidate();`);
assert.ok(/xwrapc/.test(cellHtml('group!D73')));
// Extracted text reaches the sheet as text.
run(`flow.edits['group!A73'] = {value: '<img src=x>'}; cvInvalidate();`);
assert.ok(cellHtml('group!A73').indexOf('<img') < 0);

// Item 11: Emirate from the licence, ahead of an MOA notarised elsewhere.
load({borrowerName: 'ALPHA TRADING LLC'}, {'trade_licence#part0': {_file: 'MOA ALPHA.pdf', _party: 'borrower',
    entities: [{name: 'ALPHA TRADING LLC', emirate: 'Dubai'}]},
  'trade_licence#part1': {_file: 'TL BORROWER.pdf', _party: 'borrower',
    entities: [{name: 'ALPHA TRADING LLC', emirate: 'الشارقة (Sharjah)', trade_license_number: '123'}]}});
assert.strictEqual(cell('profile!E59'), 'Sharjah');

// Items 15-16: no PY LA leaves Industry to the RM, and says so; with one, it fills.
const cmr = {'cmr#part0': {_file: 'c.pdf', industry: 'TRADE - TRADE', sector: 'SME', customer_name: 'ALPHA TRADING LLC', cif: 9007889}};
load({borrowerName: 'ALPHA TRADING LLC', priorLa: 'no'}, cmr);
assert.ok(!cell('industry!C66') && !cell('industry!E66'));
assert.ok(/Manual update required \/ User to update/.test(cellHtml('industry!C66')));
// Activity (G) is the template's lookup from Sector, not the RM's: it is not marked manual.
assert.ok(!/Manual update required/.test(cellHtml('industry!G66')));
load({borrowerName: 'ALPHA TRADING LLC', priorLa: 'yes'}, cmr);
assert.ok(!/Manual update required/.test(cellHtml('industry!G66')));

// Item 23: comments are the RM's.
for(const k of ['vat_variance!A164', 'banking_conduct_comments!A127', 'pre_screening!F240', 'projects_orders!D179']) assert.ok(!cell(k), k);

// Items 28-29: every party screened gets a line; a hit is reported; unread says so.
const enc = (n, nm, st) => ({['cbrb#part' + n]: Object.assign({_file: `CBRB Checks(2026_10_06_10_00_00)(ENC17869617196${n}.pdf).pdf`, subject_name: nm}, st ? {ofac_status_description: st} : {})});
load({borrowerName: 'ALPHA TRADING LLC'}, Object.assign({}, enc(1, 'Clear Co', 'No Hit'), enc(2, 'Hit Co', 'Hit - review'), enc(3, 'Unread Co'), enc(4, 'Pending Co', 'Pending')));
const rb5 = cell('pre_screening!C236');
assert.ok(/06\/10\/2026/.test(rb5));
assert.ok(/Clear Co - Blacklist: no match; Firco: no match/.test(rb5));
assert.ok(/Hit Co - Blacklist: no match; Firco: match found: Hit - review/.test(rb5));
assert.ok(/Unread Co - Blacklist: no match; Firco: not read/.test(rb5));
assert.ok(!/Unread Co - NIL/.test(rb5));
// Pending is an uncleared alert: neither clear nor a finding.
assert.ok(/Pending Co - Blacklist: no match; Firco: match found, status Pending \(details on the ENC print\) - BU \/ RM to investigate and update/.test(rb5));
assert.ok(!/Pending Co - (NIL|ADVERSE)/.test(rb5));

// Item 12: a CIF on the bank's report, spelled its way, reaches a guarantor.
load({borrowerName: 'ALPHA TRADING LLC', guarantorNames: 'Mr.Sayed Mohammed Jowuhcoli Nbusonb; Ann Roe'},
  {'bank_exposure#part0': {_file: 'e.pdf', cif: 9007889, related_parties: [{name: 'SAYED MUHAMMED JOWUHCOLI NBUSONB', cif: '8881085'}]}});
const m = JSON.parse(run(`JSON.stringify((() => { flow.files = [{name: 'e.pdf', key: 'bank_exposure', party: 'borrower', subject: 'ALPHA TRADING LLC', src: 'ai'}]; const m = _docGridModel();
  return {cols: m.cols.map(c => [c.name, c.cif]), cmr: m.groups.flatMap(g => g.rows).find(r => r.key === 'cmr').cells.map(c => c.state)}; })())`));
const si = m.cols.findIndex(c => /Sayed/.test(c[0])), ai = m.cols.findIndex(c => /Ann/.test(c[0]));
assert.strictEqual(m.cols[si][1], '8881085');
assert.strictEqual(m.cmr[si], 'miss');
assert.strictEqual(m.cmr[ai], '');
// The tick is drawn, so Windows cannot render it as another glyph.
assert.ok(/<svg class="fdgtick"/.test(run(`_partiesTableHtml()`)) );
assert.ok(run(`_partiesTableHtml()`).indexOf('&#10004;') < 0);

// Items 3-4: the template's own wording.
const lab = (k, a) => { ctx.__k = k; ctx.__a = a; return run(`LA_SECTIONS.find(s => s.k === __k).it.find(i => i.a === __a).l`); };
assert.ok(/subject to 3 or more deferrals of instalments/.test(lab('sicr_checklist', 'D11')));
assert.ok(/^a\. The LFI makes an account-specific provision/.test(lab('utp_checklist', 'D8')));
console.log('ok uat_noor: LA-9007889 tracker items');
