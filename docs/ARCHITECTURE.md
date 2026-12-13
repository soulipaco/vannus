# Architecture

How Vannus is put together: the planes it stores, the path a fact takes from an agent's question to every later agent, and where each step lives in `src/vannus/`. For what was measured, see [`SUMMARY.md`](SUMMARY.md); for what was checked and how, [`VALIDATION.md`](VALIDATION.md).

**Maturity: prototype.** Everything below runs locally on DuckDB with a synthetic estate. The Databricks backend is built and tested offline, and was run in part on a trial workspace ([`DATABRICKS.md`](DATABRICKS.md)).

## The whole loop

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="img/loop-dark.svg">
    <img src="img/loop-light.svg" alt="The loop in nine steps: extract, serve, the agent works, harvest; then signal, propose, gate, approve, release, and the stable channel serves the new release." width="100%">
  </picture>
</p>

## The four planes

Each plane is a schema in one catalog (`{catalog}`, default `ai_hub`). The DDL is in [`src/vannus/sql/`](../src/vannus/sql/); [`PRIVACY.md`](PRIVACY.md) lists every column and what guards it.

| Schema | Holds | Who may read it |
|---|---|---|
| `ontology` | A typed graph: `node`, `edge`, `evidence`, `type_registry`. Observed rows come from extraction; asserted rows are facts | Everyone, through the context server's access rules |
| `harvest` | `note`, `receipt`, `context_call`, `usage_daily`, `level_policy`. No column names a person | Analysts of the loop |
| `harvest_restricted` | `usage_request` and `work`: the only tables that link a work reference to a principal | A security track, few readers |
| `loop` | `signal`, `proposal`, `decision`, `release`, `release_item`, `channel`, `stop`, `eval_case`, `measure_plan`, `gap_answer`, `heldout_use`, `effect` | The loop and its reviewers |

The synthetic estate is a second catalog (`{estate}`, default `estate`), built from [`src/vannus/estate/`](../src/vannus/estate/) or [`src/vannus/estate2/`](../src/vannus/estate2/) with planted traps.

## The path of a fact

| Step | What happens | Code |
|---|---|---|
| **1. Extract** | The estate's information schema, metric contracts, Git repository and parsed SQL lineage become observed nodes and edges, each with its evidence. A second run adds nothing | `extract/` (`catalog`, `git_repo`, `lineage_sql`; phase 2: `genie`, `dashboard`) |
| **2. Serve** | `search_context`, `get_asset`, `report_gap`, `submit_note`. Identity comes from the bearer token, never an argument. A denied asset and an absent one get the same answer. Clients always read the `stable` channel, and each request answers from one release | `server/tools.py`, `server/auth.py`, `server/mcp_app.py` (Streamable HTTP) |
| **3. Harvest** | Notes and gaps from the tools, typed receipts from checks and reviews, usage at level 1 (counts, models, tokens; never content). Every free-text string passes the redactor first. A session, a receipt and a usage row are linked only through an issued work reference | `harvest/` |
| **4. Signal** | Ranked evidence that a fact is missing: a verified correction (check fails, review accepts, check passes under one work ref), a note claim with a passing check or support from two work refs, and a person's answer to a gap. Gaps alone are never eligible | `loop/signals.py`, `loop/gaps.py` |
| **5. Propose** | One frozen bundle per eligible signal, built on the current release, with a SHA-256 digest over its canonical JSON. Drafts are never served | `loop/proposer.py`, `loop/bundle.py` |
| **6. Gate** | Automatic checks: the claim's shape fits its predicate, every subject is known and live, the check passes, no contradiction with a served fact, the redactor finds nothing. Then a **replay with negative controls** on a private candidate channel: tagged tasks must move fail → pass, and no practice task may regress, no control task change, no unrelated task's SQL differ. Held-out tasks never run here | `loop/gate.py`, `ontology/shapes.py` |
| **7. Review** | A person approves a proposal id **and** its digest. Any revision or rebase is a new revision that needs a new approval | `loop/review.py` |
| **8. Release** | Publish checks the approval and that the base release is still current, writes one canonical JSON file per fact into the knowledge repository, commits, records an immutable release and moves `stable`. Overlapping proposals go in a fixed publish order | `loop/release.py`, `loop/order.py`, `_git.py` |
| **9. Keep it true** | `verify` re-checks every approved fact; a fact whose subject changed or whose check fails becomes `stale` and stops being served at once. `rollback` makes a new release equal to an earlier one; `stop` withdraws one fact without a release | `ontology/verify.py`, `loop/release.py` |
| **10. Publish out** | The stable release projected onto Unity Catalog as table and column comments and `vannus_*` tags, by a single writer. **Tested offline only** | `publish/uc.py` |

## The closed vocabulary

A fact is a claim with a subject, one of nine predicates, a value and optional qualifiers: `unit`, `superseded_by`, `unique_key`, `join_role`, `soft_delete_column`, `fiscal_year_start`, `excluded_values`, `value_alias`, `net_of`. One validator per predicate (`ontology/shapes.py`) is used both when a note arrives and at the gate, so the two cannot drift apart. A closed vocabulary is what lets the gate replay a fact deterministically: the planner knows how each predicate changes the SQL it writes.

## Two clients

- **The deterministic planner** (`client/planner.py`) writes each task's SQL from what the context server returns. It is model-free, imports nothing from `vannus`, never sees expected answers and never branches on a task id (a unit test checks all three). The gate's replays and the demo use it.
- **A real agent.** `vannus pilot` and `vannus measure` run headless Claude Code sessions with the plugin in [`plugin/`](../plugin/), against the context server and an emulated SQL bench server (`bench/server.py`). Usage comes from the client's own output (`harvest/client_output.py`). Every measured run in `docs/RUN-*.md` used this path.

## Backends

`open_store` returns a DuckDB store by default and a `DatabricksStore` with `backend = "databricks"`: the same methods, run through the SQL Statement Execution API, with a dialect layer (`backend/dialect.py`) and typed values on the way back. On Databricks, transactions are not atomic and the knowledge repository stays on the machine or App that runs Vannus. The bundle in [`bundle/`](../bundle/) deploys three serverless jobs and the context server as a Databricks App ([`app/`](../app/)). Details and open points: [`DATABRICKS.md`](DATABRICKS.md).

## Design choices worth knowing

- **Approval binds to content, not to a name.** A digest over the canonical bundle means an approval cannot be carried over to a changed proposal.
- **A release is a Git commit.** Every state the agents were served can be checked out, compared and rolled back; the commit ids are deterministic for a fixed clock, which is what makes [`EVIDENCE.md`](EVIDENCE.md) reproducible.
- **The gate replays, it does not judge.** A fact is accepted because it moves tagged tasks to the right answer without changing controls, not because a model finds it plausible.
- **Gaps are first-class.** Run 1B showed that traps the data cannot reveal surface only as gaps; phase 1c added the gap queue and the person's answer as a signal that still takes the full gated path.
