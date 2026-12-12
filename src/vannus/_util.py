"""Small shared helpers: canonical JSON, hashing, time."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any


def canonical_json(obj: Any) -> str:
    """Sorted keys, no whitespace, UTF-8 (non-ASCII kept as is)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def utc_now(now: datetime | None = None) -> datetime:
    """Return ``now`` (or the current time) as a naive UTC datetime, the form
    DuckDB ``TIMESTAMP`` columns store."""
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is not None:
        now = now.astimezone(timezone.utc).replace(tzinfo=None)
    return now


def iso(ts: datetime | None) -> str | None:
    """ISO 8601 UTC string with a trailing Z, or None."""
    if ts is None:
        return None
    if ts.tzinfo is not None:
        ts = ts.astimezone(timezone.utc).replace(tzinfo=None)
    return ts.isoformat(timespec="seconds") + "Z"


def fact_id_for(about: list[str], predicate: str, value: str, qualifiers: dict, domain: str) -> str:
    """``fact:`` + first 16 hex of SHA-256 over the canonical JSON of the
    identifying fields (DESIGN §7.7, Ids)."""
    payload = {
        "about": sorted(about),
        "predicate": predicate,
        "value": value,
        "qualifiers": qualifiers or {},
        "domain": domain,
    }
    return "fact:" + sha256_hex(canonical_json(payload))[:16]


def loads(text: str | None, default: Any = None) -> Any:
    if text is None:
        return default
    return json.loads(text)
