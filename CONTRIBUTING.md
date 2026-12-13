# Contributing

Vannus is a personal portfolio project and a finished prototype. Issues and questions are welcome; pull requests may not be merged, because the measured results are tied to the code as it was run. Report security problems as [`SECURITY.md`](SECURITY.md) describes.

## The rules the project keeps

These are the integrity rules every change has followed so far, whether a person or a coding agent made it ([`AGENTS.md`](AGENTS.md) holds the agents' version):

1. **Synthetic data only.** No real company, person, workspace URL, table name or data from anyone's workplace.
2. **No secrets in files.** Configuration comes from `vannus.toml` and environment variables; examples use placeholders.
3. **Never claim more than was run.** Maturity labels stay honest ("prototype", "emulated", "not executed"). Every number in the README traces to a file in `docs/`. A claim about an external product carries a source URL and the date it was read.
4. **Evidence is generated, not typed.** `docs/EVIDENCE.md` is written by `vannus demo` only.
5. **The contract stands.** `tests/contract/` was written apart from the code, from the design's specification. A change that needs a contract test changed is a design change, not a fix.

## Development

Needs Python 3.11 or later and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync
uv run pytest                 # every suite, offline (unit, contract, backend, databricks, estate2)
uv run vannus demo            # the loop, step by step; rewrites docs/EVIDENCE.md
git diff --exit-code docs/EVIDENCE.md   # the demo is deterministic, so this stays empty
```

CI runs the same on Linux and Windows ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)), plus `uv lock --check`. No test needs network access after `uv sync`, a Databricks workspace or a model: tests replace the Claude Code CLI and the SQL warehouse with stubs.

Measured runs with a real agent (`vannus pilot`, `vannus measure` with an `agent` client) spend model tokens on your own sign-in. Run them with `--dry-run` first.
