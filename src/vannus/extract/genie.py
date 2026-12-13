"""Observe a Genie definition, never conversation history.

Envelope based on https://docs.databricks.com/api/workspace/genie/getspace
(2026-12-13). Inner JSON shapes are assumptions tested on synthetic data.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from urllib.parse import quote

from vannus._util import canonical_json, sha256_hex
from vannus.config import Config
from vannus.extract.model import Observed, ObservedEdge
from vannus.ontology.graph import edge_id, table_id


def fetch_genie(client, space_id: str) -> dict:
    """Optional read with a caller-provided workspace client."""
    return client.api_client.do("GET", f"/api/2.0/genie/spaces/{quote(space_id, safe='')}",
                                query={"include_serialized_space": "true"})


def _objects(value) -> Iterator[tuple[int, dict]]:
    """Keep JSON array offsets intact for evidence pointers."""
    if isinstance(value, list):
        for i, item in enumerate(value):
            if isinstance(item, dict):
                yield i, item


def _definition(envelope: dict, key: str) -> dict:
    value = envelope.get(key, envelope)
    if isinstance(value, str) and value.strip():
        value = json.loads(value)
    return value if isinstance(value, dict) else {}


def _lines(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    return [s for s in value if isinstance(s, str) and s.strip()] if isinstance(value, list) else []


def _texts(items, key: str) -> list[str]:
    if not isinstance(items, list):
        return []
    result = []
    for item in items:
        parts = _lines(item.get(key) if isinstance(item, dict) else item)
        if parts:
            result.append("\n".join(parts))
    return result


def _table(cfg: Config, identifier: str) -> str | None:
    parts = [s.strip().strip("`") for s in identifier.split(".")]
    if len(parts) == 3 and parts[0].casefold() == cfg.estate_catalog.casefold():
        parts = parts[1:]
    if len(parts) != 2 or not all(parts):
        return None
    return table_id(cfg, ".".join(parts).lower())


def extract_genie(
    cfg: Config, space: dict, *, space_id: str | None = None,
) -> tuple[list[Observed], list[ObservedEdge]]:
    """Accept the GET envelope or its decoded serialized_space.

    Supply the id separately for a bare definition. An anonymous snapshot
    has a content-derived id and cannot be tracked across edits.
    """
    body = _definition(space, "serialized_space")
    sid = space_id or space.get("space_id") or sha256_hex(canonical_json(body))[:16]
    key = quote(str(sid), safe="")
    nid = f"genie:{key}"
    ref = f"genie/spaces/{key}"
    config = body.get("config")
    instructions = body.get("instructions")
    sources = body.get("data_sources")
    questions = config.get("sample_questions") if isinstance(config, dict) else None
    texts = instructions.get("text_instructions") if isinstance(instructions, dict) else None
    entries = sources.get("tables") if isinstance(sources, dict) else None
    tables = []
    edges = {}
    for i, item in _objects(entries):
        identifier = item.get("identifier")
        if not isinstance(identifier, str) or not identifier.strip():
            continue
        description = _lines(item.get("description"))
        tables.append({"identifier": identifier, "description": description})
        tid = _table(cfg, identifier)
        if tid:
            eid = edge_id(nid, "READS", tid)
            edges[eid] = ObservedEdge(eid, nid, "READS", tid, None, "genie",
                                      f"{ref}#data_sources/tables/{i}", "extract.genie")
    props = {
        "tables": tables,
        "sample_questions": _texts(questions, "question"),
        "instructions": _texts(texts, "content"),
    }
    node = Observed(nid, "GenieSpace", space.get("title") or str(sid), props, "genie", ref, "extract.genie")
    return [node], list(edges.values())
