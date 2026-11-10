// Banking conduct tables when the pack carries the bank's SAS (UAT 27 Oct, theme 5:
// Pradeep 14, Nuwan 3c/3k/3l, Lalitha 10/11, Mustufa 5/6). Runs the real
// _conductGrouped and the facility_snapshot!D29 resolver out of web/index.html on
// synthetic rows:  node tests/conduct_sas.test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function grab(name){
  const re = new RegExp('(?:^|\\n)((?:async )?function ' + name + '\\b[\\s\\S]*?\\n\\})', 'm');
  const m = script.match(re); if(!m) throw new Error('no ' + name); return m[1];
}
function grabLine(re){ const m = script.match(re); if(!m) throw new Error('no ' + re); return m[0]; }
const names = ['_conductGrouped', '_isSasRow', '_sasLabel', '_bankTag', '_rowRole', '_jointLabel',
               '_nickEntity', '_nameKey', '_eqVal', '_filledScore', '_dig', '_fileDateKey'];
const api = new Function('flow', 'caseName', '_entityOrder', '_rosterNames', '_coNameNear',
  grabLine(/const BANK_ALIASES = \[[\s\S]*?\n\];/) + names.map(grab).join('\n') + '\nreturn {' + names.join(',') + '};')
  ({declaredName: '', intake: {}}, () => '', () => ['Borrower Co', 'Co-borrower Co'], () => [], () => false);
const row = (file, o, extra) => Object.assign({_file: file, _summ: false, _chunk: 'bank_statement#part1'}, o, extra || {});
const S12 = 'SAS 12M.xls', S6 = 'BANK STATEMENT ANALYSIS Format - 06M.xlsx', S6b = 'BANK STATEMENT ANALYSIS Format - 06M 2.xlsx';
const pack = [
  row('PERFIOS.xlsx', {bank_name: 'NBF, UAE', months_covered: 12, credit_turnover_aed: 900}),
  row('PERFIOS.xlsx', {bank_name: 'RAKBANK, UAE', months_covered: 12, credit_turnover_aed: 777, average_balance_aed: 70, inward_returns_count: 1}),
  row(S12, {bank_name: 'RAK AED', months_covered: 12, credit_turnover_aed: 500, average_balance_aed: 50, inward_returns_count: 0}),
  row(S12, {bank_name: 'RAK USD', months_covered: 12, credit_turnover_aed: 400, average_balance_aed: 40}),
  row('DIB STATEMENT.pdf', {bank_name: 'Dubai Islamic Bank', months_covered: 6, credit_turnover_aed: 300}),
  row(S6b, {bank_name: 'DU_ENBD_CAD_6803', months_covered: 6, credit_turnover_aed: 3, average_balance_aed: 1}, {_summ: true, _chunk: 'bank_statement#part2'}),
  row(S6, {bank_name: 'DU_RAK_AED_7001', months_covered: 6, credit_turnover_aed: 20, average_balance_aed: 2}, {_summ: true, _chunk: 'bank_statement#part9'}),
  row(S6, {bank_name: 'DM_RAK_AED_0001', months_covered: 6, credit_turnover_aed: 10, average_balance_aed: 1}, {_summ: true, _chunk: 'bank_statement#part9'}),
  row(S6, {bank_name: 'ADCB AED', months_covered: 6, credit_turnover_aed: 5, average_balance_aed: 1}, {_summ: true, _chunk: 'bank_statement#part9'}),
  row(S6, {bank_name: 'ADCB USD', months_covered: 6, credit_turnover_aed: 4, average_balance_aed: 1}, {_summ: true, _chunk: 'bank_statement#part9'}),
  // the per-account sheet repeats an account with a different turnover: the Summary's stands
  row(S6, {bank_name: 'ADCB USD', months_covered: 6, credit_turnover_aed: 99, average_balance_aed: 1}, {_chunk: 'bank_statement#part10'}),
];
const t12 = api._conductGrouped(pack, {}, 12);
assert.deepStrictEqual(t12.map(r => r.bank_name), ['RAK AED', 'RAK USD']);           // no Perfios NBF, AED/USD apart
assert.strictEqual(t12[0].credit_turnover_aed, 500);                                // the SAS's CTO, not Perfios'
assert.strictEqual(t12[0].inward_returns_count, 0);
const t6 = api._conductGrouped(pack, {}, 6);
assert.deepStrictEqual(t6.map(r => r.bank_name),
  ['DU_RAK_AED_7001', 'DM_RAK_AED_0001', 'ADCB AED', 'ADCB USD', 'DU_ENBD_CAD_6803']); // workbook order, continuation last
assert.strictEqual(t6[3].credit_turnover_aed, 4);
// Lalitha: party-labelled accounts sit under their party, label less the party word.
const lal = [row(S12, {bank_name: 'Borrower RAKBANK, AED', months_covered: 12, credit_turnover_aed: 1, average_balance_aed: 1}),
             row(S12, {bank_name: 'Borrower RAKBANK, USD', months_covered: 12, credit_turnover_aed: 1, average_balance_aed: 1}),
             row(S12, {bank_name: 'Coborrower RAKBANK, AED', months_covered: 12, credit_turnover_aed: 1, average_balance_aed: 1}),
             row('Borrower 001 AED.xlsx', {bank_name: 'RAKBANK', months_covered: 6, credit_turnover_aed: 9})];
assert.deepStrictEqual(api._conductGrouped(lal, {}, 12).map(r => r.bank_name),
  ['Borrower Co -Borrower', 'RAKBANK, AED', 'RAKBANK, USD', 'Co-borrower Co-Co-Borrower', 'RAKBANK, AED']);
assert.deepStrictEqual(api._conductGrouped(lal, {}, 6), []);                         // no 6M SAS: no raw-statement row
// ...and the 6M rows composed from the M-O-M sheet seat only when no 6M SAS was read.
lal.push(row(S12, {bank_name: 'Borrower RAKBANK, AED', months_covered: 6, credit_turnover_aed: 2, average_balance_aed: 1, _mom_basis: 'x'}));
assert.deepStrictEqual(api._conductGrouped(lal, {}, 6).map(r => r.bank_name), ['Borrower Co -Borrower', 'RAKBANK, AED']);
assert.deepStrictEqual(api._conductGrouped(pack.concat([row(S12, {bank_name: 'RAK AED', months_covered: 6, credit_turnover_aed: 1, average_balance_aed: 1, _mom_basis: 'x'})]), {}, 6).length, 5);
// No SAS in the pack: grouping by bank as before.
assert.strictEqual(api._conductGrouped(pack.filter(r => !api._isSasRow(r)), {}, 12).length, 2);

// D29 is covered in group_exposure.test.js: it is now the 6-month table's own total.
console.log('ok conduct_sas: SAS-only conduct tables and D29');
