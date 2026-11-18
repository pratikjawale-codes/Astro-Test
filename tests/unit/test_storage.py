"""Unit tests for SQLite persistence and append-only repository (Stage 4)."""

import sqlite3
import threading
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest

from astra_test.contracts.annotation import RunAnnotation
from astra_test.contracts.audit import AuditEvent
from astra_test.contracts.channel import get_default_synthetic_channels
from astra_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity
from astra_test.contracts.measurement import DerivedMeasurementRecord, MeasurementRecord
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository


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
    cur.execute("SELECT version_id FROM schema_migrations;")
    assert cur.fetchone()[0] == "1.0.0"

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

    # Stage 2: Acknowledged by Operator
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

    # Stage 3: Cleared
    clear_ts = now + timedelta(seconds=12)
    repo.update_event_lifecycle("EVT-001", EventLifecycleState.CLEARED, timestamp=clear_ts)
    ev_clear = repo.get_events_for_run(run_id)[0]
    assert ev_clear.lifecycle_status == EventLifecycleState.CLEARED
    assert ev_clear.cleared_timestamp == clear_ts

    # Stage 4: Reviewed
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
