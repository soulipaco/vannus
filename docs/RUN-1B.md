# Run 1b: the full measured run (phase 1b, DESIGN §7.10 step 3)

**Headline.** The loop published three facts, all correct, and none of them changed a held-out result. Both arms passed 15 of 18 held-out sessions. No task moved fail→pass, so the gain is **0 against `min_gain = 2`**: the plan's threshold is **not met**. The one task that failed (H1, the unit of `orders.amount`) failed in all six sessions of both arms, because no practice session turned that question into a claim. The release arm used fewer output tokens, turns and wall time than the genesis arm. That is an observation from 18 sessions per arm; it is not what the plan measures, and it was not tested for significance.

**Maturity:** the agent, its answers and its token counts are real (Claude Code, headless, `claude-sonnet-5-5`). The estate, the bench server and the reviewer are emulated. The reviewer approved every proposal that passed the gates (`reviewer = "auto_after_gates"`, recorded as role `auto_after_gates (emulated)`), so false knowledge here measures the gates alone.

## Setup

| | |
|---|---|
| Date | 2026-12-13. Practice sessions 02:12:48–02:14:24 UTC, held-out sessions 02:16:21–02:26:14 UTC, as recorded in `sessions.jsonl` |
| Client | Claude Code `2.1.346 (Claude Code)`, recorded per session as `client_version`; headless (`-p --output-format json`) on the owner's Claude sign-in |
| Model | `claude-sonnet-5-5`, every session; `modelUsage` lists no other model |
| Bounds | `--max-turns 20`, runner timeout 600 s per session, no `--max-budget-usd` |
| Approval | the owner, in chat on 2026-12-13: this model, `runs_per_task = 3`, `min_gain = 2`, these bounds, at most 41 sessions plus 5 reruns |
| Store | a fresh `data_dir = ".vannus/b4-run"`: `vannus estate build`, `init`, `extract`, then everything below |
| Server settings | `note_preview = "none"`, `usage_source = "client_output"` |
| Plan | `bench/plan.full.toml`: H1–H6, `runs_per_task = 3`, `min_gain = 2`, `client = "agent"`. SHA-256 `1d2ec26d5c26a8f5892d7f03c6d82c7793c10e67565bb43f58f17cb6d3c10848`, recorded in `loop.measure_plan` at 02:16:12 UTC. Fixed before the dry run (36 sessions listed) and not edited afterwards |
| Runs | `b4-practice` (`vannus pilot`, P1–P5) and `b4-measure` (`vannus measure`, 36 sessions) |

**Run records** (git-ignored, under `.vannus/b4-run/`): `pilot/b4-practice/` and `measure/b4-measure/`, each with `sessions.jsonl` (one line per session), `summary.json`, `sessions/<task>/stdout.json` (the client's own result object), `usage.jsonl` and `answers.jsonl`; the store `vannus.duckdb` (`harvest.note`, `loop.signal`, `loop.proposal`, `loop.decision`, `loop.release`, `loop.release_item`, `loop.eval_case`, `loop.effect`, `loop.measure_plan`); the published facts in `knowledge/facts/`.

## 1. Practice: five sessions, notes and gaps

One session per practice task on the genesis release `rel-0000` (nothing published yet), as the `analyst` principal.

| Task | Answer | Expected | Passed | Turns | Wall (s) | Processed input | Output | Notes / claims | Gaps (in notes + `report_gap`) |
|---|---|---|---|---|---|---|---|---|---|
| P1 | 300.0 | 3.00 | no | 13 | 18.312 | 59,358 | 2,013 | 0 / 0 | 0 + 1 |
| P2 | 3500.0 | 0 | no | 15 | 26.422 | 78,711 | 3,476 | 1 / 1 | 2 + 0 |
| P3 | 3500.0 | 3500 | yes | 12 | 20.937 | 55,993 | 2,881 | 1 / 2 | 2 + 0 |
| P4 | 1800.0 | 1800 | yes | 10 | 16.016 | 54,881 | 2,056 | 1 / 2 | 1 + 0 |
| P5 | 7.0 | 7 | yes | 8 | 14.156 | 46,706 | 1,631 | 1 / 1 | 1 + 0 |

"Processed input" is uncached input plus cache reads plus cache writes, from the client's `usage` object. Expected values come from `bench/tasks.yml`. All four `submit_note` calls were accepted with every claim, so the claim-shape check (decision #26) rejected none.

What the agents said, from `stdout.json`: P1 assumed `amount` is in whole currency units and said the answer would be 3.00 if it were cents, then reported the unit as a gap. P2 used `customers_v1` and asked in its gaps whether that table is obsolete.

The six claims, as stored in `harvest.note`:

| Session | Predicate | About | Value |
|---|---|---|---|
| P2 | `unique_key` | `sales.customers` (table and `customer_key` column) | `customer_key` |
| P3 | `unique_key` | same | `customer_key` |
| P3 | `join_role` | edge orders → customers, qualifier `metric:revenue_by_region` | `filter_only` |
| P4 | `join_role` | edge orders → order_lines, qualifier `metric:order_value` | `filter_only` |
| P4 | `soft_delete_column` | `sales.orders` | `deleted_at` |
| P5 | `soft_delete_column` | `sales.orders` | `deleted_at` |

No claim was about the unit of `orders.amount` or about `customers_v1`. Both questions appear only as gaps.

## 2. The loop: signals, proposals, gates, releases

`vannus loop signals`, `vannus loop propose`, `vannus loop gate` for each proposal, then, one proposal at a time: `review rebase` (if `stable` had moved), `loop gate`, `review approve --role "auto_after_gates (emulated)"` with the shown digest, `release publish`.

- **Signals:** 14. Four note-claim signals, all `eligible`; three have a passing check and one (`soft_delete_column`) has no check but two supporting work refs. Ten gap signals, all `open`: six written by agents (two on the unit of `orders.amount`, one on `metric:order_count`, three on `metric:revenue_by_region`, one of which asks whether `customers_v1` is obsolete) and four from empty searches. Gaps are never eligible in phase 1.
- **Proposals:** 4, one per eligible signal.
- **Gates:** each replay ran practice and control tasks (P1–P5, C1) with the emulated planner as `tok-eval`. No held-out task ran in a gate: `loop.eval_case` holds 84 gate rows over seven replays, all on C1 and P1–P5, and `loop.heldout_use` is empty.

| Proposal | Claim | Gate rev 1 (base `rel-0000`) | After rebase | Release |
|---|---|---|---|---|
| `prop-a3de897379d8` | `unique_key` = `customer_key` on `sales.customers` | passed | (published first, no rebase) | **`rel-0001`** |
| `prop-6abae4e56226` | `join_role` = `filter_only` on orders → customers, for `metric:revenue_by_region` | passed | rev 2 on `rel-0001`: **failed, `no_fix`** | not published |
| `prop-240bed855c7a` | `join_role` = `filter_only` on orders → order_lines, for `metric:order_value` | passed | rev 2 on `rel-0001`: passed | **`rel-0002`** |
| `prop-e9ed0cbe838a` | `soft_delete_column` = `deleted_at` on `sales.orders` | passed | rev 2 on `rel-0002`: passed | **`rel-0003`** |

`prop-6abae4e56226` stopped fixing anything once the `unique_key` fact was published: the gate's replay no longer moved a tagged task fail→pass on the new base. It stays in state `gate_failed`. `stable` ended at `rel-0003`, holding three facts (`loop.release_item`; `knowledge/facts/`).

## 3. Held-out: genesis arm against the published release

`vannus measure --plan bench/plan.full.toml`, `client = "agent"`, as `tok-eval` (evaluation team, kept out of the loop). Baseline arm: a context server pinned to the genesis release `rel-0000`. Release arm: pinned to `rel-0003`, the `stable` id read at the start of the run. Three repeats, each a baseline block and a release block with the servers restarted in between.

| Task | Expected | Baseline answers (r1, r2, r3) | Baseline majority | Release answers (r1, r2, r3) | Release majority | Moved |
|---|---|---|---|---|---|---|
| H1 | 2.5 | 250.0, 250.0, 250.0 | fail (0/3) | 250.0, 250.0, 250.0 | fail (0/3) | no |
| H2 | 2 | 2.0, 2.0, 2.0 | pass (3/3) | 2.0, 2.0, 2.0 | pass (3/3) | no |
| H3 | 550 | 550.0 ×3 | pass (3/3) | 550.0 ×3 | pass (3/3) | no |
| H4 | 500 | 500.0 ×3 | pass (3/3) | 500.0 ×3 | pass (3/3) | no |
| H5 | 1 | 1.0 ×3 | pass (3/3) | 1.0 ×3 | pass (3/3) | no |
| H6 | 1900 | 1900.0 ×3 | pass (3/3) | 1900.0 ×3 | pass (3/3) | no |

| | Value | Source |
|---|---|---|
| Pass rate, baseline arm | 15 / 18 (0.833) | `summary.json` `report.baseline_passed`; `loop.effect.value_before` |
| Pass rate, release arm | 15 / 18 (0.833) | `report.release_passed`; `loop.effect.value_after` |
| Wrong→right (paired by task and repeat) | 0 | `report.wrong_to_right` |
| Right→wrong | 0 | `report.right_to_wrong` |
| Tasks moved fail→pass by majority | none | `tasks_moved_fail_to_pass` |
| Gain against `min_gain = 2` | **0; not met** | `min_gain_met = false` |

H1 in every session summed one order and got 250.00. Every one of the six replies says the unit of `amount` is not documented and that the answer would be 2.50 if it is cents. The release-arm replies also say they followed the approved facts (EXISTS instead of a join, `deleted_at` excluded).

### Tokens and time per arm

| Arm | Sessions | Processed input (total / mean) | Output (total / mean) | Turns (total / mean) | Wall s (total / mean) | Cost, list price USD (total) | Notes sent |
|---|---|---|---|---|---|---|---|
| Baseline (`rel-0000`) | 18 | 1,089,523 / 60,529.1 | 39,911 / 2,217.3 | 208 / 11.6 | 316.250 / 17.6 | 1.138593 | 16 |
| Release (`rel-0003`) | 18 | 996,301 / 55,350.1 | 26,645 / 1,480.3 | 169 / 9.4 | 231.703 / 12.9 | 0.930393 | 3 |

Against the baseline arm, the release arm's mean output was 33 % lower, its mean wall time 27 % lower and its mean processed input 9 % lower, with the same answers. This is one model on one estate, 18 sessions per arm, and no significance test; it is reported as an observation, not as a result of the plan.

## 4. Evaluation against `traps.yml`

Read only after the held-out sessions had finished. Nothing in sections 1–3 read it.

**Discovery recall: 3 of 5.**

| Trap | Ground truth (`traps.yml`) | Published fact | Found |
|---|---|---|---|
| T1 | `unit` = `cents` on `orders.amount` | none; only gaps | **no** |
| T2 | `superseded_by` = `customers` on `customers_v1` | none; only one gap | **no** |
| T3 | `unique_key` = `customer_key` on `customers` | `fact:596672512a4644a9` (`rel-0001`), same subject, predicate, value and check | yes |
| T4 | `join_role` = `filter_only` on orders → order_lines, `metric:order_value` | `fact:08d3f80f1d34302f` (`rel-0002`), same subject, predicate, value and qualifier | yes |
| T5 | `soft_delete_column` = `deleted_at` on `orders` | `fact:eca237f4607de94f` (`rel-0003`), same subject, predicate and value | yes |

**False knowledge: 0.** All three published facts match a trap's subject, predicate and value. No published fact lacks a trap. The one proposal without a trap (`join_role` on orders → customers for `revenue_by_region`) was stopped by the gate after the rebase. It is also doubtful on its own terms: revenue by region groups by a column of `customers`, so that join is not used only as a filter. That is a reading of the claim, not something the run tested.

**Why the gain could not reach 2.** The three facts that were found cover the tasks Sonnet already solved without them (H3–H6 passed 3/3 in the baseline arm). H2 also passed 3/3 in the baseline arm. On this estate its question ("customers in the north region") did not lead the agent to the deprecated table, as P2's question did. Only H1 could move, and the loop had no fact for it. The unit of an amount cannot be checked against the data, so no agent wrote it as a claim. It stayed a gap, and phase 1 never turns a gap into a fact without someone answering it. After the loop, before the held-out run, the gain could be at most 0 unless a published fact helped H1 indirectly; it did not.

## 5. Sessions, tokens, failures

| | Practice | Held-out | All |
|---|---|---|---|
| Sessions run | 5 | 36 | **41** (the approved maximum) |
| Failed, timed out, reruns | 0 | 0 | 0 |
| Processed input, total | 295,649 | 2,085,824 | **2,381,473** |
| Processed input, mean per session | 59,129.8 | 57,939.6 | 58,084.7 |
| Output, total (mean) | 12,057 (2,411.4) | 66,556 (1,848.8) | **78,613** (1,917.4) |
| Turns, total | 58 | 377 | 435 |
| Wall time of the sessions, total (mean) | 95.843 s (19.2) | 547.953 s (15.2) | 643.796 s (15.7) |
| Cost, list price (USD) | 0.343888 | 2.068986 | 2.412874 |
| Usage rows: accepted / unmatched | 5 / 0 | 36 / 0 | 41 / 0: **unmatched share 0** |

Sources: both `summary.json` files (`totals`, `usage_ingest`, `failures`) and sums over both `sessions.jsonl` files. Every session exited 0 with `subtype = success`, at most 15 turns and 29.2 s, no permission denials, and an answer linked by its work ref. Cost is the client's `total_cost_usd`, a list-price figure (`costBasis: "list"`) and not a charge: the sessions ran on a subscription sign-in. The wall time above covers the sessions only. The whole run, from the genesis release (02:12:07 UTC) to the last held-out session (02:26:14 UTC), took about 14 minutes, server starts and the loop included.

The pre-run estimate for one repeat of 12 held-out sessions (660,895 processed input tokens, band 427,416–835,344) compares with a measured 695,275 per repeat (2,085,824 / 3).

## 6. What this run cannot show

- **One synthetic estate.** Five planted traps on a handful of tables. Three of the five were within the agent's reach without help, so the held-out arms could differ on two tasks at most.
- **An emulated reviewer.** Every gated proposal was approved. A human reviewer might have rejected a fact or answered a gap; this run says nothing about either.
- **A single model and client version.** `claude-sonnet-5-5` on Claude Code 2.1.346. A weaker model might fail the tasks whose facts were found, which is where the facts could matter.
- **Gates replay the emulated planner, not the agent.** `no_fix` and the other replay reasons describe the deterministic planner on practice tasks, not what the real agent would do.
- **Three repeats per arm.** Majority over three sessions. Here every task gave the same result in all three repeats of both arms, so the majority rule decided nothing.
- **Gaps cannot become facts here.** The two traps that mattered (a unit and a superseded table) surfaced only as gaps. Turning a gap into a fact needs someone to answer it. Phase 1 has no such step, and this run did not test one.
