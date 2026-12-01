"""Database schema migrations for ASTRO-TEST persistence."""

import logging
import sqlite3
from datetime import datetime, timezone

logger = logging.getLogger("astro_test.storage.migrations")

SCHEMA_VERSION = "1.11.0"


def apply_migrations(conn: sqlite3.Connection) -> list[str]:
    """
    Applies any pending database schema migrations in sequential order.
    Returns list of migration version strings applied during this execution.
    """
    applied: list[str] = []

    # Ensure schema_migrations exists
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version_id TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL,
            description TEXT NOT NULL
        );
        """
    )

    cur = conn.cursor()
    cur.execute("SELECT version_id FROM schema_migrations")
    applied_versions = {row[0] for row in cur.fetchall()}
    cur.close()

    # 1. Baseline v1.0.0
    if "1.0.0" not in applied_versions:
        now_utc = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
            ("1.0.0", now_utc, "Initial ASTRO-TEST persistence schema v1.0.0"),
        )
        conn.commit()
        applied.append("1.0.0")
        applied_versions.add("1.0.0")

    # 2. Migration v1.1.0: Preserve records, add sensor_id to measurements_raw, backfill from channels
    if "1.1.0" not in applied_versions:
        migrated = _migrate_v1_0_0_to_v1_1_0(conn)
        now_utc = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
            ("1.1.0", now_utc, "Add sensor_id column to measurements_raw and backfill from channels"),
        )
        conn.commit()
        applied.append("1.1.0")
        logger.info("Applied migration v1.1.0 (table_migrated=%s)", migrated)

    # 3. Migration v1.2.0: Add review_actor and review_timestamp to events table
    if "1.2.0" not in applied_versions:
        migrated = _migrate_v1_1_0_to_v1_2_0(conn)
        now_utc = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
            ("1.2.0", now_utc, "Add review_actor and review_timestamp columns to events table"),
        )
        conn.commit()
        applied.append("1.2.0")
        logger.info("Applied migration v1.2.0 (table_migrated=%s)", migrated)

    # 4. Migration v1.3.0: Add analysis_results table for Stage 7 Signal Analysis
    if "1.3.0" not in applied_versions:
        migrated = _migrate_v1_2_0_to_v1_3_0(conn)
        now_utc = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
            ("1.3.0", now_utc, "Add analysis_results table for signal statistics and spectral diagnostics"),
        )
        conn.commit()
        applied.append("1.3.0")
        logger.info("Applied migration v1.3.0 (table_created=%s)", migrated)

    # 5. Migration v1.4.0: Add reports table for Stage 8 Reports & Export Engine
    if "1.4.0" not in applied_versions:
        migrated = _migrate_v1_3_0_to_v1_4_0(conn)
        now_utc = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
            ("1.4.0", now_utc, "Add reports table for tracking generated PDF reports and CSV bundles"),
        )
        conn.commit()
        applied.append("1.4.0")
        logger.info("Applied migration v1.4.0 (table_created=%s)", migrated)

    # 6. Migration v1.5.0: Add ml_evaluations table for Stage 9 Exploratory ML Anomaly Detection
    if "1.5.0" not in applied_versions:
        migrated = _migrate_v1_4_0_to_v1_5_0(conn)
        now_utc = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
            ("1.5.0", now_utc, "Add ml_evaluations table for Stage 9 Exploratory ML anomaly detection metrics"),
        )
        conn.commit()
        applied.append("1.5.0")
        logger.info("Applied migration v1.5.0 (table_created=%s)", migrated)

    # 7. Migration v1.6.0: Add expanded measurement contract and canonical SI fields to measurements_raw
    if "1.6.0" not in applied_versions:
        migrated = _migrate_v1_5_0_to_v1_6_0(conn)
        now_utc = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
            ("1.6.0", now_utc, "Add expanded contract and canonical SI fields to measurements_raw"),
        )
        conn.commit()
        applied.append("1.6.0")
        logger.info("Applied migration v1.6.0 (columns_migrated=%s)", migrated)

    # 8. Migration v1.7.0: Add run_manifests, recovery_journals, and run degradation fields (Stage 4)
    if "1.7.0" not in applied_versions:
        migrated = _migrate_v1_6_0_to_v1_7_0(conn)
        now_utc = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
            ("1.7.0", now_utc, "Add run manifests, crash recovery journals, and run degradation metrics (Stage 4)"),
        )
        conn.commit()
        applied.append("1.7.0")
        logger.info("Applied migration v1.7.0 (tables_created=%s)", migrated)

    # 9. Migration v1.8.0: Add trigger_captures table for Stage 5 Deterministic Trigger Engine
    if "1.8.0" not in applied_versions:
        migrated = _migrate_v1_7_0_to_v1_8_0(conn)
        now_utc = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
            ("1.8.0", now_utc, "Add trigger_captures table for deterministic trigger engine (Stage 5)"),
        )
        conn.commit()
        applied.append("1.8.0")
        logger.info("Applied migration v1.8.0 (tables_created=%s)", migrated)

    # 10. Migration v1.9.0: Add dsp_recipes table for Stage 7 DSP Validation
    if "1.9.0" not in applied_versions:
        migrated = _migrate_v1_8_0_to_v1_9_0(conn)
        now_utc = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
            ("1.9.0", now_utc, "Add dsp_recipes table for immutable DSP transform lineage (Stage 7)"),
        )
        conn.commit()
        applied.append("1.9.0")
        logger.info("Applied migration v1.9.0 (tables_created=%s)", migrated)

    # 11. Migration v1.10.0: Add model_cards, data_lineage, and model_validation_reports tables (Stage 12)
    if "1.10.0" not in applied_versions:
        migrated = _migrate_v1_9_0_to_v1_10_0(conn)
        now_utc = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
            ("1.10.0", now_utc, "Add model_cards, data_lineage, and model_validation_reports tables (Stage 12)"),
        )
        conn.commit()
        applied.append("1.10.0")
        logger.info("Applied migration v1.10.0 (tables_created=%s)", migrated)

    # 12. Migration v1.11.0: Add append-only triggers to audit_log table
    if "1.11.0" not in applied_versions:
        migrated = _migrate_v1_10_0_to_v1_11_0(conn)
        now_utc = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
            ("1.11.0", now_utc, "Add BEFORE UPDATE and BEFORE DELETE protection triggers on audit_log"),
        )
        conn.commit()
        applied.append("1.11.0")
        logger.info("Applied migration v1.11.0 (triggers_created=%s)", migrated)

    # Idempotent column guard: ensure window_seconds exists on legacy alarm_rules tables
    _ensure_alarm_rules_window_seconds(conn)
    _ensure_reports_signature_columns(conn)

    return applied


def _ensure_alarm_rules_window_seconds(conn: sqlite3.Connection) -> None:
    """Adds window_seconds column to alarm_rules if missing on pre-existing databases."""
    cur = conn.cursor()
    try:
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='alarm_rules'")
        if cur.fetchone() is None:
            return
        cur.execute("PRAGMA table_info(alarm_rules)")
        cols = {row[1] for row in cur.fetchall()}
        if "window_seconds" not in cols:
            conn.execute("ALTER TABLE alarm_rules ADD COLUMN window_seconds REAL NOT NULL DEFAULT 1.0")
            conn.commit()
    finally:
        cur.close()


def _ensure_reports_signature_columns(conn: sqlite3.Connection) -> None:
    """Adds Ed25519 digital signature columns to reports if missing on pre-existing databases."""
    cur = conn.cursor()
    try:
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='reports'")
        if cur.fetchone() is None:
            return
        cur.execute("PRAGMA table_info(reports)")
        cols = {row[1] for row in cur.fetchall()}
        added = False
        for col_name in ("digital_signature_hex", "digital_signature_public_key", "digital_signature_signer"):
            if col_name not in cols:
                conn.execute(f"ALTER TABLE reports ADD COLUMN {col_name} TEXT")
                added = True
        if added:
            conn.commit()
    finally:
        cur.close()


def _migrate_v1_10_0_to_v1_11_0(conn: sqlite3.Connection) -> bool:
    """
    Migrates schema to v1.11.0 by adding BEFORE UPDATE / BEFORE DELETE triggers on audit_log.
    """
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='audit_log'")
    has_audit_log = cur.fetchone() is not None
    cur.close()
    if not has_audit_log:
        return False

    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS prevent_audit_update
        BEFORE UPDATE ON audit_log
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY ERROR: Mutation of audit log records is prohibited.');
        END;
        """
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS prevent_audit_delete
        BEFORE DELETE ON audit_log
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY ERROR: Deletion of audit log records is prohibited.');
        END;
        """
    )
    conn.commit()
    return True


def _migrate_v1_9_0_to_v1_10_0(conn: sqlite3.Connection) -> bool:
    """
    Migrates schema to v1.10.0 by creating model_cards, data_lineage, and model_validation_reports tables.
    """
    conn.execute(
        """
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
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_model_cards_lookup
        ON model_cards(model_name, model_version);
        """
    )
    conn.execute(
        """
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
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_data_lineage_dataset
        ON data_lineage(dataset_id);
        """
    )
    conn.execute(
        """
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
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_model_val_reports
        ON model_validation_reports(model_card_id);
        """
    )
    return True


def _migrate_v1_8_0_to_v1_9_0(conn: sqlite3.Connection) -> bool:
    """
    Migrates schema to v1.9.0 by creating dsp_recipes table and index.
    """
    conn.execute(
        """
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
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_dsp_recipes_run
        ON dsp_recipes(run_id, input_channel_id, output_channel_id);
        """
    )
    return True


def _migrate_v1_7_0_to_v1_8_0(conn: sqlite3.Connection) -> bool:
    """
    Migrates schema to v1.8.0 by creating trigger_captures table and index.
    """
    conn.execute(
        """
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
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_trigger_capture_run ON trigger_captures(run_id);")
    conn.commit()
    return True


def _migrate_v1_6_0_to_v1_7_0(conn: sqlite3.Connection) -> bool:
    """
    Migrates schema to v1.7.0 by creating run_manifests and recovery_journals tables
    and adding is_degraded, queue_drops columns to runs table.
    """
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(runs);")
    existing_cols = {row[1] for row in cur.fetchall()}

    if "is_degraded" not in existing_cols:
        conn.execute("ALTER TABLE runs ADD COLUMN is_degraded INTEGER NOT NULL DEFAULT 0;")
    if "queue_drops" not in existing_cols:
        conn.execute("ALTER TABLE runs ADD COLUMN queue_drops INTEGER NOT NULL DEFAULT 0;")

    conn.execute(
        """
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
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_manifest_run ON run_manifests(run_id);")

    conn.execute(
        """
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
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_recovery_run ON recovery_journals(run_id);")

    conn.commit()
    cur.close()
    return True


def _migrate_v1_5_0_to_v1_6_0(conn: sqlite3.Connection) -> bool:
    """
    Migrates schema to v1.6.0 by adding expanded measurement contract columns
    and canonical SI storage fields to measurements_raw.
    """
    cur = conn.cursor()
    cur.execute("PRAGMA table_info(measurements_raw);")
    existing_cols = {row[1] for row in cur.fetchall()}

    columns_to_add = [
        ("measurement_id", "TEXT DEFAULT ''"),
        ("source_id", "TEXT"),
        ("sequence_origin", "TEXT DEFAULT 'ADAPTER'"),
        ("source_timestamp_raw", "TEXT"),
        ("receive_monotonic_ns", "INTEGER"),
        ("clock_id", "TEXT"),
        ("raw_payload_hash", "TEXT"),
        ("canonical_value", "REAL"),
        ("canonical_unit", "TEXT"),
        ("transform_chain_id", "TEXT"),
        ("quality_flags", "TEXT DEFAULT '[]'"),
        ("adapter_version", "TEXT DEFAULT '1.0.0'"),
        ("firmware_version", "TEXT"),
        ("batch_id", "TEXT"),
        ("ingest_timestamp_utc", "TEXT"),
    ]

    for col_name, col_def in columns_to_add:
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE measurements_raw ADD COLUMN {col_name} {col_def};")

    conn.commit()
    cur.close()
    return True


def _migrate_v1_4_0_to_v1_5_0(conn: sqlite3.Connection) -> bool:
    """
    Migrates schema to v1.5.0 by ensuring ml_evaluations table and indices exist.
    """
    conn.execute(
        """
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
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_ml_eval_run 
        ON ml_evaluations(run_id, evaluated_timestamp);
        """
    )
    conn.commit()
    return True


def _migrate_v1_3_0_to_v1_4_0(conn: sqlite3.Connection) -> bool:
    """
    Migrates schema to v1.4.0 by ensuring reports table and indices exist.
    """
    conn.execute(
        """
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
            FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_reports_run 
        ON reports(run_id, generated_timestamp);
        """
    )
    conn.commit()
    return True


def _migrate_v1_2_0_to_v1_3_0(conn: sqlite3.Connection) -> bool:
    """
    Migrates schema to v1.3.0 by ensuring analysis_results table exists.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS analysis_results (
            result_id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            analyzed_timestamp TEXT NOT NULL,
            software_version TEXT NOT NULL DEFAULT '0.1.0',
            summary_json TEXT NOT NULL,
            schema_version TEXT NOT NULL DEFAULT '1.3.0',
            FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_analysis_run 
        ON analysis_results(run_id, analyzed_timestamp);
        """
    )
    conn.commit()
    return True


def _migrate_v1_1_0_to_v1_2_0(conn: sqlite3.Connection) -> bool:
    """
    Migrates events table from v1.1.0 to v1.2.0:
    Adds review_actor and review_timestamp columns to preserve complete lifecycle metadata.
    """
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events'")
    if not cur.fetchone():
        cur.close()
        return False

    cur.execute("PRAGMA table_info(events)")
    existing_cols = {row[1] for row in cur.fetchall()}
    cur.close()

    migrated = False
    if "review_actor" not in existing_cols:
        conn.execute("ALTER TABLE events ADD COLUMN review_actor TEXT;")
        migrated = True
    if "review_timestamp" not in existing_cols:
        conn.execute("ALTER TABLE events ADD COLUMN review_timestamp TEXT;")
        migrated = True

    if migrated:
        conn.commit()
    return migrated


def _migrate_v1_0_0_to_v1_1_0(conn: sqlite3.Connection) -> bool:
    """
    Migrates measurements_raw from v1.0.0 to v1.1.0:
    1. Checks if measurements_raw table exists and lacks the sensor_id column.
    2. If missing, recreates table with sensor_id NOT NULL.
    3. Preserves all existing raw measurement records.
    4. Backfills sensor_id from channels table; falls back to 'UNKNOWN_SENSOR' if unmapped.
    5. Restores indexes and append-only immutability triggers.
    """
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='measurements_raw'")
    if not cur.fetchone():
        cur.close()
        return False

    cur.execute("PRAGMA table_info(measurements_raw)")
    cols = [row[1] for row in cur.fetchall()]
    if "sensor_id" in cols:
        cur.close()
        return False

    logger.info("Starting schema migration: measurements_raw v1.0.0 -> v1.1.0")

    # Disable foreign keys temporarily during table swap
    conn.execute("PRAGMA foreign_keys = OFF;")

    # Drop triggers on measurements_raw to permit migration copy and swap
    conn.execute("DROP TRIGGER IF EXISTS prevent_raw_update;")
    conn.execute("DROP TRIGGER IF EXISTS prevent_raw_delete;")

    # Create new table structure with sensor_id NOT NULL
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS measurements_raw_v110 (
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
            schema_version TEXT NOT NULL DEFAULT '1.1.0',
            PRIMARY KEY (run_id, channel_id, sequence_number),
            FOREIGN KEY (run_id, channel_id) REFERENCES channels(run_id, channel_id) ON DELETE RESTRICT
        );
        """
    )

    # Copy records and backfill sensor_id from channels
    conn.execute(
        """
        INSERT INTO measurements_raw_v110 (
            run_id, channel_id, sensor_id, sequence_number, source_timestamp, receive_timestamp,
            raw_value, raw_unit, engineering_value, engineering_unit, quality_status,
            calibration_version, acquisition_source, schema_version
        )
        SELECT 
            m.run_id,
            m.channel_id,
            COALESCE(c.sensor_id, 'UNKNOWN_SENSOR'),
            m.sequence_number,
            m.source_timestamp,
            m.receive_timestamp,
            m.raw_value,
            m.raw_unit,
            m.engineering_value,
            m.engineering_unit,
            m.quality_status,
            m.calibration_version,
            m.acquisition_source,
            '1.1.0'
        FROM measurements_raw m
        LEFT JOIN channels c ON m.run_id = c.run_id AND m.channel_id = c.channel_id;
        """
    )

    # Drop legacy table and rename new table
    conn.execute("DROP TABLE measurements_raw;")
    conn.execute("ALTER TABLE measurements_raw_v110 RENAME TO measurements_raw;")

    # Recreate index on measurements_raw
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_raw_lookup 
        ON measurements_raw(run_id, channel_id, source_timestamp);
        """
    )

    # Recreate append-only triggers
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS prevent_raw_update
        BEFORE UPDATE ON measurements_raw
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY ERROR: Mutation of raw measurement records is prohibited.');
        END;
        """
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS prevent_raw_delete
        BEFORE DELETE ON measurements_raw
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY ERROR: Deletion of raw measurement records is prohibited.');
        END;
        """
    )

    # Re-enable foreign keys
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.commit()
    cur.close()
    logger.info("Successfully completed schema migration: measurements_raw v1.1.0")
    return True
