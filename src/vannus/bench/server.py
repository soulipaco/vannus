"""The bench server (phase 1b): the tools a real agent needs to *do* a task.

**Emulated.** Under DESIGN §6.2 the context server never runs SQL. At work an
agent queries the estate through the platform's own SQL tools; this server
stands in for them on the synthetic estate. It is a second, separate MCP
server (``vannus bench-serve``, its own port) with two tools:

- ``run_sql``: one read-only ``SELECT`` on the estate, with capped rows.
- ``submit_answer``: ``task_id`` and a number, recorded for scoring.

How it refuses writes, other catalogs and files:

1. At start it copies the estate tables the caller's roles may see
   (``estate/grants.yml``) into a private in-memory database named like the
   estate (``estate`` by default), then detaches the estate file. No file is
   attached while agents run, and denied tables are absent, not hidden.
2. External access is switched off and the configuration locked
   (``enable_external_access = false``, ``lock_configuration = true``), so no
   statement can read or write a file, attach a database or load an extension.
3. Each call must be exactly one statement of type ``SELECT`` (DuckDB's own
   parser decides), and it is interrupted after a time limit.

The copy is taken when a principal's first query arrives; estate changes made
later are not seen until the server restarts. Answers are appended to
``data_dir/bench/answers.jsonl``, never to the Vannus store, so the bench needs
no lock on it.
"""

from __future__ import annotations

import json
import math
import threading
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

import duckdb
from mcp.server.mcpserver import Context, MCPServer

from vannus._util import utc_now
from vannus.bench import load_tasks
from vannus.config import Config
from vannus.server.auth import LocalAuth, Principal
from vannus.store import _OPEN, _sql_path

DEFAULT_PORT = 8766
DEFAULT_MAX_ROWS = 200
DEFAULT_TIMEOUT_SECONDS = 10.0
MAX_SQL_CHARS = 20_000

RUN_SQL_DESCRIPTION = (
    "Run one read-only SELECT on the data estate and get the rows back (capped). "
    "Tables are named <schema>.<table> in the estate catalog, e.g. {estate}.sales.orders. "
    "Emulated: stands in for the platform's SQL tools."
)
SUBMIT_ANSWER_DESCRIPTION = (
    "Record your final numeric answer to a task. Call it once, when you are done. "
    "Emulated: the benchmark uses it to score the task; it gives no feedback."
)


@dataclass(frozen=True)
class SqlRefusal:
    reason: str


def check_select(sql: Any) -> SqlRefusal | None:
    """``None`` if ``sql`` is exactly one ``SELECT`` statement, else the reason."""
    if not isinstance(sql, str) or not sql.strip():
        return SqlRefusal("empty")
    if len(sql) > MAX_SQL_CHARS:
        return SqlRefusal("too_long")
    try:
        statements = duckdb.extract_statements(sql)
    except duckdb.Error as exc:
        return SqlRefusal(f"parse_error: {exc}")
    if len(statements) != 1:
        return SqlRefusal("one_statement_only")
    if statements[0].type != duckdb.StatementType.SELECT:
        return SqlRefusal("select_only")
    return None


def _json_value(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else str(v)
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return str(v)


class BenchDB:
    """A private, read-only-by-construction copy of the granted estate tables."""

    def __init__(self, cfg: Config, schemas: set[str], max_rows: int, timeout_seconds: float):
        self.cfg = cfg
        self.schemas = set(schemas)
        self.max_rows = max_rows
        self.timeout_seconds = timeout_seconds
        self._lock = threading.Lock()
        self._con = duckdb.connect(":memory:")
        e = cfg.estate_catalog
        self._con.execute(f"ATTACH ':memory:' AS {e}")
        self._copy(_estate_reader(cfg))
        self._con.execute(f"USE {e}")
        self._con.execute("SET enable_external_access = false")
        self._con.execute("SET lock_configuration = true")

    def _copy(self, read: Callable[[str], list[dict]]) -> None:
        e = self.cfg.estate_catalog
        cols = read(
            "SELECT table_schema, table_name, column_name, data_type FROM information_schema.columns "
            f"WHERE table_catalog = '{e}' ORDER BY table_schema, table_name, ordinal_position"
        )
        tables: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for c in cols:
            if c["table_schema"] in self.schemas:
                tables.setdefault((c["table_schema"], c["table_name"]), []).append(
                    (c["column_name"], c["data_type"]))
        for schema in sorted({s for s, _ in tables}):
            self._con.execute(f'CREATE SCHEMA {e}."{schema}"')
        for (schema, table), columns in sorted(tables.items()):
            col_sql = ", ".join(f'"{name}" {dtype}' for name, dtype in columns)
            self._con.execute(f'CREATE TABLE {e}."{schema}"."{table}" ({col_sql})')
            names = ", ".join(f'"{name}"' for name, _ in columns)
            rows = read(f'SELECT {names} FROM {{estate}}."{schema}"."{table}"')
            if rows:
                marks = ", ".join("?" for _ in columns)
                self._con.executemany(f'INSERT INTO {e}."{schema}"."{table}" VALUES ({marks})',
                                      [[r[name] for name, _ in columns] for r in rows])

    def run(self, sql: str) -> dict:
        refusal = check_select(sql)
        if refusal is not None:
            return {"status": "refused", "reason": refusal.reason}
        with self._lock:
            timer = threading.Timer(self.timeout_seconds, self._con.interrupt)
            timer.start()
            try:
                cur = self._con.execute(sql)
                columns = [d[0] for d in cur.description or []]
                rows = cur.fetchmany(self.max_rows + 1)
            except duckdb.InterruptException:
                return {"status": "error", "error": f"query stopped after {self.timeout_seconds:g} s"}
            except duckdb.Error as exc:
                return {"status": "error", "error": str(exc).splitlines()[0][:500]}
            finally:
                timer.cancel()
        truncated = len(rows) > self.max_rows
        rows = rows[: self.max_rows]
        return {"status": "ok", "columns": columns, "rows": [[_json_value(v) for v in r] for r in rows],
                "row_count": len(rows), "truncated": truncated}

    def close(self) -> None:
        with self._lock:
            self._con.close()


def _estate_reader(cfg: Config):
    """Read the estate through this process's open store if there is one
    (DuckDB will not open the same file twice in a process), else through a
    short-lived read-only attachment that is closed before agents run."""
    store = _OPEN.get(str(cfg.data_path))
    if store is not None and not store.closed:
        return lambda sql: store.query(sql)
    if not cfg.estate_db_path.is_file():
        raise FileNotFoundError(f"no estate at {cfg.estate_db_path}; run `vannus estate build` first")

    def read(sql: str) -> list[dict]:
        con = duckdb.connect(":memory:")
        try:
            con.execute(f"ATTACH '{_sql_path(cfg.estate_db_path)}' AS {cfg.estate_catalog} (READ_ONLY)")
            cur = con.execute(sql.replace("{estate}", cfg.estate_catalog))
            names = [d[0] for d in cur.description or []]
            return [dict(zip(names, r)) for r in cur.fetchall()]
        finally:
            con.close()

    return read


class BenchServer:
    """Transport-free bench tools; ``call(tool, args, token)`` like ``ContextServer``."""

    TOOLS = ("run_sql", "submit_answer")

    def __init__(self, cfg: Config, auth: LocalAuth | None = None, max_rows: int = DEFAULT_MAX_ROWS,
                 timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS, answers_path: Path | None = None,
                 clock: Callable[[], datetime] | None = None):
        self.cfg = cfg
        self.auth = auth or LocalAuth(cfg)
        self.max_rows = max_rows
        self.timeout_seconds = timeout_seconds
        self.answers_path = Path(answers_path) if answers_path else cfg.data_path / "bench" / "answers.jsonl"
        self._clock = clock
        self._dbs: dict[frozenset[str], BenchDB] = {}
        self._lock = threading.Lock()
        self._task_ids = {t.task_id for t in load_tasks(cfg=cfg)}

    def _db(self, principal: Principal) -> BenchDB:
        key = frozenset(self.auth.schemas(principal))
        with self._lock:
            if key not in self._dbs:
                self._dbs[key] = BenchDB(self.cfg, set(key), self.max_rows, self.timeout_seconds)
            return self._dbs[key]

    def call(self, tool: str, args: dict | None, token: str | None) -> dict:
        principal = self.auth.resolve(token)
        if principal is None:
            return {"status": "unauthorized"}
        args = dict(args or {})
        if tool == "run_sql":
            if set(args) - {"sql"}:
                return {"status": "invalid", "error": "run_sql takes only `sql`"}
            return self._db(principal).run(args.get("sql"))
        if tool == "submit_answer":
            return self._submit_answer(args)
        return {"status": "invalid", "error": f"unknown tool: {tool}"}

    def _submit_answer(self, args: dict) -> dict:
        if set(args) - {"task_id", "value", "work_ref"}:
            return {"status": "invalid", "error": "submit_answer takes task_id, value and an optional work_ref"}
        task_id, value, work_ref = args.get("task_id"), args.get("value"), args.get("work_ref")
        if task_id not in self._task_ids:
            return {"status": "invalid", "error": "unknown task_id"}
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return {"status": "invalid", "error": "value must be a finite number"}
        if work_ref is not None and (not isinstance(work_ref, str) or not 0 < len(work_ref) <= 200):
            return {"status": "invalid", "error": "work_ref must be a short string"}
        record = {"answer_id": uuid.uuid4().hex[:16], "task_id": task_id, "value": float(value),
                  "work_ref": work_ref, "received_at": utc_now(self._clock() if self._clock else None).isoformat()}
        with self._lock:
            self.answers_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.answers_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, sort_keys=True) + "\n")
        return {"status": "recorded", "answer_id": record["answer_id"]}

    def close(self) -> None:
        with self._lock:
            for db in self._dbs.values():
                db.close()
            self._dbs.clear()


def read_answers(path: Path) -> list[dict]:
    if not Path(path).is_file():
        return []
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def build_bench_app(bench: BenchServer):
    """An ``MCPServer`` named ``vannus-bench`` exposing ``run_sql`` and ``submit_answer``."""
    from vannus.server.mcp_app import _token

    app = MCPServer(name="vannus-bench", instructions="Emulated SQL access to the synthetic data estate, "
                                                       "and the place to record a task's final answer.")

    @app.tool(name="run_sql", description=RUN_SQL_DESCRIPTION.replace("{estate}", bench.cfg.estate_catalog))
    def run_sql(sql: str, ctx: Context) -> dict:
        return bench.call("run_sql", {"sql": sql}, _token(ctx))

    @app.tool(name="submit_answer", description=SUBMIT_ANSWER_DESCRIPTION)
    def submit_answer(task_id: str, value: float, ctx: Context, work_ref: str | None = None) -> dict:
        args: dict[str, Any] = {"task_id": task_id, "value": value}
        if work_ref is not None:
            args["work_ref"] = work_ref
        return bench.call("submit_answer", args, _token(ctx))

    return app


def bench_serve(cfg: Config, port: int = DEFAULT_PORT, max_rows: int = DEFAULT_MAX_ROWS,
                timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
                answers_path: Path | None = None) -> None:  # pragma: no cover - runs until stopped
    from vannus.server.mcp_app import HOST

    bench = BenchServer(cfg, max_rows=max_rows, timeout_seconds=timeout_seconds, answers_path=answers_path)
    app = build_bench_app(bench)
    print(f"vannus bench server (emulated) on http://{HOST}:{port}/mcp", flush=True)
    app.run(transport="streamable-http", host=HOST, port=port)


__all__ = ["BenchServer", "BenchDB", "build_bench_app", "bench_serve", "check_select", "read_answers",
           "DEFAULT_PORT"]
