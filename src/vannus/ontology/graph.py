"""Ids and lookups on the ontology tables (DESIGN §4, §7.4, §7.7 Ids).

A node or edge has one row per version; the current version has
``valid_to IS NULL``. Observed rows are ``live`` while seen; a row that is
no longer seen is closed with ``status = 'gone'``.
"""

from __future__ import annotations

from typing import Any

from vannus._util import loads
from vannus.config import Config

KIND_PREFIX = {
    "Table": "table:",
    "Column": "column:",
    "Metric": "metric:",
    "Job": "job:",
    "Repository": "repo:",
    "CodeUnit": "code:",
    "Fact": "fact:",
}
PHASE1_KINDS = tuple(KIND_PREFIX)
PREDICATES = ("unit", "superseded_by", "unique_key", "join_role", "soft_delete_column",
              # phase 1c (decision #30)
              "fiscal_year_start", "excluded_values", "value_alias", "net_of")


def table_id(cfg: Config, schema_table: str) -> str:
    return f"table:{cfg.estate_catalog}.{schema_table}"


def column_id(cfg: Config, schema_table: str, column: str) -> str:
    return f"column:{cfg.estate_catalog}.{schema_table}.{column}"


def edge_id(src: str, rel: str, dst: str) -> str:
    return f"edge:{src}|{rel}|{dst}"


def parse_edge_id(eid: str) -> tuple[str, str, str] | None:
    if not eid.startswith("edge:"):
        return None
    parts = eid[len("edge:"):].split("|")
    if len(parts) != 3:
        return None
    return parts[0], parts[1], parts[2]


def kind_of(node_id: str) -> str | None:
    if node_id.startswith("edge:"):
        return "Edge"
    for kind, prefix in KIND_PREFIX.items():
        if node_id.startswith(prefix):
            return kind
    return None


def table_parts(node_id: str) -> tuple[str, str, str] | None:
    """(catalog, schema, table) of a table or column id."""
    if node_id.startswith("table:"):
        parts = node_id[len("table:"):].split(".")
        return tuple(parts) if len(parts) == 3 else None  # type: ignore[return-value]
    if node_id.startswith("column:"):
        parts = node_id[len("column:"):].split(".")
        return tuple(parts[:3]) if len(parts) == 4 else None  # type: ignore[return-value]
    return None


def table_of(node_id: str) -> str | None:
    """The table id a table or column id belongs to."""
    p = table_parts(node_id)
    return f"table:{p[0]}.{p[1]}.{p[2]}" if p else None


def column_name(node_id: str) -> str | None:
    if node_id.startswith("column:"):
        parts = node_id[len("column:"):].split(".")
        return parts[3] if len(parts) == 4 else None
    return None


def current_node(store: Any, node_id: str) -> dict | None:
    rows = store.query(
        "SELECT * FROM {catalog}.ontology.node WHERE node_id = ? ORDER BY valid_from DESC, "
        "CASE WHEN valid_to IS NULL THEN 1 ELSE 0 END DESC LIMIT 1",
        [node_id],
    )
    return rows[0] if rows else None


def current_edge(store: Any, eid: str) -> dict | None:
    rows = store.query(
        "SELECT * FROM {catalog}.ontology.edge WHERE edge_id = ? ORDER BY valid_from DESC, "
        "CASE WHEN valid_to IS NULL THEN 1 ELSE 0 END DESC LIMIT 1",
        [eid],
    )
    return rows[0] if rows else None


def subject_state(store: Any, subject_id: str) -> str:
    """'live', 'not_live' or 'unknown' for a node or edge id (observed rows)."""
    row = current_edge(store, subject_id) if subject_id.startswith("edge:") else current_node(store, subject_id)
    if row is None or row["truth_class"] != "observed":
        return "unknown"
    if row["valid_to"] is None and row["status"] == "live":
        return "live"
    return "not_live"


def live_columns(store: Any, tid: str) -> list[str]:
    """Column names of a table id, from its live CONTAINS edges."""
    rows = store.query(
        "SELECT dst_id FROM {catalog}.ontology.edge WHERE src_id = ? AND rel = 'CONTAINS' "
        "AND valid_to IS NULL AND status = 'live' ORDER BY dst_id",
        [tid],
    )
    return [column_name(r["dst_id"]) for r in rows]


def node_props(row: dict | None) -> dict:
    return loads(row["props_json"], {}) if row and row.get("props_json") else {}


def column_type(store: Any, cid: str) -> str | None:
    """The observed data type of a live column id, or ``None``."""
    row = current_node(store, cid)
    if row is None or row["truth_class"] != "observed" or row["valid_to"] is not None:
        return None
    return node_props(row).get("data_type")


def measure_columns(store: Any, metric_id: str) -> list[str] | None:
    """Column names of the table holding the metric's measure (its live
    ``MEASURES`` edge), or ``None`` when the metric has no measure."""
    rows = store.query(
        "SELECT dst_id FROM {catalog}.ontology.edge WHERE src_id = ? AND rel = 'MEASURES' "
        "AND valid_to IS NULL AND status = 'live' ORDER BY dst_id",
        [metric_id],
    )
    if len(rows) != 1:
        return None
    table = table_of(rows[0]["dst_id"])
    return live_columns(store, table) if table else None
