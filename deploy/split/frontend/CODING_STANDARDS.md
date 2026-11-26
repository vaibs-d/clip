# Coding standards

This repo follows the RAKBANK banking-web coding standards. Keep this page current in the
same PR as any change it describes.

## Enforced in CI

`.github/workflows/test.yml` runs these on every push and pull request; run the same commands
locally before opening a PR.

| Check | Command | Standard |
|---|---|---|
| ESLint (recommended rules, Sonar-class errors), zero findings | `npm run lint` | 17 |
| Prettier on the test harness | `npm run format:check` | 17 |
| No card data, CVVs, keys, tokens or passwords in any tracked file | `node tests/security_scan.test.js` | 18 |
| All tests: golden LA cells, rule invariants, fuzzing, reviewer edits, coverage, accessibility | `npm test` | 15, 16 |
| Commit messages and PR title use `fix`, `feat`, `docs`, `ci` or `chore` | CI, on pull requests | 19 |

## How each standard is met

| # | Standard | How |
|---|---|---|
| 5 | Naming | Constants `UPPER_SNAKE_CASE`, functions camelCase, tests `<name>.test.js`. |
| 9 | Design tokens | Colours are CSS custom properties defined once and reused; RAKBANK logo and colours applied. |
| 11 | Data at boundaries | All calls go through one transport (`apiFetch` / `apiJsonReq`) with retries and error mapping. The harness feeds the rules empty, half-empty and random reads and requires that no cell throws or shows "undefined" / "NaN" (`harness_invariants.test.js`). |
| 12 | Error handling | Gateway errors are retried and a failure names its HTTP status; a save the server rejects tells the reviewer the entry is held locally. |
| 14 | Static assets | Logos are inlined; no `/assets/...` string URLs. |
| 15 | Accessibility | Semantic controls, labelled inputs, keyboard editing with visible focus, `aria-busy` loading regions. Tested in `uat_standards_22nov.test.js`. |
| 16 | Testing | Tests run the page's real code: a golden test of every LA cell per scenario, invariants over random cases, edits / undo / uploads, and a rule coverage report. Assertions check LA values and rules, never UI copy. See TESTING.md. |
| 17 | Linting and formatting | ESLint clean with no `eslint-disable` anywhere; Prettier (no semicolons, single quotes, trailing commas) on the test harness. |
| 18 | Security | No card numbers (not even made-up ones that pass the card checksum), CVVs, secrets or credentials in any file, enforced by `security_scan.test.js`. No account data in console logs (`uat_standards_22nov.test.js`). All test data is made up. |
| 19 | Git, commits, PRs | Conventional Commits with `fix`, `feat`, `docs`, `ci`, `chore` only, checked in CI. Work lands through pull requests. |
| 20 | Commands | `npm test`, `npm run lint`, `npm run format:check`. |
| 21 | PR checklist | Tests added or updated, lint and format green, no card data / secrets / personal data, allowed PR title type. |

## Lint settings

- `no-empty` allows an empty `catch`: in this code it means "best effort, ignore the failure".
  Every other empty block is an error.
- `no-unused-vars` ignores unused caught errors and parameters named `_x` (kept so a call
  signature stays readable). Every other unused name is an error.
- Functions called only from HTML strings (`onclick="..."`) are listed in the page's
  `/* exported */` comment, ESLint's documented mechanism for globals used from markup.
  Add a new handler there.
