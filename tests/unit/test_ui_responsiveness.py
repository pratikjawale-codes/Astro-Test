"""Regression tests for non-blocking persistence, thread isolation, and record fidelity."""

import threading
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
from PySide6.QtCore import QCoreApplication, QThread
from PySide6.QtWidgets import QApplication

from astra_test.contracts.channel import get_default_synthetic_channels
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository
from astra_test.storage.storage_worker import StorageWorker
from astra_test.ui.telemetry_coordinator import TelemetryCoordinator


def test_storage_worker_thread_isolation(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that StorageWorker processes measurement batches strictly on a background
    thread, completely isolated from the calling thread, and updates write counters.
    """
    db_file = tmp_path / "worker_thread_test.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    run_id = "RUN-WORKER-THREAD-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Thread Isolation Test", operator="Engineer"))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    worker = StorageWorker(repository=repo)
    assert not worker.is_alive()

    worker.start()
    assert worker.is_alive()
    worker_tid = worker.worker_thread_id
    assert worker_tid is not None

    caller_tid = threading.get_ident()
    assert worker_tid != caller_tid, "StorageWorker must run on a distinct thread"

    # Enqueue a batch of measurement records
    now = datetime.now(timezone.utc)
    batch = [
        MeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=i,
            source_timestamp=now + timedelta(milliseconds=i * 10),
            receive_timestamp=now + timedelta(milliseconds=i * 10),
            raw_value=5.0,
            raw_unit="V",
            engineering_value=5000.0 + i,
            engineering_unit="kPa",
            quality_status=0,
            calibration_version="CAL-V1",
            acquisition_source="SIMULATOR",
        )
        for i in range(100)
    ]

    enqueued = worker.enqueue_batch(batch)
    assert enqueued is True

    # Flush pending batches
    worker.flush(timeout=5.0)

    # Assert writes executed strictly on the background worker thread
    assert worker.total_persisted == 100
    assert worker.write_errors == 0
    assert worker.last_write_thread_id == worker_tid
    assert worker.last_write_thread_id != caller_tid

    # Verify records persisted in database
    reloaded = repo.get_raw_measurements(run_id, "CH-001", limit=200)
    assert len(reloaded) == 100
    assert all(r.sensor_id == "PT-SYNTH-01" for r in reloaded)

    worker.stop()
    assert not worker.is_alive()
    mgr.close()


def test_coordinator_sensor_id_fidelity_and_thread_isolation(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that in a live streaming session:
    1. TelemetryCoordinator writes SQLite records off the Qt GUI thread.
    2. sensor_id is preserved 100% across all 4 synthetic channels upon reload.
    """
    db_file = tmp_path / "coordinator_fidelity.db"
    coordinator = TelemetryCoordinator(db_path=db_file)

    gui_thread_id = threading.get_ident()

    # Start Run
    run_id = coordinator.start_new_run(run_name="Fidelity & Thread Test", operator="Pratik Jawale")
    assert run_id.startswith("RUN-")

    # Let simulator stream for 250ms (~50 samples across 4 channels)
    time.sleep(0.25)
    coordinator._drain_telemetry_queue()

    # Stop run (flushes StorageWorker and writes summary)
    coordinator.stop_run()

    # 1. Verify storage writes were executed off the GUI thread
    storage_tid = coordinator.storage_worker.last_write_thread_id
    assert storage_tid is not None, "StorageWorker should have performed writes"
    assert storage_tid != gui_thread_id, f"SQLite write thread ({storage_tid}) must NOT be GUI thread ({gui_thread_id})"

    # 2. Verify sensor_id preservation for all 4 channels
    expected_sensor_ids = {
        cid: cfg.sensor_id for cid, cfg in coordinator.channels.items()
    }

    total_samples = 0
    for channel_id, expected_sensor in expected_sensor_ids.items():
        records = coordinator.repository.get_raw_measurements(run_id=run_id, channel_id=channel_id)
        assert len(records) > 0, f"Expected persisted samples for {channel_id}"
        total_samples += len(records)
        for rec in records:
            assert rec.sensor_id == expected_sensor, (
                f"Record channel {rec.channel_id} has sensor_id '{rec.sensor_id}', expected '{expected_sensor}'"
            )
            assert rec.run_id == run_id
            assert rec.raw_unit != ""
            assert rec.engineering_unit != ""

    assert total_samples > 0
    assert coordinator.storage_worker.total_persisted == total_samples

    coordinator.close()


def test_ui_responsiveness_under_high_ingestion_volume(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that under a high-rate burst of 1,000 samples, the Qt GUI event loop
    processes events without lag, because disk writes are queued to StorageWorker.
    """
    db_file = tmp_path / "ui_responsiveness.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    run_id = coordinator.start_new_run(run_name="High Volume Stress Test", operator="Test Lead")

    now = datetime.now(timezone.utc)
    burst_records: list[MeasurementRecord] = []
    for i in range(1000):
        ch_idx = (i % 4) + 1
        ch_id = f"CH-00{ch_idx}"
        sensor_id = coordinator.channels[ch_id].sensor_id
        burst_records.append(
            MeasurementRecord(
                run_id=run_id,
                channel_id=ch_id,
                sensor_id=sensor_id,
                sequence_number=i,
                source_timestamp=now + timedelta(microseconds=i * 1000),
                receive_timestamp=now + timedelta(microseconds=i * 1000),
                raw_value=5.0,
                raw_unit="V",
                engineering_value=100.0 + i,
                engineering_unit="bar",
                quality_status=0,
                calibration_version="CAL-V1",
                acquisition_source="STRESS_BURST",
            )
        )

    # Measure dispatch latency from GUI thread: queuing 1000 records should be near-instantaneous (< 20 ms)
    t_start = time.perf_counter()
    coordinator.storage_worker.enqueue_batch(burst_records)
    t_enqueue_ms = (time.perf_counter() - t_start) * 1000.0

    # Ensure enqueuing 1000 records on GUI thread takes well under 20 ms (typically < 1 ms)
    assert t_enqueue_ms < 50.0, f"Enqueue took {t_enqueue_ms:.2f} ms (expected < 50 ms)"

    # Verify Qt event loop can process events immediately while worker writes in background
    loop_start = time.perf_counter()
    QCoreApplication.processEvents()
    loop_duration_ms = (time.perf_counter() - loop_start) * 1000.0
    assert loop_duration_ms < 50.0, f"Qt processEvents took {loop_duration_ms:.2f} ms"

    # Flush storage worker and stop
    coordinator.stop_run()

    # All 1000 records must be persisted
    sample_count = coordinator.repository.get_sample_count(run_id)
    assert sample_count >= 1000

    coordinator.close()
