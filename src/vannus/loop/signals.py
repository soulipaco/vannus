"""Signals (DESIGN §3.1, §5 step 1, §7.5).

Ranked: a verified correction (check ``fail`` → review ``accepted`` → later
check ``pass`` under one issued work ref), a note claim with a passing
check, a note claim supported by ``support_min_work_refs`` distinct issued
work refs, and gaps. Gap signals are never eligible in phase 1.

Phase 1c adds ``answer`` signals: a gap answered by a person with a fact
(``vannus gap answer``, ``vannus.loop.gaps``). An answer is eligible by
authority, with no check and no second work ref. Its ``work_refs`` name the
gaps it answers (``gap:<gap id>``) and its evidence the stored answers.

A correction's fact comes from the one field in which the failing and the
passing plan descriptors differ; if more than one differs, the signal stays
``open`` for manual review.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from vannus._util import canonical_json, loads, sha256_hex, utc_now
from vannus.config import Config
from vannus.harvest.notes import note_claims, note_gaps
from vannus.harvest.workref import issued_refs
from vannus.ontology.graph import column_id, edge_id, live_columns, table_parts
from vannus.ontology.verify import run_check
from vannus.server.auth import EVAL_TEAM

DESCRIPTOR_FIELDS = ("metric", "metric_rev", "sources", "join_key", "strategy", "row_filters", "unit_conversion")
FIELD_TO_PREDICATE = {
    "strategy": "join_role",
    "join_key": "unique_key",
    "row_filters": "soft_delete_column",
    "unit_conversion": "unit",
    "sources": "superseded_by",
}


@dataclass
class Signal:
    signal_id: str
    kind: str                       # correction | note_claim | gap | answer
    subject_id: str
    predicate: str | None
    value: str | None
    domain: str | None
    work_refs: list[str] = field(default_factory=list)
    check_passed: bool | None = None
    state: str = "open"             # open | eligible | proposed | closed
    about: list[str] = field(default_factory=list)
    qualifiers: dict = field(default_factory=dict)
    check_sql: str | None = None
    evidence: list[dict] = field(default_factory=list)


def signal_id_for(kind: str, about: list[str], predicate: str | None, value: str | None,
                  qualifiers: dict | None, domain: str | None) -> str:
    key = canonical_json({"kind": kind, "about": sorted(about), "predicate": predicate, "value": value,
                          "qualifiers": qualifiers or {}, "domain": domain})
    return "sig-" + sha256_hex(key)[:16]


def _schema_domain(table_ids: list[str]) -> str:
    for t in table_ids:
        p = table_parts(t)
        if p:
            return p[1]
    return "sales"


def _correction_fact(store, cfg: Config, a: dict, b: dict) -> dict | None:
    """Map one differing descriptor field to a typed fact, or None (manual review)."""
    diff = [f for f in DESCRIPTOR_FIELDS if a.get(f) != b.get(f)]
    if len(diff) != 1 or diff[0] not in FIELD_TO_PREDICATE:
        return None
    fld = diff[0]
    sources = list(b.get("sources") or [])
    metric = b["metric"]
    domain = _schema_domain(sources)

    def join_edge() -> tuple[str, str, str] | None:
        rows = store.query(
            "SELECT edge_id, src_id, dst_id FROM {catalog}.ontology.edge WHERE rel = 'JOINS_WITH' "
            "AND valid_to IS NULL AND status = 'live' ORDER BY edge_id"
        )
        for r in rows:
            if r["src_id"] in sources and r["dst_id"] in sources:
                return r["edge_id"], r["src_id"], r["dst_id"]
        return None

    if fld == "strategy":
        if (a.get("strategy"), b.get("strategy")) != ("join", "exists"):
            return None
        e = join_edge()
        if e is None:
            return None
        return {"about": [e[0]], "predicate": "join_role", "value": "filter_only",
                "qualifiers": {"metric": f"metric:{metric}"}, "domain": domain}
    if fld == "join_key":
        e = join_edge()
        key = b.get("join_key")
        if e is None or not key:
            return None
        dim = e[2]
        p = table_parts(dim)
        return {"about": sorted([dim, column_id(cfg, f"{p[1]}.{p[2]}", key)]), "predicate": "unique_key",
                "value": key, "qualifiers": {}, "domain": domain}
    if fld == "row_filters":
        added = sorted(set(b.get("row_filters") or []) - set(a.get("row_filters") or []))
        removed = set(a.get("row_filters") or []) - set(b.get("row_filters") or [])
        if len(added) != 1 or removed:
            return None
        for t in sources:
            if added[0] in live_columns(store, t):
                return {"about": [t], "predicate": "soft_delete_column", "value": added[0],
                        "qualifiers": {}, "domain": _schema_domain([t])}
        return None
    if fld == "unit_conversion":
        if (a.get("unit_conversion"), b.get("unit_conversion")) != ("none", "cents_to_currency"):
            return None
        rows = store.query(
            "SELECT dst_id FROM {catalog}.ontology.edge WHERE src_id = ? AND rel = 'MEASURES' "
            "AND valid_to IS NULL AND status = 'live'",
            [f"metric:{metric}"],
        )
        if len(rows) != 1:
            return None
        return {"about": [rows[0]["dst_id"]], "predicate": "unit", "value": "cents",
                "qualifiers": {}, "domain": domain}
    if fld == "sources":
        old, new = list(a.get("sources") or []), sources
        if len(old) != len(new):
            return None
        changed = [(o, n) for o, n in zip(old, new) if o != n]
        if len(changed) != 1:
            return None
        o, n = changed[0]
        return {"about": [o], "predicate": "superseded_by", "value": n, "qualifiers": {},
                "domain": _schema_domain([o])}
    return None  # pragma: no cover


def _corrections(store, cfg: Config) -> list[Signal]:
    rows = store.query(
        "SELECT * FROM {catalog}.harvest.receipt WHERE matched AND work_ref IS NOT NULL "
        "ORDER BY work_ref, received_at, receipt_id"
    )
    by_ref: dict[str, list[dict]] = {}
    for r in rows:
        by_ref.setdefault(r["work_ref"], []).append(r)
    out = []
    for ref, rs in sorted(by_ref.items()):
        fails = [i for i, r in enumerate(rs) if r["kind"] == "check" and r["outcome"] == "fail"]
        for fi in fails:
            f = rs[fi]
            ri = next((i for i in range(fi + 1, len(rs))
                       if rs[i]["kind"] == "review" and rs[i]["outcome"] == "accepted"), None)
            if ri is None:
                continue
            pi = next((i for i in range(ri + 1, len(rs))
                       if rs[i]["kind"] == "check" and rs[i]["outcome"] == "pass"
                       and (f["check_id"] is None or rs[i]["check_id"] is None or rs[i]["check_id"] == f["check_id"])),
                      None)
            if pi is None:
                continue
            a, b = loads(f["plan_json"], {}), loads(rs[pi]["plan_json"], {})
            evidence = [{"source_system": "receipt", "source_ref": rs[i]["receipt_id"]} for i in (fi, ri, pi)]
            fact = _correction_fact(store, cfg, a, b)
            if fact is None:
                subject = (b.get("sources") or [f"metric:{b.get('metric')}"])[0]
                sid = signal_id_for("correction", [subject], None, canonical_json([a, b]), {}, None)
                out.append(Signal(sid, "correction", subject, None, None, None, [ref], True, "open",
                                  [subject], {}, None, evidence))
                continue
            sid = signal_id_for("correction", fact["about"], fact["predicate"], fact["value"],
                                fact["qualifiers"], fact["domain"])
            out.append(Signal(sid, "correction", sorted(fact["about"])[0], fact["predicate"], fact["value"],
                              fact["domain"], [ref], True, "eligible", sorted(fact["about"]),
                              fact["qualifiers"], None, evidence))
            break  # one verified correction per work ref
    return out


def _note_signals(store, cfg: Config) -> list[Signal]:
    refs = issued_refs(store)
    groups: dict[str, Signal] = {}
    for c in note_claims(store):
        about = sorted(c["about"])
        q = c.get("qualifiers") or {}
        sid = signal_id_for("note_claim", about, c["predicate"], c["value"], q, c["domain"])
        s = groups.get(sid)
        if s is None:
            s = Signal(sid, "note_claim", about[0], c["predicate"], c["value"], c["domain"], [], None, "open",
                       about, dict(q), None, [])
            groups[sid] = s
        if c.get("work_ref") in refs and c["work_ref"] not in s.work_refs:
            s.work_refs.append(c["work_ref"])
        if s.check_sql is None and c.get("check_sql"):
            s.check_sql = c["check_sql"]
        s.evidence.append({"source_system": "note", "source_ref": c["note_id"]})
    for s in groups.values():
        s.work_refs.sort()
        if s.check_sql:
            s.check_passed = run_check(store, cfg, s.check_sql)
        eligible = bool(s.check_passed) or len(s.work_refs) >= cfg.support_min_work_refs
        s.state = "eligible" if eligible else "open"
    return list(groups.values())


def gap_occurrences(store) -> list[dict]:
    """Every gap raised outside the evaluation team, oldest source first:
    ``report_gap`` calls, searches that logged a gap, and the gaps of notes.
    Each has its ``gap_id`` (the gap signal's id), ``subject``, ``missing``,
    ``work_ref`` (or ``None``), ``seen_at`` and ``source``."""
    out: list[dict] = []

    def add(subject: str, missing: str | None, work_ref: str | None, seen_at, source: str) -> None:
        out.append({"gap_id": signal_id_for("gap", [subject], None, missing, {}, None), "subject": subject,
                    "missing": missing, "work_ref": work_ref, "seen_at": seen_at, "source": source})

    for r in store.query(
        "SELECT tool, query, called_at FROM {catalog}.harvest.context_call WHERE outcome = 'gap' "
        "AND (team IS NULL OR team <> ?) ORDER BY called_at, call_id", [EVAL_TEAM]
    ):
        if r["tool"] == "report_gap":
            rec = loads(r["query"], {}) or {}
            add(rec.get("subject") or "unknown", rec.get("missing"), rec.get("work_ref"), r["called_at"],
                "report_gap")
        elif r["query"]:
            add(f"query:{r['query']}", None, None, r["called_at"], "search")
    for g in note_gaps(store):
        add(g["subject"], g.get("missing"), g.get("work_ref"), g["received_at"], "note")
    return out


def _gap_signals(store) -> list[Signal]:
    groups: dict[str, Signal] = {}
    for o in gap_occurrences(store):
        if o["gap_id"] not in groups:
            groups[o["gap_id"]] = Signal(o["gap_id"], "gap", o["subject"], None, o["missing"], None, [], None,
                                         "open", [o["subject"]])
    return list(groups.values())


def answer_signal_id(claim: dict) -> str:
    return signal_id_for("answer", claim["about"], claim["predicate"], claim["value"],
                         claim.get("qualifiers") or {}, claim["domain"])


def _answer_signals(store) -> list[Signal]:
    groups: dict[str, Signal] = {}
    for r in store.query(
        "SELECT answer_id, gap_ids_json, claim_json FROM {catalog}.loop.gap_answer WHERE outcome = 'fact' "
        "ORDER BY answered_at, answer_id"
    ):
        c = loads(r["claim_json"], {}) or {}
        about = sorted(c["about"])
        q = dict(c.get("qualifiers") or {})
        sid = answer_signal_id(c)
        s = groups.get(sid)
        if s is None:
            s = Signal(sid, "answer", about[0], c["predicate"], c["value"], c["domain"], [], None, "eligible",
                       about, q, None, [])
            groups[sid] = s
        for g in loads(r["gap_ids_json"], []) or []:
            if f"gap:{g}" not in s.work_refs:
                s.work_refs.append(f"gap:{g}")
        s.evidence.append({"source_system": "answer", "source_ref": r["answer_id"]})
    for s in groups.values():
        s.work_refs.sort()
    return list(groups.values())


def _persist(store, signals: list[Signal], ts: datetime) -> list[Signal]:
    existing = {r["signal_id"]: r for r in store.query("SELECT signal_id, state FROM {catalog}.loop.signal")}
    out = []
    for s in signals:
        row = existing.get(s.signal_id)
        if row is None:
            store.execute(
                "INSERT INTO {catalog}.loop.signal VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [s.signal_id, s.kind, s.subject_id, s.predicate, s.value, s.domain,
                 canonical_json(s.work_refs), s.check_passed, s.state, ts, ts],
            )
        else:
            if row["state"] in ("proposed", "closed"):
                s.state = row["state"]
            store.execute(
                "UPDATE {catalog}.loop.signal SET work_refs_json = ?, check_passed = ?, state = ?, last_seen = ? "
                "WHERE signal_id = ?",
                [canonical_json(s.work_refs), s.check_passed, s.state, ts, s.signal_id],
            )
        out.append(s)
    return out


def derive_signals(store, cfg: Config) -> list[Signal]:
    """Every signal the harvest supports, with its computed state (not stored)."""
    return _answer_signals(store) + _corrections(store, cfg) + _note_signals(store, cfg) + _gap_signals(store)


def collect_signals(store, cfg: Config, now: datetime | None = None) -> list[Signal]:
    """Derive and store signals; return those in state ``open`` or ``eligible``."""
    ts = utc_now(now)
    seen: dict[str, Signal] = {}
    for s in derive_signals(store, cfg):
        if s.signal_id in seen:  # the same correction under two work refs
            prev = seen[s.signal_id]
            prev.work_refs = sorted(set(prev.work_refs) | set(s.work_refs))
            prev.evidence += s.evidence
            continue
        seen[s.signal_id] = s
    with store.transaction():
        stored = _persist(store, list(seen.values()), ts)
    rank = {"answer": -1, "correction": 0, "note_claim": 1, "gap": 2}
    result = [s for s in stored if s.state in ("open", "eligible")]
    result.sort(key=lambda s: (rank[s.kind], s.subject_id, s.predicate or "", s.value or "", s.signal_id))
    return result


__all__ = ["Signal", "collect_signals", "derive_signals", "signal_id_for", "gap_occurrences", "answer_signal_id"]
