"""CPU-bound document work, importable in a child process.

Classification and extraction LOOK like IO jobs - most of their wall-clock is a
Bedrock call - but the preprocessing in front of that call (CCITT fax decode,
pypdf parsing, whole-page rasterisation) is pure-Python CPU work. Run on
threads, all of it shares one GIL: the 2026-10-10 stress test (144 concurrent
classify jobs, RYA_JOBS_CONCURRENCY=16) pegged every worker at exactly one core
for two hours with ZERO Bedrock invocations - sixteen threads each decoding a
scan at 1/16th speed, none of them ever reaching the model.

This module is the other half of the fix: `agent._cpu_call` runs these
functions in a small process pool, so the job threads stay what they were
assumed to be - IO-bound - and heavy decodes use the other seven cores instead
of stealing the one. Everything here takes and returns plain picklable values
(bytes, str, dict, list), because it crosses a process boundary.

Keep this module import-light: every pool worker imports it at spawn.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import docprep   # noqa: E402
import pdfscan   # noqa: E402


def prepare(name, fmt, data):
    """docprep.prepare, in a child process. Same contract: (doc|None, images, note)."""
    return docprep.prepare(name, fmt, data)


def page_images(data, cap, max_bytes=None):
    """pdfscan page extraction, in a child process.

    Returns pdfscan.page_images' dict, or None when the PDF holds no page-sized
    rasters (the caller's cheap pre-test, folded in here so the whole PDF makes
    the crossing once, not twice).
    """
    if not pdfscan.page_count_imaged(data):
        return None
    return pdfscan.page_images(data, cap=cap or pdfscan.IMAGE_CAP,
                               max_bytes=max_bytes or pdfscan.MAX_BYTES)
