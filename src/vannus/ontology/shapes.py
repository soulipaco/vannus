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
``fiscal_year_start``  exactly one date column id                  ``MM-DD``                    none
``excluded_values``    exactly one column id                       JSON array of strings,       ``metric`` only
                                                                   sorted, no repeats
``value_alias``        exactly one column id                       the current value            ``alias`` required
``net_of``             exactly one metric id                       a column name on the         none
                                                                   metric's measure table
=====================  ==========================================  ===========================  ==================

The last four are phase 1c's (decision #30). ``excluded_values`` stores its
list as the canonical JSON text of a sorted array of distinct strings, for
example ``["X1","X2"]``, so the same list always gives the same fact id;
``normalise_claim`` writes that form from any JSON array of strings or
numbers, and ``submit_note`` and ``vannus gap answer`` call it before the
check.

On the five phase-1 predicates and on ``excluded_values``, ``qualifiers`` may
only hold ``metric``; ``value_alias`` needs ``alias`` and takes nothing else;
``fiscal_year_start`` and ``net_of`` take none. A ``metric`` value must be a metric id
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
``column_type(column_id)`` (the observed data type, for ``fiscal_year_start``)
and ``measure_columns(metric_id)`` (columns of the metric's measure table, for
``net_of``) work the same way: ``None`` skips the check.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

from vannus.ontology.graph import PREDICATES, kind_of, parse_edge_id, table_of

TABLE_ID = "table:<catalog>.<schema>.<table>"
COLUMN_ID = "column:<catalog>.<schema>.<table>.<column>"
EDGE_ID = "edge:<from table id>|JOINS_WITH|<to table id>"
METRIC_ID = "metric:<name>"
QUALIFIER_KEYS = ("metric", "alias")
# Qualifier keys each predicate accepts; required ones in REQUIRED_QUALIFIERS.
ALLOWED_QUALIFIERS: dict[str, tuple[str, ...]] = {
    "unit": ("metric",), "superseded_by": ("metric",), "unique_key": ("metric",), "join_role": ("metric",),
    "soft_delete_column": ("metric",), "fiscal_year_start": (), "excluded_values": ("metric",),
    "value_alias": ("alias",), "net_of": (),
}
REQUIRED_QUALIFIERS: dict[str, tuple[str, ...]] = {"value_alias": ("alias",)}
_COLUMN_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MONTH_DAY = re.compile(r"^(\d\d)-(\d\d)$")
_DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)  # 02-29 cannot start a year every year
_DATE_TYPES = ("DATE", "TIMESTAMP")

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
    "fiscal_year_start": {"about": "exactly one date column id",
                          "value": "the month and day the business year starts on, as MM-DD"},
    "excluded_values": {"about": "exactly one column id",
                        "value": "a JSON array of the values whose rows are left out of metrics, as strings"},
    "value_alias": {"about": "exactly one column id",
                    "value": "the value in use now; qualifiers.alias holds the earlier value meaning the same"},
    "net_of": {"about": "exactly one metric id",
               "value": "the name of a column on the metric's measure table that is taken off the measure"},
}


def canonical_value_list(values: list) -> str:
    """The stored form of an ``excluded_values`` list."""
    return json.dumps(sorted({str(v) for v in values}), separators=(",", ":"), ensure_ascii=False)


def normalise_claim(claim: Mapping) -> dict:
    """A copy of the claim with its value in stored form. Only
    ``excluded_values`` has one: any JSON array of strings or numbers becomes
    the canonical sorted array of distinct strings. Anything else is returned
    unchanged, for ``shape_error`` to judge."""
    out = dict(claim)
    if out.get("predicate") == "excluded_values" and isinstance(out.get("value"), str):
        try:
            parsed = json.loads(out["value"])
        except ValueError:
            return out
        if (isinstance(parsed, list) and parsed
                and all(isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in parsed)
                and all(str(v) for v in parsed)):
            out["value"] = canonical_value_list(parsed)
    return out


def _excluded_values_error(value: str) -> str | None:
    hint = ('excluded_values: value must be a JSON array of the left-out values as strings, sorted and without '
            'repeats, for example ["A","B"]')
    try:
        parsed = json.loads(value)
    except ValueError:
        return hint
    if (not isinstance(parsed, list) or not parsed or not all(isinstance(v, str) and v for v in parsed)
            or canonical_value_list(parsed) != value):
        return hint
    return None


def _month_day_ok(value: str) -> bool:
    m = _MONTH_DAY.match(value)
    if not m:
        return False
    month, day = int(m.group(1)), int(m.group(2))
    return 1 <= month <= 12 and 1 <= day <= _DAYS_IN_MONTH[month - 1]


def _column_name_ok(value: str) -> bool:
    return bool(_COLUMN_NAME.match(value))


def _qualifier_error(predicate: str, qualifiers, value: Any = None) -> str | None:
    allowed = ALLOWED_QUALIFIERS.get(predicate, ("metric",))
    required = REQUIRED_QUALIFIERS.get(predicate, ())
    if qualifiers is None:
        qualifiers = {}
    if not isinstance(qualifiers, Mapping):
        return f"{predicate}: qualifiers must be an object"
    unknown = sorted(set(qualifiers) - set(allowed))
    if unknown:
        if not allowed:
            return f"{predicate}: takes no qualifiers, not {unknown}"
        names = " and ".join(f"'{k}'" for k in allowed)
        return f"{predicate}: qualifiers may only hold {names}, not {unknown}"
    for key in required:
        if not isinstance(qualifiers.get(key), str) or not qualifiers[key]:
            return f"{predicate}: qualifiers.{key} is required: the earlier value that means the same as value"
    metric = qualifiers.get("metric")
    if metric is not None and (not isinstance(metric, str) or kind_of(metric) != "Metric"):
        return f"{predicate}: qualifiers.metric must be a metric id such as metric:<name>"
    if predicate == "value_alias" and qualifiers.get("alias") == value:
        return "value_alias: qualifiers.alias must differ from value"
    return None


def shape_error(claim: Mapping, table_live: Callable[[str], bool] | None = None,
                column_type: Callable[[str], str | None] | None = None,
                measure_columns: Callable[[str], list[str] | None] | None = None) -> str | None:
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
    elif p == "fiscal_year_start":
        if kinds != ["Column"]:
            return f"fiscal_year_start: about must hold exactly one date column id ({COLUMN_ID})"
        if column_type is not None:
            dtype = (column_type(about[0]) or "").upper()
            if not dtype.startswith(_DATE_TYPES):
                return "fiscal_year_start: about must hold a date column (its type here is not a date)"
        if not _month_day_ok(value):
            return "fiscal_year_start: value must be the first day of the business year as MM-DD, for example 07-01"
    elif p == "excluded_values":
        if kinds != ["Column"]:
            return f"excluded_values: about must hold exactly one column id ({COLUMN_ID})"
        err = _excluded_values_error(value)
        if err:
            return err
    elif p == "value_alias":
        if kinds != ["Column"]:
            return f"value_alias: about must hold exactly one column id ({COLUMN_ID})"
    elif p == "net_of":
        if kinds != ["Metric"]:
            return f"net_of: about must hold exactly one metric id ({METRIC_ID})"
        if not _column_name_ok(value):
            return "net_of: value must be a bare column name on the metric's measure table, not an id"
        if measure_columns is not None:
            cols = measure_columns(about[0])
            if cols is None:
                return "net_of: the metric in about has no measure column, so nothing can be taken off it"
            if value not in cols:
                return "net_of: value must name a column of the table that holds the metric's measure"
    return _qualifier_error(p, claim.get("qualifiers"), value)


__all__ = ["shape_error", "normalise_claim", "canonical_value_list", "SHAPES", "QUALIFIER_KEYS",
           "ALLOWED_QUALIFIERS"]
