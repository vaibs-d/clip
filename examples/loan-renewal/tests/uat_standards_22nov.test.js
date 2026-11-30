// RAKBANK web coding standards (22 Nov): the new rakbank logo in the sidebar and
// on sign-in, an accessible name for every form control, and no account ids in
// console logs. Runs the real code out of web/index.html against stubs:
//   node tests/uat_standards_22nov.test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function grab(name){
  const re = new RegExp('(?:^|\\n)((?:async )?function ' + name + '\\b[\\s\\S]*?\\n\\})', 'm');
  const m = script.match(re); if(!m) throw new Error('no ' + name); return m[1];
}
let n = 0; const ok = (c, m) => { assert.ok(c, m); n++; };

// Logo: on-dark variant in the dark sidebar, standard variant on the white sign-in card.
const side = html.match(/<aside>[\s\S]*?<div class="brand">([\s\S]*?)<\/div>\s*<button class="navitem"/);
ok(side && /<img class="rklogo" src="data:image\/png;base64,[A-Za-z0-9+/=]{1000,}" alt="RAKBANK"/.test(side[1]), 'sidebar shows the rakbank logo');
ok(!/class="mark"/.test(side[1]), 'old building icon is gone from the sidebar');
ok(/<img class="glogo" src="data:image\/png;base64,[A-Za-z0-9+/=]{1000,}" alt="RAKBANK"[^>]*>\s*<h1>CLIP<\/h1>/.test(html), 'sign-in card shows the rakbank logo');
ok(!/<div class="gmark">C<\/div>/.test(html), 'old "C" mark is gone from sign-in');

// Sign-in fields carry their own labels.
ok(/<input id="lemail" aria-label="Work email"/.test(html), 'email labelled');
ok(/<input id="lpass" type="password" aria-label="Password"/.test(html), 'password labelled');

// _a11yName against stub elements.
const _a11yName = new Function('document', 'CSS', grab('_a11yName') + '\nreturn _a11yName;')(
  {querySelector: () => null}, {escape: s => s});
const el = o => Object.assign({id: '', placeholder: '', title: '', previousElementSibling: null,
  closest: () => null}, o);
ok(_a11yName(el({previousElementSibling: {tagName: 'LABEL', textContent: ' Customer  Name '}})) === 'Customer Name',
  'sibling <label> names the control');
ok(_a11yName(el({placeholder: 'Filter sections or fields...'})) === 'Filter sections or fields...', 'placeholder fallback');
ok(_a11yName(el({placeholder: '-'})) === null, 'a dash placeholder is not a name');
ok(_a11yName(el({closest: s => s === 'label' ? {} : null, placeholder: 'x'})) === null, 'inside a <label>: leave it');
const laTd = {title: 'K4 - Designation (Relationship Manager) - from you', dataset: {cid: 'K4'}, closest: () => null};
ok(_a11yName(el({closest: s => s === 'td,th' ? laTd : null})) === 'Designation (Relationship Manager), K4',
  'LA sheet cell named by field and address');
const head = {rows: [{cells: [{textContent: '#'}, {textContent: 'Credits'}]}]};
const cfTd = {title: '', dataset: {}, cellIndex: 1, closest: s => s === 'table' ? {tHead: head} : null};
ok(_a11yName(el({closest: s => s === 'td,th' ? cfTd : null})) === 'Credits', 'table column header names a grid input');

// Section 18: the API retry warning must not print case ids / CIFs.
ok(/console\.warn\('retrying ' \+ String\(path\)\.replace\(\/\\d\{4,\}\/g, '#'\)/.test(script), 'retry log redacts ids');

console.log('ok uat_standards_22nov (' + n + ' checks)');
// Live check on 157 found the Classify step's 90 per-file type dropdowns unnamed
// (no label, placeholder or title nearby): they now name themselves after the file.
assert.ok(/<select aria-label="\$\{escAttr\('Document type: ' \+ f\.name\)\}" onchange="flowSetType/.test(script), 'classify type dropdown named');
assert.ok(/<select aria-label="\$\{escAttr\('Document type: ' \+ e\.name\)\}" onchange="bulkSet/.test(script), 'bulk type dropdown named');
console.log('ok uat_standards_22nov dropdowns');
// 22 Nov: no prototype banner, and Testing status is off the menu (route kept for UAT admins).
assert.ok(!/PROTOTYPE ONLY/.test(html) && !/<div class="protonote">/.test(html), 'prototype warning removed');
assert.ok(/<button class="navitem" id="nav-testing" hidden/.test(html) && !/\$\('nav-testing'\);\s*if\(nb\) nb\.hidden = false/.test(script), 'Testing status hidden from the menu');
console.log('ok uat_standards_22nov menu');
// 22 Nov polish: rakbank brand tokens, approval cards from the report header, and no
// "No cases yet" before the list has loaded.
{
  assert.ok(/--brand:#ff2e00; --brand-strong:#d42500;/.test(html), 'brand tokens');
  assert.ok(/button\.primary\{background:var\(--brand-strong\)/.test(html), 'primary button uses the brand');
  assert.ok(!/#111b30|#1b2740|#0f1728/.test(html), 'old navy sidebar colours gone');
  const g = n => script.match(new RegExp('(?:^|\\n)(function ' + n + '\\b[\\s\\S]*?\\n\\})'))[1];
  const T = new Function(g('_aprField') + g('_aprTitleCase') + g('_aprInitials') + '\nreturn {_aprField, _aprTitleCase, _aprInitials};')();
  const body = '| Customer Name | DESERT FALCON TRADING LLC |\n| CIF Number | 1000001 [source: demo.pdf @ p1 - CIF No] |\n| Proposed Limits | Not available |';
  assert.strictEqual(T._aprField(body, 'Customer Name'), 'DESERT FALCON TRADING LLC');
  assert.strictEqual(T._aprField(body, 'CIF Number'), '1000001', 'citation stripped');
  assert.strictEqual(T._aprField(body, 'Proposed Limits'), '', '"Not available" is no value');
  assert.strictEqual(T._aprTitleCase('DESERT FALCON TRADING LLC'), 'Desert Falcon Trading LLC');
  assert.strictEqual(T._aprInitials('Desert Falcon'), 'DF');
  assert.ok(/<button class="primary" onclick="aprAct\('\$\{x\.id\}','approve'\)">Approve<\/button>/.test(script), 'Approve is the primary action');
  assert.ok(/id="aprTotal"/.test(html) && (html.match(/id="aprCount"/g) || []).length === 1, 'page count does not reuse the sidebar badge id');
  assert.ok(/if\(cached\) _redrawCaseList\(\);/.test(script), 'cold cache shows loading, not "No cases yet"');
  assert.ok(!/Durable cases on RWAP|rya serve running|the RWAP runtime/.test(html), 'no RWAP wording on screen');
  console.log('ok uat_standards_22nov polish');
}
// Live 159: the badge said 178 (drafts) beside "122 waiting" (cases), and a card with no
// customer name title-cased its case id ("La-376490070").
{
  const g = n => script.match(new RegExp('(?:^|\\n)(function ' + n + '\\b[\\s\\S]*?\\n\\})'))[1];
  const caseOf = new Function(g('_aprCaseOf') + '\nreturn _aprCaseOf;')();
  const a = [{title: 'LA approval - LA renewal - CIF 1000001', body: '## LA-1000001 | X'},
             {title: 'LA approval - LA renewal - CIF 1000001', body: '## LA-1000001 | X'},
             {title: 'LA approval - LA renewal - CIF 9625640', body: ''}];
  assert.strictEqual(new Set(a.map(caseOf)).size, 2, 'badge counts cases');
  assert.ok(/const n = new Set\(\(await pendingApprovals\(\)\)\.map\(_aprCaseOf\)\)\.size;/.test(script), 'badge uses the case count');
  assert.ok(/escapeHtml\(who \? _aprTitleCase\(who\) : x\._case\)/.test(script), 'case id shown as-is when there is no name');
  console.log('ok uat_standards_22nov approvals count');
}
// 22 Nov: one case header - the tabs, the renewal steps and the next-action line share a
// single sticky card; the steps show on the Renewal tab only.
{
  const bar = html.match(/<div class="casetabsbar onrun" id="caseTabs"[^>]*>\s*<div class="casehd">([\s\S]*?)<div class="tabpanel on" id="tab-run">/);
  assert.ok(bar, 'tab bar opens with the header card, Renewal steps showing');
  assert.ok(/<div class="casetabs">/.test(bar[1]) && /<div class="caseflow" id="caseFlow">\s*<div class="flowrail" id="flowRail"><\/div>\s*<div class="flowhint" id="flowHint"/.test(bar[1]),
    'steps and the next-action line sit inside the header card');
  assert.strictEqual((html.match(/id="flowRail"/g) || []).length, 1, 'one step rail');
  assert.strictEqual((html.match(/id="flowHint"/g) || []).length, 1, 'one next-action line');
  assert.ok(/const ct = \$\('caseTabs'\); if\(ct\) ct\.classList\.toggle\('onrun', name === 'run'\);/.test(script), 'switchTab shows steps on Renewal only');
  assert.ok(/\.casetabsbar\.onrun \.caseflow\{display:block\}/.test(html) && /\.caseflow\{display:none;/.test(html), 'steps hidden off the Renewal tab');
  assert.ok(/aria-label="Copilot"/.test(html) && /<span class="ctl">Copilot<\/span>/.test(html), 'Copilot keeps its name when its label hides');
  console.log('ok uat_standards_22nov header');
}
// 22 Nov (bank): confidence colours were not visible - medium (#fde6cc) was almost the
// filled-cell yellow (#fff2cc). Strong fills with a full outline, counts in the legend
// that jump to each flagged cell, on whichever copy of the sheet is on screen.
{
  const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  const dist = (a, b) => Math.hypot(...rgb(a).map((v, i) => v - rgb(b)[i]));
  const lo = html.match(/\.xc\.xconf-low\{background-color:(#[0-9a-f]{6}) !important;box-shadow:inset 0 0 0 2px #c5221f\}/);
  const md = html.match(/\.xc\.xconf-medium\{background-color:(#[0-9a-f]{6}) !important;box-shadow:inset 0 0 0 2px #e8710a\}/);
  assert.ok(lo && md, 'confidence cells have a full outline');
  assert.ok(dist(lo[1], '#fff2cc') > 60 && dist(md[1], '#fff2cc') > 60, 'both colours stand apart from the filled-cell yellow');
  const g = n => script.match(new RegExp('(?:^|\\n)(function ' + n + '\\b[\\s\\S]*?\\n\\})'))[1];
  const key = new Function('secCells', '_rowActive', '_cellConf', g('_xlConfKey') + '\nreturn _xlConfKey;')(
    s => s.cells, () => true, (s, c) => c.cf);
  const k = key([{cells: [{cf: {lv: 'low'}}, {cf: {lv: 'medium'}}, {cf: {lv: 'medium'}}, {cf: null}]}]);
  assert.ok(/onclick="_xlConfJump\('low'\)"[^>]*>.*low confidence <b>1<\/b>/.test(k), 'legend counts low and jumps');
  assert.ok(/medium confidence <b>2<\/b>/.test(k), 'legend counts medium');
  assert.ok(/class="xcfj none" disabled[^>]*>.*low confidence <b>0<\/b>/.test(key([{cells: []}])), 'zero count is disabled');
  assert.ok(/\$\{_xlConfKey\(cur\.secs\)\}/.test(script), 'legend uses the counts');
  assert.ok(/function _xlGoCheck\(cid, secK\)\{\n {2}const host = _xlVisibleSheet\(\);/.test(script.replace(/\r/g, '')), 'check links act on the visible sheet');
  console.log('ok uat_standards_22nov confidence visible');
}
