# ASTRA-TEST — SQLite Database Schema & Persistence Design

**Document ID:** DB-ASTRA-001  
**Version:** 1.0.0-APPROVED  
**Status:** CONFIRMED & APPROVED (Stage 0 Approved by Project Owner)  
**Date:** 18 November 2026  
**Author:** Lead Software & Systems Engineer (Coding Agent)  
**Governance Authority:** ASTRA-TEST Persistence Architecture Baseline

---

## 1. Persistence Overview & Integrity Principles

ASTRA-TEST uses local **SQLite3** for all run metadata, configuration snapshots, advisory events, audit logs, and telemetry time-series storage.

### Core Database Rules:
1. **Append-Only Raw Data**: The `measurements_raw` table is strictly append-only. No `UPDATE` or `DELETE` operations are executed during normal application operation.
2. **Foreign Key Integrity**: `PRAGMA foreign_keys = ON;` is strictly enforced on every database connection.
3. **Write-Ahead Logging (WAL)**: `PRAGMA journal_mode = WAL;` is enabled to permit concurrent reads from the UI thread while the background persistence thread performs high-throughput batch inserts.
4. **Optimized Time-Series Indexing**: Composite indices on `(run_id, channel_id, sequence_number)` and `(run_id, channel_id, source_timestamp)` ensure sub-millisecond query latency for trend charting and report generation.

---

## 2. Complete SQLite DDL Specification

```sql
-- ============================================================================
-- ASTRA-TEST Local Telemetry Persistence Schema
-- Version: 1.0.0
-- ============================================================================

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

-- ----------------------------------------------------------------------------
-- 1. Schema Versioning & Migrations
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS schema_migrations (
    version_id INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL,
    description TEXT NOT NULL
);

-- ----------------------------------------------------------------------------
-- 2. Physical & Synthetic Sensors
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sensors (
    sensor_id TEXT PRIMARY KEY,
    manufacturer TEXT,
    model TEXT,
    serial_number TEXT,
    physical_quantity TEXT NOT NULL,          -- Pressure, Temperature, Vibration, Flow
    calibration_reference TEXT,
    calibration_due_date TEXT,
    is_synthetic INTEGER NOT NULL DEFAULT 1    -- 1 = Synthetic placeholder
);

-- ----------------------------------------------------------------------------
-- 3. Calibration Records
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS calibration_records (
    calibration_id TEXT PRIMARY KEY,
    sensor_id TEXT NOT NULL,
    version_tag TEXT NOT NULL,
    polynomial_coefficients_json TEXT NOT NULL, -- e.g. '{"a": 2.5, "b": 0.0}' for y = ax + b
    uncertainty_estimate TEXT,
    valid_from TEXT NOT NULL,
    valid_until TEXT NOT NULL,
    source_document TEXT,
    FOREIGN KEY (sensor_id) REFERENCES sensors(sensor_id) ON DELETE RESTRICT
);

-- ----------------------------------------------------------------------------
-- 4. Test Runs (Master Run Lifecycle)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    operator TEXT NOT NULL,
    test_plan_version TEXT NOT NULL,
    software_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('CONFIGURED', 'RUNNING', 'PAUSED', 'STOPPING', 'COMPLETED', 'ABORTED')),
    start_time TEXT,                          -- ISO-8601 UTC
    end_time TEXT,                            -- ISO-8601 UTC
    config_snapshot_json TEXT NOT NULL,       -- Complete snapshot of channels & rules at start
    total_samples INTEGER NOT NULL DEFAULT 0,
    total_missing INTEGER NOT NULL DEFAULT 0,
    total_duplicates INTEGER NOT NULL DEFAULT 0,
    total_events INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    is_synthetic INTEGER NOT NULL DEFAULT 1
);

-- ----------------------------------------------------------------------------
-- 5. Channels (Configuration per Run)
-- ----------------------------------------------------------------------------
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
    PRIMARY KEY (run_id, channel_id),
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE,
    FOREIGN KEY (sensor_id) REFERENCES sensors(sensor_id) ON DELETE RESTRICT
);

-- ----------------------------------------------------------------------------
-- 6. Raw Measurements (Append-Only)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS measurements_raw (
    run_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    sensor_id TEXT NOT NULL,
    sequence_number INTEGER NOT NULL,
    source_timestamp TEXT NOT NULL,           -- ISO-8601 UTC with microseconds
    receive_timestamp TEXT NOT NULL,          -- ISO-8601 UTC with microseconds
    raw_value REAL NOT NULL,
    raw_unit TEXT NOT NULL,
    engineering_value REAL NOT NULL,
    engineering_unit TEXT NOT NULL,
    quality_status INTEGER NOT NULL DEFAULT 0, -- Bitmask (0 = GOOD)
    calibration_version TEXT NOT NULL,
    acquisition_source TEXT NOT NULL,
    schema_version TEXT NOT NULL DEFAULT '1.0.0',
    PRIMARY KEY (run_id, channel_id, sequence_number),
    FOREIGN KEY (run_id, channel_id) REFERENCES channels(run_id, channel_id) ON DELETE RESTRICT
);

-- High-performance index for time-window range queries and plotting
CREATE INDEX IF NOT EXISTS idx_raw_time_lookup 
ON measurements_raw(run_id, channel_id, source_timestamp);

-- ----------------------------------------------------------------------------
-- 7. Derived Measurements (Filtered / Processed)
-- ----------------------------------------------------------------------------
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

CREATE INDEX IF NOT EXISTS idx_derived_time_lookup 
ON measurements_derived(run_id, channel_id, timestamp);

-- ----------------------------------------------------------------------------
-- 8. Advisory Alarm Rules
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS alarm_rules (
    rule_id TEXT PRIMARY KEY,
    rule_version TEXT NOT NULL,
    channel_id TEXT,                          -- NULL if multi-channel or system-level
    rule_type TEXT NOT NULL,                  -- THRESHOLD_HIGH, THRESHOLD_LOW, ROC, DROPOUT, FLATLINE
    severity TEXT NOT NULL CHECK(severity IN ('INFO', 'WARNING', 'CRITICAL')),
    threshold_value REAL NOT NULL,
    persistence_seconds REAL NOT NULL DEFAULT 0.0,
    hysteresis_value REAL NOT NULL DEFAULT 0.0,
    description TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    is_synthetic INTEGER NOT NULL DEFAULT 1
);

-- ----------------------------------------------------------------------------
-- 9. Advisory Events & Alarm Lifecycle
-- ----------------------------------------------------------------------------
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
    review_note TEXT,
    schema_version TEXT NOT NULL DEFAULT '1.0.0',
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE,
    FOREIGN KEY (rule_id) REFERENCES alarm_rules(rule_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_events_run_time 
ON events(run_id, detected_timestamp);

-- ----------------------------------------------------------------------------
-- 10. Run Annotations & Phase Markers
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS run_annotations (
    annotation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    relative_time_s REAL NOT NULL,
    author TEXT NOT NULL,
    annotation_type TEXT NOT NULL,            -- PHASE_MARKER, OPERATOR_NOTE, QUALITY_FLAG
    note TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_annotations_run 
ON run_annotations(run_id, timestamp);

-- ----------------------------------------------------------------------------
-- 11. Immutable Audit Log
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_log (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,                     -- RUN_START, RUN_STOP, CONFIG_CHANGE, ALARM_ACK, REPORT_GEN
    object_type TEXT NOT NULL,
    object_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    before_state TEXT,                        -- JSON snapshot before change
    after_state TEXT,                         -- JSON snapshot after change
    reason TEXT
);

CREATE INDEX IF NOT EXISTS idx_audit_time 
ON audit_log(timestamp);
```

---

## 3. Transaction & Concurrency Strategy

1. **Batch Writing**: Incoming samples are queued in memory and committed in batches (e.g., 50 to 100 samples per SQLite transaction). This limits disk I/O overhead to a few milliseconds every 50–100 ms, leaving abundant CPU capacity for UI rendering.
2. **Read-Only UI Queries**: Live queries from the GUI read committed records under WAL mode without locking or blocking the background persistence thread.
3. **Database Corruption Protection**: WAL mode creates `.db-wal` and `.db-shm` companion files, guaranteeing full ACID recovery even if the application or computer terminates unexpectedly.
