"""The proposal bundle (DESIGN §7.5): exact schema, digest and fact ids.

```json
{"bundle_version": 1, "base_release_id": "string",
 "facts": [{"about": [...], "predicate": "...", "value": "...", "qualifiers": {"metric": "..."},
            "domain": "...", "statement": "1..300", "check_sql": "string or null",
            "evidence": [{"source_system": "note|receipt", "source_ref": "..."}]}]}
```

Unknown or missing keys raise ``ValidationError``. ``fact_id`` is not part of
the bundle; it is recomputed from each fact whenever a bundle is stored. The
digest is SHA-256 (hex) over the canonical JSON of the whole bundle.
"""

from __future__ import annotations

import copy
from typing import Any

from vannus._util import canonical_json, sha256_hex
from vannus.errors import ValidationError
from vannus.loop.facts import fact_id

BUNDLE_KEYS = {"bundle_version", "base_release_id", "facts"}
FACT_KEYS = {"about", "predicate", "value", "qualifiers", "domain", "statement", "check_sql", "evidence"}
EVIDENCE_KEYS = {"source_system", "source_ref"}
EVIDENCE_SOURCES = ("note", "receipt", "answer")  # answer: a gap answered by a person (phase 1c)
QUALIFIER_KEYS = ("metric", "alias")             # alias: value_alias only (phase 1c)


def _keys(obj: Any, expected: set[str], where: str) -> None:
    if not isinstance(obj, dict):
        raise ValidationError(f"{where} must be an object")
    missing, unknown = expected - set(obj), set(obj) - expected
    if missing or unknown:
        raise ValidationError(f"{where}: missing {sorted(missing)}, unknown {sorted(unknown)}")


def validate_bundle(bundle: Any) -> dict:
    """Check the schema and return a normalised deep copy (``about`` sorted)."""
    _keys(bundle, BUNDLE_KEYS, "bundle")
    b = copy.deepcopy(bundle)
    if isinstance(b["bundle_version"], bool) or b["bundle_version"] != 1:
        raise ValidationError("bundle_version must be 1")
    if not isinstance(b["base_release_id"], str) or not b["base_release_id"]:
        raise ValidationError("base_release_id must be a non-empty string")
    if not isinstance(b["facts"], list) or not b["facts"]:
        raise ValidationError("facts must be a non-empty array")
    for i, f in enumerate(b["facts"]):
        where = f"facts[{i}]"
        _keys(f, FACT_KEYS, where)
        if not isinstance(f["about"], list) or not f["about"] or not all(isinstance(a, str) and a for a in f["about"]):
            raise ValidationError(f"{where}.about must be a non-empty array of ids")
        f["about"] = sorted(f["about"])
        for key in ("predicate", "value", "domain"):
            if not isinstance(f[key], str) or not f[key]:
                raise ValidationError(f"{where}.{key} must be a non-empty string")
        if not isinstance(f["statement"], str) or not 1 <= len(f["statement"]) <= 300:
            raise ValidationError(f"{where}.statement must be 1..300 characters")
        q = f["qualifiers"]
        if not isinstance(q, dict) or set(q) - set(QUALIFIER_KEYS) or not all(isinstance(v, str) and v for v in q.values()):
            raise ValidationError(f"{where}.qualifiers may only hold 'metric' (a metric id) or 'alias'")
        if f["check_sql"] is not None and not isinstance(f["check_sql"], str):
            raise ValidationError(f"{where}.check_sql must be a string or null")
        if not isinstance(f["evidence"], list):
            raise ValidationError(f"{where}.evidence must be an array")
        for j, e in enumerate(f["evidence"]):
            _keys(e, EVIDENCE_KEYS, f"{where}.evidence[{j}]")
            if e["source_system"] not in EVIDENCE_SOURCES or not isinstance(e["source_ref"], str) or not e["source_ref"]:
                raise ValidationError(f"{where}.evidence[{j}] must name a note, a receipt or an answer")
    ids = [fact_id(f) for f in b["facts"]]
    if len(ids) != len(set(ids)):
        raise ValidationError("a bundle may not hold the same fact twice")
    return b


def bundle_digest(bundle: dict) -> str:
    return sha256_hex(canonical_json(bundle))


def bundle_fact_ids(bundle: dict) -> list[str]:
    return [fact_id(f) for f in bundle["facts"]]


__all__ = ["validate_bundle", "bundle_digest", "bundle_fact_ids"]
