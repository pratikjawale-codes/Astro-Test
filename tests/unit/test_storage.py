"""Unit tests for SQLite persistence and append-only repository."""

import sqlite3
import threading
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest

from astro_test.contracts.annotation import RunAnnotation
from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.channel import get_default_synthetic_channels
from astro_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity
from astro_test.contracts.measurement import DerivedMeasurementRecord, MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.run import RunState, TestRunRecord
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository


@pytest.fixture
def repo(tmp_path: Path) -> TelemetryRepository:
    """Fixture providing a temporary disk-based TelemetryRepository."""
    db_file = tmp_path / "test_telemetry.db"
    db_mgr = DatabaseManager(db_path=db_file)
    return TelemetryRepository(db_manager=db_mgr)


def test_database_initialization_and_wal(tmp_path: Path):
    """Verify SQLite initializes tables, enables foreign keys, and configures WAL mode."""
    db_file = tmp_path / "wal_test.db"
    mgr = DatabaseManager(db_path=db_file)
    cur = mgr.connection.cursor()

    # Foreign keys must be ON
    cur.execute("PRAGMA foreign_keys;")
    assert cur.fetchone()[0] == 1

    # Journal mode must be WAL
    cur.execute("PRAGMA journal_mode;")
    assert cur.fetchone()[0].lower() == "wal"

    # Schema version recorded
    cur.execute("SELECT version_id FROM schema_migrations ORDER BY version_id ASC;")
    versions = [r[0] for r in cur.fetchall()]
    assert "1.0.0" in versions
    assert "1.1.0" in versions
    assert "1.2.0" in versions
    assert "1.3.0" in versions
    assert "1.4.0" in versions

    mgr.close()


def test_run_lifecycle_crud(repo: TelemetryRepository):
    """Verify test run creation, channel registration, and lifecycle state updates."""
    run_id = "RUN-STORAGE-001"
    run = TestRunRecord(
        run_id=run_id,
        name="Hotfire Simulation Test 01",
        operator="Test Engineer",
        status=RunState.CONFIGURED,
        is_synthetic=True,
    )
    repo.create_run(run)

    # Register channels
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    # Verify channels registered
    loaded_channels = repo.get_channels(run_id)
    assert len(loaded_channels) == 4

    # Update lifecycle to RUNNING
    start_ts = datetime.now(timezone.utc)
    repo.update_run_status(run_id, RunState.RUNNING)
    loaded_run = repo.get_run(run_id)
    assert loaded_run is not None
    assert loaded_run.status == RunState.RUNNING

    # Update lifecycle to COMPLETED
    end_ts = start_ts + timedelta(seconds=10)
    repo.update_run_status(run_id, RunState.COMPLETED, end_time=end_ts)
    completed_run = repo.get_run(run_id)
    assert completed_run.status == RunState.COMPLETED
    assert completed_run.end_time == end_ts


def test_batch_raw_measurements_insert(repo: TelemetryRepository):
    """Verify high-throughput batch insert and time-window queries."""
    run_id = "RUN-BATCH-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Batch Test", operator="Engineer"))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    now = datetime.now(timezone.utc)
    records: list[MeasurementRecord] = []
    for seq in range(500):
        ts = now + timedelta(milliseconds=seq * 10)
        rec = MeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=seq,
            source_timestamp=ts,
            receive_timestamp=ts,
            raw_value=5.0,
            raw_unit="V",
            engineering_value=5000.0 + seq,
            engineering_unit="kPa",
            quality_status=0,
            calibration_version="CAL-V1",
            acquisition_source="SIMULATOR",
        )
        records.append(rec)

    inserted = repo.insert_raw_measurements_batch(records)
    assert inserted == 500
    assert repo.get_sample_count(run_id, "CH-001") == 500

    # Query time window slice
    mid_start = now + timedelta(milliseconds=1000)
    mid_end = now + timedelta(milliseconds=2000)
    window_records = repo.get_raw_measurements(run_id, "CH-001", start_time=mid_start, end_time=mid_end)
    assert len(window_records) > 0
    assert window_records[0].source_timestamp >= mid_start
    assert window_records[-1].source_timestamp <= mid_end
    assert window_records[0].sensor_id == "PT-SYNTH-01"


def test_raw_record_14_field_fidelity(repo: TelemetryRepository):
    """
    CRITICAL REGRESSION TEST:
    Verify that all 14 mandatory fields of MeasurementRecord (including sensor_id)
    survive SQLite roundtrip persistence with 100% data fidelity.
    """
    run_id = "RUN-FIDELITY-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Fidelity Test", operator="Engineer"))
    repo.register_channels(run_id, list(get_default_synthetic_channels().values()))

    src_time = datetime(2026, 11, 18, 12, 0, 0, 123456, tzinfo=timezone.utc)
    rcv_time = datetime(2026, 11, 18, 12, 0, 0, 234567, tzinfo=timezone.utc)

    original = MeasurementRecord(
        run_id=run_id,
        channel_id="CH-001",
        sensor_id="PT-SYNTH-01",
        sequence_number=100,
        source_timestamp=src_time,
        receive_timestamp=rcv_time,
        raw_value=4.8765,
        raw_unit="V",
        engineering_value=4876.5,
        engineering_unit="kPa",
        quality_status=0,
        calibration_version="CAL-SYNTH-V2.1",
        acquisition_source="SIMULATOR_DETERMINISTIC",
        schema_version="1.0.0",
    )

    repo.insert_raw_measurements_batch([original])
    reloaded_list = repo.get_raw_measurements(run_id=run_id, channel_id="CH-001")
    assert len(reloaded_list) == 1
    reloaded = reloaded_list[0]

    # Verify all 14 fields individually
    assert reloaded.run_id == original.run_id
    assert reloaded.channel_id == original.channel_id
    assert reloaded.sensor_id == original.sensor_id
    assert reloaded.sequence_number == original.sequence_number
    assert reloaded.source_timestamp == original.source_timestamp
    assert reloaded.receive_timestamp == original.receive_timestamp
    assert reloaded.raw_value == pytest.approx(original.raw_value)
    assert reloaded.raw_unit == original.raw_unit
    assert reloaded.engineering_value == pytest.approx(original.engineering_value)
    assert reloaded.engineering_unit == original.engineering_unit
    assert reloaded.quality_status == original.quality_status
    assert reloaded.calibration_version == original.calibration_version
    assert reloaded.acquisition_source == original.acquisition_source
    assert reloaded.schema_version == original.schema_version

    # Model equality verification
    assert reloaded == original


def test_raw_data_append_only_triggers(repo: TelemetryRepository):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that SQLite triggers block UPDATE and DELETE queries on measurements_raw,
    guaranteeing immutable append-only persistence.
    """
    run_id = "RUN-IMMUTABLE-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Immutable Test", operator="Engineer"))
    repo.register_channels(run_id, list(get_default_synthetic_channels().values()))

    now = datetime.now(timezone.utc)
    rec = MeasurementRecord(
        run_id=run_id,
        channel_id="CH-001",
        sensor_id="PT-SYNTH-01",
        sequence_number=1,
        source_timestamp=now,
        receive_timestamp=now,
        raw_value=5.0,
        raw_unit="V",
        engineering_value=5000.0,
        engineering_unit="kPa",
        quality_status=0,
        calibration_version="CAL-V1",
        acquisition_source="SIMULATOR",
    )
    repo.insert_raw_measurements_batch([rec])

    # 1. Attempt UPDATE via raw SQL
    with pytest.raises(sqlite3.DatabaseError) as exc_update:
        repo.db.connection.execute(
            "UPDATE measurements_raw SET engineering_value = 99999.0 WHERE run_id = ?",
            (run_id,),
        )
    assert "IMMUTABILITY ERROR" in str(exc_update.value)

    # 2. Attempt DELETE via raw SQL
    with pytest.raises(sqlite3.DatabaseError) as exc_delete:
        repo.db.connection.execute(
            "DELETE FROM measurements_raw WHERE run_id = ?",
            (run_id,),
        )
    assert "IMMUTABILITY ERROR" in str(exc_delete.value)


def test_database_reopening_fidelity(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Persist run data, close connection, reopen database file, and verify
    100% data integrity and schema recovery.
    """
    db_file = tmp_path / "reopen_test.db"
    mgr1 = DatabaseManager(db_path=db_file)
    repo1 = TelemetryRepository(db_manager=mgr1)

    run_id = "RUN-REOPEN-01"
    repo1.create_run(TestRunRecord(run_id=run_id, name="Reopen Test", operator="Engineer"))
    repo1.register_channels(run_id, list(get_default_synthetic_channels().values()))

    now = datetime.now(timezone.utc)
    recs = [
        MeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=i,
            source_timestamp=now + timedelta(seconds=i),
            receive_timestamp=now + timedelta(seconds=i),
            raw_value=1.0 * i,
            raw_unit="V",
            engineering_value=100.0 * i,
            engineering_unit="kPa",
            quality_status=0,
            calibration_version="CAL-V1",
            acquisition_source="SIM",
        )
        for i in range(25)
    ]
    repo1.insert_raw_measurements_batch(recs)

    # Close connection
    mgr1.close()

    # Reopen connection in fresh manager
    mgr2 = DatabaseManager(db_path=db_file)
    repo2 = TelemetryRepository(db_manager=mgr2)

    loaded_run = repo2.get_run(run_id)
    assert loaded_run is not None
    assert loaded_run.name == "Reopen Test"
    assert repo2.get_sample_count(run_id, "CH-001") == 25

    loaded_recs = repo2.get_raw_measurements(run_id, "CH-001", limit=50)
    assert len(loaded_recs) == 25
    assert loaded_recs[24].sequence_number == 24
    assert loaded_recs[24].engineering_value == 2400.0

    mgr2.close()


def test_advisory_event_lifecycle(repo: TelemetryRepository):
    """Verify advisory event insertion and full 4-stage lifecycle transitions."""
    run_id = "RUN-EVT-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Event Test", operator="Engineer"))

    # Register rule
    repo.register_alarm_rule(
        rule_id="RULE-HIGH-P",
        rule_version="1.0.0",
        channel_id="CH-001",
        rule_type="THRESHOLD_HIGH",
        severity="WARNING",
        threshold_value=7500.0,
    )

    now = datetime.now(timezone.utc)
    event = EventRecord(
        event_id="EVT-001",
        run_id=run_id,
        channel_id="CH-001",
        rule_id="RULE-HIGH-P",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.WARNING,
        detected_timestamp=now,
        observed_value=7850.0,
        configured_limit=7500.0,
        lifecycle_status=EventLifecycleState.ACTIVE,
    )
    repo.insert_event(event)

    # State 2: Acknowledged by Operator
    ack_ts = now + timedelta(seconds=5)
    repo.update_event_lifecycle(
        "EVT-001",
        EventLifecycleState.ACKNOWLEDGED,
        actor="Operator Pratik",
        timestamp=ack_ts,
    )
    ev_ack = repo.get_events_for_run(run_id)[0]
    assert ev_ack.lifecycle_status == EventLifecycleState.ACKNOWLEDGED
    assert ev_ack.acknowledgement_actor == "Operator Pratik"

    # State 3: Cleared
    clear_ts = now + timedelta(seconds=12)
    repo.update_event_lifecycle("EVT-001", EventLifecycleState.CLEARED, timestamp=clear_ts)
    ev_clear = repo.get_events_for_run(run_id)[0]
    assert ev_clear.lifecycle_status == EventLifecycleState.CLEARED
    assert ev_clear.cleared_timestamp == clear_ts

    # State 4: Reviewed
    repo.update_event_lifecycle(
        "EVT-001",
        EventLifecycleState.REVIEWED,
        review_note="Transient pressure spike during valve seating.",
    )
    ev_rev = repo.get_events_for_run(run_id)[0]
    assert ev_rev.lifecycle_status == EventLifecycleState.REVIEWED
    assert "Transient pressure spike" in ev_rev.review_note


def test_annotations_and_audit_log(repo: TelemetryRepository):
    """Verify run annotations and immutable audit trail logging."""
    run_id = "RUN-AUDIT-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Audit Test", operator="Engineer"))

    now = datetime.now(timezone.utc)
    anno = RunAnnotation(
        run_id=run_id,
        timestamp=now,
        relative_time_s=15.5,
        author="Lead Engineer",
        annotation_type="PHASE_MARKER",
        note="Engine Chilldown Sequence Initiated",
    )
    repo.add_annotation(anno)
    annos = repo.get_annotations_for_run(run_id)
    assert len(annos) == 1
    assert annos[0].annotation_type == "PHASE_MARKER"

    audit_entry = AuditEvent(
        actor="Lead Engineer",
        action="CONFIG_EDIT",
        object_type="CHANNEL",
        object_id="CH-001",
        timestamp=now,
        before_state="rate=50Hz",
        after_state="rate=100Hz",
        reason="Higher sampling required for transient analysis",
    )
    repo.log_audit(audit_entry)
    logs = repo.get_audit_logs(limit=10)
    assert len(logs) == 1
    assert logs[0].action == "CONFIG_EDIT"
    assert logs[0].actor == "Lead Engineer"


def test_concurrent_database_access(tmp_path: Path):
    """
    CRITICAL REGRESSION TEST:
    Verify that concurrent readers and writers accessing DatabaseManager/TelemetryRepository
    across multiple threads execute without OperationalErrors, data corruption, or deadlock.
    """
    db_file = tmp_path / "concurrent_access.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    run_id = "RUN-CONCURRENT-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Concurrent Access Test", operator="Engineer"))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    errors: list[Exception] = []
    num_samples_per_thread = 50

    def writer_worker(thread_idx: int) -> None:
        try:
            now = datetime.now(timezone.utc)
            ch_id = f"CH-00{(thread_idx % 4) + 1}"
            sensor_id = channels[(thread_idx % 4)].sensor_id
            batch = [
                MeasurementRecord(
                    run_id=run_id,
                    channel_id=ch_id,
                    sensor_id=sensor_id,
                    sequence_number=thread_idx * 1000 + i,
                    source_timestamp=now + timedelta(milliseconds=i),
                    receive_timestamp=now + timedelta(milliseconds=i),
                    raw_value=5.0,
                    raw_unit="V",
                    engineering_value=100.0 + i,
                    engineering_unit="bar",
                    quality_status=0,
                    calibration_version="CAL-V1",
                    acquisition_source="CONCURRENT_TEST",
                )
                for i in range(num_samples_per_thread)
            ]
            repo.insert_raw_measurements_batch(batch)
        except Exception as exc:
            errors.append(exc)

    def reader_worker() -> None:
        try:
            for _ in range(10):
                repo.list_runs()
                repo.get_run(run_id)
                repo.get_sample_count(run_id)
                time.sleep(0.005)
        except Exception as exc:
            errors.append(exc)

    threads: list[threading.Thread] = []
    # 4 concurrent writer threads
    for t_idx in range(4):
        threads.append(threading.Thread(target=writer_worker, args=(t_idx,)))
    # 2 concurrent reader threads
    for _ in range(2):
        threads.append(threading.Thread(target=reader_worker))

    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)

    assert len(errors) == 0, f"Concurrent database access generated errors: {errors}"
    total_persisted = repo.get_sample_count(run_id)
    assert total_persisted == 4 * num_samples_per_thread
    mgr.close()


def test_database_migration_v1_0_0_to_v1_1_0_backfill_and_fidelity(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that an existing v1.0.0 database (where measurements_raw lacked sensor_id):
    1. Is migrated automatically to v1.1.0 upon opening with DatabaseManager.
    2. Preserves 100% of existing raw measurement records without data loss.
    3. Backfills sensor_id from channels table for configured channels.
    4. Falls back to 'UNKNOWN_SENSOR' for unmapped/legacy channels.
    5. Preserves all other 13 fields with byte/value fidelity.
    6. Re-enforces append-only triggers preventing mutation of migrated records.
    """
    db_file = tmp_path / "legacy_v100.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("PRAGMA foreign_keys = ON;")

    # 1. Manually construct pure v1.0.0 schema
    conn.executescript(
        """
        CREATE TABLE schema_migrations (
            version_id TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL,
            description TEXT NOT NULL
        );
        INSERT INTO schema_migrations VALUES ('1.0.0', '2026-01-01T00:00:00Z', 'Initial schema v1.0.0');

        CREATE TABLE runs (
            run_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            operator TEXT NOT NULL,
            test_plan_version TEXT NOT NULL DEFAULT 'TP-001',
            software_version TEXT NOT NULL DEFAULT '0.1.0',
            status TEXT NOT NULL DEFAULT 'COMPLETED',
            start_time TEXT,
            end_time TEXT,
            config_snapshot_json TEXT NOT NULL DEFAULT '{}',
            total_samples INTEGER NOT NULL DEFAULT 0,
            total_missing INTEGER NOT NULL DEFAULT 0,
            total_duplicates INTEGER NOT NULL DEFAULT 0,
            total_events INTEGER NOT NULL DEFAULT 0,
            notes TEXT,
            is_synthetic INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE sensors (
            sensor_id TEXT PRIMARY KEY,
            manufacturer TEXT,
            model TEXT,
            serial_number TEXT,
            physical_quantity TEXT NOT NULL,
            calibration_reference TEXT,
            calibration_due_date TEXT,
            is_synthetic INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE channels (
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
            PRIMARY KEY (run_id, channel_id)
        );

        -- Legacy measurements_raw WITHOUT sensor_id
        CREATE TABLE measurements_raw (
            run_id TEXT NOT NULL,
            channel_id TEXT NOT NULL,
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
            schema_version TEXT NOT NULL DEFAULT '1.0.0',
            PRIMARY KEY (run_id, channel_id, sequence_number)
        );

        CREATE TRIGGER prevent_raw_update
        BEFORE UPDATE ON measurements_raw
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY ERROR: Mutation of raw measurement records is prohibited.');
        END;

        CREATE TRIGGER prevent_raw_delete
        BEFORE DELETE ON measurements_raw
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY ERROR: Deletion of raw measurement records is prohibited.');
        END;
        """
    )

    # 2. Populate legacy data
    run_id = "RUN-LEGACY-001"
    conn.execute("INSERT INTO runs (run_id, name, operator) VALUES (?, 'Legacy Run', 'Operator');", (run_id,))
    conn.execute(
        "INSERT INTO channels (channel_id, run_id, label, quantity, raw_unit, engineering_unit, expected_rate_hz, min_range, max_range, sensor_id, source_adapter, calibration_version) "
        "VALUES ('CH-001', ?, 'Pressure', 'Pressure', 'V', 'kPa', 100.0, 0, 10000, 'PT-SYNTH-01', 'SIM', 'CAL-V1'), "
        "       ('CH-002', ?, 'Temp', 'Temperature', 'V', '°C', 10.0, -200, 300, 'TC-SYNTH-02', 'SIM', 'CAL-V1');",
        (run_id, run_id),
    )

    now = datetime(2026, 11, 18, 10, 0, 0, tzinfo=timezone.utc)
    raw_rows = []
    # 50 records for CH-001 (mapped to PT-SYNTH-01)
    for i in range(50):
        raw_rows.append((
            run_id, "CH-001", i, (now + timedelta(milliseconds=i*10)).isoformat(), (now + timedelta(milliseconds=i*10)).isoformat(),
            5.0, "V", 5000.0 + i, "kPa", 0, "CAL-V1", "SIM", "1.0.0"
        ))
    # 30 records for CH-002 (mapped to TC-SYNTH-02)
    for i in range(30):
        raw_rows.append((
            run_id, "CH-002", i, (now + timedelta(milliseconds=i*100)).isoformat(), (now + timedelta(milliseconds=i*100)).isoformat(),
            2.5, "V", 25.0 + i, "°C", 0, "CAL-V1", "SIM", "1.0.0"
        ))
    # 10 records for an unmapped channel (no entry in channels table)
    for i in range(10):
        raw_rows.append((
            run_id, "CH-UNMAPPED", i, (now + timedelta(milliseconds=i*50)).isoformat(), (now + timedelta(milliseconds=i*50)).isoformat(),
            1.0, "V", 10.0, "bar", 0, "CAL-V1", "SIM", "1.0.0"
        ))

    conn.executemany(
        """
        INSERT INTO measurements_raw (
            run_id, channel_id, sequence_number, source_timestamp, receive_timestamp,
            raw_value, raw_unit, engineering_value, engineering_unit, quality_status,
            calibration_version, acquisition_source, schema_version
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        raw_rows,
    )
    conn.commit()
    conn.close()

    # 3. Open legacy database with DatabaseManager (triggering auto-migration)
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    # 4. Verify migration applied
    with mgr.cursor() as cur:
        cur.execute("SELECT version_id FROM schema_migrations ORDER BY version_id ASC")
        applied_versions = [row[0] for row in cur.fetchall()]
        assert "1.0.0" in applied_versions
        assert "1.1.0" in applied_versions

        # Verify table structure has sensor_id
        cur.execute("PRAGMA table_info(measurements_raw)")
        cols = {row[1]: row[2] for row in cur.fetchall()}
        assert "sensor_id" in cols
        assert "TEXT" in cols["sensor_id"]

    # 5. Verify records preserved and sensor_id backfilled
    ch001_recs = repo.get_raw_measurements(run_id, "CH-001", limit=100)
    assert len(ch001_recs) == 50
    assert all(r.sensor_id == "PT-SYNTH-01" for r in ch001_recs)
    assert ch001_recs[0].engineering_value == 5000.0
    assert ch001_recs[-1].engineering_value == 5049.0

    ch002_recs = repo.get_raw_measurements(run_id, "CH-002", limit=100)
    assert len(ch002_recs) == 30
    assert all(r.sensor_id == "TC-SYNTH-02" for r in ch002_recs)

    unmapped_recs = repo.get_raw_measurements(run_id, "CH-UNMAPPED", limit=100)
    assert len(unmapped_recs) == 10
    assert all(r.sensor_id == "UNKNOWN_SENSOR" for r in unmapped_recs)

    # Total sample count matches 90
    assert repo.get_sample_count(run_id) == 90

    # 6. Verify triggers are restored and enforce immutability on migrated table
    with pytest.raises(sqlite3.IntegrityError, match="IMMUTABILITY ERROR: Mutation"):
        with mgr.transaction() as cur:
            cur.execute("UPDATE measurements_raw SET raw_value = 999.0 WHERE run_id = ?", (run_id,))

    with pytest.raises(sqlite3.IntegrityError, match="IMMUTABILITY ERROR: Deletion"):
        with mgr.transaction() as cur:
            cur.execute("DELETE FROM measurements_raw WHERE run_id = ?", (run_id,))

    mgr.close()


def test_schema_migration_v1_1_0_to_v1_2_0_events(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that an existing v1.1.0 database safely migrates to v1.2.0:
    1. Preserves existing event records.
    2. Adds review_actor and review_timestamp columns without data loss.
    3. Successfully updates and retrieves full review lifecycle metadata.
    """
    db_file = tmp_path / "legacy_v110_events.db"
    conn = sqlite3.connect(db_file)

    # 1. Create baseline migrations and v1.1.0 events table (lacking review_actor and review_timestamp)
    conn.executescript(
        """
        CREATE TABLE schema_migrations (
            version_id TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL,
            description TEXT NOT NULL
        );
        INSERT INTO schema_migrations VALUES ('1.0.0', '2026-11-18T10:00:00Z', 'Baseline 1.0.0');
        INSERT INTO schema_migrations VALUES ('1.1.0', '2026-11-18T10:05:00Z', 'Migration 1.1.0');

        CREATE TABLE runs (
            run_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            operator TEXT NOT NULL,
            test_plan_version TEXT DEFAULT '1.0.0',
            software_version TEXT DEFAULT '0.1.0',
            status TEXT DEFAULT 'CONFIGURED',
            start_time TEXT,
            end_time TEXT,
            config_snapshot_json TEXT,
            total_samples INTEGER DEFAULT 0,
            total_missing INTEGER DEFAULT 0,
            total_duplicates INTEGER DEFAULT 0,
            total_events INTEGER DEFAULT 0,
            notes TEXT,
            is_synthetic INTEGER DEFAULT 1
        );

        CREATE TABLE alarm_rules (
            rule_id TEXT PRIMARY KEY,
            rule_version TEXT NOT NULL,
            channel_id TEXT,
            rule_type TEXT NOT NULL,
            severity TEXT NOT NULL,
            threshold_value REAL NOT NULL,
            persistence_seconds REAL DEFAULT 0.0,
            hysteresis_value REAL DEFAULT 0.0,
            description TEXT,
            is_active INTEGER DEFAULT 1,
            is_synthetic INTEGER DEFAULT 1
        );

        -- Legacy v1.1.0 events table WITHOUT review_actor or review_timestamp
        CREATE TABLE events (
            event_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            channel_id TEXT,
            rule_id TEXT NOT NULL,
            rule_version TEXT NOT NULL,
            event_type TEXT NOT NULL,
            severity TEXT NOT NULL,
            detected_timestamp TEXT NOT NULL,
            cleared_timestamp TEXT,
            observed_value REAL NOT NULL,
            configured_limit REAL NOT NULL,
            lifecycle_status TEXT NOT NULL,
            acknowledgement_actor TEXT,
            acknowledgement_timestamp TEXT,
            review_note TEXT,
            schema_version TEXT DEFAULT '1.1.0'
        );
        """
    )

    # Insert legacy run, rule, and event
    conn.execute("INSERT INTO runs (run_id, name, operator) VALUES ('RUN-MIG-01', 'Mig Run', 'Op');")
    conn.execute(
        "INSERT INTO alarm_rules (rule_id, rule_version, channel_id, rule_type, severity, threshold_value) "
        "VALUES ('RULE-01', '1.0.0', 'CH-001', 'THRESHOLD_HIGH', 'WARNING', 5000.0);"
    )
    conn.execute(
        """
        INSERT INTO events (
            event_id, run_id, channel_id, rule_id, rule_version, event_type,
            severity, detected_timestamp, cleared_timestamp, observed_value,
            configured_limit, lifecycle_status, acknowledgement_actor,
            acknowledgement_timestamp, review_note, schema_version
        ) VALUES (
            'EVT-LEGACY-001', 'RUN-MIG-01', 'CH-001', 'RULE-01', '1.0.0', 'THRESHOLD_HIGH',
            'WARNING', '2026-11-18T10:10:00Z', '2026-11-18T10:11:00Z', 5200.0,
            5000.0, 'CLEARED', 'Op-Legacy', '2026-11-18T10:10:30Z', NULL, '1.1.0'
        );
        """
    )
    conn.commit()
    conn.close()

    # 2. Open legacy database with DatabaseManager (triggers auto-migration to v1.2.0)
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    # 3. Verify migration v1.2.0 applied
    with mgr.cursor() as cur:
        cur.execute("SELECT version_id FROM schema_migrations ORDER BY version_id ASC")
        applied = [r[0] for r in cur.fetchall()]
        assert "1.0.0" in applied
        assert "1.1.0" in applied
        assert "1.2.0" in applied

        cur.execute("PRAGMA table_info(events)")
        cols = {r[1]: r[2] for r in cur.fetchall()}
        assert "review_actor" in cols
        assert "review_timestamp" in cols

    # 4. Verify existing record preserved and can be updated to REVIEWED
    existing = repo.get_events_for_run("RUN-MIG-01")
    assert len(existing) == 1
    assert existing[0].event_id == "EVT-LEGACY-001"
    assert existing[0].lifecycle_status == EventLifecycleState.CLEARED
    assert existing[0].acknowledgement_actor == "Op-Legacy"
    assert existing[0].review_actor is None

    # Perform post-test review on migrated event
    t_rev = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    repo.update_event_lifecycle(
        event_id="EVT-LEGACY-001",
        new_status=EventLifecycleState.REVIEWED,
        review_actor="Lead Propulsion Reviewer",
        review_timestamp=t_rev,
        review_note="Verified post-migration analytical evaluation.",
    )

    # Verify reload has full metadata intact
    updated = repo.get_events_for_run("RUN-MIG-01")
    assert len(updated) == 1
    assert updated[0].lifecycle_status == EventLifecycleState.REVIEWED
    assert updated[0].review_actor == "Lead Propulsion Reviewer"
    assert updated[0].review_timestamp == t_rev
    assert "analytical evaluation" in updated[0].review_note

    mgr.close()


def test_update_event_lifecycle_raises_key_error_on_missing_row(repo: TelemetryRepository):
    """
    Verify TelemetryRepository.update_event_lifecycle checks cur.rowcount > 0
    and raises KeyError if the target event does not exist in SQLite.
    """
    with pytest.raises(KeyError, match="Event not found in database for lifecycle update: EVT-NONEXISTENT"):
        repo.update_event_lifecycle(
            event_id="EVT-NONEXISTENT",
            new_status=EventLifecycleState.ACKNOWLEDGED,
            actor="OP-TEST",
        )

    with pytest.raises(KeyError, match="Event not found in database for lifecycle update: EVT-NONEXISTENT"):
        repo.update_event_lifecycle(
            event_id="EVT-NONEXISTENT",
            new_status=EventLifecycleState.CLEARED,
        )

    with pytest.raises(KeyError, match="Event not found in database for lifecycle update: EVT-NONEXISTENT"):
        repo.update_event_lifecycle(
            event_id="EVT-NONEXISTENT",
            new_status=EventLifecycleState.REVIEWED,
            review_actor="Analyst",
            review_note="Remarks",
        )


def test_repository_get_event(repo: TelemetryRepository):
    """Verify TelemetryRepository.get_event retrieves a single event record or None."""
    run_id = "RUN-GET-EVT-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Get Evt Run", operator="Op"))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)
    repo.register_alarm_rule(
        rule_id="RULE-HIGH",
        rule_version="1.0.0",
        rule_type="THRESHOLD_HIGH",
        severity="CRITICAL",
        threshold_value=8500.0,
        channel_id="CH-001",
    )

    # Non-existent returns None
    assert repo.get_event("EVT-NOT-THERE") is None

    # Insert event
    t0 = datetime(2026, 11, 18, 14, 0, 0, tzinfo=timezone.utc)
    evt = EventRecord(
        event_id="EVT-GET-001",
        run_id=run_id,
        channel_id="CH-001",
        rule_id="RULE-HIGH",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.CRITICAL,
        detected_timestamp=t0,
        observed_value=8550.0,
        configured_limit=8500.0,
        lifecycle_status=EventLifecycleState.ACTIVE,
    )
    repo.insert_event(evt)

    # Existing returns full EventRecord
    loaded = repo.get_event("EVT-GET-001")
    assert loaded is not None
    assert loaded.event_id == "EVT-GET-001"
    assert loaded.run_id == run_id
    assert loaded.severity == EventSeverity.CRITICAL
    assert loaded.observed_value == 8550.0


def test_storage_worker_strict_fifo_under_queue_saturation(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that under queue saturation, event inserts and updates preserve strict FIFO
    ordering across primary and overflow queues. An update must NEVER overtake an insert,
    and rowcount validation in the repository ensures that if ordering were inverted,
    a KeyError would be detected.
    """
    db_file = tmp_path / "fifo_saturation.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)
    run_id = "RUN-FIFO-SAT-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="FIFO Saturation Run", operator="Op"))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)
    repo.register_alarm_rule(
        rule_id="RULE-FIFO",
        rule_version="1.0.0",
        rule_type="THRESHOLD_HIGH",
        severity="CRITICAL",
        threshold_value=8500.0,
        channel_id="CH-001",
    )

    from astro_test.storage.storage_worker import StorageWorker

    # Small queue capacity = 2
    worker = StorageWorker(repository=repo, max_queue_size=2)

    # Use a barrier to simulate SQLite I/O latency on the first batch, ensuring queue saturation
    barrier = threading.Event()
    real_insert_batch = repo.insert_raw_measurements_batch
    first_call_done = threading.Event()

    def delayed_insert(records):
        first_call_done.set()
        barrier.wait(timeout=5.0)
        return real_insert_batch(records)

    repo.insert_raw_measurements_batch = delayed_insert

    worker.start()

    # 1. Enqueue Batch 1 (picked up by worker, which waits on barrier)
    batch1 = [
        MeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sensor_id="PT-101",
            sequence_number=1,
            source_timestamp=datetime.now(timezone.utc),
            receive_timestamp=datetime.now(timezone.utc),
            raw_value=5.0,
            raw_unit="V",
            engineering_value=5000.0,
            engineering_unit="kPa",
            quality_status=QualityStatus.GOOD,
            calibration_version="1.0.0",
            acquisition_source="SYNTHETIC",
            schema_version="1.0.0",
        )
    ]
    worker.enqueue_batch(batch1)
    # Wait until worker begins executing delayed_insert
    assert first_call_done.wait(timeout=2.0) is True

    # 2. Fill the remaining 2 slots of the primary queue while worker is blocked on batch 1
    batch2 = [
        MeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sensor_id="PT-101",
            sequence_number=2,
            source_timestamp=datetime.now(timezone.utc),
            receive_timestamp=datetime.now(timezone.utc),
            raw_value=5.1,
            raw_unit="V",
            engineering_value=5100.0,
            engineering_unit="kPa",
            quality_status=QualityStatus.GOOD,
            calibration_version="1.0.0",
            acquisition_source="SYNTHETIC",
            schema_version="1.0.0",
        )
    ]
    batch3 = [
        MeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sensor_id="PT-101",
            sequence_number=3,
            source_timestamp=datetime.now(timezone.utc),
            receive_timestamp=datetime.now(timezone.utc),
            raw_value=5.2,
            raw_unit="V",
            engineering_value=5200.0,
            engineering_unit="kPa",
            quality_status=QualityStatus.GOOD,
            calibration_version="1.0.0",
            acquisition_source="SYNTHETIC",
            schema_version="1.0.0",
        )
    ]
    worker.enqueue_batch(batch2)
    worker.enqueue_batch(batch3)
    assert worker.queue_size == 2

    # 3. Enqueue an EVENT_INSERT for an event -> Queue is completely full (size=2), so it goes to overflow buffer!
    t0 = datetime(2026, 11, 18, 14, 30, 0, tzinfo=timezone.utc)
    event_id = "EVT-FIFO-001"
    evt = EventRecord(
        event_id=event_id,
        run_id=run_id,
        channel_id="CH-001",
        rule_id="RULE-FIFO",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.CRITICAL,
        detected_timestamp=t0,
        observed_value=8600.0,
        configured_limit=8500.0,
        lifecycle_status=EventLifecycleState.ACTIVE,
    )

    insert_results: list[tuple[bool, str | None]] = []
    worker.enqueue_event_insert(evt, on_complete=lambda ok, err: insert_results.append((ok, err)))
    assert worker.overflow_count == 1
    assert len(worker._overflow_buffer) == 1

    # 4. Enqueue EVENT_UPDATE (ACKNOWLEDGE) -> Must go to overflow buffer to preserve FIFO behind the insert!
    ack_results: list[tuple[bool, str | None]] = []
    t_ack = t0 + timedelta(seconds=1)
    worker.enqueue_event_update(
        event_id=event_id,
        new_status=EventLifecycleState.ACKNOWLEDGED,
        actor="Operator Pratik",
        timestamp=t_ack,
        on_complete=lambda ok, err: ack_results.append((ok, err)),
    )
    assert len(worker._overflow_buffer) == 2

    # 5. Enqueue EVENT_UPDATE (CLEAR) -> Must go to overflow buffer behind ACKNOWLEDGE!
    clear_results: list[tuple[bool, str | None]] = []
    t_clr = t0 + timedelta(seconds=2)
    worker.enqueue_event_update(
        event_id=event_id,
        new_status=EventLifecycleState.CLEARED,
        timestamp=t_clr,
        on_complete=lambda ok, err: clear_results.append((ok, err)),
    )
    assert len(worker._overflow_buffer) == 3

    # 6. Enqueue EVENT_UPDATE (REVIEW) -> Must go to overflow buffer behind CLEAR!
    review_results: list[tuple[bool, str | None]] = []
    t_rev = t0 + timedelta(seconds=3)
    worker.enqueue_event_update(
        event_id=event_id,
        new_status=EventLifecycleState.REVIEWED,
        review_actor="Lead Reviewer OP",
        review_timestamp=t_rev,
        review_note="Verified zero inversion under queue saturation.",
        on_complete=lambda ok, err: review_results.append((ok, err)),
    )
    assert len(worker._overflow_buffer) == 4

    # 7. Release barrier to let worker drain everything
    barrier.set()

    # 6. Start the worker now to drain everything
    worker.start()
    flushed = worker.flush(timeout=5.0)
    assert flushed is True
    assert worker.stop(timeout=2.0) is True

    # 7. Verify all callbacks reported success without errors
    assert worker.write_errors == 0
    assert len(insert_results) == 1 and insert_results[0][0] is True
    assert len(ack_results) == 1 and ack_results[0][0] is True
    assert len(clear_results) == 1 and clear_results[0][0] is True
    assert len(review_results) == 1 and review_results[0][0] is True

    # 8. Verify the final database state reflects all lifecycle updates in order
    persisted_event = repo.get_event(event_id)
    assert persisted_event is not None
    assert persisted_event.lifecycle_status == EventLifecycleState.REVIEWED
    assert persisted_event.acknowledgement_actor == "Operator Pratik"
    assert persisted_event.acknowledgement_timestamp == t_ack
    assert persisted_event.cleared_timestamp == t_clr
    assert persisted_event.review_actor == "Lead Reviewer OP"
    assert persisted_event.review_timestamp == t_rev
    assert "zero inversion" in persisted_event.review_note

    mgr.close()


def test_analysis_results_persistence(repo: TelemetryRepository):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that Signal Analysis summaries (RunAnalysisSummary) can be persisted to SQLite
    in the analysis_results table (schema v1.3.0) and retrieved intact.
    """
    from astro_test.contracts.analysis import (
        CrossChannelCorrelationResult,
        RunAnalysisSummary,
        SignalStatisticsResult,
        SpectralAnalysisResult,
    )

    run_id = "RUN-ANALYSIS-DB-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Analysis Persistence Run", operator="Operator Analyst"))

    # Initial query returns None
    assert repo.get_analysis_summary(run_id) is None

    t0 = datetime(2026, 11, 18, 14, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(seconds=10)

    stats = SignalStatisticsResult(
        channel_id="CH-001",
        sensor_id="PT-101",
        sample_count=500,
        sampling_rate_hz=50.0,
        mean=5000.5,
        variance=125.0,
        std_dev=11.18,
        rms=5000.51,
        min_value=4950.0,
        max_value=5050.0,
        peak_to_peak=100.0,
        slope=0.5,
        median=5000.0,
        mad=8.0,
        engineering_unit="kPa",
        start_timestamp=t0,
        end_timestamp=t1,
        duration_seconds=10.0,
    )

    spec = SpectralAnalysisResult(
        channel_id="CH-001",
        frequencies=[0.0, 5.0, 10.0, 15.0, 20.0],
        psd=[1.0, 2.5, 100.0, 3.2, 0.8],
        peak_frequency_hz=10.0,
        peak_power=100.0,
        sampling_rate_hz=50.0,
        window="hann",
        nperseg=256,
        noverlap=128,
        frequency_resolution_hz=0.195,
        engineering_unit="kPa",
    )

    corr = CrossChannelCorrelationResult(
        channel_a="CH-001",
        channel_b="CH-002",
        correlation_coefficient=0.885,
        sample_count=500,
    )

    summary = RunAnalysisSummary(
        run_id=run_id,
        channel_stats={"CH-001": stats},
        spectral_results={"CH-001": spec},
        correlations=[corr],
        software_version="0.1.0",
        analyzed_timestamp=datetime.now(timezone.utc),
    )

    # Save to SQLite
    row_id = repo.save_analysis_summary(summary)
    assert row_id > 0

    # Retrieve and verify round-trip fidelity
    loaded = repo.get_analysis_summary(run_id)
    assert loaded is not None
    assert loaded.run_id == run_id
    assert "CH-001" in loaded.channel_stats
    assert loaded.channel_stats["CH-001"].mean == 5000.5
    assert loaded.channel_stats["CH-001"].peak_to_peak == 100.0
    assert loaded.spectral_results["CH-001"].peak_frequency_hz == 10.0
    assert len(loaded.correlations) == 1
    assert loaded.correlations[0].correlation_coefficient == 0.885


def test_derived_measurements_query(repo: TelemetryRepository):
    """Verify storing and querying derived measurements."""
    run_id = "RUN-DERIVED-TEST"
    run = TestRunRecord(
        run_id=run_id,
        name="Derived Test",
        operator="Analyst",
        test_plan_version="1.0",
        software_version="0.1.0",
        config_snapshot_json="{}",
    )
    repo.create_run(run)
    repo.register_channels(run_id, list(get_default_synthetic_channels().values()))

    # Raw measurement prerequisite
    now = datetime.now(timezone.utc)
    raw = MeasurementRecord(
        run_id=run_id,
        channel_id="CH-001",
        sensor_id="PT-SYNTH-01",
        sequence_number=1,
        source_timestamp=now,
        receive_timestamp=now,
        raw_value=4.5,
        raw_unit="V",
        engineering_value=4500.0,
        engineering_unit="kPa",
    )
    repo.insert_raw_measurements_batch([raw])

    derived = DerivedMeasurementRecord(
        run_id=run_id,
        channel_id="CH-001",
        sequence_number=1,
        timestamp=now,
        derived_value=4498.5,
        derived_unit="kPa",
        transform_id="BUTTERWORTH_LOWPASS_10HZ",
        processing_version="1.0.0",
    )
    count = repo.insert_derived_measurements_batch([derived])
    assert count == 1

    fetched = repo.get_derived_measurements(run_id)
    assert len(fetched) == 1
    assert fetched[0].derived_value == 4498.5
    assert fetched[0].transform_id == "BUTTERWORTH_LOWPASS_10HZ"

    # Channel filter
    fetched_ch = repo.get_derived_measurements(run_id, channel_id="CH-001")
    assert len(fetched_ch) == 1
    fetched_empty = repo.get_derived_measurements(run_id, channel_id="CH-002")
    assert len(fetched_empty) == 0


def test_reports_manifest_persistence(repo: TelemetryRepository):
    """Verify storing and querying ReportManifest records."""
    from astro_test.contracts.report import ReportManifest

    run_id = "RUN-REPORT-TEST"
    run = TestRunRecord(
        run_id=run_id,
        name="Report Test",
        operator="Lead Engineer",
        test_plan_version="1.0",
        software_version="0.1.0",
        config_snapshot_json="{}",
    )
    repo.create_run(run)

    manifest = ReportManifest(
        run_id=run_id,
        file_path="/reports/run_report.pdf",
        file_type="PDF_REPORT",
        file_size_bytes=1048576,
        sha256_checksum="abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890",
        generated_timestamp=datetime.now(timezone.utc),
        operator="Lead Engineer",
        software_version="0.1.0",
        total_records=1000,
        is_synthetic=True,
    )

    row_id = repo.save_report_manifest(manifest)
    assert row_id > 0

    reports = repo.get_reports_for_run(run_id)
    assert len(reports) == 1
    assert reports[0].file_path == "/reports/run_report.pdf"
    assert reports[0].sha256_checksum == manifest.sha256_checksum
    assert reports[0].total_records == 1000
    assert reports[0].is_synthetic is True

    all_reports = repo.get_all_reports()
    assert len(all_reports) >= 1


def test_audit_log_immutability_triggers_and_migration(tmp_path: Path):
    """Verify prevent_audit_update and prevent_audit_delete triggers block UPDATE/DELETE on new and migrated DBs."""
    import sqlite3
    from astro_test.contracts.audit import AuditEvent
    from astro_test.storage.connection import DatabaseManager
    from astro_test.storage.repository import TelemetryRepository

    # 1. Fresh DB (schema v1.11.0)
    db_fresh = tmp_path / "fresh_audit.db"
    mgr = DatabaseManager(db_path=db_fresh)
    repo = TelemetryRepository(db_manager=mgr)
    repo.log_audit(
        AuditEvent(
            actor="alice",
            action="TEST_INSERT",
            object_type="SYSTEM",
            object_id="OBJ-1",
            timestamp=datetime.now(timezone.utc),
            reason="Initial insert check",
        )
    )
    with pytest.raises(sqlite3.DatabaseError, match="IMMUTABILITY ERROR"):
        with mgr.transaction() as cur:
            cur.execute("UPDATE audit_log SET actor = 'mallory' WHERE actor = 'alice'")

    with pytest.raises(sqlite3.DatabaseError, match="IMMUTABILITY ERROR"):
        with mgr.transaction() as cur:
            cur.execute("DELETE FROM audit_log")
    mgr.close()

    # 2. Legacy v1.10.0 DB without audit_log triggers gets migrated to v1.11.0
    db_legacy = tmp_path / "legacy_v110.db"
    conn = sqlite3.connect(str(db_legacy))
    conn.execute("CREATE TABLE schema_migrations (version_id TEXT PRIMARY KEY, applied_at TEXT NOT NULL, description TEXT NOT NULL)")
    for ver in ("1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0", "1.6.0", "1.7.0", "1.8.0", "1.9.0", "1.10.0"):
        conn.execute("INSERT INTO schema_migrations VALUES (?, '2026-11-28T00:00:00Z', 'prior')", (ver,))
    conn.execute(
        "CREATE TABLE audit_log (audit_id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT NOT NULL, action TEXT NOT NULL, "
        "object_type TEXT NOT NULL, object_id TEXT NOT NULL, timestamp TEXT NOT NULL, before_state TEXT, after_state TEXT, reason TEXT)"
    )
    conn.execute("INSERT INTO audit_log (actor, action, object_type, object_id, timestamp) VALUES ('alice', 'OLD', 'SYS', '1', '2026-11-28T00:00:00Z')")
    conn.commit()
    conn.close()

    mgr2 = DatabaseManager(db_path=db_legacy)
    with mgr2.cursor() as cur:
        cur.execute("SELECT version_id FROM schema_migrations WHERE version_id = '1.11.0'")
        assert cur.fetchone() is not None
    with pytest.raises(sqlite3.DatabaseError, match="IMMUTABILITY ERROR"):
        with mgr2.transaction() as cur:
            cur.execute("UPDATE audit_log SET actor = 'mallory'")
    mgr2.close()



