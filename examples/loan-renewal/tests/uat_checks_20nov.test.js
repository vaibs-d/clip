// Bank call 20 Nov: flag likely Group Exposure mismatches and identity numbers that break their
// own format, without holding anything up.  node tests/uat_checks_20nov.test.js



const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
function stub(){
  const f = function(){ return P; };
  const P = new Proxy(f, {get(t, k){
    if(k === Symbol.toPrimitive) return () => ''; if(k === 'length') return 0;
    if(k === Symbol.iterator) return function*(){}; if(k === 'then') return undefined; return P; },
    set(){ return true; }, apply(){ return P; }, construct(){ return P; }});
  return P;
}
const S = stub();
const ctx = {console, setTimeout: () => 0, clearTimeout(){}, setInterval: () => 0, clearInterval(){},
  requestAnimationFrame: () => 0, document: S, location: {hash: '', search: '', pathname: '/', href: 'http://x/'},
  navigator: {userAgent: 'node', clipboard: S},
  localStorage: {getItem: () => null, setItem(){}, removeItem(){}}, sessionStorage: {getItem: () => null, setItem(){}, removeItem(){}},
  fetch: () => new Promise(() => {}), getComputedStyle: () => S, matchMedia: () => ({matches: false, addEventListener(){}, addListener(){}}),
  history: S, MutationObserver: function(){ return S; }, ResizeObserver: function(){ return S; }, IntersectionObserver: function(){ return S; },
  addEventListener(){}, removeEventListener(){}, performance: {now: () => Date.now()}, URL, URLSearchParams,
  TextEncoder, TextDecoder, Blob: function(){ return S; }, FileReader: function(){ return S; }, Event: function(){ return S; },
  CustomEvent: function(){ return S; }, HTMLElement: function(){}, atob: s => Buffer.from(s, 'base64').toString('binary'),
  btoa: s => Buffer.from(s, 'binary').toString('base64'), crypto: require('crypto').webcrypto, Intl, structuredClone: x => JSON.parse(JSON.stringify(x))};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(script, ctx, {filename: 'index.js'});
const run = code => vm.runInContext(code, ctx);
function load(intake, exts, cif){
  ctx.__i = intake; ctx.__e = exts; ctx.__c = cif;
  run(`state = {caseId: 'LA-1', cif: __c, extractions: {}, rawExtractions: {}, citations: {}, files: []};
       flow = {step: 'review', files: [], edits: {}, quiz: {}, intake: JSON.parse(JSON.stringify(__i)), declaredName: __i.borrowerName || '', declaredCif: __c};
       cvInvalidate(); applyExtractions(JSON.parse(JSON.stringify(__e))); cvInvalidate();`);
}
const checks = () => JSON.parse(run('cvInvalidate(); JSON.stringify(_laChecks())'));
const has = (re, cell) => checks().some(c => re.test(c.text) && (cell === undefined || c.cell === cell));
// Made-up numbers. A valid Emirates ID: 784, birth year, 7 digits, Luhn check digit.
const luhnDigit = s => { for(let d = 0; d < 10; d++) if(run(`_luhnOk('${s}${d}')`)) return s + d; };
const EID = luhnDigit('78419851234567');
const badEid = EID.slice(0, 14) + ((+EID[14] + 1) % 10);

// --- ID numbers ---
load({borrowerName: 'Falcon Widgets Trading LLC'}, {
  'id#part0': {_file: 'PP_Ravi.pdf', individuals: [{name: 'RAVI KUMAR MENON', nationality: 'Indian', id_type: 'passport', id_number: 'ZA46970', date_of_birth: '1985-03-02'}]},
  'id#part1': {_file: 'EID_Ravi.pdf', individuals: [{name: 'Ravi Kumar Menon', nationality: 'India', id_type: 'Emirates ID', id_number: EID, date_of_birth: '02/03/1985'}]},
  'id#part2': {_file: 'EID_Back.pdf', individuals: [{name: 'Ravi Kumar Menon', id_type: 'Emirates ID', id_number: '146761703'}]},
  'id#part3': {_file: 'MOA.pdf', individuals: [{name: 'RAVI KUMAR MENON', id_type: 'passport', id_number: 'Z4697000'}, {name: 'RAVI KUMAR MENON', id_type: 'passport', id_number: '4697000'}]},
  'id#part4': {_file: 'EID_Sara.pdf', individuals: [{name: 'Sara Ali', id_type: 'Emirates ID', id_number: badEid, date_of_birth: '1990-01-01'}]},
  'id#part5': {_file: 'PP_Old.pdf', individuals: [{name: 'Omar Haddad', nationality: 'Jordanian', id_type: 'passport', id_number: 'N012275781'}, {name: 'Omar Haddad', id_type: 'Emirates ID', id_number: EID.replace('1985', '1987').slice(0, 14)}]},
  'id#part6': {_file: 'PP_New.pdf', individuals: [{name: 'Lina Haddad', nationality: 'Jordanian', id_type: 'passport', id_number: 'P734013'}, {name: 'Lina Haddad', id_type: 'passport', id_number: 'S0217739'}]},
}, '1234567');
assert(has(/RAVI KUMAR MENON: Emirates ID number 146761703 .*not 15 digits starting 784/), 'short EID flagged');
assert(!has(new RegExp('Emirates ID number ' + EID)), 'valid EID with matching birth year not flagged');
assert(has(/Sara Ali: Emirates ID number \d+ .*fails its check digit/), 'Luhn failure flagged');
assert(has(/ZA46970 .*not 6-9|ZA46970.*Indian passport/), 'Indian passport format flagged');
assert(has(/Z4697000 .*and 4697000 .*differ by one character/), 'dropped leading letter flagged');
assert(has(/N012275781 .*not 6-9 letters and digits/), '10-character passport flagged');
assert(!has(/Lina Haddad/), 'an old and a new passport are not flagged');
assert(checks().every(c => c.kind !== 'id' || c.sec === 'ownership'), 'id checks belong to the ownership section');
// Two dates of birth across documents, and an EID year that matches neither.
load({borrowerName: 'Falcon Widgets Trading LLC'}, {
  'id#part0': {_file: 'PP.pdf', individuals: [{name: 'KAMAL DEV', id_type: 'passport', id_number: 'Z1234567', nationality: 'Indian', date_of_birth: '1966-08-29'}]},
  'id#part1': {_file: 'EID.pdf', individuals: [{name: 'Kamal Dev Jlodomb', id_type: 'Emirates ID', id_number: EID, date_of_birth: '29/08/1986'}]},
}, '1234567');
assert(has(/KAMAL DEV: two dates of birth: 1966-08-29 \(PP\.pdf\) and 29\/08\/1986 \(EID\.pdf\)/), 'conflicting dates of birth flagged');
assert(has(/carries the birth year 1985, but the date of birth read is/), 'EID year against date of birth');
// Father and son are two people.
assert.strictEqual(run(`_idSamePerson('Mohamad El Bemmiuhu', 'Coguf Mohamad El Bemmiuhu')`), false);
assert.strictEqual(run(`_idSamePerson('DOEMBOF GOBOCOH', 'Doembof Gobocoh Pujoh Kumar Gobocoh')`), true);

// --- Group exposure ---
const cmr = (cif, extra) => Object.assign({customer_name: 'FALCON WIDGETS TRADING LLC', cif, _party: 'borrower', accounts: [], loans: [], related_parties: []}, extra);
load({borrowerName: 'Falcon Widgets Trading LLC'}, {
  'bank_exposure#part0': cmr('1234567', {_file: 'CRM_1.pdf',
    accounts: [{account_number: '0371234567007', account_type: 'COMMERCIAL WIDGET FACILITY', outstanding_aed: -436833},
               {account_number: '20733291', account_type: 'AUTO LOAN', outstanding_aed: 120000},
               {account_number: '0371234567099', account_type: 'Import LC', outstanding_aed: 50000}],
    related_parties: [{name: 'ORBIT METALS LLC', cif: '7654321', relationship: 'InDirect Exposure Through Related Party'},
                      {name: 'JOHN DOE', cif: '7654322', relationship: 'Auth Signatory'}]}),
  'cmr#part0': cmr('1234567', {_file: 'BBGCMR.pdf', accounts: [{account_number: '20733291', account_type: 'AUTO LOAN', outstanding_aed: 60000}]}),
}, '1234567');
assert(has(/COMMERCIAL WIDGET FACILITY .*436,833 on CRM_1\.pdf, is in no product row/, 'group_exposure!D44'), 'unplaced borrower line flagged on D44');
assert(!has(/Import LC/), 'an LC is a trade line, counted with SME');
assert(has(/20733291: O\/s AED (120,000 on CRM_1\.pdf and AED 60,000 on BBGCMR\.pdf|60,000 on BBGCMR\.pdf and AED 120,000 on CRM_1\.pdf)/, 'group_exposure!D40'), 'same loan, two amounts');
assert(has(/related company.*ORBIT METALS LLC \(7654321\)/, 'group_exposure!H44'), 'related company without its own report');
assert(!has(/JOHN DOE/), 'a signatory without a report is not flagged');
// A few days' interest between two prints is not a mismatch.
load({borrowerName: 'Falcon Widgets Trading LLC'}, {
  'bank_exposure#part0': cmr('1234567', {_file: 'CRM_1.pdf', accounts: [{account_number: '20733291', account_type: 'AUTO LOAN', outstanding_aed: 207700}]}),
  'cmr#part0': cmr('1234567', {_file: 'BBGCMR.pdf', accounts: [{account_number: '20733291', account_type: 'AUTO LOAN', outstanding_aed: 208307}]}),
}, '1234567');
assert.deepStrictEqual(checks(), [], 'small drift is not flagged');
// The strip and the cell mark.
load({borrowerName: 'Falcon Widgets Trading LLC'}, {
  'id#part0': {_file: 'EID.pdf', individuals: [{name: 'Sara Ali', id_type: 'Emirates ID', id_number: badEid}]}}, '1234567');
const sheet = run(`laSheetTab = 'LA'; laFillMode = false; cvInvalidate(); _laSheetHtml()`);
assert(/class="xchecks flook" open><summary><b>1 thing to check<\/b>/.test(sheet), 'strip above the sheet');
assert(/Nothing is held up/.test(sheet), 'never blocking');

// --- Cell confidence: the read's own word for the field; flagged cells low; a sum takes its inputs' worst.
load({borrowerName: 'Falcon Widgets Trading LLC'}, {
  'bank_exposure#part0': cmr('1234567', {_file: 'CRM_1.pdf',
    accounts: [{account_number: '20733291', account_type: 'AUTO LOAN', outstanding_aed: 120000},
               {account_number: '4012888888881881', account_type: 'CREDIT CARD', limit_aed: 25000, outstanding_aed: 100, status: 'ACTIVE'}],
    _conf: {'accounts[0].outstanding_aed': 'low', 'accounts[1].limit_aed': 'high'}}),
}, '1234567');
const conf = id => JSON.parse(run(`cvInvalidate(); (() => { const [s, a] = '${id}'.split('!'); const sec = LA_SECTIONS.find(x => x.k === s);
  const c = secCells(sec).find(x => x.addr === a); return JSON.stringify(c ? _cellConf(sec, c) : 'nocell'); })()`));
// Group Exposure is always Low from 23 Nov (bank call: "CLIP will never be able to confirm"):
// every figure it fills there is coloured for the reviewer, whatever the read's own confidence.
const c40 = conf('group_exposure!C40');
assert(c40 && c40.lv === 'low' && /Group Exposure: confirm/.test(c40.why[0]), 'group exposure figure is Low: ' + JSON.stringify(c40));
const b41 = conf('group_exposure!B41');
assert(b41 && b41.lv === 'low', 'a high read in Group Exposure is still Low: ' + JSON.stringify(b41));
const d40 = conf('group_exposure!D40');
assert(d40 && d40.lv === 'low', 'the row total is Low too: ' + JSON.stringify(d40));
const html40 = run(`cvInvalidate(); (() => { const sec = LA_SECTIONS.find(x => x.k === 'group_exposure'); return _xlCellHtml(sec, secCells(sec).find(x => x.addr === 'C40')); })()`);
assert(/class="xc xconf-low/.test(html40) && /LOW CONFIDENCE/.test(html40), 'red on the sheet with the reason on hover');
const wbv = JSON.parse(run(`cvInvalidate(); JSON.stringify(laWorkbookValues().confidence)`));
assert.strictEqual(wbv.LA.C40, 'low', 'the workbook is told which cells to colour');
assert.strictEqual(wbv.LA.B41, 'low', 'Group Exposure figures are coloured in the workbook too (23 Nov)');
// A reviewer's own entry is theirs: no colour.
run(`flow.edits['group_exposure!C40'] = {v: 120, by: 'tester'}; cvInvalidate();`);
assert.strictEqual(conf('group_exposure!C40'), null, 'typed-over cells carry no colour');
console.log('ok uat_checks_20nov');
