# Vannus: instructions for every coding agent

Vannus turns governed coding-agent usage on Databricks into a self-improving knowledge layer: it collects a team's artefacts into a typed graph, serves it to agents through one MCP server, and runs a gated loop that turns what agents failed to know into approved facts. The name is the Roman winnowing fan, which separates grain from chaff.

**Maturity: design.** Nothing is built yet. Phase 1a (a model-free contract test of the loop on a synthetic estate) is next.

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
