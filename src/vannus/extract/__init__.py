"""Extraction of observed rows (DESIGN §4.3, §7.5).

``extract_all`` runs every extractor and reconciles the result with the
current observed rows: new ids are added as ``live``; an id whose name or
props changed gets its row closed and a new row added; an id no longer seen
is closed with ``status = 'gone'``. A second run without changes adds and
closes nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from vannus._util import canonical_json, iso, sha256_hex, utc_now
from vannus.config import Config
from vannus.errors import ConfigError
from vannus.extract.catalog import extract_catalog
from vannus.extract.git_repo import extract_git, read_estate_sql
from vannus.extract.lineage_sql import extract_lineage
from vannus.extract.model import Observed, ObservedEdge
from vannus.store import Store


@dataclass(frozen=True)
class ExtractReport:
    """Counts per kind (edges are counted under ``Edge:<REL>``); only
    non-zero counts are present."""

    added: dict[str, int] = field(default_factory=dict)
    closed: dict[str, int] = field(default_factory=dict)
    suspended: dict[str, int] = field(default_factory=dict)


def _bump(d: dict[str, int], key: str) -> None:
    d[key] = d.get(key, 0) + 1


def _props_json(props: dict | None) -> str | None:
    return canonical_json(props) if props is not None else None


def _evidence(store: Store, subject_id: str, source_system: str, source_ref: str, extractor: str, ts: datetime) -> None:
    eid = "ev-" + sha256_hex(f"{subject_id}|{source_system}|{source_ref}|{iso(ts)}")[:16]
    store.execute(
        "INSERT INTO {catalog}.ontology.evidence VALUES (?, ?, ?, ?, ?, ?)",
        [eid, subject_id, source_system, source_ref, extractor, ts],
    )


def _sync_nodes(store: Store, observed: list[Observed], ts: datetime, rep: ExtractReport) -> None:
    current = {
        r["node_id"]: r
        for r in store.query(
            "SELECT * FROM {catalog}.ontology.node WHERE truth_class = 'observed' AND valid_to IS NULL"
        )
    }
    seen = set()
    for o in observed:
        if o.node_id in seen:
            continue
        seen.add(o.node_id)
        props = _props_json(o.props)
        row = current.get(o.node_id)
        if row is not None and row["status"] == "live" and row["name"] == o.name and row["props_json"] == props:
            continue
        if row is not None:
            store.execute(
                "UPDATE {catalog}.ontology.node SET valid_to = ? WHERE node_id = ? AND valid_to IS NULL "
                "AND truth_class = 'observed'",
                [ts, o.node_id],
            )
            _bump(rep.closed, o.kind)
        store.execute(
            "INSERT INTO {catalog}.ontology.node VALUES (?, ?, ?, ?, 'observed', 'live', NULL, ?, NULL, ?)",
            [o.node_id, o.kind, o.name, props, ts, ts],
        )
        _bump(rep.added, o.kind)
        _evidence(store, o.node_id, o.source_system, o.source_ref, o.extractor, ts)
    for nid, row in current.items():
        if nid not in seen:
            store.execute(
                "UPDATE {catalog}.ontology.node SET status = 'gone', valid_to = ? WHERE node_id = ? "
                "AND valid_to IS NULL AND truth_class = 'observed'",
                [ts, nid],
            )
            _bump(rep.closed, row["kind"])


def _sync_edges(store: Store, observed: list[ObservedEdge], ts: datetime, rep: ExtractReport) -> None:
    current = {
        r["edge_id"]: r
        for r in store.query(
            "SELECT * FROM {catalog}.ontology.edge WHERE truth_class = 'observed' AND valid_to IS NULL"
        )
    }
    seen = set()
    for e in observed:
        if e.edge_id in seen:
            continue
        seen.add(e.edge_id)
        key = f"Edge:{e.rel}"
        props = _props_json(e.props)
        row = current.get(e.edge_id)
        if row is not None and row["status"] == "live" and row["props_json"] == props:
            continue
        if row is not None:
            store.execute(
                "UPDATE {catalog}.ontology.edge SET valid_to = ? WHERE edge_id = ? AND valid_to IS NULL "
                "AND truth_class = 'observed'",
                [ts, e.edge_id],
            )
            _bump(rep.closed, key)
        store.execute(
            "INSERT INTO {catalog}.ontology.edge VALUES (?, ?, ?, ?, ?, 'observed', 'live', ?, NULL, ?)",
            [e.edge_id, e.src_id, e.rel, e.dst_id, props, ts, ts],
        )
        _bump(rep.added, key)
        _evidence(store, e.edge_id, e.source_system, e.source_ref, e.extractor, ts)
    for eid, row in current.items():
        if eid not in seen:
            store.execute(
                "UPDATE {catalog}.ontology.edge SET status = 'gone', valid_to = ? WHERE edge_id = ? "
                "AND valid_to IS NULL AND truth_class = 'observed'",
                [ts, eid],
            )
            _bump(rep.closed, f"Edge:{row['rel']}")


def extract_all(store: Store, cfg: Config, now: datetime | None = None) -> ExtractReport:
    """Run the catalog, Git and lineage extractors and reconcile."""
    if cfg.lineage_source != "sql_parse":
        raise ConfigError("phase 1 extracts lineage with lineage_source = 'sql_parse' only")
    ts = utc_now(now)
    nodes, edges = extract_catalog(store, cfg)
    sql_text, commit = read_estate_sql(cfg)
    gnodes, gedges = extract_git(cfg, sql_text, commit)
    nodes += gnodes
    edges += gedges
    edges += extract_lineage(cfg, sql_text, commit)
    rep = ExtractReport()
    with store.transaction():
        _sync_nodes(store, nodes, ts, rep)
        _sync_edges(store, edges, ts, rep)
    return rep


__all__ = ["extract_all", "ExtractReport"]
