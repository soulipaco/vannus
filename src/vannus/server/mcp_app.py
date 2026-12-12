"""The MCP transport for the context server (DESIGN §2.2, §7.6).

A thin wrapper: every tool forwards its arguments to the transport-free
``ContextServer.call`` with the bearer token from the request's
``Authorization`` header. With ``note_preview = "client_prompt"`` the
``submit_note`` tool carries ``_meta["anthropic/requiresUserInteraction"] =
true``. Phase 1a calls tools in process; this app is exercised in 1b.

Uses the ``mcp`` package (v2: ``mcp.server.mcpserver.MCPServer``).
"""

from __future__ import annotations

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


def build_app(store: Store, cfg: Config):
    """An ``MCPServer`` exposing the four tools."""
    server = ContextServer(store, cfg, LocalAuth(cfg))
    app = MCPServer(name="vannus", instructions="Approved and observed knowledge about the data estate. "
                                                "Identity comes from your connection; arguments never name a user.")

    def forward(tool: str, args: dict, ctx: Context) -> dict:
        try:
            return server.call(tool, {k: v for k, v in args.items() if v is not None}, _token(ctx))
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

    return app


def serve(cfg: Config, port: int = 8765) -> None:  # pragma: no cover - interactive
    store = open_store(cfg)
    app = build_app(store, cfg)
    app.run(transport="streamable-http", host="127.0.0.1", port=port)


__all__ = ["build_app", "serve", "REQUIRES_USER_INTERACTION"]
