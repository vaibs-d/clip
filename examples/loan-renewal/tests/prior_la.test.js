// UAT theme 6 (26-27 Oct): which LA counts as last year's, and which of its
// covenants carry forward. Runs the real functions out of web/index.html:
//   node tests/prior_la.test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function grab(name){
  const re = new RegExp('(?:^|\\n)((?:async )?function ' + name + '\\b[\\s\\S]*?\\n\\})', 'm');
  const m = script.match(re); if(!m) throw new Error('no ' + name); return m[1];
}
function grabLine(re){ const m = script.match(re); if(!m) throw new Error('no ' + re); return m[0]; }
const code = [
  grabLine(/const MONTHS = .*/), grabLine(/const MONTHS_TITLE = .*/), grabLine(/const MONTH_NUM = .*/),
  grabLine(/const _LA_RENEWAL_GRACE_DAYS = .*/), 'let state = null;',
  ...['_dig', '_xf', '_laDay', '_cycleDay', '_laExpiresThisCycle', '_laPriorIsCurrent', '_pyCovenantRows', '_dropRestatedCovenants'].map(grab),
].join('\n');
const T = new Function(code + '\nreturn {setState(s){ state = s; }, _laDay, _cycleDay, _laExpiresThisCycle, _laPriorIsCurrent, _pyCovenantRows};')();

// Dates as LAs print them.
assert.strictEqual(T._laDay('30-Sep-26'), T._laDay('2026-09-30'));
assert.strictEqual(T._laDay('9/30/26'), T._laDay('30-Sep-26'));
assert.strictEqual(T._laDay('150 days'), null);

// Nuwan 3e: ER/SME/2026/735 expiring 30-Sep-26 against a 29-Sep-2026 structure
// sheet is last cycle's approval; a working LA proposing 31-Jul-27 against a
// 16-Jul-2026 sheet is this cycle's.
const raw = {'structure#part0': {structure_date: '29-Sep-2026'}};
T.setState({rawExtractions: raw});
assert.strictEqual(T._laPriorIsCurrent({structure: raw['structure#part0'],
  la_prior: {la_reference_no: 'ER/SME/2026/735', current_expiry_date: '30-Sep-26'}}), false);
const raw2 = {'structure#part0': {structure_date: '16-Jul-2026'}};
T.setState({rawExtractions: raw2});
assert.strictEqual(T._laPriorIsCurrent({structure: raw2['structure#part0'],
  la_prior: {la_reference_no: 'PM/JULY/2026/0916', current_expiry_date: '31-Jul-27'}}), true);
assert.strictEqual(T._laPriorIsCurrent({structure: raw2['structure#part0'],
  la_prior: {la_reference_no: 'ER/SME/2025/523', current_expiry_date: '30-Jul-26'}}), false);

// Pradeep 19: placeholders out, the Final structure sheet over drafts and the LA sheet.
const rows = [
  {covenant: 'NA', _pages: 'sheet AU Checklist, LAF, ROA'},
  {covenant: 'To route minimum ______ of annual credit turnover', _pages: 'sheet Structure and security rows 1-256'},
  {covenant: '30% cash margin', _pages: 'sheet Assessement Note'},
  {covenant: 'Total outstanding not to exceed AED 2.5 Mio', _pages: 'sheet Structure and security (2)'},
  {covenant: 'To route minimum 40% of the annual credit turnover', _pages: 'sheet Structure and security Final, Credit Tracker'},
  {covenant: 'Total outstanding not to exceed AED 2 Mio', _pages: 'sheet Structure and security Final, Credit Tracker'},
];
assert.deepStrictEqual(T._pyCovenantRows(rows).map(r => r.covenant),
  ['To route minimum 40% of the annual credit turnover', 'Total outstanding not to exceed AED 2 Mio']);
// The heading, where the extractor returned it, keeps only the PROPOSED LIMIT lists.
assert.deepStrictEqual(T._pyCovenantRows([
  {covenant: 'a', section: 'Special Covenants / Conditions [Internal] - EXISTING LIMIT'},
  {covenant: 'b', section: 'Special Covenants / Conditions [Internal] - PROPOSED LIMIT'},
  {covenant: 'c', section: 'Special Covenants / Conditions [External] - PROPOSED LIMIT'},
  {covenant: 'd', section: 'General Conditions'}]).map(r => r.covenant), ['b', 'c']);
// A PDF prior LA (no sheet names) keeps every real row.
assert.strictEqual(T._pyCovenantRows([{covenant: 'x', _pages: 'p3-4'}, {covenant: 'y', _pages: 'p5-5'}]).length, 2);
console.log('ok prior_la: current-cycle detection and existing covenants');
