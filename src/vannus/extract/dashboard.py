"""Observe dashboard definitions without executing their SQL.

Envelope based on https://docs.databricks.com/api/workspace/lakeview/get
(2026-12-13). Inner JSON shapes are assumptions tested on synthetic data.
"""

from __future__ import annotations

import re
from urllib.parse import quote

from vannus._util import canonical_json, sha256_hex
from vannus.config import Config
from vannus.extract.genie import _definition, _objects
from vannus.extract.lineage_sql import parse_lineage
from vannus.extract.model import Observed, ObservedEdge
from vannus.ontology.graph import edge_id, table_id

# Mask string literals and comments before adapting simple SELECTs for the
# estate parser. It expects a write target and {estate}.schema.table sources.
_MASK = re.compile(r"""'(?:''|\\.|[^'\\])*'|"(?:""|\\.|[^"\\])*"|--[^\n]*|/\*.*?\*/""", re.S)
_SOURCE = re.compile(r"\b(FROM|JOIN)\s+(?:(\{estate\}|\w+)\.)?(\w+\.\w+)(?![\w.])", re.I)


def fetch_dashboard(client, dashboard_id: str) -> dict:
    """Optional read with a caller-provided workspace client."""
    return client.api_client.do("GET", f"/api/2.0/lakeview/dashboards/{quote(dashboard_id, safe='')}")


def _sources(cfg: Config, sql: str) -> list[str]:
    def qualify(match: re.Match) -> str:
        keyword, catalog, name = match.groups()
        if catalog and catalog.casefold() not in ("{estate}", cfg.estate_catalog.casefold()):
            return match.group()
        return f"{keyword} {{estate}}.{name.lower()}"

    masked = _MASK.sub(" ", sql)
    masked = re.sub(r"`(\w+)`", r"\1", masked)
    normalized = _SOURCE.sub(qualify, masked)
    wrapped = "CREATE TABLE {estate}.__dashboard.__dataset AS " + normalized
    return sorted({table_id(cfg, src) for _, src, _ in parse_lineage(wrapped)})


def _sql(dataset: dict) -> str:
    lines = dataset.get("queryLines")
    if isinstance(lines, list):
        return "\n".join(line.rstrip("\r\n") for line in lines if isinstance(line, str))
    if isinstance(lines, str):
        return lines
    return dataset["query"] if isinstance(dataset.get("query"), str) else ""


def extract_dashboard(
    cfg: Config, dashboard: dict, *, dashboard_id: str | None = None,
) -> tuple[list[Observed], list[ObservedEdge]]:
    """Accept the GET envelope or its decoded serialized_dashboard.

    The Dashboard contains dataset and widget CodeUnits. READS links a
    widget to its datasets and each dataset to observed estate tables.
    """
    body = _definition(dashboard, "serialized_dashboard")
    did = dashboard_id or dashboard.get("dashboard_id") or sha256_hex(canonical_json(body))[:16]
    key = quote(str(did), safe="")
    root = f"dashboard:{key}"
    ref = f"lakeview/dashboards/{key}"
    name = dashboard.get("display_name") or dashboard.get("displayName") or str(did)
    nodes = [Observed(root, "Dashboard", name, None, "lakeview", ref, "extract.dashboard")]
    edges = {}

    def link(src: str, rel: str, dst: str, pointer: str, system: str = "lakeview") -> None:
        eid = edge_id(src, rel, dst)
        edges[eid] = ObservedEdge(eid, src, rel, dst, None, system, pointer, "extract.dashboard")

    datasets = {}
    for i, ds in _objects(body.get("datasets")):
        ds_name = ds.get("name") or f"dataset-{i}"
        if not isinstance(ds_name, str) or ds_name in datasets:
            continue
        uid = f"code:{root}/dataset/{quote(ds_name, safe='')}"
        datasets[ds_name] = uid
        pointer = f"{ref}#datasets/{i}"
        sql = _sql(ds)
        props = {"type": "dataset", "name": ds_name, "sql": sql}
        nodes.append(Observed(uid, "CodeUnit", ds.get("displayName") or ds_name, props,
                              "lakeview", pointer, "extract.dashboard"))
        link(root, "CONTAINS", uid, pointer)
        for tid in _sources(cfg, sql):
            link(uid, "READS", tid, pointer, "sql_parse")

    for i, page in _objects(body.get("pages")):
        page_name = str(page.get("name") or f"page-{i}")
        for j, entry in _objects(page.get("layout")):
            widget = entry.get("widget")
            if not isinstance(widget, dict):
                continue
            widget_name = str(widget.get("name") or f"widget-{j}")
            uid = f"code:{root}/widget/{quote(page_name, safe='')}/{quote(widget_name, safe='')}"
            pointer = f"{ref}#pages/{i}/layout/{j}/widget"
            queries = []
            for _, item in _objects(widget.get("queries")):
                query = item.get("query")
                if not isinstance(query, dict):
                    continue
                ds_name = query.get("datasetName")
                if not isinstance(ds_name, str):
                    continue
                queries.append({"datasetName": ds_name, "fields": query.get("fields") or []})
                if ds_name in datasets:
                    link(uid, "READS", datasets[ds_name], pointer)
            props = {"type": "widget", "page": page_name, "queries": queries, "spec": widget.get("spec")}
            nodes.append(Observed(uid, "CodeUnit", widget_name, props, "lakeview", pointer, "extract.dashboard"))
            link(root, "CONTAINS", uid, pointer)
    return nodes, list(edges.values())
