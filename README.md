# Vannus

A self-improving knowledge layer on top of governed coding-agent usage on Databricks. Vannus collects a team's artefacts into a typed graph, serves it to coding agents through one MCP server, and runs a gated loop that turns what agents failed to know into approved, versioned facts. The name is the Roman winnowing fan, which separates grain from chaff. Personal portfolio project; all data is synthetic.

**Maturity: prototype, phase 1a; phase 1b pilot run with a model (5 sessions, [`docs/PILOT.md`](docs/PILOT.md)); full run executed (41 sessions, [`docs/RUN-1B.md`](docs/RUN-1B.md)): no held-out gain on this estate.** The loop runs end to end on a laptop, on a synthetic estate with planted traps, with a deterministic model-free client. The pieces a real agent needs (HTTP server, bench server, plugin, usage from client output, pilot runner, measurement with an agent) exist and are tested with the MCP SDK's client and with a stub in place of the agent. Five pilot sessions and a full measured run (5 practice, 36 held-out sessions, Sonnet 5.5) have run with a real model. The loop published three correct facts and no false ones, but both arms passed 15 of 18 held-out sessions: gain 0 against a threshold of 2. No real workspace or person is involved. Agents working in this repository: read [`AGENTS.md`](AGENTS.md).

## What phase 1a does

1. **Estate and extraction.** A small DuckDB estate (`sales`, `finance`, `inventory`) with five planted traps: an amount stored in cents, a deprecated dimension, a non-unique join key, a join that fans out, soft-deleted rows. Extractors read its catalog, metric contracts, Git repository and SQL lineage into observed `node`/`edge` rows.
2. **Context server.** Four tools, transport-free in process and over MCP: `search_context`, `get_asset`, `report_gap`, `submit_note`. Identity comes from the token; denied and absent look the same; every call is logged pseudonymously; every free-text string is redacted before storage.
3. **Harvest.** Typed receipts from checks and reviews, structured notes, usage metadata at level 1 (no content). Everything links only through issued work refs.
4. **Loop.** Signals → proposals (frozen bundles with a digest) → gate (automatic checks plus a replay with negative controls) → human approval bound to the digest → release (a commit in a local knowledge repository) → rollback, stop, verify, measure.
5. **Deterministic client.** A pure planner turns a task and the served facts into SQL. The same benchmark tasks fail on the observed-only release and pass once the right facts are approved.

The specification is `design/DESIGN.md` §7 in the coordinating repository; this repository implements it.

## Phase 1b pieces

- **`vannus serve`**: the context server over Streamable HTTP on `127.0.0.1:8765/mcp`. The bearer token goes in the `Authorization` header. With `note_preview = "client_prompt"`, the listing of `submit_note` carries `_meta["anthropic/requiresUserInteraction"] = true`. `--release <id>` pins the release it serves (an operator option for a measurement's baseline arm); no tool argument can choose one.
- **Claim shapes**: `submit_note` checks each claim against its predicate's shape with the validator the gate uses, and returns a malformed claim with reason `invalid_shape` and a hint (`vannus/ontology/shapes.py`).
- **`vannus bench-serve`** (**emulated**), on `127.0.0.1:8766/mcp`, with two tools:
  - `run_sql`: one read-only `SELECT` on a private copy of the estate tables the caller may see, with rows capped;
  - `submit_answer`: records a task's number for scoring.

  It stands in for the platform's SQL tools; the context server never runs SQL.
- **`plugin/`**: `.mcp.json` for both servers (token from `VANNUS_TOKEN`) and `skills/vannus/SKILL.md`.
- **`vannus ingest client-output`**: token counts from `claude -p --output-format json` into `usage_request`, level-1 columns only (`usage_source = "client_output"`).
- **`vannus pilot --tasks P1,P4 --model <id> [--dry-run]`**: one isolated headless Claude Code session per practice task (at most five) against both servers. It writes one JSON line per session. `--dry-run` prints the commands and prompts and runs nothing.
- **`vannus measure --plan FILE --model <id> [--dry-run]`** for a plan with `client = "agent"`: headless sessions on held-out tasks in two arms, against a context server pinned to the genesis release and one pinned to `stable`, `runs_per_task` times each. The plan's discipline is the deterministic client's (`PlanMissing`, `PlanChanged`, `HeldOutConsumed`). `--dry-run` prints every planned session and the total. The draft plan for the full run is [`bench/plan.full.toml`](bench/plan.full.toml).
- **[`docs/NOTE_PREVIEW.md`](docs/NOTE_PREVIEW.md)**: the owner's procedure for the note-preview test.

## Run it

Needs Python ≥ 3.11 and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync
uv run vannus demo
```

The demo runs behaviours 2–18 of the specification as one narrated sequence in an empty directory (default `.vannus/demo`), checks each one and writes [`docs/EVIDENCE.md`](docs/EVIDENCE.md). It uses a fixed clock, so a second run writes the same file. Other commands:

```powershell
uv run pytest tests/unit
uv run vannus --help
```

Configuration is `vannus.toml` (see [`vannus.example.toml`](vannus.example.toml)); the Unity Catalog catalog name is configuration, default `ai_hub`, environment variable `VANNUS_CATALOG`.

## Maturity

| Part | Status | Note |
|---|---|---|
| Store, extraction, context server, harvest ingestion, loop, CLI | prototype | Runs locally on DuckDB; unit-tested |
| Estate | **emulated** | Synthetic, hand-specified, with planted traps; no real catalog |
| Planner (client) | **emulated** | Deterministic and model-free; stands in for a coding agent until phase 1b |
| Reviewer | **emulated** | The demo approves as a script; a person approves through `vannus review` |
| Usage source | emulated | Fixture files, or the client's own output in phase 1b; the gateway's usage table is phase 2 |
| MCP transport | prototype | `vannus serve` (Streamable HTTP on localhost), tested over HTTP with the MCP SDK's client; used by Claude Code 2.1.346 in the pilot |
| Note preview in the client | executed by the owner | `docs/NOTE_PREVIEW.md`: full claim shown on every call in manual mode; no prompt seen in auto mode |
| Bench server | **emulated** | Stands in for the platform's SQL tools |
| Usage from client output | prototype | Parser written against the documented result fields; the fields were present in the pilot's five sessions (Claude Code 2.1.346) |
| Plugin, pilot runner | prototype, **pilot run** | Five sessions with a real model on practice tasks (`docs/PILOT.md`) |
| Measurement with an agent (`vannus measure`, `client = "agent"`) | executed once | `docs/RUN-1B.md`: 36 held-out sessions, one model, emulated reviewer |
| Publisher adapters (Unity Catalog, Genie) | design | Interface only (`vannus/publish/base.py`) |
| Databricks backend | not built | Phase 2 |

Results are in [`docs/EVIDENCE.md`](docs/EVIDENCE.md); what is stored and how it is guarded is in [`docs/PRIVACY.md`](docs/PRIVACY.md).

## Layout

```text
src/vannus/
  config.py errors.py store.py cli.py demo.py
  sql/        DDL templated with {catalog}
  estate/     synthetic estate, metric contracts, traps, grants, principals, builder
  extract/    catalog, SQL lineage, Git extractors
  ontology/   type registry, verify, claim shapes
  harvest/    work refs, receipts, usage, notes, redaction
  loop/       signals, proposer, bundle, gate, review, release, measure
  server/     tools (transport-free), auth, MCP app
  client/     planner (pure), runner
  bench/      tasks.yml (with plain-language questions), plan example, reference SQL, bench server (emulated)
  pilot.py    the phase-1b pilot runner
  agent_measure.py  measurement with a real agent (two arms, operator-pinned releases)
  publish/    adapter interface
tests/unit/       implementation lane
tests/contract/   contract test, written separately from the specification
docs/             PRIVACY.md, EVIDENCE.md, NOTE_PREVIEW.md
plugin/           Claude Code plugin (phase 1b): .mcp.json, skills/vannus/SKILL.md
bench/            plan.full.toml, the draft plan of the full measured run
```
