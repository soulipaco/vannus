"""Usage from client output (``usage_source = "client_output"``, phase 1b).

Reads the token counts from the single JSON object that Claude Code prints with
``claude -p --output-format json`` and turns them into ``usage_request`` rows
that carry only that table's columns (the level-1 rule, behaviour 23). The rows
then go through ``ingest_usage``, the one gate every usage row passes.

**Field names.** Claude Code's headless page documents only that the object has
``result``, ``session_id``, ``total_cost_usd`` and a per-model cost breakdown
(https://code.claude.com/docs/en/headless, checked 2026-12-12). The full field
set is documented for the Agent SDK's result message, ``SDKResultMessage``
(https://code.claude.com/docs/en/agent-sdk/typescript#sdkresultmessage and
https://code.claude.com/docs/en/agent-sdk/cost-tracking, checked 2026-12-12):
``type``, ``subtype``, ``is_error``, ``session_id``, ``num_turns``,
``duration_ms``, ``duration_api_ms``, ``total_cost_usd``, ``usage``
(``input_tokens``, ``output_tokens``, ``cache_creation_input_tokens``,
``cache_read_input_tokens``), ``modelUsage`` (per model: ``inputTokens``,
``outputTokens``, ``cacheReadInputTokens``, ``cacheCreationInputTokens``,
``costUSD``) and ``permission_denials``. This parser is written against that
documented set; that the CLI prints exactly this shape is **unverified** until
the pilot's first session.

**Token convention.** ``usage_request.input_tokens`` holds all input tokens the
model processed: uncached input plus cache reads plus cache writes, because the
table has no cache columns and leaving cached input out would hide most of the
input. The pilot record keeps the four counts apart.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from vannus._util import utc_now
from vannus.config import Config
from vannus.errors import ConfigError, ValidationError
from vannus.harvest.receipts import IngestReport
from vannus.harvest.usage import USAGE_COLUMNS, ingest_usage

CODING_AGENT = "claude_code"


def _int(v: Any) -> int:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def parse_result(text: str) -> dict:
    """The result object from Claude Code's stdout.

    ``--output-format json`` prints one object. If the text is a JSON array or
    JSON lines (``stream-json``), the last object with ``type == "result"`` is
    taken. Raises ``ValidationError`` if there is none."""
    text = text.strip()
    if not text:
        raise ValidationError("empty client output")
    candidates: list[Any] = []
    try:
        parsed = json.loads(text)
        candidates = parsed if isinstance(parsed, list) else [parsed]
    except json.JSONDecodeError:
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    candidates.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    results = [c for c in candidates if isinstance(c, dict) and c.get("type", "result") == "result"
               and ("usage" in c or "modelUsage" in c or "session_id" in c)]
    if not results:
        raise ValidationError("no result object in client output")
    return results[-1]


@dataclass(frozen=True)
class SessionUsage:
    """What one session cost, as the client reported it (for the pilot record)."""

    session_id: str | None
    models: list[str]
    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int
    cache_creation_input_tokens: int
    total_cost_usd: float | None
    num_turns: int | None
    duration_ms: int | None
    duration_api_ms: int | None
    is_error: bool
    subtype: str | None
    permission_denials: int

    @property
    def all_input_tokens(self) -> int:
        return self.input_tokens + self.cache_read_input_tokens + self.cache_creation_input_tokens


def session_usage(result: dict) -> SessionUsage:
    usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
    model_usage = result.get("modelUsage") if isinstance(result.get("modelUsage"), dict) else {}
    if usage:
        inp, out = _int(usage.get("input_tokens")), _int(usage.get("output_tokens"))
        cr, cc = _int(usage.get("cache_read_input_tokens")), _int(usage.get("cache_creation_input_tokens"))
    else:
        inp = sum(_int(m.get("inputTokens")) for m in model_usage.values() if isinstance(m, dict))
        out = sum(_int(m.get("outputTokens")) for m in model_usage.values() if isinstance(m, dict))
        cr = sum(_int(m.get("cacheReadInputTokens")) for m in model_usage.values() if isinstance(m, dict))
        cc = sum(_int(m.get("cacheCreationInputTokens")) for m in model_usage.values() if isinstance(m, dict))
    cost = result.get("total_cost_usd")
    denials = result.get("permission_denials")
    return SessionUsage(
        session_id=result.get("session_id") if isinstance(result.get("session_id"), str) else None,
        models=sorted(model_usage),
        input_tokens=inp, output_tokens=out, cache_read_input_tokens=cr, cache_creation_input_tokens=cc,
        total_cost_usd=float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None,
        num_turns=_int(result["num_turns"]) if "num_turns" in result else None,
        duration_ms=_int(result["duration_ms"]) if "duration_ms" in result else None,
        duration_api_ms=_int(result["duration_api_ms"]) if "duration_api_ms" in result else None,
        is_error=bool(result.get("is_error", False)),
        subtype=result.get("subtype") if isinstance(result.get("subtype"), str) else None,
        permission_denials=len(denials) if isinstance(denials, list) else 0,
    )


def usage_rows(result: dict, *, requester: str, work_ref: str | None, event_time: datetime,
               model_hint: str | None = None, coding_agent: str = CODING_AGENT) -> list[dict]:
    """``usage_request`` rows for one session: one per model in ``modelUsage``,
    else one from ``usage``. Only the table's columns are set; the result text,
    errors and denials are never copied."""
    session_id = result.get("session_id") if isinstance(result.get("session_id"), str) else None
    if not session_id:
        raise ValidationError("client output has no session_id")
    status = 200 if not result.get("is_error", False) else None
    when = utc_now(event_time).isoformat()
    model_usage = result.get("modelUsage") if isinstance(result.get("modelUsage"), dict) else {}
    rows: list[dict] = []
    if model_usage:
        for model in sorted(model_usage):
            m = model_usage[model] if isinstance(model_usage[model], dict) else {}
            rows.append({
                "request_id": f"{session_id}:{model}", "event_time": when, "requester": requester,
                "destination_model": model,
                "input_tokens": _int(m.get("inputTokens")) + _int(m.get("cacheReadInputTokens"))
                + _int(m.get("cacheCreationInputTokens")),
                "output_tokens": _int(m.get("outputTokens")), "status_code": status, "auth_mode": None,
                "work_ref": work_ref, "coding_agent": coding_agent,
            })
    else:
        u = session_usage(result)
        rows.append({
            "request_id": session_id, "event_time": when, "requester": requester,
            "destination_model": model_hint, "input_tokens": u.all_input_tokens, "output_tokens": u.output_tokens,
            "status_code": status, "auth_mode": None, "work_ref": work_ref, "coding_agent": coding_agent,
        })
    for r in rows:
        if set(r) - set(USAGE_COLUMNS):  # pragma: no cover - guards future edits
            raise ValidationError("usage row with a field outside usage_request")
    return rows


def ingest_client_output(store, cfg: Config, sessions: list[dict], spool_path: str | Path) -> IngestReport:
    """Ingest usage from Claude Code results.

    ``sessions``: dicts with ``result`` (the parsed object), ``requester``,
    ``work_ref``, ``event_time`` and optionally ``model_hint``. The rows are
    written to ``spool_path`` (JSON lines, level-1 columns only) and ingested by
    ``ingest_usage``. Requires ``usage_source = "client_output"``."""
    if cfg.usage_source != "client_output":
        raise ConfigError(f"usage_source is {cfg.usage_source!r}; client output needs 'client_output'")
    lines: list[str] = []
    for s in sessions:
        for row in usage_rows(s["result"], requester=s["requester"], work_ref=s.get("work_ref"),
                              event_time=s["event_time"], model_hint=s.get("model_hint")):
            lines.append(json.dumps(row, sort_keys=True))
    path = Path(spool_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return ingest_usage(store, cfg, path)


__all__ = ["parse_result", "session_usage", "SessionUsage", "usage_rows", "ingest_client_output", "CODING_AGENT"]
