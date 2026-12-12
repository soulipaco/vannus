"""Facts, releases and what a release serves (DESIGN §4.3, §5 steps 6–7).

A fact is an asserted ``Fact`` node (``node_id = fact_id``) whose props hold
its content; ``ABOUT`` edges link it to its subjects. Its status moves
``candidate → approved``, or to ``rejected``, ``withdrawn`` or ``stale``.

A release serves its items that are ``approved`` and not stopped. Every
request reads the channel once and answers from that one release.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from vannus._util import canonical_json, fact_id_for, iso, loads
from vannus.ontology.graph import edge_id

FACT_FIELDS = ("about", "predicate", "value", "qualifiers", "domain", "statement", "check_sql", "evidence")


def normalise_fact(f: dict) -> dict:
    """The canonical in-bundle form of a fact (sorted about)."""
    return {
        "about": sorted(f["about"]),
        "predicate": f["predicate"],
        "value": f["value"],
        "qualifiers": dict(f.get("qualifiers") or {}),
        "domain": f["domain"],
        "statement": f["statement"],
        "check_sql": f.get("check_sql"),
        "evidence": [dict(e) for e in f.get("evidence") or []],
    }


def fact_id(f: dict) -> str:
    return fact_id_for(f["about"], f["predicate"], f["value"], f.get("qualifiers") or {}, f["domain"])


def upsert_fact(store: Any, f: dict, status: str, ts: datetime) -> str:
    """Store (or update the status of) the fact node and its ABOUT edges."""
    fid = fact_id(f)
    content = normalise_fact(f)
    existing = store.query("SELECT status FROM {catalog}.ontology.node WHERE node_id = ?", [fid])
    if existing:
        store.execute(
            "UPDATE {catalog}.ontology.node SET status = ?, props_json = ? WHERE node_id = ?",
            [status, canonical_json(content), fid],
        )
        return fid
    name = f"{f['predicate']}={f['value']}"
    store.execute(
        "INSERT INTO {catalog}.ontology.node VALUES (?, 'Fact', ?, ?, 'asserted', ?, ?, ?, NULL, NULL)",
        [fid, name, canonical_json(content), status, f["domain"], ts],
    )
    for subject in content["about"]:
        store.execute(
            "INSERT INTO {catalog}.ontology.edge VALUES (?, ?, 'ABOUT', ?, NULL, 'asserted', 'approved', ?, NULL, NULL)",
            [edge_id(fid, "ABOUT", subject), fid, subject, ts],
        )
    return fid


def set_fact_status(store: Any, fids: Iterable[str], status: str, only_from: tuple[str, ...] | None = None,
                    verified_at: datetime | None = None) -> None:
    for fid in fids:
        if only_from:
            placeholders = ",".join("?" for _ in only_from)
            cond, extra = f" AND status IN ({placeholders})", list(only_from)
        else:
            cond, extra = "", []
        if verified_at is not None:
            store.execute(
                f"UPDATE {{catalog}}.ontology.node SET status = ?, last_verified_at = ? WHERE node_id = ?{cond}",
                [status, verified_at, fid, *extra],
            )
        else:
            store.execute(
                f"UPDATE {{catalog}}.ontology.node SET status = ? WHERE node_id = ?{cond}",
                [status, fid, *extra],
            )


def fact_rows(store: Any, fids: Iterable[str]) -> dict[str, dict]:
    fids = list(fids)
    if not fids:
        return {}
    placeholders = ",".join("?" for _ in fids)
    rows = store.query(
        f"SELECT node_id, status, props_json, last_verified_at, domain FROM {{catalog}}.ontology.node "
        f"WHERE kind = 'Fact' AND node_id IN ({placeholders})",
        fids,
    )
    return {r["node_id"]: r for r in rows}


def current_release(store: Any) -> str:
    return store.scalar("SELECT release_id FROM {catalog}.loop.channel WHERE name = 'stable'")


def genesis_release(store: Any) -> str:
    return store.scalar("SELECT release_id FROM {catalog}.loop.release WHERE kind = 'genesis'")


def release_items(store: Any, release_id: str) -> list[str]:
    rows = store.query(
        "SELECT fact_id FROM {catalog}.loop.release_item WHERE release_id = ? ORDER BY fact_id", [release_id]
    )
    return [r["fact_id"] for r in rows]


def stopped_ids(store: Any) -> set[str]:
    return {r["fact_id"] for r in store.query("SELECT fact_id FROM {catalog}.loop.stop WHERE lifted_at IS NULL")}


def served_facts(store: Any, release_id: str, candidate_facts: list[dict] | None = None) -> list[dict]:
    """The facts a release serves: its approved items minus stopped ones, plus
    (for the gate's private candidate channel only) the candidate facts.
    Each returned dict has the fact content plus ``fact_id`` and
    ``last_verified_at``."""
    stopped = stopped_ids(store)
    out: dict[str, dict] = {}
    items = release_items(store, release_id) if release_id else []
    for fid, row in fact_rows(store, items).items():
        if row["status"] != "approved" or fid in stopped:
            continue
        content = loads(row["props_json"], {})
        content["fact_id"] = fid
        content["last_verified_at"] = iso(row["last_verified_at"])
        out[fid] = content
    for f in candidate_facts or []:
        fid = fact_id(f)
        if fid in stopped:
            continue
        content = normalise_fact(f)
        content["fact_id"] = fid
        content["last_verified_at"] = None
        out[fid] = content
    return [out[k] for k in sorted(out)]
