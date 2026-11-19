// UAT 19 Nov, LA-9007889-c3 (Al Noor, co-borrower Al Tamani): a joint case checked cell by cell.
// 1 The co-borrower, also listed among the related entities, keeps its own licence: its
//   one owner at 100%, not the old MOA amendments' partners.
// 2 A signatory's cards printed under his indirect-exposure section of both companies'
//   reports are his (related side, F41), not the borrowing entity's (B41).
// 3 The conduct tables head the co-borrower's block with its name, the heading rows carry
//   no return counts, and each bank of one joint SAS workbook sits under its own company.
// 4 System Checks drops names cut off a cropped screenshot; a title-prefixed twin stays.
// node tests/uat_cob_noor_19nov.test.js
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
function load(intake, exts, cif){
  ctx.__i = intake; ctx.__e = exts; ctx.__c = cif;
  run(`state = {caseId: 'LA-1', cif: __c, extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: __c};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const cell = ref => { ctx.__r = ref; return run(`(() => { const [s, a] = __r.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  const c = secCells(sec).find(x => x.addr === a); const v = c && cellValue(sec, c); return v ? v.v : null; })()`); };

const sysCell = ref => { ctx.__r = ref; return run(`(() => { const sec = LA_SECTIONS.find(x => x.k === 'system_checklist');
  const c = secCells(sec).find(x => x.addr === __r); const v = c && cellValue(sec, c); return v ? v.v : null; })()`); };
const B = 'Al Noor Elect. Ware Tr. LLC', CO = 'Al Tamani Switchgear Assembly LLC – Sole Proprietorship';
const intake = {borrowerName: B, structure: 'joint', coBorrowerNames: CO,
  partyCifs: {altawasulswitchgearassemblysoleproprietorship: '9094029'},
  guarantorNames: 'Sayed Mohammed Jowuhcoli Nbusonb',
  relatedPartyNames: 'Al Tamani Switchgear Assembly LLC  Sole Proprietorship; Techno Max Tech. Cont. LLC  Sole Proprietorship'};
const lic = (file, party, ent, partners, extra) => Object.assign({_file: file, _fileId: file, _party: party, entities: [{name: ent, emirate: 'Sharjah'}],
  partners: partners.map(([n, nat, pct]) => ({name: n, nationality: nat, shareholding_pct: pct, entity_name: ent}))}, extra || {});
const base = {
  'structure#part0': {_file: 'Structure_Sheet(2026_10_28_13_49_20)(Structure_Sheet.xlsx).xlsx', _party: 'borrower', customer_name: B,
    structure_date: '28-Oct-2026', total_proposed_limit_aed: 2500000, proposed_security_aed: 500000,
    facilities: [{limit_no: '1', name: 'Short Term Loan - (Local/Import)', proposed_limit_aed: 2500000}]},
  // The RM's file names are swapped: the borrower's licence is 'CO BORROWER', the co-borrower's 'BORROWER'.
  'trade_licence#part0': lic('Constitutional Documents(2026_10_06_15_24_08)(AL NOOR CO BORROWER.pdf).pdf', 'coborrower', 'AL NOOR ELECT. WARE TR. L.L.C',
    [['OTWIFLOBUG AHMED OTWIFLOBUG OFYOLAAHU', 'UAE', 52], ['SAYED MOHAMMED JOWUHCOLI NBUSONB', 'India', 48]]),
  'trade_licence#part1': lic('Constitutional Documents(2026_10_06_15_24_08)(AL TAMANI SWITCHGEAR BORROWER.pdf).pdf', 'borrower',
    'AL TAMANI SWITCHGEAR ASSEMBLY L.L.C - SOLE PROPRIETORSHIP', [['SAYED MOHAMMED JOWUHCOLI NBUSONB', 'India', 100]]),
  // Old MOA amendments: 51 / 24 / 25, then 51 / 49 - people who have since left.
  'trade_licence#part2': lic('Constitutional Documents(2026_10_15_16_13_02)(ATS MOA 1.pdf).pdf', 'coborrower', CO,
    [['Yousef Mohammed Ali Lombiw Al Ali', 'UAE', 51], ['Mbodul Towuhbolu Nbobusohbu Mohammed', 'Indian', 24], ['Sayed Mohammed Towuhcolu', 'Indian', 25],
     ['Otweflobug Ahmed Otwefqobiw Al Yolaehu', 'UAE', 51]]),
  'trade_licence#part3': lic('Constitutional Documents(2026_10_15_16_13_02)(ATS MOA 2.pdf).pdf', 'coborrower', CO,
    [['Yousef Mohammed Ali Rashid', null, 51], ['Jan Syed Tombo Syed', null, 49]]),
};
load(intake, base, '9007889');
const owners = () => [77, 78, 79, 80, 81, 82, 83, 84].map(r => [cell('ownership!A' + r), cell('ownership!E' + r)]).filter(x => x[0]);
const o = owners();
const coAt = o.findIndex(x => /tamani/i.test(x[0]));
assert.ok(coAt > 0, JSON.stringify(o));
assert.deepStrictEqual(JSON.parse(JSON.stringify(o.slice(coAt + 1))).map(x => [x[0].toUpperCase(), x[1]]),
  [['SAYED MOHAMMED JOWUHCOLI NBUSONB', 1]], JSON.stringify(o));
// The borrower's block keeps its two owners.
assert.deepStrictEqual(JSON.parse(JSON.stringify(o.slice(1, coAt))).map(x => x[1]), [0.52, 0.48], JSON.stringify(o));
console.log('ok 1 co-borrower ownership');

// 2 Cards under the signatory's indirect section on both companies' reports.
const cards = own => [{account_number: '0369094029001', account_type: 'CURRENT ACCOUNT', balance_aed: 311303.21, holder_cif: own},
  {account_number: '5306446190406004', account_type: 'Credit Card', facility_type: 'Primary', limit_aed: 25000, outstanding_aed: 0, status: 'CLSB', holder_cif: '8881085'},
  {account_number: '5362726215916751', account_type: 'Credit Card', facility_type: 'Primary', limit_aed: 50000, outstanding_aed: -2363.36, status: 'NORM', holder_cif: '8881085'},
  {account_number: '5362727183932903', account_type: 'Credit Card', facility_type: 'Primary', limit_aed: 50000, outstanding_aed: -3274.45, status: 'NORM', holder_cif: '8881085'}];
const rel = [{name: 'SAYED MUHAMMED JOWUHCOLI NBUSONB', cif: '8881085', relationship: 'Auth signatory'}];
load(intake, Object.assign({}, base, {
  'bank_exposure#part0': {_file: 'co borrower exposure report.pdf', _party: 'coborrower', customer_name: 'AL TAMANI SWITCHGEAR ASSEMBLY LLC SOLE PROPRIETORSHIP', cif: '9094029', accounts: cards('9094029'), related_parties: rel},
  'bank_exposure#part1': {_file: 'borrower exposure report.pdf', _party: 'borrower', customer_name: 'AL NOOR ELECT WARE TR LLC', cif: '9007889', accounts: cards('9007889'), related_parties: rel}}), '9007889');
assert.strictEqual(cell('group_exposure!B41'), null);
assert.strictEqual(cell('group_exposure!F41'), 100);
// Without the section owner (an older read) the card stays where the report prints it.
load(intake, Object.assign({}, base, {
  'bank_exposure#part1': {_file: 'borrower exposure report.pdf', _party: 'borrower', customer_name: 'AL NOOR ELECT WARE TR LLC', cif: '9007889',
    accounts: cards('9007889').map(a => Object.assign({}, a, {holder_cif: undefined})), related_parties: rel}}), '9007889');
assert.strictEqual(cell('group_exposure!B41'), 100);
console.log('ok 2 signatory cards');

// 3 Conduct: one joint 6-month SAS workbook; each bank sheet names its company.
const sas6 = {_file: 'Bank Statement(2026_10_15_16_23_36)(Standard Account Statement - 6M NOOR.xls).xls', _party: 'borrower',
  conduct_by_bank: [
    {bank_name: 'RAK BANK Borrower', months_covered: 6, credit_turnover_aed: 7721168, average_balance_aed: 575781, inward_returns_count: 0, outward_returns_count: 3},
    {bank_name: 'RAKBANK Co Borrower', months_covered: 6, credit_turnover_aed: 11369811, average_balance_aed: 335548, inward_returns_count: 0, outward_returns_count: 1},
    {bank_name: 'EmiratesNBD, UAE', months_covered: 6, credit_turnover_aed: 750854, average_balance_aed: 494946, inward_returns_count: 0, outward_returns_count: 0},
    {bank_name: 'ADCB, UAE', months_covered: 6, credit_turnover_aed: 2911707, average_balance_aed: 505737, inward_returns_count: 0, outward_returns_count: 0},
    {bank_name: 'First Abu Dhabi Bank, UAE', months_covered: 6, credit_turnover_aed: 778707, average_balance_aed: 103730, inward_returns_count: 0, outward_returns_count: 0}],
  _account_performance: {source: 'sas', window: 6, company: 'AlTaqwaElectWareTrLLC', accounts: [
    {label: 'RAK BANK Borrower', company: 'AlTaqwaElectWareTrLLC'}, {label: 'RAKBANK Co Borrower', company: CO},
    {label: 'EmiratesNBD, UAE', company: 'AL TAMANI SWITCHGEAR ASSEMBLY LLC SOLE PROPRIETORSHIP'},
    {label: 'ADCB, UAE', company: 'AL NOOR ELECT WARE TR LLC'}, {label: 'First Abu Dhabi Bank, UAE', company: 'AL NOOR ELECT.WARE TR. L.L.C'}]}};
const lic2 = lic('MOA AL NOOR.pdf', 'borrower', 'AL NOOR ELECT. WARE TRADING (L.L.C)', [['SAYED MUHAMMED JOWUHCOLI NBISONB', 'India', 48]]);
load(intake, Object.assign({}, base, {'bank_statement#part0': sas6, 'trade_licence#part9': lic2}), '9007889');
const rows6 = [];
for(let r = 111; r <= 125; r++){ const a = cell('banking_conduct_6m!A' + r); if(a) rows6.push([a, cell('banking_conduct_6m!B' + r), cell('banking_conduct_6m!D' + r)]); }
const labels = rows6.map(x => x[0]);
const coH = labels.findIndex(l => /-Co-Borrower$/.test(l));
assert.ok(coH > 0 && /tamani/i.test(labels[coH]), JSON.stringify(labels));
assert.deepStrictEqual(labels.slice(1, coH), ['RAK BANK Borrower', 'ADCB, UAE', 'First Abu Dhabi Bank, UAE'], JSON.stringify(labels));
assert.deepStrictEqual(labels.slice(coH + 1), ['RAKBANK Co Borrower', 'EmiratesNBD, UAE'], JSON.stringify(labels));
// Heading rows: a name, no figures.
assert.strictEqual(rows6[0][2], null); assert.strictEqual(rows6[coH][2], null);
assert.strictEqual(rows6[1][2], 0);
console.log('ok 3 conduct blocks');

// 4 System Checks: cropped names go; a title-prefixed twin and a short real name stay.
load(intake, Object.assign({}, base, {'screening#part0': {_file: 'system checks.docx', _party: 'borrower', parties: [
  {name: 'Mohammed Yotunb Jowuhcolinbusonb', blacklist: 'N'},
  {name: 'ECO FIBRECORE INDUSTRY LLC', blacklist: 'N'},
  {name: 'Al Noor Elect. Ware Branch of Abu Dhabi', blacklist: 'N'},
  {name: 'ALS TRADING LLC', blacklist: 'N'}, {name: 'GULF ALLOYS TRADING LLC', blacklist: 'N'},
  {name: 'ith Jowuhcolinbusonb', raknet_reject: 'No record found'},
  {name: 'eglass Industry LLC', raknet_reject: 'No record found'},
  {name: 'Branch of Abu Dhab*', raknet_reject: 'No record found'}]}}), '9007889');
const names = []; for(let r = 12; r <= 26; r++){ const v = sysCell('B' + r); if(v) names.push(String(v)); }
assert.ok(!names.some(n => /^(ith|eglass|branch of abu)/i.test(n)), JSON.stringify(names));
// A real party inside another's name, not cropped, stays.
assert.ok(names.includes('ALS TRADING LLC'), JSON.stringify(names));
const eco = names.findIndex(n => /eco fibrecore/i.test(n));
assert.strictEqual(sysCell('J' + (12 + eco)), 'YES');
console.log('ok uat_cob_noor_19nov');
