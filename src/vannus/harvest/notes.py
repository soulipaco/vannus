"""Notes as stored by ``submit_note`` (DESIGN §3.4, §7.6).

The context server validates, redacts and stores notes; this module reads
them back for the loop. A note's claims count as support only through an
issued work ref. Notes recorded under the evaluation team (sessions of a
measurement, which run as the evaluation principal) are left out: held-out
work must not feed the loop.
"""

from __future__ import annotations

from vannus._util import loads
from vannus.server.auth import EVAL_TEAM

_NOT_EVAL = "(team IS NULL OR team <> ?)"


def note_claims(store) -> list[dict]:
    """Every stored claim with its note id and work ref, oldest first."""
    out = []
    for n in store.query(
        "SELECT note_id, work_ref, received_at, claims_json FROM {catalog}.harvest.note "
        f"WHERE {_NOT_EVAL} ORDER BY received_at, note_id", [EVAL_TEAM]
    ):
        for c in loads(n["claims_json"], []) or []:
            out.append({**c, "note_id": n["note_id"], "work_ref": n["work_ref"], "received_at": n["received_at"]})
    return out


def note_gaps(store) -> list[dict]:
    out = []
    for n in store.query(
        "SELECT note_id, work_ref, received_at, gaps_json FROM {catalog}.harvest.note "
        f"WHERE {_NOT_EVAL} ORDER BY received_at, note_id", [EVAL_TEAM]
    ):
        for g in loads(n["gaps_json"], []) or []:
            out.append({**g, "note_id": n["note_id"], "work_ref": n["work_ref"], "received_at": n["received_at"]})
    return out


__all__ = ["note_claims", "note_gaps"]
