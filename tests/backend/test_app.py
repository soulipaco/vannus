"""The Databricks App entry point (app/app.py), offline: the MCP server over
real HTTP on 127.0.0.1, reading the Databricks backend through the fake
warehouse. What it cannot show: the Apps proxy, its OAuth check and which
headers it forwards (docs/DATABRICKS.md, unverified)."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx2
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from backend_support import DuckWarehouse
from vannus.backend.databricks import set_runner_factory
from vannus.estate.build import build_estate
from vannus.extract import extract_all
from vannus.store import init_store, open_store

APP_DIR = Path(__file__).resolve().parents[2] / "app"


def _load_app_module():
    spec = importlib.util.spec_from_file_location("vannus_databricks_app", APP_DIR / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


app_module = _load_app_module()


# -- the header middleware -------------------------------------------------------------
def _through_middleware(headers: list[tuple[bytes, bytes]]) -> list[tuple[bytes, bytes]]:
    seen = {}

    async def inner(scope, receive, send):
        seen["headers"] = scope["headers"]

    asyncio.run(app_module.VannusTokenHeader(inner)({"type": "http", "headers": headers}, None, None))
    return seen["headers"]


def test_vannus_token_header_becomes_the_bearer_token():
    out = _through_middleware([(b"authorization", b"Bearer workspace-oauth"), (b"x-vannus-token", b"tok-analyst"),
                               (b"accept", b"*/*")])
    assert (b"authorization", b"Bearer tok-analyst") in out
    assert all(v != b"Bearer workspace-oauth" for _, v in out)
    assert not any(k == b"x-vannus-token" for k, _ in out)


def test_workspace_token_alone_is_never_a_vannus_identity():
    out = _through_middleware([(b"Authorization", b"Bearer tok-analyst")])
    assert not any(k.lower() == b"authorization" for k, _ in out)


def test_app_config_reads_the_environment():
    cfg = app_module.app_config({"VANNUS_WAREHOUSE_ID": "wh1", "VANNUS_CATALOG": "kb_hub",
                                 "VANNUS_ESTATE_CATALOG": "vannus_estate", "VANNUS_DATA_DIR": "x"})
    assert (cfg.backend, cfg.server_host, cfg.warehouse_id, cfg.catalog, cfg.estate_catalog) == (
        "databricks", "app", "wh1", "kb_hub", "vannus_estate")


def test_app_yaml_holds_no_ids_or_hosts():
    text = (APP_DIR / "app.yaml").read_text(encoding="utf-8")
    assert "valueFrom: sql-warehouse" in text
    assert "databricks.com" not in text and "https://" not in text


# -- end to end over HTTP -------------------------------------------------------------------
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def _serve(asgi):
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(asgi, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        if time.monotonic() > deadline:  # pragma: no cover
            raise RuntimeError("server did not start")
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}{app_module.MCP_PATH}"
    finally:
        server.should_exit = True
        thread.join(10)


async def _call(url: str, headers: dict, tool: str, args: dict) -> dict:
    async with httpx2.AsyncClient(headers=headers) as http:
        async with Client(streamable_http_client(url, http_client=http)) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert {"search_context", "get_asset", "report_gap", "submit_note"} <= names
            r = await client.call_tool(tool, args)
            return json.loads(r.content[0].text)


@pytest.fixture
def app_store(tmp_path):
    wh = DuckWarehouse(tmp_path / "warehouse")
    set_runner_factory(lambda cfg: wh)
    cfg = app_module.app_config({"VANNUS_WAREHOUSE_ID": "fakewarehouse0", "VANNUS_ESTATE_CATALOG": "vannus_estate",
                                 "VANNUS_DATA_DIR": str(tmp_path / "data")})
    build_estate(cfg)
    store = open_store(cfg)
    init_store(store, cfg)
    extract_all(store, cfg)
    yield cfg, store, wh
    store.close()
    wh.close()


def test_app_serves_the_context_server_from_the_databricks_backend(app_store):
    cfg, store, wh = app_store
    before = len(wh.sent)
    node = "table:vannus_estate.finance.margins"
    with _serve(app_module.create_app(cfg, store)) as url:
        oauth = {"Authorization": "Bearer workspace-oauth-token"}
        finance = asyncio.run(_call(url, {**oauth, "X-Vannus-Token": "tok-finance"}, "get_asset", {"node_id": node}))
        analyst = asyncio.run(_call(url, {**oauth, "X-Vannus-Token": "tok-analyst"}, "get_asset", {"node_id": node}))
        # A Vannus token in the Authorization header is dropped: the platform owns that header.
        smuggled = asyncio.run(_call(url, {"Authorization": "Bearer tok-finance"}, "get_asset", {"node_id": node}))
    assert finance["status"] == "ok"
    assert analyst == {"status": "not_available"}
    assert smuggled["status"] == "invalid"
    assert len(wh.sent) > before  # the calls read through the Databricks store
