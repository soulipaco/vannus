"""The store: one DuckDB connection with the Vannus database attached as
``{catalog}`` and the synthetic estate attached as ``{estate}`` (DESIGN §7.4–7.5).

With ``backend = "databricks"`` (phase 2) ``open_store`` returns a
``vannus.backend.databricks.DatabricksStore`` instead: the same methods, run on
a SQL warehouse, with ``{catalog}`` and ``{estate}`` as two Unity Catalog
catalogs.
"""

from __future__ import annotations

import re
import threading
import weakref
from contextlib import contextmanager
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import Any, Callable, Iterator

import duckdb
import yaml

from vannus import _git
from vannus._util import utc_now
from vannus.config import Config, render_sql

GENESIS_RELEASE_ID = "rel-0000"
SQL_FILES = ("ontology.sql", "harvest.sql", "loop.sql")

# Open stores by resolved data_dir, so that estate changes made through
# ``vannus.estate.build`` while a store is open go through that connection.
_OPEN: "weakref.WeakValueDictionary[str, Store]" = weakref.WeakValueDictionary()
_PARAM_RE = re.compile(r"(?<![:\w]):([A-Za-z_][A-Za-z0-9_]*)")


def split_statements(text: str) -> list[str]:
    """Strip ``--`` line comments and split on ``;``. Only for the package's
    own SQL files, which hold no ``;`` or ``--`` inside string literals."""
    lines = []
    for line in text.splitlines():
        idx = line.find("--")
        lines.append(line if idx < 0 else line[:idx])
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def _bind(sql: str, params: Any) -> str:
    """Accept ``:name`` placeholders for dict parameters (DuckDB uses ``$name``)."""
    if isinstance(params, dict) and params:
        return _PARAM_RE.sub(lambda m: "$" + m.group(1) if m.group(1) in params else m.group(0), sql)
    return sql


class Store:
    """A DuckDB connection with ``{catalog}`` and ``{estate}`` attached.

    ``query`` is the read path; ``execute`` changes data. Both render the
    ``{catalog}`` and ``{estate}`` placeholders before running.
    """

    def __init__(self, cfg: Config, con: duckdb.DuckDBPyConnection):
        self.cfg = cfg
        self._con = con
        self._lock = threading.RLock()
        self.closed = False

    # -- public read/write path ----------------------------------------------
    def query(self, sql: str, params: Any = None) -> list[dict]:
        with self._lock:
            cur = self._con.execute(_bind(render_sql(sql, self.cfg), params), params or None)
            if cur.description is None:
                return []
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def execute(self, sql: str, params: Any = None) -> None:
        with self._lock:
            self._con.execute(_bind(render_sql(sql, self.cfg), params), params or None)

    def executemany(self, sql: str, rows: list) -> None:
        if not rows:
            return
        with self._lock:
            self._con.executemany(render_sql(sql, self.cfg), rows)

    def scalar(self, sql: str, params: Any = None) -> Any:
        rows = self.query(sql, params)
        if not rows:
            return None
        return next(iter(rows[0].values()))

    def executor(self) -> Callable[[str], list[dict]]:
        """Run one statement (placeholders rendered here) and return its rows:
        the shape the phase-2 publisher, extractors and harvester use, on
        either backend."""
        return lambda sql: self.query(sql)

    def prepare(self) -> None:
        """Nothing to create on DuckDB: ``open_store`` attaches both files.
        (The Databricks store creates its two catalogs here.)"""

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """All or nothing: used where a refused operation must change no state."""
        with self._lock:
            self._con.execute("BEGIN TRANSACTION")
            try:
                yield
            except BaseException:
                self._con.execute("ROLLBACK")
                raise
            else:
                self._con.execute("COMMIT")

    def close(self) -> None:
        with self._lock:
            if not self.closed:
                self._con.close()
                self.closed = True
                _OPEN.pop(str(self.cfg.data_path), None)

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def open_store(cfg: Config, estate_read_only: bool = False) -> Store:
    """Open the store with ``data_dir/vannus.duckdb`` attached as ``{catalog}``
    and ``data_dir/estate.duckdb`` as ``{estate}``.

    ``estate_read_only`` attaches the estate read-only. ``vannus serve`` uses
    it: DuckDB lets several processes open a file read-only together, but a
    read-write opener locks out every other process, including the bench
    server (``vannus bench-serve``).

    With ``backend = "databricks"`` this returns a ``DatabricksStore``;
    ``estate_read_only`` is then a matter of Unity Catalog grants, not of the
    connection, and is ignored."""
    cfg.data_path.mkdir(parents=True, exist_ok=True)
    if cfg.backend == "databricks":
        from vannus.backend.databricks import open_databricks_store

        existing = _OPEN.get(str(cfg.data_path))
        if existing is not None and not existing.closed:
            existing.close()
        dstore = open_databricks_store(cfg)
        _OPEN[str(cfg.data_path)] = dstore  # type: ignore[assignment]
        migrate_store(dstore)  # type: ignore[arg-type]
        return dstore  # type: ignore[return-value]
    existing = _OPEN.get(str(cfg.data_path))
    if existing is not None and not existing.closed:
        # One connection per data directory per process: DuckDB refuses to
        # attach the same file twice.
        existing.close()
    con = duckdb.connect(":memory:")
    con.execute(f"ATTACH '{_sql_path(cfg.vannus_db_path)}' AS {cfg.catalog}")
    mode = " (READ_ONLY)" if estate_read_only else ""
    con.execute(f"ATTACH '{_sql_path(cfg.estate_db_path)}' AS {cfg.estate_catalog}{mode}")
    store = Store(cfg, con)
    _OPEN[str(cfg.data_path)] = store
    migrate_store(store)
    return store


def migrate_store(store: Store) -> bool:
    """Bring a store made before phase 1c up to the current tables, so it
    stays readable: ``loop.release`` gains ``order_key`` and ``loop.gap_answer``
    is created. Idempotent; does nothing on a store without a ``loop`` schema
    (``init_store`` creates that). Returns whether anything changed."""
    if not store.scalar(
        "SELECT COUNT(*) FROM information_schema.schemata WHERE catalog_name = ? AND schema_name = 'loop'",
        [store.cfg.catalog],
    ):
        return False
    changed = False
    if _table_exists(store, "loop", "release") and not store.scalar(
        "SELECT COUNT(*) FROM information_schema.columns WHERE table_catalog = ? AND table_schema = 'loop' "
        "AND table_name = 'release' AND column_name = 'order_key'", [store.cfg.catalog],
    ):
        store.execute("ALTER TABLE {catalog}.loop.release ADD COLUMN order_key STRING")
        changed = True
    if not _table_exists(store, "loop", "gap_answer"):
        for stmt in split_statements(read_package_text("vannus.sql", "loop.sql")):
            if stmt.startswith("CREATE TABLE {catalog}.loop.gap_answer"):
                store.execute(stmt)
                changed = True
    return changed


def _sql_path(p: Path) -> str:
    return str(p).replace("'", "''")


@contextmanager
def estate_executor(cfg: Config) -> Iterator[Callable[[str], list[dict]]]:
    """Run SQL against the estate: through the open store for this data_dir if
    there is one, else through a direct connection to ``estate.duckdb``.
    SQL uses the ``{estate}`` placeholder."""
    store = _OPEN.get(str(cfg.data_path))
    if store is not None and not store.closed:
        yield lambda sql: store.query(sql)
        return
    cfg.data_path.mkdir(parents=True, exist_ok=True)
    if cfg.backend == "databricks":
        from vannus.backend.databricks import open_databricks_store

        dstore = open_databricks_store(cfg)
        try:
            dstore.execute(f"CREATE CATALOG IF NOT EXISTS {cfg.estate_catalog}")
            yield dstore.executor()
        finally:
            dstore.close()
        return
    con = duckdb.connect(":memory:")
    try:
        con.execute(f"ATTACH '{_sql_path(cfg.estate_db_path)}' AS {cfg.estate_catalog}")

        def run(sql: str) -> list[dict]:
            cur = con.execute(render_sql(sql, cfg))
            if cur.description is None:
                return []
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

        yield run
    finally:
        con.close()


def _table_exists(store: Store, schema: str, table: str) -> bool:
    n = store.scalar(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_catalog = ? AND table_schema = ? AND table_name = ?",
        [store.cfg.catalog, schema, table],
    )
    return bool(n)


def read_package_text(package: str, name: str) -> str:
    return resources.files(package).joinpath(name).read_text(encoding="utf-8")


def init_store(store: Store, cfg: Config, now: datetime | None = None) -> None:
    """Create every table of §7.4, the type registry, the genesis release, the
    ``stable`` channel and the knowledge repository. Idempotent."""
    ts = utc_now(now)
    store.prepare()
    for name in SQL_FILES:
        text = read_package_text("vannus.sql", name)
        for stmt in split_statements(text):
            stmt = stmt.replace("CREATE TABLE {catalog}", "CREATE TABLE IF NOT EXISTS {catalog}")
            store.execute(stmt)

    if not store.scalar("SELECT COUNT(*) FROM {catalog}.ontology.type_registry"):
        types = yaml.safe_load(read_package_text("vannus.ontology", "types.yml"))
        store.executemany(
            "INSERT INTO {catalog}.ontology.type_registry VALUES (?, ?, ?)",
            [[k["kind"], k["plane"], k["phase"]] for k in types["kinds"]],
        )

    repo = cfg.knowledge_dir
    _git.init_repo(repo)
    (repo / "facts").mkdir(exist_ok=True)
    commit = _git.head(repo)
    if commit is None:
        (repo / "README.md").write_text(
            "# Knowledge repository\n\nOne file per approved fact in `facts/`, written by the Vannus publisher.\n",
            encoding="utf-8",
            newline="\n",  # byte-identical on every platform, so release commit ids are too
        )
        commit = _git.commit_all(repo, f"release {GENESIS_RELEASE_ID}: genesis", when=ts)

    if not store.scalar("SELECT COUNT(*) FROM {catalog}.loop.release"):
        store.execute(
            "INSERT INTO {catalog}.loop.release (release_id, parent_id, kind, proposal_id, digest, git_commit, "
            "created_at) VALUES (?, NULL, 'genesis', NULL, NULL, ?, ?)",
            [GENESIS_RELEASE_ID, commit, ts],
        )
    if not store.scalar("SELECT COUNT(*) FROM {catalog}.loop.channel WHERE name = 'stable'"):
        store.execute(
            "INSERT INTO {catalog}.loop.channel VALUES ('stable', ?, ?)", [GENESIS_RELEASE_ID, ts]
        )


__all__ = ["Store", "open_store", "init_store", "migrate_store", "render_sql", "GENESIS_RELEASE_ID",
           "estate_executor"]
