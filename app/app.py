"""The Vannus context server as a Databricks App (phase 2, P2-3).

Serves the same four MCP tools as ``vannus serve`` (``vannus.server.mcp_app``)
over Streamable HTTP at ``/mcp``, reading and writing the knowledge layer
through the Databricks backend (``backend = "databricks"``).

Identity, in two layers:

1. **Databricks** decides who may reach the App at all: the Apps proxy
   accepts a workspace OAuth token from a user with ``CAN USE`` on the App.
   That token is the platform's business. This module never uses it as a
   Vannus identity and drops any ``Authorization`` header before the MCP
   layer sees it.
2. **Vannus** still decides what the caller is: the synthetic phase-1
   principal named by the ``X-Vannus-Token`` header (``principals.yml``),
   passed to the tools as their bearer token. Mapping a Databricks user to a
   Vannus principal is later work (docs/DATABRICKS.md).

Configuration comes from the environment the Apps runtime sets from
``app.yaml`` (no host, id or token in this file):
``VANNUS_WAREHOUSE_ID`` (from the App's SQL warehouse resource),
``VANNUS_CATALOG``, ``VANNUS_ESTATE_CATALOG``, ``VANNUS_ESTATE_SET``,
``VANNUS_DATA_DIR`` and ``DATABRICKS_APP_PORT``. The SDK authenticates as the
App's service principal.

Status: **unverified** on a workspace; built and tested offline only.
"""

from __future__ import annotations

import os
from typing import Any, Awaitable, Callable

VANNUS_TOKEN_HEADER = b"x-vannus-token"
MCP_PATH = "/mcp"

Scope = dict[str, Any]
ASGIApp = Callable[[Scope, Callable[[], Awaitable[dict]], Callable[[dict], Awaitable[None]]], Awaitable[None]]


class VannusTokenHeader:
    """ASGI middleware: ``X-Vannus-Token: <t>`` becomes ``Authorization:
    Bearer <t>`` for the MCP layer; any incoming ``Authorization`` (the
    workspace's OAuth token) is removed first."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive, send) -> None:
        if scope.get("type") == "http":
            headers = [(k, v) for k, v in scope.get("headers", []) if k.lower() != b"authorization"]
            token = next((v for k, v in headers if k.lower() == VANNUS_TOKEN_HEADER), None)
            headers = [(k, v) for k, v in headers if k.lower() != VANNUS_TOKEN_HEADER]
            if token:
                headers.append((b"authorization", b"Bearer " + token.strip()))
            scope = dict(scope, headers=headers)
        await self.app(scope, receive, send)


def app_config(environ: dict[str, str] | None = None):
    """The App's configuration: the databricks backend, catalogs from the
    environment, ``server_host = "app"``."""
    from vannus.config import load_config

    env = os.environ if environ is None else environ
    overrides: dict[str, Any] = {"backend": "databricks", "server_host": "app",
                                 "data_dir": env.get("VANNUS_DATA_DIR", ".vannus")}
    for var, key in (("VANNUS_CATALOG", "catalog"), ("VANNUS_ESTATE_CATALOG", "estate_catalog"),
                     ("VANNUS_ESTATE_SET", "estate_set"), ("VANNUS_WAREHOUSE_ID", "warehouse_id")):
        if env.get(var):
            overrides[key] = env[var]
    return load_config(None, **overrides)


def create_app(cfg=None, store=None, release: str | None = None):
    """The ASGI app: the MCP server with the token middleware in front."""
    from vannus.server.mcp_app import build_app
    from vannus.store import open_store

    cfg = cfg or app_config()
    store = store or open_store(cfg)
    mcp = build_app(store, cfg, release=release)
    # host 0.0.0.0: the SDK's localhost-only Host check stays off; the Apps
    # proxy in front is the boundary.
    return VannusTokenHeader(mcp.streamable_http_app(streamable_http_path=MCP_PATH, host="0.0.0.0"))


def main() -> None:  # pragma: no cover - runs inside the Apps runtime
    import uvicorn

    port = int(os.environ.get("DATABRICKS_APP_PORT", "8000"))
    cfg = app_config()
    print(f"vannus context server (Databricks App) on 0.0.0.0:{port}{MCP_PATH}, catalog {cfg.catalog}, "
          f"estate {cfg.estate_catalog}", flush=True)
    uvicorn.run(create_app(cfg), host="0.0.0.0", port=port)


if __name__ == "__main__":  # pragma: no cover
    main()
