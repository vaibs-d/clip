# Coding standards

This repo follows the RAKBANK banking-web coding standards that apply to a Python backend:
security, testing, linting, error handling, data at trust boundaries and git. The
browser-side standards are met in the frontend repo. Keep this page current in the same PR
as any change it describes.

## Enforced in CI

`.github/workflows/test.yml` runs these on every push and pull request.

| Check | Command | Standard |
|---|---|---|
| Ruff lint (syntax errors, undefined names, unused imports / variables, repeated keys), zero findings | `ruff check .` | 17 |
| No card data, CVVs, keys, tokens or passwords in any tracked file | `pytest app/tests/test_security_scan.py` | 18 |
| LA app tests, including the downloaded workbook against the frontend's golden scenarios and the schema contract | `cd app && pytest -q tests` | 16 |
| Runtime tests | `pytest -q tests` | 16 |
| Commit messages and PR title use `fix`, `feat`, `docs`, `ci` or `chore` | CI, on pull requests | 19 |

## How each standard is met

| # | Standard | How |
|---|---|---|
| 2 | Architecture | One image, two ECS services (API, worker); the frontend is its own repo, pinned by `FRONTEND_REF`. |
| 11 | Data at trust boundaries | Extraction output follows fixed per-document schemas (`EXTRACTION_SCHEMAS`); the frontend's copy is kept identical by `test_schema_contract.py`. Extracted values are checked against the source text (grounding) before use. |
| 12 | Error handling | Job failures are recorded on the run with their reason; workbook writing reports every cell it skipped and why (checked in `test_workbook_scenarios.py`). |
| 16 | Testing | One test file per feature or UAT item; the workbook writer is tested against every frontend golden scenario. Tests that need the bank's template skip, and say so, where it is absent. |
| 17 | Linting | Ruff with zero findings and no inline suppressions; `ruff.toml` holds the settings. |
| 18 | Security | No card numbers (not even made-up ones that pass the card checksum), CVVs, secrets or credentials in any tracked file, enforced by `test_security_scan.py`. Fake credentials in tests say they are fake (`test-password-123`). Secrets come from environment variables / Secrets Manager. Customer data never enters the repo (`test_no_customer_data.py`). |
| 19 | Git, commits, PRs | Conventional Commits with `fix`, `feat`, `docs`, `ci`, `chore` only, checked in CI. Work lands through pull requests. |
