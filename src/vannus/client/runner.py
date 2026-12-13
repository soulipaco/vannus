"""The deterministic client's runner (DESIGN §7.7).

``run_task`` calls ``get_asset`` through the server for the task's metric and
each source table (and for tables a served ``superseded_by`` fact points to,
up to three hops), passes the served assets to the pure planner, executes
the SQL read-only on the estate and scores it with the pass rule of §7.5.

Phase 1c: when a task parameter names no column of its tables (a fiscal
period, ``fiscal_year`` and ``quarter``), the runner also fetches those
tables' columns, so the planner can see which one is a date. Tasks whose
parameters are all columns (every estate1 task) make the same calls as before.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from vannus.bench import TaskSpec, task_from_dict
from vannus.client import planner

CURRENCY_TOLERANCE = 0.005
_READ_ONLY = re.compile(r"^\s*SELECT\b", re.I)


@dataclass(frozen=True)
class TaskResult:
    task_id: str
    sql: str | None
    value: float | None
    passed: bool
    applied_fact_ids: list[str] = field(default_factory=list)


def passes(value: float | None, expected: float | None, output_unit: str) -> bool:
    """The pass rule: ``None`` fails; currency within 0.005; stored exactly."""
    if value is None or expected is None:
        return False
    if output_unit == "currency":
        return abs(value - expected) <= CURRENCY_TOLERANCE
    return value == expected


def _fetch(view: Any, token: str, node_id: str, assets: dict) -> None:
    if node_id in assets:
        return
    resp = view.call("get_asset", {"node_id": node_id}, token)
    if resp.get("status") == "ok":
        assets[node_id] = resp


def run_task(server: Any, token: str, task: TaskSpec | dict, channel: str = "stable") -> TaskResult:
    if isinstance(task, dict):
        task = task_from_dict(task)
    view = server.view(channel)
    visible = task.visible()
    assets: dict[str, dict] = {}
    for nid in [f"metric:{visible.metric}", *visible.sources]:
        _fetch(view, token, nid, assets)
    # Follow served supersession facts so the replacement's own facts and
    # columns are known to the planner (up to three hops).
    for _hop in range(planner.MAX_SUPERSEDE_HOPS):
        targets = sorted({
            f["value"]
            for a in assets.values()
            for f in a.get("facts") or []
            if f.get("predicate") == "superseded_by" and f.get("domain") == visible.domain
            and f["value"] not in assets
        })
        if not targets:
            break
        for t in targets:
            _fetch(view, token, t, assets)
            assets.setdefault(t, {"status": "not_available"})
    assets = {k: v for k, v in assets.items() if v.get("status") == "ok"}
    columns = sorted({e["other_id"] for a in assets.values() if (a.get("node") or {}).get("kind") == "Table"
                      for e in a.get("edges") or [] if e.get("rel") == "CONTAINS" and e.get("direction") == "out"})
    names = {c.rsplit(".", 1)[-1] for c in columns}
    if any(k not in names for k in visible.params):
        for c in columns:
            _fetch(view, token, c, assets)

    try:
        p = planner.plan(visible, assets)
    except planner.PlanError:
        return TaskResult(task.task_id, None, None, False, [])
    value = execute_read_only(server.store, p.sql, visible.params)
    return TaskResult(
        task_id=task.task_id,
        sql=p.sql,
        value=value,
        passed=passes(value, task.expected, task.output_unit),
        applied_fact_ids=list(p.applied_fact_ids),
    )


def execute_read_only(store: Any, sql: str, params: dict | None) -> float | None:
    """Run one SELECT statement on the estate and return its single value."""
    if not _READ_ONLY.match(sql) or ";" in sql:
        return None
    try:
        rows = store.query(sql, dict(params) if params else None)
    except Exception:  # noqa: BLE001 - a failing query is a failed task, not a crash
        return None
    if not rows:
        return None
    value = next(iter(rows[0].values()))
    return float(value) if value is not None else None


__all__ = ["run_task", "TaskResult", "passes", "execute_read_only"]
