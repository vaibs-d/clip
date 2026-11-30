// Credit view, first release (15 Nov): the turnover check sets corporate tax, VAT
// and credit turnover against sales with amber from 10% and red from 20%, and the
// Concerns card lists the LA's reds - the template's own red formats - each with
// whether its comment box is filled.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8').replace(/\r\n/g, '\n');
const src = html.slice(html.indexOf('const TURNOVER_FLAG = 0.20'), html.indexOf('function _priorBrief(){'));

// A small LA: address -> value, with the units the sections carry.
function load(vals){
  const K = {B89: 1000, B107: 1000, B126: 1000};
  const _tcCell = a => {
    if(!(a in vals)) return {id: 'x!' + a, addr: a, cell: {it: {l: a}}, v: {v: null}, n: null, k: K[a] || 1};
    const n = parseFloat(String(vals[a]).replace(/,/g, ''));
    return {id: 'x!' + a, addr: a, cell: {it: {l: a}}, v: {v: vals[a]}, n: isFinite(n) ? n : null, k: K[a] || 1};
  };
  const f = new Function('_tcCell', 'escapeHtml', 'escAttr', 'escJsAttr', '_aed', '_askRowTag', 'state',
    src.replace(/function _tcCell\(addr\)\{[\s\S]*?\n\}\n/, '') + '; return {_tcLevel, _turnoverRows, _concerns, _concernsCard, _turnoverCard};');
  return f(_tcCell, s => String(s), s => String(s), s => String(s), n => 'AED ' + n, () => '', {caseId: 'LA-1'});
}

// Limits.
let m = load({});
assert.strictEqual(m._tcLevel(0.05), '');
assert.strictEqual(m._tcLevel(-0.15), 'amber');
assert.strictEqual(m._tcLevel(0.21), 'red');

// No audited accounts: the corporate tax return is the base, and I151 shows anyway.
m = load({B145: 7606635, F150: 11116913, B107: 4862, F151: 5485165, B126: 3175, I151: 0.7276});
let tr = m._turnoverRows();
assert.strictEqual(tr.baseName, 'corporate tax sales');
assert.deepStrictEqual(tr.rows.map(r => [r.cell.addr, Math.round(r.cmp * 100), r.level]),
  [['F150', 46, 'red'], ['B107', -36, 'red'], ['F151', 73, 'red']]);
let c = m._concerns();
assert.strictEqual(c.length, 3);
assert.ok(c.every(x => x.sev === 'high' && x.done === false && x.box.addr === 'A164'));
assert.ok(/above corporate tax sales by 46%/.test(c.find(x => x.cell.addr === 'F150').text));
assert.ok(/above 6-month credit turnover by 73%/.test(c.find(x => x.cell.addr === 'F151').text));

// Audited sales present: corporate tax becomes a row of its own; amber is medium and
// needs no comment; a filled A164 closes a VAT red.
m = load({B89: 100000, B145: 88000000, F150: 130000000, A164: 'TOD and LTR flows explain the gap'});
c = m._concerns();
const ct = c.find(x => x.cell.addr === 'B145'), vat = c.find(x => x.cell.addr === 'F150');
assert.deepStrictEqual([ct.sev, ct.box, ct.done], ['medium', null, null]);
assert.deepStrictEqual([vat.sev, vat.box.addr, vat.done], ['high', 'A164', true]);
assert.strictEqual(m._turnoverRows().rows[0].box, 'A163');

// The LA's own reds and their comment boxes.
m = load({I13: 'Yes', B15: 'Credit Rating', B8: 'DAA01-DISTRESSED RESTRUCTURE', B10: 'Yes', C240: 'Yes',
          E36: 'No', I37: 'No', C45: '', H21: 'No', K29: 'Yes', G78: 67, G79: 44, G256: 'No', A256: 'Audited accounts within 180 days'});
c = m._concerns();
const by = a => c.find(x => x.cell && x.cell.addr === a);
assert.deepStrictEqual([by('I13').sev, by('I13').done], ['high', true]);              // a breach row names it
assert.strictEqual(by('B8').sev, 'high');                                             // distressed
assert.deepStrictEqual([by('C240').box.addr, by('C240').done], ['F240', false]);
assert.ok(/2 lines/.test(by('E36').text) && by('E36').box.addr === 'C45' && by('E36').done === false);
assert.strictEqual(by('K29').sev, 'medium');
assert.ok(by('G78') && by('G78').sev === 'low' && !by('G79'));
assert.deepStrictEqual([by('G256').box.addr, by('G256').done], ['I256', false]);
assert.ok(!c.find(x => x.cell && x.cell.addr === 'H21'));
assert.deepStrictEqual(c.map(x => x.sev), c.map(x => x.sev).slice().sort((a, b) => ({high: 0, medium: 1, low: 2})[a] - ({high: 0, medium: 1, low: 2})[b]));
assert.strictEqual(load({B8: 'NDA01-NON-DISTRESSED RESTRUCTURE'})._concerns()[0].sev, 'medium');
assert.strictEqual(load({B8: 'NA'})._concerns().length, 0);

// The card: a clean LA says so; the Insights tab leads with it.
assert.ok(/Nothing in the LA is red/.test(load({})._concernsCard()));
assert.ok(/_unusedDocsHtml\(\), _concernsCard\(\)\];\n\s*\/\/ The concerns list leads[^\n]*\n\s*parts\.splice\(1, 0, parts\.pop\(\)\);/.test(html));

// The Credit view tab: its own tab after Insights, written by credit.view on request,
// the kept one read back without a model call, the LA's reds sent along.
assert.ok(/data-tab="credit" onclick="switchTab\('credit'\)"/.test(html) && /id="tab-credit"/.test(html));
assert.ok(/if\(name === 'credit'\) renderCreditView\(\);/.test(html));
assert.ok(/_evCall\('credit\.view', refresh\s*\? \{caseId: cid, refresh: true, cells: _askCellsCtx\(\), reds: _cvReds\(\), by: _who\(\)\}\s*: \{caseId: cid, keptOnly: true\}/.test(html));
assert.ok(/<b>Reds in the LA<\/b>/.test(html));
// Questions for the RM: drafted from what is open, copied - never sent - from the page.
assert.ok(/_evCall\('credit\.draft', \{caseId: cid, kind: 'questions', cells: _askCellsCtx\(\), \.\.\._cvOpenItems\(\)\}/.test(html));
assert.ok(/navigator\.clipboard\.writeText\(txt\)/.test(html) && /\$\{_rmQuestionsCard\(\)\}\$\{_covenantCard\(\)\}/.test(html));
console.log('ok uat_credit_view_15nov: turnover limits, corporate tax base, LA reds and their comments, credit view tab');
