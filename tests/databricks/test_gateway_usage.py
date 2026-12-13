from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime
from unittest.mock import Mock

import pytest

from vannus.errors import ValidationError
from vannus.harvest.gateway_usage import (
    ensure_relayed_column, gateway_usage_sql, harvest_gateway_usage, ingest_gateway_usage, map_gateway_row,
)
from vannus.harvest.receipts import IngestReport
from vannus.harvest.usage import USAGE_COLUMNS

START = datetime.fromisoformat("2026-10-09T01:00:00+01:00")
END = datetime(2026, 10, 11)


def test_projection_and_window():
    sql = gateway_usage_sql(START, END)
    assert sql.split(" FROM ")[0] == (
        "SELECT request_id, event_time, requester, destination_model, input_tokens, output_tokens, "
        "status_code, auth_mode, session_metadata.coding_agent AS coding_agent, "
        "invocation_metadata.relayed AS relayed")
    assert "FROM system.ai_gateway.usage" in sql
    assert "event_time >= TIMESTAMP '2026-10-09 00:00:00.000000+00:00'" in sql
    assert "event_time < TIMESTAMP '2026-10-11 00:00:00.000000+00:00'" in sql
    assert "MODEL_PROVIDER_SERVICE" in sql and "MODEL_SERVICE" in sql
    assert "session_metadata.coding_agent IS NOT NULL" in sql
    for field in ("*", "ip_address", "url", "user_agent", "request_tags", "mcp_metadata"):
        assert field not in sql.lower()
    with pytest.raises(ValidationError):
        gateway_usage_sql(END, END)


def test_explicit_migration():
    store = Mock()
    columns = [{"column_name": "request_id", "data_type": "STRING"}]
    store.query.return_value = columns
    ensure_relayed_column(store)
    columns.append({"column_name": "relayed", "data_type": "BOOLEAN"})
    ensure_relayed_column(store)
    store.execute.assert_called_once_with(
        "ALTER TABLE {catalog}.harvest_restricted.usage_request ADD COLUMNS (relayed BOOLEAN)")
    columns[-1]["data_type"] = "STRING"
    with pytest.raises(ValidationError):
        ensure_relayed_column(store)


@pytest.mark.parametrize("extra", [
    {"ip_address": "private"}, {"url": "private"}, {"user_agent": "private"},
    {"request_tags": {}}, {"work_ref": "private"}, {"prompt": "private"}, {"messages": []},
    {"response": "private"}, {"unknown": None}, {"session_metadata": {"client_session_id": "private"}},
    {"invocation_metadata": {"relayed": True, "source": "private"}},
    {"invocation_metadata": {"relayed": 1}}, {"coding_agent": "duplicate"},
    {"destination_model": {"content": "private"}}, {"input_tokens": True},
    {"requester": None}, {"event_time": "private"},
])
def test_fail_closed(extra, fixture):
    with pytest.raises(ValidationError) as err:
        map_gateway_row(fixture("gateway_usage")[0] | extra)
    assert "private" not in str(err.value)


class UsageStore:
    """Capture writes while using the production level check, auth and rollup."""

    def __init__(self):
        self.restricted, self.daily = [], []

    def transaction(self):
        return nullcontext()

    def query(self, sql):
        if sql.endswith(".work"):
            return []
        assert sql.endswith(".usage_request")
        return self.restricted

    def execute(self, sql):
        assert sql == "DELETE FROM {catalog}.harvest.usage_daily"
        self.daily.clear()

    def executemany(self, sql, rows):
        if ".usage_request" in sql:
            names = (*USAGE_COLUMNS, "relayed")
            assert f"({', '.join(names)})" in sql and sql.count("?") == len(names)
            self.restricted.extend(dict(zip(names, row, strict=True)) for row in rows)
        else:
            assert ".usage_daily" in sql
            self.daily.extend(rows)


def test_harvest_rollup_and_replay(cfg, fixture, caplog):
    rows = fixture("gateway_usage")
    rows[2]["event_time"] = datetime(2026, 10, 10, 3, 1)
    rejected = rows[0] | {"prompt": "synthetic-private-content"}
    execute = Mock(return_value=[rejected, *rows, rows[1]])
    store = UsageStore()
    report = harvest_gateway_usage(store, cfg, execute, START, END)
    execute.assert_called_once_with(gateway_usage_sql(START, END))
    assert report == IngestReport(duplicates=1, unmatched=3, rejected=1)
    assert [r["relayed"] for r in store.restricted] == [True, False, None]
    assert store.restricted[0]["relayed"] is True and store.restricted[1]["relayed"] is False
    assert store.restricted[0]["requester"] == "analyst1"
    assert store.restricted[0]["auth_mode"] == "demo-auth"
    assert store.restricted[0]["event_time"] == datetime(2026, 10, 9, 22, 1)
    assert all(r["work_ref"] is None for r in store.restricted)
    assert "synthetic-private-content" not in caplog.text + str(store.restricted)
    assert store.daily == [
        ["2026-10-09", "analyst", "demo-agent", "demo-model", None, 0, 2, 20, 5],
        ["2026-10-10", "unassigned", "demo-agent", "demo-model", None, 0, 1, 0, 0],
    ]
    expected = store.daily.copy()
    store.daily.clear()
    assert ingest_gateway_usage(store, cfg, rows) == IngestReport(duplicates=3)
    assert len(store.restricted) == 3 and store.daily == expected


def test_wrong_level_refused_before_read(cfg):
    execute = Mock()
    with pytest.raises(ValidationError):
        harvest_gateway_usage(UsageStore(), replace(cfg, harvest_level=2), execute, START, END)
    execute.assert_not_called()
