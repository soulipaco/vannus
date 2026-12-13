"""Catalog extractor: tables and columns from the estate's information schema,
metrics and joins from the observed metric contracts (``metrics.yml``)."""

from __future__ import annotations

import yaml

from vannus.config import Config
from vannus.extract.model import Observed, ObservedEdge
from vannus.ontology.graph import column_id, edge_id, table_id
from vannus.store import Store, read_package_text


def extract_catalog(store: Store, cfg: Config) -> tuple[list[Observed], list[ObservedEdge]]:
    cols = store.query(
        "SELECT table_schema, table_name, column_name, data_type, ordinal_position "
        "FROM information_schema.columns WHERE table_catalog = ? "
        "ORDER BY table_schema, table_name, ordinal_position",
        [cfg.estate_catalog],
    )
    by_table: dict[str, list[dict]] = {}
    for c in cols:
        by_table.setdefault(f"{c['table_schema']}.{c['table_name']}", []).append(c)

    nodes: list[Observed] = []
    edges: list[ObservedEdge] = []
    for st, columns in sorted(by_table.items()):
        schema, table = st.split(".")
        tid = table_id(cfg, st)
        ref = f"information_schema.tables/{cfg.estate_catalog}.{st}"
        nodes.append(Observed(tid, "Table", st,
                              {"schema": schema, "table": table, "columns": [c["column_name"] for c in columns]},
                              "estate_catalog", ref, "extract.catalog"))
        for c in columns:
            cid = column_id(cfg, st, c["column_name"])
            nodes.append(Observed(cid, "Column", f"{st}.{c['column_name']}",
                                  {"data_type": c["data_type"], "ordinal": int(c["ordinal_position"])},
                                  "estate_catalog", f"information_schema.columns/{cfg.estate_catalog}.{st}.{c['column_name']}",
                                  "extract.catalog"))
            edges.append(ObservedEdge(edge_id(tid, "CONTAINS", cid), tid, "CONTAINS", cid, None,
                                      "estate_catalog", ref, "extract.catalog"))

    contracts = yaml.safe_load(read_package_text(cfg.estate_package, "metrics.yml"))
    for m in contracts.get("metrics", []):
        mid = f"metric:{m['name']}"
        props = {"rev": m.get("rev"), "grain": m.get("grain")}
        nodes.append(Observed(mid, "Metric", m["name"], props, "metric_contract",
                              f"metrics.yml#metrics/{m['name']}", "extract.catalog"))
        if m.get("measure"):
            st, col = m["measure"].rsplit(".", 1)
            if st in by_table:
                cid = column_id(cfg, st, col)
                edges.append(ObservedEdge(edge_id(mid, "MEASURES", cid), mid, "MEASURES", cid, None,
                                          "metric_contract", f"metrics.yml#metrics/{m['name']}", "extract.catalog"))
    for j in contracts.get("joins", []):
        if j["from"] in by_table and j["to"] in by_table:
            src, dst = table_id(cfg, j["from"]), table_id(cfg, j["to"])
            edges.append(ObservedEdge(edge_id(src, "JOINS_WITH", dst), src, "JOINS_WITH", dst,
                                      {"on": list(j.get("on", j.get(True)) or [])}, "metric_contract",
                                      f"metrics.yml#joins/{j['from']}->{j['to']}", "extract.catalog"))
    return nodes, edges
