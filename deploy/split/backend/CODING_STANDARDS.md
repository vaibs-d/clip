# Coding standards: how this repo follows the banking-web standard

The bank's standard ("Coding Standards — banking-web", sections 1-21) is written for the
React / TypeScript web monorepo; most of it is about the browser app (see the frontend repo's
CODING_STANDARDS.md). For this Python backend the sections that carry over are security,
testing, linting, error handling, data at trust boundaries and git. This page records what
is followed and enforced, and the known gaps. Keep it current in the same PR as any change
it describes.

**Enforced in CI** (`.github/workflows/test.yml`):

| Check | Command | Standard |
|---|---|---|
| Ruff lint (syntax errors, undefined names, unused imports / variables, repeated keys), zero findings | `ruff check .` | 17 |
| No card data, CVVs, keys, tokens or passwords in any tracked file | `pytest app/tests/test_security_scan.py` | 18 |
| LA app tests, including the downloaded workbook against the frontend's golden scenarios and the schema contract | `cd app && pytest -q tests` | 16 |
| Runtime tests | `pytest -q tests` | 16 |
| Commit messages and PR title use `fix`, `feat`, `docs`, `ci` or `chore` | CI, on pull requests | 19 |

## The sections that apply

| # | Section | Status | Notes |
|---|---|---|---|
| 2 | Architecture | Partly | One image, two ECS services (API, worker); the frontend is a separate repo, pinned by `FRONTEND_REF`. `.github/` is owned by DevOps: the workflow here is a proposal for DevOps to adopt or replace. |
| 11 | Data at trust boundaries | Follows | Extraction output is checked against fixed per-document schemas (`EXTRACTION_SCHEMAS`), and the frontend's copy is kept identical by `test_schema_contract.py`. Extracted values are checked against the source text (grounding) before use. |
| 12 | Error handling | Partly | Workbook writing reports every cell it skipped and why (checked in `test_workbook_scenarios.py`); job failures are recorded on the run. Not reviewed end to end against the mobile error split. |
| 16 | Testing | Follows (pytest) | One test file per feature or UAT item; the workbook writer is tested against every frontend golden scenario. Tests that need the bank's template skip, and say so, where it is absent. |
| 17 | Linting, formatting, SonarCloud | Partly | Ruff with zero findings; no inline suppressions. One file-level exception is recorded in `ruff.toml` with its reason. Formatting is not enforced yet: running a formatter over the codebase would touch about 150 files at once and should be its own PR. SonarCloud needs DevOps to connect the repo. |
| 18 | Security | Follows | No card numbers (not even made-up ones that pass the card checksum), CVVs, secrets or credentials in any tracked file, enforced by `test_security_scan.py`. Fake credentials in tests say they are fake (`test-password-123`). Secrets come from environment variables / Secrets Manager. The app's `print` / logger calls were checked on 26 Nov: none prints a name, CIF or account number; the runtime's structured logs were not reviewed line by line. Customer data never enters the repo (`test_no_customer_data.py`). |
| 19 | Git, commits, PRs | Follows | Conventional Commits with `fix`, `feat`, `docs`, `ci`, `chore` only, checked in CI. Work lands through pull requests. |
| 1, 3-10, 13-15 | React, TypeScript, Oxygen, Tailwind, i18n, accessibility, assets | Not applicable | Browser-side sections; see the frontend repo. |

## Known gaps

- Code formatting (a single formatter pass, then enforced in CI) - its own PR.
- Four runtime tests already failing before the split (listed in TESTING.md) are deselected in CI until fixed.
- SonarCloud and branch protection on `main` need DevOps / the repo owner.
