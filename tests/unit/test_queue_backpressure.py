"""Unit tests for Acquisition Pipeline and Queue Backpressure Hardening.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 5, 6, & 8).
Validates:
1. REQ-ACQ-001: Queue overflow policies (DROP_OLDEST, DROP_NEWEST, RAISE) and backpressure metrics.
2. REQ-ACQ-001: Queue overflow callback and durable event logging.
3. REQ-TIME-001: Distinct timestamp preservation (source, receive, monotonic, raw counter).
4. REQ-DATA-001: High-throughput SampleChunkAccumulator, contiguous chunk packing, and SHA-256 binary hash.
5. REQ-DATA-001: Database immutability triggers (prevent_raw_update, prevent_raw_delete).
6. REQ-DATA-002: ManifestService cryptographic RunManifestContract generation and SQLite persistence.
7. REQ-DATA-002: CrashRecoveryService detection of unfinalized runs, recovery journals, and status transition to ABORTED.
8. SEN-02 & SEN-05: SensorContract, CalibrationRecordContract, polynomial lineage, and uncertainty metadata.
"""

import hashlib
import json
import queue
import sqlite3
import struct
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest

from astro_test.acquisition.base_source import BaseAcquisitionSource, SourceStatus
from astro_test.acquisition.chunk_buffer import SampleChunkAccumulator
from astro_test.acquisition.ingestion_pipeline import IngestionPipeline
from astro_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astro_test.contracts.hardware import QueueOverflowPolicy
from astro_test.contracts.measurement import MeasurementRecord, SampleChunkContract, SequenceOrigin
from astro_test.contracts.run import (
    RecoveryJournalContract,
    RunManifestContract,
    RunState,
    TestRunRecord,
)
from astro_test.contracts.sensor import CalibrationRecordContract, SensorContract
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.manifest_service import ManifestService
from astro_test.storage.recovery_service import CrashRecoveryService
from astro_test.storage.repository import TelemetryRepository


class DummySource(BaseAcquisitionSource):
    """Minimal test source for injecting controlled measurement streams."""

    def __init__(self, source_id: str = "DUMMY_01") -> None:
        super().__init__(source_id=source_id, source_name="Dummy Test Source")
        self._callback = None

    def connect(self) -> bool:
        self._status = SourceStatus.CONNECTED
        return True

    def disconnect(self) -> None:
        self._status = SourceStatus.DISCONNECTED

    def start_stream(self, callback) -> None:
        self._callback = callback
        self._status = SourceStatus.STREAMING

    def stop_stream(self) -> None:
        self._status = SourceStatus.CONNECTED

    def emit(self, record: MeasurementRecord) -> None:
        if self._callback:
            self._callback(record)


def _make_sample(seq: int, val: float = 10.0, channel_id: str = "CH-001") -> MeasurementRecord:
    now = datetime.now(timezone.utc)
    return MeasurementRecord(
        run_id="RUN-BACKPRESSURE-TEST",
        channel_id=channel_id,
        sequence_number=seq,
        source_timestamp=now,
        receive_timestamp=now,
        raw_value=val / 10.0,
        raw_unit="V",
        engineering_value=val,
        engineering_unit="kPa",
        canonical_value=val * 1000.0,
        canonical_unit="Pa",
        quality_status=0,
    )


# ============================================================================
# 1. Ingestion Queue Backpressure & Overflow Tests (REQ-ACQ-001)
# ============================================================================

def test_ingestion_queue_overflow_drop_oldest():
    """Verify DROP_OLDEST policy evicts the oldest sample and enqueues the newest."""
    source = DummySource()
    pipeline = IngestionPipeline(
        source=source,
        max_queue_size=3,
        overflow_policy=QueueOverflowPolicy.DROP_OLDEST,
    )
    pipeline.start()

    # Emit 5 samples into queue of size 3
    for i in range(5):
        source.emit(_make_sample(seq=i, val=float(i)))

    assert pipeline.dropped_samples_count == 2
    assert pipeline.queue_depth == 3
    assert pipeline.high_water_mark == 3

    # Drained samples should be the 3 newest (seq 2, 3, 4)
    drained = pipeline.drain_records(max_records=10)
    assert len(drained) == 3
    assert [r.sequence_number for r in drained] == [2, 3, 4]
    pipeline.stop()


def test_ingestion_queue_overflow_drop_newest():
    """Verify DROP_NEWEST policy rejects incoming sample when capacity is reached."""
    source = DummySource()
    pipeline = IngestionPipeline(
        source=source,
        max_queue_size=3,
        overflow_policy=QueueOverflowPolicy.DROP_NEWEST,
    )
    pipeline.start()

    for i in range(5):
        source.emit(_make_sample(seq=i, val=float(i)))

    assert pipeline.dropped_samples_count == 2
    assert pipeline.queue_depth == 3

    # Drained samples should be the 3 oldest (seq 0, 1, 2)
    drained = pipeline.drain_records(max_records=10)
    assert len(drained) == 3
    assert [r.sequence_number for r in drained] == [0, 1, 2]
    pipeline.stop()


def test_ingestion_queue_overflow_raise_policy():
    """Verify RAISE policy raises queue.Full when queue exceeds capacity."""
    source = DummySource()
    pipeline = IngestionPipeline(
        source=source,
        max_queue_size=2,
        overflow_policy=QueueOverflowPolicy.RAISE,
    )
    pipeline.start()

    source.emit(_make_sample(seq=0))
    source.emit(_make_sample(seq=1))

    with pytest.raises(queue.Full):
        source.emit(_make_sample(seq=2))

    assert pipeline.dropped_samples_count == 1
    pipeline.stop()


def test_ingestion_queue_overflow_callback():
    """Verify on_overflow_callback is invoked with the dropped sample."""
    source = DummySource()
    pipeline = IngestionPipeline(
        source=source,
        max_queue_size=2,
        overflow_policy=QueueOverflowPolicy.DROP_OLDEST,
    )
    overflow_events: list[tuple[int, int]] = []
    pipeline.set_overflow_callback(lambda rec, drops: overflow_events.append((rec.sequence_number, drops)))
    pipeline.start()

    source.emit(_make_sample(seq=0))
    source.emit(_make_sample(seq=1))
    source.emit(_make_sample(seq=2))  # First drop
    source.emit(_make_sample(seq=3))  # Second drop

    assert len(overflow_events) == 2
    assert overflow_events[0] == (2, 1)
    assert overflow_events[1] == (3, 2)
    pipeline.stop()


# ============================================================================
# 2. Timing Domain Preservation Tests (REQ-TIME-001)
# ============================================================================

def test_precise_timestamp_preservation_req_time_001():
    """Verify distinct monotonic and raw clock timestamps are populated and preserved."""
    source = DummySource()
    pipeline = IngestionPipeline(source=source)
    pipeline.start()

    # Create sample without explicit monotonic clock
    rec = _make_sample(seq=1)
    assert rec.receive_monotonic_ns is None

    source.emit(rec)
    processed = pipeline.get_record(timeout=0.5)

    assert processed is not None
    assert processed.receive_monotonic_ns is not None
    assert processed.receive_monotonic_ns > 0
    assert processed.source_timestamp_raw is not None
    assert int(processed.source_timestamp_raw) > 0
    pipeline.stop()


# ============================================================================
# 3. High-Throughput Chunk Accumulation & Payload Integrity (REQ-DATA-001)
# ============================================================================

def test_sample_chunk_accumulator_and_hash_integrity():
    """Verify SampleChunkAccumulator groups records and computes exact binary SHA-256."""
    accum = SampleChunkAccumulator(run_id="RUN-CHUNK-01", chunk_size=4)
    chunks_emitted: list[SampleChunkContract] = []
    accum.on_chunk_ready = chunks_emitted.append

    # Add 4 samples for CH-001
    for i in range(4):
        accum.add_sample(_make_sample(seq=i, val=10.0 + i, channel_id="CH-001"))

    assert len(chunks_emitted) == 1
    chunk = chunks_emitted[0]
    assert chunk.sample_count == 4
    assert chunk.first_sequence == 0
    assert chunk.channel_id == "CH-001"
    assert chunk.values == [10.0, 11.0, 12.0, 13.0]

    # Verify binary SHA-256 matches packed double array
    expected_bin = struct.pack("<4d", 10.0, 11.0, 12.0, 13.0)
    expected_sha = hashlib.sha256(expected_bin).hexdigest()
    assert chunk.payload_sha256 == expected_sha

    # Test flush for remainder
    accum.add_sample(_make_sample(seq=4, val=14.0, channel_id="CH-001"))
    flushed = accum.flush()
    assert len(flushed) == 1
    assert flushed[0].sample_count == 1
    assert flushed[0].first_sequence == 4

    inventory = accum.get_chunk_inventory()
    assert len(inventory) == 2
    assert inventory[0]["sample_count"] == 4
    assert inventory[1]["sample_count"] == 1


# ============================================================================
# 4. Database Append-Only Immutability Triggers (REQ-DATA-001)
# ============================================================================

def test_raw_measurement_append_only_triggers(tmp_path: Path):
    """Verify SQLite triggers prevent UPDATE and DELETE on measurements_raw."""
    db_file = tmp_path / "immutability_test.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=db_mgr)

    run_id = "RUN-IMMUTABLE-01"
    run = TestRunRecord(
        run_id=run_id,
        name="Immutability Test Run",
        operator="Test Engineer",
        status=RunState.RUNNING,
    )
    repo.create_run(run)
    repo.register_channels(run_id, list(get_default_synthetic_channels().values()))

    sample = _make_sample(seq=0, val=42.0)
    sample = sample.model_copy(update={"run_id": run_id})
    repo.insert_raw_measurements_batch([sample])

    # 1. Attempt UPDATE on raw record -> MUST FAIL
    with pytest.raises(sqlite3.IntegrityError, match="IMMUTABILITY ERROR: Mutation of raw measurement"):
        with db_mgr.transaction() as cur:
            cur.execute(
                "UPDATE measurements_raw SET engineering_value = 999.0 WHERE run_id = ? AND sequence_number = 0",
                (run_id,),
            )

    # 2. Attempt DELETE on raw record -> MUST FAIL
    with pytest.raises(sqlite3.IntegrityError, match="IMMUTABILITY ERROR: Deletion of raw measurement"):
        with db_mgr.transaction() as cur:
            cur.execute(
                "DELETE FROM measurements_raw WHERE run_id = ? AND sequence_number = 0",
                (run_id,),
            )

    db_mgr.close()


# ============================================================================
# 5. Run Manifest Service & Cryptographic Hashing (REQ-DATA-002)
# ============================================================================

def test_run_manifest_generation_and_verification(tmp_path: Path):
    """Verify ManifestService builds, hashes, persists, and exports RunManifestContract."""
    db_file = tmp_path / "manifest_test.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=db_mgr)
    manifest_service = ManifestService(repository=repo, manifest_dir=tmp_path / "manifests")

    run_id = "RUN-MANIFEST-001"
    run = TestRunRecord(
        run_id=run_id,
        name="Manifest Test Run",
        operator="Test Engineer",
        status=RunState.COMPLETED,
        start_time=datetime.now(timezone.utc) - timedelta(minutes=5),
        end_time=datetime.now(timezone.utc),
    )
    repo.create_run(run)
    repo.register_channels(run_id, list(get_default_synthetic_channels().values()))

    # Insert some samples
    samples = [_make_sample(seq=i, val=float(i)).model_copy(update={"run_id": run_id}) for i in range(10)]
    repo.insert_raw_measurements_batch(samples)

    manifest = manifest_service.create_manifest(
        run_id=run_id,
        run_status="COMPLETE",
        dropped_count=0,
        export_file=True,
    )

    assert manifest.run_id == run_id
    assert manifest.total_samples_persisted == 10
    assert manifest.total_samples_acquired == 10
    assert len(manifest.manifest_sha256) == 64
    assert manifest.manifest_sha256 == manifest.compute_hash()

    # Verify retrieval from repository
    loaded = repo.get_run_manifest(run_id)
    assert loaded is not None
    assert loaded.manifest_id == manifest.manifest_id
    assert loaded.manifest_sha256 == manifest.manifest_sha256

    # Verify exported file on disk
    export_path = tmp_path / "manifests" / f"{run_id}_manifest.json"
    assert export_path.exists()
    file_content = json.loads(export_path.read_text(encoding="utf-8"))
    assert file_content["manifest_id"] == manifest.manifest_id

    db_mgr.close()


# ============================================================================
# 6. Crash Recovery Service (REQ-DATA-002)
# ============================================================================

def test_crash_recovery_service_restores_interrupted_run(tmp_path: Path):
    """Verify CrashRecoveryService detects unfinalized runs and commits recovery journals."""
    db_file = tmp_path / "crash_recovery_test.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=db_mgr)
    manifest_service = ManifestService(repository=repo, manifest_dir=tmp_path / "manifests")
    recovery_service = CrashRecoveryService(repository=repo, manifest_service=manifest_service)

    # 1. Simulate an interrupted run (e.g. process killed while RUNNING)
    interrupted_run_id = "RUN-CRASH-SIM-999"
    interrupted_run = TestRunRecord(
        run_id=interrupted_run_id,
        name="Interrupted Test Run",
        operator="Operator Before Crash",
        status=RunState.RUNNING,  # Left in RUNNING!
        start_time=datetime.now(timezone.utc) - timedelta(minutes=10),
    )
    repo.create_run(interrupted_run)
    repo.register_channels(interrupted_run_id, list(get_default_synthetic_channels().values()))

    # Insert some samples that were safely committed before the crash
    samples = [_make_sample(seq=i, val=50.0 + i).model_copy(update={"run_id": interrupted_run_id}) for i in range(7)]
    repo.insert_raw_measurements_batch(samples)

    # 2. Run Crash Recovery inspection
    unfinalized = recovery_service.detect_interrupted_runs()
    assert len(unfinalized) == 1
    assert unfinalized[0].run_id == interrupted_run_id

    journal, manifest = recovery_service.recover_run(unfinalized[0], operator_notes="Simulated power outage recovery")

    # 3. Verify Recovery Journal Contract
    assert journal.run_id == interrupted_run_id
    assert journal.detected_state == "RUNNING"
    assert journal.last_persisted_sequence == 6
    assert journal.total_persisted_samples == 7
    assert journal.database_integrity_clean is True
    assert len(journal.journal_sha256) == 64

    # 4. Verify run status updated to ABORTED in repository
    updated_run = repo.get_run(interrupted_run_id)
    assert updated_run is not None
    assert updated_run.status == RunState.ABORTED
    assert updated_run.end_time is not None

    # 5. Verify partial Manifest generated
    assert manifest.run_id == interrupted_run_id
    assert manifest.run_status == "CRASH_RECOVERED"
    assert manifest.total_samples_persisted == 7

    # 6. Verify Recovery Journal persisted in SQLite
    journals = repo.get_recovery_journals(interrupted_run_id)
    assert len(journals) == 1
    assert journals[0].journal_id == journal.journal_id

    # 7. Subsequent check finds zero unfinalized runs
    assert len(recovery_service.detect_interrupted_runs()) == 0

    db_mgr.close()


# ============================================================================
# 7. Sensor & Calibration Contracts (SEN-02, SEN-05)
# ============================================================================

def test_sensor_and_calibration_contracts_sen_02_sen_05():
    """Verify formal SensorContract and CalibrationRecordContract data models."""
    cal = CalibrationRecordContract(
        calibration_id="CAL-KULITE-001",
        sensor_id="SEN-PT-KULITE-190",
        certificate_id="NIST-CAL-2026-9988",
        issue_date_utc="2026-01-15T00:00:00Z",
        expiry_date_utc="2027-01-15T00:00:00Z",
        polynomial_coefficients=[0.012, 10.005, -0.0001],
        expanded_uncertainty=0.05,
        coverage_factor_k=2.0,
        laboratory_name="National Metrology Standards Lab",
        certificate_sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    )
    assert cal.calibration_id == "CAL-KULITE-001"
    assert len(cal.polynomial_coefficients) == 3
    assert cal.expanded_uncertainty == 0.05

    sensor = SensorContract(
        sensor_id="SEN-PT-KULITE-190",
        model="Kulite XT-190-350BAR",
        serial_number="SN-KUL-998812",
        sensor_type="PIEZORESISTIVE",
        min_range=0.0,
        max_range=350.0,
        range_unit="bar",
        sensitivity=10.0,
        excitation_voltage_v=10.0,
        wiring_configuration="4-WIRE",
        active_calibration_id=cal.calibration_id,
    )
    assert sensor.sensor_id == "SEN-PT-KULITE-190"
    assert sensor.model == "Kulite XT-190-350BAR"
    assert sensor.wiring_configuration == "4-WIRE"
    assert sensor.active_calibration_id == "CAL-KULITE-001"
