"""Check the published benchmark fixtures independently of the application."""

import json
import re
from collections import Counter
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2] / "src" / "vannus" / "estate2"


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


TASKS = yaml.safe_load(read("tasks.yml"))["tasks"]
TRAPS = yaml.safe_load(read("traps.yml"))["traps"]
METRICS = yaml.safe_load(read("metrics.yml"))["metrics"]


def references():
    """Use the documented queries themselves as the test vectors."""
    result = {}
    for section in read("PLANNER.md").split("\n### ")[1:]:
        title, body = section.split("\n", 1)
        task_id, metric = title.split(" / ")
        assert task_id not in result
        queries = re.findall(r"```sql\n(.*?)\n```", body, re.DOTALL)
        values = re.findall(r"gives \*\*([0-9.]+)\*\*", body)
        changes = re.findall(r"Applying (T\d+) gives", body)
        assert len(queries) == len(values) == 1 + len(changes), title
        result[task_id] = (metric.strip("`"), changes, queries, values)
    return result


REFS = references()


@pytest.fixture(scope="module")
def estate(tmp_path_factory):
    import duckdb

    path = tmp_path_factory.mktemp("estate2") / "fixture_db.duckdb"
    with duckdb.connect(str(path)) as db:
        db.execute(read("estate.sql").format(estate=path.stem))
        yield db


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task["task_id"])
def test_reference_sql(estate, task):
    metric, changes, queries, values = REFS[task["task_id"]]
    assert metric == task["metric"]
    assert changes == task["depends_on"]
    results = []
    for query, value in zip(queries, values, strict=True):
        rows = estate.execute(query.format(estate="fixture_db")).fetchall()
        assert rows == [(float(value),)]
        results.append(rows[0][0])
    assert results[-1] == task["expected"]
    if changes:
        assert results[0] != results[-1]


def test_coverage():
    ids = {t["task_id"] for t in TASKS}
    assert ids == REFS.keys()
    assert len(ids) == len(TASKS)
    assert Counter(t["split"] for t in TASKS) == {"practice": 7, "heldout": 10, "control": 2}
    assert len(TRAPS) == len({t["id"] for t in TRAPS}) == 6
    assert {t["predicate"] for t in TRAPS} == {
        "unit", "superseded_by", "fiscal_year_start", "excluded_values", "value_alias", "net_of"
    }
    for trap in TRAPS:
        assert trap["check_sql"] is None
        linked = [t for t in TASKS if trap["id"] in t["depends_on"]]
        assert {t["split"] for t in linked} == {"practice", "heldout"}
        assert {t["task_id"] for t in linked} == set(trap["tasks"])

    metrics = {m["name"]: m for m in METRICS}
    for task in TASKS:
        metric = metrics[task["metric"]]
        expected_links = [t["id"] for t in TRAPS if task["task_id"] in t["tasks"]]
        assert task["depends_on"] == expected_links
        assert len(expected_links) == (0 if task["split"] == "control" else 1)
        name = task["sources"][0].removeprefix("table:estate.")
        if "measure" in metric:
            assert metric["measure"].rsplit(".", 1)[0] == name
        _, changes, queries, _ = REFS[task["task_id"]]
        assert changes == expected_links
        assert f"FROM {{estate}}.{name}\n" in queries[0]
        for key, value in task["params"].items():
            if key not in {"fiscal_year", "quarter"}:
                assert f"{key} = '{value}'" in queries[0]


def test_shared_table_scope():
    """Both shipment reports need all their own rows even with both rules present."""
    exclusion = next(t for t in TRAPS if t["predicate"] == "excluded_values")
    alias = next(t for t in TRAPS if t["predicate"] == "value_alias")
    codes = json.loads(exclusion["value"])
    assert len(codes) == 2 and len(set(codes)) == 2
    for task_id in exclusion["tasks"] + alias["tasks"]:
        metric, _, (_, sql), _ = REFS[task_id]
        if task_id in exclusion["tasks"]:
            assert exclusion["qualifiers"] == {"metric": f"metric:{metric}"}
            assert all(f"'{code}'" in sql for code in codes)
            assert "region" not in sql
        else:
            assert exclusion["qualifiers"]["metric"] != f"metric:{metric}"
            assert f"'{alias['value']}'" in sql and f"'{alias['qualifiers']['alias']}'" in sql
            assert "desk_code" not in sql


def test_served_sql_has_no_giveaways():
    sql = read("estate.sql").lower()
    blocked = {
        "--", "/*", "test", "internal", "legacy", "old", "deprecated", "supersed",
        "fiscal", "quarter", "exclude", "alias", "cents", "currency", "net_of", "trap",
    }
    assert not {word for word in blocked if word in sql}


def test_visibility():
    grants = yaml.safe_load(read("grants.yml"))
    principals = yaml.safe_load(read("principals.yml"))
    assert principals["tok-eval"]["team"] == "evaluation"
    for token in ("tok-analyst", "tok-eval"):
        schemas = {s for role in principals[token]["roles"] for s in grants[role]}
        assert "finance" not in schemas
        for task in TASKS:
            assert all(source.split(".")[1] in schemas for source in task["sources"])
