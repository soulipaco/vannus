import json

import pytest
from unit_support import correction_receipts, plan_desc

from vannus.errors import ValidationError
from vannus.harvest.receipts import IngestReport, ingest_receipts
from vannus.harvest.usage import USAGE_COLUMNS, ingest_usage
from vannus.harvest.workref import issue_work_ref


def test_work_refs(env):
    a, b = env.ref(), env.ref()
    assert a != b and a.startswith("wr-")
    row = env.store.query("SELECT principal, task_kind, expires_at - issued_at AS ttl FROM "
                          "{catalog}.harvest_restricted.work WHERE work_ref = ?", [a])[0]
    assert row["principal"] == "analyst1" and row["task_kind"] == "analysis" and row["ttl"].total_seconds() == 86400
    with pytest.raises(ValidationError):
        issue_work_ref(env.store, "nobody", "analysis")
    with pytest.raises(ValidationError):
        issue_work_ref(env.store, "analyst1", "")


def test_receipts_link_only_through_issued_refs(env):
    wr = env.ref()
    lines = correction_receipts(wr, plan_desc(), plan_desc(strategy="exists"))
    lines += [lines[0], {**lines[0], "receipt_id": "x1", "work_ref": "wr-unknown"}]
    path = env.receipts(lines)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("not json\n" + json.dumps({**lines[0], "receipt_id": "bad", "extra": 1}) + "\n"
                 + json.dumps({**lines[1], "receipt_id": "bad2", "plan": plan_desc()}) + "\n")
    assert ingest_receipts(env.store, path) == IngestReport(accepted=3, duplicates=1, unmatched=1, rejected=3)
    rows = env.store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.receipt")
    assert ingest_receipts(env.store, path) == IngestReport(accepted=0, duplicates=5, unmatched=0, rejected=3)
    assert env.store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.receipt") == rows == 4
    assert env.store.query("SELECT matched FROM {catalog}.harvest.receipt WHERE receipt_id = 'x1'") == [{"matched": False}]


def _usage(tmp, rows):
    p = tmp / "usage.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return p


def test_usage_level_1_stores_no_content(env):
    wr = env.ref()
    base = {"request_id": "u1", "event_time": "2026-01-12T09:00:00Z", "requester": "analyst1",
            "destination_model": "model-a", "input_tokens": 100, "output_tokens": 20, "status_code": 200,
            "auth_mode": "oauth", "work_ref": wr, "coding_agent": "agent-x"}
    rows = [base, {**base, "request_id": "u2", "work_ref": None},
            {**base, "request_id": "u3", "prompt": "SECRET PROMPT TEXT", "response": "SECRET RESPONSE TEXT"},
            {**base, "request_id": "u4", "colour": "x"}, base]
    rep = ingest_usage(env.store, env.cfg, _usage(env.tmp, rows))
    assert rep == IngestReport(accepted=1, duplicates=1, unmatched=1, rejected=2)
    for t in env.store.query("SELECT table_schema s, table_name t, column_name c FROM information_schema.columns "
                             "WHERE table_catalog = ? AND data_type = 'VARCHAR'", [env.cfg.catalog]):
        hits = env.store.scalar(f"SELECT COUNT(*) FROM {{catalog}}.{t['s']}.{t['t']} WHERE {t['c']} LIKE '%SECRET%'")
        assert hits == 0, t
    daily = env.store.query("SELECT * FROM {catalog}.harvest.usage_daily")
    assert daily == [{"usage_date": "2026-01-12", "team": "analyst", "coding_agent": "agent-x", "model": "model-a",
                      "purpose": None, "sessions": 0, "requests": 1, "input_tokens": 100, "output_tokens": 20},
                     {"usage_date": "2026-01-12", "team": "analyst", "coding_agent": "agent-x", "model": "model-a",
                      "purpose": "analysis", "sessions": 1, "requests": 1, "input_tokens": 100, "output_tokens": 20}]
    assert set(USAGE_COLUMNS) == {r["column_name"] for r in env.store.query(
        "SELECT column_name FROM information_schema.columns WHERE table_catalog = ? AND table_name = 'usage_request'",
        [env.cfg.catalog])}


def test_no_person_columns_outside_restricted(env):
    cols = env.store.query("SELECT table_schema, column_name FROM information_schema.columns WHERE table_catalog = ? "
                           "AND table_schema IN ('harvest', 'ontology', 'loop')", [env.cfg.catalog])
    assert not {c["column_name"] for c in cols} & {"requester", "principal", "user", "email"}
