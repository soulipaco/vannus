"""Publish order for overlapping proposals (phase 1c, decision #30).

In run 1b two proposals touched the same tasks, and which one was published
first decided which one survived the rebase (``docs/RUN-1B.md`` §2). The order
is now fixed. Proposals that touch the same tagged tasks are listed by the
reviewing commands, and accepted by ``release publish``, in this order:

1. answers (a gap answered by a person),
2. verified corrections,
3. claims with a passing check,
4. claims supported by work references;

ties by proposal id. The key is ``"<rank>:<class>:<proposal_id>"``, so it
sorts as written and reads on its own; ``publish`` records it on the release.

A proposal *touches* a practice or control task of the configured estate
when the task, tagged as the gate tags it on the current release
(``task_tags``), shares a subject with one of the proposal's facts and has
the fact's domain. ``publish`` refuses (``OutOfOrder``) while an overlapping
proposal with a smaller key is ``gated`` or ``approved``: it is ready, so it
goes first. A ``drafted`` one does not block yet (it may never pass its gate),
nor does one that failed its gate, was rejected, was subsumed or was
published.
"""

from __future__ import annotations

import json

from vannus.config import Config
from vannus.loop import facts as F

CLASSES = ("answer", "correction", "checked_claim", "supported_claim")
BLOCKING_STATES = ("gated", "approved")
LISTED_STATES = ("drafted", "gate_failed", "gated", "approved", "subsumed")


def _latest(store, states: tuple[str, ...] | None = None) -> list[dict]:
    rows = store.query(
        "SELECT p.* FROM {catalog}.loop.proposal p WHERE p.rev = (SELECT MAX(rev) FROM {catalog}.loop.proposal q "
        "WHERE q.proposal_id = p.proposal_id) ORDER BY p.proposal_id"
    )
    out = []
    for r in rows:
        if states is None or r["state"] in states:
            r = dict(r)
            r["bundle"] = json.loads(r["bundle_json"])
            out.append(r)
    return out


def proposal_class(store, signal_ids: list[str]) -> str:
    """The best class among a proposal's signals (an unknown signal counts as
    a claim supported by work references)."""
    best = len(CLASSES) - 1
    for sid in signal_ids:
        rows = store.query("SELECT kind, check_passed FROM {catalog}.loop.signal WHERE signal_id = ?", [sid])
        if not rows:
            continue
        kind, checked = rows[0]["kind"], rows[0]["check_passed"]
        if kind == "answer":
            rank = 0
        elif kind == "correction":
            rank = 1
        elif kind == "note_claim" and checked:
            rank = 2
        else:
            rank = 3
        best = min(best, rank)
    return CLASSES[best]


def order_key(store, proposal_id: str, signal_ids: list[str] | None = None) -> str:
    if signal_ids is None:
        rows = store.query(
            "SELECT signal_ids_json FROM {catalog}.loop.proposal WHERE proposal_id = ? ORDER BY rev DESC LIMIT 1",
            [proposal_id],
        )
        signal_ids = json.loads(rows[0]["signal_ids_json"] or "[]") if rows else []
    cls = proposal_class(store, signal_ids)
    return f"{CLASSES.index(cls)}:{cls}:{proposal_id}"


class _Touch:
    """Practice and control tasks with their tags, computed once per call."""

    def __init__(self, store, cfg: Config):
        from vannus.bench import load_tasks
        from vannus.loop.gate import task_tags

        base_facts = F.served_facts(store, F.current_release(store))
        self.tasks = [t for t in load_tasks(cfg=cfg) if t.split in ("practice", "control")]
        self.tags = {t.task_id: task_tags(store, t, base_facts) for t in self.tasks}

    def touched(self, bundle: dict) -> list[str]:
        out = set()
        for f in bundle["facts"]:
            about = set(f["about"])
            for t in self.tasks:
                if t.domain == f["domain"] and self.tags[t.task_id] & about:
                    out.add(t.task_id)
        return sorted(out)


def queue(store, cfg: Config) -> dict:
    """What ``vannus review list`` prints: open proposals in publish order,
    each with the tasks it touches and the overlapping proposals that go
    before it, plus a count of every proposal by state (``subsumed`` apart)."""
    touch = _Touch(store, cfg)
    items = []
    for p in _latest(store, LISTED_STATES):
        sids = json.loads(p["signal_ids_json"] or "[]")
        items.append({
            "proposal_id": p["proposal_id"], "rev": p["rev"], "state": p["state"],
            "order_key": order_key(store, p["proposal_id"], sids),
            "base_release_id": p["base_release_id"], "digest": p["digest"],
            "tasks": touch.touched(p["bundle"]),
        })
    items.sort(key=lambda i: i["order_key"])
    for i, item in enumerate(items):
        item["after"] = [o["proposal_id"] for o in items[:i]
                         if o["state"] in ("drafted",) + BLOCKING_STATES and set(o["tasks"]) & set(item["tasks"])]
    counts: dict[str, int] = {}
    for p in _latest(store):
        counts[p["state"]] = counts.get(p["state"], 0) + 1
    return {"release_id": F.current_release(store), "proposals": items, "counts": dict(sorted(counts.items()))}


def blockers(store, cfg: Config, proposal_id: str) -> list[str]:
    """Overlapping proposals that are ready (gated or approved) and come
    before ``proposal_id`` in the publish order."""
    latest = {p["proposal_id"]: p for p in _latest(store)}
    me = latest.get(proposal_id)
    if me is None:
        return []
    others = [p for pid, p in latest.items() if pid != proposal_id and p["state"] in BLOCKING_STATES]
    if not others:
        return []
    my_key = order_key(store, proposal_id, json.loads(me["signal_ids_json"] or "[]"))
    earlier = [p for p in others
               if order_key(store, p["proposal_id"], json.loads(p["signal_ids_json"] or "[]")) < my_key]
    if not earlier:
        return []
    touch = _Touch(store, cfg)
    mine = set(touch.touched(me["bundle"]))
    return sorted(p["proposal_id"] for p in earlier if mine & set(touch.touched(p["bundle"])))


__all__ = ["order_key", "proposal_class", "queue", "blockers", "CLASSES"]
