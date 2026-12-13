# Privacy: every stored field (phase 1a, with the phase-1b additions)

What Vannus stores at **level 1**, the only level phase 1 accepts (`harvest_level = 1`; any other value is a `ConfigError`). The position behind it is DESIGN §3 and is not legal advice. Everything here runs on a laptop with a synthetic estate and synthetic principals (`analyst1`, `finance1`, `evaluator`); no real person's data is involved.

**Rules the code keeps**

- No prompt, response, file content or tool output is stored. A usage row with any field outside the `usage_request` columns is rejected whole; only a reason code goes to the log.
- Every free-text string an agent sends (`submit_note` fields, `search_context` queries, `report_gap` text) passes through the redactor before storage. It replaces secrets, connection strings, e-mail addresses, phone numbers and person references with `[redacted:<kind>]`. The patterns are heuristics, not a guarantee.
- Identity comes from the bearer token, never from an argument. `harvest`, `ontology` and `loop` hold no column that names a person; the only person-level tables are in `harvest_restricted`.
- A denied asset and an absent one get the same answer (`{"status": "not_available"}`).
- Links between a session, a receipt and a usage row exist only through an issued `work_ref`. A `work_ref` stored in `harvest` can be resolved to a principal only by someone who can read `harvest_restricted.work`.

**Pseudonyms.** `session_key` is HMAC-SHA-256 (first 16 hex) of the principal name and the UTC date, keyed by the environment variable named in `pseudonym_key_env` (default `VANNUS_PSEUDONYM_KEY`). Without that variable each server process uses a random key, so keys cannot be linked across processes. A pseudonym is still personal data (DESIGN §3.3 point 1).

**Team.** Stored team = the principal's `team` in `estate/principals.yml` if it has one, else its first role. Only the synthetic evaluation principal has its own team (`evaluation`), so gate and measurement traffic is kept out of session statistics and of the loop's signals. In a small team an aggregate can still point to one person.

Tests named below are in `tests/unit/` (implementation lane). Behaviour numbers refer to the contract test of DESIGN §7.9, written separately in `tests/contract/`.

## `{catalog}.harvest_restricted` — identified, security track, few readers

| Table.column | What it holds | Personal | Guarded by |
|---|---|---|---|
| usage_request.request_id | Gateway request id; from client output (phase 1b) `<session_id>:<model>` | no | `test_harvest.py::test_usage_level_1_stores_no_content`; client output keeps only these columns: `test_client_output.py::test_rows_hold_only_level_one_columns`, `test_client_output.py::test_ingest_stores_no_content` |
| usage_request.event_time | When the request ran | with requester | same; retention: `test_privacy_doc.py::test_usage_retention` |
| usage_request.requester | Principal name | **yes** | lives only here: `test_harvest.py::test_no_person_columns_outside_restricted` |
| usage_request.destination_model | Model name | with requester | — |
| usage_request.input_tokens, output_tokens | Token counts; from client output, input = uncached + cache reads + cache writes | with requester | `test_client_output.py::test_rows_hold_only_level_one_columns` |
| usage_request.status_code, auth_mode | HTTP status, OAuth or token | with requester | — |
| usage_request.work_ref | Issued work ref, if any | with requester | linking only through issued refs: `test_harvest.py::test_receipts_link_only_through_issued_refs` |
| usage_request.coding_agent | Client name | with requester | — |
| work.work_ref | Random ref (`wr-` + 32 hex) | with principal | `test_harvest.py::test_work_refs` |
| work.principal | Principal name | **yes** | lives only here (see above) |
| work.task_kind | Free category given at issue | no | — |
| work.issued_at, expires_at | Issue time, expiry (default 24 h) | with principal | `test_harvest.py::test_work_refs` |

Retention: `vannus.harvest.usage.apply_retention` deletes usage rows older than `retention_usage_days` (default 90). Phase 1 does not schedule it; the operator runs it.

## `{catalog}.harvest` — pseudonymous, knowledge track

| Table.column | What it holds | Personal | Guarded by |
|---|---|---|---|
| context_call.call_id | Random id | no | `test_server.py::test_every_call_writes_one_row` |
| context_call.session_key | HMAC pseudonym (see above) | pseudonym | same |
| context_call.team | Team (see above) | aggregate | same |
| context_call.called_at | Call time | with session_key | same |
| context_call.tool | Tool name | no | same |
| context_call.query | `search_context`: the query, **redacted**; `get_asset`: the node id; `report_gap`: redacted JSON of subject, missing, work ref | free text, redacted | `test_server.py::test_queries_are_stored_redacted`; behaviour 24 |
| context_call.returned_ids_json | Ids returned (never content) | no | — |
| context_call.release_id | Release answered from | no | — |
| context_call.outcome | ok, gap, not_available, invalid | no | `test_server.py::test_invalid_args_and_tokens` |
| note.note_id | Content hash id | no | `test_server.py::test_submit_note_reasons_and_redaction` |
| note.session_key, team | As above | pseudonym | same |
| note.work_ref | The work ref the agent gave | link to restricted | same |
| note.received_at | Arrival time | with session_key | — |
| note.purpose | Closed category | no | `test_server.py::test_submit_note_schema` |
| note.claims_json | Accepted claims (typed, statement ≤ 300 chars), **redacted** | free text, redacted | `test_server.py::test_submit_note_reasons_and_redaction`; behaviour 24 |
| note.gaps_json | Gaps, **redacted** | free text, redacted | same |
| note.redactions | Count of replacements | no | same |
| receipt.receipt_id, kind, check_id, artifact_rev, outcome | Typed receipt fields | no | `test_harvest.py::test_receipts_link_only_through_issued_refs` |
| receipt.work_ref | Work ref from the receipt | link to restricted | same |
| receipt.plan_json | Plan descriptor, closed vocabulary, no free text | no | `tests/unit/test_harvest.py` (malformed plans rejected) |
| receipt.received_at, matched | Ingest time (file order kept), whether the ref was issued | no | same |
| usage_daily.* | Team-day aggregates: date, team, client, model, purpose, sessions, requests, tokens | aggregate | `test_harvest.py::test_usage_level_1_stores_no_content` |
| level_policy.* | Scoped exceptions above level 1 (unused in phase 1) | no | `test_config_store.py::test_out_of_range` (level ≠ 1 refused) |

## `{catalog}.ontology` — about assets, never people

| Table.column | What it holds | Personal | Guarded by |
|---|---|---|---|
| type_registry.kind, plane, phase | Kind registry from `ontology/types.yml` | no | `test_config_store.py::test_catalog_is_configuration` |
| node.node_id, kind, name, props_json | Observed estate objects (tables, columns, metrics, repository, code units, job) and facts | no; a fact's props carry its redacted statement and evidence pointers | gate `personal_data`: `test_loop.py::test_automatic_gate_reasons`; claims about a person are refused: `test_server.py::test_submit_note_reasons_and_redaction` |
| node.truth_class, status, domain | observed or asserted, lifecycle, fact domain | no | `test_loop.py::test_verify_marks_stale` |
| node.valid_from, valid_to, last_verified_at | Version times | no | `test_estate_extract.py::test_rename_closes_and_adds` |
| edge.* | Relations between ids, props such as join columns | no | `test_estate_extract.py::test_extraction_ids_and_idempotence` |
| evidence.* | Pointer to where a row was seen (never content) | no | same |

## `{catalog}.loop` — the loop's own record

| Table.column | What it holds | Personal | Guarded by |
|---|---|---|---|
| signal.* | Typed signal, subject id, support as a list of work refs, state | work refs link to restricted | `test_loop.py::test_signal_thresholds` |
| proposal.* | Bundle (facts, evidence pointers), digest, gate result | no | `test_loop.py::test_bundle_schema` |
| decision.* | Approve or reject, the **role** of the reviewer (not a name), reason, time | role only | `test_loop.py::test_digest_binding_and_void_on_revise` |
| release.*, release_item.*, channel.* | Releases, their facts, the stable channel; a publish records its proposal's publish-order key (`order_key`, phase 1c) | no | `test_loop.py::test_rollback_stop_lift`; `test_phase1c.py::test_publish_order_on_overlapping_proposals` |
| gap_answer.* | A person's answer to gaps (phase 1c): gap ids, outcome (`fact`, `not_an_issue`, `unknown`), the redacted claim or reason, the answer signal, time, and the **role** of the answerer (never a name) | role only; strings redacted, a role that looks like a person or contact is refused | `test_phase1c.py::test_answer_records_role_only_and_redacts` |
| stop.* | Stopped facts, reason, times | no | same |
| eval_case.* | Gate and measurement runs: task, arm, SQL, value, pass | no | `test_loop.py::test_draft_invisible_gate_and_publish` |
| heldout_use.*, measure_plan.*, effect.* | Held-out discipline and measured effect | no | `test_measure_bench_demo.py::test_measure_plan_discipline` |

## Outside the database

| Where | What | Personal |
|---|---|---|
| `data_dir/knowledge/facts/*.json` | One canonical JSON file per fact in the current release; commits authored by `vannus-publisher` | no |
| `data_dir/estate_repo/estate.sql` | The synthetic estate's SQL | no |
| `data_dir/estate.duckdb` | The synthetic estate | synthetic only |

### Phase 1b files (bench server and pilot runner)

The bench server and the pilot write files, never tables. Everything in them is synthetic; the data directory is git-ignored.

| Where | What | Personal |
|---|---|---|
| `data_dir/bench/answers.jsonl`, or the run's `answers.jsonl` | Per `submit_answer`: random id, task id, the number, the work ref if given, time. No principal. | work ref links to restricted |
| `data_dir/pilot/<run>/mcp.json` | The two server addresses; the token as `${VANNUS_TOKEN}`, or the synthetic pilot token with `--token-in-config` | no |
| `data_dir/pilot/<run>/sessions/<task>/stdout.json` | The client's full JSON output, **including the agent's final reply text**. Kept for debugging the pilot; never ingested. Only token counts reach `usage_request`. | synthetic only; at work this file would be level-2 content (DESIGN §3.2) |
| `data_dir/pilot/<run>/sessions/<task>/stderr.txt`, `*-server.log` | Client and server diagnostics | synthetic only |
| `data_dir/pilot/<run>/usage.jsonl` | The usage rows handed to `ingest_usage`: level-1 columns only | with requester |
| `data_dir/pilot/<run>/sessions.jsonl`, `summary.json` | Per session: task, model, work ref, times, token counts, turns, answer, pass, counts of notes and gaps, failures. No reply text, no principal. | work ref links to restricted |

Coverage of this file: `test_privacy_doc.py::test_privacy_doc_lists_every_table` fails when a table is added to the DDL without a row here.
