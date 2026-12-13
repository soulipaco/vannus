# Vannus: instructions for every coding agent

Vannus turns governed coding-agent usage on Databricks into a self-improving knowledge layer: it collects a team's artefacts into a typed graph, serves it to agents through one MCP server, and runs a gated loop that turns what agents failed to know into approved facts. The name is the Roman winnowing fan, which separates grain from chaff.

**Maturity: prototype, closed as it stands (v0.1.0).** Phase 1 is done (1a, 1b, 1c). Run 1B: no held-out gain ([`docs/RUN-1B.md`](docs/RUN-1B.md)). Run 1C: answers arm 24/30 against baseline 1/30, with an emulated answerer, an upper bound ([`docs/RUN-1C.md`](docs/RUN-1C.md)). Phase 2 (Databricks) is built, tested offline and partly run on a trial workspace ([`docs/DATABRICKS.md`](docs/DATABRICKS.md)). Summary: [`docs/SUMMARY.md`](docs/SUMMARY.md). The planner, the reviewer, the gap answerer, the bench server and both estates are emulated (see the README's maturity table).

This file is public on purpose: the project was built by coding agents, and these are the rules they worked under.

## How it was built

Agents from two vendors worked in this one repository, each in its own lane, coordinated by an orchestrating agent from a separate, private repository that holds the design and the decision record. The orchestrator reviewed and re-ran every lane's work and made every commit. In each task, one lane owned a fixed set of paths:

| Path | Written by |
|---|---|
| `tests/contract/` | the test lane (Codex), apart from the code, from the design's specification |
| `src/vannus/estate2/`, `tests/estate2/` | Codex (estate 2, its traps and reference values) |
| `src/vannus/publish/uc.py`, `src/vannus/extract/genie.py`, `src/vannus/extract/dashboard.py`, `src/vannus/harvest/gateway_usage.py`, `tests/databricks/` | Codex (phase 2 adapters) |
| everything else | the implementation lane (Claude Code) |

If a change is needed on the other side of a line, write it in your hand-off instead of making it.

## Rules

1. **Nothing leaves this computer without the owner's yes in chat**, given for that action: push, package upload, deployment, any call that changes a workspace.
2. **Synthetic data only.** No real company, person, workspace URL, table name or data from anyone's workplace.
3. **No secrets in files.** Configuration comes from `vannus.toml` and environment variables; examples use placeholders. The Unity Catalog catalog name is always configuration, default `ai_hub`, and appears in code only in `src/vannus/config.py`.
4. **Never claim more than was run.** Maturity labels stay honest ("prototype", "emulated", "not executed"). Every number in the README traces to a file in `docs/`. A claim about an external product needs a source URL and the date it was checked.
5. **Commits are the owner's or the orchestrator's.** A lane agent does no state-changing git (`add`, `commit`, `checkout`, `stash`, `reset`, branches).

## Working on the code

- `uv sync`, then `uv run pytest` (no network needed after the first sync) and `uv run vannus demo`. CI runs the same ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)).
- Names, arguments, return shapes, errors and ids of the public interfaces are a contract with `tests/contract/`; do not change them without a design decision.
- The planner (`src/vannus/client/planner.py`) stays pure: it imports nothing from `vannus`, never sees `expected` or `depends_on`, and never branches on `task_id`. A unit test checks this.
- Never run `vannus pilot`, or `vannus measure` with a plan whose `client` is `agent`, without `--dry-run`, or start `claude` in a test, unless the owner approved that run with a named model. Tests replace the CLI with a stub.
- `docs/EVIDENCE.md` is written by `vannus demo` only; never edit numbers in it by hand. CI fails if a fresh demo run changes it. `docs/PRIVACY.md` must list every table of the DDL (a unit test checks this).
