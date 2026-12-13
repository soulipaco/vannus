"""Configuration (DESIGN §7.2).

This is the only module that reads configuration files or environment
variables, and the only place where the default catalog name appears.
"""

from __future__ import annotations

import importlib.util
import os
import re
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from vannus.errors import ConfigError

DEFAULT_CATALOG = "ai_hub"
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_WAREHOUSE_RE = re.compile(r"^[A-Za-z0-9]{1,64}$")
_PROFILE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


@dataclass(frozen=True)
class Config:
    catalog: str = DEFAULT_CATALOG
    estate_catalog: str = "estate"
    backend: str = "duckdb"
    data_dir: Path = Path(".vannus")
    harvest_level: int = 1
    usage_source: str = "fixture"
    lineage_source: str = "sql_parse"
    server_host: str = "local"
    publish_targets: tuple[str, ...] = field(default_factory=tuple)
    reviewer: str = "cli"
    note_preview: str = "client_prompt"
    pseudonym_key_env: str = "VANNUS_PSEUDONYM_KEY"
    support_min_work_refs: int = 2
    gap_score_threshold: float = 0.5
    response_token_cap: int = 2000
    retention_usage_days: int = 90
    retention_content_hours: int = 24
    # Phase 1b: path of the coding-agent CLI the pilot runs (Claude Code).
    # Empty means: env VANNUS_AGENT_CLI, else `claude` on PATH.
    agent_cli: str = ""
    # Phase 1c: which synthetic estate (package data) to use. ``estate1`` is
    # the phase-1 estate and is the default; ``estate2`` needs ``vannus.estate2``.
    estate_set: str = "estate1"
    # Phase 2, backend = "databricks": the SQL warehouse every statement runs
    # on, and the Databricks CLI profile to authenticate with. Never commit
    # either: set them in a git-ignored vannus.toml or through VANNUS_WAREHOUSE_ID
    # and DATABRICKS_CONFIG_PROFILE. An empty profile means the SDK's default
    # authentication (inside a Databricks App: the App's service principal).
    warehouse_id: str = ""
    databricks_profile: str = ""

    # Paths derived from data_dir -------------------------------------------
    @property
    def data_path(self) -> Path:
        return Path(self.data_dir).resolve()

    @property
    def vannus_db_path(self) -> Path:
        return self.data_path / "vannus.duckdb"

    @property
    def estate_db_path(self) -> Path:
        return self.data_path / "estate.duckdb"

    @property
    def knowledge_dir(self) -> Path:
        return self.data_path / "knowledge"

    @property
    def estate_repo_dir(self) -> Path:
        return self.data_path / "estate_repo"

    @property
    def estate_package(self) -> str:
        """The package holding ``estate.sql``, ``grants.yml``, ``metrics.yml``,
        ``principals.yml`` and ``traps.yml`` for the selected estate."""
        return ESTATE_SETS[self.estate_set][0]

    @property
    def tasks_package(self) -> str:
        """The package holding the selected estate's ``tasks.yml``."""
        return ESTATE_SETS[self.estate_set][1]

    def pseudonym_key(self) -> bytes | None:
        """The pseudonymisation key from the environment variable named in
        ``pseudonym_key_env``; ``None`` when it is not set."""
        value = os.environ.get(self.pseudonym_key_env)
        return value.encode("utf-8") if value else None


# estate_set -> (package of the estate files, package of tasks.yml). For
# estate1 both stay where phase 1 put them, so nothing changes for it.
ESTATE_SETS: dict[str, tuple[str, str]] = {
    "estate1": ("vannus.estate", "vannus.bench"),
    "estate2": ("vannus.estate2", "vannus.estate2"),
}


def _package_exists(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:
        return False


_CHOICES: dict[str, set[str]] = {
    "usage_source": {"fixture", "client_output", "unity_gateway", "legacy_serving"},
    "lineage_source": {"sql_parse", "system_tables"},
    "server_host": {"local", "app", "uc_functions", "external"},
    "reviewer": {"cli", "auto_after_gates", "pull_request"},
    "note_preview": {"client_prompt", "none"},
}
_PUBLISH_TARGETS = {"uc_comments", "uc_tags", "uc_pages", "metric_views"}
_KEYS = {f.name for f in fields(Config)}


def _int(key: str, value: Any, lo: int, hi: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{key} must be an integer, got {value!r}")
    if value < lo or (hi is not None and value > hi):
        raise ConfigError(f"{key} = {value} is out of range")
    return value


def _validate(values: dict[str, Any]) -> dict[str, Any]:
    out = dict(values)
    for key in ("catalog", "estate_catalog"):
        v = out[key]
        if not isinstance(v, str) or not _NAME_RE.match(v):
            raise ConfigError(f"invalid {key} name: {v!r}")
    if out["catalog"].lower() == out["estate_catalog"].lower():
        raise ConfigError("catalog and estate_catalog must differ")
    if out["backend"] not in ("duckdb", "databricks"):
        raise ConfigError(f"unknown backend: {out['backend']!r}")
    for key in ("warehouse_id", "databricks_profile"):
        if not isinstance(out[key], str):
            raise ConfigError(f"{key} must be a string")
    if out["warehouse_id"] and not _WAREHOUSE_RE.match(out["warehouse_id"]):
        raise ConfigError("warehouse_id must be a warehouse id (letters and digits)")
    if out["databricks_profile"] and not _PROFILE_RE.match(out["databricks_profile"]):
        raise ConfigError("databricks_profile must be a profile name")
    if out["backend"] == "databricks" and not out["warehouse_id"]:
        raise ConfigError("backend 'databricks' needs warehouse_id (or env VANNUS_WAREHOUSE_ID)")
    dd = out["data_dir"]
    if not isinstance(dd, (str, os.PathLike)) or str(dd) == "":
        raise ConfigError(f"invalid data_dir: {dd!r}")
    out["data_dir"] = Path(dd)
    level = _int("harvest_level", out["harvest_level"], 1, 3)
    if level != 1:
        raise ConfigError("phase 1 accepts only harvest_level = 1")
    for key, allowed in _CHOICES.items():
        if out[key] not in allowed:
            raise ConfigError(f"{key} must be one of {sorted(allowed)}, got {out[key]!r}")
    targets = out["publish_targets"]
    if isinstance(targets, str) or not isinstance(targets, (list, tuple)):
        raise ConfigError("publish_targets must be a list")
    for t in targets:
        if t not in _PUBLISH_TARGETS:
            raise ConfigError(f"unknown publish target: {t!r}")
    out["publish_targets"] = tuple(targets)
    if not isinstance(out["pseudonym_key_env"], str) or not _ENV_NAME_RE.match(out["pseudonym_key_env"]):
        raise ConfigError("pseudonym_key_env must be the name of an environment variable")
    _int("support_min_work_refs", out["support_min_work_refs"], 1)
    g = out["gap_score_threshold"]
    if isinstance(g, bool) or not isinstance(g, (int, float)) or not 0 <= g <= 1:
        raise ConfigError(f"gap_score_threshold must be a number in 0..1, got {g!r}")
    out["gap_score_threshold"] = float(g)
    _int("response_token_cap", out["response_token_cap"], 100)
    _int("retention_usage_days", out["retention_usage_days"], 1)
    _int("retention_content_hours", out["retention_content_hours"], 1, 168)
    if not isinstance(out["agent_cli"], str):
        raise ConfigError("agent_cli must be a path string")
    if out["estate_set"] not in ESTATE_SETS:
        raise ConfigError(f"estate_set must be one of {sorted(ESTATE_SETS)}, got {out['estate_set']!r}")
    for package in dict.fromkeys(ESTATE_SETS[out["estate_set"]]):
        if not _package_exists(package):
            raise ConfigError(f"estate_set = {out['estate_set']!r} needs the package {package}, which is not "
                              "installed in this checkout yet")
    return out


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError as exc:
        raise ConfigError(f"configuration file not found: {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"invalid TOML in {path}: {exc}") from exc


def load_config(path: str | os.PathLike | None = None, **overrides: Any) -> Config:
    """Load the configuration.

    Order, later wins: defaults, the file (``path``, else ``VANNUS_CONFIG``,
    else ``./vannus.toml`` if it exists), ``VANNUS_CATALOG``, then
    ``overrides``. ``VANNUS_WAREHOUSE_ID`` and ``DATABRICKS_CONFIG_PROFILE``
    fill ``warehouse_id`` and ``databricks_profile`` when the file leaves
    them empty. Raises ``ConfigError`` for an unknown key, an invalid
    catalog name or a value out of range.
    """
    values: dict[str, Any] = {f.name: getattr(Config(), f.name) for f in fields(Config)}

    file_path: Path | None = None
    if path is not None:
        file_path = Path(path)
    elif os.environ.get("VANNUS_CONFIG"):
        file_path = Path(os.environ["VANNUS_CONFIG"])
    elif Path("vannus.toml").is_file():
        file_path = Path("vannus.toml")
    if file_path is not None:
        data = _read_toml(file_path)
        unknown = set(data) - _KEYS
        if unknown:
            raise ConfigError(f"unknown configuration key(s): {sorted(unknown)}")
        values.update(data)

    env_catalog = os.environ.get("VANNUS_CATALOG")
    if env_catalog:
        values["catalog"] = env_catalog
    env_warehouse = os.environ.get("VANNUS_WAREHOUSE_ID")
    if env_warehouse and not values.get("warehouse_id"):
        values["warehouse_id"] = env_warehouse
    env_profile = os.environ.get("DATABRICKS_CONFIG_PROFILE")
    if env_profile and not values.get("databricks_profile"):
        values["databricks_profile"] = env_profile
    env_cli = os.environ.get("VANNUS_AGENT_CLI")
    if env_cli and not values.get("agent_cli"):
        values["agent_cli"] = env_cli

    unknown = set(overrides) - _KEYS
    if unknown:
        raise ConfigError(f"unknown configuration key(s): {sorted(unknown)}")
    values.update(overrides)

    return Config(**_validate(values))


def render_sql(text: str, cfg: Config) -> str:
    """Replace ``{catalog}`` and ``{estate}`` with the configured aliases."""
    return text.replace("{catalog}", cfg.catalog).replace("{estate}", cfg.estate_catalog)


__all__ = ["Config", "load_config", "render_sql", "ESTATE_SETS"]
