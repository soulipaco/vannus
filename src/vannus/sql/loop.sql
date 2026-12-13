CREATE SCHEMA IF NOT EXISTS {catalog}.loop;
CREATE TABLE {catalog}.loop.signal (
  signal_id STRING NOT NULL, kind STRING NOT NULL,  -- correction | note_claim | gap | answer
  subject_id STRING NOT NULL, predicate STRING, value STRING, domain STRING,
  work_refs_json STRING, check_passed BOOLEAN, state STRING NOT NULL,  -- open | eligible | proposed | closed
  first_seen TIMESTAMP, last_seen TIMESTAMP);
CREATE TABLE {catalog}.loop.proposal (
  proposal_id STRING NOT NULL, rev INT NOT NULL, signal_ids_json STRING, base_release_id STRING NOT NULL,
  bundle_json STRING NOT NULL, digest STRING NOT NULL, state STRING NOT NULL,
  -- drafted | gate_failed | gated | approved | rejected | published | subsumed
  gate_json STRING, created_at TIMESTAMP NOT NULL);
CREATE TABLE {catalog}.loop.decision (
  proposal_id STRING NOT NULL, rev INT NOT NULL, digest STRING NOT NULL, decision STRING NOT NULL,
  reviewer_role STRING NOT NULL, reason STRING, decided_at TIMESTAMP NOT NULL);
CREATE TABLE {catalog}.loop.release (
  release_id STRING NOT NULL, parent_id STRING, kind STRING NOT NULL,   -- genesis | publish | rollback
  proposal_id STRING, digest STRING, git_commit STRING, created_at TIMESTAMP NOT NULL,
  order_key STRING);                                                    -- publish: the proposal's publish-order key
CREATE TABLE {catalog}.loop.release_item (release_id STRING NOT NULL, fact_id STRING NOT NULL);
CREATE TABLE {catalog}.loop.channel (name STRING NOT NULL, release_id STRING NOT NULL, moved_at TIMESTAMP NOT NULL);
CREATE TABLE {catalog}.loop.stop (fact_id STRING NOT NULL, reason STRING NOT NULL, stopped_at TIMESTAMP NOT NULL, lifted_at TIMESTAMP);
CREATE TABLE {catalog}.loop.eval_case (
  eval_run_id STRING NOT NULL, purpose STRING NOT NULL,  -- gate | measure
  task_id STRING NOT NULL, arm STRING NOT NULL,          -- baseline | candidate | release
  sql_text STRING, value DOUBLE, passed BOOLEAN, applied_fact_ids_json STRING);
CREATE TABLE {catalog}.loop.heldout_use (task_id STRING NOT NULL, consumed_at TIMESTAMP NOT NULL, reason STRING);
CREATE TABLE {catalog}.loop.measure_plan (plan_path STRING NOT NULL, plan_digest STRING NOT NULL, first_run_at TIMESTAMP NOT NULL);
CREATE TABLE {catalog}.loop.gap_answer (
  answer_id STRING NOT NULL, gap_ids_json STRING NOT NULL,
  outcome STRING NOT NULL,                                              -- fact | not_an_issue | unknown
  claim_json STRING, reason STRING, answerer_role STRING NOT NULL,      -- a role, never a name
  redactions INT, signal_id STRING, answered_at TIMESTAMP NOT NULL);
CREATE TABLE {catalog}.loop.effect (
  proposal_id STRING NOT NULL, metric STRING NOT NULL, value_before DOUBLE, value_after DOUBLE,
  n_before INT, n_after INT, measured_at TIMESTAMP NOT NULL);
