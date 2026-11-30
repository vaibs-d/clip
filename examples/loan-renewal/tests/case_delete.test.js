// The delete button on the Applications list. Runs the real functions out of
// web/index.html against stubs:  node tests/case_delete.test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function grab(name){
  const m = script.match(new RegExp('(?:^|\\n)((?:async )?function ' + name + '\\b[\\s\\S]*?\\n\\})', 'm'));
  if(!m) throw new Error('no ' + name); return m[1].replace(/\r/g, '');
}
const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
function setup({confirm = true, output, approvals = [], rejectFails = false} = {}){
  const calls = [], toasts = [];
  let cache = [{caseId: 'LA-1', customer: 'Test Co', status: 'review'}, {caseId: 'LA-2', customer: 'Other', status: 'review'}];
  const env = {
    confirmAction: async o => { calls.push(['confirm', o.body, o.danger]); return confirm; },
    apiFetch: async (url, opts) => {
      calls.push([url, opts.body]);
      if(/reject$/.test(url) && rejectFails) throw new Error('down');
      return {json: async () => ({runId: 'r'})};
    },
    runResult: async () => ({output: output || {deleted: ['LA-1'], refused: []}}),
    pendingApprovals: async () => approvals, refreshBadge(){},
    loadCasesCache: () => cache, saveCasesCache: c => { cache = c; }, _redrawCaseList(){},
    stepToast: t => toasts.push(t), escapeHtml: esc, auth: {email: 'a@b'},
    localStorage: {removeItem(){}},
  };
  const del = new Function(...Object.keys(env), grab('deleteCase') + '\nreturn deleteCase;')(...Object.values(env));
  return {del, calls, toasts, cache: () => cache};
}
const mineA = {id: 'a1', action: {input: {caseId: 'LA-1'}}};
const otherCycle = {id: 'a2', action: {input: {caseId: 'LA-1-c2'}}};
(async () => {
  // Cancel touches nothing.
  let t = setup({confirm: false});
  await t.del('LA-1');
  assert.strictEqual(t.calls.length, 1);
  assert.strictEqual(t.cache().length, 2);

  // Deleted: the case goes first, then only its own approvals, and the row leaves the list.
  t = setup({approvals: [mineA, otherCycle]});
  await t.del('LA-1');
  assert.ok(t.calls[0][2] === true && /cannot be undone/.test(t.calls[0][1]) && /Test Co/.test(t.calls[0][1]));
  assert.ok(JSON.parse(t.calls[1][1]).type === 'cases.delete');
  assert.deepStrictEqual(JSON.parse(t.calls[1][1]).payload, {caseIds: ['LA-1'], by: 'a@b'});
  assert.deepStrictEqual(t.calls.slice(2).map(c => c[0]), ['/approvals/a1/reject']);
  assert.deepStrictEqual(t.cache().map(c => c.caseId), ['LA-2']);

  // Refused: its approvals stay, the row stays and the reason shows.
  t = setup({output: {deleted: [], refused: ['LA-1']}, approvals: [mineA]});
  await t.del('LA-1');
  assert.strictEqual(t.calls.filter(c => /reject/.test(c[0])).length, 0);
  assert.strictEqual(t.cache().length, 2);
  assert.ok(/approved case cannot be deleted/.test(t.toasts[0]));

  // Not confirmed by the server: not reported as deleted.
  t = setup({output: {}});
  await t.del('LA-1');
  assert.strictEqual(t.cache().length, 2);
  assert.ok(/Could not delete/.test(t.toasts[0]));

  // A failed reject is reported, not hidden.
  t = setup({approvals: [mineA], rejectFails: true});
  await t.del('LA-1');
  assert.ok(/could not be rejected/.test(t.toasts[0]));

  // The button: Applications list only, and never on an approved case.
  const rows = new Function('requiredKeysFor', 'escapeHtml', 'escAttr', 'escJsAttr', 'rel', 'STATUS_NEXT', 'STATUS_BADGE', 'STATUS_LABEL',
    grab('caseRowsHtml') + '\nreturn caseRowsHtml;')(() => [], esc, esc, esc, () => '', {}, {}, {});
  const c = s => [{caseId: 'LA-9', cif: '9', product: 'LA', customer: 'X', status: s}];
  assert.ok(/rowdel/.test(rows(c('review'), {canDelete: true})));
  assert.ok(!/rowdel/.test(rows(c('submitted'), {canDelete: true})));
  assert.ok(!/rowdel/.test(rows(c('review'))));
  console.log('case delete ok');
})().catch(e => { console.error(e); process.exit(1); });
