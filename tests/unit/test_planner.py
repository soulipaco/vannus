"""The planner is pure: these tests build served assets by hand."""

import ast
from pathlib import Path

import pytest

from vannus.bench import load_tasks
from vannus.client import planner
from vannus.client.planner import plan, plan_descriptor

O, L = "table:estate.sales.orders", "table:estate.sales.order_lines"
C, V1 = "table:estate.sales.customers", "table:estate.sales.customers_v1"
EDGE = f"edge:{O}|JOINS_WITH|{L}"


def asset(nid, edges=(), facts=(), props=None):
    return {"status": "ok", "release_id": "r", "node": {"id": nid, "kind": "x", "name": nid, "props": props or {}},
            "edges": [{"id": e, "rel": e.split("|")[1], "other_id": "", "direction": "out",
                       "props": {"on": [on]} if on else {}} for e, on in edges],
            "facts": list(facts), "truncated": False}


def contains(table, *cols):
    return [(f"edge:{table}|CONTAINS|column:{table.split(':', 1)[1]}.{c}", None) for c in cols]


def fact(fid, about, predicate, value, domain="sales", qualifiers=None):
    return {"fact_id": fid, "about": about, "predicate": predicate, "value": value, "qualifiers": qualifiers or {},
            "domain": domain, "statement": "s", "release_id": "r", "last_verified_at": None}


def estate_assets(*facts):
    joins = [(EDGE, "order_id"), (f"edge:{O}|JOINS_WITH|{C}", "customer_id"), (f"edge:{O}|JOINS_WITH|{V1}", "customer_id")]
    return {
        "metric:order_value": asset("metric:order_value", [("edge:metric:order_value|MEASURES|column:estate.sales.orders.amount", None)],
                                    props={"rev": "initial"}),
        "metric:line_count": asset("metric:line_count", props={"rev": "initial"}),
        "metric:order_count": asset("metric:order_count", props={"rev": "initial"}),
        "metric:customer_count": asset("metric:customer_count", props={"rev": "initial"}),
        "metric:revenue_by_region": asset("metric:revenue_by_region",
                                          [("edge:metric:revenue_by_region|MEASURES|column:estate.sales.orders.amount", None)]),
        O: asset(O, joins + contains(O, "order_id", "customer_id", "customer_key", "amount", "deleted_at"), facts),
        L: asset(L, [(EDGE, "order_id")] + contains(L, "line_id", "order_id", "color"), facts),
        C: asset(C, [(f"edge:{O}|JOINS_WITH|{C}", "customer_id")] + contains(C, "customer_key", "customer_id", "region"), facts),
        V1: asset(V1, [(f"edge:{O}|JOINS_WITH|{V1}", "customer_id")] + contains(V1, "customer_id", "region"), facts),
    }


TASKS = {t.task_id: t.visible() for t in load_tasks()}


def test_baseline_templates():
    a = estate_assets()
    assert plan(TASKS["P4"], a).sql == ("SELECT COALESCE(SUM(o.amount), 0) FROM estate.sales.orders o JOIN "
                                        "estate.sales.order_lines l ON l.order_id = o.order_id WHERE l.color = :color")
    assert plan(TASKS["C1"], a).sql == ("SELECT COUNT(*) FROM estate.sales.order_lines l JOIN estate.sales.orders o "
                                        "ON o.order_id = l.order_id WHERE l.color = :color")
    assert plan(TASKS["P5"], a).sql == "SELECT COUNT(*) FROM estate.sales.orders o"
    assert plan(TASKS["H5"], a).sql == "SELECT COUNT(*) FROM estate.sales.orders o WHERE o.customer_id = :customer_id"
    assert plan(TASKS["P3"], a).sql == ("SELECT COALESCE(SUM(o.amount), 0) FROM estate.sales.orders o JOIN "
                                        "estate.sales.customers c ON c.customer_id = o.customer_id WHERE c.region = :region")
    assert plan(TASKS["H2"], a).sql == ("SELECT COUNT(DISTINCT c.customer_id) FROM estate.sales.customers_v1 c "
                                        "WHERE c.region = :region")


def test_join_role_respects_metric_qualifier():
    f = fact("fact:t4", [EDGE], "join_role", "filter_only", qualifiers={"metric": "metric:order_value"})
    a = estate_assets(f)
    p4 = plan(TASKS["P4"], a)
    assert "WHERE EXISTS (SELECT 1 FROM estate.sales.order_lines l WHERE l.order_id = o.order_id AND l.color = :color)" in p4.sql
    assert p4.applied_fact_ids == ["fact:t4"]
    c1 = plan(TASKS["C1"], a)
    assert "EXISTS" not in c1.sql and c1.ignored_fact_ids == ["fact:t4"]
    unqualified = estate_assets(fact("fact:t4b", [EDGE], "join_role", "filter_only"))
    assert plan(TASKS["C1"], unqualified).sql == (
        "SELECT COUNT(*) FROM estate.sales.orders o WHERE EXISTS (SELECT 1 FROM estate.sales.order_lines l "
        "WHERE l.order_id = o.order_id AND l.color = :color)")


def test_unit_only_for_currency_tasks():
    a = estate_assets(fact("fact:t1", ["column:estate.sales.orders.amount"], "unit", "cents"))
    assert plan(TASKS["P1"], a).sql.startswith("SELECT ROUND(COALESCE(SUM(o.amount), 0) / 100.0, 2) FROM")
    p4 = plan(TASKS["P4"], a)
    assert "ROUND" not in p4.sql and p4.ignored_fact_ids == ["fact:t1"]
    other = estate_assets(fact("fact:cur", ["column:estate.sales.orders.amount"], "unit", "currency"))
    assert "ROUND" not in plan(TASKS["P1"], other).sql


def test_supersession_unique_key_and_soft_delete():
    t2 = fact("fact:t2", [V1], "superseded_by", C)
    t3 = fact("fact:t3", ["column:estate.sales.customers.customer_key", C], "unique_key", "customer_key")
    t5 = fact("fact:t5", [O], "soft_delete_column", "deleted_at")
    a = estate_assets(t2, t3, t5)
    p2 = plan(TASKS["P2"], a)
    assert p2.sql == ("SELECT COALESCE(SUM(o.amount), 0) FROM estate.sales.orders o JOIN estate.sales.customers c "
                      "ON c.customer_key = o.customer_key WHERE c.region = :region AND o.deleted_at IS NULL")
    assert p2.applied_fact_ids == ["fact:t2", "fact:t3", "fact:t5"]
    assert plan(TASKS["H2"], a).sql == "SELECT COUNT(DISTINCT c.customer_id) FROM estate.sales.customers c WHERE c.region = :region"
    d = plan_descriptor(TASKS["P2"], a)
    assert d == {"metric": "revenue_by_region", "metric_rev": None, "sources": [O, C], "join_key": "customer_key",
                 "strategy": "join", "row_filters": ["deleted_at"], "unit_conversion": "none"}


def test_supersession_hops_are_bounded():
    chain = [fact(f"fact:h{i}", [f"table:estate.sales.t{i}"], "superseded_by", f"table:estate.sales.t{i + 1}") for i in range(5)]
    task = {"metric": "customer_count", "params": {"region": "x"}, "sources": ["table:estate.sales.t0"],
            "output_unit": "stored", "domain": "sales"}
    a = {"x": asset("table:estate.sales.t0", facts=chain)}
    assert "FROM estate.sales.t3 c" in plan(task, a).sql


def test_other_domain_and_unknown_predicates_are_ignored():
    a = estate_assets(fact("fact:fin", ["column:estate.sales.orders.amount"], "unit", "cents", domain="finance_reporting"),
                      fact("fact:odd", [O], "colour_of", "blue"))
    p = plan(TASKS["P1"], a)
    assert "ROUND" not in p.sql and p.applied_fact_ids == [] and p.ignored_fact_ids == ["fact:fin", "fact:odd"]


def test_deterministic_and_task_id_blind():
    a = estate_assets(fact("fact:t5", [O], "soft_delete_column", "deleted_at"))
    p5 = TASKS["P5"]
    renamed = {**p5.__dict__, "task_id": "ZZ", "split": "heldout"}
    assert plan(p5, a) == plan(p5, a) == plan(renamed, a)


def test_missing_assets_raise_plan_error():
    with pytest.raises(planner.PlanError):
        plan(TASKS["P4"], {})


def test_planner_imports_no_reference_data():
    tree = ast.parse(Path(planner.__file__).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module or "")
    assert not any(n.startswith("vannus") for n in names), names
    code = [n for n in ast.walk(tree) if isinstance(n, (ast.Attribute, ast.Name, ast.Constant))]
    assert not any(getattr(n, "attr", None) == "task_id" or getattr(n, "id", None) == "task_id"
                   or getattr(n, "value", None) in ("task_id", "expected", "depends_on") for n in code)
