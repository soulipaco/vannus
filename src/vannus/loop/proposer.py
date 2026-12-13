"""The proposer (DESIGN §5 step 2, §7.5): drafts one proposal per eligible
signal. It can only create drafts; nothing it writes is served.

A proposal is a frozen bundle (schema in ``vannus.loop.bundle``) built on the
current release, with a SHA-256 digest over its canonical JSON.
"""

from __future__ import annotations

import json
from datetime import datetime

from vannus._util import canonical_json, sha256_hex, utc_now
from vannus.config import Config
from vannus.loop import facts as F
from vannus.loop.bundle import bundle_digest
from vannus.loop.signals import Signal, derive_signals
from vannus.ontology.graph import parse_edge_id

ACTIVE_STATES = ("drafted", "gate_failed", "gated", "approved", "subsumed")


def _short(node_id: str) -> str:
    """'table:estate.sales.orders' -> 'sales.orders'."""
    body = node_id.split(":", 1)[1] if ":" in node_id else node_id
    parts = body.split(".")
    return ".".join(parts[1:]) if len(parts) > 1 else body


def statement_for(fact: dict) -> str:
    """The human statement the proposer writes (tests do not compare it)."""
    p, v, about = fact["predicate"], fact["value"], fact["about"]
    if p == "join_role":
        parsed = parse_edge_id(about[0])
        where = f"{_short(parsed[0])} -> {_short(parsed[2])}" if parsed else about[0]
        metric = (fact.get("qualifiers") or {}).get("metric")
        scope = f" for {metric.split(':', 1)[-1]}" if metric else " for every metric"
        s = f"The join {where} is filter-only{scope}: aggregate over {_short(parsed[0]) if parsed else 'the source'} with EXISTS."
    elif p == "unit":
        s = f"{_short(about[0])} is stored in {v}."
    elif p == "superseded_by":
        s = f"{_short(about[0])} is superseded by {_short(v)}."
    elif p == "unique_key":
        table = next((a for a in about if a.startswith("table:")), about[0])
        s = f"{_short(table)} is uniquely keyed by {v}; join on {v}."
    elif p == "soft_delete_column":
        s = f"Rows of {_short(about[0])} with {v} set are soft-deleted; filter {v} IS NULL."
    elif p == "fiscal_year_start":
        s = f"The business year for {_short(about[0])} starts on {v} (MM-DD)."
    elif p == "excluded_values":
        metric = (fact.get("qualifiers") or {}).get("metric")
        scope = f" from {metric.split(':', 1)[-1]}" if metric else " from metrics over its table"
        s = f"Rows whose {_short(about[0])} is one of {v} are left out{scope}."
    elif p == "value_alias":
        s = f"In {_short(about[0])}, {(fact.get('qualifiers') or {}).get('alias')} is an earlier value meaning {v}."
    elif p == "net_of":
        s = f"{about[0].split(':', 1)[-1]} is net of {v}: subtract {v} from the measure."
    else:
        s = f"{', '.join(_short(a) for a in about)}: {p} = {v}."
    return f"{s} (domain {fact['domain']})"[:300]


def fact_from_signal(s: Signal) -> dict:
    fact = {
        "about": sorted(s.about),
        "predicate": s.predicate,
        "value": s.value,
        "qualifiers": dict(s.qualifiers or {}),
        "domain": s.domain,
        "statement": "",
        "check_sql": s.check_sql,
        "evidence": [dict(e) for e in s.evidence],
    }
    fact["statement"] = statement_for(fact)
    return fact


def proposal_id_for(signal_id: str) -> str:
    return "prop-" + sha256_hex(signal_id)[:12]


def propose(store, cfg: Config, now: datetime | None = None) -> list[str]:
    """Draft a proposal for every eligible signal; returns the new proposal ids."""
    ts = utc_now(now)
    eligible = {r["signal_id"] for r in store.query("SELECT signal_id FROM {catalog}.loop.signal WHERE state = 'eligible'")}
    if not eligible:
        return []
    signals = [s for s in derive_signals(store, cfg) if s.signal_id in eligible and s.predicate is not None]
    merged: dict[str, Signal] = {}
    for s in signals:
        if s.signal_id in merged:
            merged[s.signal_id].evidence += s.evidence
        else:
            merged[s.signal_id] = s
    base = F.current_release(store)
    served = {f["fact_id"] for f in F.served_facts(store, base)}
    active = set()
    placeholders = ",".join("?" for _ in ACTIVE_STATES)
    for r in store.query(
        f"SELECT p.bundle_json FROM {{catalog}}.loop.proposal p WHERE p.rev = (SELECT MAX(rev) FROM "
        f"{{catalog}}.loop.proposal q WHERE q.proposal_id = p.proposal_id) AND p.state IN ({placeholders})",
        list(ACTIVE_STATES),
    ):
        for f in json.loads(r["bundle_json"])["facts"]:
            active.add(F.fact_id(f))

    created = []
    rank = {"answer": -1, "correction": 0, "note_claim": 1}
    with store.transaction():
        for s in sorted(merged.values(), key=lambda s: (rank.get(s.kind, 9), s.subject_id, s.predicate, s.value)):
            fact = fact_from_signal(s)
            fid = F.fact_id(fact)
            pid = proposal_id_for(s.signal_id)
            exists = store.scalar("SELECT COUNT(*) FROM {catalog}.loop.proposal WHERE proposal_id = ?", [pid])
            if fid in served or fid in active or exists:
                store.execute("UPDATE {catalog}.loop.signal SET state = 'proposed' WHERE signal_id = ?", [s.signal_id])
                continue
            bundle = {"bundle_version": 1, "base_release_id": base, "facts": [F.normalise_fact(fact)]}
            store.execute(
                "INSERT INTO {catalog}.loop.proposal VALUES (?, 1, ?, ?, ?, ?, 'drafted', NULL, ?)",
                [pid, canonical_json([s.signal_id]), base, canonical_json(bundle), bundle_digest(bundle), ts],
            )
            F.upsert_fact(store, fact, "candidate", ts)
            store.execute("UPDATE {catalog}.loop.signal SET state = 'proposed' WHERE signal_id = ?", [s.signal_id])
            active.add(fid)
            created.append(pid)
    return created


__all__ = ["propose", "statement_for", "fact_from_signal", "proposal_id_for"]
