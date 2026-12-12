"""Usage ingestion at level 1 (DESIGN §3.2, §7.7).

A usage row is a JSON line whose fields are a subset of the columns of
``harvest_restricted.usage_request``. A row with any other field (a prompt,
a response, anything) is rejected whole; only a reason code is kept, in the
log, never the content. Accepted rows are aggregated into
``harvest.usage_daily`` per team and day, which identifies no person.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

from vannus._util import utc_now
from vannus.config import Config
from vannus.harvest.receipts import IngestReport
from vannus.harvest.workref import issued_refs
from vannus.server.auth import LocalAuth

log = logging.getLogger(__name__)

USAGE_COLUMNS = ("request_id", "event_time", "requester", "destination_model", "input_tokens",
                 "output_tokens", "status_code", "auth_mode", "work_ref", "coding_agent")
_REQUIRED = ("request_id", "event_time", "requester")
_INTS = ("input_tokens", "output_tokens", "status_code")


def _parse_time(v: str) -> datetime:
    return utc_now(datetime.fromisoformat(v.replace("Z", "+00:00")))


def _check(row: object) -> str | None:
    """A reason code, or None if the row is acceptable."""
    if not isinstance(row, dict):
        return "malformed"
    if set(row) - set(USAGE_COLUMNS):
        return "content_field" if {"prompt", "response", "messages", "content", "completion"} & set(row) else "unknown_field"
    for key in _REQUIRED:
        if not isinstance(row.get(key), str) or not row[key]:
            return f"missing_{key}"
    try:
        _parse_time(row["event_time"])
    except ValueError:
        return "bad_event_time"
    for key in _INTS:
        v = row.get(key)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int)):
            return f"bad_{key}"
    for key in ("destination_model", "auth_mode", "work_ref", "coding_agent"):
        if row.get(key) is not None and not isinstance(row[key], str):
            return f"bad_{key}"
    return None


def ingest_usage(store, cfg: Config, path_jsonl: str | Path, now: datetime | None = None) -> IngestReport:
    if cfg.harvest_level != 1:  # pragma: no cover - load_config refuses other levels in phase 1
        raise ValueError("phase 1 ingests usage at level 1 only")
    refs = issued_refs(store)
    known = {r["request_id"] for r in store.query("SELECT request_id FROM {catalog}.harvest_restricted.usage_request")}
    accepted = duplicates = unmatched = rejected = 0
    rows = []
    with open(path_jsonl, encoding="utf-8") as fh:
        lines = [ln for ln in fh.read().splitlines() if ln.strip()]
    for n, line in enumerate(lines, start=1):
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, ValueError):
            row = None
        reason = _check(row)
        if reason is not None:
            rejected += 1
            log.info("usage line %d rejected: %s", n, reason)
            continue
        if row["request_id"] in known:
            duplicates += 1
            continue
        known.add(row["request_id"])
        if row.get("work_ref") in refs:
            accepted += 1
        else:
            unmatched += 1
        rows.append([
            row["request_id"], _parse_time(row["event_time"]), row["requester"], row.get("destination_model"),
            row.get("input_tokens"), row.get("output_tokens"), row.get("status_code"), row.get("auth_mode"),
            row.get("work_ref"), row.get("coding_agent"),
        ])
    with store.transaction():
        store.executemany(
            "INSERT INTO {catalog}.harvest_restricted.usage_request VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows
        )
        rebuild_usage_daily(store, cfg)
    return IngestReport(accepted, duplicates, unmatched, rejected)


def apply_retention(store, cfg: Config, now: datetime | None = None) -> int:
    """Delete identified usage older than ``retention_usage_days``."""
    cutoff = utc_now(now) - timedelta(days=cfg.retention_usage_days)
    n = store.scalar(
        "SELECT COUNT(*) FROM {catalog}.harvest_restricted.usage_request WHERE event_time < ?", [cutoff]
    )
    store.execute("DELETE FROM {catalog}.harvest_restricted.usage_request WHERE event_time < ?", [cutoff])
    return int(n or 0)


def rebuild_usage_daily(store, cfg: Config) -> None:
    """Team-day aggregates. The team is the requester's first role; the
    purpose is the work ref's task kind. ``sessions`` counts distinct work refs."""
    auth = LocalAuth(cfg)
    team_of = {}
    for name in auth.principal_names():
        p = auth.principal_by_name(name)
        team_of[name] = auth.team(p) if p else "unassigned"
    kinds = {r["work_ref"]: r["task_kind"] for r in store.query(
        "SELECT work_ref, task_kind FROM {catalog}.harvest_restricted.work")}
    agg: dict[tuple, list] = {}
    for r in store.query("SELECT * FROM {catalog}.harvest_restricted.usage_request"):
        key = (r["event_time"].date().isoformat(), team_of.get(r["requester"], "unassigned"),
               r["coding_agent"], r["destination_model"], kinds.get(r["work_ref"]))
        a = agg.setdefault(key, [set(), 0, 0, 0])
        if r["work_ref"]:
            a[0].add(r["work_ref"])
        a[1] += 1
        a[2] += r["input_tokens"] or 0
        a[3] += r["output_tokens"] or 0
    store.execute("DELETE FROM {catalog}.harvest.usage_daily")
    store.executemany(
        "INSERT INTO {catalog}.harvest.usage_daily VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [[*k, len(v[0]), v[1], v[2], v[3]] for k, v in sorted(agg.items(), key=lambda kv: tuple(str(x) for x in kv[0]))],
    )


__all__ = ["ingest_usage", "apply_retention", "rebuild_usage_daily", "USAGE_COLUMNS"]
