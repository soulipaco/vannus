"""Typed receipts from checks and reviews (DESIGN §3.1, §7.7, §7.11).

A receipt line is a JSON object with exactly the keys ``receipt_id``,
``work_ref``, ``kind`` (``check`` | ``review``), ``check_id``,
``artifact_rev``, ``plan`` and ``outcome``. A check carries a plan
descriptor with exactly the seven descriptor fields; a review has
``plan: null``. Receipts are linked only through an issued ``work_ref``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from vannus._util import canonical_json, utc_now
from vannus.harvest.workref import issued_refs

RECEIPT_KEYS = {"receipt_id", "work_ref", "kind", "check_id", "artifact_rev", "plan", "outcome"}
PLAN_KEYS = {"metric", "metric_rev", "sources", "join_key", "strategy", "row_filters", "unit_conversion"}
OUTCOMES = {"check": {"fail", "pass"}, "review": {"accepted", "rejected"}}


@dataclass(frozen=True)
class IngestReport:
    accepted: int = 0
    duplicates: int = 0
    unmatched: int = 0
    rejected: int = 0


def _opt_str(v) -> bool:
    return v is None or isinstance(v, str)


def valid_plan(plan) -> bool:
    if not isinstance(plan, dict) or set(plan) != PLAN_KEYS:
        return False
    if not isinstance(plan["metric"], str) or not plan["metric"]:
        return False
    if not _opt_str(plan["metric_rev"]) or not _opt_str(plan["join_key"]):
        return False
    if not isinstance(plan["sources"], list) or not all(isinstance(s, str) for s in plan["sources"]):
        return False
    if plan["strategy"] not in ("join", "exists"):
        return False
    if not isinstance(plan["row_filters"], list) or not all(isinstance(s, str) for s in plan["row_filters"]):
        return False
    return plan["unit_conversion"] in ("none", "cents_to_currency")


def parse_receipt(line: str) -> dict | None:
    """The receipt as a dict, or None if the line is malformed."""
    try:
        r = json.loads(line)
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(r, dict) or set(r) != RECEIPT_KEYS:
        return None
    if not isinstance(r["receipt_id"], str) or not r["receipt_id"]:
        return None
    if not _opt_str(r["work_ref"]) or not _opt_str(r["check_id"]) or not _opt_str(r["artifact_rev"]):
        return None
    if r["kind"] not in OUTCOMES or r["outcome"] not in OUTCOMES[r["kind"]]:
        return None
    if r["kind"] == "check" and not valid_plan(r["plan"]):
        return None
    if r["kind"] == "review" and r["plan"] is not None:
        return None
    return r


def ingest_receipts(store, path_jsonl: str | Path, now: datetime | None = None) -> IngestReport:
    """Ingest a JSON-lines file of receipts.

    ``accepted``: new rows with an issued work ref; ``unmatched``: new rows
    without one (stored with ``matched = false``); ``duplicates``: lines whose
    ``receipt_id`` is already stored (or repeated in the file);
    ``rejected``: malformed lines. Blank lines are skipped.
    """
    ts = utc_now(now)
    refs = issued_refs(store)
    known = {r["receipt_id"] for r in store.query("SELECT receipt_id FROM {catalog}.harvest.receipt")}
    accepted = duplicates = unmatched = rejected = 0
    rows = []
    with open(path_jsonl, encoding="utf-8") as fh:
        lines = [ln for ln in fh.read().splitlines() if ln.strip()]
    for i, line in enumerate(lines):
        r = parse_receipt(line)
        if r is None:
            rejected += 1
            continue
        if r["receipt_id"] in known:
            duplicates += 1
            continue
        known.add(r["receipt_id"])
        matched = r["work_ref"] is not None and r["work_ref"] in refs
        if matched:
            accepted += 1
        else:
            unmatched += 1
        # File order is kept as a microsecond offset, so "later" is defined.
        rows.append([
            r["receipt_id"], r["work_ref"], r["kind"], r["check_id"], r["artifact_rev"],
            canonical_json(r["plan"]) if r["plan"] is not None else None, r["outcome"],
            ts + timedelta(microseconds=i), matched,
        ])
    with store.transaction():
        store.executemany("INSERT INTO {catalog}.harvest.receipt VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return IngestReport(accepted, duplicates, unmatched, rejected)


__all__ = ["IngestReport", "ingest_receipts", "parse_receipt", "valid_plan"]
