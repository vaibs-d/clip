// 13 Nov: the classify step shows one or two labels - the files and whether they
// are all placed, then the one thing that needs action - instead of a status pill,
// upload chip, filter buttons, type chips and a missing-document box.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');

for (const gone of ['Attention - ${unplaced} unclassified', "'Done - approved'", 'data-cls="review"',
                    'data-cls="unassigned"', 'document types present - show', 'required document${missing.length === 1 ? \'\' : \'s\'} missing from this pack'])
  assert.ok(!html.includes(gone), 'still on the page: ' + gone);

// Pull the label block out and run it on small packs.
const src = html.slice(html.indexOf('    const busy = flow.aiBusy || pending > 0;'),
                       html.indexOf("    cts.classList.toggle('on', total > 0);"));
const tail = "`<span class=\"cnt${!busy && !act && total && assigned === total ? ' okc' : ''}\">${main}</span>` + act";
const labels = (o) => {
  const f = new Function('flow', 'files', 'total', 'pending', 'scoped', 'assigned', 'unplaced', 'needsReview', 'checkList',
                         'missing', 'gateLabel', 'escapeHtml', 'skipped', src + '; return ' + tail + ';');
  const files = o.files;
  return f(o.flow || {}, files, files.length, 0, {on: false}, files.filter(x => x.key).length,
           files.filter(x => !x.key && !x.skipped).length, o.check || 0, [], o.missing || [], k => ({fs: 'Audited Financial Statements'}[k] || k),
           s => String(s), files.filter(x => !x.key && x.skipped).length).replace(/<[^>]+>/g, '|').split('|').filter(Boolean);
};
const ok = {key: 'aecb', fileId: 'f1'}, none = {key: '', fileId: 'f2'}, local = {key: 'aecb'};
assert.deepStrictEqual(labels({files: [ok, ok]}), ['2 files · all classified']);
// A skipped file is said beside the classified ones (UAT 16 Nov: skipped files are decided).
assert.deepStrictEqual(labels({files: [ok, ok, {key: '', skipped: true, fileId: 'f3'}]}), ['3 files · 2 classified, 1 skipped']);
assert.deepStrictEqual(labels({files: [ok, none, none]}), ['3 files · 1 classified', '2 unclassified']);
assert.deepStrictEqual(labels({files: [ok], missing: ['fs']}), ['1 file · all classified', 'Missing: Audited Financial Statements']);
assert.deepStrictEqual(labels({files: [ok], missing: ['fs', 'cbrb']}), ['1 file · all classified', 'Missing: 2 documents']);
assert.deepStrictEqual(labels({files: [ok, local]}), ['1 of 2 uploaded']);
assert.deepStrictEqual(labels({files: [ok], check: 1}), ['1 file · all classified', '1 to check']);
console.log('ok uat_cls_labels_13nov');
