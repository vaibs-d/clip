// UAT 9 Nov (Nuwan 2d2, 9883896): Name of the FZ is NA for a mainland licence. The
// company's rows merge across its licence and its MOA pages, and the fullest copy -
// an MOA page naming its notary - carried the row's authority, so F59 stayed blank.
// Runs the real functions out of web/index.html:  node tests/uat_fz_authority.test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function grab(name){
  const m = new RegExp('(^|\\n)(async )?function ' + name + '\\b').exec(script);
  if(!m) throw new Error('no ' + name);
  let i = script.indexOf('{', m.index + m[1].length), d = 0;
  for(; i < script.length; i++){
    const c = script[i];
    if(c === '{' || c === '[') d++;
    else if(c === '}' || c === ']'){ d--; if(!d) break; }
  }
  return script.slice(m.index + m[1].length, i + 1);
}
function grabConst(name){
  const m = new RegExp('(^|\\n)const ' + name + ' = ').exec(script);
  if(!m) throw new Error('no const ' + name);
  const at = m.index + m[1].length, rest = script.slice(at), first = rest.split('\n')[0];
  if(!/[\[{]\s*\r?$/.test(first) && /;\s*\r?$/.test(first)) return first;
  const open = Math.min(...['{', '['].map(c => { const j = rest.indexOf(c); return j < 0 ? 1e9 : j; }));
  let i = at + open, d = 0;
  for(; i < script.length; i++){
    const c = script[i];
    if(c === '{' || c === '[') d++;
    else if(c === '}' || c === ']'){ d--; if(!d) break; }
  }
  return script.slice(at, i + 1) + ';';
}
const code = [grabConst('_CORP_RE'), grabConst('BANK_ALIASES'), ...['_nameKey', '_nameTokens', '_tokNear', '_dig', '_rowEmpty', '_coalesceRow',
  '_fathersName', '_dedupeRows', '_periodKey', '_xf'].map(grab)].join('\n');
const api = new Function(code + '\nreturn {_dedupeRows, _xf};')();

const fz = rows => {
  const [r] = api._dedupeRows(rows, {path: 'name'});
  return api._xf(r.free_zone_name || r.registered_authority, 'mainland_na', r, {});
};
// 9883896: the restated MOA (fuller) names the notary, the licence the DED.
const moa = {name: 'TECHLUME SYSTEMS L.L.C', registered_authority: 'Notary Public in Dubai',
  trade_license_number: '701745', legal_form: 'LLC', emirate: 'Dubai', address: 'Bur Dubai', activity: 'IT'};
const tl = {name: 'TECHLUME SYSTEMS L.L.C', registered_authority: 'Dep. of Economic Development', emirate: 'Dubai'};
assert.strictEqual(fz([moa, tl]), 'NA');
assert.strictEqual(fz([tl, moa]), 'NA');
// The Arabic print of the department counts too.
assert.strictEqual(fz([moa, {name: 'TECHLUME SYSTEMS L.L.C', registered_authority: 'دائرة الاقتصاد والسياحة- دبي'}]), 'NA');
// No copy names a department: blank, as before.
assert.strictEqual(fz([moa, {name: 'TECHLUME SYSTEMS L.L.C', registered_authority: 'Dubai Courts'}]), null);
// A copy naming a free zone keeps it from reading as mainland.
assert.strictEqual(fz([tl, {name: 'TECHLUME SYSTEMS L.L.C', registered_authority: 'Dubai Airport Free Zone Authority',
  legal_form: 'FZCO', emirate: 'Dubai', address: 'DAFZA'}]), null);
console.log('ok uat_fz_authority: Name of the FZ reads every merged copy of the licence');
