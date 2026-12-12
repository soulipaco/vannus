# Pilot: five headless sessions, tokens measured (phase 1b, DESIGN §7.10 step 2)

**What this is:** a cost measurement and an end-to-end check of the phase-1b pipeline. Five real headless Claude Code sessions, one per practice task, each with the six Vannus tools and nothing else.

**What this is not:** evidence that Vannus helps. Five sessions on five different tasks, with no baseline arm, cannot show that. The pass count below is recorded because the runner scores every answer, not as a result.

**Maturity:** the agent and its token counts are real. The estate, the bench server and the reviewer are emulated (see the README).

## Setup

| | |
|---|---|
| Date | 2026-12-12 22:03–22:06 UTC (sessions), as recorded in `sessions.jsonl` |
| Client | Claude Code 2.1.346, headless (`-p --output-format json`), on the owner's Claude sign-in |
| Model | `claude-sonnet-5-5` (approved by the owner on 2026-12-13, decision recorded in the coordinating repository's `STATE.md`) |
| Bounds | `--max-turns 20`, runner timeout 600 s per session, no `--max-budget-usd` |
| Tasks | P1–P5 (practice), one session each. No held-out task was used. |
| Release served | the genesis release `rel-0000` (`stable` = genesis; nothing published) |
| Server settings | `note_preview = "none"`, `usage_source = "client_output"` |
| Isolation | the flags of `vannus pilot` (see `src/vannus/pilot.py`): `--strict-mcp-config`, `--restricted`, `--tools ""`, six `--allowedTools`, `--permission-mode dontAsk`, `--disable-slash-commands`, `--no-session-persistence`, CLAUDE.md and auto memory turned off, and an empty working directory |
| Configuration | `data_dir = ".vannus/b2-pilot"`, `reviewer = "auto_after_gates"` (emulated) |
| Runs | `b2-p1-first` (P1 alone, checked before the rest, decision #24) and `b2-p2-p5` (P2–P5) |

**Run records** (git-ignored, under `.vannus/b2-pilot/pilot/<run_id>/`): `sessions.jsonl` (one line per session), `summary.json`, `sessions/<task>/stdout.json` (the client's own result object), `usage.jsonl`, `answers.jsonl`, `context-server.log`, `bench-server.log`, `plan.txt` (exact argv). Loop results are in the store `.vannus/b2-pilot/vannus.duckdb` (`loop.proposal`, `loop.eval_case`).

## First-session checks (run `b2-p1-first`)

| Check | Result | Evidence |
|---|---|---|
| The CLI's JSON has the documented fields | **Yes.** `type`, `subtype`, `is_error`, `session_id`, `num_turns`, `duration_ms`, `duration_api_ms`, `total_cost_usd`, `usage{input_tokens, output_tokens, cache_creation_input_tokens, cache_read_input_tokens}`, `modelUsage{…}`, `permission_denials` are all present. The output also has fields the parser ignores, such as `output_tokens_details.thinking_tokens` and `cache_creation.ephemeral_1h_input_tokens`. | `sessions/P1/stdout.json` |
| `${VANNUS_TOKEN}` is expanded in `--mcp-config` | **Yes.** Every context call was logged with team `analyst`, the synthetic principal behind `tok-analyst`, and the bench answered `run_sql` on `sales` tables. `--token-in-config` was not needed. | `harvest.context_call.team`; `answers.jsonl` |
| The six tools run under `--restricted` with `dontAsk` | **Yes.** `permission_denials` is empty in all five sessions. `search_context`, `get_asset`, `report_gap`, `submit_note`, `run_sql` and `submit_answer` were all called across the five sessions. | `stdout.json`; `context_call`; `answers.jsonl` |
| The prompt arrives intact | **Yes.** Every session submitted its answer under the exact work ref issued for it. That ref sits near the end of the prompt. | `answer_linked_by = "work_ref"` in every record |

Nothing needed fixing before P2–P5.

## Per session

Tokens come from the client's `usage` object. `input` is uncached input only; `cache read` and `cache write` are reported separately. "Processed input" is the sum of the three: it is what `usage_request.input_tokens` stores. Cost is the client's own `total_cost_usd`. Its `modelUsage.costBasis` is `list`: a list-price figure, not a charge, because the sessions ran on a subscription sign-in.

| Task | Answer | Expected | Passed | Turns | Wall (s) | Input | Cache read | Cache write | Processed input | Output (of which thinking) | Cost, list (USD) | Notes / claims | Gaps (in notes + `report_gap`) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| P1 | 300.0 | 3.00 | no | 13 | 21.157 | 12 | 49,066 | 14,657 | 63,735 | 2,745 (778) | 0.0910 | 1 / 1 | 2 + 0 |
| P2 | 3500.0 | 0 | no | 15 | 25.312 | 12 | 57,701 | 11,899 | 69,612 | 3,456 (859) | 0.0880 | 1 / 1 | 3 + 1 |
| P3 | 3500.0 | 3500 | yes | 12 | 20.375 | 12 | 56,078 | 10,233 | 66,323 | 2,748 (449) | 0.0740 | 1 / 2 | 2 + 0 |
| P4 | 1800.0 | 1800 | yes | 10 | 15.016 | 8 | 32,025 | 8,052 | 40,085 | 1,993 (304) | 0.0554 | 1 / 1 | 2 + 0 |
| P5 | 7.0 | 7 | yes | 9 | 14.047 | 8 | 28,948 | 6,662 | 35,618 | 1,807 (270) | 0.0476 | 1 / 2 | 0 + 1 |

Sources: `sessions.jsonl` (answer, passed, wall, usage, notes, gaps); `stdout.json` (thinking tokens); `bench/tasks.yml` (expected). Wall time is measured by the runner around the process. The client's own `duration_ms` was 19,984 / 24,125 / 19,122 / 13,621 / 12,642.

What the answers show, from the agents' own replies in `stdout.json`:
- P1 noticed that the unit of `orders.amount` is undocumented, assumed whole currency units, and said the answer would be 3.00 if the amounts are cents.
- P2 used `customers_v1` and raised the conflict with `customers` as gaps.

Every session ended with `stop_reason = end_turn` and `terminal_reason = completed`. None came near the 20-turn limit (at most 15) or the 600 s timeout (at most 25.3 s).

## Totals and mean per session (5 sessions)

| | Total | Mean per session |
|---|---|---|
| Input (uncached) | 52 | 10.4 |
| Cache read | 223,818 | 44,763.6 |
| Cache write | 51,503 | 10,300.6 |
| **Processed input** | **275,373** | **55,074.6** |
| **Output** | **12,749** | **2,549.8** |
| Cost, list price (USD) | 0.355988 | 0.0712 |
| Turns | 59 | 11.8 |
| Wall time (s) | 95.907 | 19.18 |

Totals: `summary.json` of both runs added together. `usage_request` holds 5 rows, with processed input 275,373 and output 12,749. The ingest accepted 5 rows, with 0 rejected and 0 unmatched.

The calls the sessions made to the context server, between 22:03:36 and 22:05:56 (`harvest.context_call`): 6 `search_context` (4 gaps), 19 `get_asset`, 2 `report_gap`, 5 `submit_note`.

## What the loop produced from them

Run after the sessions on the same store: `vannus loop signals`, `vannus loop propose`, `vannus loop gate <id>` for each proposal, then `vannus review approve` for the proposal that passed. The approval used role `auto_after_gates (emulated)`. Nothing was published: `stable` is still `rel-0000`.

- **Signals:** 22 in all.
  - 7 are note claims, all `eligible` with their `check_sql` passing.
  - 15 are open gaps: 9 from notes, 2 from `report_gap` and 4 from empty searches.
  - The gaps cluster on three subjects. The unit of `orders.amount` has 4 gaps. Whether `deleted_at` rows are excluded has 5 (4 on the column, 1 on `metric:order_count`). Whether `customers_v1` or `customers` holds the regions has 2.
- **Proposals:** 7, one per claim.
- **Gates:** 1 passed and 6 failed, all six with `invalid_type` and `no_fix`.

| Proposal | From | Claim | Gate |
|---|---|---|---|
| `prop-35d508a56ef5` | P3 | `unique_key` = `customer_key` on `table:…sales.customers` | **passed**; approved (emulated), not published |
| `prop-3449a2fef159` | P2 | `unique_key` = `customer_key` on the column only | `invalid_type`: `unique_key` needs exactly one table in `about` |
| `prop-636f2a6e6a8a` | P5 | `unique_key` = `order_id` on the column only | `invalid_type`, same reason |
| `prop-2f64574eaa56` | P5 | `soft_delete_column` = `deleted_at` on the column | `invalid_type`: `about` must be the table |
| `prop-a3f4a19daa78` | P1 | `join_role` = `one_to_many` on orders→order_lines | `invalid_type`: `join_role` accepts only `filter_only` |
| `prop-0475d1e50bb8` | P4 | `join_role` = `one_to_many: filter lines with EXISTS…` on orders→order_lines | `invalid_type`, same reason |
| `prop-36cdfd2ab872` | P3 | `join_role` = `fan_out` on orders→customers | `invalid_type`, same reason |

The gate's type rules are in `src/vannus/loop/gate.py` (`_type_ok`). Neither the `submit_note` schema nor the skill tells the agent the shape of `about` or the allowed values for each predicate. `submit_note` accepted all five notes; their claims failed later, at the gate.

## Pipeline failures and observations

No session hung, timed out or exited non-zero. No tool was refused, and no answer went unrecorded (`failures` is empty in both summaries; `stderr.txt` is empty for all five).

What did not work, or needs attention before a larger run:

1. **Claim shape (6 of 7 proposals rejected by type).** Nothing tells the agents what form each predicate's claim must take, so most correct-looking claims cannot pass a gate. This is the main finding of the loop pass.
2. **Gate evaluation calls are logged in `harvest.context_call` with the same team as the sessions** (238 `get_asset` calls after 22:06:19, against 19 during the sessions). In this pilot they were separated by time only. `summary.json`'s `search_gaps_during_run` counts from the first session's start with no end bound, so it would include gate traffic if the loop ran first.
3. **`vannus measure` refuses `client = "agent"`** (phase 1a supports the deterministic client only). The full run's held-out arms with a real agent need it, along with a way to serve the genesis arm and the `stable` arm to sessions.
4. **Client version drift.** B2-prepare checked flags on Claude Code 2.1.337; the pilot ran on 2.1.346. `--max-turns` is no longer listed in `--help` on 2.1.346, but it is accepted (checked 2026-12-13 by running it with an empty prompt: no "unknown option" error). The run records do not store the client version.
5. **Sign-in expiry.** The CLI warned that the sign-in ends between 2026-12-15 and 2026-12-18. A longer unattended run needs it renewed first.
6. **Cost field.** `total_cost_usd` is a list-price figure (`costBasis: "list"`), not money spent on the subscription. Token counts are the measure.
