"""Deliverable 2 of B2-prepare: the bench server (emulated SQL tools). It runs
read-only SELECTs on the estate with capped rows, records answers, and refuses
writes, other catalogs and files."""

from __future__ import annotations

import asyncio
import json

import pytest
from http_support import serve_in_thread, session

from vannus.bench.server import BenchServer, build_bench_app, check_select, read_answers


@pytest.fixture
def bench(env):
    b = BenchServer(env.cfg, max_rows=5, answers_path=env.tmp / "answers.jsonl")
    yield b
    b.close()


def sql(b, text, token="tok-analyst"):
    return b.call("run_sql", {"sql": text}, token)


def test_select_runs_on_the_estate(bench, env):
    out = sql(bench, f"SELECT COUNT(*) AS n FROM {env.cfg.estate_catalog}.sales.orders")
    assert out == {"status": "ok", "columns": ["n"], "rows": [[8]], "row_count": 1, "truncated": False}
    assert sql(bench, "SELECT SUM(amount) FROM sales.orders")["rows"] == [[5250]]
    with_cte = sql(bench, "WITH x AS (SELECT * FROM sales.orders) SELECT COUNT(*) FROM x")
    assert with_cte["rows"] == [[8]]


def test_rows_are_capped(bench):
    out = sql(bench, "SELECT * FROM sales.order_lines ORDER BY line_id")
    assert out["status"] == "ok" and out["row_count"] == 5 and out["truncated"] is True
    assert len(out["rows"]) == 5


@pytest.mark.parametrize("statement", [
    "INSERT INTO sales.orders VALUES (9, 10, 101, 1, NULL)",
    "UPDATE sales.orders SET amount = 0",
    "DELETE FROM sales.orders",
    "DROP TABLE sales.orders",
    "CREATE TABLE sales.x AS SELECT 1",
    "ALTER TABLE sales.orders ADD COLUMN y INT",
    "ATTACH 'other.duckdb' AS other",
    "COPY sales.orders TO 'out.csv'",
    "SET enable_external_access = true",
    "PRAGMA database_list",
    "INSTALL httpfs",
    "LOAD httpfs",
    "EXPORT DATABASE 'dump'",
    "SELECT 1; DELETE FROM sales.orders",
    "",
])
def test_writes_and_other_statements_are_refused(bench, statement):
    assert sql(bench, statement)["status"] == "refused"
    assert sql(bench, "SELECT COUNT(*) FROM sales.orders")["rows"] == [[8]]


@pytest.mark.parametrize("statement", [
    "SELECT * FROM read_csv('pyproject.toml')",
    "SELECT * FROM read_text('pyproject.toml')",
    "SELECT * FROM 'pyproject.toml'",
    "SELECT * FROM glob('*')",
    "SELECT * FROM read_parquet('x.parquet')",
])
def test_files_are_out_of_reach(bench, env, statement):
    (env.tmp / "pyproject.toml").write_text("secret = 1\n", encoding="utf-8")
    out = sql(bench, statement)
    assert out["status"] == "error"
    assert "secret" not in json.dumps(out)


def test_other_catalogs_do_not_exist(bench, env):
    for statement in (f"SELECT * FROM {env.cfg.catalog}.harvest.note",
                      f"SELECT * FROM {env.cfg.catalog}.harvest_restricted.usage_request"):
        assert sql(bench, statement)["status"] == "error"
    catalogs = {r[0] for r in sql(bench, "SELECT DISTINCT table_catalog FROM information_schema.tables")["rows"]}
    assert catalogs == {env.cfg.estate_catalog}


def test_denied_schemas_are_absent(bench):
    assert sql(bench, "SELECT * FROM finance.margins")["status"] == "error"
    schemas = {r[0] for r in sql(bench, "SELECT DISTINCT table_schema FROM information_schema.tables")["rows"]}
    assert schemas == {"sales", "inventory"}
    assert sql(bench, "SELECT COUNT(*) FROM finance.margins", token="tok-finance")["rows"] == [[2]]


def test_unknown_token_is_refused(bench):
    assert sql(bench, "SELECT 1", token="tok-nobody") == {"status": "unauthorized"}
    assert bench.call("run_sql", {"sql": "SELECT 1"}, None) == {"status": "unauthorized"}


def test_long_query_is_stopped(env):
    b = BenchServer(env.cfg, timeout_seconds=0.2, answers_path=env.tmp / "a.jsonl")
    try:
        out = sql(b, "SELECT COUNT(*) FROM range(100000000) a, range(100000) b")
        assert out["status"] == "error" and "stopped" in out["error"]
        assert sql(b, "SELECT 1")["rows"] == [[1]]
    finally:
        b.close()


def test_estate_file_is_not_attached_after_the_copy(env):
    """With no store open in the process, the bench reads the estate file
    read-only once and then holds nothing on disk."""
    env.store.close()
    b = BenchServer(env.cfg, answers_path=env.tmp / "a.jsonl")
    try:
        assert sql(b, "SELECT COUNT(*) FROM sales.orders")["rows"] == [[8]]
        files = sql(b, "SELECT path FROM duckdb_databases() WHERE path IS NOT NULL")
        assert files["status"] == "ok" and files["rows"] == []
    finally:
        b.close()


def test_submit_answer_records_and_validates(bench, env):
    ok = bench.call("submit_answer", {"task_id": "P1", "value": 3.0, "work_ref": "wr-x"}, "tok-analyst")
    assert ok["status"] == "recorded"
    assert bench.call("submit_answer", {"task_id": "P4", "value": 1800}, "tok-analyst")["status"] == "recorded"
    for bad in ({"task_id": "P1", "value": True}, {"task_id": "P1", "value": "3"},
                {"task_id": "P1", "value": float("nan")}, {"task_id": "Z9", "value": 1},
                {"task_id": "P1", "value": 1, "expected": 1}):
        assert bench.call("submit_answer", bad, "tok-analyst")["status"] == "invalid"
    rows = read_answers(env.tmp / "answers.jsonl")
    assert [(r["task_id"], r["value"], r["work_ref"]) for r in rows] == [("P1", 3.0, "wr-x"), ("P4", 1800.0, None)]
    assert "correct" not in json.dumps(ok) and "expected" not in json.dumps(ok)


def test_check_select():
    assert check_select("SELECT 1") is None
    assert check_select("select 1 -- comment") is None
    assert check_select("SELECT 1; SELECT 2").reason == "one_statement_only"
    assert check_select("DELETE FROM t").reason == "select_only"
    assert check_select(None).reason == "empty"


def test_bench_over_http(bench):
    calls = [("run_sql", {"sql": "SELECT COUNT(*) FROM sales.orders"}),
             ("run_sql", {"sql": "DELETE FROM sales.orders"}),
             ("submit_answer", {"task_id": "P5", "value": 7, "work_ref": "wr-http"})]
    with serve_in_thread(build_bench_app(bench)) as url:
        out = asyncio.run(session(url, "tok-analyst", calls))
    assert {t.name for t in out["tools"]} == {"run_sql", "submit_answer"}
    assert out["results"][0]["rows"] == [[8]]
    assert out["results"][1]["status"] == "refused"
    assert out["results"][2]["status"] == "recorded"
