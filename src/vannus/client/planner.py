"""The deterministic planner (DESIGN §7.7).

``plan(task, assets)`` is a pure function. Its output depends only on the
task's visible fields (``metric``, ``params``, ``sources``, ``output_unit``,
``domain``) and on what ``get_asset`` served: nodes, edges and facts. It
imports nothing from ``vannus.estate`` or ``vannus.bench``, never sees
``expected`` or ``depends_on`` and does not branch on ``task_id``.

The planner first builds a *plan descriptor* (the same closed vocabulary that
check receipts carry: ``metric``, ``metric_rev``, ``sources``, ``join_key``,
``strategy``, ``row_filters``, ``unit_conversion``) and renders SQL from it.
Only the five rewrites of §7.7 exist; a fact with any other predicate, or in
another domain than the task's, is ignored.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

SUPPORTED_PREDICATES = ("unit", "superseded_by", "unique_key", "join_role", "soft_delete_column")
MAX_SUPERSEDE_HOPS = 3

# Base templates (§7.7): how each metric aggregates, which table the task's
# parameters filter, and the alias each role gets.
#   shape "pair":   a fact table (edge source, alias o) and one other table
#   shape "single": one table
_METRICS: dict[str, dict[str, Any]] = {
    "order_value":       {"shape": "pair", "agg": "measure_sum", "base": "fact", "other_alias": "l", "filter_on": "other"},
    "line_count":        {"shape": "pair", "agg": "count", "base": "other", "other_alias": "l", "filter_on": "other"},
    "revenue_by_region": {"shape": "pair", "agg": "measure_sum", "base": "fact", "other_alias": "c", "filter_on": "other"},
    "order_count":       {"shape": "single", "agg": "count", "alias": "o"},
    "customer_count":    {"shape": "single", "agg": "count_distinct_customer", "alias": "c"},
}


@dataclass(frozen=True)
class Plan:
    sql: str
    applied_fact_ids: list[str] = field(default_factory=list)
    ignored_fact_ids: list[str] = field(default_factory=list)


class PlanError(ValueError):
    """The task cannot be planned from what was served."""


def _get(task: Any, key: str, default: Any = None) -> Any:
    if isinstance(task, Mapping):
        return task.get(key, default)
    return getattr(task, key, default)


def _name(table_id: str) -> str:
    return table_id.split(":", 1)[1]


def _parse_edge(eid: str) -> tuple[str, str, str] | None:
    if not eid.startswith("edge:"):
        return None
    parts = eid[len("edge:"):].split("|")
    return (parts[0], parts[1], parts[2]) if len(parts) == 3 else None


class _Served:
    """Index over the served assets."""

    def __init__(self, assets: Mapping[str, dict] | Iterable[dict]):
        values = list(assets.values()) if isinstance(assets, Mapping) else list(assets)
        self.assets = {a["node"]["id"]: a for a in values if a and a.get("status") == "ok" and a.get("node")}
        self.facts: dict[str, dict] = {}
        self.joins: dict[tuple[str, str], tuple[str, list[str]]] = {}
        self.columns: dict[str, set[str]] = {}
        self.measures: dict[str, str] = {}
        for nid, a in self.assets.items():
            for f in a.get("facts") or []:
                self.facts.setdefault(f["fact_id"], f)
            for e in a.get("edges") or []:
                parsed = _parse_edge(e["id"])
                if not parsed:
                    continue
                src, rel, dst = parsed
                if rel == "JOINS_WITH":
                    on = list((e.get("props") or {}).get("on") or [])
                    self.joins[(src, dst)] = (e["id"], on)
                elif rel == "CONTAINS":
                    self.columns.setdefault(src, set()).add(dst.rsplit(".", 1)[-1])
                elif rel == "MEASURES":
                    self.measures[src] = dst

    def rev(self, metric_id: str) -> str | None:
        a = self.assets.get(metric_id)
        return (a["node"].get("props") or {}).get("rev") if a else None


def _describe(task: Any, assets: Mapping[str, dict] | Iterable[dict]) -> tuple[dict, dict, set[str], list[str]]:
    """Return (descriptor, render info, applied fact ids, all served fact ids)."""
    metric = _get(task, "metric")
    if metric not in _METRICS:
        raise PlanError(f"no base template for metric {metric!r}")
    spec = _METRICS[metric]
    domain = _get(task, "domain", "sales") or "sales"
    unit = _get(task, "output_unit", "stored") or "stored"
    metric_id = f"metric:{metric}"
    served = _Served(assets)
    facts = [f for f in served.facts.values() if f.get("domain") == domain and f.get("predicate") in SUPPORTED_PREDICATES]

    def facts_about(subject: str, predicate: str) -> list[dict]:
        return sorted((f for f in facts if subject in f["about"] and f["predicate"] == predicate),
                      key=lambda f: f["fact_id"])

    applied: set[str] = set()

    # 1. superseded_by: replace a source table, up to three hops.
    sources = []
    for s in list(_get(task, "sources", []) or []):
        for _hop in range(MAX_SUPERSEDE_HOPS):
            repl = facts_about(s, "superseded_by")
            if not repl:
                break
            applied.add(repl[0]["fact_id"])
            s = repl[0]["value"]
        sources.append(s)

    info: dict[str, Any] = {"metric": metric, "spec": spec, "params": dict(_get(task, "params", {}) or {})}
    join_key = None
    strategy = "join"
    if spec["shape"] == "pair":
        if len(sources) != 2:
            raise PlanError(f"metric {metric} needs two sources, got {len(sources)}")
        pair = [(a, b) for a in sources for b in sources if (a, b) in served.joins]
        if not pair:
            raise PlanError("no JOINS_WITH edge between the task's sources was served")
        fact_t, other_t = pair[0]
        edge, on = served.joins[(fact_t, other_t)]
        if not on:
            raise PlanError(f"edge {edge} has no join columns")
        join_key = on[0]
        # 2. unique_key on the dimension: join on that column if the fact table has it.
        for f in facts_about(other_t, "unique_key"):
            col = f["value"]
            if col in served.columns.get(fact_t, set()) and col in served.columns.get(other_t, set()):
                join_key = col
                applied.add(f["fact_id"])
                break
        # 3. join_role = filter_only on the edge, for the qualifier's metric
        #    (or, with no qualifier, for every metric using the edge).
        for f in facts_about(edge, "join_role"):
            if f["value"] != "filter_only":
                continue
            q = (f.get("qualifiers") or {}).get("metric")
            if q is None or q == metric_id:
                strategy = "exists"
                applied.add(f["fact_id"])
                break
        info.update(fact_t=fact_t, other_t=other_t, tables=[fact_t, other_t])
    else:
        if len(sources) != 1:
            raise PlanError(f"metric {metric} needs one source, got {len(sources)}")
        info.update(table=sources[0], tables=[sources[0]])

    # 4. soft_delete_column on a table the query reads.
    row_filters: list[tuple[str, str]] = []
    for t in info["tables"]:
        for f in facts_about(t, "soft_delete_column"):
            col = f["value"]
            if col in served.columns.get(t, set()) and (t, col) not in row_filters:
                row_filters.append((t, col))
                applied.add(f["fact_id"])
    info["row_filters"] = sorted(row_filters)

    # 5. unit = cents on the measured column, when the task wants currency.
    conversion = "none"
    measure_col = served.measures.get(metric_id)
    info["measure"] = measure_col.rsplit(".", 1)[-1] if measure_col else None
    if spec["agg"] == "measure_sum":
        if measure_col is None:
            raise PlanError(f"metric {metric} has no served MEASURES edge")
        if unit == "currency":
            for f in facts_about(measure_col, "unit"):
                if f["value"] == "cents":
                    conversion = "cents_to_currency"
                    applied.add(f["fact_id"])
                    break

    descriptor = {
        "metric": metric,
        "metric_rev": served.rev(metric_id),
        "sources": sources,
        "join_key": join_key,
        "strategy": strategy,
        "row_filters": sorted({c for _t, c in row_filters}),
        "unit_conversion": conversion,
    }
    return descriptor, info, applied, sorted(served.facts)


def _render(descriptor: dict, info: dict) -> str:
    spec = info["spec"]
    params = info["params"]
    filters = info["row_filters"]
    measure = info["measure"]

    def agg(alias_measure: str) -> str:
        if spec["agg"] == "measure_sum":
            expr = f"COALESCE(SUM({alias_measure}.{measure}), 0)"
            if descriptor["unit_conversion"] == "cents_to_currency":
                expr = f"ROUND({expr} / 100.0, 2)"
            return expr
        if spec["agg"] == "count":
            return "COUNT(*)"
        return "COUNT(DISTINCT c.customer_id)"

    def param_conds(alias: str) -> list[str]:
        return [f"{alias}.{k} = :{k}" for k in sorted(params)]

    def row_conds(table: str, alias: str) -> list[str]:
        return [f"{alias}.{c} IS NULL" for t, c in filters if t == table]

    if spec["shape"] == "single":
        a, t = spec["alias"], info["table"]
        conds = param_conds(a) + row_conds(t, a)
        sql = f"SELECT {agg(a)} FROM {_name(t)} {a}"
        return sql + (" WHERE " + " AND ".join(conds) if conds else "")

    fact_t, other_t = info["fact_t"], info["other_t"]
    oa = spec["other_alias"]
    k = descriptor["join_key"]
    if descriptor["strategy"] == "exists":
        inner = [f"{oa}.{k} = o.{k}"] + param_conds(oa) + row_conds(other_t, oa)
        outer = [f"EXISTS (SELECT 1 FROM {_name(other_t)} {oa} WHERE {' AND '.join(inner)})"] + row_conds(fact_t, "o")
        return f"SELECT {agg('o')} FROM {_name(fact_t)} o WHERE " + " AND ".join(outer)
    if spec["base"] == "fact":
        frm = f"{_name(fact_t)} o JOIN {_name(other_t)} {oa} ON {oa}.{k} = o.{k}"
    else:
        frm = f"{_name(other_t)} {oa} JOIN {_name(fact_t)} o ON o.{k} = {oa}.{k}"
    conds = param_conds(oa) + row_conds(fact_t, "o") + row_conds(other_t, oa)
    return f"SELECT {agg('o')} FROM {frm}" + (" WHERE " + " AND ".join(conds) if conds else "")


def plan(task: Any, assets: Mapping[str, dict] | Iterable[dict]) -> Plan:
    """Plan a task from its visible fields and the served assets."""
    descriptor, info, applied, all_ids = _describe(task, assets)
    sql = _render(descriptor, info)
    return Plan(sql=sql, applied_fact_ids=sorted(applied),
                ignored_fact_ids=[f for f in all_ids if f not in applied])


def plan_descriptor(task: Any, assets: Mapping[str, dict] | Iterable[dict]) -> dict:
    """The plan descriptor a check receipt would carry for this plan."""
    return _describe(task, assets)[0]


__all__ = ["Plan", "PlanError", "plan", "plan_descriptor"]
