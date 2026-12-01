"""High-performance repository for telemetry persistence and queries."""

import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from astro_test.contracts.alarm_rule import AlarmRule, AlarmRuleType
from astro_test.contracts.annotation import RunAnnotation
from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.analysis import RunAnalysisSummary
from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity
from astro_test.contracts.measurement import DerivedMeasurementRecord, MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityFlag
from astro_test.contracts.ml import (
    DataLineageRecord,
    MLEvaluationMetrics,
    ModelCard,
    ModelValidationReport,
)
from astro_test.contracts.report import ReportManifest
from astro_test.contracts.run import RecoveryJournalContract, RunManifestContract, RunState, TestRunRecord
from astro_test.contracts.trigger import TriggerCaptureRecord
from astro_test.contracts.dsp import DSPRecipeNodeContract
from astro_test.storage.connection import DatabaseManager

logger = logging.getLogger("astro_test.storage.repository")


class TelemetryRepository:
    """
    Data access layer for test runs, channels, measurements, events, annotations, and audit logs.
    Strictly preserves raw data immutability.
    """

    def __init__(
        self,
        db_manager: DatabaseManager | Path | str | None = None,
        db_path: Path | str | None = None,
    ) -> None:
        target = db_manager if db_manager is not None else db_path
        if target is None:
            self.db = DatabaseManager(":memory:")
        elif isinstance(target, (str, Path)):
            self.db = DatabaseManager(target)
        else:
            self.db = target

    # -------------------------------------------------------------------------
    # 1. Sensors & Channels
    # -------------------------------------------------------------------------
    def register_sensor(
        self,
        sensor_id: str,
        physical_quantity: str,
        manufacturer: str = "SYNTHETIC_CORP",
        model: str = "VIRTUAL_TRANSDUCER",
        serial_number: str = "SN-001",
        is_synthetic: bool = True,
        calibration_reference: str | None = None,
        calibration_due_date: str | None = None,
    ) -> None:
        """Registers a sensor definition."""
        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT INTO sensors (
                    sensor_id, manufacturer, model, serial_number, physical_quantity, calibration_reference, calibration_due_date, is_synthetic
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(sensor_id) DO UPDATE SET
                    manufacturer = excluded.manufacturer,
                    model = excluded.model,
                    serial_number = excluded.serial_number,
                    physical_quantity = excluded.physical_quantity,
                    calibration_reference = coalesce(excluded.calibration_reference, sensors.calibration_reference),
                    calibration_due_date = coalesce(excluded.calibration_due_date, sensors.calibration_due_date),
                    is_synthetic = excluded.is_synthetic
                """,
                (sensor_id, manufacturer, model, serial_number, physical_quantity, calibration_reference, calibration_due_date, 1 if is_synthetic else 0),
            )

    def get_sensors(self) -> list[dict[str, Any]]:
        """Returns all registered physical and synthetic sensors."""
        with self.db.cursor() as cur:
            cur.execute("SELECT sensor_id, manufacturer, model, serial_number, physical_quantity, calibration_reference, calibration_due_date, is_synthetic FROM sensors")
            rows = cur.fetchall()
            return [dict(r) for r in rows]

    def register_calibration_record(
        self,
        calibration_id: str,
        sensor_id: str,
        version_tag: str,
        polynomial_coefficients_json: str,
        uncertainty_estimate: str,
        valid_from: str,
        valid_until: str,
        source_document: str = "SYNTHETIC_MOCK_FIXTURE",
    ) -> None:
        """Registers a calibration polynomial record for a sensor."""
        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT INTO calibration_records (
                    calibration_id, sensor_id, version_tag, polynomial_coefficients_json,
                    uncertainty_estimate, valid_from, valid_until, source_document
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(calibration_id) DO UPDATE SET
                    sensor_id=excluded.sensor_id,
                    version_tag=excluded.version_tag,
                    polynomial_coefficients_json=excluded.polynomial_coefficients_json,
                    uncertainty_estimate=excluded.uncertainty_estimate,
                    valid_from=excluded.valid_from,
                    valid_until=excluded.valid_until,
                    source_document=excluded.source_document
                """,
                (
                    calibration_id,
                    sensor_id,
                    version_tag,
                    polynomial_coefficients_json,
                    uncertainty_estimate,
                    valid_from,
                    valid_until,
                    source_document,
                ),
            )

    def get_calibration_records(self, sensor_id: str | None = None) -> list[dict[str, Any]]:
        """Returns calibration records for a specific sensor or all sensors."""
        with self.db.cursor() as cur:
            if sensor_id:
                cur.execute(
                    "SELECT calibration_id, sensor_id, version_tag, polynomial_coefficients_json, uncertainty_estimate, valid_from, valid_until, source_document FROM calibration_records WHERE sensor_id = ?",
                    (sensor_id,),
                )
            else:
                cur.execute(
                    "SELECT calibration_id, sensor_id, version_tag, polynomial_coefficients_json, uncertainty_estimate, valid_from, valid_until, source_document FROM calibration_records"
                )
            rows = cur.fetchall()
            return [dict(r) for r in rows]

    def seed_synthetic_sensor_calibrations(self) -> None:
        """Seeds default synthetic transducers and mock calibration records for software simulation."""
        mock_sensors = [
            ("PT-SYNTH-01", "Synthetic Metrology", "PT-2000X", "SN-SYNTH-P01", "Pressure", "MOCK-SYNTH-PT01", "2028-12-31"),
            ("TC-SYNTH-02", "Synthetic Metrology", "TC-K-TYPE", "SN-SYNTH-T02", "Temperature", "MOCK-SYNTH-TC02", "2028-12-31"),
            ("ACC-SYNTH-03", "Synthetic Metrology", "ACCEL-3D", "SN-SYNTH-A03", "Vibration", "MOCK-SYNTH-AC03", "2028-12-31"),
            ("FM-SYNTH-04", "Synthetic Metrology", "FLOW-MAG", "SN-SYNTH-F04", "Flow", "MOCK-SYNTH-FM04", "2028-12-31"),
        ]
        with self.db.transaction() as cur:
            for s_id, mfg, model, sn, qty, cal_ref, due in mock_sensors:
                cur.execute(
                    """
                    INSERT INTO sensors (
                        sensor_id, manufacturer, model, serial_number, physical_quantity, calibration_reference, calibration_due_date, is_synthetic
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                    ON CONFLICT(sensor_id) DO UPDATE SET
                        manufacturer = excluded.manufacturer,
                        model = excluded.model,
                        serial_number = excluded.serial_number,
                        physical_quantity = excluded.physical_quantity,
                        calibration_reference = excluded.calibration_reference,
                        calibration_due_date = excluded.calibration_due_date,
                        is_synthetic = 1
                    """,
                    (s_id, mfg, model, sn, qty, cal_ref, due),
                )

        cal_records = [
            ("CAL-MOCK-PT01", "PT-SYNTH-01", "CAL-SYNTH-V1.0", '{"gain": 1000.0, "offset": 0.0, "unit": "kPa"}', "MOCK_UNCERTAINTY_0.1%", "2024-01-01", "2028-12-31", "SYNTHETIC_MOCK_FIXTURE (UNVERIFIED_PHYSICAL)"),
            ("CAL-MOCK-TC02", "TC-SYNTH-02", "CAL-SYNTH-V1.0", '{"gain": 50.0, "offset": -200.0, "unit": "°C"}', "MOCK_UNCERTAINTY_0.5C", "2024-01-01", "2028-12-31", "SYNTHETIC_MOCK_FIXTURE (UNVERIFIED_PHYSICAL)"),
            ("CAL-MOCK-ACC03", "ACC-SYNTH-03", "CAL-SYNTH-V1.0", '{"gain": 100.0, "offset": -500.0, "unit": "m/s²"}', "MOCK_UNCERTAINTY_0.2g", "2024-01-01", "2028-12-31", "SYNTHETIC_MOCK_FIXTURE (UNVERIFIED_PHYSICAL)"),
            ("CAL-MOCK-FM04", "FM-SYNTH-04", "CAL-SYNTH-V1.0", '{"gain": 50.0, "offset": 0.0, "unit": "L/min"}', "MOCK_UNCERTAINTY_1.0L/min", "2024-01-01", "2028-12-31", "SYNTHETIC_MOCK_FIXTURE (UNVERIFIED_PHYSICAL)"),
        ]
        for c_id, s_id, v_tag, poly_json, unc, v_from, v_until, src in cal_records:
            self.register_calibration_record(c_id, s_id, v_tag, poly_json, unc, v_from, v_until, src)

    def register_channels(self, run_id: str, channels: list[ChannelConfig]) -> None:
        """Registers channel configurations associated with a specific test run."""
        with self.db.transaction() as cur:
            for ch in channels:
                # Ensure referenced sensor exists
                self.register_sensor(ch.sensor_id, ch.quantity, is_synthetic=ch.is_synthetic)

                cur.execute(
                    """
                    INSERT INTO channels (
                        channel_id, run_id, label, quantity, raw_unit, engineering_unit,
                        expected_rate_hz, min_range, max_range, sensor_id,
                        source_adapter, calibration_version, enabled, is_synthetic
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(run_id, channel_id) DO UPDATE SET
                        label=excluded.label,
                        quantity=excluded.quantity,
                        raw_unit=excluded.raw_unit,
                        engineering_unit=excluded.engineering_unit,
                        expected_rate_hz=excluded.expected_rate_hz,
                        min_range=excluded.min_range,
                        max_range=excluded.max_range,
                        sensor_id=excluded.sensor_id,
                        source_adapter=excluded.source_adapter,
                        calibration_version=excluded.calibration_version,
                        enabled=excluded.enabled,
                        is_synthetic=excluded.is_synthetic
                    """,
                    (
                        ch.channel_id,
                        run_id,
                        ch.label,
                        ch.quantity,
                        ch.raw_unit,
                        ch.engineering_unit,
                        ch.expected_rate_hz,
                        ch.min_range,
                        ch.max_range,
                        ch.sensor_id,
                        ch.source_adapter,
                        ch.calibration_version,
                        1 if ch.enabled else 0,
                        1 if ch.is_synthetic else 0,
                    ),
                )

    def ensure_channel_registered(
        self,
        run_id: str,
        channel_id: str,
        label: str | None = None,
        quantity: str = "Unknown",
        raw_unit: str = "V",
        engineering_unit: str = "V",
        expected_rate_hz: float = 100.0,
        min_range: float = -1000.0,
        max_range: float = 1000.0,
        sensor_id: str | None = None,
        source_adapter: str = "DYNAMIC_REGISTRATION",
        calibration_version: str = "1.0.0",
    ) -> None:
        """
        Dynamically registers an individual channel and its associated sensor
        to guarantee foreign key integrity for imported or ad-hoc test runs (GAP-02).
        """
        sid = sensor_id or f"SENSOR_{channel_id}"
        lbl = label or channel_id.replace("_", " ").title()
        with self.db.transaction() as cur:
            # Ensure run exists
            cur.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,))
            if not cur.fetchone():
                now_iso = datetime.now(timezone.utc).isoformat()
                cur.execute(
                    """
                    INSERT INTO runs (
                        run_id, name, operator, test_plan_version, software_version,
                        status, start_time, config_snapshot_json, is_synthetic
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (run_id, f"Run {run_id}", "Operator", "1.0.0", "2.0.0", "RUNNING", now_iso, "{}", 0),
                )

            # Ensure sensor exists
            cur.execute("SELECT 1 FROM sensors WHERE sensor_id = ?", (sid,))
            if not cur.fetchone():
                cur.execute(
                    """
                    INSERT OR IGNORE INTO sensors (
                        sensor_id, physical_quantity, manufacturer, model, serial_number, is_synthetic
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (sid, quantity, "AUTO_REGISTERED", "DYNAMIC_SENSOR", sid, 0),
                )

            # Insert channel if not exists
            cur.execute(
                """
                INSERT INTO channels (
                    channel_id, run_id, label, quantity, raw_unit, engineering_unit,
                    expected_rate_hz, min_range, max_range, sensor_id,
                    source_adapter, calibration_version, enabled, is_synthetic
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id, channel_id) DO NOTHING
                """,
                (
                    channel_id, run_id, lbl, quantity, raw_unit, engineering_unit,
                    expected_rate_hz, min_range, max_range, sid,
                    source_adapter, calibration_version, 1, 0,
                ),
            )

    def get_channels(self, run_id: str) -> list[ChannelConfig]:
        """Retrieves all channel configurations for a test run."""
        with self.db.cursor() as cursor:
            cursor.execute("SELECT * FROM channels WHERE run_id = ? ORDER BY channel_id ASC", (run_id,))
            rows = cursor.fetchall()

        return [
            ChannelConfig(
                channel_id=row["channel_id"],
                label=row["label"],
                quantity=row["quantity"],
                raw_unit=row["raw_unit"],
                engineering_unit=row["engineering_unit"],
                expected_rate_hz=row["expected_rate_hz"],
                min_range=row["min_range"],
                max_range=row["max_range"],
                sensor_id=row["sensor_id"],
                source_adapter=row["source_adapter"],
                calibration_version=row["calibration_version"],
                enabled=bool(row["enabled"]),
                is_synthetic=bool(row["is_synthetic"]),
            )
            for row in rows
        ]

    # -------------------------------------------------------------------------
    # 2. Test Runs
    # -------------------------------------------------------------------------
    def create_run(self, run: TestRunRecord) -> None:
        """Creates a new test run record in the database."""
        # Ensure source_file_hashes, source_file_path, and archived_source_path are merged into config_snapshot_json
        cfg_snap_str = run.config_snapshot_json
        try:
            snap_dict = json.loads(cfg_snap_str) if cfg_snap_str.strip() not in ("", "{}") else {}
            if run.source_file_hashes and "source_file_hashes" not in snap_dict:
                snap_dict["source_file_hashes"] = run.source_file_hashes
            if run.source_file_path and "source_file_path" not in snap_dict:
                snap_dict["source_file_path"] = run.source_file_path
            if run.archived_source_path and "archived_source_path" not in snap_dict:
                snap_dict["archived_source_path"] = run.archived_source_path
            if snap_dict:
                cfg_snap_str = json.dumps(snap_dict)
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            logger.warning("Failed to serialize config_snapshot_json for run %s: %s", run.run_id, exc, exc_info=True)

        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT INTO runs (
                    run_id, name, operator, test_plan_version, software_version,
                    status, start_time, end_time, config_snapshot_json,
                    total_samples, total_missing, total_duplicates, total_events,
                    notes, is_synthetic
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.run_id,
                    run.name,
                    run.operator,
                    run.test_plan_version,
                    run.software_version,
                    run.status.value,
                    run.start_time.isoformat() if run.start_time else None,
                    run.end_time.isoformat() if run.end_time else None,
                    cfg_snap_str,
                    run.total_samples,
                    run.total_missing,
                    run.total_duplicates,
                    run.total_events,
                    run.notes,
                    1 if run.is_synthetic else 0,
                ),
            )
        logger.info("Test run created: %s (%s)", run.run_id, run.status.value)

    def update_run_status(self, run_id: str, new_status: RunState, end_time: datetime | None = None) -> None:
        """Updates test run lifecycle status and optional end timestamp."""
        with self.db.transaction() as cur:
            if end_time:
                cur.execute(
                    "UPDATE runs SET status = ?, end_time = ? WHERE run_id = ?",
                    (new_status.value, end_time.isoformat(), run_id),
                )
            else:
                cur.execute("UPDATE runs SET status = ? WHERE run_id = ?", (new_status.value, run_id))

    def update_run_summary(
        self,
        run_id: str,
        total_samples: int,
        total_missing: int = 0,
        total_duplicates: int = 0,
        total_events: int = 0,
    ) -> None:
        """Updates aggregate run telemetry summary counts."""
        with self.db.transaction() as cur:
            cur.execute(
                """
                UPDATE runs SET 
                    total_samples = ?,
                    total_missing = ?,
                    total_duplicates = ?,
                    total_events = ?
                WHERE run_id = ?
                """,
                (total_samples, total_missing, total_duplicates, total_events, run_id),
            )

    def update_run_snapshot_metadata(self, run_id: str, metadata: dict[str, Any]) -> None:
        """Merges additional run metadata (e.g. DirectStreamSink path/hash) into config_snapshot_json."""
        with self.db.transaction() as cur:
            cur.execute("SELECT config_snapshot_json FROM runs WHERE run_id = ?", (run_id,))
            row = cur.fetchone()
            snap_dict: dict[str, Any] = {}
            if row and row["config_snapshot_json"]:
                try:
                    parsed = json.loads(row["config_snapshot_json"])
                    if isinstance(parsed, dict):
                        snap_dict = parsed
                except (json.JSONDecodeError, TypeError, ValueError) as exc:
                    logger.warning("Failed to parse config_snapshot_json during metadata update for %s: %s", run_id, exc)
            snap_dict.update(metadata)
            cur.execute(
                "UPDATE runs SET config_snapshot_json = ? WHERE run_id = ?",
                (json.dumps(snap_dict), run_id),
            )

    def get_run(self, run_id: str) -> TestRunRecord | None:
        """Retrieves a single test run record by ID."""
        with self.db.cursor() as cursor:
            cursor.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,))
            row = cursor.fetchone()

        if not row:
            return None

        src_hashes = []
        src_path = None
        archived_path = None
        if row["config_snapshot_json"]:
            try:
                snap = json.loads(row["config_snapshot_json"])
                if isinstance(snap, dict):
                    src_hashes = snap.get("source_file_hashes", [])
                    src_path = snap.get("source_file_path")
                    archived_path = snap.get("archived_source_path")
            except (json.JSONDecodeError, TypeError, ValueError) as exc:
                logger.warning("Failed to parse config_snapshot_json for run %s: %s", row["run_id"], exc, exc_info=True)

        is_degraded = bool(row["is_degraded"]) if "is_degraded" in row.keys() else False
        queue_drops = int(row["queue_drops"]) if "queue_drops" in row.keys() else 0

        return TestRunRecord(
            run_id=row["run_id"],
            name=row["name"],
            operator=row["operator"],
            test_plan_version=row["test_plan_version"],
            software_version=row["software_version"],
            status=RunState(row["status"]),
            start_time=datetime.fromisoformat(row["start_time"]) if row["start_time"] else None,
            end_time=datetime.fromisoformat(row["end_time"]) if row["end_time"] else None,
            config_snapshot_json=row["config_snapshot_json"],
            total_samples=row["total_samples"],
            total_missing=row["total_missing"],
            total_duplicates=row["total_duplicates"],
            total_events=row["total_events"],
            notes=row["notes"],
            is_synthetic=bool(row["is_synthetic"]),
            is_degraded=is_degraded,
            queue_drops=queue_drops,
            source_file_hashes=src_hashes,
            source_file_path=src_path,
            archived_source_path=archived_path,
        )

    def list_runs(self) -> list[TestRunRecord]:
        """Lists all test runs ordered by creation / start time descending."""
        with self.db.cursor() as cursor:
            cursor.execute("SELECT * FROM runs ORDER BY rowid DESC")
            rows = cursor.fetchall()

        results = []
        for row in rows:
            src_hashes = []
            src_path = None
            archived_path = None
            if row["config_snapshot_json"]:
                try:
                    snap = json.loads(row["config_snapshot_json"])
                    if isinstance(snap, dict):
                        src_hashes = snap.get("source_file_hashes", [])
                        src_path = snap.get("source_file_path")
                        archived_path = snap.get("archived_source_path")
                except (json.JSONDecodeError, TypeError, ValueError) as exc:
                    logger.warning("Failed to parse config_snapshot_json for run %s: %s", row["run_id"], exc, exc_info=True)
            is_degraded = bool(row["is_degraded"]) if "is_degraded" in row.keys() else False
            queue_drops = int(row["queue_drops"]) if "queue_drops" in row.keys() else 0
            results.append(
                TestRunRecord(
                    run_id=row["run_id"],
                    name=row["name"],
                    operator=row["operator"],
                    test_plan_version=row["test_plan_version"],
                    software_version=row["software_version"],
                    status=RunState(row["status"]),
                    start_time=datetime.fromisoformat(row["start_time"]) if row["start_time"] else None,
                    end_time=datetime.fromisoformat(row["end_time"]) if row["end_time"] else None,
                    config_snapshot_json=row["config_snapshot_json"],
                    total_samples=row["total_samples"],
                    total_missing=row["total_missing"],
                    total_duplicates=row["total_duplicates"],
                    total_events=row["total_events"],
                    notes=row["notes"],
                    is_synthetic=bool(row["is_synthetic"]),
                    is_degraded=is_degraded,
                    queue_drops=queue_drops,
                    source_file_hashes=src_hashes,
                    source_file_path=src_path,
                    archived_source_path=archived_path,
                )
            )
        return results

    def get_unfinalized_runs(self) -> list[TestRunRecord]:
        """
        Retrieves all runs that were not cleanly terminated (in CONFIGURED, RUNNING, PAUSED, STOPPING).
        Used by CrashRecoveryService to identify interrupted runs on startup.
        """
        with self.db.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM runs WHERE status IN ('CONFIGURED', 'RUNNING', 'PAUSED', 'STOPPING') ORDER BY rowid ASC"
            )
            rows = cursor.fetchall()

        unfinalized = []
        for row in rows:
            run_rec = self.get_run(row["run_id"])
            if run_rec:
                unfinalized.append(run_rec)
        return unfinalized

    def update_run_degraded(self, run_id: str, is_degraded: bool, queue_drops: int = 0) -> None:
        """Updates run degradation state and queue dropped sample count."""
        with self.db.transaction() as cur:
            cur.execute(
                "UPDATE runs SET is_degraded = ?, queue_drops = ? WHERE run_id = ?",
                (1 if is_degraded else 0, queue_drops, run_id),
            )

    def save_run_manifest(self, manifest: RunManifestContract) -> str:
        """
        Persists a durable cryptographic run manifest (REQ-DATA-002).
        """
        if not manifest.manifest_sha256:
            manifest = manifest.with_computed_hash()

        manifest_json = manifest.model_dump_json()
        now_utc = datetime.now(timezone.utc).isoformat()

        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT OR REPLACE INTO run_manifests (
                    manifest_id, run_id, manifest_version, run_status,
                    start_time_utc, stop_time_utc, software_version, git_commit_hash,
                    total_samples_acquired, total_samples_persisted, dropped_sample_count,
                    manifest_json, manifest_sha256, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    manifest.manifest_id,
                    manifest.run_id,
                    manifest.manifest_version,
                    manifest.run_status,
                    manifest.start_time_utc,
                    manifest.stop_time_utc,
                    manifest.software_version,
                    manifest.git_commit_hash,
                    manifest.total_samples_acquired,
                    manifest.total_samples_persisted,
                    manifest.dropped_sample_count,
                    manifest_json,
                    manifest.manifest_sha256,
                    now_utc,
                ),
            )
        logger.info("Saved run manifest %s for run %s (SHA-256: %s)",
                    manifest.manifest_id, manifest.run_id, manifest.manifest_sha256[:12])
        return manifest.manifest_id

    def get_run_manifest(self, run_id: str) -> RunManifestContract | None:
        """Retrieves the latest cryptographic manifest for a test run."""
        with self.db.cursor() as cursor:
            cursor.execute(
                "SELECT manifest_json FROM run_manifests WHERE run_id = ? ORDER BY rowid DESC LIMIT 1",
                (run_id,),
            )
            row = cursor.fetchone()

        if not row:
            return None
        return RunManifestContract.model_validate_json(row["manifest_json"])

    def save_recovery_journal(self, journal: RecoveryJournalContract) -> str:
        """
        Persists a crash recovery journal entry (REQ-DATA-002).
        """
        if not journal.journal_sha256:
            journal = journal.with_computed_hash()

        journal_json = journal.model_dump_json()

        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT OR REPLACE INTO recovery_journals (
                    journal_id, run_id, detected_state, last_persisted_sequence,
                    last_persisted_timestamp_utc, total_persisted_samples,
                    recovery_action_taken, recovered_at_utc, database_integrity_clean,
                    operator_acknowledgment, journal_json, journal_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    journal.journal_id,
                    journal.run_id,
                    journal.detected_state,
                    journal.last_persisted_sequence,
                    journal.last_persisted_timestamp_utc,
                    journal.total_persisted_samples,
                    journal.recovery_action_taken,
                    journal.recovered_at_utc,
                    1 if journal.database_integrity_clean else 0,
                    journal.operator_acknowledgment,
                    journal_json,
                    journal.journal_sha256,
                ),
            )
        logger.info("Saved crash recovery journal %s for run %s", journal.journal_id, journal.run_id)
        return journal.journal_id

    def get_recovery_journals(self, run_id: str | None = None) -> list[RecoveryJournalContract]:
        """Retrieves recovery journals, optionally filtered by run_id."""
        with self.db.cursor() as cursor:
            if run_id:
                cursor.execute(
                    "SELECT journal_json FROM recovery_journals WHERE run_id = ? ORDER BY rowid DESC",
                    (run_id,),
                )
            else:
                cursor.execute("SELECT journal_json FROM recovery_journals ORDER BY rowid DESC")
            rows = cursor.fetchall()

        return [RecoveryJournalContract.model_validate_json(row["journal_json"]) for row in rows]

    def get_run_measurement_stats(self, run_id: str) -> dict[str, Any]:
        """Calculates exact sample counts, max sequence, and time spans for a run."""
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*) as total_samples,
                       COALESCE(MAX(sequence_number), 0) as max_sequence,
                       MIN(source_timestamp) as first_timestamp,
                       MAX(source_timestamp) as last_timestamp,
                       COUNT(DISTINCT channel_id) as channel_count
                FROM measurements_raw
                WHERE run_id = ?
                """,
                (run_id,),
            )
            row = cursor.fetchone()

        if not row:
            return {"total_samples": 0, "max_sequence": 0, "first_timestamp": None, "last_timestamp": None, "channel_count": 0}
        return dict(row)

    # -------------------------------------------------------------------------
    # 2b. Deterministic Trigger Captures (Stage 5)
    # -------------------------------------------------------------------------
    def save_trigger_capture(self, capture: TriggerCaptureRecord) -> str:
        """
        Persists a deterministic trigger event capture and its sample buffer (REQ-TRIG-001).
        """
        if not capture.capture_sha256:
            capture = capture.with_computed_hash()

        capture_json = capture.model_dump_json()
        now_utc = datetime.now(timezone.utc).isoformat()

        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT OR REPLACE INTO trigger_captures (
                    capture_id, run_id, trigger_id, trigger_type,
                    triggered_channel_id, trigger_timestamp_utc, trigger_sequence_number,
                    trigger_value, pre_trigger_count, post_trigger_count, total_samples,
                    capture_sha256, capture_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    capture.capture_id,
                    capture.run_id,
                    capture.trigger_id,
                    capture.trigger_type.value,
                    capture.triggered_channel_id,
                    capture.trigger_timestamp_utc.isoformat(),
                    capture.trigger_sequence_number,
                    capture.trigger_value,
                    capture.pre_trigger_count,
                    capture.post_trigger_count,
                    capture.total_samples,
                    capture.capture_sha256,
                    capture_json,
                    now_utc,
                ),
            )
        logger.info("Saved trigger capture %s for run %s (trigger: %s, samples: %d, SHA-256: %s)",
                    capture.capture_id, capture.run_id, capture.trigger_id, capture.total_samples, capture.capture_sha256[:12])
        return capture.capture_id

    def get_trigger_captures(self, run_id: str | None = None) -> list[TriggerCaptureRecord]:
        """Retrieves trigger capture records, optionally filtered by run_id."""
        with self.db.cursor() as cursor:
            if run_id:
                cursor.execute(
                    "SELECT capture_json FROM trigger_captures WHERE run_id = ? ORDER BY rowid DESC",
                    (run_id,),
                )
            else:
                cursor.execute("SELECT capture_json FROM trigger_captures ORDER BY rowid DESC")
            rows = cursor.fetchall()

        return [TriggerCaptureRecord.model_validate_json(row["capture_json"]) for row in rows]

    def save_dsp_recipe(self, recipe: DSPRecipeNodeContract, run_id: str) -> str:
        """
        Persists an immutable DSP transform recipe node and its cryptographic lineage (REQ-DSP-001).
        """
        recipe_json = recipe.model_dump_json()
        now_utc = datetime.now(timezone.utc).isoformat()
        params_json = json.dumps(recipe.parameters)

        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT OR REPLACE INTO dsp_recipes (
                    recipe_id, run_id, algorithm_name, algorithm_version,
                    input_channel_id, output_channel_id, parameters_json,
                    input_unit, output_unit, filter_delay_samples,
                    filter_delay_seconds, phase_mode, software_version,
                    execution_timestamp_utc, input_sha256, output_sha256,
                    sample_count, recipe_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    recipe.recipe_id,
                    run_id,
                    recipe.algorithm_name,
                    recipe.algorithm_version,
                    recipe.input_channel_id,
                    recipe.output_channel_id,
                    params_json,
                    recipe.input_unit,
                    recipe.output_unit,
                    recipe.filter_delay_samples,
                    recipe.filter_delay_seconds,
                    recipe.phase_mode.value if hasattr(recipe.phase_mode, "value") else str(recipe.phase_mode),
                    recipe.software_version,
                    recipe.execution_timestamp_utc,
                    recipe.input_sha256,
                    recipe.output_sha256,
                    recipe.sample_count,
                    recipe_json,
                    now_utc,
                ),
            )
        logger.info("Saved DSP recipe %s for run %s (%s -> %s, %d samples, SHA-256: %s)",
                    recipe.recipe_id, run_id, recipe.input_channel_id, recipe.output_channel_id,
                    recipe.sample_count, recipe.output_sha256[:12])
        return recipe.recipe_id

    def get_dsp_recipes(self, run_id: str | None = None) -> list[DSPRecipeNodeContract]:
        """Retrieves DSP recipes, optionally filtered by run_id."""
        with self.db.cursor() as cursor:
            if run_id:
                cursor.execute(
                    "SELECT recipe_json FROM dsp_recipes WHERE run_id = ? ORDER BY rowid ASC",
                    (run_id,),
                )
            else:
                cursor.execute("SELECT recipe_json FROM dsp_recipes ORDER BY rowid ASC")
            rows = cursor.fetchall()

        return [DSPRecipeNodeContract.model_validate_json(row["recipe_json"]) for row in rows]


    # -------------------------------------------------------------------------
    # 3. Raw Telemetry Measurements (Append-Only)
    # -------------------------------------------------------------------------
    def insert_raw_measurements_batch(self, records: list[MeasurementRecord]) -> int:
        """
        Inserts a batch of raw measurement records.
        Strictly append-only: duplicate primary keys raise an IntegrityError.
        Preserves the full expanded measurement contract and canonical SI fields.
        """
        if not records:
            return 0

        rows = [
            (
                r.run_id,
                r.channel_id,
                r.sensor_id or f"PT-{r.channel_id}",
                r.sequence_number,
                r.source_timestamp.isoformat(),
                r.receive_timestamp.isoformat(),
                r.raw_value,
                r.raw_unit,
                r.engineering_value,
                r.engineering_unit,
                int(r.quality_status),
                r.calibration_version,
                r.acquisition_source,
                r.schema_version,
                r.measurement_id or "",
                r.source_id,
                r.sequence_origin.value if hasattr(r.sequence_origin, "value") else str(r.sequence_origin),
                str(r.source_timestamp_raw) if r.source_timestamp_raw is not None else None,
                r.receive_monotonic_ns,
                r.clock_id,
                r.raw_payload_hash,
                r.canonical_value,
                r.canonical_unit,
                r.transform_chain_id,
                json.dumps([f.value if hasattr(f, "value") else str(f) for f in r.quality_flags]),
                r.adapter_version or "1.0.0",
                r.firmware_version,
                r.batch_id,
                r.ingest_timestamp_utc.isoformat() if r.ingest_timestamp_utc else None,
            )
            for r in records
        ]

        with self.db.transaction() as cur:
            # GAP-02: Ensure all runs, sensors, and channels referenced in this batch
            # exist to prevent foreign key violation on imported or external streams
            distinct_runs = {r.run_id for r in records}
            distinct_channels = {(r.run_id, r.channel_id, r.sensor_id or f"PT-{r.channel_id}", r.engineering_unit, r.raw_unit) for r in records}

            for rid in distinct_runs:
                cur.execute("SELECT 1 FROM runs WHERE run_id = ?", (rid,))
                if not cur.fetchone():
                    now_iso = datetime.now(timezone.utc).isoformat()
                    cur.execute(
                        """
                        INSERT INTO runs (
                            run_id, name, operator, test_plan_version, software_version,
                            status, start_time, config_snapshot_json, is_synthetic
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (rid, f"Run {rid}", "Operator", "1.0.0", "2.0.0", "RUNNING", now_iso, "{}", 0),
                    )

            for rid, ch_id, s_id, eng_unit, raw_unit in distinct_channels:
                cur.execute("SELECT 1 FROM sensors WHERE sensor_id = ?", (s_id,))
                if not cur.fetchone():
                    cur.execute(
                        """
                        INSERT OR IGNORE INTO sensors (
                            sensor_id, physical_quantity, manufacturer, model, serial_number, is_synthetic
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (s_id, "Unknown", "AUTO_REGISTERED", "DYNAMIC_SENSOR", s_id, 0),
                    )

                cur.execute("SELECT 1 FROM channels WHERE run_id = ? AND channel_id = ?", (rid, ch_id))
                if not cur.fetchone():
                    cur.execute(
                        """
                        INSERT INTO channels (
                            channel_id, run_id, label, quantity, raw_unit, engineering_unit,
                            expected_rate_hz, min_range, max_range, sensor_id,
                            source_adapter, calibration_version, enabled, is_synthetic
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            ch_id,
                            rid,
                            ch_id.replace("_", " ").title(),
                            "Unknown",
                            raw_unit or "V",
                            eng_unit or "V",
                            100.0,
                            -1000.0,
                            1000.0,
                            s_id,
                            "DYNAMIC_AUTO_REGISTRATION",
                            "1.0.0",
                            1,
                            0,
                        ),
                    )

            cur.executemany(
                """
                INSERT INTO measurements_raw (
                    run_id, channel_id, sensor_id, sequence_number, source_timestamp, receive_timestamp,
                    raw_value, raw_unit, engineering_value, engineering_unit,
                    quality_status, calibration_version, acquisition_source, schema_version,
                    measurement_id, source_id, sequence_origin, source_timestamp_raw,
                    receive_monotonic_ns, clock_id, raw_payload_hash, canonical_value,
                    canonical_unit, transform_chain_id, quality_flags, adapter_version,
                    firmware_version, batch_id, ingest_timestamp_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def get_raw_measurements(
        self,
        run_id: str,
        channel_id: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int | None = None,
    ) -> list[MeasurementRecord]:
        """
        Retrieves raw measurement records for a run and optional channel within a time range.
        If limit is None, all matching records are retrieved without truncation.
        Restores full expanded measurement contract fields with complete fidelity.
        """
        query = "SELECT * FROM measurements_raw WHERE run_id = ?"
        params: list[str | int] = [run_id]

        if channel_id:
            query += " AND channel_id = ?"
            params.append(channel_id)

        if start_time:
            query += " AND source_timestamp >= ?"
            params.append(start_time.isoformat())
        if end_time:
            query += " AND source_timestamp <= ?"
            params.append(end_time.isoformat())

        query += " ORDER BY sequence_number ASC, channel_id ASC"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)

        with self.db.cursor() as cursor:
            cursor.execute(query, params)
            rows = cursor.fetchall()

        records: list[MeasurementRecord] = []
        for row in rows:
            row_keys = row.keys()
            qflags_raw = row["quality_flags"] if "quality_flags" in row_keys else "[]"
            try:
                qflags_list = [QualityFlag(q) for q in json.loads(qflags_raw)] if qflags_raw else []
            except (json.JSONDecodeError, TypeError, ValueError) as exc:
                logger.warning("Failed to parse quality_flags for run %s: %s", row["run_id"], exc, exc_info=True)
                qflags_list = []

            seq_orig_raw = row["sequence_origin"] if "sequence_origin" in row_keys else "ADAPTER"
            try:
                seq_origin = SequenceOrigin(seq_orig_raw)
            except (TypeError, ValueError) as exc:
                logger.warning("Invalid sequence_origin %r for run %s: %s", seq_orig_raw, row["run_id"], exc, exc_info=True)
                seq_origin = SequenceOrigin.ADAPTER

            rec = MeasurementRecord(
                run_id=row["run_id"],
                channel_id=row["channel_id"],
                sensor_id=row["sensor_id"],
                sequence_number=row["sequence_number"],
                source_timestamp=datetime.fromisoformat(row["source_timestamp"]),
                receive_timestamp=datetime.fromisoformat(row["receive_timestamp"]),
                raw_value=row["raw_value"],
                raw_unit=row["raw_unit"],
                engineering_value=row["engineering_value"],
                engineering_unit=row["engineering_unit"],
                quality_status=row["quality_status"],
                calibration_version=row["calibration_version"],
                acquisition_source=row["acquisition_source"],
                schema_version=row["schema_version"],
                measurement_id=row["measurement_id"] if ("measurement_id" in row_keys and row["measurement_id"]) else "",
                source_id=row["source_id"] if "source_id" in row_keys else None,
                sequence_origin=seq_origin,
                source_timestamp_raw=row["source_timestamp_raw"] if "source_timestamp_raw" in row_keys else None,
                receive_monotonic_ns=row["receive_monotonic_ns"] if "receive_monotonic_ns" in row_keys else None,
                clock_id=row["clock_id"] if "clock_id" in row_keys else None,
                raw_payload_hash=row["raw_payload_hash"] if "raw_payload_hash" in row_keys else None,
                canonical_value=row["canonical_value"] if "canonical_value" in row_keys else None,
                canonical_unit=row["canonical_unit"] if "canonical_unit" in row_keys else None,
                transform_chain_id=row["transform_chain_id"] if "transform_chain_id" in row_keys else None,
                quality_flags=qflags_list,
                adapter_version=row["adapter_version"] if "adapter_version" in row_keys else "1.0.0",
                firmware_version=row["firmware_version"] if "firmware_version" in row_keys else None,
                batch_id=row["batch_id"] if "batch_id" in row_keys else None,
                ingest_timestamp_utc=datetime.fromisoformat(row["ingest_timestamp_utc"]) if ("ingest_timestamp_utc" in row_keys and row["ingest_timestamp_utc"]) else None,
            )
            records.append(rec)

        return records

    def get_sample_count(self, run_id: str, channel_id: str | None = None) -> int:
        """Returns total sample count for a run and optional channel."""
        with self.db.cursor() as cursor:
            if channel_id:
                cursor.execute(
                    "SELECT COUNT(*) FROM measurements_raw WHERE run_id = ? AND channel_id = ?",
                    (run_id, channel_id),
                )
            else:
                cursor.execute("SELECT COUNT(*) FROM measurements_raw WHERE run_id = ?", (run_id,))
            return cursor.fetchone()[0]

    def get_channel_summary_stats(self, run_id: str, channel_id: str) -> dict[str, float | int | None]:
        """Returns aggregate statistical metrics (count, min, max, mean) directly from SQLite."""
        with self.db.cursor() as cursor:
            cursor.execute(
                """
                SELECT 
                    COUNT(*),
                    MIN(engineering_value),
                    MAX(engineering_value),
                    AVG(engineering_value)
                FROM measurements_raw
                WHERE run_id = ? AND channel_id = ?
                """,
                (run_id, channel_id),
            )
            row = cursor.fetchone()
            if not row or row[0] == 0:
                return {"count": 0, "min": None, "max": None, "mean": None}
            return {
                "count": int(row[0]),
                "min": float(row[1]) if row[1] is not None else None,
                "max": float(row[2]) if row[2] is not None else None,
                "mean": float(row[3]) if row[3] is not None else None,
            }

    # -------------------------------------------------------------------------
    # 4. Derived Measurements
    # -------------------------------------------------------------------------
    def insert_derived_measurements_batch(self, records: list[DerivedMeasurementRecord]) -> int:
        """Inserts derived/filtered measurements."""
        if not records:
            return 0

        rows = [
            (
                r.run_id,
                r.channel_id,
                r.sequence_number,
                r.timestamp.isoformat(),
                r.derived_value,
                r.derived_unit,
                r.transform_id,
                r.processing_version,
            )
            for r in records
        ]

        with self.db.transaction() as cur:
            cur.executemany(
                """
                INSERT INTO measurements_derived (
                    run_id, channel_id, sequence_number, timestamp,
                    derived_value, derived_unit, transform_id, processing_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def get_derived_measurements(
        self,
        run_id: str,
        channel_id: str | None = None,
    ) -> list[DerivedMeasurementRecord]:
        """Retrieves derived measurements for a run and optional channel."""
        query = "SELECT * FROM measurements_derived WHERE run_id = ?"
        params: list[str] = [run_id]

        if channel_id:
            query += " AND channel_id = ?"
            params.append(channel_id)

        query += " ORDER BY sequence_number ASC"

        with self.db.cursor() as cursor:
            cursor.execute(query, params)
            rows = cursor.fetchall()

        return [
            DerivedMeasurementRecord(
                run_id=row["run_id"],
                channel_id=row["channel_id"],
                sequence_number=row["sequence_number"],
                timestamp=datetime.fromisoformat(row["timestamp"]),
                derived_value=row["derived_value"],
                derived_unit=row["derived_unit"],
                transform_id=row["transform_id"],
                processing_version=row["processing_version"],
            )
            for row in rows
        ]

    # -------------------------------------------------------------------------
    # 5. Advisory Alarm Rules & Events
    # -------------------------------------------------------------------------
    def register_alarm_rule(
        self,
        rule_id: str,
        rule_version: str,
        rule_type: str,
        severity: str,
        threshold_value: float,
        channel_id: str | None = None,
        persistence_seconds: float = 0.0,
        hysteresis_value: float = 0.0,
        window_seconds: float = 1.0,
        description: str = "",
        is_active: bool = True,
        is_synthetic: bool = True,
    ) -> None:
        """Registers or updates an advisory alarm rule."""
        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT INTO alarm_rules (
                    rule_id, rule_version, channel_id, rule_type, severity,
                    threshold_value, persistence_seconds, hysteresis_value, window_seconds,
                    description, is_active, is_synthetic
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rule_id) DO UPDATE SET
                    rule_version=excluded.rule_version,
                    channel_id=excluded.channel_id,
                    rule_type=excluded.rule_type,
                    severity=excluded.severity,
                    threshold_value=excluded.threshold_value,
                    persistence_seconds=excluded.persistence_seconds,
                    hysteresis_value=excluded.hysteresis_value,
                    window_seconds=excluded.window_seconds,
                    description=excluded.description,
                    is_active=excluded.is_active,
                    is_synthetic=excluded.is_synthetic
                """,
                (
                    rule_id,
                    rule_version,
                    channel_id,
                    rule_type,
                    severity,
                    threshold_value,
                    persistence_seconds,
                    hysteresis_value,
                    window_seconds,
                    description,
                    1 if is_active else 0,
                    1 if is_synthetic else 0,
                ),
            )

    def delete_alarm_rule(self, rule_id: str) -> str:
        """
        Deletes an alarm rule if it has no historical events referencing it,
        otherwise deactivates it (is_active = 0) to preserve foreign-key audit integrity.
        Returns 'deleted', 'deactivated', or 'not_found'.
        """
        with self.db.transaction() as cur:
            cur.execute("SELECT 1 FROM alarm_rules WHERE rule_id = ?", (rule_id,))
            if cur.fetchone() is None:
                return "not_found"
            cur.execute("SELECT COUNT(1) FROM events WHERE rule_id = ?", (rule_id,))
            ref_count = cur.fetchone()[0]
            if ref_count > 0:
                cur.execute("UPDATE alarm_rules SET is_active = 0 WHERE rule_id = ?", (rule_id,))
                return "deactivated"
            cur.execute("DELETE FROM alarm_rules WHERE rule_id = ?", (rule_id,))
            return "deleted"

    def get_alarm_rules(self, active_only: bool = True) -> list[AlarmRule]:
        """Retrieves registered advisory alarm rules from the database."""
        query = "SELECT * FROM alarm_rules"
        if active_only:
            query += " WHERE is_active = 1"
        query += " ORDER BY rule_id ASC"

        with self.db.cursor() as cur:
            cur.execute(query)
            rows = cur.fetchall()

        rules: list[AlarmRule] = []
        for row in rows:
            keys = row.keys() if hasattr(row, "keys") else ()
            win_s = float(row["window_seconds"]) if "window_seconds" in keys and row["window_seconds"] else 1.0
            rules.append(
                AlarmRule(
                    rule_id=row["rule_id"],
                    rule_version=row["rule_version"],
                    channel_id=row["channel_id"],
                    rule_type=AlarmRuleType(row["rule_type"]),
                    severity=EventSeverity(row["severity"]),
                    threshold_value=row["threshold_value"],
                    persistence_seconds=row["persistence_seconds"],
                    hysteresis_value=row["hysteresis_value"],
                    window_seconds=win_s,
                    description=row["description"],
                    is_active=bool(row["is_active"]),
                    is_synthetic=bool(row["is_synthetic"]),
                )
            )
        return rules

    def insert_event(self, event: EventRecord) -> None:
        """Inserts a triggered advisory event."""
        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT INTO events (
                    event_id, run_id, channel_id, rule_id, rule_version, event_type,
                    severity, detected_timestamp, cleared_timestamp, observed_value,
                    configured_limit, lifecycle_status, acknowledgement_actor,
                    acknowledgement_timestamp, review_actor, review_timestamp,
                    review_note, schema_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.run_id,
                    event.channel_id,
                    event.rule_id,
                    event.rule_version,
                    event.event_type,
                    event.severity.value,
                    event.detected_timestamp.isoformat(),
                    event.cleared_timestamp.isoformat() if event.cleared_timestamp else None,
                    event.observed_value,
                    event.configured_limit,
                    event.lifecycle_status.value,
                    event.acknowledgement_actor,
                    event.acknowledgement_timestamp.isoformat() if event.acknowledgement_timestamp else None,
                    event.review_actor,
                    event.review_timestamp.isoformat() if event.review_timestamp else None,
                    event.review_note,
                    event.schema_version,
                ),
            )

    def update_event_lifecycle(
        self,
        event_id: str,
        new_status: EventLifecycleState,
        actor: str | None = None,
        timestamp: datetime | None = None,
        review_actor: str | None = None,
        review_timestamp: datetime | None = None,
        review_note: str | None = None,
    ) -> None:
        """Updates event lifecycle status (ACKNOWLEDGED, CLEARED, REVIEWED)."""
        ts_str = timestamp.isoformat() if timestamp else datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as cur:
            if new_status == EventLifecycleState.ACKNOWLEDGED:
                cur.execute(
                    """
                    UPDATE events SET 
                        lifecycle_status = ?,
                        acknowledgement_actor = ?,
                        acknowledgement_timestamp = ?
                    WHERE event_id = ?
                    """,
                    (new_status.value, actor, ts_str, event_id),
                )
            elif new_status == EventLifecycleState.CLEARED:
                cur.execute(
                    "UPDATE events SET lifecycle_status = ?, cleared_timestamp = ? WHERE event_id = ?",
                    (new_status.value, ts_str, event_id),
                )
            elif new_status == EventLifecycleState.REVIEWED:
                rev_actor = review_actor or actor
                rev_ts = review_timestamp.isoformat() if review_timestamp else ts_str
                cur.execute(
                    """
                    UPDATE events SET 
                        lifecycle_status = ?,
                        review_actor = ?,
                        review_timestamp = ?,
                        review_note = ?
                    WHERE event_id = ?
                    """,
                    (new_status.value, rev_actor, rev_ts, review_note, event_id),
                )
            if cur.rowcount == 0:
                raise KeyError(f"Event not found in database for lifecycle update: {event_id}")

    def get_event(self, event_id: str) -> EventRecord | None:
        """Retrieves a single advisory event by event_id."""
        with self.db.cursor() as cursor:
            cursor.execute("SELECT * FROM events WHERE event_id = ?", (event_id,))
            row = cursor.fetchone()

        if not row:
            return None

        return self._row_to_event(row)

    def _row_to_event(self, row) -> EventRecord:
        """Helper deserializing a database row to an EventRecord."""
        return EventRecord(
            event_id=row["event_id"],
            run_id=row["run_id"],
            channel_id=row["channel_id"],
            rule_id=row["rule_id"],
            rule_version=row["rule_version"],
            event_type=row["event_type"],
            severity=EventSeverity(row["severity"]),
            detected_timestamp=datetime.fromisoformat(row["detected_timestamp"]),
            cleared_timestamp=datetime.fromisoformat(row["cleared_timestamp"]) if row["cleared_timestamp"] else None,
            observed_value=row["observed_value"],
            configured_limit=row["configured_limit"],
            lifecycle_status=EventLifecycleState(row["lifecycle_status"]),
            acknowledgement_actor=row["acknowledgement_actor"],
            acknowledgement_timestamp=datetime.fromisoformat(row["acknowledgement_timestamp"]) if row["acknowledgement_timestamp"] else None,
            review_actor=row["review_actor"] if "review_actor" in row.keys() else None,
            review_timestamp=datetime.fromisoformat(row["review_timestamp"]) if "review_timestamp" in row.keys() and row["review_timestamp"] else None,
            review_note=row["review_note"],
            schema_version=row["schema_version"],
        )

    def get_events_for_run(self, run_id: str) -> list[EventRecord]:
        """Retrieves all advisory events for a test run."""
        with self.db.cursor() as cursor:
            cursor.execute("SELECT * FROM events WHERE run_id = ? ORDER BY detected_timestamp ASC", (run_id,))
            rows = cursor.fetchall()

        return [self._row_to_event(row) for row in rows]

    def get_all_events(self, limit: int = 5000) -> list[EventRecord]:
        """Retrieves all advisory events across all runs, ordered by detected_timestamp DESC."""
        with self.db.cursor() as cursor:
            cursor.execute("SELECT * FROM events ORDER BY detected_timestamp DESC LIMIT ?", (limit,))
            rows = cursor.fetchall()

        return [self._row_to_event(row) for row in rows]

    # -------------------------------------------------------------------------
    # 6. Annotations & Audit Log
    # -------------------------------------------------------------------------
    def add_annotation(self, annotation: RunAnnotation) -> int:
        """Appends an operator note or phase marker to a test run."""
        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT INTO run_annotations (
                    run_id, timestamp, relative_time_s, author, annotation_type, note
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    annotation.run_id,
                    annotation.timestamp.isoformat(),
                    annotation.relative_time_s,
                    annotation.author,
                    annotation.annotation_type,
                    annotation.note,
                ),
            )
            return cur.lastrowid or 0

    def get_annotations_for_run(self, run_id: str) -> list[RunAnnotation]:
        """Retrieves all annotations for a test run."""
        with self.db.cursor() as cursor:
            cursor.execute("SELECT * FROM run_annotations WHERE run_id = ? ORDER BY timestamp ASC", (run_id,))
            rows = cursor.fetchall()

        return [
            RunAnnotation(
                annotation_id=row["annotation_id"],
                run_id=row["run_id"],
                timestamp=datetime.fromisoformat(row["timestamp"]),
                relative_time_s=row["relative_time_s"],
                author=row["author"],
                annotation_type=row["annotation_type"],
                note=row["note"],
            )
            for row in rows
        ]

    def log_audit(self, event: AuditEvent) -> int:
        """Writes an immutable record to the audit log."""
        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT INTO audit_log (
                    actor, action, object_type, object_id, timestamp, before_state, after_state, reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.actor,
                    event.action,
                    event.object_type,
                    event.object_id,
                    event.timestamp.isoformat(),
                    event.before_state,
                    event.after_state,
                    event.reason,
                ),
            )
            return cur.lastrowid or 0

    def get_audit_logs(self, limit: int | None = 100) -> list[AuditEvent]:
        """Retrieves recent audit log entries, or all entries without truncation if limit is None."""
        query = "SELECT * FROM audit_log ORDER BY rowid DESC"
        params: list[int] = []
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)

        with self.db.cursor() as cursor:
            cursor.execute(query, params)
            rows = cursor.fetchall()

        return [
            AuditEvent(
                audit_id=row["audit_id"],
                actor=row["actor"],
                action=row["action"],
                object_type=row["object_type"],
                object_id=row["object_id"],
                timestamp=datetime.fromisoformat(row["timestamp"]),
                before_state=row["before_state"],
                after_state=row["after_state"],
                reason=row["reason"],
            )
            for row in rows
        ]

    def get_audit_logs_for_run(self, run_id: str, limit: int | None = None) -> list[AuditEvent]:
        """
        Retrieves audit entries specifically associated with the target run_id.
        Matches object_id, child events of the run, or references in reason/state.
        Strictly excludes entries belonging exclusively to other runs.
        """
        query = """
            SELECT * FROM audit_log
            WHERE object_id = ?
               OR object_id IN (SELECT event_id FROM events WHERE run_id = ?)
               OR reason LIKE ?
               OR before_state LIKE ?
               OR after_state LIKE ?
            ORDER BY rowid ASC
        """
        wildcard = f"%{run_id}%"
        params: list[str | int] = [run_id, run_id, wildcard, wildcard, wildcard]
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)

        with self.db.cursor() as cursor:
            cursor.execute(query, params)
            rows = cursor.fetchall()

        return [
            AuditEvent(
                audit_id=row["audit_id"],
                actor=row["actor"],
                action=row["action"],
                object_type=row["object_type"],
                object_id=row["object_id"],
                timestamp=datetime.fromisoformat(row["timestamp"]),
                before_state=row["before_state"],
                after_state=row["after_state"],
                reason=row["reason"],
            )
            for row in rows
        ]

    # -------------------------------------------------------------------------
    # 7. Signal Analysis & Diagnostics Persistence
    # -------------------------------------------------------------------------
    def save_analysis_summary(self, summary: RunAnalysisSummary) -> int:
        """Stores a serialized RunAnalysisSummary in the analysis_results table."""
        json_str = summary.model_dump_json()
        ts_str = summary.analyzed_timestamp.isoformat()
        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT INTO analysis_results (
                    run_id, analyzed_timestamp, software_version, summary_json, schema_version
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (summary.run_id, ts_str, summary.software_version, json_str, "1.3.0"),
            )
            return cur.lastrowid or 0

    def get_analysis_summary(self, run_id: str) -> RunAnalysisSummary | None:
        """Retrieves the most recent RunAnalysisSummary for a test run, or None."""
        with self.db.cursor() as cur:
            cur.execute(
                "SELECT summary_json FROM analysis_results WHERE run_id = ? ORDER BY result_id DESC LIMIT 1",
                (run_id,),
            )
            row = cur.fetchone()

        if not row:
            return None

        return RunAnalysisSummary.model_validate_json(row["summary_json"])

    # -------------------------------------------------------------------------
    # 8. Technical Reports & Export Bundles (Stage 8)
    # -------------------------------------------------------------------------
    def save_report_manifest(self, manifest: ReportManifest) -> int:
        """Stores a generated report or export bundle manifest in the reports table."""
        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT INTO reports (
                    run_id, file_path, file_type, file_size_bytes, sha256_checksum,
                    generated_timestamp, operator, software_version, total_records, is_synthetic,
                    digital_signature_hex, digital_signature_public_key, digital_signature_signer
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    manifest.run_id,
                    manifest.file_path,
                    manifest.file_type,
                    manifest.file_size_bytes,
                    manifest.sha256_checksum,
                    manifest.generated_timestamp.isoformat(),
                    manifest.operator,
                    manifest.software_version,
                    manifest.total_records,
                    1 if manifest.is_synthetic else 0,
                    manifest.digital_signature_hex,
                    manifest.digital_signature_public_key,
                    manifest.digital_signature_signer,
                ),
            )
            return cur.lastrowid or 0

    @staticmethod
    def _row_to_report_manifest(row) -> ReportManifest:
        keys = row.keys() if hasattr(row, "keys") else ()
        return ReportManifest(
            report_id=str(row["report_id"]),
            run_id=row["run_id"],
            file_path=row["file_path"],
            file_type=row["file_type"],
            file_size_bytes=row["file_size_bytes"],
            sha256_checksum=row["sha256_checksum"],
            generated_timestamp=datetime.fromisoformat(row["generated_timestamp"]),
            operator=row["operator"],
            software_version=row["software_version"],
            total_records=row["total_records"],
            is_synthetic=bool(row["is_synthetic"]),
            digital_signature_hex=row["digital_signature_hex"] if "digital_signature_hex" in keys else None,
            digital_signature_public_key=row["digital_signature_public_key"] if "digital_signature_public_key" in keys else None,
            digital_signature_signer=row["digital_signature_signer"] if "digital_signature_signer" in keys else None,
        )

    def get_reports_for_run(self, run_id: str) -> list[ReportManifest]:
        """Retrieves all generated reports and export manifests for a test run."""
        with self.db.cursor() as cur:
            cur.execute(
                "SELECT * FROM reports WHERE run_id = ? ORDER BY generated_timestamp DESC",
                (run_id,),
            )
            rows = cur.fetchall()

        return [self._row_to_report_manifest(row) for row in rows]

    def get_all_reports(self, limit: int = 100) -> list[ReportManifest]:
        """Retrieves all generated reports and export manifests ordered by generation timestamp descending."""
        with self.db.cursor() as cur:
            cur.execute("SELECT * FROM reports ORDER BY generated_timestamp DESC LIMIT ?", (limit,))
            rows = cur.fetchall()

        return [self._row_to_report_manifest(row) for row in rows]

    # -------------------------------------------------------------------------
    # 9. Exploratory Machine Learning Anomaly Detection (Stage 9)
    # -------------------------------------------------------------------------
    def save_ml_evaluation(self, evaluation: MLEvaluationMetrics) -> int:
        """Stores a completed ML anomaly evaluation record in the ml_evaluations table."""
        json_str = evaluation.model_dump_json()
        ts_str = evaluation.evaluated_timestamp.isoformat()
        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT INTO ml_evaluations (
                    run_id, model_name, model_version, model_type, baseline_run_id,
                    evaluated_timestamp, channel_id, total_samples, ground_truth_count,
                    predicted_count, true_positives, false_positives, false_negatives,
                    true_negatives, precision, recall, f1_score, false_alarm_rate,
                    detection_delay_s, disclaimer, metrics_json, schema_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    evaluation.evaluation_run_id,
                    evaluation.model_name,
                    evaluation.model_version,
                    evaluation.model_type.value,
                    evaluation.baseline_run_id,
                    ts_str,
                    evaluation.channel_id,
                    evaluation.total_samples,
                    evaluation.ground_truth_count,
                    evaluation.predicted_count,
                    evaluation.true_positives,
                    evaluation.false_positives,
                    evaluation.false_negatives,
                    evaluation.true_negatives,
                    evaluation.precision,
                    evaluation.recall,
                    evaluation.f1_score,
                    evaluation.false_alarm_rate_per_1000,
                    evaluation.detection_delay_seconds,
                    evaluation.disclaimer,
                    json_str,
                    evaluation.schema_version,
                ),
            )
            return cur.lastrowid or 0

    def get_ml_evaluations(self, run_id: str) -> list[MLEvaluationMetrics]:
        """Retrieves all ML evaluation metric records for the specified test run."""
        with self.db.cursor() as cur:
            cur.execute(
                "SELECT metrics_json FROM ml_evaluations WHERE run_id = ? ORDER BY evaluated_timestamp DESC",
                (run_id,),
            )
            rows = cur.fetchall()

        return [MLEvaluationMetrics.model_validate_json(row["metrics_json"]) for row in rows]

    def backup_database(self, dest_path: Path | str, actor: str = "SYSTEM_ADMIN") -> Path:
        """Creates an online backup of the SQLite database and logs an audit trail event."""
        p = self.db.backup_database(dest_path)
        try:
            self.log_audit(
                AuditEvent(
                    actor=actor,
                    action="BACKUP_DATABASE",
                    object_type="DATABASE",
                    object_id=str(p),
                    timestamp=datetime.now(timezone.utc),
                    reason=f"Created verified online database backup at {p.name}",
                )
            )
        except (sqlite3.Error, ValueError, OSError) as exc:
            logger.warning("Could not log audit event for database backup: %s", exc, exc_info=True)
        return p

    def restore_database(self, src_path: Path | str, actor: str = "SYSTEM_ADMIN") -> bool:
        """Restores the SQLite database from a verified backup and logs an audit trail event."""
        res = self.db.restore_database(src_path)
        try:
            self.log_audit(
                AuditEvent(
                    actor=actor,
                    action="RESTORE_DATABASE",
                    object_type="DATABASE",
                    object_id=str(src_path),
                    timestamp=datetime.now(timezone.utc),
                    reason=f"Restored database from verified backup {Path(src_path).name}",
                )
            )
        except (sqlite3.Error, ValueError, OSError) as exc:
            logger.warning("Could not log audit event for database restore: %s", exc, exc_info=True)
        return res

    # -------------------------------------------------------------------------
    # 15. Stage 12: Model Cards, Data Lineage & Validation Reports
    # -------------------------------------------------------------------------
    def save_model_card(self, card: ModelCard) -> None:
        """Persists a standardized model card in SQLite."""
        if not card.sha256_checksum:
            card.sha256_checksum = card.compute_checksum()
        card_json = card.model_dump_json()
        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT OR REPLACE INTO model_cards (
                    card_id, model_name, model_version, model_type, created_at,
                    training_lineage_id, card_json, card_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    card.card_id,
                    card.model_name,
                    card.model_version,
                    card.model_type.value if hasattr(card.model_type, "value") else str(card.model_type),
                    card.created_at.isoformat(),
                    card.training_lineage_id,
                    card_json,
                    card.sha256_checksum,
                ),
            )

    def get_model_card(self, card_id: str) -> Optional[ModelCard]:
        """Retrieves a model card by unique card_id."""
        with self.db.transaction() as cur:
            cur.execute(
                "SELECT card_json FROM model_cards WHERE card_id = ?",
                (card_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            return ModelCard.model_validate_json(row["card_json"])

    def list_model_cards(self, model_name: Optional[str] = None) -> list[ModelCard]:
        """Lists stored model cards, optionally filtered by model_name."""
        with self.db.transaction() as cur:
            if model_name:
                cur.execute(
                    "SELECT card_json FROM model_cards WHERE model_name = ? ORDER BY created_at DESC",
                    (model_name,),
                )
            else:
                cur.execute("SELECT card_json FROM model_cards ORDER BY created_at DESC")
            rows = cur.fetchall()
            return [ModelCard.model_validate_json(r["card_json"]) for r in rows]

    def save_data_lineage(self, lineage: DataLineageRecord) -> None:
        """Persists an immutable data lineage record in SQLite."""
        if not lineage.sha256_checksum:
            lineage.sha256_checksum = lineage.compute_checksum()
        lineage_json = lineage.model_dump_json()
        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT OR REPLACE INTO data_lineage (
                    lineage_id, dataset_id, model_name, model_version, split_strategy,
                    has_sample_overlap, created_at, lineage_json, lineage_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lineage.lineage_id,
                    lineage.dataset_id,
                    lineage.model_name,
                    lineage.model_version,
                    lineage.split_strategy,
                    1 if lineage.has_sample_overlap else 0,
                    lineage.created_at.isoformat(),
                    lineage_json,
                    lineage.sha256_checksum,
                ),
            )

    def get_data_lineage(self, lineage_id: str) -> Optional[DataLineageRecord]:
        """Retrieves a data lineage record by lineage_id."""
        with self.db.transaction() as cur:
            cur.execute(
                "SELECT lineage_json FROM data_lineage WHERE lineage_id = ?",
                (lineage_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            return DataLineageRecord.model_validate_json(row["lineage_json"])

    def save_model_validation_report(self, report: ModelValidationReport) -> None:
        """Persists a structured model validation report in SQLite."""
        if not report.sha256_checksum:
            report.sha256_checksum = report.compute_checksum()
        report_json = report.model_dump_json()
        with self.db.transaction() as cur:
            cur.execute(
                """
                INSERT OR REPLACE INTO model_validation_reports (
                    report_id, model_name, model_version, model_card_id, lineage_id,
                    validation_verdict, generated_at, report_json, report_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report.report_id,
                    report.model_name,
                    report.model_version,
                    report.model_card_id,
                    report.lineage_id,
                    report.validation_verdict,
                    report.generated_at.isoformat(),
                    report_json,
                    report.sha256_checksum,
                ),
            )

    def get_model_validation_report(self, report_id: str) -> Optional[ModelValidationReport]:
        """Retrieves a model validation report by report_id."""
        with self.db.transaction() as cur:
            cur.execute(
                "SELECT report_json FROM model_validation_reports WHERE report_id = ?",
                (report_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            return ModelValidationReport.model_validate_json(row["report_json"])

    def list_model_validation_reports(self, model_card_id: Optional[str] = None) -> list[ModelValidationReport]:
        """Lists stored validation reports, optionally filtered by model_card_id."""
        with self.db.transaction() as cur:
            if model_card_id:
                cur.execute(
                    "SELECT report_json FROM model_validation_reports WHERE model_card_id = ? ORDER BY generated_at DESC",
                    (model_card_id,),
                )
            else:
                cur.execute("SELECT report_json FROM model_validation_reports ORDER BY generated_at DESC")
            rows = cur.fetchall()
            return [ModelValidationReport.model_validate_json(r["report_json"]) for r in rows]



