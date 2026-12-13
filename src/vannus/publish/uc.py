"""Project the stable release onto the dedicated synthetic estate.

Read the ledger and existing metadata through the store. Only the returned
DDL goes through the injected executor, and never in dry-run mode. Reserve
the [Vannus] comment suffix and vannus_* tag keys for this single writer.
SQL syntax and visibility of metadata are unverified on a live workspace.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from vannus.errors import ValidationError
from vannus.loop import facts
from vannus.ontology.graph import column_name, table_parts
from vannus.publish.base import PublishReport, Release

_TABLE = {"superseded_by", "unique_key", "soft_delete_column"}
_COLUMN = {"unit", "fiscal_year_start", "excluded_values", "value_alias"}
_MARK = "[Vannus]\n"


@dataclass(frozen=True)
class UCReport(PublishReport):
    statements: tuple[str, ...] = ()


def _ident(name: str) -> str:
    if not name or "\x00" in name or "{catalog}" in name or "{estate}" in name:
        raise ValidationError("invalid UC identifier")
    return "`" + name.replace("`", "``") + "`"


def _literal(text: str) -> str:
    if "\x00" in text:
        raise ValidationError("invalid UC text")
    # Keep quotes and placeholder starts out of the store's SQL tokenizer
    # and template renderer, even for text containing a literal {catalog}.
    escaped = text.replace("\\", "\\\\").replace("'", r"\u0027").replace("{", r"\u007B")
    return "'" + escaped.replace("\n", r"\n").replace("\r", r"\r") + "'"


def _targets(fact: dict, estate: str) -> list[tuple[str, ...]]:
    """One fact may describe both a unique key and its table."""
    predicate = fact["predicate"]
    targets = []
    for subject in fact["about"]:
        table = table_parts(subject)
        if not table or table[0] != estate:
            continue
        column = column_name(subject)
        if column and (predicate in _COLUMN or predicate == "unique_key"):
            targets.append((*table, column))
        elif column is None and predicate in _TABLE:
            targets.append(table)
    return targets


def _current(store, estate: str) -> tuple[dict, dict]:
    """Read back managed metadata so a new job can safely retry or withdraw."""
    schema = _ident(estate) + ".information_schema"
    comments, tags = {}, {}
    for view, extra in (("tables", ""), ("columns", "column_name, ")):
        for row in store.query(
            f"SELECT table_schema, table_name, {extra}comment FROM {schema}.{view} WHERE comment IS NOT NULL"
        ):
            key = (estate, row["table_schema"], row["table_name"])
            if extra:
                key += (row["column_name"],)
            comments[key] = row["comment"]
    keys = ", ".join(_literal("vannus_" + p) for p in sorted(_TABLE))
    for row in store.query(
        f"SELECT schema_name, table_name, tag_name, tag_value FROM {schema}.table_tags "
        f"WHERE tag_name IN ({keys})"
    ):
        tags[(estate, row["schema_name"], row["table_name"], row["tag_name"])] = row["tag_value"]
    return comments, tags


def _plan(store, approved: list[dict]) -> tuple[list[str], set[str]]:
    estate = store.cfg.estate_catalog
    comments = defaultdict(list)
    tags = {}
    owners = defaultdict(set)
    for fact in approved:
        for key in _targets(fact, estate):
            comments[key].append(fact["statement"])
            owners[key].add(fact["fact_id"])
            if len(key) == 3 and not fact.get("qualifiers"):
                tag = (*key, "vannus_" + fact["predicate"])
                if tags.setdefault(tag, fact["value"]) != fact["value"]:
                    raise ValidationError("conflicting UC tag values")
                owners[tag].add(fact["fact_id"])

    existing, current_tags = _current(store, estate)
    statements = []
    changed = set()
    for key in sorted(comments.keys() | existing.keys()):
        old = existing.get(key, "")
        # Preserve text outside the managed suffix, including trailing spaces.
        prefix = old.partition("\n\n" + _MARK)[0] if not old.startswith(_MARK) else ""
        new = prefix
        if key in comments:
            new += ("\n\n" if prefix else "") + _MARK + "\n".join(sorted(set(comments[key])))
        if new != old:
            kind = "TABLE" if len(key) == 3 else "COLUMN"
            path = ".".join(map(_ident, key))
            statements.append(f"COMMENT ON {kind} {path} IS {_literal(new) if new else 'NULL'}")
            changed.update(owners[key])
    for key in sorted(tags.keys() | current_tags.keys()):
        path = ".".join(map(_ident, key[:3]))
        name = _literal(key[3])
        if key not in tags:
            statements.append(f"ALTER TABLE {path} UNSET TAGS ({name})")
        elif current_tags.get(key) != tags[key]:
            statements.append(f"ALTER TABLE {path} SET TAGS ({name} = {_literal(tags[key])})")
            changed.update(owners[key])
    return statements, changed


class UCPublisher:
    """Publisher for a complete stable snapshot. A retry rereads actual state."""

    target = "uc"

    def __init__(self, store, executor: Callable[[str], list[dict]], *, dry_run: bool = False):
        self.store = store
        self.executor = executor
        self.dry_run = dry_run

    def publish(self, release: Release) -> UCReport:
        # A partial or stale list must never withdraw another release's facts.
        if (release.release_id != facts.current_release(self.store)
                or sorted(release.fact_ids) != facts.release_items(self.store, release.release_id)):
            raise ValidationError("expected the complete stable release")
        approved = facts.served_facts(self.store, release.release_id)
        statements, changed = _plan(self.store, approved)
        if not self.dry_run:
            for sql in statements:
                self.executor(sql)
        return UCReport(self.target, published=0 if self.dry_run else len(changed),
                        skipped=len(release.fact_ids) - len(changed), statements=tuple(statements))
