"""Redaction of free text before storage (DESIGN §3, §7.5).

``redact(text)`` replaces secrets (tokens, keys, connection strings),
e-mail addresses, phone numbers and person references with
``[redacted:<kind>]`` and reports how many it replaced. Kinds are
``email``, ``phone``, ``person`` and ``secret``. The patterns are
heuristics: they are tuned to miss nothing the phase-1 tests plant and to
leave node ids, SQL and numbers alone; they are not a guarantee.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Order matters: connection strings and tokens before e-mail addresses,
# because a URL with credentials contains an '@'.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # URL with credentials: scheme://user:password@host...
    ("secret", re.compile(r"\b[A-Za-z][A-Za-z0-9+.\-]*://[^\s/:@'\"]+:[^\s@'\"]+@[^\s'\"]+")),
    # JDBC/ODBC URLs (may carry tokens in properties)
    ("secret", re.compile(r"\bjdbc:[A-Za-z0-9]+:[^\s'\"]+", re.I)),
    # ADO/ODBC-style key=value; strings with a credential key
    ("secret", re.compile(
        r"(?:\b[A-Za-z][A-Za-z0-9_]*(?: (?:Source|ID|Id|Catalog))?=[^;\r\n]*;)+"
        r"[^;\r\n]*?\b(?:Password|Pwd|PWD|Token|AccessToken|Secret)=[^;\s]*;?"
        r"(?:[A-Za-z][A-Za-z0-9_]*(?: (?:Source|ID|Id|Catalog))?=[^;\r\n]*;?)*",
        re.I)),
    # GitHub tokens
    ("secret", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b")),
    ("secret", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    # Databricks personal access tokens
    ("secret", re.compile(r"\bdapi[0-9a-fA-F]{16,}(?:-\d+)?\b")),
    # Other common key shapes
    ("secret", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("secret", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("secret", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")),
    ("secret", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b")),
    ("secret", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    # key=value / key: value credentials in prose
    ("secret", re.compile(r"(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|bearer)\b\s*[=:]\s*\S+")),
    ("secret", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{16,}")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    ("phone", re.compile(r"(?<![\w+])\+\d{1,3}[\s.\-]?(?:\(\d{1,4}\)[\s.\-]?)?\d{2,4}(?:[\s.\-]?\d{2,4}){1,4}(?![\w])")),
    ("phone", re.compile(r"(?<![\w])\(\d{3}\)\s?\d{3}[\s.\-]\d{4}(?![\w])|(?<![\w\-])\d{3}[.\-]\d{3}[.\-]\d{4}(?![\w\-])")),
    ("person", re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr|Prof)\.?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?")),
    ("person", re.compile(r"(?<![\w.])@[A-Za-z][A-Za-z0-9_\-]{2,}\b")),
]

KINDS = ("email", "phone", "person", "secret")


@dataclass(frozen=True)
class Redacted:
    text: str
    count: int
    kinds: list[str] = field(default_factory=list)


def redact(text: str) -> Redacted:
    if not isinstance(text, str) or not text:
        return Redacted(text if isinstance(text, str) else "", 0, [])
    count = 0
    kinds: set[str] = set()
    out = text
    for kind, pat in _PATTERNS:
        out, n = pat.subn(f"[redacted:{kind}]", out)
        if n:
            count += n
            kinds.add(kind)
    return Redacted(out, count, sorted(kinds))


def redact_obj(obj):
    """Redact every string inside a JSON-like value. Returns (value, count)."""
    if isinstance(obj, str):
        r = redact(obj)
        return r.text, r.count
    if isinstance(obj, list):
        total = 0
        out = []
        for v in obj:
            v2, n = redact_obj(v)
            out.append(v2)
            total += n
        return out, total
    if isinstance(obj, dict):
        total = 0
        out = {}
        for k, v in obj.items():
            v2, n = redact_obj(v)
            out[k] = v2
            total += n
        return out, total
    return obj, 0


__all__ = ["Redacted", "redact", "redact_obj", "KINDS"]
