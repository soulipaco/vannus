"""Deliverable 1 of B2-prepare: the context server over real Streamable HTTP,
driven by the MCP SDK's own client (no stub). The token travels in the
``Authorization`` header; answers must equal the in-process ``ContextServer.call``."""

from __future__ import annotations

import asyncio

import pytest
from http_support import serve_in_thread, session
from unit_support import AMOUNT, ORDERS, claim, make_env

from vannus.server.mcp_app import REQUIRES_USER_INTERACTION, build_app
from vannus.server.tools import TOOL_SCHEMAS

FOUR = {"search_context", "get_asset", "report_gap", "submit_note"}


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_listing_over_http_carries_flag_and_schemas(env, mode):
    with serve_in_thread(build_app(env.store, env.cfg)) as url:
        out = asyncio.run(session(url, "tok-analyst", [], mode=mode))
    tools = {t.name: t for t in out["tools"]}
    assert set(tools) == FOUR
    assert tools["submit_note"].meta == {REQUIRES_USER_INTERACTION: True}
    for name in FOUR - {"submit_note"}:
        assert not tools[name].meta
    for name, spec in TOOL_SCHEMAS.items():
        assert tools[name].input_schema == spec["inputSchema"]


def test_listing_over_http_without_preview(tmp_path):
    e = make_env(tmp_path, note_preview="none")
    try:
        with serve_in_thread(build_app(e.store, e.cfg)) as url:
            out = asyncio.run(session(url, "tok-analyst", []))
        tools = {t.name: t for t in out["tools"]}
        assert set(tools) == FOUR
        assert not tools["submit_note"].meta
    finally:
        e.store.close()


def test_calls_over_http_equal_in_process(env):
    ref = env.ref()
    calls = [
        ("get_asset", {"node_id": ORDERS}),
        ("get_asset", {"node_id": "table:estate.finance.margins"}),
        ("search_context", {"query": "orders amount", "limit": 3}),
        ("report_gap", {"subject": ORDERS, "missing": "what the amount column counts in", "work_ref": ref}),
    ]
    with serve_in_thread(build_app(env.store, env.cfg)) as url:
        over_http = asyncio.run(session(url, "tok-analyst", calls))["results"]
    in_process = [env.server.call(tool, args, "tok-analyst") for tool, args in calls]
    assert over_http == in_process
    assert over_http[0]["status"] == "ok" and over_http[0]["node"]["id"] == ORDERS
    assert over_http[1] == {"status": "not_available"}


def test_submit_note_over_http_equals_in_process(env):
    ref = env.ref()
    args = {"note_version": 1, "purpose": "analysis", "work_ref": ref,
            "claims": [claim([AMOUNT], "unit", "cents", statement="amount is stored in cents")],
            "gaps": [{"subject": ORDERS, "missing": "who owns this table"}]}
    with serve_in_thread(build_app(env.store, env.cfg)) as url:
        http_out = asyncio.run(session(url, "tok-analyst", [("submit_note", args)]))["results"][0]
    local_out = env.server.call("submit_note", args, "tok-analyst")
    assert http_out["status"] == "accepted" and http_out["note_id"]
    assert {k: v for k, v in http_out.items() if k != "note_id"} == {
        k: v for k, v in local_out.items() if k != "note_id"}
    stored = env.store.query("SELECT work_ref FROM {catalog}.harvest.note WHERE note_id = ?", [http_out["note_id"]])
    assert stored == [{"work_ref": ref}]


def test_identity_comes_from_the_header(env):
    calls = [("get_asset", {"node_id": "table:estate.finance.margins"})]
    with serve_in_thread(build_app(env.store, env.cfg)) as url:
        finance = asyncio.run(session(url, "tok-finance", calls))["results"][0]
        analyst = asyncio.run(session(url, "tok-analyst", calls))["results"][0]
        nobody = asyncio.run(session(url, None, calls))["results"][0]
        wrong = asyncio.run(session(url, "tok-unknown", calls))["results"][0]
    assert finance["status"] == "ok"
    assert analyst == {"status": "not_available"}
    assert nobody["status"] == "invalid" and wrong["status"] == "invalid"
