// Bank, 23 Nov: the Classify step shows a confidence level for each file's classification
// (High 90%+, Medium 75-89%, Low under 75%), and every file of a party whose name looks
// like another party's - borrower vs co-borrower, or two co-borrowers - is Low until the
// analyst confirms its party. Runs the real code out of web/index.html; made-up names.
//   node tests/uat_classify_conf_23nov.test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '').replace(/\r/g, '');
const grab = n => { const m = script.match(new RegExp('(?:^|\\n)(function ' + n + '\\b[\\s\\S]*?\\n\\})')); if(!m) throw new Error('no ' + n); return m[1]; };
const names = ['_tokNear', '_nameTokens', '_nameKey', '_coNameNear', '_jaroWinkler', '_lookAlikeNames', '_borrowerLookAlikes',
  '_partyLookAlikeFlag', '_fileRow', '_clsLevel', '_clsLookAlikeParty', '_clsConf', '_flowNeedsCheck'];
const extra = (script.match(/\nconst _CORP_RE = [^\n]*/) || [''])[0]
  + (script.match(/\nconst BANK_ALIASES = \[[\s\S]*?\n\];/) || [''])[0];
function load(rows){
  const src = extra + '\n' + names.map(grab).join('\n') + '\nreturn {' + names.join(',') + '};';
  return new Function('flow', '_declaredRows', 'guessParty', src)(
    {files: [], aiRun: true, aiBusy: false}, () => rows, () => 'borrower');
}
const row = (id, k, name, cif) => ({id, k, name, cif: cif || '', key: name.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()});
let n = 0; const ok = (c, m) => { assert.ok(c, m); n++; };

// Levels from the type score alone, no look-alikes.
{
  const T = load([row('b', 'borrower', 'Desert Falcon Trading LLC'), row('c1', 'coborrower', 'Mohammed Saleh')]);
  ok(T._borrowerLookAlikes() === null, 'unrelated names: nothing flagged');
  const f = (conf, extra) => Object.assign({key: 'aecb', src: 'ai', conf, party: 'borrower', subject: 'Desert Falcon Trading LLC'}, extra);
  ok(T._clsConf(f(0.95)).lv === 'high' && T._clsConf(f(0.95)).pct === 95, '95% is High');
  ok(T._clsConf(f(0.80)).lv === 'medium', '80% is Medium');
  ok(T._clsConf(f(0.60)).lv === 'low', '60% is Low');
  ok(T._clsConf(f(0.9)).lv === 'high' && T._clsConf(f(0.899)).lv === 'high' && T._clsConf(f(0.744)).lv === 'low', 'boundaries go by the shown %');
  ok(T._clsConf(f(0.95, {src: 'human', conf: null})) === null, 'a type the analyst picked has no AI score');
  ok(T._clsConf(f(0.95, {skipped: true})) === null && T._clsConf(f(0.95, {key: ''})) === null, 'skipped / untyped: none');
}
// Borrower and co-borrower look alike: all their files Low, whatever the type score.
{
  const rows = [row('b', 'borrower', 'Al Noor Building Materials LLC', '1000001'),
                row('c1', 'coborrower', 'Al Noor Building Materials Trading FZE', '9625640'),
                row('c2', 'coborrower', 'Sara Khan', '1000003')];
  const T = load(rows);
  const lk = T._borrowerLookAlikes();
  ok(lk && lk.withB && lk.like.map(r => r.id).join() === 'c1', 'borrower and the similar co-borrower flagged, the person not');
  const fb = {key: 'trade_licence', src: 'ai', conf: 0.97, party: 'borrower', subject: 'Al Noor Building Materials LLC'};
  const fc = {key: 'trade_licence', src: 'ai', conf: 0.97, party: 'coborrower', subject: 'Al Noor Building Materials Trading FZE'};
  const fp = {key: 'passport', src: 'ai', conf: 0.97, party: 'coborrower', subject: 'Sara Khan'};
  const fn = {key: 'aecb', src: 'ai', conf: 0.97, party: 'coborrower', subject: ''};
  const cb = T._clsConf(fb, lk, rows), cc = T._clsConf(fc, lk, rows);
  ok(cb.lv === 'high' && cb.pct === 97, 'the borrower\'s own file keeps its type score');
  ok(cc.lv === 'low' && cc.alike, 'co-borrower file is Low');
  ok(/Al Noor Building Materials LLC \/ Al Noor Building Materials Trading FZE/.test(cc.why), 'reason names both parties');
  ok(T._clsConf(fp, lk, rows).lv === 'high', 'an unrelated co-borrower keeps its own level');
  ok(T._clsConf(fn, lk, rows).lv === 'high', 'no name read: judged on its type score alone (164 flagged all of Arrow)');
  ok(T._clsConf(Object.assign({}, fc, {partySetByHand: true}), lk, rows).lv === 'high', 'party confirmed by hand clears it');
  ok(T._clsConf(Object.assign({}, fb, {party: 'guarantor'}), lk, rows).lv === 'high', 'other roles are not affected');
  ok(T._clsConf(Object.assign({}, fc, {src: 'human', conf: null}), lk, rows).lv === 'low', 'typed by hand, party still from the AI: Low');
  ok(T._flowNeedsCheck(fc) && !T._flowNeedsCheck(fp) && !T._flowNeedsCheck(fb), 'look-alike files count in "to check"');
}
// Two co-borrowers that look alike each other, borrower distinct.
{
  const rows = [row('b', 'borrower', 'Desert Falcon Trading LLC'),
                row('c1', 'coborrower', 'Gulf Star Logistics LLC'), row('c2', 'coborrower', 'Gulf Star Logistics FZE')];
  const T = load(rows);
  const lk = T._borrowerLookAlikes();
  ok(lk && !lk.withB && lk.like.length === 2, 'co-borrowers alike each other are flagged');
  ok(T._clsConf({key: 'vat_returns', src: 'ai', conf: 0.96, party: 'coborrower', subject: 'Gulf Star Logistics FZE'}, lk, rows).lv === 'low', 'their files are Low');
  ok(T._clsConf({key: 'vat_returns', src: 'ai', conf: 0.96, party: 'borrower', subject: 'Desert Falcon Trading LLC'}, lk, rows).lv === 'high', 'the borrower is not dragged in');
}
// Related entities named like the borrower (bank, 23 Nov: Arrow case). Made-up names.
{
  const rows = [row('b', 'borrower', 'Falconer Aviation Services (FZE)', '1000001'),
                row('c1', 'coborrower', 'Skyline Spare Parts Trading LLC', '9625640'),
                row('r1', 'related', 'FALCONER AVIATION SERVICES PVT. LTD- India'),
                row('r2', 'related', 'Blue Harbour Foods LLC')];
  const T = load(rows);
  const lk = T._borrowerLookAlikes();
  ok(lk && lk.withB && lk.rel.map(r => r.id).join() === 'r1' && !lk.like.length, 'look-alike related entity flagged, others not');
  const f = (party, subject) => ({key: 'trade_licence', src: 'ai', conf: 0.96, party, subject});
  ok(T._clsConf(f('related', 'FALCONER AVIATION SERVICES PVT. LTD- India'), lk, rows).lv === 'low', 'related look-alike file is Low');
  ok(T._clsConf(f('borrower', 'Falconer Aviation Services (FZE)'), lk, rows).lv === 'high', 'the borrower\'s own file is not dragged in');
  ok(T._clsConf(f('coborrower', 'Skyline Spare Parts Trading LLC'), lk, rows).lv === 'high', 'distinct co-borrower keeps High');
  ok(T._clsConf(f('related', 'Blue Harbour Foods LLC'), lk, rows).lv === 'high', 'distinct related entity keeps High');
}
// Saved with the case: the commit sends the score, and a reopened case restores it.
ok(/conf: f\.src === 'ai' && typeof f\.conf === 'number' \? f\.conf : null,/.test(script), 'commit sends the score');
ok(/f\.conf = it\.src === 'human' \|\| typeof it\.conf !== 'number' \? null : it\.conf;/.test(script), 'reopened case keeps the score');
// Wiring on the screen.
ok(/\$\{confPill\(f, i\)\}/.test(script), 'each row shows the confidence pill');
ok(/tray\.innerHTML = tallyHtml \+ lookHtml/.test(script), 'tally of High / Medium / Low above the list');
ok(/onclick="flowConfirmParty\(\$\{i\}\)"/.test(script), 'a look-alike row can be confirmed');
ok(/\|\| \(!!f\.key && _flowNeedsCheck\(f\)\);/.test(script), 'Needs review filter uses the same rule');
ok(/\.fcf\.low\{background:#f4a7a0;/.test(html) && /\.fcf\.medium\{background:#ffd194;/.test(html), 'same red / orange as the LA confidence cells');
console.log('ok uat_classify_conf_23nov (' + n + ' checks)');
