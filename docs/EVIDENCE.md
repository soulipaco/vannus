# Evidence: phase 1a demo

Written by `uv run vannus demo`. Every value below was read from the run; the run uses a fixed clock starting 2026-01-12 09:00 UTC, so release ids, digests and commits repeat across runs. **Maturity: emulated.** The planner is the deterministic client of DESIGN §7.7, the reviewer is this script, and the estate is synthetic.

## Behaviours checked

| # | Behaviour (DESIGN §7.9) | Holds | Observed |
|---|---|---|---|
| 2 | baseline is wrong | yes | every task returns its section 7.8 baseline; P1-P5 and H1-H6 fail, C1 passes |
| 3 | extraction is observed and idempotent | yes | first run added 71 rows; second run added 0, closed 0 |
| 4 | linking without guessing | yes | first ingest IngestReport(accepted=3, duplicates=1, unmatched=1, rejected=0); re-run IngestReport(accepted=0, duplicates=5, unmatched=0, rejected=0) |
| 5 | verified correction drafts a fact | yes | prop-80e8294c8ac2: join_role = filter_only about edge:table:estate.sales.orders/JOINS_WITH/table:estate.sales.order_lines, qualifiers {'metric': 'metric:order_value'} |
| 6 | a draft is invisible | yes | get_asset facts: 0; asserted search items: 0; P4 = 3600 |
| 7 | the gate replays with controls | yes | eval-db263a144a7d: P4 3600 -> 1800, C1 4, gate tasks C1, P1, P2, P3, P4, P5 |
| 8 | the gate rejects a harmful candidate | yes | reasons ['control_changed']; C1 would return 2 |
| 9 | rejection has no effect | yes | stable still rel-0000; all 12 task outputs equal the baseline |
| 10 | approval binds to the digest | yes | wrong digest -> DigestMismatch, 0 decisions recorded; approve, revise, publish -> NotApproved |
| 11 | publish changes the next task | yes | rel-0002 commit 21477e633263 holds facts/08d3f80f1d34302f.json; P4 = 1800, H4 = 500, C1 = 4 |
| 12 | stale base refuses | yes | T5 -> rel-0001; T4 on the old base -> StaleBase, channel unchanged; after rebase, gate and approval T4 -> rel-0002 |
| 13 | unrelated fact changes nothing | yes | gate reasons ['no_tagged_tasks']; rel-0005: all 12 sales task SQL byte-identical |
| 14 | every trap can be learned | yes | P1-P5, H1-H6 and C1 pass on rel-0008 |
| 15 | support thresholds hold | yes | T1 claim from one work ref: signal state open |
| 16 | rollback restores | yes | rel-0003 equals rel-0001: P4 = 3600, P5 = 7 |
| 17 | stop is immediate and separate | yes | stopped: P4 = 3600; lifted: P4 = 1800; no new release |
| 18 | change makes facts stale | yes | extract added 3, closed 3; verify checked 6, stale ['fact:596672512a4644a9']; P3 = 4400 |

## Before and after

Before: the genesis release `rel-0000` (observed rows only). After: `rel-0008`, with T1–T5 and the inventory fact approved. Expected values are the hidden `expected` field of `vannus/bench/tasks.yml`.

| Task | Split | §7.8 baseline | Before | After | Expected | Before passes | After passes | Facts applied after |
|---|---|---|---|---|---|---|---|---|
| P1 | practice | 300 | 300 | 3 | 3 | no | yes | 3 |
| H1 | heldout | 250 | 250 | 2.50 | 2.50 | no | yes | 3 |
| P2 | practice | 3500 | 3500 | 0 | 0 | no | yes | 3 |
| H2 | heldout | 0 | 0 | 2 | 2 | no | yes | 1 |
| P3 | practice | 4400 | 4400 | 3500 | 3500 | no | yes | 2 |
| H3 | heldout | 1100 | 1100 | 550 | 550 | no | yes | 2 |
| P4 | practice | 3600 | 3600 | 1800 | 1800 | no | yes | 2 |
| H4 | heldout | 1000 | 1000 | 500 | 500 | no | yes | 2 |
| P5 | practice | 8 | 8 | 7 | 7 | no | yes | 1 |
| H5 | heldout | 2 | 2 | 1 | 1 | no | yes | 1 |
| H6 | heldout | 3600 | 3600 | 1900 | 1900 | no | yes | 2 |
| C1 | control | 4 | 4 | 4 | 4 | yes | yes | 1 |

## Held-out measurement

Plan: tasks H1–H6, 1 run each, min_gain 3, deterministic client. Arms: genesis `rel-0000` and stable `rel-0008`.

| Tasks | Runs per arm | Passed on genesis | Passed on stable | Wrong→right | Right→wrong |
|---|---|---|---|---|---|
| 6 | 6 | 0 | 6 | 6 | 0 |

These held-out tasks were designed together with the traps, so this is a check of the mechanism, not a measure of value; phase 1b measures value with a real agent.

## Harvest

- Receipts ingested: first run 3 accepted, 1 duplicate, 1 unmatched, 0 rejected; re-run 0 accepted, 5 duplicates, 0 unmatched.
- Unmatched share: 1 of 4 stored receipts carry no issued work ref and never produce a signal.
- Context-server calls logged: 607 (including the gate's and the measurement's own calls).

## Gate replay of the T4 proposal

Eval run `eval-db263a144a7d`: practice and control tasks only, base release and candidate channel.

| Task | Base value | Candidate value | Same SQL |
|---|---|---|---|
| C1 | 4 | 4 | yes |
| P1 | 300 | 300 | no |
| P2 | 3500 | 3500 | yes |
| P3 | 4400 | 4400 | yes |
| P4 | 3600 | 1800 | no |
| P5 | 8 | 8 | yes |

Revised without its metric qualifier, the same fact failed with ['control_changed']: C1 would return 2 instead of 4.

## Releases

| Release | Parent | Kind | Proposal | Commit |
|---|---|---|---|---|
| rel-0000 |  | genesis |  | bb9c3b8cd5ab |
| rel-0001 | rel-0000 | publish | prop-e9ed0cbe838a | bac4f6b49180 |
| rel-0002 | rel-0001 | publish | prop-80e8294c8ac2 | 21477e633263 |
| rel-0003 | rel-0002 | rollback |  | 21b9d219b2bc |
| rel-0004 | rel-0003 | rollback |  | c94f67bbf58c |
| rel-0005 | rel-0004 | publish | prop-bc52dbf7fd3a | 0935ff1055f5 |
| rel-0006 | rel-0005 | publish | prop-1b9af5372e06 | 37806491b0e7 |
| rel-0007 | rel-0006 | publish | prop-31ab8a24cff9 | 3294a5fad35a |
| rel-0008 | rel-0007 | publish | prop-a3de897379d8 | 360d05ef7ba1 |

The rollback `rel-0003` restored `rel-0001` (T5 only): P4 returned 3600 and P5 7. `rel-0004` rolled forward to `rel-0002`.
