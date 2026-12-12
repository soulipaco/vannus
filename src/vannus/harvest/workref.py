"""Work references (DESIGN §3.1): the only link between a session, a receipt
and a usage row. Random, expiring, bound to a principal and a task kind, and
stored only in ``harvest_restricted``."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from vannus._util import utc_now
from vannus.errors import ValidationError
from vannus.server.auth import LocalAuth


def issue_work_ref(store, principal: str, task_kind: str, ttl_hours: int = 24, now: datetime | None = None) -> str:
    """Issue a work ref for ``principal`` (a principal name from
    ``principals.yml``, e.g. ``analyst1``) and any non-empty ``task_kind``."""
    if not isinstance(principal, str) or not principal:
        raise ValidationError("principal must be a principal name")
    if principal not in LocalAuth(store.cfg).principal_names():
        raise ValidationError(f"unknown principal: {principal!r}")
    if not isinstance(task_kind, str) or not task_kind:
        raise ValidationError("task_kind must be a non-empty string")
    if isinstance(ttl_hours, bool) or not isinstance(ttl_hours, (int, float)) or ttl_hours <= 0:
        raise ValidationError("ttl_hours must be positive")
    ts = utc_now(now)
    ref = "wr-" + secrets.token_hex(16)
    store.execute(
        "INSERT INTO {catalog}.harvest_restricted.work VALUES (?, ?, ?, ?, ?)",
        [ref, principal, task_kind, ts, ts + timedelta(hours=ttl_hours)],
    )
    return ref


def issued_refs(store) -> set[str]:
    return {r["work_ref"] for r in store.query("SELECT work_ref FROM {catalog}.harvest_restricted.work")}


__all__ = ["issue_work_ref", "issued_refs"]
