# Validation record

What was checked, with which command, what came out, and what was **not** checked. For the design, see [`ARCHITECTURE.md`](ARCHITECTURE.md); for the results in one page, [`SUMMARY.md`](SUMMARY.md).

## Offline checks (anyone can repeat them)

| Check | Command | Outcome | Where it last ran |
|---|---|---|---|
| Every test suite | `uv run pytest` | **383 passed**: unit 220, contract 26, backend 79, databricks 35, estate2 23 | Windows 11, Python 3.12, 2026-12-13; CI on Linux (Python 3.11 and 3.12) and Windows (3.12), commit `e80ac26` ([CI](https://github.com/soulipaco/vannus/actions/workflows/ci.yml)) |
| The loop end to end | `uv run vannus demo` | **17 of 17 behaviours hold**; writes [`EVIDENCE.md`](EVIDENCE.md) | Same machines, every CI run |
| The demo is deterministic | `uv run vannus demo` then `git diff --exit-code docs/EVIDENCE.md` | No difference: the same release commit ids on Linux and Windows and on LF and CRLF checkouts | Every CI run since commit `e81a5a1`. The first Linux run found a difference, fixed in that commit (the knowledge repository's README was written with the platform's line ending) |
| Static check | `uvx ruff check --isolated --select E9,F .` | No syntax errors, undefined or unused names | Every CI run |
| The lock file is current | `uv sync --locked` | Passes | Every CI run |
| A clean checkout | `git -c core.autocrlf=false clone`, `uv sync`, `uv run vannus demo` | 17 of 17; same evidence | 2026-12-13, before the first public release |

The contract tests (`tests/contract/`) were written by a different agent (Codex) from the design's specification, apart from the code, and passed 26 of 26 at their first run against it. Tests replace the Claude Code CLI and the SQL warehouse with stubs, so none of them needs a network, a workspace or a model.

## Measured runs with a real agent

Claude Sonnet 5.5 in Claude Code 2.1.346, headless, against the local context server and the emulated SQL bench server. Each run was approved by the owner in chat with its model, limits and pass threshold before it started. Figures in each report were checked against that run's `sessions.jsonl` by the orchestrating agent.

| Run | Sessions | What it measured | Outcome | Report |
|---|---|---|---|---|
| Pilot | 5 | Token cost and the end-to-end pipeline | Pipeline works; cost sized for the full run | [`PILOT.md`](PILOT.md) |
| 1B | 41 (5 practice, 36 held-out) | Learning from what agents claim | 3 correct facts learned; no held-out gain (15 of 18 in both arms) | [`RUN-1B.md`](RUN-1B.md) |
| Headroom | 10 | Estate 2, baseline only | 1 of 10 tasks passed; 5 of 6 traps raised as gaps | [`HEADROOM-1C.md`](HEADROOM-1C.md) |
| 1C | 97 (7 practice, 90 held-out) | Answered gaps against claims and baseline | Baseline 1 of 30, claims 0 of 30, answers 24 of 30; 8 of 10 tasks moved fail → pass against a threshold of 4 fixed before the run | [`RUN-1C.md`](RUN-1C.md) |

153 sessions in all. For runs 1B and 1C, the pass threshold (`min_gain`) and the number of runs per task were fixed in the plan (`bench/`) before the practice phase.

**The pictures in the README** are drawn by [`brand/screens.py`](brand/screens.py) from [`img/run-1c-records.json`](img/run-1c-records.json), which [`brand/extract_records.py`](brand/extract_records.py) copied from the run-1C records. Every value in them is also in `RUN-1C.md`.

## On Databricks

| Check | Outcome | Record |
|---|---|---|
| `databricks bundle validate` for both targets (CLI v1.30.0) | `Validation OK!` | [`DATABRICKS.md`](DATABRICKS.md), "What was run against the workspaces" |
| Deploy to a 14-day trial workspace | Deployed after three fixes; estate load and `init` ran on serverless jobs; `extract` cancelled after 30 minutes; harvest accepted 0 rows; the App never started | [`DATABRICKS.md`](DATABRICKS.md), "Trial run" |
| Claude Code through Unity Gateway on the owner's subscription | Worked; two rows in `system.ai_gateway.usage`, mapped by the harvester | same |
| Unity Catalog publisher, Genie and dashboard readers | Offline tests with synthetic fixtures only | `tests/databricks/` |

## Repository hygiene before publication (2026-12-13)

- Every commit was searched (`git log --all -S`) for local paths, e-mail providers, Databricks hosts, workspace ids, token prefixes and the names of private repositories. Nothing was found apart from the synthetic test tokens the redactor tests use.
- `vannus.toml`, the run records (`.vannus/`) and the Databricks wheel are git-ignored.

## Not validated

- **No real person has answered a gap.** The five answers in run 1C came from the orchestrating agent reading the answer handbook, standing in for a domain owner. The 24 of 30 is an upper bound.
- **One model and one client version.** No other model or agent was measured.
- **No real data.** Both estates are synthetic, hand-specified, with planted traps.
- **The reviewer** in the measured runs was scripted (`auto_after_gates`, labelled emulated).
- **On Databricks:** `extract` at workspace scale, the harvest job, the App, the publisher and the readers against a live workspace, and concurrent writers (transactions there are not atomic).
- **The auto-mode note preview**: in Claude Code's auto mode no preview prompt was seen ([`NOTE_PREVIEW.md`](NOTE_PREVIEW.md)).
