// UAT 29 Oct (Brightway / Bluedot): header dropdown rules and the SICR / UTP
// checklist grid. Runs the real functions out of web/index.html against stubs:
//   node tests/brightway_header_ui.test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function grab(name){
  const re = new RegExp('(?:^|\\n)((?:async )?function ' + name + '\\b[\\s\\S]*?\\n\\})', 'm');
  const m = script.match(re); if(!m) throw new Error('no ' + name); return m[1];
}
function grabLine(re){ const m = script.match(re); if(!m) throw new Error('no ' + re); return m[0]; }
const LA_SECTIONS = new Function('return ' + grabLine(/const LA_SECTIONS = (\[[\s\S]*?\n\]);/).replace(/^const LA_SECTIONS = /, '').replace(/;\s*$/, ''))();
const LA_LISTS = JSON.parse(grabLine(/const LA_LISTS = .*/).replace(/^const LA_LISTS = /, '').replace(/;\s*$/, ''));
const answers = {};
const env = {
  LA_SECTIONS, LA_LISTS,
  secCells: sec => sec.it.map(it => ({it, addr: it.a})),
  cellValue: (sec, cell) => ({v: answers[sec.k + '!' + cell.addr]}),
  escapeHtml: s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'),
  escAttr: s => String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/'/g, '&#39;'),
  escJsAttr: s => String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/'/g, "\\'"),
  _condLock: () => null, _rowIt: () => null, _xlDisp: (s, c, v) => String(v),
  citeText: () => '', fxHuman: () => '', gateLabel: k => k,
  _xed: null, _cellRuns: () => null, _runsHtml: () => '',
};
const names = Object.keys(env);
const code = [grabLine(/const _RESTRUCTURE_DEPS = .*/), grabLine(/const _K_DEFAULT = .*/),
  grabLine(/const _CHECKLIST_SECS = .*/), grabLine(/const CHECKLIST_TEXT = .*/),
  ...['_restructureLocked', 'laListFor', '_manualNoPy', '_manualAsk', '_cbrbReported', '_xlCellHtml', '_xlCellHtml0', 'laJunRow', '_xr', '_xlFormSection', '_xlChecklistSection', 'laSheetKeyInSelect'].map(grab)].join('\n');
const moves = [];
const T = new Function(...names, '_xlMove', code
  + '\nreturn {laListFor, _xlCellHtml, _xlFormSection, laSheetKeyInSelect};')(
  ...names.map(n => env[n]), (td, dir) => moves.push(dir));

const hdr = LA_SECTIONS.find(s => s.k === 'header');
const cell = a => ({it: hdr.it.find(i => i.a === a), addr: a});

// K4:K6 and K8:K10 are on the platform.
['K4', 'K5', 'K6', 'K8', 'K9', 'K10'].forEach(a => assert.ok(hdr.it.find(i => i.a === a), a));

// K9 / K10 offer the List Sheet's Approving Authority values, and a value typed before
// they had a list stays on offer so saving the dropdown cannot blank it.
['K9', 'K10'].forEach(a => {
  assert.strictEqual(T.laListFor(hdr, cell(a)).length, 9, a);
  assert.ok(T.laListFor(hdr, cell(a)).includes('Chairman'), a);
  answers['header!' + a] = 'Head of Credit';
  assert.strictEqual(T.laListFor(hdr, cell(a))[0], 'Head of Credit', a);
  assert.strictEqual(T.laListFor(hdr, cell(a)).length, 10, a);
  delete answers['header!' + a];
});

// B8 / C8 / D8: NA offered only while A8 is not Yes.
['B8', 'C8', 'D8'].forEach(a => assert.ok(T.laListFor(hdr, cell(a)).includes('NA'), a));
answers['header!A8'] = 'Yes';
['B8', 'C8', 'D8'].forEach(a => {
  const l = T.laListFor(hdr, cell(a));
  assert.ok(!l.includes('NA') && l.length > 1, a);
});

// L4:L6 follow the K designation; blank K reads as the template's label. Sorted.
assert.deepStrictEqual(T.laListFor(hdr, cell('L4')), LA_LISTS.rm_names);
assert.deepStrictEqual(T.laListFor(hdr, cell('L5')), LA_LISTS.vp_names);
assert.deepStrictEqual(T.laListFor(hdr, cell('L6')), LA_LISTS.vp_names);
answers['header!K6'] = 'Executive Vice President & Head';
assert.deepStrictEqual(T.laListFor(hdr, cell('L6')), LA_LISTS.evp_names);
answers['header!K4'] = 'Vice President';
assert.deepStrictEqual(T.laListFor(hdr, cell('L4')), LA_LISTS.vp_names);
const sorted = l => l.slice().sort((a, b) => a.toLowerCase() < b.toLowerCase() ? -1 : a.toLowerCase() > b.toLowerCase() ? 1 : 0);
['rm_names', 'vp_names', 'evp_names'].forEach(k => assert.deepStrictEqual(LA_LISTS[k], sorted(LA_LISTS[k]), k));

// Checklists: serial 1..n in the gutter, real addresses kept on the cells.
const sicr = LA_SECTIONS.find(s => s.k === 'sicr_checklist');
const utp = LA_SECTIONS.find(s => s.k === 'utp_checklist');
answers['sicr_checklist!D12'] = 'Y';
const sh = T._xlFormSection(sicr);
const gut = [...sh.matchAll(/<th class="xg tnum"[^>]*>(\d+)<\/th>/g)].map(m => +m[1]);
assert.deepStrictEqual(gut, Array.from({length: 18}, (_, i) => i + 1));
assert.ok(sh.includes('title="Row 11">1<') && sh.includes('data-cid="sicr_checklist!D11"'));
// UTP keeps the template's lettering, a-j then a-n (UAT call 10 Nov: the checklist as the template has it).
const ug = [...T._xlFormSection(utp).matchAll(/<th class="xg tnum"[^>]*>([a-z])<\/th>/g)].map(m => m[1]);
assert.strictEqual(ug[0], 'a'); assert.strictEqual(ug.length, 24);
// The template's guidance and its two indicator groups are on the screen.
assert.ok(sh.includes('Significant Increase in Credit Risk') && sh.includes('Deferral indicator') && sh.includes('Other Indicators for Wholesale Banking'));
// The LA sheet keeps its row numbers.
assert.ok(/<th class="xg tnum">4<\/th>/.test(T._xlFormSection(hdr)));

// Y is colour coded; N is not.
const d = a => ({it: sicr.it.find(i => i.a === a), addr: a});
assert.ok(/class="xc xdd xfill xyes"/.test(T._xlCellHtml(sicr, d('D12'))));
answers['sicr_checklist!D13'] = 'N';
assert.ok(!/xyes/.test(T._xlCellHtml(sicr, d('D13'))));

// Arrow keys move off a closed dropdown instead of stepping its value; Alt+Down
// is left to the browser to open the list.
const td = {};
const sel = {closest: () => td};
const key = (k, extra) => { let prevented = false;
  T.laSheetKeyInSelect(Object.assign({key: k, preventDefault(){ prevented = true; }}, extra || {}), sel);
  return prevented; };
assert.ok(key('ArrowDown') && key('ArrowUp') && key('ArrowRight') && key('ArrowLeft') && key('Tab'));
assert.deepStrictEqual(moves, ['down', 'up', 'next', 'prev', 'next']);
assert.ok(!key('ArrowDown', {altKey: true}));
assert.ok(!key('y'));
assert.strictEqual(moves.length, 5);
console.log('ok brightway_header_ui: K cells, NA rule, L rosters, checklist serials, Y colour, arrow keys');
