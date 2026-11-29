// UAT themes 8-9, 27 Oct 2026 - the browser side:
//  - checklist / parties table counted only the type a file was picked under, so a
//    file the server also attached elsewhere read as "to be uploaded" (Nuwan, 9581067);
//  - a multi-party file (three net worths in one PDF, one system-checks Word file)
//    counted for one party only (Nuwan);
//  - a CT payment named for CT went to VAT on the filename guess (Lalitha);
//  - VAT summary Sales summed every copy of a quarter (theme 9 item 22);
//  - Structure & Security summary repeated the structure per version / part (item 23).
// Runs the real functions out of web/index.html:  node tests/uat_theme89.test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
// Brace-matched, so one-line functions and multi-line constants both come out
// whole. Regex quantifiers ({2}, {6,}) and template ${...} are balanced, which is
// all this needs.
function cut(start){
  let i = script.indexOf('{', start), d = 0;
  for(; i < script.length; i++){
    const c = script[i];
    if(c === '{' || c === '[') d++;
    else if(c === '}' || c === ']'){ d--; if(!d) break; }
  }
  return script.slice(start, i + 1);
}
function grab(name){
  const m = new RegExp('(^|\\n)(async )?function ' + name + '\\b').exec(script);
  if(!m) throw new Error('no ' + name);
  return cut(m.index + m[1].length);
}
function grabConst(name){
  const m = new RegExp('(^|\\n)const ' + name + ' = ').exec(script);
  if(!m) throw new Error('no const ' + name);
  const at = m.index + m[1].length, rest = script.slice(at);
  // A one-line constant (a regex, a string) ends at its line.
  const first = rest.split('\n')[0];
  if(!/[[{]\s*\r?$/.test(first) && /;\s*\r?$/.test(first)) return first;
  const open = Math.min(...['{', '['].map(c => { const j = rest.indexOf(c); return j < 0 ? 1e9 : j; }));
  let i = at + open, d = 0;
  for(; i < script.length; i++){
    const c = script[i];
    if(c === '{' || c === '[') d++;
    else if(c === '}' || c === ']'){ d--; if(!d) break; }
  }
  return script.slice(at, i + 1) + ';';
}
const code = [
  grabConst('LA_TO_PIPELINE'), grabConst('CUSTOM_DOC_PREFIX'), grabConst('CMR_NAME_RE'),
  grabConst('BANK_PRINT_NAME_RE'), grabConst('LA_NAME_RULES'), grabConst('BANK_ALIASES'),
  grabConst('_CORP_RE'), grabConst('BORROWER_ONLY_DOCS'), grabConst('LA_TABLE_MAP'), grabConst('MONTHS'), grabConst('MONTH_RE_SRC'), grabConst('MONTH_YEAR_RE'),
  ...['pipeDocType', 'isCustomDocKey', 'commitDocTypes', '_innerDocName', '_docCategory',
      'laClassifyByName', '_laClassifyBare', '_nameKey', '_nameTokens', '_tokNear', '_dig',
      '_rowEmpty', '_coalesceRow', '_dedupeRows', '_periodKey', '_exDoc', '_tabRowsRaw',
      '_noRecordRow', '_monthIdx', '_monthEnd', '_fileDateKey', '_dsVatQuarters', '_dsLatestDoc', '_fileRow', '_isBorrowerBranch',
      '_vatRange', '_vatDated', '_vatWordedRange', '_vatSameRange', '_vatPaidFrom', '_vatMonthsToQuarters'].map(grab), grabConst('_VAT_MON'),
].join('\n');
const env = {state: {rawExtractions: {}}, flow: {files: [], intake: {}}};
const api = new Function('env', 'with(env){' + code + '\nreturn {commitDocTypes, laClassifyByName, '
  + '_dsVatQuarters, _dsLatestDoc, _dedupeRows, _fileRow, _nameKey};}')
  .call(null, new Proxy(env, {has: () => true,
    get: (t, k) => k in t ? t[k] : (k === Symbol.unscopables ? undefined : globalThis[k])}));
// laDocKeys / caseName / EX_SAME_PAPER are looked up at call time through env.
env.laDocKeys = () => ['structure', 'vat_returns', 'corporate_tax', 'corporate_tax_coborrower', 'networth', 'turnover_report'];
env.caseName = () => 'Alpha Trading LLC';
env.EX_SAME_PAPER = {};
env._laPriorIsCurrent = () => false;
env._cycleYear = () => 2026;

// Every slot the server attaches a file under counts as present.
const t = api.commitDocTypes;
assert.deepStrictEqual(t('rating', 'MRA Alpha 2025.pdf'), ['rating', 'spread']);
assert.ok(t('screening', 'CBRB Checks(2026_10_12_10_11_12)(TWC-0123 SS.docx)').includes('cbrb'));
assert.ok(t('structure', 'Structure Sheet v3.xlsx').includes('term_sheet'));
assert.ok(t('bank_exposure', 'OS REPORT LC.pdf').includes('turnover_report'));
assert.ok(!t('corporate_tax', 'FTA CT Payment.pdf').includes('vat_returns'));
assert.ok(t('financials', 'FTA VAT 201 Q2.pdf').includes('vat_returns'));
assert.deepStrictEqual(t('custom__board_minutes', 'x.pdf'), ['custom__board_minutes']);

// A corporate-tax paper named so is not VAT on the filename guess.
assert.strictEqual(api.laClassifyByName('CT Payment Receipt FTA.pdf'), 'corporate_tax');
assert.strictEqual(api.laClassifyByName('Corporate Tax payment.pdf'), 'corporate_tax');
assert.strictEqual(api.laClassifyByName('VAT 201 Q3 2025.pdf'), 'vat_returns');
assert.strictEqual(api.laClassifyByName('FTA VAT and CT.pdf'), 'vat_returns');

// VAT summary: one row per quarter, oldest first, the borrower's own returns.
const ex = {vat_returns: {quarters: [
  {period: '01/07/2025 - 30/09/2025', sales_aed: 300, payable_tax_aed: 15},
  {period: '01/01/2025 - 31/03/2025', sales_aed: 100, payable_tax_aed: 5},
  {period: 'Jul 2025 to Sep 2025', payable_tax_aed: 15, paid_on: '28-Oct-2025'},   // payment receipt
  {period: '01/04/2025 - 30/06/2025', sales_aed: 200, payable_tax_aed: 10},
  {period: '01/04/2025 - 30/06/2025', sales_aed: 999, _party: 'related'},             // sister company
]}};
const qs = api._dsVatQuarters(ex);
assert.deepStrictEqual(qs.map(q => q.sales_aed), [100, 200, 300]);
assert.strictEqual(qs[2].paid_on, '28-Oct-2025');

// Structure summary: the latest version only, read once.
env.state.rawExtractions = {
  'structure#part0': {_file: 'Structure Sheet(2026_09_01_10_00_00)(SS.xlsx).xlsx',
    facilities: [{name: 'Overdraft', proposed_limit_aed: 1}], general_conditions: ['Old']},
  'structure#part1': {_file: 'Structure Sheet(2026_10_05_10_00_00)(SS.xlsx).xlsx',
    facilities: [{name: 'Overdraft', proposed_limit_aed: 2}, {name: 'LC', proposed_limit_aed: 3}],
    general_conditions: ['New']},
  'structure#part2': {_file: 'Structure Sheet(2026_10_05_10_00_00)(SS.xlsx).xlsx',
    facilities: [{name: 'Overdraft', proposed_limit_aed: 2}, {name: 'LC', proposed_limit_aed: 3}]},
};
const st = api._dsLatestDoc('structure');
assert.deepStrictEqual(st.general_conditions, ['New']);
assert.deepStrictEqual(api._dedupeRows(st.facilities, {path: 'name'}).map(f => [f.name, f.proposed_limit_aed]),
  [['Overdraft', 2], ['LC', 3]]);

// A file covering several declared parties finds each of their rows by name.
const rows = ['Ali Hassan', 'Sara Khan', 'Omar Said'].map(n => ({k: 'guarantor', name: n, key: api._nameKey(n)}));
for(const n of ['ALI HASSAN', 'Sara Khan', 'Omar Said'])
  assert.strictEqual(api._fileRow({subject: n}, rows).name.toLowerCase(), n.toLowerCase());
console.log('ok uat_theme89: coverage types, CT vs VAT, VAT quarters, latest structure, covered parties');
