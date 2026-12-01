"""SQLite database schema and DDL definitions for ASTRO-TEST."""

SCHEMA_VERSION = "1.11.0"

CREATE_SCHEMA_SQL = """
-- Core Pragmas
PRAGMA foreign_keys = ON;

-- 1. Schema Migrations Table
CREATE TABLE IF NOT EXISTS schema_migrations (
    version_id TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL,
    description TEXT NOT NULL
);

-- 2. Physical & Synthetic Sensors
CREATE TABLE IF NOT EXISTS sensors (
    sensor_id TEXT PRIMARY KEY,
    manufacturer TEXT,
    model TEXT,
    serial_number TEXT,
    physical_quantity TEXT NOT NULL,
    calibration_reference TEXT,
    calibration_due_date TEXT,
    is_synthetic INTEGER NOT NULL DEFAULT 1
);

-- 3. Calibration Records
CREATE TABLE IF NOT EXISTS calibration_records (
    calibration_id TEXT PRIMARY KEY,
    sensor_id TEXT NOT NULL,
    version_tag TEXT NOT NULL,
    polynomial_coefficients_json TEXT NOT NULL,
    uncertainty_estimate TEXT,
    valid_from TEXT NOT NULL,
    valid_until TEXT NOT NULL,
    source_document TEXT,
    FOREIGN KEY (sensor_id) REFERENCES sensors(sensor_id) ON DELETE RESTRICT
);

-- 4. Test Runs Master Table
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    operator TEXT NOT NULL,
    test_plan_version TEXT NOT NULL,
    software_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('CONFIGURED', 'RUNNING', 'PAUSED', 'STOPPING', 'COMPLETED', 'ABORTED')),
    start_time TEXT,
    end_time TEXT,
    config_snapshot_json TEXT NOT NULL,
    total_samples INTEGER NOT NULL DEFAULT 0,
    total_missing INTEGER NOT NULL DEFAULT 0,
    total_duplicates INTEGER NOT NULL DEFAULT 0,
    total_events INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    is_synthetic INTEGER NOT NULL DEFAULT 1,
    is_degraded INTEGER NOT NULL DEFAULT 0,
    queue_drops INTEGER NOT NULL DEFAULT 0
);

-- 5. Run Channels Table
CREATE TABLE IF NOT EXISTS channels (
    channel_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    label TEXT NOT NULL,
    quantity TEXT NOT NULL,
    raw_unit TEXT NOT NULL,
    engineering_unit TEXT NOT NULL,
    expected_rate_hz REAL NOT NULL,
    min_range REAL NOT NULL,
    max_range REAL NOT NULL,
    sensor_id TEXT NOT NULL,
    source_adapter TEXT NOT NULL,
    calibration_version TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    is_synthetic INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (run_id, channel_id),
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE,
    FOREIGN KEY (sensor_id) REFERENCES sensors(sensor_id) ON DELETE RESTRICT
);

-- 6. Raw Measurements Table (Strictly Append-Only)
CREATE TABLE IF NOT EXISTS measurements_raw (
    run_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    sensor_id TEXT NOT NULL,
    sequence_number INTEGER NOT NULL,
    source_timestamp TEXT NOT NULL,
    receive_timestamp TEXT NOT NULL,
    raw_value REAL NOT NULL,
    raw_unit TEXT NOT NULL,
    engineering_value REAL NOT NULL,
    engineering_unit TEXT NOT NULL,
    quality_status INTEGER NOT NULL DEFAULT 0,
    calibration_version TEXT NOT NULL,
    acquisition_source TEXT NOT NULL,
    schema_version TEXT NOT NULL DEFAULT '2.0.0',
    measurement_id TEXT DEFAULT '',
    source_id TEXT,
    sequence_origin TEXT DEFAULT 'ADAPTER',
    source_timestamp_raw TEXT,
    receive_monotonic_ns INTEGER,
    clock_id TEXT,
    raw_payload_hash TEXT,
    canonical_value REAL,
    canonical_unit TEXT,
    transform_chain_id TEXT,
    quality_flags TEXT DEFAULT '[]',
    adapter_version TEXT DEFAULT '1.0.0',
    firmware_version TEXT,
    batch_id TEXT,
    ingest_timestamp_utc TEXT,
    PRIMARY KEY (run_id, channel_id, sequence_number),
    FOREIGN KEY (run_id, channel_id) REFERENCES channels(run_id, channel_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_raw_lookup 
ON measurements_raw(run_id, channel_id, source_timestamp);

-- Enforce Append-Only Immutability via Database Triggers
CREATE TRIGGER IF NOT EXISTS prevent_raw_update
BEFORE UPDATE ON measurements_raw
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY ERROR: Mutation of raw measurement records is prohibited.');
END;

CREATE TRIGGER IF NOT EXISTS prevent_raw_delete
BEFORE DELETE ON measurements_raw
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY ERROR: Deletion of raw measurement records is prohibited.');
END;

-- 7. Derived Measurements Table
CREATE TABLE IF NOT EXISTS measurements_derived (
    derived_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    sequence_number INTEGER NOT NULL,
    timestamp TEXT NOT NULL,
    derived_value REAL NOT NULL,
    derived_unit TEXT NOT NULL,
    transform_id TEXT NOT NULL,
    processing_version TEXT NOT NULL,
    FOREIGN KEY (run_id, channel_id, sequence_number) 
        REFERENCES measurements_raw(run_id, channel_id, sequence_number) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_derived_lookup 
ON measurements_derived(run_id, channel_id, timestamp);

-- 8. Advisory Alarm Rules
CREATE TABLE IF NOT EXISTS alarm_rules (
    rule_id TEXT PRIMARY KEY,
    rule_version TEXT NOT NULL,
    channel_id TEXT,
    rule_type TEXT NOT NULL,
    severity TEXT NOT NULL CHECK(severity IN ('INFO', 'WARNING', 'CRITICAL')),
    threshold_value REAL NOT NULL,
    persistence_seconds REAL NOT NULL DEFAULT 0.0,
    hysteresis_value REAL NOT NULL DEFAULT 0.0,
    window_seconds REAL NOT NULL DEFAULT 1.0,
    description TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    is_synthetic INTEGER NOT NULL DEFAULT 1
);

-- 9. Advisory Events Table
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    channel_id TEXT,
    rule_id TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    event_type TEXT NOT NULL,
    severity TEXT NOT NULL CHECK(severity IN ('INFO', 'WARNING', 'CRITICAL')),
    detected_timestamp TEXT NOT NULL,
    cleared_timestamp TEXT,
    observed_value REAL NOT NULL,
    configured_limit REAL NOT NULL,
    lifecycle_status TEXT NOT NULL CHECK(lifecycle_status IN ('ACTIVE', 'ACKNOWLEDGED', 'CLEARED', 'REVIEWED')),
    acknowledgement_actor TEXT,
    acknowledgement_timestamp TEXT,
    review_actor TEXT,
    review_timestamp TEXT,
    review_note TEXT,
    schema_version TEXT NOT NULL DEFAULT '1.2.0',
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE,
    FOREIGN KEY (rule_id) REFERENCES alarm_rules(rule_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_events_lookup 
ON events(run_id, detected_timestamp);

-- 10. Run Annotations
CREATE TABLE IF NOT EXISTS run_annotations (
    annotation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    relative_time_s REAL NOT NULL,
    author TEXT NOT NULL,
    annotation_type TEXT NOT NULL,
    note TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_annotations_lookup 
ON run_annotations(run_id, timestamp);

-- 11. Trigger-Protected Append-Only Audit Log (guards against accidental SQL edits; not hash-chained)
CREATE TABLE IF NOT EXISTS audit_log (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    before_state TEXT,
    after_state TEXT,
    reason TEXT
);

CREATE INDEX IF NOT EXISTS idx_audit_lookup 
ON audit_log(timestamp);

CREATE TRIGGER IF NOT EXISTS prevent_audit_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY ERROR: Mutation of audit log records is prohibited.');
END;

CREATE TRIGGER IF NOT EXISTS prevent_audit_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY ERROR: Deletion of audit log records is prohibited.');
END;

-- 12. Signal Analysis Results
CREATE TABLE IF NOT EXISTS analysis_results (
    result_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    analyzed_timestamp TEXT NOT NULL,
    software_version TEXT NOT NULL DEFAULT '0.1.0',
    summary_json TEXT NOT NULL,
    schema_version TEXT NOT NULL DEFAULT '1.3.0',
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_analysis_run 
ON analysis_results(run_id, analyzed_timestamp);

-- 13. Reports and Export Bundles
CREATE TABLE IF NOT EXISTS reports (
    report_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_type TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    sha256_checksum TEXT NOT NULL,
    generated_timestamp TEXT NOT NULL,
    operator TEXT NOT NULL,
    software_version TEXT NOT NULL DEFAULT '0.1.0',
    total_records INTEGER NOT NULL DEFAULT 0,
    is_synthetic INTEGER NOT NULL DEFAULT 1,
    digital_signature_hex TEXT,
    digital_signature_public_key TEXT,
    digital_signature_signer TEXT,
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_reports_run 
ON reports(run_id, generated_timestamp);

-- 14. Machine Learning Anomaly Detection Evaluations (Stage 9)
CREATE TABLE IF NOT EXISTS ml_evaluations (
    evaluation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    model_name TEXT NOT NULL,
    model_version TEXT NOT NULL DEFAULT '1.0.0',
    model_type TEXT NOT NULL,
    baseline_run_id TEXT,
    evaluated_timestamp TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    total_samples INTEGER NOT NULL,
    ground_truth_count INTEGER NOT NULL,
    predicted_count INTEGER NOT NULL,
    true_positives INTEGER NOT NULL,
    false_positives INTEGER NOT NULL,
    false_negatives INTEGER NOT NULL,
    true_negatives INTEGER NOT NULL,
    precision REAL NOT NULL,
    recall REAL NOT NULL,
    f1_score REAL NOT NULL,
    false_alarm_rate REAL NOT NULL,
    detection_delay_s REAL,
    disclaimer TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    schema_version TEXT NOT NULL DEFAULT '1.5.0',
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_ml_eval_run 
ON ml_evaluations(run_id, evaluated_timestamp);

-- 15. Run Manifests Table (REQ-DATA-002, Stage 4 Hardening)
CREATE TABLE IF NOT EXISTS run_manifests (
    manifest_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    manifest_version TEXT NOT NULL DEFAULT '2.0.0',
    run_status TEXT NOT NULL,
    start_time_utc TEXT NOT NULL,
    stop_time_utc TEXT NOT NULL,
    software_version TEXT NOT NULL,
    git_commit_hash TEXT NOT NULL,
    total_samples_acquired INTEGER NOT NULL DEFAULT 0,
    total_samples_persisted INTEGER NOT NULL DEFAULT 0,
    dropped_sample_count INTEGER NOT NULL DEFAULT 0,
    manifest_json TEXT NOT NULL,
    manifest_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_manifest_run
ON run_manifests(run_id);

-- 16. Recovery Journals Table (REQ-DATA-002, Stage 4 Hardening)
CREATE TABLE IF NOT EXISTS recovery_journals (
    journal_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    detected_state TEXT NOT NULL,
    last_persisted_sequence INTEGER NOT NULL DEFAULT 0,
    last_persisted_timestamp_utc TEXT,
    total_persisted_samples INTEGER NOT NULL DEFAULT 0,
    recovery_action_taken TEXT NOT NULL,
    recovered_at_utc TEXT NOT NULL,
    database_integrity_clean INTEGER NOT NULL DEFAULT 1,
    operator_acknowledgment TEXT,
    journal_json TEXT NOT NULL,
    journal_sha256 TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_recovery_run
ON recovery_journals(run_id);

-- 17. Trigger Captures Table (REQ-TRIG-001, Stage 5 Deterministic Trigger Engine)
CREATE TABLE IF NOT EXISTS trigger_captures (
    capture_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    trigger_id TEXT NOT NULL,
    trigger_type TEXT NOT NULL,
    triggered_channel_id TEXT NOT NULL,
    trigger_timestamp_utc TEXT NOT NULL,
    trigger_sequence_number INTEGER NOT NULL,
    trigger_value REAL NOT NULL,
    pre_trigger_count INTEGER NOT NULL,
    post_trigger_count INTEGER NOT NULL,
    total_samples INTEGER NOT NULL,
    capture_sha256 TEXT NOT NULL,
    capture_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_trigger_capture_run
ON trigger_captures(run_id);

-- 18. DSP Transform Recipes Table (REQ-DSP-001, Stage 7 DSP Validation)
CREATE TABLE IF NOT EXISTS dsp_recipes (
    recipe_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    algorithm_name TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    input_channel_id TEXT NOT NULL,
    output_channel_id TEXT NOT NULL,
    parameters_json TEXT NOT NULL,
    input_unit TEXT NOT NULL,
    output_unit TEXT NOT NULL,
    filter_delay_samples REAL NOT NULL DEFAULT 0.0,
    filter_delay_seconds REAL NOT NULL DEFAULT 0.0,
    phase_mode TEXT NOT NULL,
    software_version TEXT NOT NULL,
    execution_timestamp_utc TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    output_sha256 TEXT NOT NULL,
    sample_count INTEGER NOT NULL,
    recipe_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_dsp_recipes_run
ON dsp_recipes(run_id, input_channel_id, output_channel_id);

-- 19. Model Cards (Stage 12 Advisory ML/Historian)
CREATE TABLE IF NOT EXISTS model_cards (
    card_id TEXT PRIMARY KEY,
    model_name TEXT NOT NULL,
    model_version TEXT NOT NULL,
    model_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    training_lineage_id TEXT,
    card_json TEXT NOT NULL,
    card_sha256 TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_model_cards_lookup
ON model_cards(model_name, model_version);

-- 20. Data Lineage Records (Stage 12 Advisory ML/Historian)
CREATE TABLE IF NOT EXISTS data_lineage (
    lineage_id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL,
    model_name TEXT NOT NULL,
    model_version TEXT NOT NULL,
    split_strategy TEXT NOT NULL,
    has_sample_overlap INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    lineage_json TEXT NOT NULL,
    lineage_sha256 TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_data_lineage_dataset
ON data_lineage(dataset_id);

-- 21. Model Validation Reports (Stage 12 Advisory ML/Historian)
CREATE TABLE IF NOT EXISTS model_validation_reports (
    report_id TEXT PRIMARY KEY,
    model_name TEXT NOT NULL,
    model_version TEXT NOT NULL,
    model_card_id TEXT NOT NULL,
    lineage_id TEXT NOT NULL,
    validation_verdict TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    report_json TEXT NOT NULL,
    report_sha256 TEXT NOT NULL,
    FOREIGN KEY (model_card_id) REFERENCES model_cards(card_id) ON DELETE CASCADE,
    FOREIGN KEY (lineage_id) REFERENCES data_lineage(lineage_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_model_val_reports
ON model_validation_reports(model_card_id);
"""
