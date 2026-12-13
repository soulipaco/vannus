"""The Databricks store on a recording fake runner: what it sends (statement,
named parameters with types) and how it reads the API's wire format back."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from backend_support import RecordingRunner
from vannus.backend.databricks import (INSERT_BATCH_ROWS, DatabricksStore, SdkStatementRunner, StatementFailed,
                                       StatementResult, from_wire, set_runner_factory, to_parameter)
from vannus.config import load_config
from vannus.errors import ConfigError
from vannus.store import Store, open_store


def _cfg(**kw):
    kw.setdefault("backend", "databricks")
    kw.setdefault("warehouse_id", "abc123")
    kw.setdefault("estate_catalog", "vannus_estate")
    return load_config(None, **kw)


def _store(runner=None, **kw):
    return DatabricksStore(_cfg(**kw), runner or RecordingRunner())


# -- configuration --------------------------------------------------------------------
def test_databricks_backend_needs_a_warehouse():
    with pytest.raises(ConfigError, match="warehouse_id"):
        load_config(None, backend="databricks")


def test_warehouse_and_profile_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("VANNUS_WAREHOUSE_ID", "fromenv1")
    monkeypatch.setenv("DATABRICKS_CONFIG_PROFILE", "trial")
    cfg = load_config(None, backend="databricks")
    assert (cfg.warehouse_id, cfg.databricks_profile) == ("fromenv1", "trial")


def test_file_values_win_over_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("VANNUS_WAREHOUSE_ID", "fromenv1")
    f = tmp_path / "v.toml"
    f.write_text('backend = "databricks"\nwarehouse_id = "fromfile1"\n', encoding="utf-8")
    assert load_config(f).warehouse_id == "fromfile1"


@pytest.mark.parametrize("override", [{"warehouse_id": "has space"}, {"warehouse_id": "a/b"},
                                      {"databricks_profile": "bad profile"}, {"backend": "sqlite"},
                                      {"warehouse_id": 12}])
def test_bad_databricks_values(override):
    with pytest.raises(ConfigError):
        load_config(None, **override)


def test_duckdb_stays_the_default_and_needs_no_warehouse():
    cfg = load_config(None)
    assert cfg.backend == "duckdb" and cfg.warehouse_id == ""


def test_open_store_chooses_the_backend(tmp_path):
    runner = RecordingRunner()
    set_runner_factory(lambda cfg: runner)
    store = open_store(_cfg(data_dir=tmp_path / "d"))
    assert isinstance(store, DatabricksStore)
    # migrate_store looked for the loop schema in the system information schema
    assert "system.information_schema.schemata" in runner.sent[0].statement
    store.close()
    duck = open_store(load_config(None, data_dir=tmp_path / "e"))
    assert isinstance(duck, Store)
    duck.close()


# -- what is sent ---------------------------------------------------------------------------
def test_placeholders_rendered_and_parameters_typed():
    runner = RecordingRunner()
    store = _store(runner)
    ts = datetime(2026, 1, 12, 9, 1, 2, 345678)
    store.execute("INSERT INTO {catalog}.loop.stop VALUES (?, ?, ?, ?)", ["fact:1", "why", ts, None])
    sent = runner.sent[-1]
    assert sent.statement == "INSERT INTO ai_hub.loop.stop VALUES (:p1, :p2, :p3, NULL)"
    assert sent.parameters == [
        {"name": "p1", "value": "fact:1", "type": "STRING"},
        {"name": "p2", "value": "why", "type": "STRING"},
        {"name": "p3", "value": "2026-01-12 09:01:02.345678", "type": "TIMESTAMP"},
    ]


@pytest.mark.parametrize("value,wire", [
    (True, {"value": "true", "type": "BOOLEAN"}),
    (7, {"value": "7", "type": "BIGINT"}),
    (0.25, {"value": "0.25", "type": "DOUBLE"}),
    (Decimal("1.50"), {"value": "1.50", "type": "DECIMAL(38,9)"}),
    (date(2026, 4, 1), {"value": "2026-04-01", "type": "DATE"}),
    (datetime(2026, 1, 1, 10, tzinfo=timezone(timedelta(hours=2))),
     {"value": "2026-01-01 08:00:00.000000", "type": "TIMESTAMP"}),
])
def test_parameter_types(value, wire):
    assert to_parameter("x", value) == {"name": "x", **wire}


def test_unsupported_parameter_type_is_refused():
    with pytest.raises(StatementFailed):
        to_parameter("x", ["a"])


def test_executemany_sends_multi_row_inserts_in_batches():
    runner = RecordingRunner()
    store = _store(runner)
    rows = [[f"r{i}", f"f{i}"] for i in range(INSERT_BATCH_ROWS + 3)]
    store.executemany("INSERT INTO {catalog}.loop.release_item VALUES (?, ?)", rows)
    assert len(runner.sent) == 2
    first, second = runner.sent
    assert first.statement.startswith("INSERT INTO ai_hub.loop.release_item VALUES (:p1, :p2), (:p3, :p4)")
    assert len(first.parameters) == 2 * INSERT_BATCH_ROWS and len(second.parameters) == 6
    assert second.parameters[0] == {"name": "p1", "value": f"r{INSERT_BATCH_ROWS}", "type": "STRING"}


def test_executemany_other_statements_run_per_row():
    runner = RecordingRunner()
    _store(runner).executemany("UPDATE {catalog}.loop.signal SET state = ? WHERE signal_id = ?",
                               [["closed", "s1"], ["closed", "s2"]])
    assert [s.parameters[1]["value"] for s in runner.sent] == ["s1", "s2"]


def test_prepare_creates_both_catalogs():
    runner = RecordingRunner()
    _store(runner).prepare()
    assert [s.statement for s in runner.sent] == ["CREATE CATALOG IF NOT EXISTS ai_hub",
                                                  "CREATE CATALOG IF NOT EXISTS vannus_estate"]


def test_transaction_sends_no_transaction_statements():
    runner = RecordingRunner()
    store = _store(runner)
    with store.transaction():
        store.execute("UPDATE {catalog}.loop.channel SET release_id = ? WHERE name = 'stable'", ["rel-0001"])
    assert [s.statement.split()[0] for s in runner.sent] == ["UPDATE"]


def test_duckdb_only_sql_never_reaches_the_runner():
    runner = RecordingRunner()
    with pytest.raises(Exception):
        _store(runner).query("SELECT * EXCLUDE (a) FROM {catalog}.loop.signal")
    assert runner.sent == []


# -- what comes back ----------------------------------------------------------------------------
def test_rows_are_converted_from_the_wire_format():
    result = StatementResult(
        columns=[("n", "LONG"), ("ok", "BOOLEAN"), ("ts", "TIMESTAMP"), ("d", "DATE"), ("x", "DOUBLE"),
                 ("m", "DECIMAL"), ("s", "STRING"), ("z", "INT")],
        rows=[["3", "true", "2026-01-12T09:01:00.000Z", "2026-04-01", "0.5", "0.20", "a", None]],
    )
    store = _store(RecordingRunner(replies=[("SELECT", result)]))
    assert store.query("SELECT 1") == [{"n": 3, "ok": True, "ts": datetime(2026, 1, 12, 9, 1), "d": date(2026, 4, 1),
                                        "x": 0.5, "m": Decimal("0.20"), "s": "a", "z": None}]
    assert store.scalar("SELECT 1") == 3


@pytest.mark.parametrize("text,expected", [
    ("2026-01-12T09:01:00.000Z", datetime(2026, 1, 12, 9, 1)),
    ("2026-01-12 09:01:00", datetime(2026, 1, 12, 9, 1)),
    ("2026-01-12T11:01:00+02:00", datetime(2026, 1, 12, 9, 1)),
    ("2026-01-12T09:01:00.123456", datetime(2026, 1, 12, 9, 1, 0, 123456)),
])
def test_timestamps_come_back_as_naive_utc(text, expected):
    assert from_wire("TIMESTAMP", text) == expected


def test_executor_is_the_shape_p2_ext_uses():
    result = StatementResult(columns=[("table_name", "STRING")], rows=[["orders"]])
    runner = RecordingRunner(replies=[("information_schema", result)])
    run = _store(runner).executor()
    assert run("SELECT table_name FROM information_schema.tables WHERE table_catalog = '{estate}'") == [
        {"table_name": "orders"}]
    assert runner.sent[-1].statement == ("SELECT table_name FROM system.information_schema.tables "
                                         "WHERE table_catalog = 'vannus_estate'")


def test_duckdb_store_has_the_same_executor(tmp_path):
    store = open_store(load_config(None, data_dir=tmp_path / "d"))
    try:
        assert store.executor()("SELECT 41 + 1 AS answer") == [{"answer": 42}]
    finally:
        store.close()


# -- the SDK runner, on a fake workspace client ---------------------------------------------------------
class _FakeStatementApi:
    """Mimics ``WorkspaceClient().statement_execution``: one statement that is
    RUNNING on the first answer, then SUCCEEDED with two result chunks."""

    def __init__(self, final_state="SUCCEEDED", truncated=False):
        from databricks.sdk.service import sql

        self.sql = sql
        self.final_state = final_state
        self.truncated = truncated
        self.calls: list[tuple] = []

    def _resp(self, state):
        sql = self.sql
        manifest = sql.ResultManifest(
            schema=sql.ResultSchema(columns=[sql.ColumnInfo(name="n", type_name=sql.ColumnInfoTypeName.LONG),
                                             sql.ColumnInfo(name="s", type_name=sql.ColumnInfoTypeName.STRING)]),
            truncated=self.truncated)
        status = sql.StatementStatus(state=sql.StatementState(state),
                                     error=sql.ServiceError(message="boom") if state == "FAILED" else None)
        result = sql.ResultData(data_array=[["1", "a"]], next_chunk_index=1) if state == "SUCCEEDED" else None
        return sql.StatementResponse(statement_id="st-1", status=status, manifest=manifest, result=result)

    def execute_statement(self, **kw):
        self.calls.append(("execute", kw))
        return self._resp("RUNNING")

    def get_statement(self, statement_id):
        self.calls.append(("get", statement_id))
        return self._resp(self.final_state)

    def get_statement_result_chunk_n(self, statement_id, chunk_index):
        self.calls.append(("chunk", chunk_index))
        return self.sql.ResultData(data_array=[["2", None]], next_chunk_index=None)

    def cancel_execution(self, statement_id):  # pragma: no cover - not reached here
        self.calls.append(("cancel", statement_id))


def _sdk_runner(api, monkeypatch):
    import vannus.backend.databricks as dbx

    monkeypatch.setattr(dbx, "POLL_SECONDS", 0)
    return SdkStatementRunner("abc123", client=SimpleNamespace(statement_execution=api))


def test_sdk_runner_polls_and_reads_every_chunk(monkeypatch):
    api = _FakeStatementApi()
    runner = _sdk_runner(api, monkeypatch)
    out = runner("SELECT :p1 AS n", [{"name": "p1", "value": "1", "type": "BIGINT"}])
    assert out.columns == [("n", "LONG"), ("s", "STRING")]
    assert out.rows == [["1", "a"], ["2", None]]
    kind, kw = api.calls[0]
    assert kind == "execute" and kw["warehouse_id"] == "abc123" and kw["wait_timeout"] == "50s"
    assert kw["disposition"].value == "INLINE" and kw["format"].value == "JSON_ARRAY"
    assert [(p.name, p.value, p.type) for p in kw["parameters"]] == [("p1", "1", "BIGINT")]
    assert [c[0] for c in api.calls] == ["execute", "get", "chunk"]


def test_sdk_runner_raises_on_failure(monkeypatch):
    with pytest.raises(StatementFailed, match="boom"):
        _sdk_runner(_FakeStatementApi(final_state="FAILED"), monkeypatch)("SELECT 1", [])


def test_sdk_runner_refuses_a_truncated_result(monkeypatch):
    with pytest.raises(StatementFailed, match="truncated"):
        _sdk_runner(_FakeStatementApi(truncated=True), monkeypatch)("SELECT 1", [])


def test_sdk_runner_needs_a_warehouse():
    with pytest.raises(ConfigError):
        SdkStatementRunner("", client=object())
