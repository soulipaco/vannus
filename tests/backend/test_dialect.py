"""The DuckDB → Databricks rewrite (vannus.backend.dialect)."""

from __future__ import annotations

import pytest

from backend_support import validate_databricks_sql
from vannus.backend.dialect import (DialectError, bind_parameters, check_portable, code_only, inline_nulls,
                                    to_databricks)


def test_information_schema_goes_to_the_system_catalog():
    sql = "SELECT COUNT(*) FROM information_schema.schemata WHERE catalog_name = 'ai_hub'"
    assert to_databricks(sql) == ("SELECT COUNT(*) FROM system.information_schema.schemata "
                                  "WHERE catalog_name = 'ai_hub'")


def test_qualified_or_quoted_information_schema_is_left_alone():
    sql = "SELECT 'information_schema.tables' AS s FROM main.information_schema.columns"
    assert to_databricks(sql) == sql


def test_ctas_gains_column_mapping_so_rename_column_works():
    out = to_databricks("CREATE TABLE vannus_estate.sales.orders AS\nSELECT 1 AS a")
    assert out.startswith("CREATE TABLE vannus_estate.sales.orders TBLPROPERTIES "
                          "('delta.columnMapping.mode' = 'name') AS")
    validate_databricks_sql(out)


def test_create_table_with_columns_is_unchanged():
    sql = "CREATE TABLE IF NOT EXISTS ai_hub.loop.stop (fact_id STRING NOT NULL, stopped_at TIMESTAMP NOT NULL)"
    assert to_databricks(sql) == sql


@pytest.mark.parametrize("sql", [
    "INSERT OR REPLACE INTO t VALUES (1)",
    "INSERT INTO t VALUES (1) ON CONFLICT DO NOTHING",
    "SELECT x::INTEGER FROM t",
    "SELECT * FROM t WHERE a = $a",
    "SELECT * EXCLUDE (a) FROM t",
    "ATTACH 'x.duckdb' AS x",
    "PRAGMA table_info('t')",
    "BEGIN TRANSACTION",
    "COMMIT",
    "CREATE TABLE t (a HUGEINT)",
    "CREATE TABLE t (a VARCHAR)",
    "SELECT json_extract(a, '$.b') FROM t",
    "SELECT list_value(1, 2)",
    "SELECT strftime(ts, '%Y') FROM t",
    "SELECT d + to_months(3) FROM t",
    "SELECT * FROM read_csv('x.csv')",
])
def test_duckdb_only_constructs_are_refused(sql):
    with pytest.raises(DialectError):
        to_databricks(sql)


def test_constructs_inside_literals_and_comments_do_not_count():
    sql = "SELECT 'a::b $x INSERT OR REPLACE' AS s -- json_extract( here\nFROM t"
    check_portable(sql)
    assert "::" not in code_only(sql)


def test_column_names_containing_type_words_are_fine():
    check_portable("SELECT claims_json, props_json, returned_ids_json FROM t")


def test_positional_markers_become_named():
    sql, named = bind_parameters("SELECT * FROM t WHERE a = ? AND b = '?' AND c = ?", ["x", 2])
    assert sql == "SELECT * FROM t WHERE a = :p1 AND b = '?' AND c = :p2"
    assert named == {"p1": "x", "p2": 2}


def test_named_parameters_are_kept_and_unused_ones_dropped():
    sql, named = bind_parameters("SELECT :fiscal_year AS y, '::q' AS s", {"fiscal_year": 2026, "other": 1})
    assert sql == "SELECT :fiscal_year AS y, '::q' AS s"
    assert named == {"fiscal_year": 2026}


@pytest.mark.parametrize("sql,params", [
    ("SELECT ?", []),
    ("SELECT ?", [1, 2]),
    ("SELECT ?", None),
    ("SELECT :a", {"b": 1}),
])
def test_parameter_count_mismatch_is_refused(sql, params):
    with pytest.raises(DialectError):
        bind_parameters(sql, params)


def test_none_parameters_become_untyped_null_literals():
    sql, named = inline_nulls("INSERT INTO t VALUES (:p1, :p2, ':p1')", {"p1": None, "p2": 3})
    assert sql == "INSERT INTO t VALUES (NULL, :p2, ':p1')"
    assert named == {"p2": 3}
