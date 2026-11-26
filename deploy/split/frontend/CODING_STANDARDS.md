# Coding standards: how this repo follows the banking-web standard

The bank's standard ("Coding Standards — banking-web", sections 1-21) is written for the
banking-web React / TypeScript / Oxygen monorepo. This repo is the CLIP web app: one static
page with no build step. This page records, section by section, what is followed and
enforced, what does not apply to a page of this kind, and the known gaps. Keep it current
in the same PR as any change it describes.

**Enforced in CI** (`.github/workflows/test.yml`, run locally with the same commands):

| Check | Command | Standard |
|---|---|---|
| ESLint, recommended rules + Sonar-class errors, zero findings | `npm run lint` | 17 |
| Prettier on the test harness | `npm run format:check` | 17 |
| No card data, CVVs, keys, tokens or passwords in any tracked file | `node tests/security_scan.test.js` | 18 |
| All tests: golden LA cells, rule invariants, fuzzing, edits, coverage, accessibility | `npm test` | 15, 16 |
| Commit messages and PR title use `fix`, `feat`, `docs`, `ci` or `chore` | CI, on pull requests | 19 |

## Section by section

| # | Section | Status | Notes |
|---|---|---|---|
| 1 | Tech stack | Not applicable (phase 1) | Plain HTML / JS page, no React, Vite or Nx. A rebuild on the banking-web stack is a phase-2 decision; the LA rules move to a shared module first (see the README). |
| 2 | Architecture and dependency flow | Partly | One page, one backend API. `.github/` is owned by DevOps: the workflow here is a proposal for DevOps to adopt or replace. |
| 3 | Feature folder structure | Not applicable | Single page. Tests follow `tests/<name>.test.js`; the harness lives in `tests/harness/`. |
| 4 | Imports | Not applicable | No modules in the page. Tests use Node built-ins only. |
| 5 | TypeScript and naming | Partly | JavaScript, not TypeScript. Constants are `UPPER_SNAKE_CASE`, functions camelCase; data at boundaries is narrowed by hand (see 11). |
| 6 | Presentational / container split | Not applicable | No components. |
| 7 | React | Not applicable | No React. Loading regions carry `aria-busy` (see 15). |
| 8 | Oxygen | Gap | Oxygen is a React library; not used. The RAKBANK logo and colours are applied (UAT 22 Nov). |
| 9 | Tailwind and tokens | Partly | No Tailwind. Colours are CSS custom properties (tokens) defined once and reused. |
| 10 | Forms and validation | Partly | No react-hook-form / zod. Reviewer edits go through one save path (`putEdit`), tested on every kind of cell by `harness_edits.test.js`. Field-level validation is per cell type, not schema-driven. |
| 11 | State and API | Partly | All calls go through one transport (`apiFetch` / `apiJsonReq`, with retries and error mapping). Responses are read defensively: the harness feeds the rules empty, half-empty and random reads and requires no cell to throw or show "undefined" / "NaN" (`harness_invariants.test.js`). |
| 12 | Error handling | Partly | API calls retry gateway errors and name the HTTP status on failure; a save the server rejects says the entry is held locally. Not every screen has been reviewed for loading / empty / error states against the mobile split. |
| 13 | i18n (EN + AR) | Gap | English only. Arabic / RTL is not in the phase-1 scope; it needs the bank's translation keys. |
| 14 | Static assets | Follows | Logos are inlined; no `/assets/...` string URLs. |
| 15 | Accessibility | Follows | Semantic controls, labelled inputs, keyboard editing with visible focus, `aria-busy` loading regions (UAT 22 Nov). Tested in `uat_standards_22nov.test.js`. |
| 16 | Testing | Follows (Node instead of Vitest) | Tests run the page's real code. Golden test of every LA cell per scenario, invariants over random cases, edits / undo / uploads, rule coverage report. Assertions check LA values and rules, never UI copy. See TESTING.md. |
| 17 | Linting, formatting, SonarCloud | Partly | ESLint is clean with zero findings and no `eslint-disable` anywhere. Prettier (style matching the standard's examples: no semicolons, single quotes, trailing commas) runs on the test harness; the page itself is not reformatted, because that would rewrite all 29,000 lines. SonarCloud needs DevOps to connect the repo. |
| 18 | Security | Follows | No card numbers (not even made-up ones that pass the card checksum), CVVs, secrets or credentials in any file, enforced by `security_scan.test.js`. No account data in console logs (`uat_standards_22nov.test.js`). Test data is made up. |
| 19 | Git, commits, PRs | Follows | Conventional Commits with `fix`, `feat`, `docs`, `ci`, `chore` only, checked in CI. Work lands through pull requests, not pushes to `main`. |
| 20 | Commands | Follows | `npm test`, `npm run lint`, `npm run format:check`. |
| 21 | PR checklist | Partly | The items that apply: tests updated, lint green, no card data / secrets / personal data, allowed PR title type. |

## Lint choices, stated

- `no-empty` allows an empty `catch`: in this code it means "best effort, ignore the failure".
  Every other empty block is an error.
- `no-unused-vars` ignores unused caught errors and parameters named `_x` (kept so a call
  signature stays readable). Every other unused name is an error.
- Functions called only from HTML strings (`onclick="..."`) are listed in the page's
  `/* exported */` comment, ESLint's documented mechanism for globals used from markup.
  Add a new handler there.
