// UAT 24 Nov (Pradeep's screen): with Windows / the browser set to dark, low and medium
// confidence cells turned dark maroon / brown while the rest of the page stayed light, and
// their dark text could not be read. The page has no dark theme, so these colours do not
// switch either.   node tests/uat_conf_colours_24nov.test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
for(const m of html.matchAll(/@media\s*\(prefers-color-scheme:\s*dark\)\s*\{([^@]*?)\}\s*\}/g))
  assert.ok(!/xconf-|\.fcf\./.test(m[1]), 'a dark-mode rule recolours confidence cells: ' + m[0].slice(0, 120));
assert.ok(/\.xc\.xconf-low\{background-color:#f4a7a0/.test(html), 'the light low colour is kept');
console.log('uat_conf_colours ok');
