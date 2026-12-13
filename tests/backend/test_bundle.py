"""The bundle (bundle/databricks.yml and resources/), offline.

The structural checks always run. The schema check validates every file
against the JSON schema the installed Databricks CLI prints with
``databricks bundle schema`` (a local command; no workspace call). It is
skipped when the CLI is not on PATH. ``databricks bundle validate`` itself
needs a signed-in profile and is run by hand (docs/DATABRICKS.md)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

BUNDLE = Path(__file__).resolve().parents[2] / "bundle"
FILES = [BUNDLE / "databricks.yml", *sorted((BUNDLE / "resources").glob("*.yml"))]
FREE_EDITION_MAX_CONCURRENT_TASKS = 5


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _resources() -> dict:
    out: dict = {}
    for f in FILES:
        for kind, items in (_load(f).get("resources") or {}).items():
            out.setdefault(kind, {}).update(items)
    return out


def test_targets_name_profiles_only():
    root = _load(BUNDLE / "databricks.yml")
    targets = root["targets"]
    assert {k: v["workspace"] for k, v in targets.items()} == {"free": {"profile": "DEFAULT"},
                                                               "trial": {"profile": "trial"}}
    assert targets["free"].get("default") is True


def test_variables_and_defaults():
    v = _load(BUNDLE / "databricks.yml")["variables"]
    assert v["catalog"]["default"] == "ai_hub"
    # "estate": the task files name sources table:estate.… (docs/DATABRICKS.md, open point 1)
    assert v["estate_catalog"]["default"] == "estate"
    assert v["catalog"]["default"] != v["estate_catalog"]["default"]
    assert "lookup" in v["warehouse_id"] and "default" not in v["warehouse_id"]


def test_no_hosts_ids_tokens_or_emails_in_the_bundle_or_app():
    texts = [f.read_text(encoding="utf-8") for f in FILES]
    texts += [p.read_text(encoding="utf-8") for p in (BUNDLE.parent / "app").glob("*.y*ml")]
    for text in texts:
        assert not re.search(r"https?://", text)
        assert not re.search(r"\bdapi[0-9a-f]{8,}", text)
        assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}", text)
        assert not re.search(r"\b[0-9a-f]{16}\b", text)  # warehouse ids look like this


def test_jobs_are_serverless_and_within_the_free_edition_task_limit():
    jobs = _resources()["jobs"]
    assert set(jobs) == {"vannus_estate_load", "vannus_harvest", "vannus_loop"}
    total = 0
    for job in jobs.values():
        assert job["max_concurrent_runs"] == 1
        assert "schedule" not in job and "trigger" not in job
        envs = {e["environment_key"] for e in job["environments"]}
        for task in job["tasks"]:
            assert "new_cluster" not in task and "existing_cluster_id" not in task and "job_cluster_key" not in task
            assert task["environment_key"] in envs
            params = task["python_wheel_task"]["parameters"]
            assert params[:2] == ["--backend", "databricks"]
            assert "${var.warehouse_id}" in params
        for dep in (d for e in job["environments"] for d in e["spec"]["dependencies"]):
            assert (BUNDLE / "resources" / dep).parent.resolve() == (BUNDLE.parent / "app" / "wheels").resolve()
        # Tasks form one chain, so a run has one task active at a time.
        keys = [t["task_key"] for t in job["tasks"]]
        for prev, task in zip(keys, job["tasks"][1:]):
            assert task["depends_on"] == [{"task_key": prev}]
        total += 1  # at most one active task per job (one run, one chain)
    # Even with every job running at once, the account stays within the limit.
    assert total <= FREE_EDITION_MAX_CONCURRENT_TASKS


def test_app_uses_the_warehouse_resource_and_the_app_folder():
    app = _resources()["apps"]["vannus_context"]
    # paths in an included file are relative to that file (resources/)
    assert (BUNDLE / "resources" / app["source_code_path"]).resolve() == (BUNDLE.parent / "app").resolve()
    assert app["resources"][0]["name"] == "sql-warehouse"
    assert app["resources"][0]["sql_warehouse"]["permission"] == "CAN_USE"
    env = {e["name"]: e for e in app["config"]["env"]}
    assert env["VANNUS_WAREHOUSE_ID"]["value_from"] == "sql-warehouse"
    assert env["VANNUS_CATALOG"]["value"] == "${var.catalog}"
    assert re.fullmatch(r"[a-z0-9-]{2,30}", app["name"])


@pytest.mark.skipif(shutil.which("databricks") is None, reason="Databricks CLI not on PATH")
def test_bundle_files_match_the_cli_schema():
    jsonschema = pytest.importorskip("jsonschema")
    out = subprocess.run(["databricks", "bundle", "schema"], capture_output=True, timeout=120, check=True)
    schema = json.loads(out.stdout.decode("utf-8"))

    def fix(o):  # Go's \p{..} classes are not Python regex; \w is close enough for names
        if isinstance(o, dict):
            return {k: (re.sub(r"\\p\{[A-Za-z]+\}", r"\\w", v) if k == "pattern" and isinstance(v, str) else fix(v))
                    for k, v in o.items()}
        if isinstance(o, list):
            return [fix(x) for x in o]
        return o

    validator = jsonschema.Draft7Validator(fix(schema))
    for f in FILES:
        errors = [f"{list(e.path)}: {e.message[:200]}" for e in validator.iter_errors(_load(f))]
        assert errors == [], f"{f.name}: {errors}"
    # The check is strict: an unknown key fails.
    bad = _load(BUNDLE / "resources" / "jobs.yml")
    bad["resources"]["jobs"]["vannus_harvest"]["no_such_key"] = 1
    assert list(validator.iter_errors(bad))
