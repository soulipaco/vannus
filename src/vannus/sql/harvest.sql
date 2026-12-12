CREATE SCHEMA IF NOT EXISTS {catalog}.harvest_restricted;
CREATE TABLE {catalog}.harvest_restricted.usage_request (
  request_id STRING NOT NULL, event_time TIMESTAMP NOT NULL, requester STRING NOT NULL,
  destination_model STRING, input_tokens BIGINT, output_tokens BIGINT, status_code INT,
  auth_mode STRING, work_ref STRING, coding_agent STRING);
CREATE TABLE {catalog}.harvest_restricted.work (
  work_ref STRING NOT NULL, principal STRING NOT NULL, task_kind STRING NOT NULL,
  issued_at TIMESTAMP NOT NULL, expires_at TIMESTAMP NOT NULL);
CREATE SCHEMA IF NOT EXISTS {catalog}.harvest;    -- no column here identifies a person
CREATE TABLE {catalog}.harvest.context_call (
  call_id STRING NOT NULL, session_key STRING, team STRING, called_at TIMESTAMP NOT NULL,
  tool STRING NOT NULL, query STRING, returned_ids_json STRING, release_id STRING,
  outcome STRING NOT NULL);         -- ok | gap | not_available | invalid
CREATE TABLE {catalog}.harvest.note (
  note_id STRING NOT NULL, session_key STRING, team STRING, work_ref STRING,
  received_at TIMESTAMP NOT NULL, purpose STRING, claims_json STRING, gaps_json STRING, redactions INT);
CREATE TABLE {catalog}.harvest.receipt (
  receipt_id STRING NOT NULL, work_ref STRING, kind STRING NOT NULL,   -- check | review
  check_id STRING, artifact_rev STRING, plan_json STRING, outcome STRING NOT NULL,  -- fail | pass | accepted | rejected
  received_at TIMESTAMP NOT NULL, matched BOOLEAN NOT NULL);
CREATE TABLE {catalog}.harvest.usage_daily (
  usage_date STRING NOT NULL, team STRING, coding_agent STRING, model STRING, purpose STRING,
  sessions INT, requests BIGINT, input_tokens BIGINT, output_tokens BIGINT);
CREATE TABLE {catalog}.harvest.level_policy (
  scope_type STRING, scope_id STRING, level INT NOT NULL, track STRING NOT NULL,   -- knowledge | security
  reason STRING NOT NULL, approved_by_roles_json STRING, valid_from TIMESTAMP NOT NULL, valid_to TIMESTAMP NOT NULL);
