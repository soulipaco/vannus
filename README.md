<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/banner-dark.svg">
  <img alt="Vannus banner: three questions an agent could not settle are answered once, become an approved fact, and every later agent gets it right; held-out sessions passed went from 1 of 30 to 24 of 30 in a synthetic test." src="docs/brand/banner-light.svg" width="100%">
</picture>

<h3 align="center">Coding agents ask about what they don't know; a person answers once; every agent gets it right after that.</h3>
<p align="center"><i>A gated knowledge layer for coding agents on Databricks, measured with real Claude Code sessions.</i></p>

<p align="center">
  <a href="#quick-start"><b>Run the demo</b></a> ·
  <a href="#results"><b>See the evidence</b></a>
</p>

<p align="center">
  <a href="https://github.com/soulipaco/vannus/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/soulipaco/vannus/ci.yml?branch=main&style=flat-square&labelColor=1e2a32&label=CI"></a>
  <a href="LICENSE"><img alt="Licence: MIT" src="https://img.shields.io/badge/licence-MIT-1f5f8b?style=flat-square&labelColor=1e2a32"></a>
  <img alt="Status: prototype, v0.1.0" src="https://img.shields.io/badge/status-prototype_v0.1.0-1f5f8b?style=flat-square&labelColor=1e2a32">
  <img alt="383 offline tests" src="https://img.shields.io/badge/tests-383_offline-1f5f8b?style=flat-square&labelColor=1e2a32&logo=python&logoColor=white">
  <img alt="Held-out sessions passed: 24 of 30 with answers, 1 of 30 without" src="https://img.shields.io/badge/held--out-1%2F30_%E2%86%92_24%2F30-1f5f8b?style=flat-square&labelColor=1e2a32">
  <img alt="Databricks: prototype, partly tried" src="https://img.shields.io/badge/Databricks-partly_tried-1f5f8b?style=flat-square&labelColor=1e2a32&logo=databricks&logoColor=white">
</p>

AI coding agents write SQL against company data without knowing the unwritten rules: an amount stored in cents, a table that was replaced, a fiscal year that starts in August. Vannus serves agents what is known about each table through one MCP server and collects what they could not settle. A person answers each question once. The answer passes automatic checks and an approval, then becomes a versioned fact that every later agent receives. On a synthetic estate with six such traps, **Claude Sonnet 5.5 passed 1 of 30 held-out sessions alone and 24 of 30 with the answers to its own questions.** That is a best case: the answerer knew the right answers.

## Quick start

Local, no credentials. Needs Python 3.11 or later and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync
uv run vannus demo
```

The demo builds the synthetic estate in an empty folder (`.vannus/demo`) and walks through the loop step by step: extract, serve, harvest, propose, gate, approve, release, roll back. It checks each step and writes [`docs/EVIDENCE.md`](docs/EVIDENCE.md). The clock is fixed, so a second run writes the same file.

```powershell
uv run pytest                 # every suite, offline
uv run vannus --help          # every command
```

The Databricks path (backend, bundle, App) is in [`docs/DATABRICKS.md`](docs/DATABRICKS.md). It needs a workspace and a CLI profile. Configuration comes from `vannus.toml` ([`vannus.example.toml`](vannus.example.toml)) or environment variables; the Unity Catalog catalog name is configurable, default `ai_hub`.

## A look inside

Four steps of the demo, as `uv run vannus demo` prints them (excerpts, lines wrapped). P1–P5 are practice tasks; C1 is a control task whose answer must not change. All 17 checks: [`docs/EVIDENCE.md`](docs/EVIDENCE.md).

<table>
<tr>
<td width="50%" valign="top">

<b>The gate replays the fact before anyone sees it</b><br>
<sub>Tasks are re-run with the candidate fact; P4 moves to the right answer, the control stays put.</sub>

<pre>[ok] behaviour 7: the gate replays with controls
  eval-db263a144a7d: P4 3600 -> 1800, C1 4,
  gate tasks C1, P1, P2, P3, P4, P5</pre>

</td>
<td width="50%" valign="top">

<b>A harmful fact is stopped</b><br>
<sub>The same fact without its metric qualifier would change the control's answer, so the gate rejects it.</sub>

<pre>   the T4 fact without its metric qualifier
[ok] behaviour 8: the gate rejects a harmful candidate
  reasons ['control_changed']; C1 would return 2</pre>

</td>
</tr>
<tr>
<td width="50%" valign="top">

<b>Approval is bound to the exact content</b><br>
<sub>An approval names the proposal's digest; a wrong digest records nothing, and a revised proposal needs a new approval.</sub>

<pre>[ok] behaviour 10: approval binds to the digest
  wrong digest -> DigestMismatch, 0 decisions recorded;
  approve, revise, publish -> NotApproved</pre>

</td>
<td width="50%" valign="top">

<b>Every release can be rolled back</b><br>
<sub>Releases are commits in a knowledge repository; rolling back restores the earlier answers exactly.</sub>

<pre>   roll back to rel-0001 (T5 only)
[ok] behaviour 16: rollback restores
  rel-0003 equals rel-0001: P4 = 3600, P5 = 7
   rolled forward again: rel-0004 equals rel-0002</pre>

</td>
</tr>
</table>

## How it works

```mermaid
flowchart LR
  A[Agent asks the<br/>context server] -->|gets the facts<br/>it may see| B[Agent answers<br/>the task]
  A -->|cannot settle it| C[Gap recorded]
  C --> D[A person answers<br/>once, by role]
  D --> E[Automatic gates<br/>and a replay]
  E --> F[Approval bound<br/>to the proposal's digest]
  F --> G[New release<br/>of facts]
  G --> A
```

1. **Extract.** The estate's catalog, metric contracts, Git repository and SQL lineage become a typed graph of observed nodes and edges.
2. **Serve.** Four MCP tools: `search_context`, `get_asset`, `report_gap`, `submit_note`. Identity comes from the token, and every free-text string is redacted before it is stored.
3. **Harvest.** Checks, reviews, notes, and usage at level 1: counts, models and tokens, never prompt or response content.
4. **Loop.** Signals become proposals: frozen bundles with a content digest. Each proposal passes automatic checks and a replay with negative controls, then a human approval tied to that digest. It is released as a commit in a knowledge repository, which can be rolled back, stopped and verified.
5. **Publish.** Approved facts go to Unity Catalog as table and column comments and tags (adapter built, tried offline only).

## Results

| Run | What it tested | Result | Source |
|---|---|---|---|
| 1C, estate 2 | Six traps the data cannot reveal; 90 held-out Claude Code sessions in three arms | Baseline **1 of 30**, claims **0 of 30**, answers **24 of 30**. **8 of 10 tasks** moved from fail to pass, against a threshold of 4 fixed before the run | [`docs/RUN-1C.md`](docs/RUN-1C.md) |
| 1B, estate 1 | Learning only from what agents claimed; 36 held-out sessions | No gain: the agent solved alone every trap the data could reveal | [`docs/RUN-1B.md`](docs/RUN-1B.md) |
| Unity Gateway | Claude Code routed through a Databricks workspace on the owner's own Claude subscription | Two usage rows in `system.ai_gateway.usage` (`relayed = true`, `coding_agent = claude-code`), mapped by the harvester | [`docs/DATABRICKS.md`](docs/DATABRICKS.md) |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/run-1c-dark.svg">
  <img alt="Bar chart of run 1C: held-out sessions passed out of 30 were 1 for the baseline, 0 for the claims arm and 24 for the answers arm, with Claude Sonnet 5.5 on a synthetic estate." src="docs/img/run-1c-light.svg" width="80%">
</picture>

The lesson for a real system: agents raise the right questions (5 of the 6 traps came back as gaps), but they rarely write their findings down. Answers from a person carried the gain; the agents' own claims did not. The one-page version, with what to take into a work setting: [`docs/SUMMARY.md`](docs/SUMMARY.md).

## Honest by design

- **Synthetic only.** Both estates, all tokens and all people are made up. No real catalog, company or person is involved.
- **The 24 of 30 is an upper bound.** The five answers came from the orchestrating agent reading the answer handbook, standing in for a domain owner. No real person has answered a gap yet.
- **One model, one client version.** Claude Sonnet 5.5 in Claude Code 2.1.346. The reviewer in the runs is scripted and labelled as such.
- **Databricks is partly tried.** On a 14-day trial workspace (GCP), on 2026-12-13:
  - **worked:** the Claude Code to Unity Gateway route on the owner's subscription, and the usage rows it produced;
  - **ran:** the bundle deployed after three fixes, and the estate build and `init` ran on serverless jobs;
  - **did not finish:**
    - `extract` found 384 nodes against about 46 locally and sends one statement per row, so it was cancelled after 30 minutes;
    - the harvest job accepted 0 rows (not investigated);
    - the App was deployed but never started.

  The trial was cleaned afterwards.
- **Not claimed:** any production readiness, any result on real data, or that the Unity Catalog publisher and the Genie and dashboard readers work against a live workspace. They are tested offline only.

<details>
<summary><b>Maturity, part by part</b></summary>

| Part | Status | Note |
|---|---|---|
| Store, extraction, context server, harvest, loop, CLI | prototype | Runs locally on DuckDB; tested |
| Estates 1 and 2 | **emulated** | Synthetic, hand-specified, with planted traps |
| Planner (deterministic client) | **emulated** | Model-free; used by the gates' replays. Real agents are measured separately |
| Reviewer | **emulated** | Scripted in runs and the demo; a person approves through `vannus review` |
| MCP transport | prototype | Streamable HTTP on localhost; used by Claude Code 2.1.346 |
| Note preview in the client | executed by the owner | [`docs/NOTE_PREVIEW.md`](docs/NOTE_PREVIEW.md) |
| Measurement with a real agent | executed | [`docs/RUN-1B.md`](docs/RUN-1B.md), [`docs/HEADROOM-1C.md`](docs/HEADROOM-1C.md), [`docs/RUN-1C.md`](docs/RUN-1C.md) |
| Gap answering (`vannus gap`) | executed with an emulated answerer | Five answers in run 1C |
| Databricks backend, bundle, App | prototype, partly tried | [`docs/DATABRICKS.md`](docs/DATABRICKS.md) |
| Unity Catalog publisher, Genie and dashboard readers | prototype | Offline tests with synthetic fixtures |
| Unity Gateway usage harvester | prototype | Projection checked on two live rows |

What is stored and how it is guarded: [`docs/PRIVACY.md`](docs/PRIVACY.md).
</details>

## How it was built

Two coding agents from two vendors built Vannus in one repository, each in its own lane, coordinated by an orchestrating agent from a separate, private harness repository. That repository holds the design and decision record. Every lane's work was reviewed and re-run by the orchestrator before it was committed.

| Agent | Built |
|---|---|
| **Codex** (GPT-6.3-Astra) | An independent second design, from which eight points went into the final one. The contract tests, written apart from the code (`tests/contract/`). Estate 2: the six traps, the answer handbook and the reference values behind the 1C result (`src/vannus/estate2/`, `tests/estate2/`). The Unity Catalog publisher, the Genie and dashboard readers and the Unity Gateway usage harvester (`tests/databricks/`) |
| **Claude Code** (Claude Fable 5.2, Opus 5.5) | The first design, which became the base. The implementation of phase 1 and the measurement tooling. The Databricks backend, bundle and App. The orchestration and review |
| **Claude Sonnet 5.5** | The agent under test in every measured run |

<details>
<summary><b>Commands, phase by phase</b></summary>

- **Serve:** `vannus serve` runs the context server over Streamable HTTP on `127.0.0.1:8765/mcp`, and `vannus bench-serve` (**emulated**) stands in for the platform's SQL tools on `:8766`. [`plugin/`](plugin/) holds the Claude Code plugin.
- **Measure:** `vannus pilot` and `vannus measure` run headless Claude Code sessions on practice and held-out tasks, with plans in [`bench/`](bench/).
- **Answer:** `vannus gap list` / `vannus gap answer` show the open gaps and record an answer: a fact, "not an issue" or "unknown", given by role, never by name. A fact answer takes the normal path: proposal, gates, approval, release.
- **Estate 2:** `--estate-set estate2` selects the second estate.
- **Databricks:** `--backend databricks`, plus the bundle in [`bundle/`](bundle/) and the App in [`app/`](app/). See [`docs/DATABRICKS.md`](docs/DATABRICKS.md).
</details>

## The stack

| | Part in the project |
|---|---|
| ![Python](https://img.shields.io/badge/Python-1e2a32?style=flat-square&logo=python&logoColor=white) | Everything; managed with uv |
| ![DuckDB](https://img.shields.io/badge/DuckDB-1e2a32?style=flat-square&logo=duckdb&logoColor=white) | Local store and estates |
| ![MCP](https://img.shields.io/badge/MCP-1e2a32?style=flat-square) | The context server's protocol (MCP Python SDK) |
| ![Codex](https://img.shields.io/badge/Codex_(GPT--6.3--Astra)-1e2a32?style=flat-square) | Builder: second design, contract tests, estate 2 and its traps, the Databricks publisher, readers and usage harvester |
| ![Claude](https://img.shields.io/badge/Claude_Code-1e2a32?style=flat-square&logo=claude&logoColor=white) | Builder: base design, phase 1 implementation, Databricks backend, bundle and App, orchestration and review. Also the agent under test in the measured runs (Claude Sonnet 5.5) |
| ![Databricks](https://img.shields.io/badge/Databricks-1e2a32?style=flat-square&logo=databricks&logoColor=white) | Statement Execution API, Asset Bundles, Apps, Unity Catalog, Unity Gateway |

## Contributing · Licence

A personal portfolio project, closed as a prototype. Issues and questions are welcome; the integrity rules every change followed are in [`CONTRIBUTING.md`](CONTRIBUTING.md), security reports go through [`SECURITY.md`](SECURITY.md), and the history is in [`CHANGELOG.md`](CHANGELOG.md). Agents working in this repository: read [`AGENTS.md`](AGENTS.md).

Released under the [MIT licence](LICENSE); third-party notices in [`NOTICE`](NOTICE).
