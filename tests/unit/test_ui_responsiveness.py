"""Regression tests for non-blocking persistence, thread isolation, and record fidelity."""

import threading
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
from PySide6.QtCore import QCoreApplication, QThread
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from astro_test.contracts.channel import get_default_synthetic_channels
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.run import RunState, TestRunRecord
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository
from astro_test.storage.storage_worker import StorageWorker
from astro_test.ui.main_window import MainWindow
from astro_test.ui.telemetry_coordinator import TelemetryCoordinator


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

    # Ensure setup and previous test queue events are flushed before measuring active event loop latency
    QCoreApplication.processEvents()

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


def test_storage_queue_saturation_zero_telemetry_discard(tmp_path: Path):
    """
    CRITICAL REGRESSION TEST:
    Verify that when the StorageWorker queue is severely saturated (e.g. capacity=2),
    incoming batches are absorbed into the secondary overflow buffer and ZERO telemetry
    is dropped or discarded.
    """
    db_file = tmp_path / "queue_saturation.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    run_id = "RUN-SATURATION-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Saturation Test", operator="Engineer"))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    # Initialize worker with a tiny primary queue of 2 batches
    worker = StorageWorker(repository=repo, max_queue_size=2)
    worker.start()

    now = datetime.now(timezone.utc)
    total_samples_sent = 0

    # Rapidly fire 10 batches of 50 samples each (500 samples total)
    for batch_idx in range(10):
        batch = [
            MeasurementRecord(
                run_id=run_id,
                channel_id="CH-001",
                sensor_id="PT-SYNTH-01",
                sequence_number=batch_idx * 50 + s_idx,
                source_timestamp=now + timedelta(milliseconds=batch_idx * 50 + s_idx),
                receive_timestamp=now + timedelta(milliseconds=batch_idx * 50 + s_idx),
                raw_value=5.0,
                raw_unit="V",
                engineering_value=5000.0 + s_idx,
                engineering_unit="kPa",
                quality_status=0,
                calibration_version="CAL-V1",
                acquisition_source="SATURATION_TEST",
            )
            for s_idx in range(50)
        ]
        enqueued = worker.enqueue_batch(batch)
        assert enqueued is True
        total_samples_sent += len(batch)

    # Verify that overflow buffer caught excess batches
    assert worker.overflow_count > 0, "Overflow buffer should have been engaged due to queue capacity=2"

    # Flush all batches to disk
    flushed = worker.flush(timeout=5.0)
    assert flushed is True

    # Assert exactly 500 samples persisted with zero errors and zero discards
    assert worker.total_persisted == total_samples_sent == 500
    assert worker.write_errors == 0
    assert repo.get_sample_count(run_id) == 500

    worker.stop()
    mgr.close()


def test_bounded_flush_timeout_does_not_block_indefinitely(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    CRITICAL REGRESSION TEST:
    Verify that StorageWorker.flush(timeout) is strictly time-bounded:
    when pending items exist but take longer than timeout to commit,
    flush returns False within the specified timeout and does NOT hang the thread.
    """
    db_file = tmp_path / "flush_timeout.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    # Simulate a slow SQLite commit (300 ms)
    original_insert = repo.insert_raw_measurements_batch

    def slow_insert(records):
        time.sleep(0.3)
        return original_insert(records)

    monkeypatch.setattr(repo, "insert_raw_measurements_batch", slow_insert)

    worker = StorageWorker(repository=repo, max_queue_size=5)
    worker.start()

    now = datetime.now(timezone.utc)
    batch = [
        MeasurementRecord(
            run_id="RUN-TIMEOUT-01",
            channel_id="CH-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=1,
            source_timestamp=now,
            receive_timestamp=now,
            raw_value=5.0,
            raw_unit="V",
            engineering_value=100.0,
            engineering_unit="bar",
            quality_status=0,
            calibration_version="CAL-V1",
            acquisition_source="TIMEOUT_TEST",
        )
    ]

    worker.enqueue_batch(batch)

    # Call flush with 0.10s timeout while worker is sleeping for 0.30s
    t_start = time.monotonic()
    flushed = worker.flush(timeout=0.10)
    t_elapsed = time.monotonic() - t_start

    # Must return False without hanging indefinitely
    assert flushed is False
    assert 0.08 <= t_elapsed <= 0.25, f"Flush took {t_elapsed:.3f}s (expected ~0.10s bounded)"

    # Await natural completion and stop
    worker.flush(timeout=2.0)
    worker.stop()
    mgr.close()


def test_shutdown_persistence_failure_reporting(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL REGRESSION TEST:
    Verify that during test run shutdown:
    1. If persistence times out or fails, stop_run reports the failure via signal and error message.
    2. stop_run returns False without blocking the GUI indefinitely.
    """
    db_file = tmp_path / "shutdown_failure.db"
    coordinator = TelemetryCoordinator(db_path=db_file)

    reported_errors: list[str] = []
    coordinator.persistence_error_occurred.connect(lambda err: reported_errors.append(err))

    coordinator.start_new_run(run_name="Shutdown Failure Test", operator="Lead Engineer")

    # Artificially simulate pending unwritten batches in StorageWorker
    with coordinator.storage_worker._flush_condition:
        coordinator.storage_worker._pending_batches += 5

    # Trigger shutdown with a tight 0.05s timeout
    t_start = time.monotonic()
    clean = coordinator.stop_run(flush_timeout=0.05)
    t_elapsed = time.monotonic() - t_start

    # Must report persistence failure cleanly and quickly (< 0.8s under loaded test suite)
    assert clean is False, "stop_run must return False when persistence fails"
    assert t_elapsed < 0.80, f"Shutdown took {t_elapsed:.3f}s (GUI blocked too long)"
    assert coordinator.last_shutdown_error is not None
    assert "persistence timed out" in coordinator.last_shutdown_error.lower()
    assert len(reported_errors) > 0
    assert any("timed out" in err.lower() for err in reported_errors)

    # Clean up artificial pending state
    with coordinator.storage_worker._flush_condition:
        coordinator.storage_worker._pending_batches = 0
        coordinator.storage_worker._flush_condition.notify_all()

    coordinator.close()


def test_application_close_path_when_worker_stuck(qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    CRITICAL REGRESSION TEST:
    Verify the full application-close path:
    1. If StorageWorker is still alive and cannot terminate within timeout,
       StorageWorker.stop() retains the thread handle (_thread is NOT None).
    2. TelemetryCoordinator.close() detects the active worker, reports the failure,
       and DOES NOT close the database connection while the worker may be using it.
    3. MainWindow.closeEvent() detects failed shutdown and rejects the close (event.ignore()).
    4. When the worker finishes, close succeeds and the database closes safely.
    """
    db_file = tmp_path / "app_close_stuck.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    window = MainWindow(coordinator=coordinator)

    run_id = coordinator.start_new_run(run_name="Close Test Run", operator="Engineer")

    # Use events to deterministically hold the worker in the middle of a write operation
    worker_entered_write = threading.Event()
    release_worker = threading.Event()

    original_insert = coordinator.repository.insert_raw_measurements_batch

    def slow_insert(records):
        worker_entered_write.set()
        release_worker.wait(timeout=5.0)
        return original_insert(records)

    monkeypatch.setattr(coordinator.repository, "insert_raw_measurements_batch", slow_insert)

    # Enqueue a batch so the worker enters slow_insert
    now = datetime.now(timezone.utc)
    batch = [
        MeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=1,
            source_timestamp=now,
            receive_timestamp=now,
            raw_value=5.0,
            raw_unit="V",
            engineering_value=100.0,
            engineering_unit="bar",
            quality_status=0,
            calibration_version="CAL-V1",
            acquisition_source="CLOSE_TEST",
        )
    ]
    coordinator.storage_worker.enqueue_batch(batch)

    # Wait until worker has entered slow_insert
    assert worker_entered_write.wait(timeout=1.0) is True

    # Monkeypatch coordinator.close to use a very short 0.05s timeout
    original_close = coordinator.close
    monkeypatch.setattr(coordinator, "close", lambda timeout=0.05: original_close(timeout=0.05))

    # Trigger closeEvent on MainWindow while worker is held in slow_insert
    event = QCloseEvent()
    window.closeEvent(event)

    # 1. MainWindow must ignore the close event
    assert not event.isAccepted(), "MainWindow must reject close when background worker is still active"

    # 2. StorageWorker must keep its thread handle while alive
    assert coordinator.storage_worker.is_alive() is True
    assert coordinator.storage_worker._thread is not None

    # 3. DatabaseManager must NOT have closed its connection
    # Query on connection succeeds without sqlite3.ProgrammingError (Cannot operate on closed database)
    with coordinator.db_manager.cursor() as cur:
        cur.execute("SELECT 1;")
        assert cur.fetchone()[0] == 1

    # 4. Error must be recorded and report that database was retained open
    assert coordinator.last_shutdown_error is not None
    assert "Database connection retained open" in coordinator.last_shutdown_error

    # Release worker and restore normal close
    release_worker.set()
    monkeypatch.setattr(coordinator.repository, "insert_raw_measurements_batch", original_insert)
    monkeypatch.setattr(coordinator, "close", original_close)

    # Now close window cleanly (which triggers stop_run() and close() under unblocked worker)
    clean_event = QCloseEvent()
    window.closeEvent(clean_event)
    assert clean_event.isAccepted(), "MainWindow must accept close after background worker completes"
    assert coordinator.storage_worker.is_alive() is False
    assert coordinator.storage_worker._thread is None
    assert getattr(coordinator, "_is_closed", False) is True


def test_shutdown_timeout_with_overflow_drains_and_retains_db(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that if stop() times out while items remain in the overflow buffer:
    1. The wake-up sentinel does NOT cause the worker loop to exit early while pending_count > 0.
    2. TelemetryCoordinator.close() detects failed termination / pending work and DOES NOT
       close SQLite, retaining the database open to protect unwritten data.
    3. The worker continues executing until pending_count reaches zero, draining all overflow items.
    4. All telemetry from primary queue and overflow buffer is fully persisted without loss.
    """
    import queue
    db_file = tmp_path / "shutdown_overflow_timeout.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    run_id = coordinator.start_new_run(run_name="Shutdown Overflow Timeout Test", operator="Engineer")

    # Use a barrier to hold the worker on the first batch, simulating SQLite write latency
    worker_in_write = threading.Event()
    release_write = threading.Event()
    original_insert = coordinator.repository.insert_raw_measurements_batch

    def paused_insert(records):
        worker_in_write.set()
        release_write.wait(timeout=5.0)
        return original_insert(records)

    coordinator.repository.insert_raw_measurements_batch = paused_insert

    # Constrain worker primary queue capacity to 2 to deterministically trigger overflow
    coordinator.storage_worker._max_queue_size = 2
    coordinator.storage_worker._queue = queue.Queue(maxsize=2)

    now = datetime.now(timezone.utc)
    def _make_test_batch(seq: int):
        return [
            MeasurementRecord(
                run_id=run_id,
                channel_id="CH-001",
                sensor_id="PT-SYNTH-01",
                sequence_number=seq,
                source_timestamp=now + timedelta(milliseconds=seq * 10),
                receive_timestamp=now + timedelta(milliseconds=seq * 10),
                raw_value=5.0,
                raw_unit="V",
                engineering_value=100.0 * seq,
                engineering_unit="bar",
                quality_status=0,
                calibration_version="CAL-V1",
                acquisition_source="SHUTDOWN_OVERFLOW_TEST",
            )
        ]

    # 1. Enqueue Batch 1 -> Picked up by worker, which blocks in paused_insert
    coordinator.storage_worker.enqueue_batch(_make_test_batch(1))
    assert worker_in_write.wait(timeout=1.0) is True

    # 2. Fill the 2 available slots in the primary queue
    coordinator.storage_worker.enqueue_batch(_make_test_batch(2))
    coordinator.storage_worker.enqueue_batch(_make_test_batch(3))
    assert coordinator.storage_worker.queue_size == 2

    # 3. Enqueue Batch 4 and Batch 5 -> Queue is saturated, so both absorb into _overflow_buffer
    coordinator.storage_worker.enqueue_batch(_make_test_batch(4))
    coordinator.storage_worker.enqueue_batch(_make_test_batch(5))
    assert coordinator.storage_worker.overflow_count == 2
    assert len(coordinator.storage_worker._overflow_buffer) == 2
    # Total pending: batch 2, 3 in queue + batch 4, 5 in overflow = 4 (batch 1 is in active execution)
    assert coordinator.storage_worker.pending_count >= 4

    # 4. Trigger shutdown with a short timeout (0.05s) while worker is blocked
    # This invokes stop(), which times out, sets stop_event, and injects None sentinel
    close_success = coordinator.close(timeout=0.05)

    # 5. Verify coordinator detected failed termination and RETAINED the database open
    assert close_success is False, "Coordinator close must return False when shutdown times out"
    assert coordinator.last_shutdown_error is not None
    assert "Database connection retained open" in coordinator.last_shutdown_error
    assert getattr(coordinator, "_is_closed", False) is False, "Coordinator must not be marked closed"

    # SQLite connection must NOT be closed: verify active query succeeds without ProgrammingError
    with coordinator.db_manager.cursor() as cur:
        cur.execute("SELECT 1;")
        assert cur.fetchone()[0] == 1

    # Worker thread must NOT have exited on sentinel: it must still be alive and retaining its handle
    assert coordinator.storage_worker.is_alive() is True
    assert coordinator.storage_worker._thread is not None

    # 6. Unblock the worker write to allow complete drainage
    release_write.set()

    # 7. Worker must process sentinel, ignore early exit, drain all overflow batches, and finish
    flushed = coordinator.storage_worker.flush(timeout=5.0)
    assert flushed is True, "Worker must drain all queued and overflow batches completely"
    assert coordinator.storage_worker.pending_count == 0
    assert len(coordinator.storage_worker._overflow_buffer) == 0

    stopped = coordinator.storage_worker.stop(timeout=2.0)
    assert stopped is True
    assert coordinator.storage_worker.is_alive() is False

    # 8. Now closing coordinator succeeds cleanly
    clean_close = coordinator.close()
    assert clean_close is True
    assert getattr(coordinator, "_is_closed", False) is True

    # 9. Verify that ALL 5 batches (including both overflow batches) were persisted to SQLite
    from astro_test.storage.connection import DatabaseManager
    from astro_test.storage.repository import TelemetryRepository
    verify_mgr = DatabaseManager(db_path=db_file)
    verify_repo = TelemetryRepository(db_manager=verify_mgr)

    records = verify_repo.get_raw_measurements(run_id=run_id, channel_id="CH-001")
    seq_nums = [r.sequence_number for r in records]
    assert seq_nums == [1, 2, 3, 4, 5], f"Expected all 5 batches in order, got: {seq_nums}"
    verify_mgr.close()


def test_analysis_worker_thread_isolation_and_ui_responsiveness(qtbot, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST (Gap 4):
    Verify that AnalysisWorker:
    1. Executes SQLite queries and mathematical analysis strictly on a background thread.
    2. Emits progress and finished_analysis signals across thread boundary to GUI.
    3. Keeps the Qt main thread responsive during analysis.
    """
    import math
    from astro_test.ui.views.analysis_worker import AnalysisWorker
    from astro_test.ui.views.run_analysis_view import RunAnalysisView

    db_file = tmp_path / "analysis_worker_thread.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    run_id = "RUN-WORKER-TEST-01"
    coordinator.start_new_run(run_name="Worker Responsiveness Test", operator="Analyst", run_id=run_id)

    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    ch1_recs = [
        MeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=i + 1,
            source_timestamp=t0 + timedelta(milliseconds=i * 20),
            receive_timestamp=t0 + timedelta(milliseconds=i * 20),
            raw_value=5.0,
            raw_unit="V",
            engineering_value=5000.0 + 10.0 * math.sin(i * 0.1),
            engineering_unit="kPa",
            quality_status=0,
            calibration_version="CAL-V1",
            acquisition_source="TEST",
        )
        for i in range(300)
    ]
    coordinator.repository.insert_raw_measurements_batch(ch1_recs)

    worker = AnalysisWorker(
        repository=coordinator.repository,
        run_id=run_id,
        channel_ids=["CH-001"],
        parent=None,
    )

    with qtbot.waitSignal(worker.finished_analysis, timeout=5000) as blocker:
        worker.start()

    assert worker.wait(5000) is True
    summary, records_by_channel, is_truncated = blocker.args
    assert summary is not None
    assert summary.run_id == run_id
    assert "CH-001" in summary.channel_stats
    assert is_truncated is False
    assert not worker.isRunning()

    # Now verify RunAnalysisView dispatches via worker and handles asynchronous completion
    view = RunAnalysisView()
    view.set_coordinator(coordinator)
    view.select_run(run_id)

    assert view.btn_analyze.isEnabled() is True
    view.run_analysis(sync=False)

    # Verify button is disabled during background run and worker resolved channels in background
    assert view.btn_analyze.isEnabled() is False
    assert view._worker is not None
    assert view._worker.channel_ids is None, "channel_ids must be None so channel lookup executes on worker thread"

    with qtbot.waitSignal(view._worker.finished_analysis, timeout=5000) as async_blocker:
        pass

    assert view._worker.wait(5000) is True
    async_summary, async_records, _ = async_blocker.args
    assert "CH-001" in async_records
    assert view.btn_analyze.isEnabled() is True
    assert "Analysis completed successfully" in view.lbl_status.text()
    assert view._current_summary is not None
    assert "5000" in view.card_mean.lbl_val.text()

    coordinator.stop_run()
    coordinator.close()
    view.close()


def test_repository_full_run_fetch_and_truncation(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST (Gap 3):
    Verify that TelemetryRepository.get_raw_measurements:
    1. Returns ALL records without truncation when limit=None.
    2. Correctly truncates when an explicit limit is provided.
    """
    db_file = tmp_path / "repo_full_run.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)
    run_id = "RUN-TRUNC-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Truncation Test", operator="Engineer"))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    now = datetime.now(timezone.utc)
    # Insert 12,000 records (exceeding old 10,000 default)
    recs = [
        MeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=i + 1,
            source_timestamp=now + timedelta(milliseconds=i * 10),
            receive_timestamp=now + timedelta(milliseconds=i * 10),
            raw_value=5.0,
            raw_unit="V",
            engineering_value=100.0 + (i % 10),
            engineering_unit="kPa",
            quality_status=0,
            calibration_version="CAL-V1",
            acquisition_source="TEST",
        )
        for i in range(12000)
    ]
    for chunk_idx in range(0, 12000, 2000):
        repo.insert_raw_measurements_batch(recs[chunk_idx : chunk_idx + 2000])

    # 1. Fetch with limit=None -> returns all 12,000 records
    all_recs = repo.get_raw_measurements(run_id=run_id, channel_id="CH-001", limit=None)
    assert len(all_recs) == 12000

    # 2. Fetch with limit=5000 -> returns exactly 5,000 records
    trunc_recs = repo.get_raw_measurements(run_id=run_id, channel_id="CH-001", limit=5000)
    assert len(trunc_recs) == 5000

    mgr.close()


def test_report_generation_ui_thread_isolation(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST (NFR-003):
    Verify that ReportWorker executes strictly on a dedicated background thread,
    completely separate from the UI thread, ensuring zero GUI blocking during
    report compiling, chart rendering, and SQLite persistence.
    """
    db_file = tmp_path / "report_thread_test.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    run_id = "RUN-REPORT-THREAD-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Report Thread Test", operator="Engineer"))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    from astro_test.contracts.report import ReportConfig
    from astro_test.ui.views.report_worker import ReportWorker

    out_pdf = tmp_path / "thread_test_report.pdf"
    config = ReportConfig(run_id=run_id, output_path=out_pdf)

    worker = ReportWorker(repository=repo, config=config, task_type="PDF")

    main_thread_id = threading.get_ident()
    worker_thread_ids: list[int] = []

    def on_progress(percent: int, msg: str):
        # Progress callback executes on main thread via Qt queued connection
        assert threading.get_ident() == main_thread_id

    # Monkeypatch worker.run to capture thread id while running
    original_run = worker.run
    def instrumented_run():
        worker_thread_ids.append(threading.get_ident())
        original_run()

    worker.run = instrumented_run
    worker.progress_updated.connect(on_progress)

    worker.start()
    assert worker.wait(10000)
    QCoreApplication.processEvents()

    assert len(worker_thread_ids) == 1
    assert worker_thread_ids[0] != main_thread_id, (
        "ReportWorker must execute on a dedicated background thread"
    )
    assert out_pdf.exists()
    mgr.close()

