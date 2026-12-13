# Vannus: instructions for every coding agent

Vannus turns governed coding-agent usage on Databricks into a self-improving knowledge layer: it collects a team's artefacts into a typed graph, serves it to agents through one MCP server, and runs a gated loop that turns what agents failed to know into approved facts. The name is the Roman winnowing fan, which separates grain from chaff.

**Maturity: prototype, phase 1 done (1a, 1b, 1c). Run 1b: no held-out gain (`docs/RUN-1B.md`). Run 1c: answers arm 24/30 against baseline 1/30, with an emulated answerer, an upper bound (`docs/RUN-1C.md`). Summary: `docs/SUMMARY.md`.** The model-free loop runs locally on a synthetic estate; the planner, the reviewer, the gap answerer, the bench server and both estates are emulated (see the README's maturity table).

## Who writes where

Two agents build phase 1a in parallel, in this one checkout:

| Path | Writer |
|---|---|
| `tests/contract/` | the test lane only |
| everything else | the implementation lane only |

The contract test treats the package as a black box, through the public interfaces of the specification it was given. If you need a change on the other side of that line, write it in your hand-off instead of making it.

## Rules

1. **Nothing leaves this computer.** No remote, no push, no package upload, no deployment, unless the owner said yes in chat for that action.
2. **Synthetic data only.** No real company, person, workspace URL, table name or data from anyone's workplace.
3. **No secrets in files.** Configuration comes from `vannus.toml` and environment variables; examples use placeholders. The Unity Catalog catalog name is always configuration, default `ai_hub`, and appears in code only in `src/vannus/config.py`.
4. **Never claim more than was run.** Maturity labels stay honest ("design", "emulated", "not executed"). A claim about an external product needs a source URL and the date it was checked.
5. **No state-changing git** (`add`, `commit`, `checkout`, `stash`, `reset`, branches). The owner's coordinating session reviews and commits.

## Working on the code

- `uv sync`, then `uv run pytest tests/unit` (no network needed after the first sync) and `uv run vannus demo`.
- The specification is §7 of the coordinating repository's `design/DESIGN.md`. Names, arguments, return shapes, errors and ids in §7.5–§7.8 are a contract with `tests/contract/`; do not change them without a design decision.
- The planner (`src/vannus/client/planner.py`) stays pure: it imports nothing from `vannus`, never sees `expected` or `depends_on`, and never branches on `task_id`. A unit test checks this.
- Never run `vannus pilot`, or `vannus measure` with a plan whose `client` is `agent`, without `--dry-run`, or start `claude` in a test, unless the owner approved that run with a named model. Tests replace the CLI with a stub.
- `docs/EVIDENCE.md` is written by `vannus demo` only; never edit numbers in it by hand. `docs/PRIVACY.md` must list every table of the DDL (a unit test checks this).
