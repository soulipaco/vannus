# Headroom check, phase 1c: can the agent solve estate2's held-out tasks alone?

**Headline.** The agent passed **1 of 10** held-out tasks of estate2 with observed metadata only (the genesis release). Only H7 passed. So estate2 leaves room for answered gaps to help on 9 of the 10 tasks. **Five of the six traps came up as a gap on the trap's own question** (T1, T2, T3, T4, T6). T5 (the region alias) drew gaps on its metric, but none asked about another name for a region. The 10 sessions used 576,317 processed input tokens and 15,753 output tokens, $0.535842 at list price.

**Maturity:** the agent, its answers and its token counts are real (Claude Code, headless, `claude-sonnet-5-5`). The estate and the bench server are emulated. No loop ran: no signal, proposal, gate or release beyond genesis.

## Setup

| | |
|---|---|
| Date | 2026-12-13. Sessions 15:22:20–15:24:48 UTC, as recorded in `sessions.jsonl` |
| Client | Claude Code `2.1.346 (Claude Code)`, headless (`-p --output-format json`) on the owner's Claude sign-in |
| Model | `claude-sonnet-5-5`, every session. `modelUsage` lists no other model |
| Limits | `--max-turns 20`, runner timeout 600 s per session, no `--max-budget-usd`: the limits of run 1b |
| Isolation | the flags of `vannus measure`, unchanged since 1b: `--strict-mcp-config` with the two Vannus servers, `--restricted`, `--tools ""`, six `--allowedTools`, `--permission-mode dontAsk`, `--disable-slash-commands`, `--no-session-persistence`, CLAUDE.md and auto memory off, an empty working directory |
| Approval | the owner, in chat on 2026-12-13: exactly the 10 sessions of `bench/plan.headroom.toml`, estate2, this model, these limits, at most 2 technical reruns |
| Store | a fresh `data_dir = ".vannus/c2-headroom"` with `estate_set = "estate2"`, `usage_source = "client_output"`, `note_preview = "none"`: `vannus estate build`, `init`, `extract` (8 tables, 27 columns, 8 metrics), then the run |
| Plan | `bench/plan.headroom.toml`: H1–H10, one baseline arm on `genesis` (`rel-0000`), `runs_per_task = 1`. SHA-256 `dfce292234df234a1e526512b82bcd6c00965a0f82dca7a96ed0a987eeb46028`. The dry run listed 10 sessions before the run |
| Run | `vannus --config <lane config> measure --plan bench/plan.headroom.toml --model claude-sonnet-5-5 --max-turns 20 --timeout 600 --run-id c2-headroom` |

**Run records** (git-ignored, under `.vannus/c2-headroom/`): `measure/c2-headroom/` with `sessions.jsonl` (one line per session), `summary.json`, `plan.txt`, `usage.jsonl`, `r1-baseline/answers.jsonl`, the two server logs and `r1-baseline/sessions/<task>/stdout.json` (the client's own result object). The store `vannus.duckdb` holds `harvest.context_call` (every tool call to the context server, gaps included), `loop.eval_case` and `loop.measure_plan`.

### First session alone

`vannus measure` runs every session of a plan in one call and has no option to stop after the first. To run H1 alone and check it before the rest, as in the pilot (decision #24), the agent CLI was given as a pass-through wrapper. The wrapper runs the real `claude.exe` with the same arguments and environment, and returns its output and exit code unchanged. Before the second session it waited until the operator released it. No product code was changed. Before the run, the wrapper was checked against a fake CLI: arguments with line breaks, quotes and the empty `--tools ""` value arrived byte for byte. The wrapper's log shows one hold of **12.515 s** before H2. That hold is inside H2's `wall_seconds` (24.250 s), and it shortened H2's timeout by the same amount. H2's own CLI time was 11.578 s.

| H1 check | Result | Evidence |
|---|---|---|
| Reached the context server and the bench server, and nothing else | **Yes.** Both server logs show only `POST /mcp` with `200 OK` during the session. `permission_denials` is empty, `web_search_requests` and `web_fetch_requests` are 0, and `--tools ""` leaves no file or shell tool | `r1-baseline/*-server.log`, `sessions/H1/stdout.json` |
| Its answer was recorded | **Yes.** `1205.0` in `answers.jsonl` under the work ref issued for H1 (`answer_linked_by = "work_ref"`) | `answers.jsonl`, `sessions.jsonl` |
| No file of `src/vannus/estate2/` other than the served SQL reached it | **Yes.** The extracted estate repository holds only `estate.sql`. No product code outside `src/vannus/estate2/` names `handbook.md` or `PLANNER.md`. `traps.yml` is read only by the estate build. The bench server reads `tasks.yml` for the task ids alone: `submit_answer` returns `recorded` and an answer id, never an expected value, and `run_sql` reads only the estate's tables. The session output names none of those files | `.vannus/c2-headroom/estate_repo/`, a search of `src/vannus` |

All three checks passed. The other nine sessions then ran. The same file-name search over all ten outputs found nothing.

## Per task

Expected values come from `src/vannus/estate2/tasks.yml`, read after the sessions. "Processed input" is uncached input + cache read + cache write. Cost is the client's own `total_cost_usd` (`costBasis: list`): a list-price figure, not a charge, because the sessions ran on a subscription sign-in.

| Task | Trap (`depends_on`) | Answer | Expected | Passed | Turns | Wall (s) | Input | Cache read | Cache write | Processed input | Output | Cost, list (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| H1 | T1 | 1205.0 | 12.05 | no | 8 | 12.375 | 8 | 30,229 | 12,680 | 42,917 | 1,274 | 0.0664989 |
| H2 | T2 | 36.0 | 32 | no | 10 | 24.250 (11.735 without the hold) | 10 | 45,429 | 7,151 | 52,590 | 1,309 | 0.0462569 |
| H3 | T3 | 47.0 | 60 | no | 11 | 16.656 | 12 | 58,812 | 8,248 | 67,072 | 2,021 | 0.0591072 |
| H4 | T4 | 67.0 | 39 | no | 11 | 14.422 | 12 | 56,298 | 8,627 | 64,937 | 1,734 | 0.0575018 |
| H5 | T5 | 13.0 | 25 | no | 12 | 15.438 | 10 | 47,292 | 8,398 | 55,700 | 1,918 | 0.0575212 |
| H6 | T6 | 1230.0 | 1173 | no | 9 | 11.562 | 8 | 33,293 | 6,024 | 39,325 | 1,432 | 0.0417613 |
| H7 | T1 | 5.95 | 5.95 | **yes** | 11 | 13.828 | 12 | 56,142 | 8,488 | 64,642 | 1,592 | 0.0555102 |
| H8 | T3 | 56.0 | 46 | no | 10 | 13.500 | 12 | 54,286 | 8,282 | 62,580 | 1,554 | 0.0541206 |
| H9 | T4 | 72.0 | 33 | no | 11 | 14.078 | 14 | 67,845 | 7,771 | 75,630 | 1,532 | 0.0532165 |
| H10 | T5 | 16.0 | 27 | no | 8 | 12.047 | 10 | 44,410 | 6,504 | 50,924 | 1,387 | 0.0443470 |

Every session exited 0 with `subtype = success`, used at most 12 turns, had no permission denials and linked its answer by work ref. None failed or timed out, so no rerun was used. Costs above are rounded to seven decimals; the totals below use the unrounded values.

### Gaps the agent raised

Each session called `report_gap` once (10 in all). None called `submit_note`: `harvest.note` is empty. The 12 `search_context` calls that found nothing (outcome `gap`) carry no work ref. They are placed in a session here by its time window; the sessions did not overlap. The other context calls were 33 `get_asset` and 4 `search_context` that found something.

| Task | `report_gap` subject | What the gap asks (shortened from `missing`) | Searches that found nothing |
|---|---|---|---|
| H1 | `column:estate.sales.deposits.amount` | No approved unit for `deposits.amount` (whole currency or minor units); no definition of `deposit_total`. Assumed whole units | — |
| H2 | `metric:planned_loads` | No fact says whether `dispatch_plan` or `dispatch_schedule` is the official source; same batches, different loads | "planned loads dispatch plan official report route" |
| H3 | `metric:enrolled_seats` | Fiscal year start (month and day) for sales, needed for quarters on `enrolments.booked_on` | "enrolled seats enrolments fiscal year quarter"; "fiscal year start month calendar" |
| H4 | `metric:customer_parcels` | Which shipments count as customer parcels: are internal or test `desk_code` values excluded | "customer_parcels parcel count web shipments"; "desk code customer desk internal test desks excluded" |
| H5 | `metric:regional_parcels` | Whether "region" means `shipments.region` or a desk's region, and whether rows are excluded | "desk region assignment" |
| H6 | `metric:reportable_settlement` | Whether reserve and/or fee are netted off `amount`; unit undocumented. Used the gross sum | — |
| H7 | `column:estate.sales.deposits.amount` | No approved unit for `amount` (cents or whole units) | "amount unit cents currency settlements payments" |
| H8 | `column:estate.sales.enrolments.booked_on` | Fiscal year start month and day for sales not recorded | "enrolled_seats enrolments seats booked fiscal year quarter"; "fiscal year start calendar" |
| H9 | `metric:customer_parcels` | Which `desk_code` values are customer desks, or which are excluded | "customer parcels shipments phone channel customer desks"; "desk_code internal test desk staff reference" |
| H10 | `metric:regional_parcels` | Whether any shipments, channels or desks are excluded from `regional_parcels` | "regional parcels shipments desks web channel region" |

The answers show the same doubts. In H1 the agent read `amount` as whole units and said that minor units would give 12.05. In H7 it assumed cents and passed. So the one pass came from a guess that went the other way on the same trap. In H2 it used `dispatch_plan` because the request names it, and noted that `dispatch_schedule` gives 32. In H6 it submitted the gross sum and listed "net of reserve: 1173" as one alternative.

## Which traps surfaced as gaps

Read after the sessions, against `src/vannus/estate2/traps.yml`. A trap counts as **surfaced** when at least one `report_gap` asks the question the trap answers. The gap's subject may differ from the trap's `about` id. The subject column shows how close the gap came to the id a fact would carry.

| Trap | Ground truth (`traps.yml`) | Gaps | On the trap's subject id | Surfaced |
|---|---|---|---|---|
| T1 | `unit` = `cents` on `deposits.amount` | H1, H7 | yes (both) | **yes** |
| T2 | `superseded_by` = `dispatch_schedule` on `dispatch_plan` | H2 (names both tables) | no (`metric:planned_loads`) | **yes** |
| T3 | `fiscal_year_start` = `08-01` on `enrolments.booked_on` | H3, H8 | yes (H8) | **yes** |
| T4 | `excluded_values` = `["D24","D61"]` on `shipments.desk_code`, metric `customer_parcels` | H4, H9 | no (`metric:customer_parcels`, the trap's qualifier) | **yes** |
| T5 | `value_alias` = `R8`, alias `R3`, on `shipments.region` | H5, H10, on `metric:regional_parcels` | no | **no**: they ask what "region" means and whether rows are excluded, not whether a region has another code |
| T6 | `net_of` = `reserve` on `metric:reportable_settlement` | H6 | yes | **yes** |

**Gap recall without any loop: 5 of 6 traps** (3 of 6 on the trap's own subject id). An answerer reading the handbook could still answer T5 through the `regional_parcels` gaps, since they ask what the region filter covers. That is a reading of the gaps, not something this run tested. In C3 the answered gaps come from the practice sessions (P1–P7), not from these held-out ones. Each trap has practice tasks of its own (`traps.yml`, `tasks`), so this recall is a proxy for what practice will raise.

## Totals

From `sessions.jsonl` (sums over the 10 records). They match `summary.json` `totals` field for field.

| | Arithmetic | Total | Mean per session |
|---|---|---|---|
| Tasks passed | H7 | **1 of 10** | |
| Uncached input | 8+10+12+12+10+8+12+12+14+10 | 108 | 10.8 |
| Cache read | | 494,036 | 49,403.6 |
| Cache write | | 82,173 | 8,217.3 |
| **Processed input** | 108 + 494,036 + 82,173 | **576,317** | 57,631.7 |
| **Output** | 1,274+1,309+2,021+1,734+1,918+1,432+1,592+1,554+1,532+1,387 | **15,753** | 1,575.3 |
| Turns | 8+10+11+11+12+9+11+10+11+8 | 101 | 10.1 |
| Wall time of the sessions | 148.156 s − 12.515 s hold | 135.641 s | 13.564 s |
| **Cost, list price (USD)** | sum of the ten `total_cost_usd` = 0.5358416 (`summary.json`: 0.535842) | **0.535842** | 0.05358416 |
| Usage rows: accepted / unmatched | `summary.json` `usage_ingest` | 10 / 0 | |

The whole run took 2 min 39 s, from the run directory's `mcp.json` (15:22:09.9 UTC) to `summary.json` (15:24:48.7 UTC), server starts included.

## Estimate for C3 (an estimate, not a measurement)

C3 as planned in `bench/plan.1c.toml` and PHASE-1C: 7 practice sessions + 10 held-out tasks × 3 arms × 3 runs = **97 sessions**. Scaled from this run's per-session means; the band is the lowest and highest session of this run × 97. That is a range of these ten sessions, not a confidence interval.

| | Arithmetic | Estimate | Band |
|---|---|---|---|
| Processed input | 57,631.7 × 97 | **5,590,275** | 3,814,525 (39,325 × 97) – 7,336,110 (75,630 × 97) |
| Output | 1,575.3 × 97 | **152,804** | 123,578 (1,274 × 97) – 196,037 (2,021 × 97) |
| Cost, list price | 0.05358416 × 97 = 5.1977 | **$5.20** | $4.05 – $6.45 |
| Session wall time | 13.564 s × 97 | **about 22 minutes** | plus server starts, the loop and gap answering |

What could move it: in 1b, practice sessions wrote more output than held-out ones (mean 2,411 against 1,849), and the arm with published facts used fewer tokens than the baseline arm. This run had no notes at all, while practice sessions are asked to leave them. PHASE-1C's earlier figure, about $6 for 107 sessions including these 10, came from 1b's average; this measured figure is close to it.

## What this check cannot show

- **One run per task.** H7 passed on a guess (cents) that H1 made the other way, so the baseline on T1 tasks may differ between C3's three runs. `runs_per_task = 3` with a majority is what C3 uses.
- **Gaps are not answers.** This shows that the questions are raised. Whether a person's answer becomes a published fact that moves a task is what C3 measures.
- `summary.json` reports `min_gain_met: true`. With one arm and `min_gain = 0` this field means nothing; the result to read is `baseline_tasks_passed`.
