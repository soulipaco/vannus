"""Deliverable 5 of B2-prepare: usage from Claude Code's headless JSON output
(``usage_source = "client_output"``), keeping only the level-1 columns.

The sample objects use the documented field names of the result message
(see ``vannus.harvest.client_output``); their values are synthetic."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from unit_support import make_env

from vannus.config import load_config
from vannus.errors import ConfigError, ValidationError
from vannus.harvest.client_output import ingest_client_output, parse_result, session_usage, usage_rows
from vannus.harvest.usage import USAGE_COLUMNS

SECRET_ANSWER = "The total is 3.00; the amount column holds cents, see order 6."
WHEN = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)


def result_obj(**over):
    obj = {
        "type": "result", "subtype": "success", "is_error": False, "session_id": "sess-0001",
        "num_turns": 7, "duration_ms": 41000, "duration_api_ms": 30500, "total_cost_usd": 0.1234,
        "result": SECRET_ANSWER,
        "usage": {"input_tokens": 1200, "output_tokens": 800, "cache_creation_input_tokens": 3000,
                  "cache_read_input_tokens": 20000},
        "modelUsage": {"model-a": {"inputTokens": 1200, "outputTokens": 800, "cacheReadInputTokens": 20000,
                                   "cacheCreationInputTokens": 3000, "costUSD": 0.1234}},
        "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "rm -rf /"}}],
    }
    obj.update(over)
    return obj


def test_session_usage_reads_documented_fields():
    u = session_usage(result_obj())
    assert (u.input_tokens, u.output_tokens, u.cache_read_input_tokens, u.cache_creation_input_tokens) == (
        1200, 800, 20000, 3000)
    assert u.all_input_tokens == 24200
    assert (u.num_turns, u.duration_ms, u.duration_api_ms, u.total_cost_usd) == (7, 41000, 30500, 0.1234)
    assert (u.session_id, u.models, u.is_error, u.subtype, u.permission_denials) == (
        "sess-0001", ["model-a"], False, "success", 1)


def test_rows_hold_only_level_one_columns():
    rows = usage_rows(result_obj(), requester="analyst1", work_ref="wr-1", event_time=WHEN)
    assert len(rows) == 1
    row = rows[0]
    assert set(row) == set(USAGE_COLUMNS)
    assert row == {"request_id": "sess-0001:model-a", "event_time": "2026-12-12T10:00:00", "requester": "analyst1",
                   "destination_model": "model-a", "input_tokens": 24200, "output_tokens": 800, "status_code": 200,
                   "auth_mode": None, "work_ref": "wr-1", "coding_agent": "claude_code"}
    assert SECRET_ANSWER not in json.dumps(rows) and "rm -rf" not in json.dumps(rows)


def test_one_row_per_model_and_fallback_to_usage():
    two = result_obj(modelUsage={
        "model-a": {"inputTokens": 10, "outputTokens": 5, "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0},
        "model-b": {"inputTokens": 3, "outputTokens": 2, "cacheReadInputTokens": 1, "cacheCreationInputTokens": 1}})
    rows = usage_rows(two, requester="analyst1", work_ref=None, event_time=WHEN)
    assert [(r["destination_model"], r["input_tokens"], r["output_tokens"]) for r in rows] == [
        ("model-a", 10, 5), ("model-b", 5, 2)]
    plain = result_obj()
    del plain["modelUsage"]
    rows = usage_rows(plain, requester="analyst1", work_ref=None, event_time=WHEN, model_hint="model-x")
    assert [(r["request_id"], r["destination_model"], r["input_tokens"]) for r in rows] == [
        ("sess-0001", "model-x", 24200)]
    failed = usage_rows(result_obj(is_error=True, subtype="error_max_turns"), requester="analyst1",
                        work_ref=None, event_time=WHEN)
    assert failed[0]["status_code"] is None


def test_parse_result_variants():
    obj = result_obj()
    assert parse_result(json.dumps(obj))["session_id"] == "sess-0001"
    stream = "\n".join(json.dumps(x) for x in ({"type": "system", "subtype": "init"},
                                               {"type": "assistant"}, obj))
    assert parse_result(stream)["session_id"] == "sess-0001"
    assert parse_result(json.dumps([{"type": "system"}, obj]))["num_turns"] == 7
    for bad in ("", "not json", json.dumps({"type": "assistant"})):
        with pytest.raises(ValidationError):
            parse_result(bad)
    with pytest.raises(ValidationError):
        usage_rows({"usage": {}}, requester="analyst1", work_ref=None, event_time=WHEN)


def test_ingest_stores_no_content(tmp_path):
    e = make_env(tmp_path, usage_source="client_output")
    try:
        ref = e.ref()
        report = ingest_client_output(e.store, e.cfg, [
            {"result": result_obj(), "requester": "analyst1", "work_ref": ref, "event_time": WHEN},
            {"result": result_obj(session_id="sess-0002"), "requester": "analyst1", "work_ref": None,
             "event_time": WHEN},
        ], tmp_path / "spool.jsonl")
        assert (report.accepted, report.unmatched, report.duplicates, report.rejected) == (1, 1, 0, 0)
        rows = e.store.query("SELECT * FROM {catalog}.harvest_restricted.usage_request ORDER BY request_id")
        assert [(r["work_ref"], r["input_tokens"], r["output_tokens"]) for r in rows] == [
            (ref, 24200, 800), (None, 24200, 800)]
        daily = e.store.query("SELECT sessions, requests, input_tokens FROM {catalog}.harvest.usage_daily")
        assert sum(d["requests"] for d in daily) == 2
        # Behaviour 23's scan: no string column of any table holds the result text.
        cols = e.store.query(
            "SELECT table_schema, table_name, column_name FROM information_schema.columns "
            "WHERE table_catalog = ? AND data_type = 'VARCHAR'", [e.cfg.catalog])
        for c in cols:
            hits = e.store.scalar(
                f'SELECT COUNT(*) FROM {{catalog}}."{c["table_schema"]}"."{c["table_name"]}" '
                f'WHERE "{c["column_name"]}" LIKE ?', ["%amount column holds cents%"])
            assert hits == 0, c
        spool = (tmp_path / "spool.jsonl").read_text(encoding="utf-8")
        assert SECRET_ANSWER not in spool
    finally:
        e.store.close()


def test_ingest_needs_client_output_source(env):
    with pytest.raises(ConfigError):
        ingest_client_output(env.store, env.cfg, [], env.tmp / "s.jsonl")


def test_cli_ingest_client_output(tmp_path, capsys):
    from vannus.cli import run

    e = make_env(tmp_path / "d")
    ref = e.ref()
    e.store.close()
    out_file = tmp_path / "session.json"
    out_file.write_text(json.dumps(result_obj()), encoding="utf-8")
    cfg_file = tmp_path / "vannus.toml"
    cfg_file.write_text('usage_source = "client_output"\n', encoding="utf-8")
    code = run(["--config", str(cfg_file), "--data-dir", str(e.cfg.data_path), "ingest", "client-output",
                str(out_file), "--requester", "analyst1", "--work-ref", ref])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["accepted"] == 1
    cfg = load_config(cfg_file, data_dir=e.cfg.data_path)
    assert cfg.usage_source == "client_output"
    with pytest.raises(SystemExit):
        run(["--data-dir", str(e.cfg.data_path), "ingest", "client-output", str(out_file)])  # no --requester
