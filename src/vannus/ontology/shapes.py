"""Claim shapes: one validator per predicate of the closed vocabulary
(DESIGN §7.7, §7.11 item 10, decision #26).

``shape_error(claim, table_live)`` returns ``None`` for a well-formed claim, or
a one-line hint that says what to change. ``submit_note`` calls it when a note
arrives (a malformed claim is rejected with ``invalid_shape`` and the hint) and
the gate calls it for every fact of a bundle (``invalid_type``). One function,
so the two cannot drift apart.

The rules come from §7.7's table and from the gate's earlier type rules:

=====================  ==========================================  ===========================  ==================
predicate              about                                       value                        qualifiers
=====================  ==========================================  ===========================  ==================
``unit``               one or more column ids                      any unit name                ``metric`` only
``superseded_by``      exactly one table id (the old table)        another table's id, live     ``metric`` only
``unique_key``         exactly one table id, optionally with       a column name                ``metric`` only
                       column ids of that same table
``join_role``          exactly one ``JOINS_WITH`` edge id          ``filter_only``              ``metric`` only
``soft_delete_column`` exactly one table id                        a column name                ``metric`` only
=====================  ==========================================  ===========================  ==================

``qualifiers`` may only hold ``metric``, and its value must be a metric id
(the bundle schema of §7.5). ``unit`` keeps free values (``cents``,
``currency``, ``pack_12``, …), as §7.9's fixtures use them.

Two rules go beyond the gate's earlier checks, both read from §7.7 and the
planner: the value of ``unique_key`` and ``soft_delete_column`` is a bare
column name (the planner compares it with the table's column names, so an id
there can never apply), and a ``metric`` qualifier must be a metric id on
every predicate, not only on ``join_role``.

``table_live(table_id)`` answers whether a table id may be used as the value
of ``superseded_by``. The gate passes "live in the ontology"; ``submit_note``
passes "live and visible to the caller", so a denied table and an absent one
get the same hint (§6.2). With ``None`` that check is skipped.
"""

from __future__ import annotations

import re
from typing import Callable, Mapping

from vannus.ontology.graph import PREDICATES, kind_of, parse_edge_id, table_of

TABLE_ID = "table:<catalog>.<schema>.<table>"
COLUMN_ID = "column:<catalog>.<schema>.<table>.<column>"
EDGE_ID = "edge:<from table id>|JOINS_WITH|<to table id>"
QUALIFIER_KEYS = ("metric",)
_COLUMN_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# What the skill's table says, per predicate (kept here so a test can compare).
SHAPES: dict[str, dict[str, str]] = {
    "unit": {"about": "one or more column ids", "value": "the unit the column's values are stored in"},
    "superseded_by": {"about": "exactly one table id, the table no longer to use",
                      "value": "the id of the table to use instead"},
    "unique_key": {"about": "exactly one table id, optionally with column ids of that table",
                   "value": "the name of the column that identifies one row"},
    "join_role": {"about": "exactly one JOINS_WITH edge id, as get_asset returns it",
                  "value": "filter_only"},
    "soft_delete_column": {"about": "exactly one table id",
                           "value": "the name of the column whose set value marks a row as removed"},
}


def _column_name_ok(value: str) -> bool:
    return bool(_COLUMN_NAME.match(value))


def _qualifier_error(predicate: str, qualifiers) -> str | None:
    if qualifiers is None:
        return None
    if not isinstance(qualifiers, Mapping):
        return f"{predicate}: qualifiers must be an object"
    unknown = sorted(set(qualifiers) - set(QUALIFIER_KEYS))
    if unknown:
        return f"{predicate}: qualifiers may only hold 'metric', not {unknown}"
    metric = qualifiers.get("metric")
    if metric is not None and (not isinstance(metric, str) or kind_of(metric) != "Metric"):
        return f"{predicate}: qualifiers.metric must be a metric id such as metric:<name>"
    return None


def shape_error(claim: Mapping, table_live: Callable[[str], bool] | None = None) -> str | None:
    """``None`` if the claim's shape fits its predicate, else a one-line hint."""
    p = claim.get("predicate")
    about = list(claim.get("about") or [])
    value = claim.get("value")
    if p not in PREDICATES:
        return f"predicate must be one of {list(PREDICATES)}"
    if not about or not all(isinstance(a, str) and a for a in about):
        return f"{p}: about must hold at least one id"
    if not isinstance(value, str) or not value:
        return f"{p}: value must be a non-empty string"
    kinds = [kind_of(a) for a in about]

    if p == "unit":
        if not all(k == "Column" for k in kinds):
            return f"unit: about must hold only column ids ({COLUMN_ID})"
    elif p == "superseded_by":
        if kinds != ["Table"]:
            return f"superseded_by: about must hold exactly one table id, the table no longer to use ({TABLE_ID})"
        if kind_of(value) != "Table":
            return f"superseded_by: value must be the id of the table to use instead ({TABLE_ID})"
        if value == about[0]:
            return "superseded_by: value must be a different table from the one in about"
        if table_live is not None and not table_live(value):
            return "superseded_by: value must be the id of a table Vannus knows (check it with get_asset)"
    elif p == "unique_key":
        tables = [a for a, k in zip(about, kinds) if k == "Table"]
        others = [a for a, k in zip(about, kinds) if k not in ("Table", "Column")]
        if len(tables) != 1 or others:
            return (f"unique_key: about must hold exactly one table id ({TABLE_ID}), optionally with "
                    "column ids of that table; put the key column's name in value")
        if any(table_of(a) != tables[0] for a, k in zip(about, kinds) if k == "Column"):
            return "unique_key: every column id in about must belong to the table in about"
        if not _column_name_ok(value):
            return "unique_key: value must be a bare column name (for example key_col), not an id"
    elif p == "join_role":
        parsed = parse_edge_id(about[0]) if len(about) == 1 else None
        if len(about) != 1 or kinds[0] != "Edge" or not parsed or parsed[1] != "JOINS_WITH":
            return f"join_role: about must hold exactly one JOINS_WITH edge id ({EDGE_ID}), as get_asset returns it"
        if value != "filter_only":
            return ("join_role: value must be filter_only, the only role in this version: the other table only "
                    "filters the edge's source rows and is not joined in; if you mean something else, say it as "
                    "a gap")
    elif p == "soft_delete_column":
        if kinds != ["Table"]:
            return (f"soft_delete_column: about must hold exactly one table id ({TABLE_ID}); "
                    "put the column's name in value")
        if not _column_name_ok(value):
            return "soft_delete_column: value must be a bare column name (for example removed_at), not an id"
    return _qualifier_error(p, claim.get("qualifiers"))


__all__ = ["shape_error", "SHAPES", "QUALIFIER_KEYS"]
