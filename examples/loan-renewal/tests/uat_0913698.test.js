// UAT 9 Nov (Nithyalakshmi, 0913698): an honorific does not hide a father's name (A22);
// a prior approval restating a covenant in other words is one covenant (A19). Salwa 3
// (9502257): a father's name printed with a word twice still marks his daughter apart.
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
const code = ['_tokNear', '_fathersName', '_dig', '_dropRestatedCovenants'].map(grab).join('\n');
const T = new Function(code + '\nreturn {_fathersName, _dropRestatedCovenants};')();
assert.ok(T._fathersName('Mr. Mohammed Dofiig Tombo', 'Mr. Mohammed Odbiif Mohammed Dofiig Tombo'));
assert.ok(T._fathersName('Mohammed Dofiig Tombo', 'Mohammed Odbiif Mohammed Dofiig Tombo'));
assert.ok(!T._fathersName('Mr. Laajimb Jenbusoloddof', 'Laajimb Jenbusoloddof Vbuloggofi Dehbulogoh'));
assert.ok(T._fathersName('JOSE IWUMAH VICTOR VICTOR', 'MUIHHO JOSE IWUMAH JOSE IWUMAH VICTOR'));
assert.ok(T._fathersName('Priya Hupuo Hupuo George', 'Hupuo George'));
const cov = (t, f) => ({covenant: t, _file: f});
const kept = T._dropRestatedCovenants([
  cov('To route minimum 70% of the annual credit turnover of the Company through its account held with RAK Bank.', 'PY.xlsx'),
  cov('The proof of payment (AED 3.5 Mio-limit 3) to suppliers through RAK Bank a/c in form of TT within 90 days. AED 2 mio for property and AED1.5 mio for suppliers', 'PY.xlsx'),
  cov('To route minimum 70% of the annual credit turnover through RAK Bank account', 'SCC_DDN.msg'),
  cov('To diarize the proof of payment (AED 3.5 Mio) to suppliers through RAK Bank a/c in form of TT within 90 days. AED 2 mio for property and AED 1.5 mio for suppliers', 'SCC_DDN.msg'),
  cov('To route minimum 50% of the annual credit turnover through RAK Bank account', 'LA.xlsm'),
  cov('That the adjusted ratio of Financial Debt to Tangible Net Worth will not exceed 1:1', 'LA.xlsm'),
  cov('That the adjusted ratio of Total Liabilities to Tangible Net Worth will not exceed 2:1', 'SCC_DDN.msg'),
]);
assert.deepStrictEqual(kept.map(k => k.covenant.slice(0, 22)),
  ['To route minimum 70% o', 'The proof of payment (', 'To route minimum 50% o', 'That the adjusted rati', 'That the adjusted rati']);
console.log('ok uat_0913698: honorific and repeated-word father names, restated covenants');
