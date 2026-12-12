"""Helpers for the phase-1b tests that talk to the servers over real HTTP with
the MCP SDK's own client (imported by name; the module name is unique across
the repository's test folders)."""

from __future__ import annotations

import json
import socket
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

import httpx2
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def serve_in_thread(mcp_app) -> Iterator[str]:
    """Run an ``MCPServer`` over Streamable HTTP on 127.0.0.1 in a thread;
    yields the endpoint URL."""
    port = free_port()
    star = mcp_app.streamable_http_app(host="127.0.0.1")
    server = uvicorn.Server(uvicorn.Config(star, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        if time.monotonic() > deadline:  # pragma: no cover
            raise RuntimeError("server did not start")
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        thread.join(10)


@contextmanager
def _noop() -> Iterator[None]:
    yield


async def session(url: str, token: str | None, calls: list[tuple[str, dict]], mode: str = "auto") -> dict:
    """Connect with the SDK client (bearer token in the Authorization header),
    list the tools and make ``calls``. Returns ``{"tools": [...], "results": [...]}``
    with each result's text content parsed as JSON."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx2.AsyncClient(headers=headers) as http:
        async with Client(streamable_http_client(url, http_client=http), mode=mode) as client:
            listing = await client.list_tools()
            results: list[Any] = []
            for tool, args in calls:
                r = await client.call_tool(tool, args)
                results.append(json.loads(r.content[0].text))
            return {"tools": listing.tools, "results": results}
