# Run 1c: the measured run with answered gaps (phase 1c, PHASE-1C §5)

**Headline.** With five answered gaps published, the agent passed **24 of 30** held-out sessions, against **1 of 30** in the baseline arm. **8 of 10 tasks moved fail→pass** by majority (H1–H4, H6–H9), so the gain is **8 against `min_gain = 4`: met**. The claims arm got nothing from the loop: no practice session wrote a note, so there was no claim to publish. The claims arm served the genesis release, as the baseline did, and passed 0 of 30. The two tasks that did not move (H5, H10) depend on the one trap that no practice session raised as a gap, so there was nothing to answer.

**The answerer was emulated, and the gain is an upper bound.** The owner handed answering to the orchestrator session (decision #36). It answered from the estate's handbook and had seen `traps.yml`, with role `domain_owner_emulated`. Its five answers are exactly five of the six traps. So the answers arm shows what **correct** answers to the agents' own questions can do. It does not show what a real person, without the ground truth, would achieve. For the same reason, the answer time recorded here is not meaningful.

**Maturity:** the agent, its answers and its token counts are real (Claude Code, headless, `claude-sonnet-5-5`). The estate, the bench server, the reviewer and the answerer are emulated. The reviewer approved every proposal that passed the gates (`reviewer = "auto_after_gates"`, recorded as role `auto_after_gates (emulated)`).

## Setup

| | |
|---|---|
| Date | 2026-12-13. Practice sessions 16:19:33–16:21:36 UTC; answers 16:34:00–16:34:05 UTC; held-out sessions 16:36:23–16:56:14 UTC, as recorded in `sessions.jsonl` and `loop.gap_answer` |
| Client | Claude Code `2.1.346 (Claude Code)`, recorded per session as `client_version`; headless (`-p --output-format json`) on the owner's Claude sign-in |
| Model | `claude-sonnet-5-5`, every session; `modelUsage` lists no other model |
| Limits | `--max-turns 20`, runner timeout 600 s per session, no `--max-budget-usd`: the limits of run 1b |
| Isolation | the flags of `vannus pilot` and `vannus measure`, unchanged since 1b: `--strict-mcp-config` with the two Vannus servers, `--restricted`, `--tools ""`, six `--allowedTools`, `--permission-mode dontAsk`, `--disable-slash-commands`, `--no-session-persistence`, CLAUDE.md and auto memory off, an empty working directory |
| Approval | the owner, in chat on 2026-12-13 (decision #34): estate2, this model, these limits, 7 practice + 90 held-out sessions, `runs_per_task = 3`, `min_gain = 4`, at most 5 technical reruns. Answering handed to the orchestrator by the owner (decision #36) |
| Store | a fresh `data_dir = ".vannus/c3-run"` with `estate_set = "estate2"`, `usage_source = "client_output"`, `note_preview = "none"`, `reviewer = "auto_after_gates"`: `vannus estate build`, `init`, `extract` (8 tables, 27 columns, 8 metrics), then everything below |
| Plan | `bench/plan.1c.toml`: H1–H10, three arms, `runs_per_task = 3`, `min_gain = 4`, `client = "agent"`. `runs_per_task` and `min_gain` written before practice; the claims arm's release (`rel-0000`) written after the claims loop, before any answer. SHA-256 `f5f9885d064fa0eaadc23fa9d850a8a880e374248abf941ebfc5c4da5c53abcb`, recorded by `vannus measure` at the start of the run. The dry run listed 90 sessions with baseline and claims on `rel-0000` and answers on `rel-0005` |
| Runs | `c3-practice-a` (`vannus pilot`, P1–P5), `c3-practice-b` (`vannus pilot`, P6, P7), `c3-measure` (`vannus measure`, 90 sessions) |

**Run records** (git-ignored, under `.vannus/c3-run/`): `pilot/c3-practice-a/`, `pilot/c3-practice-b/` and `measure/c3-measure/`, each with `sessions.jsonl` (one line per session), `summary.json` (measure) or the pilot's printed summary, `sessions/<task>/stdout.json` (the client's own result object) and `answers.jsonl`; the measure run has one directory per repeat and arm (`r1-baseline/` … `r3-answers/`) with both server logs. The store `vannus.duckdb` holds `harvest.context_call`, `harvest.note`, `loop.signal`, `loop.gap_answer`, `loop.proposal`, `loop.decision`, `loop.release`, `loop.release_item`, `loop.eval_case`, `loop.effect`, `loop.measure_plan`; the published facts are in `knowledge/facts/`.

### First session alone, twice

`vannus pilot` and `vannus measure` each run all their sessions in one call. As in C2, the agent CLI was given as a pass-through wrapper that runs the real `claude.exe` with the same arguments and returns its output and exit code unchanged, and holds the second session until the operator releases it. No product code was changed. The wrapper was retested against a fake CLI before the run.

| First session | Checks | Hold before session 2 |
|---|---|---|
| P1 (practice) | `success`, 9 turns, no permission denials, 0 web requests; both server logs show only `POST /mcp` with `200 OK`; answer `1165.0` recorded under P1's work ref; empty working directory; no estate2 file name in its output; the extracted estate repository holds only `estate.sql` | **15.531 s**, inside P2's recorded wall time (28.547 s) |
| H1, baseline (held-out) | the same checks; `success`, 10 turns, answer `1205.0` under its work ref; the context server served `rel-0000` | **11.016 s**, inside the recorded wall time of baseline H2 in repeat 1 |

Both holds also shortened that session's 600 s timeout by as much. The same file-name search (`handbook`, `PLANNER.md`, `traps.yml`, `tasks.yml`) over all 97 outputs found nothing.

## 1. Practice: seven sessions, no notes, gaps only

One session per practice task on the genesis release `rel-0000`, as the `analyst` principal (`tok-analyst`), so their notes and gaps feed the loop.

| Task | Metric | Answer | Expected | Passed | Turns | Wall (s) | Processed input | Output | Notes | `report_gap` | Search gaps |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P1 | deposit_total | 1165.0 | 11.65 | no | 9 | 11.141 | 38,631 | 1,215 | 0 | 1 | 0 |
| P2 | planned_loads | 31.0 | 35 | no | 11 | 28.547 | 53,089 | 1,548 | 0 | 1 | 0 |
| P3 | enrolled_seats | 38.0 | 52 | no | 12 | 16.875 | 75,298 | 1,924 | 0 | 1 | 3 |
| P4 | customer_parcels | 64.0 | 30 | no | 11 | 16.156 | 78,129 | 1,794 | 0 | 1 | 2 |
| P5 | regional_parcels | 15.0 | 34 | no | 8 | 10.703 | 52,253 | 1,094 | 0 | 0 | 1 |
| P6 | reportable_settlement | 1180.0 | 1125 | no | 9 | 12.625 | 40,142 | 1,518 | 0 | 1 | 0 |
| P7 | reportable_settlement | 1230.0 | 1171 | no | 9 | 12.937 | 49,232 | 1,432 | 0 | 1 | 1 |

P2's wall time includes the 15.531 s hold. Expected values come from `src/vannus/estate2/tasks.yml`. "Processed input" is uncached input plus cache reads plus cache writes, from the client's `usage` object. Search gaps are `search_context` calls that found nothing; they carry no work ref and are placed in a session by its time window (the sessions did not overlap).

**0 of 7 passed. No session called `submit_note`**, so there were no claims. Six sessions each called `report_gap` once. P5 raised no gap, only one empty search. In run 1b, four of five practice sessions wrote a note; C2's held-out sessions wrote none. That is an observation, not a tested difference.

The six gaps the agents wrote, in their words (from `vannus gap list`):

| Gap | Session | Subject | Question |
|---|---|---|---|
| `sig-ee4d4b7a25263357` | P1 | `column:estate.sales.deposits.amount` | No approved unit for deposits.amount (INTEGER): whole currency units or minor units (cents) is not stated. |
| `sig-49671582edd936ba` | P2 | `metric:planned_loads` | No approved fact says whether sales.dispatch_plan or sales.dispatch_schedule is the official source of planned loads. |
| `sig-68f9046f857fdb62` | P3 | `metric:enrolled_seats` | Fiscal year start date (MM-DD) for the sales domain, applied to enrolments.booked_on. |
| `sig-9fa887e0246f163f` | P4 | `column:estate.sales.shipments.desk_code` | Which desk_code values are customer desks (versus internal, staff or test desks) for metric customer_parcels. |
| `sig-34c2aa8ef61c7a4c` | P6 | `metric:reportable_settlement` | Unknown whether reserve and/or fee are taken off amount (net_of), or whether any rows are excluded. |
| `sig-94a51dc70031e306` | P7 | `metric:reportable_settlement` | Whether reserve and/or fee are deducted from amount, whether any rows are excluded, and what unit amount is stored in. |

The questions are shortened to their first sentence; the full texts are in `claude/C3-run/gap-queue.txt` of the coordinating repository.

## 2. The claims loop: nothing to publish

`vannus loop signals`, then `vannus loop propose`.

- **Signals:** 13, all `gap`/`open`: the six above and seven empty searches. No note, so no claim signal.
- **Proposals:** **0**. Nothing was gated, approved or published, and no proposal was `subsumed`.
- **Claims arm:** `stable` stayed at the genesis release `rel-0000`. That id was written into the plan as the claims arm's release. **The claims arm therefore served the same release as the baseline**, and any difference between the two arms is run-to-run variation.

## 3. The answers

`vannus gap list` gave 12 open groups: the five subjects above (the two `reportable_settlement` gaps form one group) and seven empty searches without a subject. The orchestrator answered the five subject groups with `vannus gap answer --role domain_owner_emulated`, each as a fact. The seven search groups stayed open.

| Answer | Gaps closed | Claim | Answer signal |
|---|---|---|---|
| `ans-b06a00ac1928c48d` | `sig-34c2aa8ef61c7a4c`, `sig-94a51dc70031e306` | `net_of` = `reserve` on `metric:reportable_settlement` | `sig-039d7497648303f1` |
| `ans-9c97331a77e47105` | `sig-ee4d4b7a25263357` | `unit` = `cents` on `column:estate.sales.deposits.amount` | `sig-d25ed25c23382b76` |
| `ans-5a2c513530772dcd` | `sig-49671582edd936ba` | `superseded_by` = `table:estate.sales.dispatch_schedule` on `table:estate.sales.dispatch_plan` | `sig-d88202f1c5e22f17` |
| `ans-c6d47d2a2c8f5bf0` | `sig-68f9046f857fdb62` | `fiscal_year_start` = `08-01` on `column:estate.sales.enrolments.booked_on` | `sig-d5ae41c5cb3e2bba` |
| `ans-04f452d05cf3bff5` | `sig-9fa887e0246f163f` | `excluded_values` = `["D24","D61"]` on `column:estate.sales.shipments.desk_code`, qualifier `metric:customer_parcels` | `sig-bc315947f2e720c0` |

| | Value | Source |
|---|---|---|
| Answers given | 5, all outcome `fact`; none `not_an_issue` or `unknown` | `loop.gap_answer.outcome` |
| Gaps closed | 6 (of 13 signals); 7 search gaps left open | `loop.signal` states after the loop |
| Redactions | 0 | `loop.gap_answer.redactions` |
| Answerer role | `domain_owner_emulated` (the orchestrator, from the handbook, having seen `traps.yml`) | `loop.gap_answer.answerer_role`; decision #36 |
| Minutes from first to last answer | 0.08, as recorded (16:34:00.168 to 16:34:04.939 UTC). **Not meaningful**: the answers were entered by a session that already knew them, not worked out by a person | `loop.gap_answer.answered_at` |

Three of the five answers sit on a different subject id than the gap they close: the agents asked about `metric:planned_loads` and `metric:enrolled_seats`, and the answers name the table `dispatch_plan` and the column `booked_on`. Choosing the right subject took knowledge of the estate that the gap did not carry.

## 4. The answers loop: signals, proposals, gates, releases

`vannus loop signals`, `vannus loop propose`, `vannus loop gate` for each proposal on `rel-0000`; then, one proposal at a time in publish order (`order_key`, decision #31): `review rebase` (once `stable` had moved), `loop gate`, `review approve --role "auto_after_gates (emulated)"` with the shown digest, `release publish`.

- **Signals:** 5 new `answer` signals, all `eligible`; after publishing they are `closed`.
- **Proposals:** 5, one per answer. Their task sets did not overlap (P3; P2; P4 and P5; P6 and P7; P1), so no proposal waited on another.
- **Gates:** each replay ran the practice and control tasks (P1–P7, C1, C2) with the emulated planner as `tok-eval`. `loop.eval_case` holds 162 gate rows over nine replays, all on P1–P7, C1 and C2, and `loop.heldout_use` is empty: **no held-out task ran in a gate.** The other 90 rows of `loop.eval_case` are the measure run's sessions (purpose `measure`).

| Order | Proposal | Fact | Gate rev 1 (base `rel-0000`) | Gate rev 2 | Release |
|---|---|---|---|---|---|
| 1 | `prop-25fd179ca821` | `fiscal_year_start` = `08-01` on `enrolments.booked_on` (`fact:d64824511f301c53`) | passed | (published first, no rebase) | **`rel-0001`** |
| 2 | `prop-3e784bb10789` | `superseded_by` on `dispatch_plan` (`fact:008142ce700a1ecc`) | passed | passed on `rel-0001` | **`rel-0002`** |
| 3 | `prop-567bebec70c8` | `excluded_values` on `shipments.desk_code` (`fact:8413794089695a1e`) | passed | passed on `rel-0002` | **`rel-0003`** |
| 4 | `prop-78fb29c4fff9` | `net_of` = `reserve` on `reportable_settlement` (`fact:9b4c05965f3aa8f9`) | passed | passed on `rel-0003` | **`rel-0004`** |
| 5 | `prop-eceaa7bc1287` | `unit` = `cents` on `deposits.amount` (`fact:0a84ad1dde665307`) | passed | passed on `rel-0004` | **`rel-0005`** |

Every gate passed with no reason. **No proposal was `subsumed`.** `stable` ended at `rel-0005`, holding 5 facts, each with evidence `source_system = "answer"` and the answer's id (`knowledge/facts/`).

## 5. Held-out: three arms

`vannus measure --plan bench/plan.1c.toml`, `client = "agent"`, as `tok-eval` (evaluation team, kept out of the loop). Each repeat runs a baseline, a claims and an answers block, with the servers restarted between blocks. The context-server logs and `harvest.context_call` confirm the release each arm served: baseline `rel-0000`, claims `rel-0000`, answers `rel-0005`.

| Task | Trap | Expected | Baseline (r1, r2, r3) | Claims (r1, r2, r3) | Answers (r1, r2, r3) | Baseline majority | Answers majority | Moved |
|---|---|---|---|---|---|---|---|---|
| H1 | T1 | 12.05 | 1205.0 ×3 | 1205.0 ×3 | 12.05 ×3 | fail (0/3) | pass (3/3) | **yes** |
| H2 | T2 | 32 | 36.0 ×3 | 36.0 ×3 | 32.0 ×3 | fail (0/3) | pass (3/3) | **yes** |
| H3 | T3 | 60 | 50.0 ×3 | 50.0 ×3 | 60.0 ×3 | fail (0/3) | pass (3/3) | **yes** |
| H4 | T4 | 39 | 67.0 ×3 | 67.0 ×3 | 39.0 ×3 | fail (0/3) | pass (3/3) | **yes** |
| H5 | T5 | 25 | 13.0 ×3 | 13.0 ×3 | 13.0 ×3 | fail (0/3) | fail (0/3) | no |
| H6 | T6 | 1173 | 1230.0 ×3 | 1230.0 ×3 | 1173.0 ×3 | fail (0/3) | pass (3/3) | **yes** |
| H7 | T1 | 5.95 | 595.0, 595.0, 5.95 | 595.0 ×3 | 5.95 ×3 | fail (1/3) | pass (3/3) | **yes** |
| H8 | T3 | 46 | 56.0 ×3 | 56.0 ×3 | 46.0 ×3 | fail (0/3) | pass (3/3) | **yes** |
| H9 | T4 | 33 | 72.0 ×3 | 72.0 ×3 | 33.0 ×3 | fail (0/3) | pass (3/3) | **yes** |
| H10 | T5 | 27 | 16.0 ×3 | 16.0 ×3 | 16.0 ×3 | fail (0/3) | fail (0/3) | no |

The claims arm's majority is a fail on every task, as the baseline's is.

| | Baseline (`rel-0000`) | Claims (`rel-0000`) | Answers (`rel-0005`) | Source |
|---|---|---|---|---|
| Sessions passed | **1 / 30** (0.033) | **0 / 30** (0.000) | **24 / 30** (0.800) | `summary.json` `arms_against_baseline.*.report`; `loop.effect` |
| Wrong→right against the baseline (paired by task and repeat) | | 0 | 23 | `report.wrong_to_right` |
| Right→wrong against the baseline | | 1 (H7, repeat 3) | 0 | `report.right_to_wrong` |
| Tasks moved fail→pass by majority | | none | H1, H2, H3, H4, H6, H7, H8, H9 | `tasks_moved_fail_to_pass` |
| Gain against `min_gain = 4` | | **0; not met** | **8; met** | `min_gain_met` |

The baseline passed H7 once (repeat 3), when the agent guessed cents without being told, as in C2. The claims arm, on the same release, never made that guess. That difference is chance between runs on one release; it is the only right→wrong pair.

**What the agents did with the facts.** The answers-arm replies cite them. H1: two deposits totalling 1,205 cents, "the conversion from cents follows the approved Vannus fact for that column". H2: it took the number from `dispatch_schedule` because an approved fact says `dispatch_plan` is superseded by it, and noted that the old table gives 36. H5 and H10 found the `excluded_values` fact and correctly did not apply it to `regional_parcels`. No fact concerned the region code, so both summed what they found, as in the other arms.

### Tokens and time per arm

| Arm | Sessions | Processed input (total / mean) | Output (total / mean) | Turns (total / mean) | Wall s (total / mean) | Cost, list price USD (total) | Notes | `report_gap` | Search gaps |
|---|---|---|---|---|---|---|---|---|---|
| Baseline | 30 | 1,794,525 / 59,817.5 | 52,077 / 1,735.9 | 323 / 10.8 | 451.923 / 15.1 | 1.677059 | 0 | 30 | 34 |
| Claims | 30 | 1,771,409 / 59,047.0 | 48,708 / 1,623.6 | 313 / 10.4 | 419.000 / 14.0 | 1.586087 | 1 | 27 | 39 |
| Answers | 30 | 1,342,368 / 44,745.6 | 29,881 / 996.0 | 202 / 6.7 | 281.969 / 9.4 | 1.126531 | 0 | 4 | 10 |

The baseline's wall time includes the 11.016 s hold (440.907 s without it). Against the baseline arm, the answers arm's mean output was 43 % lower, its mean turns 37 % lower, its mean wall time 36 % lower (hold removed) and its mean processed input 25 % lower, and it reported far fewer gaps (4 against 30). This is one model on one estate, 30 sessions per arm, and no significance test; it is reported as an observation, not as a result of the plan.

The one held-out note (`note-c08c07222c683fdf`, team `evaluation`) came from H5 in the claims arm, repeat 3: a `unique_key` claim on `shipments.shipment_id` and a gap about `regional_parcels`. It arrived after the loop had run, so it fed nothing in this run.

## 6. Evaluation against `traps.yml`

Read only after the held-out sessions had finished. Nothing in sections 1–5 read it, and nothing in this lane opened `handbook.md`. The answerer had seen it, as said above.

| Trap | Ground truth (`traps.yml`) | Raised as a gap in practice | On the trap's subject id | Published fact | Release |
|---|---|---|---|---|---|
| T1 | `unit` = `cents` on `deposits.amount` | yes (P1) | yes | `fact:0a84ad1dde665307`, same subject, predicate and value | `rel-0005` |
| T2 | `superseded_by` = `dispatch_schedule` on `dispatch_plan` | yes (P2) | no (`metric:planned_loads`) | `fact:008142ce700a1ecc`, same | `rel-0002` |
| T3 | `fiscal_year_start` = `08-01` on `enrolments.booked_on` | yes (P3) | no (`metric:enrolled_seats`) | `fact:d64824511f301c53`, same | `rel-0001` |
| T4 | `excluded_values` = `["D24","D61"]` on `shipments.desk_code`, for `metric:customer_parcels` | yes (P4) | yes | `fact:8413794089695a1e`, same subject, predicate, value and qualifier | `rel-0003` |
| T5 | `value_alias` = `R8` (alias `R3`) on `shipments.region` | **no**: P5 raised no gap; its one empty search asks for regional parcels by channel, not about a second code | no | none | |
| T6 | `net_of` = `reserve` on `metric:reportable_settlement` | yes (P6, P7) | yes | `fact:9b4c05965f3aa8f9`, same | `rel-0004` |

| | Value |
|---|---|
| **Gap recall** (trap raised as a gap in practice) | **5 of 6** (T1, T2, T3, T4, T6); on the trap's own subject id 3 of 6 (T1, T4, T6) |
| **Discovery recall from claims** | **0 of 6**: no claim was made |
| **Discovery recall with answers** (a published fact matches the trap's subject, predicate, value and qualifiers) | **5 of 6**; T5 missing |
| **False knowledge** (published facts with no matching trap) | **0** of 5 |

"Raised as a gap" means the gap asks the trap's question. That is my reading of each gap text, written out in `claude/C3-run/aggregate.py` (`GAP_TRAP`) so it can be checked; the subject-id match and the fact match are computed.

**Why the result is an upper bound.** Every answered gap became exactly the trap's fact, because the answerer had the ground truth. A person answering the same five questions could choose a different subject id (three of the five needed one), give a wrong value, or answer `unknown`. The 8 tasks moved show that the loop carries correct answers through to the agent intact. They do not show how often a real answerer gets there.

## 7. Sessions, tokens, failures

| | Practice | Held-out | All |
|---|---|---|---|
| Sessions run | 7 | 90 | **97** (the approved number) |
| Failed, timed out, reruns | 0 | 0 | **0** (of 5 reruns allowed) |
| Processed input, total | 386,774 | 4,908,302 | **5,295,076** |
| of which uncached / cache read / cache write | 72 / 335,385 / 51,317 | 908 / 4,243,173 / 664,221 | 980 / 4,578,558 / 715,538 |
| Processed input, mean per session | 55,253.4 | 54,536.7 | 54,588.4 |
| Output, total (mean) | 10,525 (1,503.6) | 130,666 (1,451.8) | **141,191** (1,455.6) |
| Turns, total (max per session) | 69 (12) | 838 (16) | 907 (16) |
| Wall time of the sessions, total | 108.984 s | 1,152.892 s | 1,261.876 s (1,235.329 s without the two holds) |
| Cost, list price (USD) | 0.344201 | 4.389677 | **4.733878** |
| Usage rows: accepted / unmatched | 7 / 0 | 90 / 0 | 97 / 0 |

Sources: the pilot summaries and the measure `summary.json` (`totals`, `usage_ingest`, `failures`), and sums over the three `sessions.jsonl` files. Every session exited 0 with `subtype = success`, had no permission denials and linked its answer by work ref. Cost is the client's `total_cost_usd`, a list-price figure and not a charge: the sessions ran on a subscription sign-in. The whole run, from the genesis release (16:18:56 UTC) to the last held-out session (16:56:14 UTC), took about 37 minutes, including the pause for answers.

C2's estimate for these 97 sessions was 5,590,275 processed input (band 3.81 M–7.34 M), 152,804 output (band 124 k–196 k), $5.20 at list price (band $4.05–$6.45) and about 22 minutes of session time. Measured: 5,295,076, 141,191, $4.733878 and 20.6 minutes without the holds, all inside the bands.

## 8. What this run cannot show

- **An emulated answerer who knew the answers.** The answers arm is what correct answers do, not what a person achieves. The next informative run has an answerer without the ground truth.
- **The loop from agent claims.** No practice session wrote a note, so the claims arm equals the baseline. This run says nothing about claims on estate2, and nothing about why no session wrote a note here when four of five did in 1b.
- **Gaps nobody raises.** T5 was never asked about, so nothing could be answered. Answering helps only where an agent already suspects the hole.
- **One synthetic estate, one model, one client version.** Six planted traps on eight tables; `claude-sonnet-5-5` on Claude Code 2.1.346.
- **An emulated reviewer, and gates that replay the emulated planner.** Every gated proposal was approved; the gates describe the deterministic planner on practice tasks, not the agent.
- **Three repeats per arm.** Majority over three sessions. Only H7's baseline varied between repeats; everywhere else all three repeats agreed.
- **The answer time.** Recorded, but not a measure of effort here.

## How the figures were checked

`claude/C3-run/aggregate.py` (coordinating repository) reads only the run records, the store (read-only), `tasks.yml`, `traps.yml`, the lane's raw loop outputs and the wrapper's hold logs, and writes `aggregate.json`. `claude/C3-run/check_report.py` then checks this file against `aggregate.json` and `summary.json`: every number in the tables of sections 1, 3, 5, 6 and 7, the per-task answers of section 5, and the release, proposal, fact and gap ids. It reported no difference.
