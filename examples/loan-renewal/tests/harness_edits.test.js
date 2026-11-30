// Reviewer actions on every kind of cell: an edit always wins, reaches the downloaded LA,
// clearing it brings the read value back, Undo walks edits back in order, and a document
// uploaded later never changes what the reviewer typed (and says so).
// node tests/harness_edits.test.js
const fs = require('fs'),
  path = require('path'),
  assert = require('assert')
const { newPage } = require('./harness/page')
const S = require('./harness/synth')

const FIX = path.join(__dirname, 'fixtures', 'scenarios')
const load = name => JSON.parse(fs.readFileSync(path.join(FIX, name + '.json'), 'utf8'))
const r = S.rng(42)
const typed = (m, i) =>
  m.type === 'money' || m.type === 'number'
    ? 1000 + i
    : m.type === 'percent'
      ? (i % 90) + 0.5
      : m.type === 'date'
        ? '0' + (1 + (i % 9)) + '/03/2027'
        : 'Typed by reviewer ' + i

;(async () => {
  for (const name of ['sole_borrower_full', 'joint_two_coborrowers', 'empty_case']) {
    const c = load(name)
    const p = newPage().load(c)
    const meta = p.meta(),
      before = p.cells()
    // Every kind and type of cell, sampled: 250 cells per case.
    const refs = Object.keys(meta).filter(() => r.chance(250 / Object.keys(meta).length))
    const want = {}
    refs.forEach((ref, i) => {
      want[ref] = typed(meta[ref], i)
      p.edit(ref, want[ref], before[ref].v)
    })

    // 1. An edit always wins over the read value, on every kind of cell.
    const after = p.cells()
    for (const ref of refs) {
      assert.deepStrictEqual(
        after[ref].v,
        want[ref],
        `${name} ${ref}: edit did not win (${JSON.stringify(after[ref].v)})`,
      )
      assert.strictEqual(after[ref].from, 'you', `${name} ${ref}: an edit must read as the reviewer's (from=you)`)
    }
    // 2. The edit is what the downloaded LA holds (cells held by another answer stay empty).
    const wb = p.workbook().values
    let written = 0
    for (const ref of refs) {
      const addr = ref.slice(ref.indexOf('!') + 1),
        sheet = wb[meta[ref].sheet] || {}
      if (p.run(`_condLock(${JSON.stringify(ref)})`)) continue
      const tableOverflow =
        p.run(`(() => { const [k, a] = ${JSON.stringify([ref.split('!')[0], addr])}; const s = LA_SECTIONS.find(z => z.k === k);
        const c = secCells(s).find(z => z.addr === a); return !!(s.sh === 't' && c && c.row > (_XL_TABLE_END[s.k] || s.r1)); })()`)
      if (tableOverflow) continue
      if (/!A144$|!D144$/.test(ref)) continue // labelled per taxpayer on joint cases
      assert.ok(addr in sheet, `${name} ${ref}: the edit is not in the downloaded LA`)
      assert.deepStrictEqual(
        sheet[addr],
        want[ref],
        `${name} ${ref}: the LA holds ${JSON.stringify(sheet[addr])}, not the edit`,
      )
      written++
    }
    assert.ok(written > refs.length / 2, `${name}: too few edits reached the LA (${written}/${refs.length})`)

    // 3. A document uploaded later never changes a typed cell, and the reviewer is told
    //    which typed cells the new document would have changed.
    p.run('flow.step = "review"')
    const w = S.world(777, { guarantors: 1 })
    const extra = {}
    for (const t of ['bank_statement', 'cbrb', 'trade_licence', 'financials', 'aecb'])
      extra[`${t}#part9`] = S.doc(w, t, { part: 9, file: `NEW ${t}.pdf` })
    p.addDocs(extra)
    const later = p.cells()
    for (const ref of refs)
      assert.deepStrictEqual(later[ref].v, want[ref], `${name} ${ref}: a new document changed a typed cell`)
    const warn = p.newDocWarning()
    assert.ok(warn, `${name}: no new-document warning after an upload`)

    // 4. Clearing the edits brings back exactly the LA the documents now on file give
    //    (every cell, since derived cells follow the cells they are worked out from).
    const fresh = newPage()
      .load(Object.assign({}, c, { extractions: Object.assign({}, c.extractions, extra) }))
      .cells()
    for (const ref of refs) p.clearEdit(ref)
    const cleared = p.cells()
    for (const ref of Object.keys(fresh))
      assert.deepStrictEqual(
        cleared[ref].v,
        fresh[ref].v,
        `${name} ${ref}: after clearing the edits the cell differs from a fresh load`,
      )
    console.log(
      `ok - ${name}: ${refs.length} edits win, ${written} reach the LA, kept through an upload, clearing restores`,
    )
  }

  // 5. Undo walks back one step at a time: edit, edit again, clear, then three Undos.
  {
    const p = newPage().load(load('sole_borrower_full'))
    const ref = Object.entries(p.cells()).find(
      ([, x]) => x.from && x.from !== 'formula' && x.kind === 'extract' && x.type === 'text',
    )[0]
    const read = p.value(ref)
    p.edit(ref, 'first', read)
    p.edit(ref, 'second', 'first')
    p.clearEdit(ref)
    assert.strictEqual(p.value(ref), read)
    await p.undo()
    assert.strictEqual(p.value(ref), 'second', 'undo 1 should restore the second edit')
    await p.undo()
    assert.strictEqual(p.value(ref), 'first', 'undo 2 should restore the first edit')
    await p.undo()
    assert.strictEqual(p.value(ref), read, 'undo 3 should restore the read value')
    assert.strictEqual(p.undoDepth(), 0)
    await p.undo()
    assert.strictEqual(p.value(ref), read, 'undo with nothing left changes nothing')
    console.log('ok - undo walks edits back in order')
  }
  console.log('ok - edits')
})().catch(e => {
  console.error(e.message || e)
  process.exit(1)
})
