from pathlib import Path

import duckdb
import pytest

import vannus
from vannus.config import load_config, render_sql
from vannus.errors import ConfigError
from vannus.estate.build import build_estate
from vannus.store import GENESIS_RELEASE_ID, init_store, open_store

SRC = Path(vannus.__file__).parent


def test_defaults():
    cfg = load_config(None)
    assert cfg.catalog == "ai_hub" and cfg.estate_catalog == "estate"
    assert cfg.support_min_work_refs == 2 and cfg.gap_score_threshold == 0.5
    assert cfg.response_token_cap == 2000 and cfg.note_preview == "client_prompt"


@pytest.mark.parametrize("bad", ["1abc", "a-b", "", "x" * 65, "a.b", "a b"])
def test_invalid_catalog_name(bad):
    with pytest.raises(ConfigError):
        load_config(None, catalog=bad)


@pytest.mark.parametrize("override", [{"nope": 1}, {"harvest_level": 2}, {"harvest_level": 4},
                                      {"backend": "databricks"}, {"reviewer": "robot"},
                                      {"gap_score_threshold": 1.5}, {"publish_targets": ["email"]},
                                      {"support_min_work_refs": 0}, {"retention_content_hours": 200}])
def test_out_of_range(override):
    with pytest.raises(ConfigError):
        load_config(None, **override)


def test_file_env_and_override_order(tmp_path, monkeypatch):
    f = tmp_path / "v.toml"
    f.write_text('catalog = "file_hub"\ndata_dir = "d"\n', encoding="utf-8")
    assert load_config(f).catalog == "file_hub"
    monkeypatch.setenv("VANNUS_CATALOG", "env_hub")
    assert load_config(f).catalog == "env_hub"
    assert load_config(f, catalog="kw_hub").catalog == "kw_hub"
    monkeypatch.setenv("VANNUS_CONFIG", str(f))
    assert load_config(None, catalog="kw_hub").data_dir == Path("d")
    f.write_text('unknown_key = 1\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(f)
    with pytest.raises(ConfigError):
        load_config(tmp_path / "missing.toml")


def test_render_sql():
    cfg = load_config(None, catalog="x_hub", estate_catalog="est")
    assert render_sql("SELECT * FROM {catalog}.a JOIN {estate}.b", cfg) == "SELECT * FROM x_hub.a JOIN est.b"


def test_default_catalog_only_in_config():
    hits = [p.relative_to(SRC).as_posix() for p in SRC.rglob("*") if p.is_file() and p.suffix in
            {".py", ".sql", ".yml", ".toml", ".md"} and "ai_hub" in p.read_text(encoding="utf-8")]
    assert hits == ["config.py"]


def test_catalog_is_configuration(tmp_path):
    cfg = load_config(None, data_dir=tmp_path, catalog="x_hub")
    build_estate(cfg)
    store = open_store(cfg)
    init_store(store, cfg)
    init_store(store, cfg)  # idempotent
    tables = store.query("SELECT table_catalog, table_schema, table_name FROM information_schema.tables "
                         "WHERE table_catalog IN ('x_hub', 'ai_hub')")
    assert len(tables) == 23 and {t["table_catalog"] for t in tables} == {"x_hub"}  # 23: phase 1c gap_answer
    assert {t["table_schema"] for t in tables} == {"ontology", "harvest_restricted", "harvest", "loop"}
    assert store.query("SELECT release_id, kind FROM {catalog}.loop.release") == \
        [{"release_id": GENESIS_RELEASE_ID, "kind": "genesis"}]
    assert store.scalar("SELECT release_id FROM {catalog}.loop.channel WHERE name = 'stable'") == GENESIS_RELEASE_ID
    assert (cfg.knowledge_dir / ".git").exists()
    assert store.scalar("SELECT COUNT(*) FROM {catalog}.ontology.type_registry WHERE phase = 1") == 7
    store.close()


def test_string_type_and_three_part_names(tmp_path):
    """N2: DuckDB accepts STRING and alias.schema.table on an attached file."""
    con = duckdb.connect()
    con.execute(f"ATTACH '{tmp_path / 'x.duckdb'}' AS some_alias")
    con.execute("CREATE SCHEMA some_alias.s")
    con.execute("CREATE TABLE some_alias.s.t (a STRING NOT NULL)")
    assert con.execute("SELECT data_type FROM information_schema.columns WHERE table_catalog = 'some_alias'"
                       ).fetchall() == [("VARCHAR",)]


def test_query_binds_colon_params(env):
    rows = env.store.query("SELECT COUNT(*) AS n FROM {estate}.sales.order_lines WHERE color = :color",
                           {"color": "green"})
    assert rows == [{"n": 4}]
    assert env.store.query("SELECT '10:00' AS t") == [{"t": "10:00"}]
