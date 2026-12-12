"""Fixtures for the implementation lane's unit tests."""

from __future__ import annotations

import pytest

from unit_support import make_env


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("VANNUS_CATALOG", raising=False)
    monkeypatch.delenv("VANNUS_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)
    e = make_env(tmp_path)
    yield e
    e.store.close()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    monkeypatch.delenv("VANNUS_CATALOG", raising=False)
    monkeypatch.delenv("VANNUS_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)
