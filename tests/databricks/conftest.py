"""Synthetic inputs only. No credentials, SDK or workspace."""

import json
from pathlib import Path

import pytest

from vannus.config import Config


@pytest.fixture
def cfg():
    return Config(catalog="demo_knowledge", estate_catalog="parcel_lab")


@pytest.fixture
def fixture():
    def read(name):
        return json.loads((Path(__file__).parent / "fixtures" / f"{name}.json").read_text(encoding="utf-8"))
    return read
