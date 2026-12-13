"""Level-1 gateway projection. Schema supplied from
https://docs.databricks.com/gcp/en/ai-gateway/usage-tracking (2026-12-13).
Offline prototype. Check types and the relayed flag against a live row before use.

The restricted table needs one nullable BOOLEAN column, relayed. No work
reference is inferred from a session or request tag. As in ingest_usage,
new requests without an issued work reference count as unmatched.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime

from vannus._util import utc_now
from vannus.config import Config
from vannus.errors import ValidationError
from vannus.harvest import usage
from vannus.harvest.receipts import IngestReport

_FIELDS = ("request_id", "event_time", "requester", "destination_model",
           "input_tokens", "output_tokens", "status_code", "auth_mode")
_METADATA = {"session_metadata": "coding_agent", "invocation_metadata": "relayed"}
_ALLOWED = set(_FIELDS) | set(_METADATA) | set(_METADATA.values())
_TABLE = "{catalog}.harvest_restricted.usage_request"


def ensure_relayed_column(store) -> None:
    """Explicit one-time upgrade for a gateway store after initialization.

    Before mixing sources, make the legacy JSONL insert name its ten
    columns. Never run schema changes as a side effect of reading a window.
    """
    columns = store.query(
        "SELECT column_name, data_type FROM {catalog}.information_schema.columns "
        "WHERE table_schema = 'harvest_restricted' AND table_name = 'usage_request'"
    )
    if not columns:
        raise ValidationError("initialize usage_request before the gateway upgrade")
    for column in columns:
        if column["column_name"].lower() == "relayed":
            if column["data_type"].upper() != "BOOLEAN":
                raise ValidationError("expected BOOLEAN relayed")
            return
    store.execute(f"ALTER TABLE {_TABLE} ADD COLUMNS (relayed BOOLEAN)")


def gateway_usage_sql(start: datetime, end: datetime) -> str:
    """One UTC window [start, end). Naive inputs are UTC, as in the store."""
    if not isinstance(start, datetime) or not isinstance(end, datetime):
        raise ValidationError("expected datetime bounds")
    start, end = utc_now(start), utc_now(end)
    if start >= end:
        raise ValidationError("empty gateway usage window")
    lower = start.isoformat(sep=" ", timespec="microseconds")
    upper = end.isoformat(sep=" ", timespec="microseconds")
    return (
        f"SELECT {', '.join(_FIELDS)}, "
        "session_metadata.coding_agent AS coding_agent, "
        "invocation_metadata.relayed AS relayed "
        "FROM system.ai_gateway.usage "
        f"WHERE event_time >= TIMESTAMP '{lower}+00:00' "
        f"AND event_time < TIMESTAMP '{upper}+00:00' "
        "AND service_type IN ('MODEL_SERVICE', 'MODEL_PROVIDER_SERVICE') "
        "AND session_metadata.coding_agent IS NOT NULL"
    )


def map_gateway_row(row: dict) -> dict:
    """Accept only projected columns, flat or in single-field structs.

    Reject the entire row before projecting away any unexpected field.
    Exceptions carry only reason codes, never field values.
    """
    if not isinstance(row, dict) or set(row) - _ALLOWED:
        raise ValidationError("unexpected_gateway_field")
    mapped = {key: row.get(key) for key in _FIELDS}
    for parent, key in _METADATA.items():
        nested = row.get(parent)
        if parent in row and key in row:
            raise ValidationError("ambiguous_gateway_field")
        if nested is not None and (not isinstance(nested, dict) or set(nested) - {key}):
            raise ValidationError("unexpected_gateway_metadata")
        mapped[key] = nested.get(key) if nested is not None else row.get(key)

    relayed = mapped.pop("relayed")
    if relayed is not None and not isinstance(relayed, bool):
        raise ValidationError("bad_relayed")
    if isinstance(mapped["event_time"], datetime):
        mapped["event_time"] = utc_now(mapped["event_time"]).isoformat()
    mapped["work_ref"] = None
    reason = usage._check(mapped)
    if reason:
        raise ValidationError(reason)
    mapped["relayed"] = relayed
    return mapped


def ingest_gateway_usage(store, cfg: Config, rows: Iterable[dict]) -> IngestReport:
    """Deduplicate by request_id and rebuild the existing team-day rollup."""
    if cfg.harvest_level != 1:
        raise ValidationError("gateway usage requires level 1")
    known = {r["request_id"] for r in store.query(f"SELECT request_id FROM {_TABLE}")}
    columns = (*usage.USAGE_COLUMNS, "relayed")
    pending = []
    rejected = duplicates = 0
    for raw in rows:
        try:
            row = map_gateway_row(raw)
        except ValidationError:
            rejected += 1
            continue
        if row["request_id"] in known:
            duplicates += 1
            continue
        known.add(row["request_id"])
        row["event_time"] = usage._parse_time(row["event_time"])
        pending.append([row[c] for c in columns])
    # Rebuild on replay too, in case the previous job committed its request
    # rows but failed before writing the rollup.
    with store.transaction():
        if pending:
            store.executemany(
                f"INSERT INTO {_TABLE} ({', '.join(columns)}) "
                f"VALUES ({', '.join('?' for _ in columns)})", pending,
            )
        usage.rebuild_usage_daily(store, cfg)
    return IngestReport(unmatched=len(pending), duplicates=duplicates, rejected=rejected)


def harvest_gateway_usage(store, cfg: Config, executor: Callable[[str], list[dict]],
                          start: datetime, end: datetime) -> IngestReport:
    if cfg.harvest_level != 1:
        raise ValidationError("gateway usage requires level 1")
    return ingest_gateway_usage(store, cfg, executor(gateway_usage_sql(start, end)))
