"""PII minimisation before anything reaches the LLM.

Names/emails/phones/ID numbers aren't needed for reasoning, so they're
replaced by typed placeholders. (Production adds Azure AI Language PII
detection for free text; the regexes below are the deterministic floor.)
"""
from __future__ import annotations

import re
from typing import Any

PATTERNS = [
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("CARD", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
    ("AADHAAR", re.compile(r"\b[2-9]\d{3}\s?\d{4}\s?\d{4}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("PHONE", re.compile(r"(?<![\w-])(?:\+91[ -]?|0)?[6-9]\d{4}[ ]?\d{5}(?![\w-])|\+[1-9]\d{7,14}\b")),
]
DROP_KEYS = {"email", "phone", "full_name", "name", "address", "doc_number", "password", "mfa_secret"}


def redact_text(text: str) -> tuple[str, int]:
    n = 0
    for label, rx in PATTERNS:
        text, k = rx.subn(f"[{label}]", text)
        n += k
    return text, n


def redact(obj: Any) -> tuple[Any, int]:
    """Recursively drop direct identifiers and mask PII patterns in strings."""
    if isinstance(obj, dict):
        out, n = {}, 0
        for k, v in obj.items():
            if k.lower() in DROP_KEYS:
                n += 1
                continue
            out[k], c = redact(v)
            n += c
        return out, n
    if isinstance(obj, list):
        res = [redact(v) for v in obj]
        return [r[0] for r in res], sum(r[1] for r in res)
    if isinstance(obj, str):
        return redact_text(obj)
    return obj, 0


def contains_pii(text: str) -> bool:
    return any(rx.search(text) for _, rx in PATTERNS)
