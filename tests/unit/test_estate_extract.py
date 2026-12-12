from unit_support import AMOUNT, CUSTOMERS, EDGE_T4, LINES, ORDERS, make_env

from vannus import _git
from vannus.bench import load_tasks, reference_value
from vannus.client.runner import run_task
from vannus.estate.build import build_estate, load_traps, rename_column
from vannus.extract import extract_all
from vannus.extract.lineage_sql import parse_lineage
from vannus.ontology.graph import subject_state


def test_estate_is_section_7_8(env):
    q = env.store.query
    assert q("SELECT COUNT(*) n, SUM(amount) s FROM {estate}.sales.orders") == [{"n": 8, "s": 5250}]
    assert q("SELECT COUNT(*) n FROM {estate}.sales.order_lines") == [{"n": 12}]
    assert q("SELECT COUNT(*) n, COUNT(DISTINCT customer_id) d FROM {estate}.sales.customers") == [{"n": 7, "d": 4}]
    assert q("SELECT region FROM {estate}.sales.customers_v1 ORDER BY customer_id") == \
        [{"region": "east"}, {"region": "south"}, {"region": "east"}, {"region": "west"}]
    assert q("SELECT order_id FROM {estate}.sales.orders WHERE deleted_at IS NOT NULL") == [{"order_id": 5}]
    assert q("SELECT COUNT(*) n FROM {estate}.finance.margins") == [{"n": 2}]
    assert q("SELECT SUM(qty) s FROM {estate}.inventory.stock") == [{"s": 36}]
    assert [t["id"] for t in load_traps()] == ["T1", "T2", "T3", "T4", "T5"]


def test_estate_repo_committed(env):
    assert (env.cfg.estate_repo_dir / "estate.sql").exists()
    assert _git.head(env.cfg.estate_repo_dir)


def test_extraction_ids_and_idempotence(env):
    for nid in (ORDERS, AMOUNT, "metric:order_value", "repo:estate_repo", "job:estate_build",
                "code:estate_repo/estate.sql#sales.orders"):
        assert subject_state(env.store, nid) == "live", nid
    assert subject_state(env.store, EDGE_T4) == "live"
    edge = env.store.query("SELECT props_json, truth_class FROM {catalog}.ontology.edge WHERE edge_id = ?", [EDGE_T4])
    assert edge == [{"props_json": '{"on":["order_id"]}', "truth_class": "observed"}]
    measures = env.store.query("SELECT edge_id FROM {catalog}.ontology.edge WHERE rel = 'MEASURES' ORDER BY edge_id")
    assert [m["edge_id"] for m in measures] == [f"edge:metric:order_value|MEASURES|{AMOUNT}",
                                                f"edge:metric:revenue_by_region|MEASURES|{AMOUNT}"]
    again = extract_all(env.store, env.cfg)
    assert again.added == {} and again.closed == {}
    ev = env.store.scalar("SELECT COUNT(*) FROM {catalog}.ontology.evidence WHERE subject_id = ?", [ORDERS])
    assert ev == 1


def test_rename_closes_and_adds(env):
    rename_column(env.cfg, "sales.customers", "customer_key", "ckey")
    rep = extract_all(env.store, env.cfg)
    assert rep.added == {"Table": 1, "Column": 1, "Edge:CONTAINS": 1}
    assert rep.closed == {"Table": 1, "Column": 1, "Edge:CONTAINS": 1}
    assert subject_state(env.store, "column:estate.sales.customers.customer_key") == "not_live"
    assert subject_state(env.store, "column:estate.sales.customers.ckey") == "live"
    assert subject_state(env.store, CUSTOMERS) == "live"


def test_lineage_parser():
    sql = ("CREATE TABLE {estate}.sales.a AS SELECT * FROM {estate}.sales.b JOIN {estate}.sales.c USING (k);\n"
           "INSERT INTO {estate}.sales.a SELECT * FROM {estate}.sales.d;")
    assert parse_lineage(sql) == [("sales.a", "sales.b", 0), ("sales.a", "sales.c", 0), ("sales.a", "sales.d", 1)]


def test_scale_3_preserves_every_trap(tmp_path):
    """At scale > 1 the baseline still differs from the reference on every
    trap task, and the reference matches the expected value at scale 1."""
    env = make_env(tmp_path)
    tasks = load_tasks()
    ref1 = {t.task_id: reference_value(env.store, t) for t in tasks}
    assert ref1 == {t.task_id: t.expected for t in tasks}
    env.store.close()
    big = make_env(tmp_path / "big")
    big.store.close()
    build_estate(big.cfg, scale=3, seed=7)
    from vannus.store import open_store
    store = open_store(big.cfg)
    assert store.scalar("SELECT COUNT(*) FROM {estate}.sales.orders") == 24
    from vannus.server.auth import LocalAuth
    from vannus.server.tools import ContextServer
    server = ContextServer(store, big.cfg, LocalAuth(big.cfg))
    for t in tasks:
        ref = reference_value(store, t)
        base = run_task(server, "tok-analyst", t).value
        if t.depends_on:
            assert base != ref, t.task_id
        else:
            assert base == ref, t.task_id
    store.close()
