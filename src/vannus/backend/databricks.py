"""The Databricks store: the same interface as the DuckDB ``Store``, with every
statement run on a SQL warehouse through the SQL Statement Execution API
(``POST /api/2.0/sql/statements``) by way of ``databricks-sdk``.

Layers, so that everything above the HTTP call is testable offline:

* a **runner** takes one Databricks SQL statement and its named parameters
  (``[{"name", "value", "type"}]``) and returns a ``StatementResult``: the
  result columns with their Databricks type names, and the rows as the API's
  ``JSON_ARRAY`` format gives them (every non-null value a string).
  ``SdkStatementRunner`` is the real one; tests pass a fake.
* ``DatabricksStore`` renders ``{catalog}`` / ``{estate}``, rewrites the
  statement for Databricks (``vannus.backend.dialect``), binds the parameters
  by name with a type each, runs it, and turns the strings back into the
  Python values the DuckDB store returns (``int``, ``float``, ``Decimal``,
  ``bool``, naive UTC ``datetime``, ``date``, ``str``).
* ``store.executor()`` is the ``Callable[[str], list[dict]]`` the phase-2
  publisher, extractors and harvester are written against.

Known differences from the DuckDB store (docs/DATABRICKS.md):

* ``transaction()`` is **not atomic**. The Statement Execution API keeps no
  session, so each statement commits by itself. Vannus validates before it
  writes, so a refused operation still changes nothing; a failure part-way
  through a block (network, warehouse) can leave the block half written.
* The estate and the knowledge layer are two Unity Catalog catalogs; the
  knowledge Git repository stays in ``data_dir`` on the machine (or App) that
  runs Vannus.
"""

from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Iterator, Protocol

from vannus.backend.dialect import bind_parameters, inline_nulls, to_databricks
from vannus.config import Config, render_sql
from vannus.errors import ConfigError, VannusError

# executemany: rows per INSERT … VALUES statement. Each row's values travel as
# named parameters; the API states no limit on their number (docs read
# 2026-12-13), so batches are kept small.
INSERT_BATCH_ROWS = 50
WAIT_TIMEOUT = "50s"          # the API's maximum synchronous wait
POLL_SECONDS = 1.0
MAX_WAIT_SECONDS = 600.0


class StatementFailed(VannusError):
    """The warehouse refused or failed a statement."""


@dataclass
class StatementResult:
    columns: list[tuple[str, str]] = field(default_factory=list)  # (name, Databricks type name)
    rows: list[list[str | None]] = field(default_factory=list)


class StatementRunner(Protocol):
    def __call__(self, statement: str, parameters: list[dict[str, Any]]) -> StatementResult: ...


# -- parameters ---------------------------------------------------------------------
def to_parameter(name: str, value: Any) -> dict[str, Any]:
    """One named parameter for the API: a string ``value`` (absent for NULL)
    and a SQL ``type`` the warehouse casts it to."""
    if value is None:
        return {"name": name, "value": None, "type": "STRING"}
    if isinstance(value, bool):
        return {"name": name, "value": "true" if value else "false", "type": "BOOLEAN"}
    if isinstance(value, int):
        return {"name": name, "value": str(value), "type": "BIGINT"}
    if isinstance(value, float):
        return {"name": name, "value": repr(value), "type": "DOUBLE"}
    if isinstance(value, Decimal):
        return {"name": name, "value": str(value), "type": "DECIMAL(38,9)"}
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        # Naive values are UTC throughout Vannus (vannus._util.utc_now).
        return {"name": name, "value": value.isoformat(sep=" ", timespec="microseconds"), "type": "TIMESTAMP"}
    if isinstance(value, date):
        return {"name": name, "value": value.isoformat(), "type": "DATE"}
    if isinstance(value, str):
        return {"name": name, "value": value, "type": "STRING"}
    raise StatementFailed(f"parameter {name}: unsupported type {type(value).__name__}")


# -- results ------------------------------------------------------------------------
def _parse_timestamp(text: str) -> datetime:
    t = text.strip().replace(" ", "T", 1)
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    ts = datetime.fromisoformat(t)
    if ts.tzinfo is not None:
        ts = ts.astimezone(timezone.utc).replace(tzinfo=None)
    return ts


def from_wire(type_name: str, text: str | None) -> Any:
    """A ``JSON_ARRAY`` value back to the Python value DuckDB would return."""
    if text is None:
        return None
    t = (type_name or "STRING").upper()
    if t in ("BYTE", "SHORT", "INT", "LONG", "TINYINT", "SMALLINT", "INTEGER", "BIGINT"):
        return int(text)
    if t in ("FLOAT", "DOUBLE"):
        return float(text)
    if t == "DECIMAL":
        return Decimal(text)
    if t == "BOOLEAN":
        return text.strip().lower() == "true"
    if t in ("TIMESTAMP", "TIMESTAMP_NTZ"):
        return _parse_timestamp(text)
    if t == "DATE":
        return date.fromisoformat(text.strip()[:10])
    return text


def result_rows(result: StatementResult) -> list[dict]:
    names = [c[0] for c in result.columns]
    types = [c[1] for c in result.columns]
    return [{n: from_wire(t, v) for n, t, v in zip(names, types, row)} for row in result.rows]


# -- the real runner ----------------------------------------------------------------
class SdkStatementRunner:
    """Runs statements on one warehouse with ``databricks-sdk``.

    Authentication is the SDK's: a CLI profile (``databricks_profile`` or
    ``DATABRICKS_CONFIG_PROFILE``) on a laptop, the App's own service
    principal inside a Databricks App. No host or token is read here."""

    def __init__(self, warehouse_id: str, profile: str | None = None, client: Any = None):
        if not warehouse_id:
            raise ConfigError("the databricks backend needs a warehouse id (warehouse_id or VANNUS_WAREHOUSE_ID)")
        self.warehouse_id = warehouse_id
        if client is None:  # pragma: no cover - needs a workspace
            from databricks.sdk import WorkspaceClient

            client = WorkspaceClient(profile=profile) if profile else WorkspaceClient()
        self._client = client

    def __call__(self, statement: str, parameters: list[dict[str, Any]]) -> StatementResult:
        from databricks.sdk.service.sql import (Disposition, ExecuteStatementRequestOnWaitTimeout, Format,
                                                StatementParameterListItem, StatementState)

        api = self._client.statement_execution
        resp = api.execute_statement(
            statement=statement, warehouse_id=self.warehouse_id,
            parameters=[StatementParameterListItem(name=p["name"], value=p["value"], type=p["type"])
                        for p in parameters] or None,
            disposition=Disposition.INLINE, format=Format.JSON_ARRAY,
            wait_timeout=WAIT_TIMEOUT, on_wait_timeout=ExecuteStatementRequestOnWaitTimeout.CONTINUE,
        )
        deadline = time.monotonic() + MAX_WAIT_SECONDS
        while resp.status and resp.status.state in (StatementState.PENDING, StatementState.RUNNING):
            if time.monotonic() > deadline:
                api.cancel_execution(resp.statement_id)
                raise StatementFailed(f"statement still running after {MAX_WAIT_SECONDS:.0f} s; cancelled")
            time.sleep(POLL_SECONDS)
            resp = api.get_statement(resp.statement_id)
        state = resp.status.state if resp.status else None
        if state != StatementState.SUCCEEDED:
            err = resp.status.error if resp.status else None
            msg = getattr(err, "message", None) or str(state)
            raise StatementFailed(f"statement {getattr(state, 'value', state)}: {msg}")

        columns: list[tuple[str, str]] = []
        manifest = resp.manifest
        if manifest and manifest.schema and manifest.schema.columns:
            columns = [(c.name, c.type_name.value if c.type_name else (c.type_text or "STRING"))
                       for c in manifest.schema.columns]
        rows: list[list[str | None]] = []
        chunk = resp.result
        while chunk is not None:
            rows.extend(chunk.data_array or [])
            if chunk.next_chunk_index is None:
                break
            chunk = api.get_statement_result_chunk_n(resp.statement_id, chunk.next_chunk_index)
        if manifest and manifest.truncated:
            raise StatementFailed("result truncated by the API (INLINE results stop at 25 MiB)")
        return StatementResult(columns, rows)


# -- the store ----------------------------------------------------------------------
class DatabricksStore:
    """The ``Store`` interface on a Databricks SQL warehouse."""

    backend = "databricks"

    def __init__(self, cfg: Config, runner: StatementRunner):
        self.cfg = cfg
        self._run = runner
        self._lock = threading.RLock()
        self.closed = False
        self._depth = 0

    # -- read/write path ----------------------------------------------------------------
    def _statement(self, sql: str, params: Any) -> tuple[str, list[dict[str, Any]]]:
        text = to_databricks(render_sql(sql, self.cfg))
        text, named = bind_parameters(text, params)
        text, named = inline_nulls(text, named)
        return text, [to_parameter(k, v) for k, v in named.items()]

    def query(self, sql: str, params: Any = None) -> list[dict]:
        if self.closed:
            raise StatementFailed("store is closed")
        statement, parameters = self._statement(sql, params)
        with self._lock:
            return result_rows(self._run(statement, parameters))

    def execute(self, sql: str, params: Any = None) -> None:
        self.query(sql, params)

    def executemany(self, sql: str, rows: list) -> None:
        """Positional ``INSERT … VALUES (?, …)`` for many rows: sent as
        multi-row inserts of ``INSERT_BATCH_ROWS`` rows each; any other
        statement runs once per row."""
        if not rows:
            return
        head, sep, tail = sql.rpartition("VALUES")
        tail = tail.strip()
        if sep and head.lstrip().upper().startswith("INSERT") and tail.startswith("(") and tail.endswith(")"):
            for i in range(0, len(rows), INSERT_BATCH_ROWS):
                batch = rows[i:i + INSERT_BATCH_ROWS]
                values = ", ".join([tail] * len(batch))
                self.execute(f"{head}VALUES {values}", [v for row in batch for v in row])
            return
        for row in rows:
            self.execute(sql, row)

    def scalar(self, sql: str, params: Any = None) -> Any:
        rows = self.query(sql, params)
        if not rows:
            return None
        return next(iter(rows[0].values()))

    def executor(self) -> Callable[[str], list[dict]]:
        """Run one statement (placeholders rendered here) and return its rows."""
        return lambda sql: self.query(sql)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Groups statements for the reader; **not atomic** on Databricks (no
        session in the Statement Execution API). See the module docstring."""
        with self._lock:
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1

    def prepare(self) -> None:
        """Create the two catalogs if they are missing (``vannus init``)."""
        for name in dict.fromkeys((self.cfg.catalog, self.cfg.estate_catalog)):
            self.execute(f"CREATE CATALOG IF NOT EXISTS {name}")

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> "DatabricksStore":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


# Runner factory, replaceable in tests: cfg -> runner.
_RUNNER_FACTORY: Callable[[Config], StatementRunner] | None = None


def set_runner_factory(factory: Callable[[Config], StatementRunner] | None) -> None:
    """Make every Databricks store use ``factory(cfg)`` as its runner (tests,
    offline demos). ``None`` restores the SDK runner."""
    global _RUNNER_FACTORY
    _RUNNER_FACTORY = factory


def make_runner(cfg: Config) -> StatementRunner:
    if _RUNNER_FACTORY is not None:
        return _RUNNER_FACTORY(cfg)
    profile = cfg.databricks_profile or os.environ.get("DATABRICKS_CONFIG_PROFILE") or None
    return SdkStatementRunner(cfg.warehouse_id, profile=profile)


def open_databricks_store(cfg: Config) -> DatabricksStore:
    return DatabricksStore(cfg, make_runner(cfg))


__all__ = ["DatabricksStore", "SdkStatementRunner", "StatementResult", "StatementRunner", "StatementFailed",
           "from_wire", "to_parameter", "result_rows", "open_databricks_store", "set_runner_factory",
           "make_runner", "INSERT_BATCH_ROWS"]
