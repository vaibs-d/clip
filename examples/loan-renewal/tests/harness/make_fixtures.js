// Writes every scenario's made-up case to tests/fixtures/scenarios/<name>.json.
//   node tests/harness/make_fixtures.js            # all scenarios that have no file yet
//   node tests/harness/make_fixtures.js --force    # rewrite all (then review the golden diff)
//   node tests/harness/make_fixtures.js NAME ...   # just these
const fs = require('fs'),
  path = require('path')
const { SCENARIOS } = require('./scenarios')
const DIR = path.join(__dirname, '..', 'fixtures', 'scenarios')
fs.mkdirSync(DIR, { recursive: true })
const args = process.argv.slice(2),
  force = args.includes('--force'),
  names = args.filter(a => !a.startsWith('--'))
for (const [name, make] of Object.entries(SCENARIOS)) {
  if (names.length && !names.includes(name)) continue
  const out = path.join(DIR, name + '.json')
  if (fs.existsSync(out) && !force && !names.length) continue
  fs.writeFileSync(out, JSON.stringify(make(), null, 1) + '\n')
  console.log('wrote', path.relative(process.cwd(), out))
}
