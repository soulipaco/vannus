"""Keeping facts true (DESIGN §4.4, §7.5).

``verify`` re-checks every approved fact: a fact becomes ``stale`` when a
node or edge it is ``ABOUT`` is gone or changed since the fact was last
verified, or when its ``check_sql`` is false or fails. A stale fact stops
being served at once, without a new release.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from vannus._util import loads, utc_now
from vannus.config import Config, render_sql
from vannus.ontology.graph import current_edge, current_node

_READ_ONLY = re.compile(r"^\s*SELECT\b", re.I)


@dataclass(frozen=True)
class VerifyReport:
    checked: int = 0
    stale_ids: list[str] = field(default_factory=list)


def run_check(store, cfg: Config, check_sql: str | None) -> bool:
    """Render ``{estate}``/``{catalog}`` and run a single read-only SELECT;
    true only if its first value is true."""
    if not check_sql:
        return False
    sql = render_sql(check_sql, cfg).strip().rstrip(";").strip()
    if not _READ_ONLY.match(sql) or ";" in sql:
        return False
    try:
        rows = store.query(sql)
    except Exception:  # noqa: BLE001 - a failing check is a false check
        return False
    if not rows:
        return False
    return bool(next(iter(rows[0].values())))


def _subject_changed(store, subject: str, since: datetime | None) -> bool:
    row = current_edge(store, subject) if subject.startswith("edge:") else current_node(store, subject)
    if row is None or row["truth_class"] != "observed":
        return True
    if row["valid_to"] is not None or row["status"] != "live":
        return True
    return since is not None and row["valid_from"] > since


def verify(store, cfg: Config, now: datetime | None = None) -> VerifyReport:
    ts = utc_now(now)
    rows = store.query(
        "SELECT node_id, props_json, last_verified_at FROM {catalog}.ontology.node "
        "WHERE kind = 'Fact' AND truth_class = 'asserted' AND status = 'approved' ORDER BY node_id"
    )
    stale = []
    for r in rows:
        content = loads(r["props_json"], {})
        since = r["last_verified_at"]
        bad = any(_subject_changed(store, s, since) for s in content.get("about", []))
        if not bad and content.get("check_sql"):
            bad = not run_check(store, cfg, content["check_sql"])
        if bad:
            stale.append(r["node_id"])
            store.execute("UPDATE {catalog}.ontology.node SET status = 'stale' WHERE node_id = ?", [r["node_id"]])
        else:
            store.execute("UPDATE {catalog}.ontology.node SET last_verified_at = ? WHERE node_id = ?",
                          [ts, r["node_id"]])
    return VerifyReport(checked=len(rows), stale_ids=stale)


__all__ = ["verify", "VerifyReport", "run_check"]
