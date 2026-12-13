"""DuckDB → Databricks SQL, for the statements Vannus itself issues.

Vannus writes its SQL once, in the subset both engines accept, with
``{catalog}`` and ``{estate}`` placeholders and ``?`` or ``:name`` parameters.
``to_databricks`` makes the few changes the Databricks path needs; every
change is listed in ``docs/DATABRICKS.md`` (the dialect table). Constructs
that only DuckDB accepts, and which Vannus does not use today, are refused
by ``check_portable`` instead of being translated, so a new one cannot slip
onto the Databricks path unnoticed.

The tokenizer only knows what Vannus's own SQL contains: single-quoted
strings with ``''`` escapes, double-quoted identifiers and ``--`` comments.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterator

from vannus.errors import ValidationError


class DialectError(ValidationError):
    """A statement uses a construct the Databricks path does not support."""


# Constructs DuckDB accepts and Databricks SQL does not (or means differently).
# Checked on the code outside string literals and comments.
DUCKDB_ONLY: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("INSERT OR REPLACE / INSERT OR IGNORE (use MERGE INTO)", re.compile(r"\bINSERT\s+OR\s+(REPLACE|IGNORE)\b", re.I)),
    ("ON CONFLICT upsert (use MERGE INTO)", re.compile(r"\bON\s+CONFLICT\b", re.I)),
    ("'::' cast (use CAST(x AS t))", re.compile(r"::")),
    ("$name or $1 parameter (use :name)", re.compile(r"\$[A-Za-z0-9_]")),
    ("SELECT * EXCLUDE (Databricks: SELECT * EXCEPT)", re.compile(r"\*\s*EXCLUDE\b", re.I)),
    ("ATTACH / DETACH (a DuckDB file, not a catalog)", re.compile(r"^\s*(ATTACH|DETACH)\b", re.I)),
    ("PRAGMA", re.compile(r"^\s*PRAGMA\b", re.I)),
    ("explicit transaction (the Statement Execution API has no session)",
     re.compile(r"^\s*(BEGIN(\s+TRANSACTION)?|COMMIT|ROLLBACK)\s*$", re.I)),
    ("DuckDB-only type (HUGEINT, UBIGINT, UINTEGER, JSON, UUID, BLOB, LIST)",
     re.compile(r"\b(HUGEINT|UHUGEINT|UBIGINT|UINTEGER|USMALLINT|UTINYINT|JSON|UUID|BLOB|LIST)\b(?!\s*\()", re.I)),
    ("VARCHAR without a length (use STRING)", re.compile(r"\bVARCHAR\b(?!\s*\()", re.I)),
    ("DuckDB JSON function (Databricks: get_json_object, from_json or the ':' path)",
     re.compile(r"\bjson_(extract|extract_string|value|array_length|keys|transform|structure|object|group_array)\s*\(", re.I)),
    ("DuckDB list function (Databricks: array functions)",
     re.compile(r"\b(list_(value|extract|contains|aggregate|transform|filter|concat|sort)|array_length|unnest)\s*\(", re.I)),
    ("strftime / strptime / epoch_ms (Databricks: date_format, to_timestamp, unix_millis)",
     re.compile(r"\b(strftime|strptime|epoch_ms|epoch)\s*\(", re.I)),
    ("string_split / regexp_matches (Databricks: split, regexp_like)",
     re.compile(r"\b(string_split|str_split|regexp_matches|regexp_full_match)\s*\(", re.I)),
    ("to_months / to_days interval builders (Databricks: make_interval or add_months)",
     re.compile(r"\bto_(months|days|years|hours|minutes|seconds)\s*\(", re.I)),
    ("read_csv / read_parquet / read_json table functions", re.compile(r"\bread_(csv|csv_auto|parquet|json|json_auto)\s*\(", re.I)),
)

_TBLPROPS = "TBLPROPERTIES ('delta.columnMapping.mode' = 'name')"
_CTAS = re.compile(r"^(\s*CREATE\s+(?:OR\s+REPLACE\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[A-Za-z0-9_.`\"]+)\s+AS\b",
                   re.I | re.S)
_CREATE_TABLE_COLS = re.compile(r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?TABLE\s", re.I)
_INFO_SCHEMA = re.compile(r"(?<![.\w`])information_schema\.(?=\w)", re.I)
_NAMED = re.compile(r"(?<![:\w]):([A-Za-z_][A-Za-z0-9_]*)")


@dataclass(frozen=True)
class Segment:
    text: str
    code: bool  # False for string literals, quoted identifiers and comments


def segments(sql: str) -> Iterator[Segment]:
    """Split ``sql`` into code and non-code (literal, quoted identifier, comment)."""
    i, n, start = 0, len(sql), 0
    while i < n:
        c = sql[i]
        if c in ("'", '"', "`"):
            if i > start:
                yield Segment(sql[start:i], True)
            j = i + 1
            while j < n:
                if sql[j] == c:
                    if j + 1 < n and sql[j + 1] == c:  # doubled quote = escaped
                        j += 2
                        continue
                    break
                j += 1
            yield Segment(sql[i:j + 1], False)
            i = start = j + 1
        elif c == "-" and sql.startswith("--", i):
            if i > start:
                yield Segment(sql[start:i], True)
            j = sql.find("\n", i)
            j = n if j < 0 else j
            yield Segment(sql[i:j], False)
            i = start = j
        else:
            i += 1
    if start < n:
        yield Segment(sql[start:], True)


def code_only(sql: str) -> str:
    """``sql`` with literals, quoted identifiers and comments blanked out."""
    return "".join(s.text if s.code else " " * len(s.text) for s in segments(sql))


def check_portable(sql: str) -> None:
    """Raise ``DialectError`` if ``sql`` uses a DuckDB-only construct."""
    code = code_only(sql)
    found = [label for label, pattern in DUCKDB_ONLY if pattern.search(code)]
    if found:
        raise DialectError("not supported on the Databricks backend: " + "; ".join(found)
                           + f" -- in: {' '.join(sql.split())[:200]}")


def _rewrite_code(sql: str, fn) -> str:
    return "".join(fn(s.text) if s.code else s.text for s in segments(sql))


def bind_parameters(sql: str, params: Any) -> tuple[str, dict[str, Any]]:
    """Turn ``?`` markers into ``:p1``, ``:p2``… and return the named values.

    The Statement Execution API accepts named markers only. A dict keeps its
    names (``:name`` in the SQL); a list or tuple is positional."""
    if params is None:
        if "?" in code_only(sql):
            raise DialectError("statement has '?' markers but no parameters")
        return sql, {}
    if isinstance(params, dict):
        used = set(_NAMED.findall(code_only(sql)))
        missing = used - set(params)
        if missing:
            raise DialectError(f"no value for parameter(s) {sorted(missing)}")
        return sql, {k: v for k, v in params.items() if k in used}
    values = list(params)
    counter = iter(range(1, len(values) + 1))
    out: dict[str, Any] = {}

    def sub(code: str) -> str:
        parts = code.split("?")
        text = parts[0]
        for rest in parts[1:]:
            k = next(counter, None)
            if k is None:
                raise DialectError("more '?' markers than parameters")
            out[f"p{k}"] = values[k - 1]
            text += f":p{k}" + rest
        return text

    sql = _rewrite_code(sql, sub)
    if len(out) != len(values):
        raise DialectError(f"{len(values)} parameters for {len(out)} '?' markers")
    return sql, out


def inline_nulls(sql: str, named: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Write a ``None`` parameter as the literal ``NULL``.

    A parameter without a value reaches the warehouse as a typed NULL
    (``STRING`` unless a type is given), and ANSI store assignment refuses a
    STRING into a numeric or TIMESTAMP column. An untyped ``NULL`` literal is
    assignable to any column, as in DuckDB."""
    nulls = {k for k, v in named.items() if v is None}
    if not nulls:
        return sql, named
    sql = _rewrite_code(sql, lambda code: _NAMED.sub(lambda m: "NULL" if m.group(1) in nulls else m.group(0), code))
    return sql, {k: v for k, v in named.items() if v is not None}


def to_databricks(sql: str) -> str:
    """Rewrite one rendered statement for Databricks SQL. Raises
    ``DialectError`` for a DuckDB-only construct.

    Changes made (the dialect table in docs/DATABRICKS.md):
    1. ``information_schema.<view>`` → ``system.information_schema.<view>``.
       DuckDB has one information schema across attached databases; in Unity
       Catalog each catalog has its own, and the ``system`` catalog's spans
       all catalogs. The filters on ``table_catalog`` / ``catalog_name`` stay.
    2. ``CREATE TABLE … AS SELECT`` gains ``TBLPROPERTIES
       ('delta.columnMapping.mode' = 'name')``, so ``ALTER TABLE … RENAME
       COLUMN`` (the demo's schema change) works on Delta.
    """
    check_portable(sql)
    sql = _rewrite_code(sql, lambda code: _INFO_SCHEMA.sub("system.information_schema.", code))
    m = _CTAS.match(sql)
    if m and _CREATE_TABLE_COLS.match(sql) and "TBLPROPERTIES" not in code_only(sql).upper():
        sql = f"{m.group(1)} {_TBLPROPS} AS{sql[m.end():]}"
    return sql


__all__ = ["DialectError", "DUCKDB_ONLY", "bind_parameters", "check_portable", "code_only", "segments",
           "to_databricks"]
