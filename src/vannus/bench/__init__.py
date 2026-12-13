"""Benchmark tasks (DESIGN §7.5, §7.8) and their reference SQL.

``load_tasks`` reads the packaged ``tasks.yml`` (or ``path``). The planner
never imports this module: the runner hands it a ``VisibleTask`` without
``expected`` or ``depends_on``.

Each task also carries a ``question``: one or two sentences an analyst would
ask, for a real agent (phase 1b). It names the metric and its parameters and
never the trap or its fix. The deterministic planner ignores it.

``reference_sql`` holds the ground-truth query per metric. At scale 1 it
reproduces the Expected column of §7.8; at ``scale > 1`` it is how expected
values are computed, never by the planner.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from vannus.errors import ValidationError

SPLITS = ("practice", "heldout", "control")
UNITS = ("stored", "currency")
_TASK_KEYS = {"task_id", "split", "metric", "params", "sources", "output_unit", "domain", "question", "expected",
              "depends_on"}


@dataclass(frozen=True)
class VisibleTask:
    """What the planner may see."""

    task_id: str
    split: str
    metric: str
    params: dict[str, Any]
    sources: list[str]
    output_unit: str = "stored"
    domain: str = "sales"
    question: str = ""


@dataclass(frozen=True)
class TaskSpec:
    task_id: str
    split: str
    metric: str
    params: dict[str, Any] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)
    output_unit: str = "stored"
    domain: str = "sales"
    question: str = ""
    expected: float | None = None
    depends_on: list[str] = field(default_factory=list)

    def visible(self) -> VisibleTask:
        return VisibleTask(
            task_id=self.task_id,
            split=self.split,
            metric=self.metric,
            params=dict(self.params),
            sources=list(self.sources),
            output_unit=self.output_unit,
            domain=self.domain,
            question=self.question,
        )


def task_from_dict(d: dict) -> TaskSpec:
    unknown = set(d) - _TASK_KEYS
    if unknown:
        raise ValidationError(f"unknown task field(s): {sorted(unknown)}")
    for key in ("task_id", "split", "metric"):
        if not isinstance(d.get(key), str) or not d[key]:
            raise ValidationError(f"task field {key} must be a non-empty string")
    if d["split"] not in SPLITS:
        raise ValidationError(f"task {d['task_id']}: split must be one of {SPLITS}")
    unit = d.get("output_unit", "stored")
    if unit not in UNITS:
        raise ValidationError(f"task {d['task_id']}: output_unit must be one of {UNITS}")
    expected = d.get("expected")
    return TaskSpec(
        task_id=d["task_id"],
        split=d["split"],
        metric=d["metric"],
        params=dict(d.get("params") or {}),
        sources=list(d.get("sources") or []),
        output_unit=unit,
        domain=d.get("domain") or "sales",
        question=str(d.get("question") or ""),
        expected=float(expected) if expected is not None else None,
        depends_on=list(d.get("depends_on") or []),
    )


def load_tasks(split: str | None = None, path: str | Path | None = None, cfg: Any = None) -> list[TaskSpec]:
    """Tasks from the packaged ``vannus/bench/tasks.yml`` or from ``path``,
    optionally filtered by split. With ``cfg``, the ``tasks.yml`` of the
    estate that ``estate_set`` selects (``vannus.bench`` for estate1)."""
    if split is not None and split not in SPLITS:
        raise ValidationError(f"split must be one of {SPLITS}")
    if path is None:
        package = cfg.tasks_package if cfg is not None else "vannus.bench"
        text = resources.files(package).joinpath("tasks.yml").read_text(encoding="utf-8")
    else:
        text = Path(path).read_text(encoding="utf-8")
    raw = yaml.safe_load(text) or {}
    tasks = [task_from_dict(d) for d in raw.get("tasks", [])]
    ids = [t.task_id for t in tasks]
    if len(ids) != len(set(ids)):
        raise ValidationError("duplicate task ids")
    return [t for t in tasks if split is None or t.split == split]


def get_task(task_id: str, path: str | Path | None = None, cfg: Any = None) -> TaskSpec:
    for t in load_tasks(path=path, cfg=cfg):
        if t.task_id == task_id:
            return t
    raise ValidationError(f"unknown task: {task_id}")


# -- reference SQL (ground truth) ------------------------------------------------------

def _name(table_id: str) -> str:
    return table_id.split(":", 1)[1]


def reference_sql(task: TaskSpec, estate: str = "estate") -> str:
    """The correct query for a task: every trap of §7.8 resolved. Parameters
    are ``:name`` placeholders bound from ``task.params``."""
    e = estate
    dims = [s for s in task.sources if "customers" in s]
    if dims and dims[0].endswith("customers_v1"):
        dim = f"{e}.sales.customers"  # T2: customers_v1 is superseded
    elif dims:
        dim = f"{e}." + _name(dims[0]).split(".", 1)[1]
    else:
        dim = None
    m = task.metric
    if m == "order_value":
        sql = (f"SELECT COALESCE(SUM(o.amount), 0) FROM {e}.sales.orders o WHERE EXISTS "
               f"(SELECT 1 FROM {e}.sales.order_lines l WHERE l.order_id = o.order_id AND l.color = :color) "
               f"AND o.deleted_at IS NULL")
    elif m == "line_count":
        sql = (f"SELECT COUNT(*) FROM {e}.sales.order_lines l JOIN {e}.sales.orders o ON o.order_id = l.order_id "
               f"WHERE l.color = :color AND o.deleted_at IS NULL")
    elif m == "order_count":
        where = " AND o.customer_id = :customer_id" if "customer_id" in task.params else ""
        sql = f"SELECT COUNT(*) FROM {e}.sales.orders o WHERE o.deleted_at IS NULL{where}"
    elif m == "revenue_by_region":
        sql = (f"SELECT COALESCE(SUM(o.amount), 0) FROM {e}.sales.orders o JOIN {dim} c "
               f"ON c.customer_key = o.customer_key WHERE c.region = :region AND o.deleted_at IS NULL")
    elif m == "customer_count":
        sql = f"SELECT COUNT(DISTINCT c.customer_id) FROM {dim} c WHERE c.region = :region"
    else:
        raise ValidationError(f"unknown metric: {m}")
    if task.output_unit == "currency":
        sql = sql.replace("COALESCE(SUM(o.amount), 0)", "ROUND(COALESCE(SUM(o.amount), 0) / 100.0, 2)", 1)
    return sql


def reference_value(store: Any, task: TaskSpec) -> float:
    """Run the reference SQL on the store's estate."""
    estate = store.cfg.estate_catalog
    rows = store.query(reference_sql(task, estate), dict(task.params) or None)
    value = next(iter(rows[0].values())) if rows else None
    return float(value) if value is not None else 0.0


__all__ = ["TaskSpec", "VisibleTask", "load_tasks", "get_task", "reference_sql", "reference_value", "task_from_dict"]
