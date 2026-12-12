CREATE SCHEMA IF NOT EXISTS {catalog}.ontology;
CREATE TABLE {catalog}.ontology.type_registry (kind STRING NOT NULL, plane STRING NOT NULL, phase INT NOT NULL);
CREATE TABLE {catalog}.ontology.node (
  node_id STRING NOT NULL,          -- '<kind>:<natural key>', e.g. 'table:estate.sales.orders'
  kind STRING NOT NULL, name STRING NOT NULL, props_json STRING,
  truth_class STRING NOT NULL,      -- observed | asserted
  status STRING NOT NULL,           -- observed: live|gone|suspended; asserted: candidate|approved|stale|rejected|withdrawn
  domain STRING,                    -- asserted only
  valid_from TIMESTAMP NOT NULL, valid_to TIMESTAMP, last_verified_at TIMESTAMP);
CREATE TABLE {catalog}.ontology.edge (
  edge_id STRING NOT NULL,          -- 'edge:<src_id>|<rel>|<dst_id>'
  src_id STRING NOT NULL, rel STRING NOT NULL, dst_id STRING NOT NULL, props_json STRING,
  truth_class STRING NOT NULL, status STRING NOT NULL,
  valid_from TIMESTAMP NOT NULL, valid_to TIMESTAMP, last_verified_at TIMESTAMP);
CREATE TABLE {catalog}.ontology.evidence (
  evidence_id STRING NOT NULL, subject_id STRING NOT NULL,
  source_system STRING NOT NULL,    -- estate_catalog | sql_parse | git | metric_contract | note | receipt | context_log
  source_ref STRING NOT NULL,       -- a pointer, never content
  extractor STRING NOT NULL, observed_at TIMESTAMP NOT NULL);
