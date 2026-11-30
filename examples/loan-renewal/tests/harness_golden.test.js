// Golden test: every LA cell of every scenario, and what the downloaded LA would hold.
//
// Each scenario in tests/fixtures/scenarios is loaded into the page and every one of the
// ~2,200 LA cells is read (value and where it came from), plus the workbook values the
// download writes. Any difference from tests/golden/<scenario>.json fails, listing the
// cells that changed. When a change is intended, accept it and commit the golden diff:
//
//   UPDATE_GOLDEN=1 node tests/harness_golden.test.js
//
// node tests/harness_golden.test.js
const fs = require('fs'),
  path = require('path'),
  assert = require('assert')
const { newPage } = require('./harness/page')

const FIX = path.join(__dirname, 'fixtures', 'scenarios'),
  GOLD = path.join(__dirname, 'golden')
const UPDATE = !!process.env.UPDATE_GOLDEN
const only = process.argv.slice(2)

function snapshot(c) {
  const p = newPage().load(c)
  const cells = {}
  for (const [ref, x] of Object.entries(p.cells())) {
    if (x.error) {
      cells[ref] = { error: x.error }
      continue
    }
    if (x.v == null || x.v === '') continue
    cells[ref] = x.from ? { v: x.v, from: x.from } : { v: x.v }
  }
  const dl = p.download()
  delete dl.held
  // 'download' is the payload the Download button sends; the backend's workbook test
  // fills the template from these files.
  return { cells, download: dl }
}
const show = v => JSON.stringify(v === undefined ? null : v).slice(0, 90)

function diff(a, b, prefix, out) {
  const keys = new Set([...Object.keys(a || {}), ...Object.keys(b || {})])
  for (const k of [...keys].sort()) {
    const x = (a || {})[k],
      y = (b || {})[k]
    if (JSON.stringify(x) === JSON.stringify(y)) continue
    if (x && y && typeof x === 'object' && typeof y === 'object' && !('v' in x) && !('v' in y))
      diff(x, y, prefix + k + '.', out)
    else out.push(`${prefix}${k}: ${show(x)}  ->  ${show(y)}`)
  }
  return out
}

fs.mkdirSync(GOLD, { recursive: true })
let failed = 0,
  n = 0,
  written = 0
for (const f of fs
  .readdirSync(FIX)
  .filter(x => x.endsWith('.json'))
  .sort()) {
  const name = f.replace(/\.json$/, '')
  if (only.length && !only.includes(name)) continue
  n++
  const snap = snapshot(JSON.parse(fs.readFileSync(path.join(FIX, f), 'utf8')))
  const errors = Object.entries(snap.cells).filter(([, x]) => x.error)
  assert.strictEqual(
    errors.length,
    0,
    `${name}: cells threw - ${errors
      .slice(0, 3)
      .map(e => e[0] + ' ' + e[1].error)
      .join('; ')}`,
  )
  const gf = path.join(GOLD, name + '.json')
  if (UPDATE || !fs.existsSync(gf)) {
    fs.writeFileSync(gf, JSON.stringify(snap, null, 1) + '\n')
    written++
    continue
  }
  const want = JSON.parse(fs.readFileSync(gf, 'utf8'))
  const d = diff(want, snap, '', [])
  if (d.length) {
    failed++
    console.error(`\nFAIL ${name}: ${d.length} difference(s) from tests/golden/${name}.json (old -> new)`)
    d.slice(0, 40).forEach(l => console.error('  ' + l))
    if (d.length > 40) console.error(`  ... and ${d.length - 40} more`)
  } else {
    console.log(`ok - ${name}: ${Object.keys(snap.cells).length} cells match`)
  }
}
if (written) console.log(`wrote ${written} golden file(s) - review and commit them`)
if (failed) {
  console.error(
    `\n${failed} of ${n} scenario(s) changed. If intended: UPDATE_GOLDEN=1 node tests/harness_golden.test.js`,
  )
  process.exit(1)
}
console.log(`ok - golden: ${n} scenario(s)`)
