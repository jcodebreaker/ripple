CREATE TABLE IF NOT EXISTS entity (
  entity_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  short_name TEXT NOT NULL,
  ticker TEXT NOT NULL,
  yf_symbol TEXT NOT NULL UNIQUE,
  alt_yf_symbol TEXT,
  country TEXT NOT NULL,
  calendar TEXT NOT NULL,
  currency TEXT NOT NULL,
  role TEXT NOT NULL,
  role_class TEXT NOT NULL,
  is_hub INTEGER NOT NULL,
  founder_led INTEGER NOT NULL DEFAULT 0,
  cik TEXT,
  aliases_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS document (
  doc_id TEXT PRIMARY KEY,
  url TEXT NOT NULL,
  title TEXT NOT NULL,
  publisher TEXT NOT NULL,
  form_type TEXT,
  tier TEXT NOT NULL,
  published_at TEXT,
  fetched_at TEXT NOT NULL,
  sha256 TEXT NOT NULL UNIQUE,
  storage_path TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fetch_cache (
  url TEXT PRIMARY KEY,
  doc_id TEXT NOT NULL REFERENCES document(doc_id),
  fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS claim (
  claim_id TEXT PRIMARY KEY,
  doc_id TEXT NOT NULL REFERENCES document(doc_id),
  span_start INTEGER NOT NULL,
  span_end INTEGER NOT NULL,
  quote TEXT NOT NULL,
  slot_kind TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  object_id TEXT,
  value REAL,
  unit TEXT NOT NULL,
  period TEXT,
  extractor_model TEXT NOT NULL,
  verifier_result TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS edge (
  edge_version_id INTEGER PRIMARY KEY AUTOINCREMENT,
  edge_id TEXT NOT NULL,
  src_id TEXT NOT NULL REFERENCES entity(entity_id),
  dst_id TEXT NOT NULL REFERENCES entity(entity_id),
  type TEXT NOT NULL,
  exposure_kind TEXT NOT NULL,
  exposure_basis TEXT NOT NULL,
  exposure_mean REAL NOT NULL,
  exposure_n_eff REAL NOT NULL,
  p_exists REAL NOT NULL,
  sign_prior REAL NOT NULL,
  lag_class TEXT NOT NULL,
  period TEXT NOT NULL,
  confidence REAL NOT NULL,
  tier TEXT NOT NULL,
  review_status TEXT NOT NULL DEFAULT 'auto',
  inferred INTEGER NOT NULL,
  derivation TEXT,
  valid_from TEXT NOT NULL,
  valid_to TEXT,
  recorded_at TEXT NOT NULL,
  superseded_at TEXT,
  pipeline_version TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS edge_current ON edge (edge_id, superseded_at);
CREATE INDEX IF NOT EXISTS edge_src ON edge (src_id);
CREATE INDEX IF NOT EXISTS edge_dst ON edge (dst_id);

CREATE TABLE IF NOT EXISTS edge_evidence (
  edge_version_id INTEGER NOT NULL REFERENCES edge(edge_version_id),
  claim_id TEXT NOT NULL REFERENCES claim(claim_id),
  weight REAL NOT NULL,
  PRIMARY KEY (edge_version_id, claim_id)
);

CREATE TABLE IF NOT EXISTS price_bar (
  symbol TEXT NOT NULL,
  day TEXT NOT NULL,
  close REAL NOT NULL,
  adj_close REAL NOT NULL,
  volume REAL NOT NULL,
  source TEXT NOT NULL,
  PRIMARY KEY (symbol, day)
);

CREATE TABLE IF NOT EXISTS market_state (
  entity_id TEXT NOT NULL REFERENCES entity(entity_id),
  as_of TEXT NOT NULL,
  last_close REAL NOT NULL,
  mcap_usd REAL,
  vol_ewma_annual REAL NOT NULL,
  idio_vol_daily REAL NOT NULL,
  beta_market REAL NOT NULL,
  beta_theme REAL NOT NULL,
  implied_vol_annual REAL NOT NULL,
  iv_source TEXT NOT NULL,
  price_source TEXT NOT NULL,
  PRIMARY KEY (entity_id, as_of)
);

CREATE TABLE IF NOT EXISTS event (
  event_id TEXT PRIMARY KEY,
  shock_class TEXT NOT NULL,
  entity_id TEXT,
  yf_symbol TEXT NOT NULL,
  name TEXT NOT NULL,
  event_date TEXT NOT NULL,
  features_json TEXT NOT NULL,
  magnitude REAL,
  source_url TEXT NOT NULL,
  quote TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_reaction (
  event_id TEXT NOT NULL REFERENCES event(event_id),
  window_name TEXT NOT NULL,
  series TEXT NOT NULL,
  car_pct REAL NOT NULL,
  z REAL NOT NULL,
  sigma_daily REAL NOT NULL,
  PRIMARY KEY (event_id, window_name, series)
);

CREATE TABLE IF NOT EXISTS model_param (
  name TEXT NOT NULL,
  pipeline_version TEXT NOT NULL,
  dist_kind TEXT NOT NULL,
  params_json TEXT NOT NULL,
  source TEXT NOT NULL,
  n_obs INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL,
  fitted_at TEXT NOT NULL,
  PRIMARY KEY (name, pipeline_version)
);

CREATE TABLE IF NOT EXISTS spec_version (
  run_id TEXT NOT NULL,
  spec_version INTEGER NOT NULL,
  spec_hash TEXT NOT NULL,
  spec_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (run_id, spec_version)
);

CREATE TABLE IF NOT EXISTS snapshot (
  run_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  stage TEXT NOT NULL,
  snapshot_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (run_id, version)
);

CREATE TABLE IF NOT EXISTS forecast_ledger (
  seq INTEGER PRIMARY KEY,
  ledger_id TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  run_id TEXT NOT NULL,
  snapshot_id TEXT NOT NULL,
  entry_json TEXT NOT NULL,
  prev_hash TEXT NOT NULL,
  entry_hash TEXT NOT NULL UNIQUE
);

CREATE TRIGGER IF NOT EXISTS forecast_ledger_no_update
BEFORE UPDATE ON forecast_ledger
BEGIN
  SELECT RAISE(ABORT, 'forecast_ledger is append-only');
END;

CREATE TRIGGER IF NOT EXISTS forecast_ledger_no_delete
BEFORE DELETE ON forecast_ledger
BEGIN
  SELECT RAISE(ABORT, 'forecast_ledger is append-only');
END;

CREATE TABLE IF NOT EXISTS query_ledger (
  run_id TEXT NOT NULL,
  query_norm TEXT NOT NULL,
  agent_id TEXT NOT NULL,
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (run_id, query_norm)
);

CREATE TABLE IF NOT EXISTS run (
  run_id TEXT PRIMARY KEY,
  question TEXT NOT NULL,
  title TEXT NOT NULL,
  status TEXT NOT NULL,
  stage TEXT,
  n_runs INTEGER,
  research_mode TEXT NOT NULL,
  parent_run_id TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT,
  cost_usd REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS run_event (
  run_id TEXT NOT NULL REFERENCES run(run_id),
  seq INTEGER NOT NULL,
  ts TEXT NOT NULL,
  type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  PRIMARY KEY (run_id, seq)
);

CREATE TABLE IF NOT EXISTS profile_fact (
  fact_version_id INTEGER PRIMARY KEY AUTOINCREMENT,
  fact_id TEXT NOT NULL,
  entity_id TEXT NOT NULL REFERENCES entity(entity_id),
  kind TEXT NOT NULL,
  fact_json TEXT NOT NULL,
  valid_from TEXT NOT NULL,
  valid_to TEXT,
  recorded_at TEXT NOT NULL,
  superseded_at TEXT
);

CREATE INDEX IF NOT EXISTS profile_fact_current ON profile_fact (fact_id, superseded_at);
CREATE INDEX IF NOT EXISTS profile_fact_entity ON profile_fact (entity_id, kind);

CREATE TABLE IF NOT EXISTS profile_fact_evidence (
  fact_version_id INTEGER NOT NULL REFERENCES profile_fact(fact_version_id),
  claim_id TEXT NOT NULL REFERENCES claim(claim_id),
  PRIMARY KEY (fact_version_id, claim_id)
);

CREATE TABLE IF NOT EXISTS profile_status (
  entity_id TEXT PRIMARY KEY REFERENCES entity(entity_id),
  status_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS filing_seen (
  entity_id TEXT NOT NULL,
  accession TEXT NOT NULL,
  seen_at TEXT NOT NULL,
  PRIMARY KEY (entity_id, accession)
);

CREATE TABLE IF NOT EXISTS review_queue (
  item_id TEXT PRIMARY KEY,
  item_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS graph_change (
  seq INTEGER PRIMARY KEY,
  change_id TEXT NOT NULL UNIQUE,
  at TEXT NOT NULL,
  subject_kind TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  change_json TEXT NOT NULL,
  prev_hash TEXT NOT NULL,
  entry_hash TEXT NOT NULL UNIQUE
);

CREATE INDEX IF NOT EXISTS graph_change_subject ON graph_change (subject_id, seq);

CREATE TRIGGER IF NOT EXISTS graph_change_no_update
BEFORE UPDATE ON graph_change
BEGIN
  SELECT RAISE(ABORT, 'graph_change is append-only');
END;

CREATE TRIGGER IF NOT EXISTS graph_change_no_delete
BEFORE DELETE ON graph_change
BEGIN
  SELECT RAISE(ABORT, 'graph_change is append-only');
END;

CREATE TRIGGER IF NOT EXISTS graph_change_next_seq
BEFORE INSERT ON graph_change
WHEN NEW.seq IS NOT (SELECT COALESCE(MAX(seq), 0) + 1 FROM graph_change)
BEGIN
  SELECT RAISE(ABORT, 'graph_change is append-only');
END;

CREATE TABLE IF NOT EXISTS graph_change_head (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  seq INTEGER NOT NULL,
  entry_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS judgement_set (
  key TEXT PRIMARY KEY,
  pack_hash TEXT NOT NULL,
  manifest_json TEXT NOT NULL,
  pack_json TEXT NOT NULL,
  set_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS judgement_spec (
  spec_hash TEXT PRIMARY KEY,
  key TEXT NOT NULL REFERENCES judgement_set(key)
);

CREATE INDEX IF NOT EXISTS judgement_spec_key ON judgement_spec (key);

CREATE TRIGGER IF NOT EXISTS judgement_set_no_replace
BEFORE INSERT ON judgement_set
WHEN EXISTS (SELECT 1 FROM judgement_set WHERE key = NEW.key)
BEGIN
  SELECT RAISE(ABORT, 'judgement_set is append-only');
END;

CREATE TRIGGER IF NOT EXISTS judgement_spec_no_replace
BEFORE INSERT ON judgement_spec
WHEN EXISTS (SELECT 1 FROM judgement_spec WHERE spec_hash = NEW.spec_hash)
BEGIN
  SELECT RAISE(ABORT, 'judgement_spec is append-only');
END;

CREATE TRIGGER IF NOT EXISTS judgement_set_no_update
BEFORE UPDATE ON judgement_set
BEGIN
  SELECT RAISE(ABORT, 'judgement_set is append-only');
END;

CREATE TRIGGER IF NOT EXISTS judgement_set_no_delete
BEFORE DELETE ON judgement_set
BEGIN
  SELECT RAISE(ABORT, 'judgement_set is append-only');
END;

CREATE TRIGGER IF NOT EXISTS judgement_spec_no_update
BEFORE UPDATE ON judgement_spec
BEGIN
  SELECT RAISE(ABORT, 'judgement_spec is append-only');
END;

CREATE TRIGGER IF NOT EXISTS judgement_spec_no_delete
BEFORE DELETE ON judgement_spec
BEGIN
  SELECT RAISE(ABORT, 'judgement_spec is append-only');
END;
