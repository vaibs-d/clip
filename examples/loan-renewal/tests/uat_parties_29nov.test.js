// UAT 29 Nov, parties theme: CROPS guarantors, guarantor and co-borrower CIFs and ratings,  node tests/uat_parties_29nov.test.js
// related CIFs, joint conduct rows, headcount. Made-up data.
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
function load(intake, exts, cif, quiz){
  ctx.__i = intake; ctx.__e = exts; ctx.__c = cif; ctx.__q = quiz || {};
  run(`state = {caseId: 'LA-1', cif: __c, extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: JSON.parse(JSON.stringify(__q)), intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: __c};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cell = id => { const [s, a] = id.split('!'); return JSON.parse(run(`(() => { cvInvalidate(); const sec = LA_SECTIONS.find(x => x.k === '${s}');
  const it = sec.it.find(i => i.a === '${a}') || sec.it.find(i => i.a === '${a}'.replace(/\\d+/g, ''));
  const c = {it, addr: '${a}', row: it.a === '${a}' ? null : +'${a}'.replace(/\\D/g, '')}; const v = cellValue(sec, c);
  return JSON.stringify({v: v.v == null ? null : v.v, note: v.note || '', from: v.from || null, file: v.cite && v.cite.file || null,
    cites: Array.isArray(v.cites) ? v.cites.map(x => x.file) : null}); })()`)); };
const B = 'ALPHA WIDGETS TRADING LLC';

// --- Notes for CROPS: only the guarantors the RM declared ----------------------------------
{
  const crops = () => { const out = []; for(let r = 353; r <= 356; r++){ const a = cell('guarantors!A' + r).v; if(a) out.push(a); } return out; };
  const st = {'structure#part0': {_file: 'Structure Sheet(2026_11_01_10_00_00)(s.xlsx).xlsx', _party: 'borrower', guarantors: [
    {name: 'RAVI KUMAR MENON', guarantor_kind: 'personal'},
    {name: 'OMEGA IMPEX LLC', guarantor_kind: 'corporate'},
    {name: 'GAMMA HOLDINGS LLC', guarantor_kind: 'corporate'}]}};
  // One PG and one CG declared: the third name the sheet reads is not seated.
  load({borrowerName: B, guarantorNames: 'Ravi Kumar Menon', corpGuarantorNames: 'Gamma Holdings L.L.C'}, st, '1234567', {guarantors: 'yes', corpGuarantors: 'yes'});
  assert.deepStrictEqual(crops().map(s => s.toUpperCase()).sort(), ['GAMMA HOLDINGS LLC', 'RAVI KUMAR MENON'], JSON.stringify(crops()));
  // A related party the RM declared is not a guarantor.
  load({borrowerName: B, guarantorNames: 'Ravi Kumar Menon', relatedPartyNames: 'Omega Impex LLC'}, st, '1234567', {guarantors: 'yes', related: 'yes'});
  assert.deepStrictEqual(crops().map(s => s.toUpperCase()), ['RAVI KUMAR MENON'], JSON.stringify(crops()));
  // Both answers No: no guarantor row.
  load({borrowerName: B}, st, '1234567', {guarantors: 'no', corpGuarantors: 'no'});
  assert.deepStrictEqual(crops(), []);
  // The borrower standing as corporate guarantor keeps its row and its own CIF.
  const st2 = {'structure#part0': {_file: st['structure#part0']._file, _party: 'borrower', guarantors: [
    {name: B, guarantor_kind: 'corporate'}, {name: 'RAVI KUMAR MENON', guarantor_kind: 'personal'}, {name: 'OMEGA IMPEX LLC', guarantor_kind: 'corporate'}]}};
  load({borrowerName: B, guarantorNames: 'Ravi Kumar Menon'}, st2, '1234567', {guarantors: 'yes'});
  assert.deepStrictEqual(crops().map(s => s.toUpperCase()).sort(), [B, 'RAVI KUMAR MENON'], JSON.stringify(crops()));
  // Nothing declared, nothing answered: the read stands.
  load({borrowerName: B}, st, '1234567');
  assert.strictEqual(crops().length, 3);
}

// --- CROPS guarantor CIF: the exposure report first, then the CIF declared on Declare ------
{
  const G1 = 'RAVI KUMAR MENON', G2 = 'SUNITA RAO PILLAI';
  const k = n => run(`_nameKey(${JSON.stringify(n)})`);
  const ex = {
    'structure#part0': {_file: 'Structure Sheet(2026_11_01_10_00_00)(s.xlsx).xlsx', _party: 'borrower', guarantors: [
      {name: G1, guarantor_kind: 'personal'}, {name: G2, guarantor_kind: 'personal'}]},
    'bank_exposure#part0': {_file: 'Customer Exposure(2026_11_01_10_00_00)(e.pdf).pdf', _party: 'borrower', cif: '1234567', customer_name: B,
      related_parties: [{name: G1, cif: '7000001'}]}};
  const rowOf = n => { for(let r = 353; r <= 356; r++) if(String(cell('guarantors!A' + r).v || '').toUpperCase() === n) return r; return 0; };
  load({borrowerName: B, guarantorNames: G1 + '; ' + G2, partyCifs: {[k(G1)]: '7999999', [k(G2)]: '7000002'}}, ex, '1234567', {guarantors: 'yes'});
  const r1 = rowOf(G1), r2 = rowOf(G2);
  assert.ok(r1 && r2, 'both guarantors seated');
  assert.strictEqual(String(cell('guarantors!D' + r1).v), '7000001', 'the exposure report answers first');
  const d2 = cell('guarantors!D' + r2);
  assert.strictEqual(String(d2.v), '7000002', JSON.stringify(d2));
  assert.strictEqual(d2.from, 'intake');
  assert.strictEqual(cell('guarantors!E' + r2).v, null, 'address stays blank');
  assert.strictEqual(cell('guarantors!H' + r2).v, null, 'mobile stays blank');
  // No CIF declared and none printed: blank, never a guess.
  load({borrowerName: B, guarantorNames: G1 + '; ' + G2}, ex, '1234567', {guarantors: 'yes'});
  assert.strictEqual(cell('guarantors!D' + rowOf(G2)).v, null);
}

// --- CL rating per co-borrower row, each citing its own read ---------------------------------
{
  const C1 = 'DELTA SUPPLIES FZE', C2 = 'EPSILON GENERAL TRADING LLC';
  const lic = (n, i, party) => ({_file: 'Trade Licence(2026_11_01_10_00_0' + i + ')(' + n.split(' ')[0] + '.pdf).pdf', _party: party, _subject: n,
    entities: [{name: n, license_issue_date: '01/0' + (i + 1) + '/2015', emirate: 'Dubai', legal_form: 'Limited Liability Company'}], partners: []});
  const rt = (n, r, i) => ({_file: 'Rating(2026_11_01_10_00_0' + i + ')(' + n.split(' ')[0].toLowerCase() + '_rating.pdf).pdf', _party: 'coborrower', _subject: n,
    current_rating: r, proposed_rating: r});
  const ex = {'trade_licence#part0': lic(B, 0, 'borrower'), 'trade_licence#part1': lic(C1, 1, 'coborrower'), 'trade_licence#part2': lic(C2, 2, 'coborrower'),
    'rating#part0': rt(C2, 5, 3), 'rating#part1': rt(C1, 7, 4),
    'rating#part2': {_file: 'Rating(2026_11_01_10_00_05)(alpha_rating.pdf).pdf', _party: 'borrower', _subject: B, current_rating: 6, proposed_rating: 6}};
  load({borrowerName: B, structure: 'joint', coBorrowerNames: C1 + '; ' + C2}, ex, '1234567');
  const seat = {};
  for(let r = 60; r <= 63; r++){ const a = cell('profile!A' + r).v; if(a) seat[String(a).toUpperCase()] = r; }
  assert.ok(seat[C1] && seat[C2], JSON.stringify(seat));
  const j1 = cell('profile!J' + seat[C1]), j2 = cell('profile!J' + seat[C2]);
  assert.strictEqual(String(j1.v), '7', JSON.stringify(j1));
  assert.ok(/delta_rating/.test(j1.file), 'J cites the co-borrower\'s own rating: ' + j1.file);
  assert.strictEqual(String(j2.v), '5', JSON.stringify(j2));
  assert.ok(/epsilon_rating/.test(j2.file), j2.file);
  // Two MRAs for one co-borrower: the newer file's rating.
  const ex3 = Object.assign({}, ex, {'rating#part3': Object.assign(rt(C1, 4, 9), {_file: 'Rating(2026_11_20_10_00_00)(delta_rating_new.pdf).pdf'})});
  load({borrowerName: B, structure: 'joint', coBorrowerNames: C1 + '; ' + C2}, ex3, '1234567');
  assert.strictEqual(String(cell('profile!J' + seat[C1]).v), '4');
  // A co-borrower with no rating of its own: blank, not another party's.
  const ex2 = Object.assign({}, ex); delete ex2['rating#part0'];
  load({borrowerName: B, structure: 'joint', coBorrowerNames: C1 + '; ' + C2}, ex2, '1234567');
  assert.strictEqual(cell('profile!J' + seat[C2]).v, null);
}

// --- Related CIFs (D73): CMR first, then the exposure report, each print cited, no co-borrower
{
  const C = 'DELTA SUPPLIES FZE';
  const ex = {
    'bank_exposure#part0': {_file: 'Customer Exposure(2026_11_01_10_00_00)(borrower exposure.pdf).pdf', _party: 'borrower', cif: '1234567', customer_name: B,
      related_parties: [{cif: '7000003', name: 'OMEGA IMPEX LLC'}, {cif: '7000001', name: 'RAVI KUMAR MENON'}, {cif: '7000009', name: C}]},
    'cmr#part0': {_file: 'BBG CMR(2026_11_01_10_00_00)(borrower cmr.pdf).pdf', _party: 'borrower', cif: '1234567', customer_name: B,
      related_parties: [{cif: '7000001', name: 'RAVI KUMAR MENON'}, {cif: '1234567', name: B}]},
    'cmr#part1': {_file: 'BBG CMR(2026_11_01_10_00_00)(delta cmr.pdf).pdf', _party: 'coborrower', cif: '7000009', customer_name: C,
      related_parties: [{cif: '7000001', name: 'RAVI KUMAR MENON'}]}};
  load({borrowerName: B, structure: 'joint', coBorrowerNames: C}, ex, '1234567');
  const d = cell('group!D73');
  assert.strictEqual(d.v, '7000001 - RAVI KUMAR MENON\n7000003 - OMEGA IMPEX LLC', JSON.stringify(d));
  assert.strictEqual(d.from, 'cmr');
  assert.ok(/borrower cmr/.test(d.file), d.file);
  assert.deepStrictEqual(d.cites.map(f => /cmr\.pdf/.test(f) ? 'cmr' : 'exposure'), ['cmr', 'exposure'], JSON.stringify(d.cites));
  // Only the CMR lists anyone: one source, that CMR.
  load({borrowerName: B, structure: 'joint', coBorrowerNames: C}, {'cmr#part0': ex['cmr#part0'], 'cmr#part1': ex['cmr#part1']}, '1234567');
  const d2 = cell('group!D73');
  assert.strictEqual(d2.v, '7000001 - RAVI KUMAR MENON');
  assert.strictEqual(d2.cites, null);
  assert.ok(/borrower cmr/.test(d2.file), d2.file);
}

// --- No SAS: a co-borrower's statement row at the borrower's bank keeps its own seat ----------
{
  const C = 'DELTA SUPPLIES FZE';
  load({borrowerName: B, structure: 'joint', coBorrowerNames: C}, {}, '1234567');
  ctx.__rows = [
    {bank_name: 'RAKBANK', _party: 'borrower', _file: 'Perfios(2026_11_01_10_00_00)(alpha.pdf).pdf', months_covered: 6, credit_turnover_aed: 2400000, average_balance_aed: 300000},
    {bank_name: 'RAKBANK', _party: 'coborrower', _file: 'Perfios(2026_11_01_10_00_00)(delta.pdf).pdf', months_covered: 6, credit_turnover_aed: 0, average_balance_aed: 90000},
    {bank_name: 'ADCB', _party: 'borrower', _file: 'Perfios(2026_11_01_10_00_00)(alpha adcb.pdf).pdf', months_covered: 6, credit_turnover_aed: 500000, average_balance_aed: 40000}];
  const out = JSON.parse(run('JSON.stringify(_conductGrouped(JSON.parse(JSON.stringify(__rows)), state.extractions, 6))'));
  const acc = out.filter(r => !r._head);
  assert.deepStrictEqual(acc.map(r => r.average_balance_aed).sort((a, b) => a - b), [40000, 90000, 300000], JSON.stringify(out));
  const heads = out.filter(r => r._head).map(r => r.bank_name);
  assert.ok(heads.some(h => /-Borrower$/.test(h)) && heads.some(h => /Co-Borrower$/.test(h)), JSON.stringify(heads));
  // Each party at its own bank only: nothing to keep apart, no party headings (as before).
  ctx.__rows[1].bank_name = 'FAB';
  const out2 = JSON.parse(run('JSON.stringify(_conductGrouped(JSON.parse(JSON.stringify(__rows)), state.extractions, 6))'));
  assert.strictEqual(out2.filter(r => r._head).length, 0, JSON.stringify(out2));
  assert.strictEqual(out2.length, 3);
}

// --- Number of employees: no borrower list, no 'Borrower: 0' --------------------------------
{
  const C = 'DELTA SUPPLIES FZE';
  const mol = (party, n, count) => ({_file: 'MOL(2026_11_01_10_00_00)(' + n.split(' ')[0].toLowerCase() + ' mol.pdf).pdf', _party: party, employer_name: n,
    establishments: [{name: n, employee_count: count, relation: 'subject'}]});
  load({borrowerName: B, structure: 'joint', coBorrowerNames: C}, {'mol#part0': mol('coborrower', C, 19)}, '1234567');
  assert.strictEqual(cell('exposure_summary!C53').v, 'Co-Borrower: 19');
  load({borrowerName: B, structure: 'joint', coBorrowerNames: C}, {'mol#part0': mol('coborrower', C, 19), 'mol#part1': mol('borrower', B, 12)}, '1234567');
  assert.strictEqual(cell('exposure_summary!C53').v, 'Borrower: 12; Co-Borrower: 19');
}

// --- CROPS roster: guarantors declared by CIF alone, and a name in two romanisations ---------
{
  const crops = () => { const out = []; for(let r = 353; r <= 356; r++){ const a = cell('guarantors!A' + r).v; if(a) out.push(String(a).toUpperCase().replace(/^MR\.? /, '')); } return out.sort(); };
  // Two guarantors declared as 'CIF a; CIF b': both stay on the roster.
  run(`__h = {guarantorNames: 'CIF 7000001; CIF 7000002'}; _healPartyNames(__h)`);
  assert.strictEqual(run('__h.guarantorNames'), 'CIF 7000001; CIF 7000002', 'heal');
  // 'Name; CIF n' still puts the CIF beside the name (UAT 10 Nov).
  run(`__h = {guarantorNames: 'Ravi Kumar Menon; CIF 7000001'}; _healPartyNames(__h)`);
  assert.strictEqual(run('__h.guarantorNames'), 'Ravi Kumar Menon');
  const ex = {'structure#part0': {_file: 'Structure Sheet(2026_11_01_10_00_00)(s.xlsx).xlsx', _party: 'borrower', guarantors: [
      {name: 'Mr. Ravi Kumar Menon', guarantor_kind: 'personal'}, {name: 'Mr. Sunil Rao Pillai', guarantor_kind: 'personal'}, {name: 'Mr. Arun Das', guarantor_kind: 'personal'}]},
    'cmr#part0': {_file: 'BBG CMR(2026_11_01_10_00_00)(ravi.pdf).pdf', _party: 'guarantor', cif: '7000001', customer_name: 'RAVI KUMAR MENON'},
    'cmr#part1': {_file: 'BBG CMR(2026_11_01_10_00_00)(sunil.pdf).pdf', _party: 'guarantor', cif: '7000002', customer_name: 'SUNIL RAO PILLAI'}};
  const intake = {borrowerName: B, guarantorNames: 'CIF 7000001; CIF 7000002'};
  run(`__h = ${JSON.stringify(intake)}; _healPartyNames(__h)`);
  load(JSON.parse(run('JSON.stringify(__h)')), ex, '1234567', {guarantors: 'yes'});
  assert.deepStrictEqual(crops(), ['RAVI KUMAR MENON', 'SUNIL RAO PILLAI'], JSON.stringify(crops()));
  // The sheet's 'Pradeep' for the declared 'Pratheep' is the same guarantor; another person is not.
  const ex2 = {'structure#part0': {_file: ex['structure#part0']._file, _party: 'borrower', guarantors: [
    {name: 'Mr. Pradeep Kumar Thankappan', guarantor_kind: 'personal'}, {name: 'Mr. Pradeep Kumar Nair', guarantor_kind: 'personal'}]}};
  load({borrowerName: B, guarantorNames: 'PRATHEEP KUMAR THANKAPPAN'}, ex2, '1234567', {guarantors: 'yes'});
  assert.deepStrictEqual(crops(), ['PRADEEP KUMAR THANKAPPAN'], JSON.stringify(crops()));
}
