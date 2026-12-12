# Vannus

A self-improving knowledge layer on top of governed coding-agent usage on Databricks. Vannus collects a team's artefacts into a typed graph, serves it to coding agents through one MCP server, and runs a gated loop that turns what agents failed to know into approved, versioned facts. The name is the Roman winnowing fan, which separates grain from chaff. Personal portfolio project; all data is synthetic.

**Maturity: prototype, phase 1a.** The loop runs end to end on a laptop, on a synthetic estate with planted traps, with a deterministic model-free client. No real agent, workspace or person is involved yet. Agents working in this repository: read [`AGENTS.md`](AGENTS.md).

## What phase 1a does

1. **Estate and extraction.** A small DuckDB estate (`sales`, `finance`, `inventory`) with five planted traps: an amount stored in cents, a deprecated dimension, a non-unique join key, a join that fans out, soft-deleted rows. Extractors read its catalog, metric contracts, Git repository and SQL lineage into observed `node`/`edge` rows.
2. **Context server.** Four tools, transport-free in process and over MCP: `search_context`, `get_asset`, `report_gap`, `submit_note`. Identity comes from the token; denied and absent look the same; every call is logged pseudonymously; every free-text string is redacted before storage.
3. **Harvest.** Typed receipts from checks and reviews, structured notes, usage metadata at level 1 (no content). Everything links only through issued work refs.
4. **Loop.** Signals → proposals (frozen bundles with a digest) → gate (automatic checks plus a replay with negative controls) → human approval bound to the digest → release (a commit in a local knowledge repository) → rollback, stop, verify, measure.
5. **Deterministic client.** A pure planner turns a task and the served facts into SQL. The same benchmark tasks fail on the observed-only release and pass once the right facts are approved.

The specification is `design/DESIGN.md` §7 in the coordinating repository; this repository implements it.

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
| Usage source | emulated | Fixture files; the gateway's usage table is phase 2 |
| MCP transport | built, not exercised | `vannus serve` (Streamable HTTP on localhost); the per-note preview flag is tested in phase 1b |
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
  ontology/   type registry, verify
  harvest/    work refs, receipts, usage, notes, redaction
  loop/       signals, proposer, bundle, gate, review, release, measure
  server/     tools (transport-free), auth, MCP app
  client/     planner (pure), runner
  bench/      tasks.yml, plan example, reference SQL
  publish/    adapter interface
tests/unit/       implementation lane
tests/contract/   contract test, written separately from the specification
docs/             PRIVACY.md, EVIDENCE.md
plugin/           Claude Code plugin (phase 1b; placeholder)
```
