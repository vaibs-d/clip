"""Bank coding standard 18 (Security), checked on every file tracked in this repository.

- No payment card numbers, not even made-up ones: a 13-19 digit run that passes the card
  checksum (Luhn). No CVV / CVC values.
- No secrets: cloud keys, private keys, GitHub / Anthropic / Slack tokens, or a password,
  secret, token or API key written into the code. A value that says it is a placeholder
  (contains "fake", "test", "example", "dummy" or "secret") is allowed in tests.
The frontend repo runs the same rules (tests/security_scan.test.js).
"""
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKIP = re.compile(r"\.(pdf|png|jpe?g|gif|zip|xlsx?|xlsm|ico|woff2?|pyc)$|\.min\.js$|(^|/)node_modules/")
CARD = re.compile(r"(?<![\d.])\d{13,19}(?![\d.])")
CVV = re.compile(r"""["']?\b(cvv2?|cvc2?|card_?security_?code)\b["']?\s*[:=]\s*["']?\d{3,4}\b""", re.I)
KEYS = [re.compile(p) for p in (r"AKIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
                                r"\bgh[pousr]_[A-Za-z0-9]{36,}\b", r"\bsk-ant-[A-Za-z0-9_-]{20,}",
                                r"\bxox[baprs]-[A-Za-z0-9-]{10,}")]
ASSIGNED = re.compile(r"""\b(password|passwd|secret|api_?key|access_?token|auth_?token)\b["']?\s*[:=]\s*["']([^"'\s]{8,})["']""", re.I)
PLACEHOLDER = re.compile(r"fake|test|example|dummy|secret|changeme|xxx|<|\$\{|\{", re.I)


def luhn(digits):
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
    return total % 10 == 0


def tracked():
    root = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], cwd=HERE, text=True).strip())
    names = subprocess.check_output(["git", "ls-files"], cwd=root, text=True).splitlines()
    return root, [n for n in names if not SKIP.search(n) and (root / n).is_file()]


def test_no_card_data_or_secrets():
    root, names = tracked()
    problems = []
    for n in names:
        text = (root / n).read_text(encoding="utf-8", errors="ignore")
        for m in CARD.finditer(text):
            if len(set(m.group())) > 1 and luhn(m.group()):
                problems.append(f"{n}: a {len(m.group())}-digit number passes the card checksum")
        if CVV.search(text):
            problems.append(f"{n}: a CVV / CVC value")
        problems += [f"{n}: looks like a key or token" for k in KEYS if k.search(text)]
        problems += [f"{n}: {m.group(1)} written into the code" for m in ASSIGNED.finditer(text)
                     if not PLACEHOLDER.search(m.group(2))]
    assert not problems, "\n".join(problems[:40])
