"""Fakes for the Databricks backend's offline tests (imported by name, so the
module name is unique across the repository's test folders).

* ``RecordingRunner`` records every statement and its parameters and returns
  canned rows.
* ``DuckWarehouse`` stands in for a SQL warehouse: it takes the statement the
  Databricks store sends (Databricks SQL, named parameters with types), checks
  it, runs it on DuckDB, and answers in the Statement Execution API's wire
  shape (Databricks type names, every non-null value a string). It lets the
  whole Databricks code path run offline. What it cannot show is that the
  warehouse accepts the SQL; ``validate_databricks_sql`` and the sqlglot parse
  are the offline stand-in for that.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.errors import ErrorLevel, ParseError

from vannus.backend.databricks import StatementResult
from vannus.backend.dialect import check_portable, code_only, segments


@dataclass
class Sent:
    statement: str
    parameters: list[dict[str, Any]]


@dataclass
class RecordingRunner:
    """Records statements; ``replies`` maps a regex on the statement to a
    ``StatementResult`` (first match wins), else an empty result."""

    replies: list[tuple[str, StatementResult]] = field(default_factory=list)
    sent: list[Sent] = field(default_factory=list)

    def __call__(self, statement: str, parameters: list[dict[str, Any]]) -> StatementResult:
        self.sent.append(Sent(statement, [dict(p) for p in parameters]))
        for pattern, result in self.replies:
            if re.search(pattern, statement, re.I | re.S):
                return result
        return StatementResult()


def validate_databricks_sql(statement: str) -> None:
    """The offline validity check for one statement on the Databricks path:
    no DuckDB-only construct, no '?' marker, and sqlglot (dialect
    ``databricks``) parses it as exactly one statement."""
    check_portable(statement)
    assert "?" not in code_only(statement), f"positional marker left in: {statement}"
    if _CREATE_CATALOG.match(statement):
        return  # sqlglot has no CREATE CATALOG; the regex is the whole grammar Vannus uses
    try:
        parsed = sqlglot.parse(statement, read="databricks", error_level=ErrorLevel.RAISE)
    except ParseError as exc:  # pragma: no cover - the failure message is the point
        raise AssertionError(f"sqlglot (databricks) cannot parse: {statement}\n{exc}") from exc
    parsed = [p for p in parsed if p is not None]
    assert len(parsed) == 1, f"expected one statement, got {len(parsed)}: {statement}"
    assert not isinstance(parsed[0], exp.Command), f"sqlglot only accepted this as an opaque command: {statement}"


_DUCK_TO_DBX = {
    "VARCHAR": "STRING", "INTEGER": "INT", "BIGINT": "LONG", "HUGEINT": "LONG", "SMALLINT": "SHORT",
    "TINYINT": "BYTE", "DOUBLE": "DOUBLE", "FLOAT": "FLOAT", "BOOLEAN": "BOOLEAN", "TIMESTAMP": "TIMESTAMP",
    "DATE": "DATE", "UBIGINT": "LONG", "UINTEGER": "LONG",
}


def _dbx_type(duck_type: Any) -> str:
    t = str(duck_type).upper()
    if t.startswith("DECIMAL"):
        return "DECIMAL"
    return _DUCK_TO_DBX.get(t, "STRING")


def _to_wire(v: Any) -> str | None:
    """A Python value as the API's JSON_ARRAY carries it (a string)."""
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, datetime):
        return v.isoformat(timespec="milliseconds") + "Z"   # assumed wire form; see docs/DATABRICKS.md
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        return repr(v)
    return str(v)


def _from_param(p: dict[str, Any]) -> Any:
    t, v = p["type"].upper(), p["value"]
    if v is None:
        return None
    if t in ("BIGINT", "INT", "SMALLINT", "TINYINT"):
        return int(v)
    if t == "DOUBLE":
        return float(v)
    if t.startswith("DECIMAL"):
        return Decimal(v)
    if t == "BOOLEAN":
        return v == "true"
    if t == "TIMESTAMP":
        return datetime.fromisoformat(v)
    if t == "DATE":
        return date.fromisoformat(v)
    return v


_CREATE_CATALOG = re.compile(r"^\s*CREATE\s+CATALOG\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*$", re.I)
_TBLPROPS = re.compile(r"\s+TBLPROPERTIES\s*\(\s*'delta\.columnMapping\.mode'\s*=\s*'name'\s*\)", re.I)
_NAMED = re.compile(r"(?<![:\w]):([A-Za-z_][A-Za-z0-9_]*)")


class DuckWarehouse:
    """A SQL warehouse on DuckDB: one ``.duckdb`` file per created catalog."""

    def __init__(self, root: Path, validate: Callable[[str], None] = validate_databricks_sql):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(":memory:")
        self.catalogs: set[str] = set()
        self.sent: list[Sent] = []
        self.validate = validate

    def __call__(self, statement: str, parameters: list[dict[str, Any]]) -> StatementResult:
        self.sent.append(Sent(statement, [dict(p) for p in parameters]))
        self.validate(statement)
        m = _CREATE_CATALOG.match(statement)
        if m:
            name = m.group(1).lower()
            if name not in self.catalogs:
                path = str(self.root / f"{name}.duckdb").replace("'", "''")
                self.con.execute(f"ATTACH '{path}' AS {name}")
                self.catalogs.add(name)
            return StatementResult()
        sql = statement.replace("system.information_schema.", "information_schema.")
        sql = _TBLPROPS.sub("", sql)
        names = {p["name"] for p in parameters}
        sql = "".join(
            _NAMED.sub(lambda mm: "$" + mm.group(1) if mm.group(1) in names else mm.group(0), seg.text)
            if seg.code else seg.text
            for seg in segments(sql)
        )
        values = {p["name"]: _from_param(p) for p in parameters}
        cur = self.con.execute(sql, values or None)
        if cur.description is None:
            return StatementResult()
        columns = [(d[0], _dbx_type(d[1])) for d in cur.description]
        rows = [[_to_wire(v) for v in row] for row in cur.fetchall()]
        return StatementResult(columns, rows)

    def close(self) -> None:
        self.con.close()
