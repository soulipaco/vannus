"""Releases (DESIGN §5 steps 6–7, §7.5).

``publish`` checks the approval (state and digest) and that the proposal's
base release is still current, writes one canonical JSON file per fact the
new release holds into the knowledge repository, commits, records an
immutable release with the commit and the digest, and moves ``stable``.
Overlapping proposals are accepted in the publish order of
``vannus.loop.order`` (``OutOfOrder`` otherwise), and the published
proposal's order key is recorded on the release (phase 1c).
``rollback`` creates a new release equal to an earlier one. ``stop``
withdraws one fact at once, independent of releases; ``lift`` undoes it.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from vannus import _git
from vannus._util import canonical_json, loads, utc_now
from vannus.config import Config
from vannus.errors import DigestMismatch, NotApproved, OutOfOrder, StaleBase, ValidationError
from vannus.loop import facts as F
from vannus.loop.bundle import bundle_digest, bundle_fact_ids
from vannus.loop.review import current_proposal

current_release = F.current_release


def _next_release_id(store) -> str:
    n = store.scalar("SELECT COUNT(*) FROM {catalog}.loop.release") or 0
    return f"rel-{n:04d}"


def fact_file(fid: str) -> str:
    return f"facts/{fid.split(':', 1)[1]}.json"


def _write_repo(cfg: Config, release_id: str, items: list[str], contents: dict[str, dict], message: str,
                ts: datetime) -> str:
    """Make ``facts/`` hold exactly the release's items and commit."""
    repo = cfg.knowledge_dir
    _git.init_repo(repo)
    facts_dir = repo / "facts"
    facts_dir.mkdir(exist_ok=True)
    wanted = {Path(fact_file(fid)).name: fid for fid in items}
    for existing in facts_dir.glob("*.json"):
        if existing.name not in wanted:
            existing.unlink()
    for name, fid in wanted.items():
        body = dict(contents[fid])
        body["fact_id"] = fid
        (facts_dir / name).write_text(canonical_json(body) + "\n", encoding="utf-8", newline="\n")
    return _git.commit_all(repo, f"release {release_id}: {message}", when=ts)


def _contents(store, fids: list[str]) -> dict[str, dict]:
    return {fid: loads(row["props_json"], {}) for fid, row in F.fact_rows(store, fids).items()}


def publish(store, cfg: Config, proposal_id: str, now: datetime | None = None) -> str:
    """Publish an approved proposal; returns the new release id."""
    p = current_proposal(store, proposal_id)
    if p["state"] != "approved":
        raise NotApproved(f"proposal {proposal_id} is {p['state']}, not approved")
    decision = store.query(
        "SELECT digest FROM {catalog}.loop.decision WHERE proposal_id = ? AND rev = ? AND decision = 'approve' "
        "ORDER BY decided_at DESC LIMIT 1",
        [proposal_id, p["rev"]],
    )
    if not decision:
        raise NotApproved(f"proposal {proposal_id} rev {p['rev']} has no approval")
    if decision[0]["digest"] != p["digest"] or bundle_digest(p["bundle"]) != p["digest"]:
        raise DigestMismatch(f"approved digest does not match proposal {proposal_id} rev {p['rev']}")
    current = F.current_release(store)
    if p["base_release_id"] != current:
        raise StaleBase(f"proposal {proposal_id} is based on {p['base_release_id']}, current is {current}; rebase it")
    from vannus.loop.order import blockers, order_key

    first = blockers(store, cfg, proposal_id)
    if first:
        raise OutOfOrder(f"proposal {proposal_id} touches the same tasks as {', '.join(first)}, which come first in "
                         "the publish order; publish, reject or revise those first (vannus review list)")
    key = order_key(store, proposal_id, json.loads(p["signal_ids_json"] or "[]"))

    ts = utc_now(now)
    new_ids = bundle_fact_ids(p["bundle"])
    items = sorted(set(F.release_items(store, current)) | set(new_ids))
    release_id = _next_release_id(store)
    contents = _contents(store, items)
    for f in p["bundle"]["facts"]:
        contents[F.fact_id(f)] = F.normalise_fact(f)
    commit = _write_repo(cfg, release_id, items, contents, f"publish {proposal_id} rev {p['rev']}", ts)
    with store.transaction():
        store.execute(
            "INSERT INTO {catalog}.loop.release (release_id, parent_id, kind, proposal_id, digest, git_commit, "
            "created_at, order_key) VALUES (?, ?, 'publish', ?, ?, ?, ?, ?)",
            [release_id, current, proposal_id, p["digest"], commit, ts, key],
        )
        store.executemany("INSERT INTO {catalog}.loop.release_item VALUES (?, ?)", [[release_id, f] for f in items])
        for f in p["bundle"]["facts"]:
            F.upsert_fact(store, f, "approved", ts)
        F.set_fact_status(store, new_ids, "approved", verified_at=ts)
        store.execute(
            "UPDATE {catalog}.loop.proposal SET state = 'published' WHERE proposal_id = ? AND rev = ?",
            [proposal_id, p["rev"]],
        )
        for sid in json.loads(p["signal_ids_json"] or "[]"):
            store.execute("UPDATE {catalog}.loop.signal SET state = 'closed' WHERE signal_id = ?", [sid])
        store.execute("UPDATE {catalog}.loop.channel SET release_id = ?, moved_at = ? WHERE name = 'stable'",
                      [release_id, ts])
    return release_id


def rollback(store, cfg: Config, to_release_id: str, now: datetime | None = None) -> str:
    """A new release equal to ``to_release_id``; ``stable`` moves to it."""
    if not store.scalar("SELECT COUNT(*) FROM {catalog}.loop.release WHERE release_id = ?", [to_release_id]):
        raise ValidationError(f"unknown release: {to_release_id}")
    ts = utc_now(now)
    current = F.current_release(store)
    items = F.release_items(store, to_release_id)
    release_id = _next_release_id(store)
    commit = _write_repo(cfg, release_id, items, _contents(store, items), f"rollback to {to_release_id}", ts)
    with store.transaction():
        store.execute(
            "INSERT INTO {catalog}.loop.release (release_id, parent_id, kind, proposal_id, digest, git_commit, "
            "created_at) VALUES (?, ?, 'rollback', NULL, NULL, ?, ?)",
            [release_id, current, commit, ts],
        )
        store.executemany("INSERT INTO {catalog}.loop.release_item VALUES (?, ?)", [[release_id, f] for f in items])
        store.execute("UPDATE {catalog}.loop.channel SET release_id = ?, moved_at = ? WHERE name = 'stable'",
                      [release_id, ts])
    return release_id


def stop(store, fact_id: str, reason: str, now: datetime | None = None) -> None:
    """Withdraw one fact at once, without a new release."""
    if not isinstance(fact_id, str) or not fact_id.startswith("fact:"):
        raise ValidationError("fact_id must be a fact id")
    if not isinstance(reason, str) or not reason.strip():
        raise ValidationError("reason must be a non-empty string")
    if not F.fact_rows(store, [fact_id]):
        raise ValidationError(f"unknown fact: {fact_id}")
    if fact_id in F.stopped_ids(store):
        return
    store.execute("INSERT INTO {catalog}.loop.stop VALUES (?, ?, ?, NULL)", [fact_id, reason[:300], utc_now(now)])


def lift(store, fact_id: str, now: datetime | None = None) -> None:
    """Lift an active stop on a fact."""
    store.execute(
        "UPDATE {catalog}.loop.stop SET lifted_at = ? WHERE fact_id = ? AND lifted_at IS NULL", [utc_now(now), fact_id]
    )


__all__ = ["publish", "rollback", "stop", "lift", "current_release"]
