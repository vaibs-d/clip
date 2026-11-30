// Account Performance Summary to the revised instructions (30 Oct): Perfios in
// Section A, SAS in Section B, never mixed; Perfios net through its explicit
// related-party and inter-account rows; the SAS as its sheets print it. Runs the real
// _dsPerfHtml out of web/index.html on synthetic `_account_performance` parts:
//   node tests/account_perf.test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function grab(name){
  const re = new RegExp('(?:^|\\n)((?:async )?function ' + name + '\\b[\\s\\S]*?\\n\\})', 'm');
  const m = script.match(re); if(!m) throw new Error('no ' + name); return m[1];
}
function grabLine(re){ const m = script.match(re); if(!m) throw new Error('no ' + re); return m[0]; }
const names = ['_apAed', '_apShort', '_apMon', '_apIdx', '_apKey', '_apAcct', '_apSum', '_apBars', '_apConduct',
  '_apSources', '_apPerfiosAccounts', '_apSectionA', '_apSasMerge', '_apLast6', '_apSectionB', '_dsPerfHtml',
  '_dsVal', '_dsDoc', 'escapeHtml'];
const build = new Function('state', 'caseName', 'rakStampText',
  grabLine(/const MONTHS_TITLE = \[[^\]]*\];/) + grabLine(/const _DS_CSS = `[\s\S]*?`;/)
  + names.map(grab).join('\n') + '\nreturn {' + names.join(',') + '};');
const text = h => h.replace(/<style[\s\S]*?<\/style>/, '').replace(/<[^>]+>/g, ' ').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ');
const run = raw => {
  const api = build({rawExtractions: raw, cif: '9626856'}, () => 'Brightway LLC', () => 'stamp');
  return text(api._dsPerfHtml({bank_statement: {}}));
};
const mo = (month, o) => Object.assign({month}, o);
const perfios = {source: 'perfios', accounts: [
  {bank: 'Arab Bank, UAE', account_no: 'AE070331234567890123456', currency: 'AED', interaccount_sheet: true,
   months: ['2025-09', '2025-10', '2025-11', '2025-12', '2026-01', '2026-02', '2026-03', '2026-04', '2026-05', '2026-06', '2026-07', '2026-08']
     .map((m, i) => mo(m, {gross: 1000, related_100: i === 11 ? 100 : 0, related_lt100: 50, interaccount: i >= 6 ? 10 : 0,
       avg_balance: 200, inward_count: i === 11 ? 1 : 0, inward_amount: i === 11 ? 52500 : 0, net_business_credits: 990}))},
  // the same account again from a second, shorter Perfios report: counted once
  {bank: 'Arab Bank, UAE', account_no: '0510331234567890123456', months: [mo('2026-08', {gross: 999999})]}]};
const sas6 = {source: 'sas', window: 6, company: 'Brightway', policy_breach: 'No', outward_return_ratio: 0,
  total_turnover: 9000, total_avg_balance: 600, total_inward_returns: 0, total_outward_returns_amount: 0,
  accounts: [{label: 'RAK AED CMG', account_no: '0299626856001', turnover: 3000, avg_balance: 100},
             {label: 'ARAB AED CMG', account_no: 'AE070331234567890123456', turnover: 6000, avg_balance: 500}],
  mom: [mo('2025-03', {by_account: {'ARAB AED CMG': {turnover: 7}}, total_turnover: 7}),   // a mis-dated template row
    ...['2026-03', '2026-04', '2026-05', '2026-06', '2026-07', '2026-08'].map(m =>
      mo(m, {by_account: {'RAK AED CMG': {turnover: 500, avg_balance: 100}, 'ARAB AED CMG': {turnover: 1000, avg_balance: 500}},
             total_turnover: 1500, total_avg_balance: 600}))]};
const part = (file, ap, extra) => Object.assign({_file: file, _fileId: 'f_' + file, _account_performance: ap}, extra || {});

// Both sources: Perfios net = gross less the three rows; SAS figures as printed.
let t = run({'bank_statement#part0': part('PFLG.xlsx', perfios), 'bank_statement#part3': part('BANK STATEMENT ANALYSIS Format - 06M.xlsx', sas6)});
assert.ok(t.indexOf('SECTION A – PERFIOS ANALYSIS') < t.indexOf('SECTION B – SAS ANALYSIS'));
assert.ok(/Gross credit turnover AED 12,000.00 AED 6,000.00 1 mapped account/.test(t), 'gross, one account despite two reports');
assert.ok(/Less: inter-account credits AED 60.00 AED 60.00/.test(t));
// 12,000 - 100 - 600 - 60, and 6,000 - 100 - 300 - 60
assert.ok(/Net business credit turnover AED 11,240.00 AED 5,540.00/.test(t), 'net via the Less rows');
assert.ok(/Inward cheque returns 1 \(AED 52,500.00\)/.test(t));
assert.ok(/Direct Debit returns Not available Not available/.test(t));
assert.ok(/Sources available Perfios: Yes \| SAS: 6M /.test(t));
// Only a 6M SAS: 12M not available; B3 the six latest months with a total row.
assert.ok(/Net credit turnover \(after manual exclusions\) Not available AED 9,000.00 Only the 6M SAS is provided/.test(t));
assert.ok(/Total – All Banks AED 1,500.00 AED 1,500.00/.test(t));
assert.ok(t.indexOf('Mar-2025') < 0, 'the mis-dated template row stays out of the six months');
assert.ok(/Average Balance – All Banks \(AED\)/.test(t));
assert.strictEqual(t.match(/ACCOUNT PERFORMANCE SUMMARY/g).length, 2);   // <title> and the heading only
assert.strictEqual(t.match(/Classification:/g).length, 1);

// Missing sources: the fixed lines; a Perfios file read before the reader existed is named, not "not provided".
t = run({'bank_statement#part0': part('PFLG.xlsx', perfios)});
assert.ok(/SAS not provided - Perfios analysis only\./.test(t));
t = run({'bank_statement#part0': part('BANK STATEMENT ANALYSIS Format - 06M.xlsx', sas6)});
assert.ok(/Perfios report not provided - SAS analysis only\./.test(t));
t = run({'bank_statement#part0': part('BANK STATEMENT ANALYSIS Format - 06M.xlsx', sas6),
         'bank_statement#part1': {_file: 'Perfios Statement Output(1)(X.xlsx).xlsx', _pages: 'sheet Index Page, User Input, Analysis'}});
assert.ok(/Perfios report provided \(Perfios Statement Output\(1\)\(X\.xlsx\)\.xlsx\) but its figures have not been read yet/.test(t));

// Only a 12M SAS: 6M from its latest six M-O-M months, per account.
const sas12 = Object.assign({}, sas6, {window: 12, total_turnover: 20000, total_avg_balance: 550});
t = run({'bank_statement#part0': part('SAS 12M BASEs.xls', sas12)});
assert.ok(/Net credit turnover \(after manual exclusions\) AED 20,000.00 AED 9,000.00 6M from latest six months of the 12M SAS M-O-M sheet \(Mar-2026 to Aug-2026\)/.test(t));
assert.ok(/RAK AED CMG 0299626856001 AED 3,000.00 AED 3,000.00 AED 100.00 AED 100.00/.test(t));

// Inter-account credits Perfios does not itemise: not available, and the note says so.
const noInter = {source: 'perfios', accounts: [Object.assign({}, perfios.accounts[0], {interaccount_sheet: false})]};
t = run({'bank_statement#part0': part('PFLG.xlsx', noInter)});
assert.ok(/Less: inter-account credits Not available Not available/.test(t));
assert.ok(/could not be fully normalized/.test(t));
console.log('ok account_perf: Perfios / SAS sections, Less rows, windows, missing sources');
