import json
from unittest.mock import Mock

import pytest

from vannus.extract.dashboard import extract_dashboard, fetch_dashboard
from vannus.extract.genie import extract_genie, fetch_genie
from vannus.extract.model import Observed, ObservedEdge
from vannus.ontology.graph import edge_id


def test_optional_readers_use_only_definition_endpoints(fixture):
    client = Mock()
    client.api_client.do.return_value = fixture("genie")
    assert fetch_genie(client, "space/a") == fixture("genie")
    client.api_client.do.assert_called_once_with(
        "GET", "/api/2.0/genie/spaces/space%2Fa", query={"include_serialized_space": "true"})
    client.reset_mock()
    client.api_client.do.return_value = fixture("dashboard")
    assert fetch_dashboard(client, "board/a") == fixture("dashboard")
    client.api_client.do.assert_called_once_with("GET", "/api/2.0/lakeview/dashboards/board%2Fa")


def test_evidence_keeps_original_array_offsets(cfg):
    _, edges = extract_genie(cfg, {"data_sources": {"tables": [None, {"identifier": "sales.desks"}]}})
    assert edges[0].source_ref.endswith("#data_sources/tables/1")
    nodes, _ = extract_dashboard(cfg, {"datasets": [None, {"name": "sample"}]})
    assert nodes[-1].source_ref.endswith("#datasets/1")


def test_genie_definition(cfg, fixture):
    space = fixture("genie")
    nodes, edges = extract_genie(cfg, space)
    (node,) = nodes
    assert isinstance(node, Observed)
    assert (node.node_id, node.kind, node.name) == ("genie:demo-space", "GenieSpace", "Parcel help")
    assert node.props["tables"][0]["description"] == ["One row per batch."]
    assert node.props["tables"][-1]["identifier"] == "other.sales.archive"
    assert node.props["sample_questions"] == ["How many parcels moved?", "Which desks shipped?"]
    assert node.props["instructions"] == ["Count parcels.\nGroup them by desk."]
    assert {e.dst_id for e in edges} == {"table:parcel_lab.sales.shipments", "table:parcel_lab.sales.desks"}
    assert all(e.src_id == node.node_id and e.rel == "READS" for e in edges)
    decoded = json.loads(space["serialized_space"])
    assert extract_genie(cfg, decoded, space_id=space["space_id"])[1] == edges


def test_dashboard_paths(cfg, fixture):
    dashboard = fixture("dashboard")
    nodes, edges = extract_dashboard(cfg, dashboard)
    assert nodes[0].kind == "Dashboard" and nodes[0].name == "Parcel board"
    root, grouped, all_rows, widget, caption = nodes
    assert grouped.node_id.endswith("/dataset/by%2Fdesk")
    assert "JOIN sales.desks" in grouped.props["sql"]
    assert widget.props["queries"][0]["fields"] == [{"name": "parcels"}]
    assert widget.props["spec"] == {"widgetType": "table"}
    assert {e.dst_id for e in edges if e.src_id == root.node_id and e.rel == "CONTAINS"} == {
        grouped.node_id, all_rows.node_id, widget.node_id, caption.node_id}
    assert {(e.src_id, e.dst_id) for e in edges if e.rel == "READS"} == {
        (widget.node_id, grouped.node_id), (widget.node_id, all_rows.node_id),
        (grouped.node_id, "table:parcel_lab.sales.shipments"), (grouped.node_id, "table:parcel_lab.sales.desks"),
        (all_rows.node_id, "table:parcel_lab.sales.shipments")}
    assert all(isinstance(e, ObservedEdge) and e.edge_id == edge_id(e.src_id, e.rel, e.dst_id) for e in edges)
    assert all("SELECT" not in o.source_ref for o in nodes + edges)
    assert (nodes, edges) == extract_dashboard(cfg, dashboard)


def test_sql_ignores_literals_comments_and_other_catalogs(cfg):
    sql = """SELECT 'FROM sales.fake' FROM other.sales.archive -- JOIN sales.fake
             JOIN {estate}.sales.desks d ON true /* FROM sales.fake */
             JOIN sales.desks d2 ON true"""
    _, edges = extract_dashboard(cfg, {"datasets": [{"queryLines": sql}]})
    assert [e.dst_id for e in edges if e.rel == "READS"] == ["table:parcel_lab.sales.desks"]


@pytest.mark.parametrize("extract", [extract_genie, extract_dashboard])
@pytest.mark.parametrize("body", [{}, {"config": None, "pages": [None, {}], "datasets": None,
                                       "data_sources": {"tables": [{}, None]}, "instructions": {}}])
def test_missing_fields(extract, body, cfg):
    nodes, edges = extract(cfg, body)
    assert len(nodes) == 1 and not edges
    assert (nodes, edges) == extract(cfg, body)


def test_unresolved_dataset_is_visible_but_has_no_edge(cfg):
    widget = {"queries": [{}, {"query": {"datasetName": "missing"}}]}
    body = {"datasets": [{}], "pages": [{"layout": [{}, {"widget": widget}]}]}
    nodes, edges = extract_dashboard(cfg, body)
    assert nodes[1].props["sql"] == ""
    assert nodes[2].props["queries"] == [{"datasetName": "missing", "fields": []}]
    assert all(e.rel == "CONTAINS" for e in edges)
