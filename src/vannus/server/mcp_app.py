"""The MCP transport for the context server (DESIGN §2.2, §7.6).

A thin wrapper: every tool forwards its arguments to the transport-free
``ContextServer.call`` with the bearer token from the request's
``Authorization`` header. With ``note_preview = "client_prompt"`` the
``submit_note`` tool carries ``_meta["anthropic/requiresUserInteraction"] =
true``. Phase 1a calls tools in process; phase 1b runs this app over
Streamable HTTP (``vannus serve``), and a unit test drives it with the MCP
SDK's own HTTP client.

``vannus serve --release <id>`` pins the release every call reads to one the
operator chose when starting the server (DESIGN §6.2, §7.11 item 11): the
measurement's baseline arm runs against a server started on the genesis
release. No tool argument can choose a release or channel; ``ContextServer``
refuses them.

Uses the ``mcp`` package (v2: ``mcp.server.mcpserver.MCPServer``).
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from vannus.config import Config
from vannus.errors import ValidationError
from vannus.server.auth import LocalAuth
from vannus.server.tools import TOOL_SCHEMAS, ContextServer
from vannus.store import Store, open_store

REQUIRES_USER_INTERACTION = "anthropic/requiresUserInteraction"


def _token(ctx: Any) -> str | None:
    try:
        headers = ctx.headers or {}
    except (AttributeError, ValueError):  # no HTTP request behind this call
        headers = {}
    value = None
    for k, v in dict(headers).items():
        if k.lower() == "authorization":
            value = v
    if value and value.lower().startswith("bearer "):
        return value[7:].strip()
    return None


def build_app(store: Store, cfg: Config, release: str | None = None):
    """An ``MCPServer`` exposing the four tools, on ``stable``, or on the
    release ``release`` when the operator pinned one (``ValidationError`` if it
    does not exist)."""
    server = ContextServer(store, cfg, LocalAuth(cfg))
    target = server.view(f"release:{release}") if release else server
    if release:
        target.check()
    app = MCPServer(name="vannus", instructions="Approved and observed knowledge about the data estate. "
                                                "Identity comes from your connection; arguments never name a user.")

    def forward(tool: str, args: dict, ctx: Context) -> dict:
        try:
            return target.call(tool, {k: v for k, v in args.items() if v is not None}, _token(ctx))
        except ValidationError as exc:
            return {"status": "invalid", "error": str(exc)}

    @app.tool(name="search_context", description=TOOL_SCHEMAS["search_context"]["description"])
    def search_context(query: str, ctx: Context, kinds: list[str] | None = None, limit: int | None = None) -> dict:
        return forward("search_context", {"query": query, "kinds": kinds, "limit": limit}, ctx)

    @app.tool(name="get_asset", description=TOOL_SCHEMAS["get_asset"]["description"])
    def get_asset(node_id: str, ctx: Context) -> dict:
        return forward("get_asset", {"node_id": node_id}, ctx)

    @app.tool(name="report_gap", description=TOOL_SCHEMAS["report_gap"]["description"])
    def report_gap(subject: str, missing: str, ctx: Context, work_ref: str | None = None) -> dict:
        return forward("report_gap", {"subject": subject, "missing": missing, "work_ref": work_ref}, ctx)

    meta = {REQUIRES_USER_INTERACTION: True} if cfg.note_preview == "client_prompt" else None

    @app.tool(name="submit_note", description=TOOL_SCHEMAS["submit_note"]["description"], meta=meta)
    def submit_note(note_version: int, purpose: str, ctx: Context, work_ref: str | None = None,
                    assets: list[str] | None = None, claims: list[dict] | None = None,
                    gaps: list[dict] | None = None) -> dict:
        return forward("submit_note", {"note_version": note_version, "purpose": purpose, "work_ref": work_ref,
                                       "assets": assets, "claims": claims, "gaps": gaps}, ctx)

    # The SDK derives each tool's input schema from the Python signature, which
    # loses §7.6's structure (claim fields, the predicate and purpose
    # vocabularies, length limits). A real client only knows what the listing
    # tells it, so the listing carries the transport-free schemas instead.
    # ``ContextServer.call`` still validates every argument. (Uses the SDK's
    # tool manager, which has no public setter for this; a unit test guards it.)
    for name, spec in TOOL_SCHEMAS.items():
        tool = app._tool_manager.get_tool(name)  # noqa: SLF001
        if tool is not None:
            tool.parameters = json.loads(json.dumps(spec["inputSchema"]))

    return app


HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def serve(cfg: Config, port: int = DEFAULT_PORT, release: str | None = None) -> None:  # pragma: no cover
    """Streamable HTTP on ``127.0.0.1:<port>/mcp``, until stopped. The store must
    exist (``vannus estate build``, ``vannus init``, ``vannus extract``). The
    estate is attached read-only, so ``vannus bench-serve`` can open it too.
    ``release`` pins the served release (operator option, §7.11 item 11)."""
    store = open_store(cfg, estate_read_only=True)
    app = build_app(store, cfg, release=release)
    served = f"release {release}" if release else "stable"
    print(f"vannus context server on http://{HOST}:{port}/mcp (serving {served}, "
          f"note_preview = {cfg.note_preview})", flush=True)
    app.run(transport="streamable-http", host=HOST, port=port)


__all__ = ["build_app", "serve", "REQUIRES_USER_INTERACTION", "HOST", "DEFAULT_PORT"]
