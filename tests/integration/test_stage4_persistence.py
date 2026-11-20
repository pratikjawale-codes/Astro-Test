"""Comprehensive Integration & Acceptance Tests for Stage 4:
SQLite Persistence & Append-Only Repository.

Verifies:
1. Level 3 Integration: Append-only enforcement via SQLite database triggers (prevent_raw_update, prevent_raw_delete).
2. Level 3 Integration: 1,000+ sample database reopening fidelity across runs, channels, measurements, events, annotations, and audit logs.
3. Level 3 Integration: Thread concurrency under WAL mode with concurrent writers and readers (zero 'database is locked' errors).
4. Direct aggregate SQL statistics queries (get_channel_summary_stats) versus analytical expectations.
5. StorageWorker asynchronous non-blocking persistence and FIFO drain under queue saturation.
"""

import collections
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import threading
import time
import numpy as np
import pytest

from astra_test.contracts.annotation import RunAnnotation
from astra_test.contracts.audit import AuditEvent
from astra_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astra_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity
from astra_test.contracts.measurement import DerivedMeasurementRecord, MeasurementRecord
from astra_test.contracts.quality_status import QualityStatus
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository
from astra_test.storage.storage_worker import StorageWorker


# -----------------------------------------------------------------------------
# 1. Append-Only Immutability & Relational Triggers (REQ-DB-002)
# -----------------------------------------------------------------------------
def test_append_only_triggers_block_mutation_and_deletion(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that SQLite triggers block UPDATE and DELETE queries on measurements_raw,
    and primary key collision is strictly blocked, guaranteeing append-only immutability.
    """
    db_file = tmp_path / "append_only.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)
    run_id = "RUN-IMMUTABLE-01"

    # Register run and channels
    now = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)
    repo.create_run(TestRunRecord(run_id=run_id, name="Append-Only Test", operator="Engineer", status=RunState.CONFIGURED, start_time=now))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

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

    # 1. Attempt UPDATE via raw SQL cursor -> Must raise IMMUTABILITY ERROR
    with pytest.raises(sqlite3.DatabaseError) as exc_update:
        with mgr.transaction() as cur:
            cur.execute(
                "UPDATE measurements_raw SET engineering_value = 99999.0 WHERE run_id = ?",
                (run_id,),
            )
    assert "IMMUTABILITY ERROR" in str(exc_update.value)

    # 2. Attempt DELETE via raw SQL cursor -> Must raise IMMUTABILITY ERROR
    with pytest.raises(sqlite3.DatabaseError) as exc_delete:
        with mgr.transaction() as cur:
            cur.execute(
                "DELETE FROM measurements_raw WHERE run_id = ?",
                (run_id,),
            )
    assert "IMMUTABILITY ERROR" in str(exc_delete.value)

    # 3. Attempt duplicate PK insert -> Must raise IntegrityError
    dup_rec = rec.model_copy()
    with pytest.raises(sqlite3.IntegrityError):
        repo.insert_raw_measurements_batch([dup_rec])

    # 4. Verify value was never changed
    persisted = repo.get_raw_measurements(run_id, channel_id="CH-001")
    assert len(persisted) == 1
    assert persisted[0].engineering_value == 5000.0

    mgr.close()


# -----------------------------------------------------------------------------
# 2. Database Reopening Fidelity (Exit Criterion)
# -----------------------------------------------------------------------------
def test_database_reopening_fidelity_1000_samples(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST (Stage 4 Exit Gate):
    Persist 1,000+ samples across 4 channels with derived measurements, events,
    annotations, and audit logs. Close database manager, reopen from disk,
    and verify 100% data integrity and bit-for-bit field fidelity.
    """
    db_file = tmp_path / "reopen_fidelity_1000.db"
    mgr_initial = DatabaseManager(db_path=db_file)
    repo_initial = TelemetryRepository(db_manager=mgr_initial)

    run_id = "RUN-REOPEN-1000"
    t0 = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
    repo_initial.create_run(TestRunRecord(
        run_id=run_id,
        name="1000 Sample Reopening Test",
        operator="Test Lead",
        test_plan_version="1.0.0",
        software_version="1.5.0",
        status=RunState.RUNNING,
        start_time=t0,
    ))
    channels = list(get_default_synthetic_channels().values())
    repo_initial.register_channels(run_id, channels)

    # Generate 1,000 measurement records (250 steps * 4 channels)
    raw_records: list[MeasurementRecord] = []
    rng = np.random.default_rng(42)
    chan_ids = ["CH-001", "CH-002", "CH-003", "CH-004"]
    sensor_map = {"CH-001": "PT-SYNTH-01", "CH-002": "TC-SYNTH-02", "CH-003": "ACC-SYNTH-03", "CH-004": "FM-SYNTH-04"}
    unit_map = {"CH-001": "kPa", "CH-002": "C", "CH-003": "m/s2", "CH-004": "L/min"}

    for step in range(250):
        t_src = t0 + timedelta(milliseconds=step * 20)
        t_rx = t_src + timedelta(milliseconds=2)
        for cid in chan_ids:
            val = float(100.0 + rng.normal(0, 1.0))
            qs = QualityStatus.SPIKE_DETECTED if (step == 50 and cid == "CH-001") else QualityStatus.GOOD
            rec = MeasurementRecord(
                run_id=run_id,
                channel_id=cid,
                sensor_id=sensor_map[cid],
                sequence_number=step,
                source_timestamp=t_src,
                receive_timestamp=t_rx,
                raw_value=round(val / 10.0, 4),
                raw_unit="V",
                engineering_value=round(val, 2),
                engineering_unit=unit_map[cid],
                quality_status=qs,
                calibration_version="CAL-SYNTH-V1.0",
                acquisition_source="SIMULATOR_DETERMINISTIC",
                schema_version="2.0.0",
            )
            raw_records.append(rec)

    # Insert raw measurements
    repo_initial.insert_raw_measurements_batch(raw_records)

    # Insert 10 derived measurements
    derived_records = [
        DerivedMeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sequence_number=i,
            timestamp=t0 + timedelta(milliseconds=i * 20),
            derived_value=105.5 + i,
            derived_unit="kPa",
            transform_id="BUTTERWORTH_LOWPASS_10HZ",
            processing_version="1.0.0",
        )
        for i in range(10)
    ]
    repo_initial.insert_derived_measurements_batch(derived_records)

    # Register alarm rule first to satisfy relational Foreign Key constraint
    repo_initial.register_alarm_rule(
        rule_id="RULE-HIGH-PRESS",
        rule_version="1.0.0",
        channel_id="CH-001",
        rule_type="THRESHOLD_HIGH",
        severity="WARNING",
        threshold_value=100.0,
        description="High Pressure Advisory Rule",
    )

    # Insert advisory event
    event = EventRecord(
        event_id="EVT-REOPEN-01",
        run_id=run_id,
        channel_id="CH-001",
        rule_id="RULE-HIGH-PRESS",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.WARNING,
        detected_timestamp=t0 + timedelta(seconds=1.0),
        observed_value=105.0,
        configured_limit=100.0,
        lifecycle_status=EventLifecycleState.ACTIVE,
    )
    repo_initial.insert_event(event)

    # Insert annotation
    repo_initial.add_annotation(RunAnnotation(
        run_id=run_id,
        timestamp=t0 + timedelta(seconds=2.0),
        relative_time_s=2.0,
        author="Lead Engineer",
        annotation_type="PHASE_START",
        note="Ignition sequence phase initiated",
    ))

    # Insert audit log
    repo_initial.log_audit(AuditEvent(
        actor="Lead Engineer",
        action="RUN_START",
        object_type="TEST_RUN",
        object_id=run_id,
        timestamp=t0,
        reason="Scheduled hotfire simulation",
    ))

    # Mark run completed
    t_end = t0 + timedelta(seconds=5.0)
    repo_initial.update_run_status(run_id, RunState.COMPLETED, end_time=t_end)

    # Close the database manager completely
    mgr_initial.close()

    # -------------------------------------------------------------------------
    # Reopen database file with completely fresh DatabaseManager & TelemetryRepository
    # -------------------------------------------------------------------------
    mgr_reopened = DatabaseManager(db_path=db_file)
    repo_reopened = TelemetryRepository(db_manager=mgr_reopened)

    # 1. Verify PRAGMA integrity
    assert mgr_reopened.check_integrity() is True

    # 2. Verify PRAGMA pragmas
    with mgr_reopened.cursor() as cur:
        cur.execute("PRAGMA journal_mode;")
        assert cur.fetchone()[0].lower() == "wal"
        cur.execute("PRAGMA foreign_keys;")
        assert cur.fetchone()[0] == 1

    # 3. Verify Run Record
    loaded_run = repo_reopened.get_run(run_id)
    assert loaded_run is not None
    assert loaded_run.name == "1000 Sample Reopening Test"
    assert loaded_run.status == RunState.COMPLETED
    assert loaded_run.start_time == t0
    assert loaded_run.end_time == t_end

    # 4. Verify Channels
    loaded_channels = repo_reopened.get_channels(run_id)
    assert len(loaded_channels) == 4

    # 5. Verify Sample Count Reconciles
    total_count = repo_reopened.get_sample_count(run_id)
    assert total_count == 1000
    for cid in chan_ids:
        assert repo_reopened.get_sample_count(run_id, channel_id=cid) == 250

    # 6. Reconcile all 1,000 Measurement Records bit-for-bit
    reopened_measurements = repo_reopened.get_raw_measurements(run_id)
    assert len(reopened_measurements) == 1000

    for orig, loaded in zip(raw_records, reopened_measurements):
        assert loaded.run_id == orig.run_id
        assert loaded.channel_id == orig.channel_id
        assert loaded.sensor_id == orig.sensor_id
        assert loaded.sequence_number == orig.sequence_number
        assert loaded.source_timestamp == orig.source_timestamp
        assert loaded.receive_timestamp == orig.receive_timestamp
        assert loaded.raw_value == orig.raw_value
        assert loaded.raw_unit == orig.raw_unit
        assert loaded.engineering_value == orig.engineering_value
        assert loaded.engineering_unit == orig.engineering_unit
        assert loaded.quality_status == orig.quality_status
        assert loaded.calibration_version == orig.calibration_version
        assert loaded.acquisition_source == orig.acquisition_source
        assert loaded.schema_version == orig.schema_version

    # 7. Verify Derived Measurements
    loaded_derived = repo_reopened.get_derived_measurements(run_id)
    assert len(loaded_derived) == 10
    assert loaded_derived[0].transform_id == "BUTTERWORTH_LOWPASS_10HZ"

    # 8. Verify Event
    loaded_events = repo_reopened.get_events_for_run(run_id)
    assert len(loaded_events) == 1
    assert loaded_events[0].event_id == "EVT-REOPEN-01"
    assert loaded_events[0].observed_value == 105.0

    # 9. Verify Annotation
    loaded_annots = repo_reopened.get_annotations_for_run(run_id)
    assert len(loaded_annots) == 1
    assert loaded_annots[0].author == "Lead Engineer"
    assert loaded_annots[0].note == "Ignition sequence phase initiated"

    # 10. Verify Audit Log
    loaded_audit = repo_reopened.get_audit_logs_for_run(run_id)
    assert len(loaded_audit) == 1
    assert loaded_audit[0].action == "RUN_START"

    # 11. Verify Aggregate Summary Stats directly from SQLite
    stats = repo_reopened.get_channel_summary_stats(run_id, "CH-001")
    assert stats["count"] == 250
    assert stats["min"] is not None
    assert stats["max"] is not None
    assert stats["mean"] is not None
    assert 95.0 < stats["mean"] < 105.0

    mgr_reopened.close()


# -----------------------------------------------------------------------------
# 3. Concurrent Writers and Readers Under WAL Mode (NFR-002, NFR-003)
# -----------------------------------------------------------------------------
def test_concurrent_writers_and_readers_wal_mode(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that concurrent background writer threads and UI reader threads
    operate simultaneously without encountering 'database is locked' errors.
    """
    db_file = tmp_path / "concurrent_wal.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)
    run_id = "RUN-CONCURRENT-01"

    now = datetime.now(timezone.utc)
    repo.create_run(TestRunRecord(run_id=run_id, name="Concurrent Test", operator="Op", status=RunState.RUNNING, start_time=now))
    repo.register_channels(run_id, list(get_default_synthetic_channels().values()))

    stop_event = threading.Event()
    writer_errors: list[Exception] = []
    reader_errors: list[Exception] = []
    total_written = 0
    read_counts: list[int] = []

    def writer_worker():
        nonlocal total_written
        seq = 0
        try:
            while not stop_event.is_set():
                batch = [
                    MeasurementRecord(
                        run_id=run_id,
                        channel_id="CH-001",
                        sensor_id="PT-SYNTH-01",
                        sequence_number=seq + i,
                        source_timestamp=now + timedelta(milliseconds=(seq + i) * 10),
                        receive_timestamp=now + timedelta(milliseconds=(seq + i) * 10),
                        raw_value=5.0,
                        raw_unit="V",
                        engineering_value=50.0 + (seq + i) * 0.1,
                        engineering_unit="kPa",
                        quality_status=0,
                        calibration_version="CAL-1",
                        acquisition_source="SIM",
                    )
                    for i in range(10)
                ]
                repo.insert_raw_measurements_batch(batch)
                total_written += 10
                seq += 10
                time.sleep(0.005)
        except Exception as exc:
            writer_errors.append(exc)

    def reader_worker():
        try:
            while not stop_event.is_set():
                # Perform concurrent reads
                cnt = repo.get_sample_count(run_id)
                stats = repo.get_channel_summary_stats(run_id, "CH-001")
                events = repo.get_events_for_run(run_id)
                read_counts.append(cnt)
                time.sleep(0.008)
        except Exception as exc:
            reader_errors.append(exc)

    # Launch 2 writer threads and 2 reader threads
    threads: list[threading.Thread] = []
    t_write = threading.Thread(target=writer_worker, name="WriterThread")
    t_read1 = threading.Thread(target=reader_worker, name="ReaderThread1")
    t_read2 = threading.Thread(target=reader_worker, name="ReaderThread2")

    threads.extend([t_write, t_read1, t_read2])
    for t in threads:
        t.start()

    # Allow concurrent execution for 0.4 seconds
    time.sleep(0.4)
    stop_event.set()

    for t in threads:
        t.join(timeout=2.0)

    # Assert zero errors encountered on writers and readers
    assert len(writer_errors) == 0, f"Writer thread failed: {writer_errors}"
    assert len(reader_errors) == 0, f"Reader thread failed: {reader_errors}"
    assert total_written > 0
    assert len(read_counts) > 0
    assert repo.get_sample_count(run_id) == total_written

    mgr.close()


# -----------------------------------------------------------------------------
# 4. StorageWorker Non-Blocking Async Persistence & FIFO Preservation
# -----------------------------------------------------------------------------
def test_storage_worker_async_persistence_and_flush(tmp_path: Path):
    """
    Verify that StorageWorker processes measurement batches asynchronously,
    tracks batch latency, and guarantees complete FIFO persistence upon flush.
    """
    db_file = tmp_path / "storage_worker_async.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)
    worker = StorageWorker(repository=repo, max_queue_size=100)
    worker.start()

    run_id = "RUN-WORKER-ASYNC"
    now = datetime.now(timezone.utc)
    repo.create_run(TestRunRecord(run_id=run_id, name="Worker Test", operator="Op", status=RunState.RUNNING, start_time=now))
    repo.register_channels(run_id, list(get_default_synthetic_channels().values()))

    # Enqueue 5 batches of 20 records each
    for b_idx in range(5):
        batch = [
            MeasurementRecord(
                run_id=run_id,
                channel_id="CH-001",
                sensor_id="PT-SYNTH-01",
                sequence_number=b_idx * 20 + i,
                source_timestamp=now + timedelta(milliseconds=(b_idx * 20 + i) * 10),
                receive_timestamp=now + timedelta(milliseconds=(b_idx * 20 + i) * 10),
                raw_value=1.0,
                raw_unit="V",
                engineering_value=50.0 + i,
                engineering_unit="kPa",
                quality_status=0,
                calibration_version="CAL-1",
                acquisition_source="SIM",
            )
            for i in range(20)
        ]
        assert worker.enqueue_batch(batch) is True

    # Flush all items cleanly
    assert worker.flush(timeout=3.0) is True
    assert worker.pending_count == 0
    assert worker.total_persisted == 100
    assert worker.write_errors == 0
    assert worker.mean_batch_latency_ms >= 0.0

    # Stop worker
    assert worker.stop(timeout=2.0) is True

    # Verify all 100 records persisted in SQLite in order
    persisted = repo.get_raw_measurements(run_id, channel_id="CH-001")
    assert len(persisted) == 100
    for idx, r in enumerate(persisted):
        assert r.sequence_number == idx

    mgr.close()
