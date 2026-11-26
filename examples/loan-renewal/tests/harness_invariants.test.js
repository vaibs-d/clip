// Rules that must hold on EVERY case, checked over every scenario plus a batch of random
// made-up cases (fuzz). Each check names the rule and the business reason.
//
//   node tests/harness_invariants.test.js            # scenarios + 40 random cases
//   FUZZ=300 node tests/harness_invariants.test.js   # more random cases
//   SEED=12345 node tests/harness_invariants.test.js # one random case, to reproduce a failure
const fs = require('fs'),
  path = require('path')
const { newPage } = require('./harness/page')
const S = require('./harness/synth')

const FIX = path.join(__dirname, 'fixtures', 'scenarios')
const cases = []
for (const f of fs
  .readdirSync(FIX)
  .filter(x => x.endsWith('.json'))
  .sort())
  cases.push({ name: f.replace(/\.json$/, ''), c: JSON.parse(fs.readFileSync(path.join(FIX, f), 'utf8')) })

// Random cases: random parties, random subset of documents, random fill and intake answers.
function fuzzCase(seed) {
  const r = S.rng(seed)
  const w = S.world(seed, { coborrowers: r.int(0, 2), guarantors: r.int(0, 3), related: r.int(0, 2) })
  const docs = S.ALL_DOCS.filter(() => r.chance(0.6))
  for (const p of w.parties.filter(x => x.role !== 'borrower'))
    for (const t of ['trade_licence', 'id', 'bank_statement']) if (r.chance(0.4)) docs.push({ type: t, party: p.role })
  return S.caseFrom(
    w,
    docs.map(d => (typeof d === 'string' && r.chance(0.15) ? { type: d, expired: true } : d)),
    {
      fill: r.pick(['full', 'full', 'sparse', 'null']),
      intake: {
        limitBand: r.pick(['under4m', 'above4m']),
        priorLa: r.pick(['yes', 'no']),
        productNature: r.pick(['conventional', 'islamic']),
        laType: r.pick(['financial', 'nonfinancial']),
        simplifiedRoute: r.pick(['yes', 'no']),
      },
    },
  )
}
// Each page is a full copy of the app in its own sandbox, so a long fuzz run goes in batches
// of 40, each in a fresh Node process (one process for 400 cases runs out of memory).
const BATCH = 40,
  FUZZ = +(process.env.FUZZ || 40),
  FROM = process.env.FUZZ_FROM
if (!process.env.SEED && FROM == null && FUZZ > BATCH) {
  const { spawnSync } = require('child_process')
  let bad = 0
  for (let i = 0; i < FUZZ; i += BATCH) {
    const r = spawnSync(process.execPath, [__filename], {
      stdio: 'inherit',
      env: Object.assign({}, process.env, {
        FUZZ_FROM: String(i),
        FUZZ: String(Math.min(BATCH, FUZZ - i)),
        NO_SCENARIOS: i ? '1' : '',
      }),
    })
    if (r.status !== 0) bad++
  }
  process.exit(bad ? 1 : 0)
}
if (process.env.NO_SCENARIOS) cases.length = 0
if (process.env.SEED)
  cases.splice(0, cases.length, { name: 'seed ' + process.env.SEED, c: fuzzCase(+process.env.SEED) })
else
  for (let i = +(FROM || 0), n = i + Math.min(FUZZ, BATCH); i < n; i++)
    cases.push({ name: 'fuzz seed ' + (1000 + i), c: fuzzCase(1000 + i) })

const failures = []
const fail = (rule, name, detail) => failures.push(`${rule} [${name}]: ${detail}`)
const blank = v => v == null || v === ''
const GARBAGE = /\bundefined\b|\bNaN\b|\[object Object\]|Invalid Date|^null$|\bnull\b(?!\s*(hit|match))/
const DOC_FROM = from => from && !['formula', 'intake', 'declared', 'you', 'manual'].includes(from)

for (const { name, c } of cases) {
  const p = newPage().load(c)
  const cells = p.cells(),
    meta = p.meta()
  const MANUAL_FILLED = new Set(JSON.parse(p.run('JSON.stringify([..._MANUAL_FILLED])')))
  const locked = ref => !!p.run(`_condLock(${JSON.stringify(ref)})`)
  const wb = p.workbook().values

  for (const [ref, x] of Object.entries(cells)) {
    // 1. No rule throws on any input.
    if (x.error) {
      fail('cell throws', name, `${ref}: ${x.error.slice(0, 160)}`)
      continue
    }
    if (blank(x.v)) continue
    const m = meta[ref] || {}
    // 2. Nothing broken reaches a reviewer or the LA ("undefined", "NaN", "[object Object]").
    if (typeof x.v === 'string' && GARBAGE.test(x.v))
      fail('garbage text', name, `${ref} = ${JSON.stringify(x.v).slice(0, 100)}`)
    if (typeof x.v === 'number' && !isFinite(x.v)) fail('non-finite number', name, `${ref} = ${x.v}`)
    // 3. Manual cells stay for the RM: never filled from a document (phase 1 rule), except
    //    the cells the business agreed CLIP may fill (_MANUAL_FILLED).
    if (m.manual && DOC_FROM(x.from) && !MANUAL_FILLED.has(ref))
      fail('manual cell filled from a document', name, `${ref} from ${x.from}`)
    // 4. Dropdowns start blank: no list cell is pre-selected from a document (phase 1).
    if (m.dropdown && DOC_FROM(x.from))
      fail('dropdown pre-selected from a document', name, `${ref} = ${x.v} from ${x.from}`)
  }

  // 5. What the reviewer sees is what the downloaded LA holds: every shown value inside the
  //    template's rows is written at its own address (held cells excepted).
  for (const [ref, x] of Object.entries(cells)) {
    if (x.error || blank(x.v)) continue
    const addr = ref.slice(ref.indexOf('!') + 1)
    const sheet = wb[x.sheet] || {}
    if (addr in sheet) continue
    if (locked(ref)) continue
    if (/^#(REF|N\/A|VALUE|DIV|NAME|NUM|NULL)/i.test(String(x.v))) continue
    const overflow =
      p.run(`(() => { const [k, a] = ${JSON.stringify([ref.split('!')[0], addr])}; const s = LA_SECTIONS.find(z => z.k === k);
      const c = secCells(s).find(z => z.addr === a); return !!(s.sh === 't' && c && c.row > s.r1); })()`)
    if (overflow) continue
    fail('shown but not written to the LA', name, `${ref} = ${JSON.stringify(x.v).slice(0, 60)}`)
  }

  // 6. Same case, same LA: loading twice, or with the documents in another order, gives
  //    the same cells.
  const again = newPage().load(c).cells()
  const shuffled = Object.assign({}, c, { extractions: Object.fromEntries(Object.entries(c.extractions).reverse()) })
  const reordered = newPage().load(shuffled).cells()
  for (const [ref, x] of Object.entries(cells)) {
    if (JSON.stringify(x) !== JSON.stringify(again[ref])) fail('not repeatable', name, ref)
    else if (JSON.stringify(x.v) !== JSON.stringify((reordered[ref] || {}).v))
      fail(
        'depends on document order',
        name,
        `${ref}: ${JSON.stringify(x.v).slice(0, 50)} vs ${JSON.stringify((reordered[ref] || {}).v).slice(0, 50)}`,
      )
  }
}
if (failures.length) {
  const by = {}
  for (const f of failures) {
    const k = f.split(' [')[0]
    ;(by[k] = by[k] || []).push(f)
  }
  for (const [k, xs] of Object.entries(by)) {
    console.error(`\nFAIL ${k}: ${xs.length}`)
    xs.slice(0, 12).forEach(x => console.error('  ' + x))
    if (xs.length > 12) console.error(`  ... and ${xs.length - 12} more`)
  }
  process.exit(1)
}
console.log(`ok - invariants hold on ${cases.length} case(s)`)
