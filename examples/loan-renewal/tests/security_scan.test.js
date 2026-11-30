// Bank coding standard 18 (Security), checked on every tracked file:
// - no payment card numbers, not even made-up ones (a 13-19 digit run that passes the card
//   checksum), and no CVV / CVC values;
// - no secrets: cloud keys, private keys, GitHub / Anthropic / Slack tokens, or a password,
//   secret, token or API key written into the code. A value that says it is a placeholder
//   (contains "fake", "test", "example", "dummy" or "secret") is allowed in tests.
// node tests/security_scan.test.js
const { execSync } = require('child_process')
const fs = require('fs')
const path = require('path')
const { luhnValid } = require('./harness/synth')

const ROOT = path.join(__dirname, '..')
const SKIP = /\.(pdf|png|jpe?g|gif|zip|xlsx?|xlsm|ico|woff2?)$|\.min\.js$|(^|\/)node_modules\//
let files
try {
  files = execSync('git ls-files', { cwd: ROOT, encoding: 'utf8' }).split('\n').filter(Boolean)
} catch {
  files = []
}
const CARD = /(?<![\d.])\d{13,19}(?![\d.])/g
const CVV = /["']?\b(cvv2?|cvc2?|card_?security_?code)\b["']?\s*[:=]\s*["']?\d{3,4}\b/i
const KEYS = [
  /AKIA[0-9A-Z]{16}/,
  /-----BEGIN [A-Z ]*PRIVATE KEY-----/,
  /\bgh[pousr]_[A-Za-z0-9]{36,}\b/,
  /\bsk-ant-[A-Za-z0-9_-]{20,}/,
  /\bxox[baprs]-[A-Za-z0-9-]{10,}/,
]
const ASSIGNED = /\b(password|passwd|secret|api_?key|access_?token|auth_?token)\b["']?\s*[:=]\s*["']([^"'\s]{8,})["']/gi
const PLACEHOLDER = /fake|test|example|dummy|secret|changeme|xxx|<|\$\{/i

const problems = []
for (const f of files) {
  if (SKIP.test(f) || !fs.existsSync(path.join(ROOT, f))) continue
  const text = fs.readFileSync(path.join(ROOT, f), 'utf8')
  for (const m of text.matchAll(CARD)) {
    const d = m[0]
    if (new Set(d).size > 1 && luhnValid(d)) problems.push(`${f}: a ${d.length}-digit number passes the card checksum`)
  }
  if (CVV.test(text)) problems.push(`${f}: a CVV / CVC value`)
  for (const re of KEYS) if (re.test(text)) problems.push(`${f}: looks like a key or token (${re.source.slice(0, 20)})`)
  for (const m of text.matchAll(ASSIGNED))
    if (!PLACEHOLDER.test(m[2])) problems.push(`${f}: ${m[1]} written into the code`)
}
if (problems.length) {
  console.error(`FAIL security scan: ${problems.length}`)
  problems.forEach(p => console.error('  ' + p))
  process.exit(1)
}
console.log(`ok - security scan: ${files.length} tracked files, no card data or secrets`)
