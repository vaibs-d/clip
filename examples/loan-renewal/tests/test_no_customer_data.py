"""Bank coding standard 18: no personal or account data in code, tests, fixtures or docs.

Customer packs, live reports and log dumps live in ~/code/clip-uat-data, never here.
Fixtures use made-up names, CIFs and accounts. This scans every tracked text file for
the shapes real data takes, so a pasted report or a copied statement fails the suite
before it is committed."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXT = (".py", ".js", ".html", ".md", ".json", ".yaml", ".yml", ".txt", ".csv", ".toml")
# Made-up IBANs the fixtures use; anything else shaped like a UAE IBAN is a real account.
FAKE_IBANS = {"AE070331234567890123456", "AE030331111222233334444", "AE840331555566667777888"}


def _tracked():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / p for p in out.splitlines() if p]


def _texts():
    for p in _tracked():
        if p.suffix.lower() in TEXT and p.is_file():
            yield p, p.read_text(encoding="utf-8", errors="ignore")


def test_no_real_ibans():
    bad = [(p.name, m) for p, s in _texts() for m in re.findall(r"\bAE\d{21}\b", s) if m not in FAKE_IBANS]
    assert not bad, f"UAE IBANs in tracked files (use a made-up one): {bad[:5]}"


def test_no_emirates_ids():
    bad = [p.name for p, s in _texts() if re.search(r"\b784-\d{4}-\d{7}-\d\b", s)]
    assert not bad, f"Emirates ID numbers in tracked files: {bad}"


def test_no_customer_report_files():
    pat = re.compile(r"(REPORT_.*CIF\d|^LIVE_REPORT_|^live_app.*\.html$)", re.I)
    bad = [p.name for p in _tracked() if pat.search(p.name)]
    assert not bad, f"customer reports belong in clip-uat-data: {bad}"


def test_samples_are_the_made_up_demo_only():
    # web/samples holds the synthetic TWC demo and tiny placeholders, never a customer pack.
    bad = [str(p.relative_to(ROOT)) for p in _tracked()
           if "web/samples/" in p.as_posix() and "twc_demo" not in p.as_posix() and p.stat().st_size > 4096]
    assert not bad, f"customer documents under web/samples: {bad}"
