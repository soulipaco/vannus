import re
from datetime import datetime
from pathlib import Path

from vannus.store import read_package_text, split_statements

DOC = Path(__file__).resolve().parents[2] / "docs" / "PRIVACY.md"


def ddl_columns() -> dict[str, list[str]]:
    out = {}
    for name in ("ontology.sql", "harvest.sql", "loop.sql"):
        for stmt in split_statements(read_package_text("vannus.sql", name)):
            m = re.match(r"CREATE TABLE \{catalog\}\.(\w+)\.(\w+)\s*\((.*)\)\s*$", stmt, re.S)
            if m:
                cols = [c.strip().split()[0] for c in m.group(3).split(",")]
                out[f"{m.group(1)}.{m.group(2)}"] = cols
    return out


def test_privacy_doc_lists_every_table():
    text = DOC.read_text(encoding="utf-8")
    tables = ddl_columns()
    assert len(tables) == 23  # phase 1c: loop.gap_answer
    for qualified in tables:
        schema, table = qualified.split(".")
        assert f"`{{catalog}}.{schema}`" in text, schema
        assert re.search(rf"\| {table}[.,]", text) or f"{table}.*" in text, qualified


def test_privacy_doc_names_existing_tests():
    text = DOC.read_text(encoding="utf-8")
    here = Path(__file__).parent
    for file, test in set(re.findall(r"`(test_\w+\.py)::(test_\w+)`", text)):
        assert f"def {test}(" in (here / file).read_text(encoding="utf-8"), (file, test)


def test_usage_retention(env):
    from vannus.harvest.usage import apply_retention

    env.store.execute("INSERT INTO {catalog}.harvest_restricted.usage_request (request_id, event_time, requester) "
                      "VALUES ('old', ?, 'analyst1'), ('new', ?, 'analyst1')",
                      [datetime(2026, 1, 1), datetime(2026, 6, 1)])
    assert apply_retention(env.store, env.cfg, now=datetime(2026, 6, 2)) == 1
    assert env.store.query("SELECT request_id FROM {catalog}.harvest_restricted.usage_request") == [{"request_id": "new"}]
