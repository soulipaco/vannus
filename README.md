<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/hero-dark.webp">
    <img src="docs/brand/hero-light.webp" alt="Three steps from run 1C. 1, in a Claude Code session on practice task P1, the agent calls report_gap: no approved unit for deposits.amount, whole currency units or cents is not stated; it answers 1165 where 11.65 was expected. 2, a person (an emulated domain owner) answers once: sales.deposits.amount, unit = cents; the gate replays it on a private channel, P1 moves from 1165 to 11.65, six practice tasks and both control tasks stay unchanged, and it is approved on its digest and released as rel-0005. 3, held-out task H1 in new sessions: 1205 and wrong three times before, 12.05 and right three times after, the agent citing the approved Vannus fact. Below, all 90 held-out sessions as dots: baseline 1 of 30, claims 0 of 30, answers 24 of 30." width="100%">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/lockup-dark.svg">
    <img src="docs/brand/lockup-light.svg" alt="Vannus" width="250">
  </picture>
</p>

<h3 align="center">Coding agents ask what they don't know. A person answers once. Every agent gets it right after that.</h3>
<p align="center"><em>A gated knowledge layer for coding agents on Databricks, measured with real Claude Code sessions.</em></p>

<p align="center"><a href="#quick-start"><b>Run the demo in two minutes</b></a> &nbsp;·&nbsp; <a href="#results"><b>See every measured session</b></a> &nbsp;·&nbsp; <a href="#how-it-was-built"><b>How two agents built it</b></a></p>

<p align="center">
  <a href="https://github.com/soulipaco/vannus/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/soulipaco/vannus/ci.yml?branch=main&style=flat-square&label=CI&labelColor=1e2a32" alt="CI status on Linux and Windows"></a>
  <a href="https://github.com/soulipaco/vannus/releases"><img src="https://img.shields.io/github/v/release/soulipaco/vannus?style=flat-square&label=release&color=6f8226&labelColor=1e2a32" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-6f8226?style=flat-square&labelColor=1e2a32" alt="Licence: MIT"></a>
  <a href="docs/RUN-1C.md"><img src="https://img.shields.io/badge/held--out_sessions-1%2F30_%E2%86%92_24%2F30-6f8226?style=flat-square&labelColor=1e2a32" alt="Held-out sessions passed: 1 of 30 without answers, 24 of 30 with them"></a>
  <a href="docs/EVIDENCE.md"><img src="https://img.shields.io/badge/demo-17%2F17_behaviours-6f8226?style=flat-square&labelColor=1e2a32" alt="Demo: 17 of 17 behaviours hold"></a>
  <img src="https://img.shields.io/badge/data-synthetic_only-6f8226?style=flat-square&labelColor=1e2a32" alt="Synthetic data only">
</p>

AI coding agents write SQL against company data without knowing the unwritten rules: an amount stored in cents, a table that was replaced, a fiscal year that starts in August. **Vannus** serves agents what is known about each table through one MCP server and collects what they could not settle. A person answers each question once; the answer passes automatic checks, a replay with control tasks and an approval, then becomes a versioned fact every later agent receives. On a synthetic estate with six such traps, **Claude Sonnet 5.5 passed 1 of 30 held-out sessions alone and 24 of 30 with the answers to its own questions.**

<table>
  <tr>
    <th width="33%" align="left">Executed</th>
    <th width="34%" align="left">Not executed, and it says so</th>
    <th width="33%" align="left">Not claimed</th>
  </tr>
  <tr>
    <td valign="top"><sub>153 real Claude Code sessions over four runs, with tokens counted. The loop end to end, offline, in <code>vannus demo</code>. 383 tests and CI on Linux and Windows. A trial Databricks deploy, and Claude Code routed through Unity Gateway.</sub></td>
    <td valign="top"><sub>No real person has answered a gap: the five answers came from an emulated domain owner, so 24 of 30 is an upper bound. On Databricks, <code>extract</code> was cancelled after 30 minutes and the App never started.</sub></td>
    <td valign="top"><sub>No production readiness, no result on real data, and no claim that the Unity Catalog publisher or the Genie and dashboard readers work against a live workspace.</sub></td>
  </tr>
</table>

## Quick start

Local, no credentials. Needs Python 3.11 or later and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync
uv run vannus demo
```

The demo builds the synthetic estate in an empty folder (`.vannus/demo`) and walks the loop step by step: extract, serve, harvest, propose, gate, approve, release, roll back. It checks 17 behaviours and writes [`docs/EVIDENCE.md`](docs/EVIDENCE.md); the clock is fixed, so every run, on every platform, writes the same file.

```powershell
uv run pytest            # 383 tests, offline
uv run vannus --help     # every command
```

The Databricks path (backend, bundle, App) is in [`docs/DATABRICKS.md`](docs/DATABRICKS.md). It needs a workspace and a CLI profile.

## A look inside

Real records from run 1C and real output of the demo, drawn by [`docs/brand/screens.py`](docs/brand/screens.py) from [`docs/img/run-1c-records.json`](docs/img/run-1c-records.json).

<table>
  <tr>
    <td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/look-gaps-dark.webp"><img src="docs/img/look-gaps-light.webp" alt="Four of the gaps Claude Sonnet 5.5 raised with report_gap during run 1C's practice sessions, each under its subject: no approved unit for deposits.amount, cents or whole currency units; whether dispatch_plan or dispatch_schedule is the official source of planned loads; the fiscal year start for enrolments; and which desk codes are customer desks."></picture></td>
    <td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/look-gate-dark.webp"><img src="docs/img/look-gate-light.webp" alt="The gate's replay of the fact deposits.amount unit = cents, on rel-0004 and on its candidate channel: practice task P1 moves from 1165 to 11.65, fail to pass; P2 to P7 are unchanged; control tasks C1 (61) and C2 (2) hold. The gate passed and the fact was approved on digest ff0bbc3bdc."></picture></td>
  </tr>
  <tr>
    <td align="center"><b>Agents say what they can't settle.</b> <sub>Gaps from run 1C's practice sessions, in the agent's own words.</sub></td>
    <td align="center"><b>The gate replays every fact first.</b> <sub>Practice tasks must move, control tasks must not.</sub></td>
  </tr>
  <tr>
    <td valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/look-release-dark.webp"><img src="docs/img/look-release-light.webp" alt="The knowledge repository of run 1C: git log shows the latest releases, up to rel-0005, one commit each; the fact file for deposits.amount holds its subject, predicate unit, value cents and its evidence, the answer ans-9c97331a77e47105."></picture></td>
    <td valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/look-demo-dark.webp"><img src="docs/img/look-demo-light.webp" alt="Terminal output of uv run vannus demo: ok lines for behaviours such as the gate replays with controls, the gate rejects a harmful candidate, approval binds to the digest, publish changes the next task, rollback restores and change makes facts stale, and the last line: 17 of 17 behaviours hold."></picture></td>
  </tr>
  <tr>
    <td align="center"><b>Every release is a Git commit.</b> <sub>Checked out, compared, rolled back; each fact carries its evidence.</sub></td>
    <td align="center"><b>The whole loop, offline.</b> <sub>No credentials, a fixed clock, the same evidence file every run.</sub></td>
  </tr>
</table>

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/loop-dark.svg">
    <img src="docs/img/loop-light.svg" alt="The loop in nine steps. Top row: 1 extract the catalog, metrics, Git and SQL into a typed graph; 2 serve it through four MCP tools, identity from the token; 3 the agent works, reading facts and reporting what it can't settle; 4 harvest notes, gaps, receipts and usage counts, all redacted. Bottom row, right to left: 5 signals, including a person's answer to a gap; 6 propose a frozen bundle with a SHA-256 digest; 7 gate it with checks and a replay with control tasks; 8 a person approves that exact digest; 9 release it as a Git commit, which the stable channel then serves." width="100%">
  </picture>
</p>

The four MCP tools are `search_context`, `get_asset`, `report_gap` and `submit_note`. Every free-text string is redacted before it is stored, and usage is kept at counts, models and tokens, never prompt or response content ([`docs/PRIVACY.md`](docs/PRIVACY.md)). Facts use a closed vocabulary of nine predicates, which is what lets the gate replay them deterministically. A fact whose subject changes becomes stale and stops being served at once. The full path, module by module: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Results

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/sessions-dark.svg">
    <img src="docs/img/sessions-light.svg" alt="Every held-out session of run 1C: ten tasks, H1 to H10, three sessions each in three arms, with each arm's answer. Baseline passed 1 of 30 (H7 once), claims 0 of 30, answers 24 of 30. Eight tasks moved from fail to pass: H1 to H4 and H6 to H9. H5 and H10 stayed wrong in every arm." width="100%">
  </picture>
</p>

| Run | What it tested | Result | Source |
|---|---|---|---|
| 1C, estate 2 | Six traps the data cannot reveal; 90 held-out Claude Code sessions in three arms | Baseline **1 of 30**, claims **0 of 30**, answers **24 of 30**. **8 of 10 tasks** moved from fail to pass, against a threshold of 4 fixed before the run | [`docs/RUN-1C.md`](docs/RUN-1C.md) |
| 1B, estate 1 | Learning only from what agents claimed; 36 held-out sessions | No gain: the agent solved alone every trap the data could reveal | [`docs/RUN-1B.md`](docs/RUN-1B.md) |
| Unity Gateway | Claude Code routed through a Databricks workspace on the owner's own Claude subscription | Two usage rows in `system.ai_gateway.usage` (`relayed = true`, `coding_agent = claude-code`), mapped by the harvester | [`docs/DATABRICKS.md`](docs/DATABRICKS.md) |

The lesson for a real system: agents raise the right questions (5 of the 6 traps came back as gaps), but they rarely write their findings down. Answers from a person carried the gain; the agents' own claims did not. The one-page version, with what to take into a work setting: [`docs/SUMMARY.md`](docs/SUMMARY.md). What was checked, and how: [`docs/VALIDATION.md`](docs/VALIDATION.md).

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
| **Claude&nbsp;Code**&nbsp;(Fable) | The first orchestrator: set up the harness and ran the design phase. Its design became the base of the final one |
| **Codex** | An independent second design, from which eight points went into the final one. The contract tests, written apart from the code (`tests/contract/`). Estate 2: the six traps, the answer handbook and the reference values behind the 1C result (`src/vannus/estate2/`, `tests/estate2/`). The Unity Catalog publisher, the Genie and dashboard readers and the Unity Gateway usage harvester (`tests/databricks/`) |
| **Claude&nbsp;Code**&nbsp;(Opus) | The consolidated design, the implementation of phases 1 and 2, the measurement tooling, the Databricks backend, bundle and App. After the design phase, the orchestrator: reviewed and re-ran every lane's work and made every commit |
| **Claude&nbsp;Code**&nbsp;(Sonnet&nbsp;5.5) | The agent under test in every measured run |

<details>
<summary><b>Commands, phase by phase</b></summary>

- **Serve:** `vannus serve` runs the context server over Streamable HTTP on `127.0.0.1:8765/mcp`, and `vannus bench-serve` (**emulated**) stands in for the platform's SQL tools on `:8766`. [`plugin/`](plugin/) holds the Claude Code plugin.
- **Measure:** `vannus pilot` and `vannus measure` run headless Claude Code sessions on practice and held-out tasks, with plans in [`bench/`](bench/).
- **Answer:** `vannus gap list` / `vannus gap answer` show the open gaps and record an answer: a fact, "not an issue" or "unknown", given by role, never by name. A fact answer takes the normal path: proposal, gates, approval, release.
- **Estate 2:** `--estate-set estate2` selects the second estate.
- **Databricks:** `--backend databricks`, plus the bundle in [`bundle/`](bundle/) and the App in [`app/`](app/). See [`docs/DATABRICKS.md`](docs/DATABRICKS.md).
</details>

## The stack

<p align="center">
  <a href="#how-it-was-built"><img src="https://img.shields.io/badge/built_with-Claude_Code-D97757?style=for-the-badge&logo=claude&logoColor=white&labelColor=1e2a32" alt="Built with Claude Code"></a>
  <a href="#how-it-was-built"><img src="https://img.shields.io/badge/and-Codex-10A37F?style=for-the-badge&labelColor=1e2a32" alt="and Codex"></a>
</p>

Every tool Vannus uses, and what it does here.

| | Its part in Vannus |
|---|---|
| **Made&nbsp;by&nbsp;two&nbsp;agents** | |
| ![Claude Code](https://img.shields.io/badge/Claude_Code-Opus-D97757?style=flat-square&logo=claude&logoColor=white) | The orchestrator and the implementation lane: phases 1 and 2, the measurement tooling, the Databricks backend, bundle and App; reviewed every lane and made every commit. Claude Fable ran the first, design phase. |
| ![Codex](https://img.shields.io/badge/Codex-OpenAI-10A37F?style=flat-square) | The second lane: an independent design, the contract tests, estate 2 and its traps, the Unity Catalog publisher, the Genie and dashboard readers and the Unity Gateway usage harvester. |
| **The&nbsp;agent&nbsp;under&nbsp;test** | |
| ![Claude Code](https://img.shields.io/badge/Claude_Code-Sonnet-D97757?style=flat-square&logo=claude&logoColor=white) | The agent in every measured run: 153 headless sessions, connected through the plugin in [`plugin/`](plugin/). |
| **What&nbsp;it&nbsp;runs&nbsp;on** | |
| ![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white) | The package, its command line (`vannus`) and every script. |
| ![uv](https://img.shields.io/badge/uv-DE5FE9?style=flat-square&logo=uv&logoColor=white) | Installs and runs it: `uv run vannus demo`. |
| ![MCP](https://img.shields.io/badge/MCP-Python_SDK-1e2a32?style=flat-square) | The context server's four tools, over Streamable HTTP on `127.0.0.1`. |
| ![DuckDB](https://img.shields.io/badge/DuckDB-FFF000?style=flat-square&logo=duckdb&logoColor=black) | The local store and both synthetic estates. |
| ![Git](https://img.shields.io/badge/Git-F05032?style=flat-square&logo=git&logoColor=white) | The knowledge repository: one commit per release. |
| ![Databricks](https://img.shields.io/badge/Databricks-FF3621?style=flat-square&logo=databricks&logoColor=white) | The second backend: Statement Execution API, Asset Bundles, Apps, Unity Catalog and Unity Gateway. Partly tried on a trial workspace. |
| ![GitHub Actions](https://img.shields.io/badge/GitHub_Actions-CI-2088FF?style=flat-square&logo=githubactions&logoColor=white) | Runs the tests and the demo on Linux and Windows, and checks the evidence file comes back unchanged. |

## Contributing · Licence

A personal portfolio project, closed as a prototype. Issues and questions are welcome; the integrity rules every change followed are in [`CONTRIBUTING.md`](CONTRIBUTING.md), security reports go through [`SECURITY.md`](SECURITY.md), and the history is in [`CHANGELOG.md`](CHANGELOG.md). Agents working in this repository: read [`AGENTS.md`](AGENTS.md).

Released under the [MIT licence](LICENSE); third-party notices in [`NOTICE`](NOTICE).
