"""Human review bound to content (DESIGN §5 step 5, §7.5).

The reviewer approves a proposal id **and** its digest. Every revision (a
``revise`` or a ``rebase``) is a new ``rev`` in state ``drafted``; an
approval of an earlier rev no longer counts. A refused operation records
nothing.
"""

from __future__ import annotations

import json
from datetime import datetime

from vannus._util import canonical_json, utc_now
from vannus.errors import DigestMismatch, NotApproved, ValidationError
from vannus.loop import facts as F
from vannus.loop.bundle import bundle_digest, bundle_fact_ids, validate_bundle


def current_proposal(store, proposal_id: str) -> dict:
    """The latest rev of a proposal with its bundle parsed; ``ValidationError``
    if there is none."""
    if not isinstance(proposal_id, str):
        raise ValidationError("proposal_id must be a string")
    rows = store.query(
        "SELECT * FROM {catalog}.loop.proposal WHERE proposal_id = ? ORDER BY rev DESC LIMIT 1", [proposal_id]
    )
    if not rows:
        raise ValidationError(f"unknown proposal: {proposal_id}")
    row = dict(rows[0])
    row["bundle"] = json.loads(row["bundle_json"])
    row["gate"] = json.loads(row["gate_json"]) if row["gate_json"] else None
    return row


def show(store, proposal_id: str) -> dict:
    p = current_proposal(store, proposal_id)
    return {
        "proposal_id": p["proposal_id"],
        "rev": p["rev"],
        "state": p["state"],
        "bundle": p["bundle"],
        "digest": p["digest"],
        "fact_ids": bundle_fact_ids(p["bundle"]),
        "gate": p["gate"],
    }


def _role(reviewer_role: str) -> str:
    if not isinstance(reviewer_role, str) or not reviewer_role.strip():
        raise ValidationError("reviewer_role must be a non-empty string")
    return reviewer_role


def approve(store, proposal_id: str, digest: str, reviewer_role: str, now: datetime | None = None) -> None:
    """Approve the current rev if it is ``gated`` and ``digest`` is its digest."""
    role = _role(reviewer_role)
    p = current_proposal(store, proposal_id)
    if p["state"] != "gated":
        raise NotApproved(f"proposal {proposal_id} is {p['state']}, not gated")
    if not isinstance(digest, str) or digest != p["digest"] or bundle_digest(p["bundle"]) != p["digest"]:
        raise DigestMismatch(f"digest does not match proposal {proposal_id} rev {p['rev']}")
    ts = utc_now(now)
    with store.transaction():
        store.execute(
            "INSERT INTO {catalog}.loop.decision VALUES (?, ?, ?, 'approve', ?, NULL, ?)",
            [proposal_id, p["rev"], p["digest"], role, ts],
        )
        store.execute(
            "UPDATE {catalog}.loop.proposal SET state = 'approved' WHERE proposal_id = ? AND rev = ?",
            [proposal_id, p["rev"]],
        )


def reject(store, proposal_id: str, reviewer_role: str, reason: str, now: datetime | None = None) -> None:
    role = _role(reviewer_role)
    if not isinstance(reason, str) or not reason.strip():
        raise ValidationError("reason must be a non-empty string")
    p = current_proposal(store, proposal_id)
    if p["state"] in ("published", "rejected"):
        raise ValidationError(f"proposal {proposal_id} is already {p['state']}")
    ts = utc_now(now)
    signal_ids = json.loads(p["signal_ids_json"] or "[]")
    with store.transaction():
        store.execute(
            "INSERT INTO {catalog}.loop.decision VALUES (?, ?, ?, 'reject', ?, ?, ?)",
            [proposal_id, p["rev"], p["digest"], role, reason[:300], ts],
        )
        store.execute(
            "UPDATE {catalog}.loop.proposal SET state = 'rejected' WHERE proposal_id = ? AND rev = ?",
            [proposal_id, p["rev"]],
        )
        F.set_fact_status(store, bundle_fact_ids(p["bundle"]), "rejected", only_from=("candidate",))
        for sid in signal_ids:
            store.execute("UPDATE {catalog}.loop.signal SET state = 'closed' WHERE signal_id = ?", [sid])
        # A rejected answer must not silence the question (phase 1c).
        from vannus.loop.gaps import reopen_answered_gaps

        reopen_answered_gaps(store, signal_ids)


def _new_rev(store, p: dict, bundle: dict, now: datetime | None) -> int:
    ts = utc_now(now)
    rev = p["rev"] + 1
    old_ids = set(bundle_fact_ids(p["bundle"]))
    new_ids = set(bundle_fact_ids(bundle))
    with store.transaction():
        store.execute(
            "INSERT INTO {catalog}.loop.proposal VALUES (?, ?, ?, ?, ?, ?, 'drafted', NULL, ?)",
            [p["proposal_id"], rev, p["signal_ids_json"], bundle["base_release_id"], canonical_json(bundle),
             bundle_digest(bundle), ts],
        )
        for f in bundle["facts"]:
            existing = F.fact_rows(store, [F.fact_id(f)])
            if not existing or existing[F.fact_id(f)]["status"] in ("withdrawn", "rejected"):
                F.upsert_fact(store, f, "candidate", ts)
        F.set_fact_status(store, old_ids - new_ids, "withdrawn", only_from=("candidate",))
    return rev


def revise(store, proposal_id: str, bundle: dict, now: datetime | None = None) -> int:
    """Store a changed bundle as a new rev in state ``drafted``; any earlier
    approval is void. ``ValidationError`` if the bundle breaks the schema or
    changes ``base_release_id``. Returns the new rev."""
    p = current_proposal(store, proposal_id)
    if p["state"] in ("published", "rejected"):
        raise ValidationError(f"proposal {proposal_id} is {p['state']} and cannot be revised")
    b = validate_bundle(bundle)
    if b["base_release_id"] != p["base_release_id"]:
        raise ValidationError("revise cannot change base_release_id; use rebase")
    return _new_rev(store, p, b, now)


def rebase(store, proposal_id: str, now: datetime | None = None) -> int:
    """Move the proposal onto the current release as a new rev in state
    ``drafted``; it must be gated and approved again. Returns the new rev."""
    p = current_proposal(store, proposal_id)
    if p["state"] in ("published", "rejected"):
        raise ValidationError(f"proposal {proposal_id} is {p['state']} and cannot be rebased")
    b = dict(p["bundle"])
    b["base_release_id"] = F.current_release(store)
    return _new_rev(store, p, validate_bundle(b), now)


__all__ = ["show", "approve", "reject", "revise", "rebase", "current_proposal"]
