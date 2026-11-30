// LA!B10 / E10 (SICR / UTP qualification) evaluate in CLIP from the checklist
// sheets (UAT 26 Oct). Runs the real formula engine out of web/index.html against
// stub cells:  node tests/fx_checklist.test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function grab(name){
  const re = new RegExp('(?:^|\\n)((?:async )?function ' + name + '\\b[\\s\\S]*?\\n\\})', 'm');
  const m = script.match(re); if(!m) throw new Error('no ' + name); return m[1];
}
function grabLine(re){ const m = script.match(re); if(!m) throw new Error('no ' + re); return m[0]; }
const sheetMap = new Function('return ' + grabLine(/const LA_SECTIONS = (\[[\s\S]*?\n\]);/).replace(/^const LA_SECTIONS = /, '').replace(/;$/, ''))();
const code = [
  grabLine(/const _XL_MISSING = .*/), grabLine(/const _XL_CALC = .*/),
  grabLine(/const _FX_SHEETS = .*/), 'let _fxSheet = "LA"; let _addrIndexSh = null; let _addrIndex = null; let _deriveStack = null;',
  ...['_fxHit', '_fxCell', '_fxTokenize', '_fxParse', '_fxColN', '_fxColS', '_fxRangeRefs',
      '_fxNum', '_fxTruthy', '_fxCollect', '_fxEval', '_fxCall', 'addrIndex'].map(grab),
].join('\n');
const answers = {};
const LA_SECTIONS = sheetMap;
function secCells(sec){ return sec.sh === 'f' ? sec.it.map(it => ({it, addr: it.a})) : []; }
function cellValue(sec, cell){ return {v: answers[(sec.s || 'LA') + '!' + cell.addr]}; }
const fx = new Function('LA_SECTIONS', 'secCells', 'cellValue',
  code + '\nreturn {run(f, sheet){ _fxSheet = sheet || "LA"; return _fxEval(_fxParse(_fxTokenize(f.replace(/^=/, "").replace(/\\bLA!/g, ""))), []); }};')(
  LA_SECTIONS, secCells, cellValue);
const hdr = LA_SECTIONS.find(s => s.k === 'header');
const B10 = hdr.it.find(i => i.a === 'B10').fx, E10 = hdr.it.find(i => i.a === 'E10').fx;
const sicr = [11, 12, 13, ...Array.from({length: 15}, (_, i) => 15 + i)];
const utp = [...Array.from({length: 10}, (_, i) => 8 + i), ...Array.from({length: 14}, (_, i) => 21 + i)];

// Nothing answered, C5 not picked yet: the template's own prompt, not blank.
assert.strictEqual(fx.run(B10), 'kindly fill the SICR checklist');
// All N: does not qualify.
sicr.forEach(r => answers['SICR checklist!D' + r] = 'N');
assert.strictEqual(fx.run(B10), 'No');
// One Y anywhere flips it - and an LA cell at the same address does not count.
answers['LA!D20'] = 'Y';
assert.strictEqual(fx.run(B10), 'No');
answers['SICR checklist!D20'] = 'y';
assert.strictEqual(fx.run(B10), 'Yes');
// New request: not applicable.
answers['LA!C5'] = 'New';
assert.strictEqual(fx.run(B10), 'Not applicable');
answers['LA!C5'] = 'Renewal';
// UTP: one row unanswered, then all N.
utp.slice(1).forEach(r => answers['UTP checklist!D' + r] = 'N');
assert.strictEqual(fx.run(E10), 'kindly fill the UTP checklist');
answers['UTP checklist!D8'] = 'N';
assert.strictEqual(fx.run(E10), 'No');
console.log('ok fx_checklist: B10/E10 follow the checklists');
