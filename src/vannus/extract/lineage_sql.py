"""Lineage parsed from the estate's SQL (``lineage_source = "sql_parse"``).

For each ``CREATE TABLE {estate}.s.t AS …`` or ``INSERT INTO {estate}.s.t …``
statement, every ``{estate}.s2.t2`` it reads after ``FROM`` or ``JOIN``
becomes a ``DERIVES_FROM`` edge ``t → t2``. The scale-1 estate is built from
literal rows, so it has no derivations; the extractor still runs.
"""

from __future__ import annotations

import re

from vannus.config import Config
from vannus.extract.model import ObservedEdge
from vannus.ontology.graph import edge_id, table_id
from vannus.store import split_statements

_TARGET = re.compile(r"^\s*(?:CREATE\s+(?:OR\s+REPLACE\s+)?TABLE|INSERT\s+INTO)\s+\{estate\}\.(\w+\.\w+)", re.I)
_SOURCE = re.compile(r"\b(?:FROM|JOIN)\s+\{estate\}\.(\w+\.\w+)", re.I)


def parse_lineage(sql_text: str) -> list[tuple[str, str, int]]:
    """(target, source, statement index) pairs, as ``schema.table`` names."""
    out = []
    for i, stmt in enumerate(split_statements(sql_text)):
        m = _TARGET.match(stmt)
        if not m:
            continue
        target = m.group(1)
        for src in _SOURCE.findall(stmt):
            if src != target:
                out.append((target, src, i))
    return out


def extract_lineage(cfg: Config, sql_text: str | None, commit: str | None) -> list[ObservedEdge]:
    if not sql_text:
        return []
    edges = []
    seen = set()
    for target, src, i in parse_lineage(sql_text):
        a, b = table_id(cfg, target), table_id(cfg, src)
        eid = edge_id(a, "DERIVES_FROM", b)
        if eid in seen:
            continue
        seen.add(eid)
        edges.append(ObservedEdge(eid, a, "DERIVES_FROM", b, None, "sql_parse",
                                  f"estate_repo@{commit}:estate.sql#stmt{i}", "extract.lineage_sql"))
    return edges
