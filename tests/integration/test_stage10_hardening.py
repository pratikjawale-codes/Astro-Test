"""Stage 10 Hardening, Failure Injection, and System Resilience Tests.

Verifies:
1. SQLite crash resilience, WAL recovery, and PRAGMA integrity checks.
2. Append-only trigger enforcement on raw telemetry tables (NFR-005, REQ-DB-001).
3. Storage worker queue saturation and overflow backpressure absorption.
4. High-throughput ingestion SLA benchmark (OD-007, NFR-002).
5. Concurrent multi-reader and background writer thread isolation.
6. Ingestion validation resilience against non-finite values (NaN, Inf).
7. Full end-to-end mission lifecycle execution (Demo Scenario).
"""

import collections
import concurrent.futures
import math
import queue
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from astra_test.analytics.signal_analyzer import SignalAnalyzer
from astra_test.contracts.alarm_rule import AlarmRule, AlarmRuleType
from astra_test.contracts.annotation import RunAnnotation
from astra_test.contracts.audit import AuditEvent
from astra_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astra_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.ml import MLModelConfig, MLModelType
from astra_test.contracts.quality_status import QualityStatus
from astra_test.contracts.report import ReportConfig
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.reporting.csv_exporter import CSVBundleExporter
from astra_test.reporting.pdf_generator import PDFReportGenerator
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository
from astra_test.storage.storage_worker import StorageWorker
from astra_test.ui.views.ml_worker import MLEvaluationWorker
from astra_test.validation.validation_engine import ValidationEngine
from astra_test.validation.validation_policy import ValidationPolicy


# ============================================================================
# Helpers
# ============================================================================

def _generate_test_batch(
    run_id: str,
    channel_id: str,
    start_seq: int,
    count: int,
    start_time: datetime,
    dt_ms: float = 10.0,
    base_val: float = 5000.0,
) -> list[MeasurementRecord]:
    """Generates synthetic measurement records for hardening benchmarks."""
    return [
        MeasurementRecord(
            run_id=run_id,
            channel_id=channel_id,
            sensor_id="PT-SYNTH-01",
            sequence_number=start_seq + i,
            source_timestamp=start_time + timedelta(milliseconds=i * dt_ms),
            receive_timestamp=start_time + timedelta(milliseconds=i * dt_ms + 1.0),
            raw_value=(base_val + i * 0.1) / 1000.0,
            raw_unit="V",
            engineering_value=base_val + i * 0.1,
            engineering_unit="kPa",
            quality_status=QualityStatus.GOOD.value,
            calibration_version="1.0.0",
            acquisition_source="SIMULATOR",
            schema_version="1.5.0",
        )
        for i in range(count)
    ]


# ============================================================================
# 1. SQLite Crash Resilience & WAL Recovery
# ============================================================================

def test_sqlite_crash_resilience_and_wal_integrity(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST (Stage 10):
    Verify that an abrupt process crash during active WAL activity does not corrupt the
    database, and reopening the database executes clean WAL recovery, preserves 100% of
    acknowledged commits, rolls back uncommitted in-flight writes, and passes PRAGMA integrity_check.
    """
    import os
    import subprocess
    import sys

    db_file = tmp_path / "subprocess_crash_test.db"
    signal_file = tmp_path / "crash_ready.txt"

    # Root and src directories for child process environment
    root_dir = Path(__file__).resolve().parent.parent.parent
    src_dir = root_dir / "src"

    # Worker script executed in a separate OS process
    worker_code = f"""
import sys
import time
from pathlib import Path
from datetime import datetime, timezone, timedelta

src_path = r"{src_dir}"
if src_path not in sys.path:
    sys.path.insert(0, src_path)

from astra_test.contracts.run import TestRunRecord, RunState
from astra_test.contracts.channel import get_default_synthetic_channels
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.quality_status import QualityStatus
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository

db = DatabaseManager(db_path=r"{db_file}")
repo = TelemetryRepository(db_manager=db)

run_id = "RUN-CRASH-001"
repo.create_run(TestRunRecord(run_id=run_id, name="Crash Recovery Test", operator="Lead Engineer", is_synthetic=True))
channels = list(get_default_synthetic_channels().values())
repo.register_channels(run_id, channels)

# Write 5 acknowledged committed batches (500 records total)
t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
for b in range(5):
    batch = [
        MeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=b * 100 + i,
            source_timestamp=t0 + timedelta(milliseconds=(b * 100 + i) * 10),
            receive_timestamp=t0 + timedelta(milliseconds=(b * 100 + i) * 10 + 1),
            raw_value=5.0,
            raw_unit="V",
            engineering_value=5000.0 + (b * 100 + i) * 0.1,
            engineering_unit="kPa",
            quality_status=QualityStatus.GOOD.value,
            calibration_version="1.0.0",
            acquisition_source="SIMULATOR",
        )
        for i in range(100)
    ]
    repo.insert_raw_measurements_batch(batch)

# Enter an active uncommitted write transaction in WAL mode
with db.transaction() as cur:
    for uncommitted_seq in range(500, 550):
        cur.execute(
            '''
            INSERT INTO measurements_raw (
                run_id, channel_id, sensor_id, sequence_number,
                source_timestamp, receive_timestamp, raw_value, raw_unit,
                engineering_value, engineering_unit, quality_status,
                calibration_version, acquisition_source, schema_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                run_id, "CH-001", "PT-SYNTH-01", uncommitted_seq,
                t0.isoformat(), t0.isoformat(), 5.0, "V",
                9999.0, "kPa", 0, "1.0.0", "SIMULATOR", "1.5.0"
            )
        )
    # Signal parent ONLY AFTER rows have been inserted inside the uncommitted transaction:
    Path(r"{signal_file}").write_text("IN_FLIGHT_UNCOMMITTED_ACTIVE", encoding="utf-8")
    # Hold transaction open indefinitely until parent process abruptly terminates child
    while True:
        time.sleep(0.01)
"""
    script_path = tmp_path / "crash_worker_process.py"
    script_path.write_text(worker_code, encoding="utf-8")

    env = dict(os.environ, PYTHONPATH=str(src_dir))
    proc = subprocess.Popen([sys.executable, str(script_path)], env=env)

    # Wait for the child process to confirm it has inserted rows inside the uncommitted transaction
    ready = False
    for _ in range(60):
        if signal_file.exists() and signal_file.read_text(encoding="utf-8").strip() == "IN_FLIGHT_UNCOMMITTED_ACTIVE":
            ready = True
            break
        time.sleep(0.1)

    assert ready, "Subprocess failed to insert uncommitted records or signal active transaction"

    # Abruptly kill child process with SIGKILL / TerminateProcess (simulating hard crash during active WAL work)
    proc.kill()
    proc.wait()
    assert proc.returncode != 0, f"Process should have terminated abnormally, returned {proc.returncode}"

    # Reopen database with fresh DatabaseManager
    mgr_recovered = DatabaseManager(db_path=db_file)
    repo_recovered = TelemetryRepository(db_manager=mgr_recovered)

    # 1. PRAGMA integrity_check must return "ok"
    assert mgr_recovered.check_integrity() is True

    # 2. Exactly the 500 acknowledged committed records must be intact
    sample_count = repo_recovered.get_sample_count("RUN-CRASH-001")
    assert sample_count == 500, f"Expected 500 acknowledged records, but found {sample_count}"

    # 3. Uncommitted in-flight inserts must have been rolled back by WAL recovery
    fetched = repo_recovered.get_raw_measurements("RUN-CRASH-001", "CH-001")
    assert len(fetched) == 500
    assert fetched[0].sequence_number == 0
    assert fetched[-1].sequence_number == 499

    # 4. Database accepts subsequent transactions cleanly post-recovery
    post_crash_batch = _generate_test_batch("RUN-CRASH-001", "CH-001", 500, 20, datetime.now(timezone.utc))
    repo_recovered.insert_raw_measurements_batch(post_crash_batch)
    assert repo_recovered.get_sample_count("RUN-CRASH-001") == 520

    mgr_recovered.close()


# ============================================================================
# 2. Append-Only Trigger Security (NFR-005, REQ-DB-001)
# ============================================================================

def test_append_only_trigger_security(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST (Stage 10 / REQ-DB-001):
    Verify that SQLite triggers strictly enforce append-only immutability on measurements_raw.
    Any attempt to execute DELETE or UPDATE on raw telemetry must be blocked.
    """
    db_file = tmp_path / "append_only_test.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    run_id = "RUN-IMMUTABLE-01"
    repo.create_run(TestRunRecord(run_id=run_id, name="Immutable Test", operator="Security Officer"))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    t0 = datetime.now(timezone.utc)
    batch = _generate_test_batch(run_id, "CH-001", 0, 50, t0)
    repo.insert_raw_measurements_batch(batch)

    # Verify DELETE attempt is rejected by trigger
    with pytest.raises(sqlite3.DatabaseError) as exc_del:
        with mgr.transaction() as cur:
            cur.execute("DELETE FROM measurements_raw WHERE run_id = ?", (run_id,))
    assert "immutability" in str(exc_del.value).lower()

    # Verify UPDATE attempt is rejected by trigger
    with pytest.raises(sqlite3.DatabaseError) as exc_upd:
        with mgr.transaction() as cur:
            cur.execute(
                "UPDATE measurements_raw SET engineering_value = 9999.0 WHERE run_id = ? AND sequence_number = 0",
                (run_id,),
            )
    assert "immutability" in str(exc_upd.value).lower()

    # Confirm original data remains untampered
    records = repo.get_raw_measurements(run_id, "CH-001")
    assert len(records) == 50
    assert records[0].engineering_value == 5000.0

    mgr.close()


# ============================================================================
# 3. Storage Worker Saturation & Overflow Buffer Resilience
# ============================================================================

def test_storage_worker_overflow_saturation_burst(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST (Stage 10):
    Verify that when incoming telemetry exceeds the worker's primary queue size,
    the secondary overflow buffer captures all batches without dropping a single sample.
    """
    db_file = tmp_path / "overflow_test.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    run_id = "RUN-BURST-001"
    repo.create_run(TestRunRecord(run_id=run_id, name="Burst Ingestion Test", operator="Load Tester"))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    # Initialize worker with an intentionally small primary queue (size=5)
    worker = StorageWorker(repository=repo, max_queue_size=5)
    worker.start()

    t0 = datetime.now(timezone.utc)
    total_batches = 30
    batch_size = 100

    # Rapidly enqueue 30 batches (3,000 samples)
    for b_idx in range(total_batches):
        batch = _generate_test_batch(run_id, "CH-001", b_idx * batch_size, batch_size, t0)
        enqueued = worker.enqueue_batch(batch)
        assert enqueued is True

    # Confirm secondary overflow buffer absorbed overflow batches
    assert worker.overflow_count > 0, "Overflow buffer should have been engaged under saturation"

    # Flush all batches to disk
    worker.flush(timeout=10.0)
    worker.stop()

    # Verify 100% of samples were written to SQLite with 0 write errors
    assert worker.total_persisted == total_batches * batch_size
    assert worker.write_errors == 0
    assert repo.get_sample_count(run_id) == total_batches * batch_size

    mgr.close()


# ============================================================================
# 4. High-Throughput Ingestion SLA Benchmark (OD-007, NFR-002)
# ============================================================================

def test_high_throughput_storage_sla_benchmark(tmp_path: Path):
    """
    CRITICAL BENCHMARK (OD-007 / NFR-002):
    Verify that SQLite batch persistence achieves sustained throughput exceeding
    1,000 samples/sec (2.5x the 400 samples/sec requirement) with measured
    per-batch transaction write latency < 25.0 ms (both mean and P95).
    """
    import tracemalloc

    db_file = tmp_path / "benchmark_test.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    run_id = "RUN-BENCHMARK-001"
    repo.create_run(TestRunRecord(run_id=run_id, name="Throughput Benchmark", operator="Performance Tester", is_synthetic=True))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    worker = StorageWorker(repository=repo, max_queue_size=1000)
    worker.start()

    total_samples = 4000
    batch_size = 100
    num_batches = total_samples // batch_size
    t0 = datetime.now(timezone.utc)

    tracemalloc.start()
    t_start = time.perf_counter()

    for i in range(num_batches):
        ch_id = f"CH-00{(i % 4) + 1}"
        batch = _generate_test_batch(run_id, ch_id, i * batch_size, batch_size, t0)
        worker.enqueue_batch(batch)

    worker.flush(timeout=10.0)
    total_elapsed = time.perf_counter() - t_start
    _, peak_mem_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    worker.stop()

    # Empirical measured metrics:
    throughput_samples_per_sec = total_samples / total_elapsed
    measured_latencies = worker.batch_latencies_ms
    assert len(measured_latencies) == num_batches, (
        f"Expected {num_batches} measured latencies, got {len(measured_latencies)}"
    )

    mean_batch_latency_ms = worker.mean_batch_latency_ms
    p95_batch_latency_ms = worker.p95_batch_latency_ms
    peak_mem_mb = peak_mem_bytes / (1024 * 1024)

    # Assert SLA criteria:
    # 1. Throughput exceeds 1,000 samples/sec (target requirement: 400 samples/sec)
    assert throughput_samples_per_sec > 1000.0, (
        f"Throughput {throughput_samples_per_sec:.1f} samples/sec must exceed 1,000 samples/sec"
    )
    # 2. Measured per-batch write latency is < 25.0 ms (both mean and P95)
    assert mean_batch_latency_ms < 25.0, (
        f"Measured mean batch transaction latency {mean_batch_latency_ms:.2f}ms must be under 25.0ms"
    )
    assert p95_batch_latency_ms < 25.0, (
        f"Measured P95 batch transaction latency {p95_batch_latency_ms:.2f}ms must be under 25.0ms"
    )
    # 3. Peak memory for batch ingestion is constrained (< 50 MB)
    assert peak_mem_mb < 50.0, f"Peak memory {peak_mem_mb:.2f}MB exceeds 50MB"

    # 4. Total samples verified
    assert repo.get_sample_count(run_id) == total_samples

    # Report measured benchmark metrics
    print(
        f"\n[BENCHMARK SLA RESULTS] Samples: {total_samples}, Elapsed: {total_elapsed:.4f}s, "
        f"Throughput: {throughput_samples_per_sec:.1f} samples/s (SLA > 1000), "
        f"Mean Batch Latency: {mean_batch_latency_ms:.2f}ms (SLA < 25.0), "
        f"P95 Batch Latency: {p95_batch_latency_ms:.2f}ms (SLA < 25.0), "
        f"Peak Heap Memory: {peak_mem_mb:.2f}MB (SLA < 50.0)"
    )

    mgr.close()


def test_storage_worker_p95_percentile_calculation_nearest_rank(tmp_path: Path):
    """
    CRITICAL UNIT / CONTRACT TEST:
    Verify that StorageWorker.p95_batch_latency_ms adheres to the standard Nearest-Rank
    percentile convention:
        rank = ceil(0.95 * N)
        index = rank - 1 (0-based)
    Verifies edge cases and known distributions:
    - Empty queue -> 0.0
    - N = 1 -> exactly value
    - N = 20 -> rank = ceil(19.0) = 19 -> 19th element
    - N = 40: rank = ceil(38.0) = 38 -> 38th element (38/40 = 95.0%)
    - N = 100: rank = ceil(95.0) = 95 -> 95th element (95/100 = 95.0%)
    """
    db_file = tmp_path / "p95_test.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)
    worker = StorageWorker(repository=repo)

    # Empty worker
    assert worker.p95_batch_latency_ms == 0.0

    # N = 1 (known value [12.5])
    worker._batch_latencies_ms.clear()
    worker._batch_latencies_ms.append(12.5)
    assert worker.p95_batch_latency_ms == 12.5

    # N = 20: [1.0, 2.0, ..., 20.0]
    # rank = ceil(0.95 * 20) = 19 -> index 18 -> value 19.0
    worker._batch_latencies_ms.clear()
    for val in range(1, 21):
        worker._batch_latencies_ms.append(float(val))
    assert worker.p95_batch_latency_ms == 19.0

    # N = 40: [1.0, 2.0, ..., 40.0]
    # rank = ceil(0.95 * 40) = 38 -> index 37 -> value 38.0
    # Note: the old int(N * 0.95) buggy index would have selected index 38 -> value 39.0 (97.5th percentile)
    worker._batch_latencies_ms.clear()
    for val in range(1, 41):
        worker._batch_latencies_ms.append(float(val))
    assert worker.p95_batch_latency_ms == 38.0

    # N = 100: [1.0, 2.0, ..., 100.0]
    # rank = ceil(0.95 * 100) = 95 -> index 94 -> value 95.0
    worker._batch_latencies_ms.clear()
    for val in range(1, 101):
        worker._batch_latencies_ms.append(float(val))
    assert worker.p95_batch_latency_ms == 95.0

    mgr.close()


# ============================================================================
# 5. Concurrent Multi-Reader and Writer Thread Isolation (NFR-003)
# ============================================================================

def test_concurrent_multi_reader_writer_resilience(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST (Stage 10):
    Verify that concurrent reader threads (simulating UI plots and analysis views)
    operate smoothly while the background StorageWorker actively persists batches,
    without encountering database locks or thread race conditions.
    """
    db_file = tmp_path / "concurrency_test.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    run_id = "RUN-CONCURRENT-001"
    repo.create_run(TestRunRecord(run_id=run_id, name="Concurrency Stress", operator="Lead Engineer"))
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    worker = StorageWorker(repository=repo)
    worker.start()

    stop_reading = threading.Event()
    read_counts = [0, 0, 0]
    read_errors = []

    def reader_loop(reader_idx: int):
        while not stop_reading.is_set():
            try:
                cnt = repo.get_sample_count(run_id)
                _ = repo.get_channels(run_id)
                read_counts[reader_idx] += 1
                time.sleep(0.005)
            except Exception as exc:
                read_errors.append(f"Reader {reader_idx}: {exc}")

    # Launch 3 concurrent reader threads
    threads = [threading.Thread(target=reader_loop, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()

    # Background writes
    t0 = datetime.now(timezone.utc)
    for i in range(20):
        batch = _generate_test_batch(run_id, "CH-001", i * 50, 50, t0)
        worker.enqueue_batch(batch)
        time.sleep(0.01)

    worker.flush(timeout=5.0)
    stop_reading.set()
    for t in threads:
        t.join(timeout=2.0)
    worker.stop()

    assert not read_errors, f"Concurrent reads encountered errors: {read_errors}"
    assert all(c > 0 for c in read_counts), "All reader threads should have performed queries"
    assert repo.get_sample_count(run_id) == 1000

    mgr.close()


# ============================================================================
# 6. Ingestion Pipeline Non-Finite & Malformed Values Resilience
# ============================================================================

def test_validation_pipeline_malformed_values_handling():
    """
    CRITICAL ACCEPTANCE TEST (Stage 10 / REQ-VAL-001):
    Verify that the validation engine gracefully intercepts NaN and infinite values,
    tagging appropriate QualityStatus bitmasks without throwing unhandled exceptions.
    """
    validator = ValidationEngine()
    ch_config = ChannelConfig(
        channel_id="CH-001",
        label="Test Pressure",
        quantity="Pressure",
        raw_unit="V",
        engineering_unit="kPa",
        expected_rate_hz=100.0,
        min_range=0.0,
        max_range=10000.0,
        sensor_id="PT-01",
    )
    t0 = datetime.now(timezone.utc)

    # 1. Normal value -> GOOD
    rec_nominal = MeasurementRecord(
        run_id="RUN-VAL-01", channel_id="CH-001", sensor_id="PT-01", sequence_number=1,
        source_timestamp=t0, receive_timestamp=t0, raw_value=5.0, raw_unit="V",
        engineering_value=5000.0, engineering_unit="kPa", quality_status=0,
        calibration_version="1.0.0", acquisition_source="SIMULATOR",
    )
    res_nom = validator.validate_record(rec_nominal, ch_config)
    assert res_nom.quality_status == QualityStatus.GOOD

    # 2. Infinite value -> NON_FINITE
    rec_inf = rec_nominal.model_copy(update={"sequence_number": 2, "engineering_value": float("inf")})
    res_inf = validator.validate_record(rec_inf, ch_config)
    assert (res_inf.quality_status & QualityStatus.NON_FINITE) != 0

    # 3. NaN value -> NON_FINITE
    rec_nan = rec_nominal.model_copy(update={"sequence_number": 3, "engineering_value": float("nan")})
    res_nan = validator.validate_record(rec_nan, ch_config)
    assert (res_nan.quality_status & QualityStatus.NON_FINITE) != 0

    # 4. Out-of-range excursion -> OUT_OF_RANGE
    rec_oor = rec_nominal.model_copy(update={"sequence_number": 4, "engineering_value": 15000.0})
    res_oor = validator.validate_record(rec_oor, ch_config)
    assert (res_oor.quality_status & QualityStatus.OUT_OF_RANGE) != 0


# ============================================================================
# 7. End-to-End Mission Demo Scenario Execution
# ============================================================================

def test_end_to_end_full_mission_lifecycle_demo(tmp_path: Path):
    """
    CRITICAL END-TO-END DEMO TEST (Stage 10):
    Executes the complete mission lifecycle matching the Stage 10 Demo Runbook:
    1. Run Creation with deterministic parameters.
    2. Telemetry ingestion across all 4 channels with intentional anomaly injection.
    3. Advisory Alarm lifecycle (ACTIVE -> ACKNOWLEDGED -> CLEARED -> REVIEWED).
    4. Operational phase marker attachment (REQ-RUN-003).
    5. Run completion and archive state transition.
    6. Signal Processing & Spectral Analysis (FFT + Welch PSD + Pearson correlation).
    7. Exploratory Machine Learning Anomaly Detection against a distinct synthetic baseline.
    8. Publication-ready PDF Engineering Report generation.
    9. Standardized CSV bundle export.
    10. Audit trail verification.
    """
    db_file = tmp_path / "mission_demo.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    # -------------------------------------------------------------------------
    # Step 1: Baseline Run Creation (for ML evaluation)
    # -------------------------------------------------------------------------
    base_run_id = "RUN-DEMO-BASELINE"
    repo.create_run(TestRunRecord(
        run_id=base_run_id,
        name="Mission Baseline Run",
        operator="Test Director",
        status=RunState.COMPLETED,
        start_time=datetime(2026, 11, 18, 9, 0, 0, tzinfo=timezone.utc),
        is_synthetic=True,
    ))
    default_channels = list(get_default_synthetic_channels().values())
    repo.register_channels(base_run_id, default_channels)

    t_base = datetime(2026, 11, 18, 9, 0, 0, tzinfo=timezone.utc)
    for ch in default_channels:
        records = _generate_test_batch(base_run_id, ch.channel_id, 0, 150, t_base, base_val=4800.0)
        repo.insert_raw_measurements_batch(records)

    # -------------------------------------------------------------------------
    # Step 2: Active Evaluation Run Creation
    # -------------------------------------------------------------------------
    eval_run_id = "RUN-DEMO-MISSION-01"
    eval_run = TestRunRecord(
        run_id=eval_run_id,
        name="Full Mission Demonstration Test",
        operator="Flight Director Pratik",
        status=RunState.RUNNING,
        start_time=datetime(2026, 11, 18, 10, 0, 0, tzinfo=timezone.utc),
        is_synthetic=True,
    )
    repo.create_run(eval_run)
    repo.register_channels(eval_run_id, default_channels)

    # -------------------------------------------------------------------------
    # Step 3: Stream Telemetry with Injected Fault
    # -------------------------------------------------------------------------
    t_eval = datetime(2026, 11, 18, 10, 0, 0, tzinfo=timezone.utc)
    eval_records = _generate_test_batch(eval_run_id, "CH-001", 0, 150, t_eval, base_val=4800.0)

    # Inject high pressure spike anomaly at samples 70..74 (5800 kPa > 5500 limit)
    for i in range(70, 75):
        eval_records[i] = eval_records[i].model_copy(update={
            "engineering_value": 5850.0,
            "quality_status": QualityStatus.SPIKE_DETECTED.value,
        })

    repo.insert_raw_measurements_batch(eval_records)
    for ch in default_channels[1:]:
        recs = _generate_test_batch(eval_run_id, ch.channel_id, 0, 150, t_eval, base_val=100.0)
        repo.insert_raw_measurements_batch(recs)

    # -------------------------------------------------------------------------
    # Step 4: Advisory Alarm Lifecycle
    # -------------------------------------------------------------------------
    repo.register_alarm_rule(
        rule_id="RULE-CH001-HIGH",
        rule_version="1.0.0",
        rule_type="THRESHOLD_HIGH",
        severity="CRITICAL",
        threshold_value=5500.0,
        channel_id="CH-001",
        description="Chamber Pressure Exceeds Upper Limit",
    )

    # Trigger alarm
    alarm_start = eval_records[70].source_timestamp
    alarm_event = EventRecord(
        event_id="EVT-DEMO-001",
        run_id=eval_run_id,
        rule_id="RULE-CH001-HIGH",
        channel_id="CH-001",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.CRITICAL,
        detected_timestamp=alarm_start,
        observed_value=5850.0,
        configured_limit=5500.0,
        lifecycle_status=EventLifecycleState.ACTIVE,
    )
    repo.insert_event(alarm_event)

    # Acknowledge alarm
    repo.update_event_lifecycle(
        event_id="EVT-DEMO-001",
        new_status=EventLifecycleState.ACKNOWLEDGED,
        actor="Operator Pratik",
    )

    # Clear alarm
    alarm_clear = eval_records[75].source_timestamp
    repo.update_event_lifecycle(
        event_id="EVT-DEMO-001",
        new_status=EventLifecycleState.CLEARED,
        timestamp=alarm_clear,
    )

    # Review alarm
    repo.update_event_lifecycle(
        event_id="EVT-DEMO-001",
        new_status=EventLifecycleState.REVIEWED,
        review_actor="Lead Propulsion Engineer",
        review_note="Post-fire review: Transient spike within safety margins.",
    )

    # -------------------------------------------------------------------------
    # Step 5: Attach Operational Phase Markers (REQ-RUN-003)
    # -------------------------------------------------------------------------
    repo.add_annotation(RunAnnotation(
        run_id=eval_run_id,
        timestamp=t_eval + timedelta(seconds=1.0),
        relative_time_s=1.0,
        author="Flight Director",
        annotation_type="PHASE_MARKER: Chilldown Start",
        note="Cryo propellant lines primed",
    ))
    repo.add_annotation(RunAnnotation(
        run_id=eval_run_id,
        timestamp=t_eval + timedelta(seconds=5.0),
        relative_time_s=5.0,
        author="Flight Director",
        annotation_type="PHASE_MARKER: Mainstage Ignition",
        note="Chamber ignition confirmed",
    ))
    repo.add_annotation(RunAnnotation(
        run_id=eval_run_id,
        timestamp=t_eval + timedelta(seconds=10.0),
        relative_time_s=10.0,
        author="Flight Director",
        annotation_type="PHASE_MARKER: Mainstage Cutoff",
        note="Planned duration completed",
    ))

    # Complete the Run
    repo.update_run_status(eval_run_id, RunState.COMPLETED, end_time=t_eval + timedelta(seconds=15.0))

    # -------------------------------------------------------------------------
    # Step 6: Signal Analytics Execution (Stage 7)
    # -------------------------------------------------------------------------
    summary = SignalAnalyzer.analyze_run(
        records_by_channel={"CH-001": eval_records},
        run_id=eval_run_id,
    )
    repo.save_analysis_summary(summary)
    retrieved_summary = repo.get_analysis_summary(eval_run_id)
    assert retrieved_summary is not None
    assert len(retrieved_summary.channel_stats) == 1
    assert "CH-001" in retrieved_summary.channel_stats

    # -------------------------------------------------------------------------
    # Step 7: Exploratory ML Anomaly Detection (Stage 9)
    # -------------------------------------------------------------------------
    ml_config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, window_size=10, z_threshold=3.0)
    fault_interval = [(eval_records[70].source_timestamp, eval_records[74].source_timestamp)]

    worker = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=eval_run_id,
        baseline_run_id=base_run_id,
        channel_id="CH-001",
        model_config=ml_config,
        ground_truth_intervals=fault_interval,
        allow_self_run=False,
    )
    worker.run()

    ml_evals = repo.get_ml_evaluations(eval_run_id)
    assert len(ml_evals) == 1
    assert ml_evals[0].is_held_out is True
    assert ml_evals[0].satisfies_held_out_acceptance is True
    assert ml_evals[0].ground_truth_count > 0

    # -------------------------------------------------------------------------
    # Step 8: PDF Report Generation (Stage 8)
    # -------------------------------------------------------------------------
    pdf_out = tmp_path / "Mission_Report.pdf"
    pdf_engine = PDFReportGenerator(repository=repo)
    pdf_config = ReportConfig(run_id=eval_run_id, output_path=pdf_out, operator="Flight Director")
    manifest = pdf_engine.generate_report(eval_run_id, pdf_config)
    assert pdf_out.exists()
    assert pdf_out.stat().st_size > 1000
    assert manifest.run_id == eval_run_id

    # -------------------------------------------------------------------------
    # Step 9: CSV Bundle Export (Stage 8)
    # -------------------------------------------------------------------------
    csv_dir = tmp_path / "csv_export_bundle"
    csv_engine = CSVBundleExporter(repository=repo)
    csv_config = ReportConfig(run_id=eval_run_id, output_path=csv_dir, operator="Flight Director")
    csv_manifest = csv_engine.export_bundle(eval_run_id, csv_config)
    assert Path(csv_manifest.file_path).exists()
    assert (csv_dir / "manifest.json").exists()

    # -------------------------------------------------------------------------
    # Step 10: Complete Audit Log Verification
    # -------------------------------------------------------------------------
    audit_entries = repo.get_audit_logs_for_run(eval_run_id)
    assert len(audit_entries) >= 1

    mgr.close()
