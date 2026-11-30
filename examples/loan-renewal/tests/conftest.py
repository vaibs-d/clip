"""Test collection rules.

The bank's LA template (data/la-template.xlsx) is not in git. Test modules that read it at
import are skipped, with a note, where it is absent (public CI), instead of failing to collect.
Set LA_TEMPLATE_PATH or place the file to run them.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = Path(os.environ.get("LA_TEMPLATE_PATH") or ROOT / "data" / "la-template.xlsx")
PAGE = ROOT / "web" / "index.html"
_skipped = []
_no_page = []


def pytest_ignore_collect(collection_path, config):
    p = Path(str(collection_path))
    if p.suffix != ".py" or not p.name.startswith("test_"):
        return None
    # In the backend repo the page is fetched from the frontend; without it, tests that
    # read the page are skipped (named at the end) rather than failing.
    if not PAGE.exists():
        try:
            if '"web" / "index.html"' in p.read_text(encoding="utf-8"):
                _no_page.append(p.name)
                return True
        except OSError:
            pass
    if TEMPLATE.exists():
        return None
    if p.name == "test_workbook_scenarios.py":
        return None                      # skips itself, with a reason
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return None
    if "la-template.xlsx" in text:
        _skipped.append(p.name)
        return True
    return None


def pytest_terminal_summary(terminalreporter):
    if _no_page:
        terminalreporter.write_line(
            f"{len(_no_page)} test file(s) not run: they need the frontend page (scripts/fetch_frontend.sh): "
            f"{', '.join(sorted(_no_page))}")
    if _skipped:
        terminalreporter.write_line(
            f"{len(_skipped)} test file(s) not run: they need the bank's LA template "
            f"(data/la-template.xlsx, not in git): {', '.join(sorted(_skipped))}")
