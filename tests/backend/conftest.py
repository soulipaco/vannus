"""Fixtures for the Databricks backend's offline tests. Nothing here reaches
a workspace: every store runs on a fake statement runner."""

from __future__ import annotations

import pytest

from vannus.backend.databricks import set_runner_factory


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for name in ("VANNUS_CATALOG", "VANNUS_CONFIG", "VANNUS_WAREHOUSE_ID", "DATABRICKS_CONFIG_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    yield
    set_runner_factory(None)
