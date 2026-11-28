// UAT 16-18 Nov: an SAS Excel file "is not getting uploaded". The file was stored, but
// the server could not read it (a protected workbook) and the Classify step dropped the
// reason, so the row sat untyped with nothing to say why. The reason now stays on the
// row and in the tray. Runs the real code out of web/index.html; made-up names.
//   node tests/uat_sas_unread_28nov.test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '').replace(/\r/g, '');
const grab = n => { const m = script.match(new RegExp('(?:^|\\n)(function ' + n + '\\b[\\s\\S]*?\\n\\})')); if(!m) throw new Error('no ' + n); return m[1]; };
const T = new Function('AI_TO_LA', 'laDocKeys', 'FLOW_PARTIES', grab('_applyClsVerdict') + '\nreturn {_applyClsVerdict};')(
  {}, () => ['bank_statement', 'aecb'], [{k: 'borrower'}]);
let n = 0; const ok = (c, m) => { assert.ok(c, m); n++; };

const note = 'SAS 12M.xlsx is a protected Excel / Word file (a password to open it, or a sensitivity label that encrypts it). CLIP cannot open it, so NOTHING in it was read.';
{
  const f = {name: 'SAS 12M.xlsx'};
  T._applyClsVerdict(f, {docType: '', confidence: 0, note});
  ok(f.readWhy === note, 'an unreadable file keeps the reason the server gave');
  ok(!f.key, 'and stays untyped');
}
{
  const f = {name: 'Statement.pdf'};
  T._applyClsVerdict(f, {docType: 'bank_statement', confidence: 0.95, note: 'password-protected PDF - its pages could NOT be read; typed from the filename alone'});
  ok(f.key === 'bank_statement' && !f.readWhy, 'a typed file carries no unread reason');
}
{
  const f = {name: 'x.pdf', readWhy: 'old'};
  T._applyClsVerdict(f, {docType: '', confidence: 0.3});
  ok(f.readWhy === undefined, 'a later read with no reason clears the old one');
}
// The row badge and the tray both name it.
ok(script.includes('if(f.readWhy && !f.key && !f.skipped) return `<span class="fsrc review" title="${escAttr(f.readWhy)}">could not be read</span>`'), 'row badge says could not be read');
ok(/uploaded but CLIP could not read/.test(script), 'tray lists the files that could not be read');
ok(script.includes('readWhy: f.readWhy || undefined,\n        covers: (f.covers'), 'the reason survives a reload');
console.log('uat_sas_unread_28nov: ' + n + ' checks passed');
