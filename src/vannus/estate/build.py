"""Build the synthetic estate (DESIGN §7.8).

``build_estate(cfg)`` writes ``data_dir/estate.duckdb`` from ``estate.sql``
and commits the SQL to a small Git repository ``data_dir/estate_repo``, from
which the build-plane nodes are extracted. Scale 1 is exactly §7.8.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import datetime

import yaml

from vannus import _git
from vannus._util import utc_now
from vannus.config import Config
from vannus.errors import ValidationError
from vannus.store import estate_executor, read_package_text, split_statements

SCHEMAS = ("sales", "finance", "inventory")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# The scale-1 block, repeated with id offsets for scale > 1 (amounts reseeded).
_BASE_CUSTOMERS = [(101, 10, "north"), (110, 11, "south"), (111, 11, "south"), (120, 12, "north"),
                   (121, 12, "north"), (130, 13, "west"), (131, 13, "west")]
_BASE_CUSTOMERS_V1 = [(10, "east"), (11, "south"), (12, "east"), (13, "west")]
_BASE_ORDERS = [(1, 10, 101, 1200, None), (2, 11, 111, 700, None), (3, 10, 101, 900, None),
                (4, 12, 121, 900, None), (5, 11, 111, 500, "2026-01-05"), (6, 13, 131, 300, None),
                (7, 10, 101, 500, None), (8, 13, 131, 250, None)]
_BASE_LINES = [(1, 1, "blue"), (2, 1, "blue"), (3, 2, "blue"), (4, 3, "green"), (5, 3, "green"),
               (6, 3, "green"), (7, 4, "green"), (8, 5, "blue"), (9, 6, "red"), (10, 7, "amber"),
               (11, 7, "amber"), (12, 8, "yellow")]


@dataclass(frozen=True)
class EstateInfo:
    tables: list[str] = field(default_factory=list)  # "schema.table"
    traps: list[str] = field(default_factory=list)   # trap ids, e.g. "T1"


def load_traps(cfg: Config | None = None) -> list[dict]:
    """Ground truth of the selected estate (``estate_set``; estate1 without a config)."""
    package = cfg.estate_package if cfg is not None else "vannus.estate"
    return yaml.safe_load(read_package_text(package, "traps.yml"))["traps"]


def _lit(v: object) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, str):
        return "'" + v.replace("'", "''") + "'"
    return str(v)


def _scaled_sql(scale: int, seed: int) -> str:
    """INSERT statements for blocks 1..scale-1. Each block repeats the scale-1
    structure (duplicate customer ids with unique keys, a deprecated
    dimension with other regions, multi-line orders, one soft-deleted order)
    with offset ids and seeded amounts, so every trap is preserved."""
    if scale == 1:
        return ""
    out = ["", "-- generated rows for scale > 1 (seeded)"]
    for k in range(1, scale):
        rng = random.Random(f"{seed}:{k}")
        cust = [(ck + 1000 * k, cid + 100 * k, r) for ck, cid, r in _BASE_CUSTOMERS]
        v1 = [(cid + 100 * k, r) for cid, r in _BASE_CUSTOMERS_V1]
        orders = [(oid + 100 * k, cid + 100 * k, ck + 1000 * k, rng.randrange(1, 40) * 50, d)
                  for oid, cid, ck, _amt, d in _BASE_ORDERS]
        lines = [(lid + 100 * k, oid + 100 * k, c) for lid, oid, c in _BASE_LINES]
        for table, rows in (("sales.customers", cust), ("sales.customers_v1", v1),
                            ("sales.orders", orders), ("sales.order_lines", lines)):
            values = ", ".join("(" + ", ".join(_lit(v) for v in row) + ")" for row in rows)
            out.append(f"INSERT INTO {{estate}}.{table} VALUES {values};")
    return "\n".join(out) + "\n"


def estate_sql_text(scale: int = 1, seed: int = 0, package: str = "vannus.estate") -> str:
    if not isinstance(scale, int) or isinstance(scale, bool) or scale < 1:
        raise ValidationError(f"scale must be an integer >= 1, got {scale!r}")
    if package != "vannus.estate" and scale != 1:
        raise ValidationError("scale > 1 exists for estate1 only")
    return read_package_text(package, "estate.sql") + _scaled_sql(scale, seed)


_CREATE_SCHEMA = re.compile(r"CREATE\s+SCHEMA\s+(?:IF\s+NOT\s+EXISTS\s+)?\{estate\}\.([A-Za-z_][A-Za-z0-9_]*)", re.I)


def _schemas(cfg: Config, text: str) -> tuple[str, ...]:
    """The schemas a rebuild drops: phase 1's three for estate1, else those
    the selected estate's SQL creates."""
    if cfg.estate_package == "vannus.estate":
        return SCHEMAS
    return tuple(dict.fromkeys(_CREATE_SCHEMA.findall(text)))


def build_estate(cfg: Config, scale: int = 1, seed: int = 0, now: datetime | None = None) -> EstateInfo:
    """(Re)create the estate database and commit its SQL to ``estate_repo``.
    The estate comes from the package ``estate_set`` selects."""
    text = estate_sql_text(scale, seed, cfg.estate_package)
    with estate_executor(cfg) as run:
        for schema in _schemas(cfg, text):
            run(f"DROP SCHEMA IF EXISTS {{estate}}.{schema} CASCADE")
        for stmt in split_statements(text):
            run(stmt)
        rows = run(
            "SELECT table_schema, table_name FROM information_schema.tables "
            f"WHERE table_catalog = '{cfg.estate_catalog}' ORDER BY table_schema, table_name"
        )
    repo = cfg.estate_repo_dir
    _git.init_repo(repo)
    path = repo / "estate.sql"
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if old != text or _git.head(repo) is None:
        path.write_text(text, encoding="utf-8", newline="\n")
        _git.commit_all(repo, f"estate build scale={scale} seed={seed}", when=utc_now(now))
    tables = [f"{r['table_schema']}.{r['table_name']}" for r in rows]
    return EstateInfo(tables=tables, traps=[t["id"] for t in load_traps(cfg)])


def rename_column(cfg: Config, table: str, old: str, new: str) -> None:
    """Rename a column in the estate, e.g.
    ``rename_column(cfg, "sales.customers", "customer_key", "ckey")``.
    Emulates a schema change made outside Vannus."""
    parts = table.split(".")
    if len(parts) != 2 or not all(_IDENT.match(p) for p in parts):
        raise ValidationError(f"table must be 'schema.table', got {table!r}")
    for name in (old, new):
        if not _IDENT.match(name):
            raise ValidationError(f"invalid column name: {name!r}")
    with estate_executor(cfg) as run:
        run(f"ALTER TABLE {{estate}}.{parts[0]}.{parts[1]} RENAME COLUMN {old} TO {new}")


__all__ = ["EstateInfo", "build_estate", "rename_column", "load_traps", "estate_sql_text"]
