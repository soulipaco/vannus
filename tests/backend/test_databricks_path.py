"""Vannus end to end on the Databricks code path, offline.

Every statement goes through ``DatabricksStore`` (render, rewrite, named
parameters, wire-format results) to ``DuckWarehouse``, which checks each one
with ``validate_databricks_sql`` (no DuckDB-only construct, sqlglot parses it
in the ``databricks`` dialect) before running it. So these tests show two
things: every statement Vannus issues on this path is valid Databricks SQL as
far as an offline parser can tell, and the phase-1 behaviours still hold when
results come back as the API returns them. Whether a real warehouse accepts
the SQL is only shown by running it there (docs/DATABRICKS.md, unverified).
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from backend_support import DuckWarehouse, validate_databricks_sql
from vannus.backend.databricks import set_runner_factory
from vannus.config import load_config
from vannus.estate.build import build_estate, rename_column
from vannus.extract import extract_all
from vannus.store import init_store, open_store


@pytest.fixture
def warehouse(tmp_path):
    wh = DuckWarehouse(tmp_path / "warehouse")
    set_runner_factory(lambda cfg: wh)
    yield wh
    wh.close()


def _toml(tmp_path: Path, **values) -> Path:
    lines = ['backend = "databricks"', 'warehouse_id = "fakewarehouse0"']
    lines += [f'{k} = "{v}"' for k, v in values.items()]
    path = tmp_path / "vannus.databricks.toml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_demo_holds_on_the_databricks_path(tmp_path, monkeypatch, warehouse):
    """``vannus demo`` (DESIGN §7.9 behaviours 2-18) with backend = databricks."""
    from vannus.demo import run_demo

    monkeypatch.setenv("VANNUS_CONFIG", str(_toml(tmp_path)))
    result = run_demo(tmp_path / "demo", None, say=lambda s: None)
    failed = [(c.behaviour, c.title, c.detail) for c in result.checks if not c.holds]
    assert result.ok, failed
    assert len(result.checks) >= 17
    kinds = Counter(s.statement.split()[0].upper() for s in warehouse.sent)
    # The run exercises every kind of statement the store issues.
    assert {"CREATE", "DROP", "INSERT", "UPDATE", "SELECT", "ALTER"} <= set(kinds)
    assert not any(s.statement.lstrip().upper().startswith(("BEGIN", "COMMIT", "ROLLBACK", "ATTACH"))
                   for s in warehouse.sent)


@pytest.mark.parametrize("estate_set", ["estate1", "estate2"])
def test_estate_catalog_is_its_own_catalog(tmp_path, monkeypatch, warehouse, estate_set):
    cfg = load_config(_toml(tmp_path, estate_catalog="vannus_estate", estate_set=estate_set),
                      data_dir=tmp_path / "data")
    info = build_estate(cfg)
    assert info.tables
    store = open_store(cfg)
    try:
        init_store(store, cfg)
        extract_all(store, cfg)
        tables = store.query("SELECT table_catalog, table_schema FROM information_schema.tables "
                             "WHERE table_catalog IN (?, ?)", [cfg.catalog, cfg.estate_catalog])
        knowledge = {r["table_schema"] for r in tables if r["table_catalog"] == cfg.catalog}
        estate = {r["table_schema"] for r in tables if r["table_catalog"] == cfg.estate_catalog}
        assert {"loop", "harvest", "harvest_restricted", "ontology"} <= knowledge
        assert estate and not (estate & knowledge)
        n = store.scalar("SELECT COUNT(*) FROM {catalog}.ontology.node WHERE node_id LIKE ?",
                         ["table:vannus_estate.%"])
        assert n == len(info.tables)
    finally:
        store.close()
    creates = [s.statement for s in warehouse.sent if s.statement.startswith("CREATE CATALOG")]
    assert "CREATE CATALOG IF NOT EXISTS vannus_estate" in creates
    assert "CREATE CATALOG IF NOT EXISTS ai_hub" in creates


def test_rename_column_works_on_a_column_mapped_table(tmp_path, warehouse):
    cfg = load_config(_toml(tmp_path, estate_catalog="vannus_estate"), data_dir=tmp_path / "data")
    build_estate(cfg)
    ctas = [s.statement for s in warehouse.sent if s.statement.startswith("CREATE TABLE vannus_estate.sales.customers ")]
    assert ctas and "'delta.columnMapping.mode' = 'name'" in ctas[0]
    rename_column(cfg, "sales.customers", "customer_key", "ckey")
    assert warehouse.sent[-1].statement == "ALTER TABLE vannus_estate.sales.customers RENAME COLUMN customer_key TO ckey"


def test_every_package_sql_statement_is_valid_databricks_sql():
    """The DDL files, statement by statement, as init_store sends them."""
    from vannus.backend.dialect import to_databricks
    from vannus.config import render_sql
    from vannus.estate.build import estate_sql_text
    from vannus.store import SQL_FILES, read_package_text, split_statements

    cfg = load_config(None, backend="databricks", warehouse_id="x1", estate_catalog="vannus_estate")
    texts = [read_package_text("vannus.sql", n).replace("CREATE TABLE {catalog}", "CREATE TABLE IF NOT EXISTS {catalog}")
             for n in SQL_FILES]
    texts += [estate_sql_text(1, 0, "vannus.estate"), estate_sql_text(3, 7, "vannus.estate"),
              estate_sql_text(1, 0, "vannus.estate2")]
    n = 0
    for text in texts:
        for stmt in split_statements(text):
            validate_databricks_sql(to_databricks(render_sql(stmt, cfg)))
            n += 1
    assert n > 40
