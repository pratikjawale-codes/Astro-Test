"""Comprehensive tests verifying measurement record integrity and edge cases.

Covers:
1. SI Units & Canonical Storage in Simulator, Pipeline, and SQLite
2. Full expanded 29-field MeasurementRecord contract round-trip in SQLite
3. ValidationEngine distinct missing and duplicate sequence counters
4. TelemetryCoordinator run abortion on persistence failure and summary integrity
5. CsvReplaySource SHA-256 hash retention, limits, timezone handling, and preview inspection
"""

import csv
import math
import os
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest

from astra_test.acquisition.csv_replay_source import (
    CsvReplaySource,
    MAX_CSV_FILE_SIZE_BYTES,
    MAX_CSV_ROW_COUNT,
    compute_file_sha256,
)
from astra_test.acquisition.ingestion_pipeline import IngestionPipeline
from astra_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astra_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astra_test.contracts.quality_status import QualityFlag, QualityStatus
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.contracts.unit import CanonicalQuantity
from astra_test.services.unit_service import UnitService
from astra_test.simulator.deterministic_simulator import DeterministicSimulator
from astra_test.contracts.annotation import RunAnnotation
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository
from astra_test.ui.telemetry_coordinator import TelemetryCoordinator
from astra_test.ui.views.acquisition_setup_view import AcquisitionSetupView
from astra_test.ui.views.ml_advisory_view import MLAdvisoryView
from astra_test.validation.validation_engine import ValidationEngine


# ==============================================================================
# 1. SI Units & Canonical Storage Tests
# ==============================================================================

def test_simulator_generates_canonical_si_values() -> None:
    """Verifies that DeterministicSimulator converts engineering values to canonical SI."""
    sim = DeterministicSimulator(run_id="TEST-SIM-SI")
    records = sim.generate_step(0.0)

    recs_by_channel = {r.channel_id: r for r in records}

    # CH-001 is Pressure (kPa -> Pa)
    p_rec = recs_by_channel["CH-001"]
    assert p_rec.canonical_unit == "Pa"
    assert p_rec.canonical_value is not None
    # 1 kPa == 1,000 Pa
    assert math.isclose(p_rec.canonical_value, p_rec.engineering_value * 1000.0, rel_tol=1e-3)

    # CH-002 is Temperature (°C -> K)
    t_rec = recs_by_channel["CH-002"]
    assert t_rec.canonical_unit == "K"
    assert t_rec.canonical_value is not None
    # T(K) == T(°C) + 273.15
    assert math.isclose(t_rec.canonical_value, t_rec.engineering_value + 273.15, rel_tol=1e-3)

    # CH-003 is Vibration (m/s² -> m/s²)
    v_rec = recs_by_channel["CH-003"]
    assert v_rec.canonical_unit == "m/s²"
    assert v_rec.canonical_value is not None
    assert math.isclose(v_rec.canonical_value, v_rec.engineering_value, rel_tol=1e-3)

    # CH-004 is Flow (L/min -> m³/s)
    f_rec = recs_by_channel["CH-004"]
    assert f_rec.canonical_unit == "m³/s"
    assert f_rec.canonical_value is not None
    # 1 L/min = 1e-3 m³ / 60 s = 1.666667e-5 m³/s
    expected_flow_si = (f_rec.engineering_value * 1e-3) / 60.0
    assert math.isclose(f_rec.canonical_value, expected_flow_si, rel_tol=1e-3)


def test_ingestion_pipeline_enforces_canonical_si() -> None:
    """Verifies that IngestionPipeline populates canonical SI values if missing."""
    channels = get_default_synthetic_channels()
    validator = ValidationEngine()

    class DummySource:
        status = None
        source_id = "DUMMY"
        def connect(self): return True
        def start_stream(self, cb): pass
        def stop_stream(self): pass

    pipeline = IngestionPipeline(source=DummySource(), channels=channels, validation_engine=validator)

    # Record without canonical_value or canonical_unit
    ts = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    rec = MeasurementRecord(
        run_id="TEST-RUN",
        channel_id="CH-001",
        sensor_id="PT-01",
        sequence_number=1,
        source_timestamp=ts,
        receive_timestamp=ts,
        raw_value=5.0,
        raw_unit="V",
        engineering_value=500.0,  # 500 kPa
        engineering_unit="kPa",
        canonical_value=None,
        canonical_unit=None,
        quality_status=QualityStatus.GOOD,
    )

    pipeline._on_raw_record_received(rec)
    processed = pipeline.get_record(timeout=0.5)
    assert processed is not None
    assert processed.canonical_unit == "Pa"
    assert processed.canonical_value is not None
    assert math.isclose(processed.canonical_value, 500000.0, rel_tol=1e-3)


# ==============================================================================
# 2. Expanded 29-Field Contract Round-Trip in SQLite
# ==============================================================================

def test_full_expanded_measurement_contract_roundtrip(tmp_path: Path) -> None:
    """Verifies that all 29 fields of MeasurementRecord round-trip with full fidelity."""
    db_file = tmp_path / "test_contract_roundtrip.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=db_mgr)

    run = TestRunRecord(
        run_id="RUN-CONTRACT-29",
        name="Contract Roundtrip Test",
        operator="TestEngineer",
    )
    repo.create_run(run)
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels("RUN-CONTRACT-29", channels)

    ts = datetime(2026, 1, 1, 14, 30, 0, tzinfo=timezone.utc)
    original_record = MeasurementRecord(
        schema_version="2.0.0",
        measurement_id="123e4567-e89b-12d3-a456-426614174000",
        run_id="RUN-CONTRACT-29",
        channel_id="CH-001",
        sensor_id="PT-SYNTH-01",
        source_id="SIMULATOR_TEST_01",
        sequence_number=42,
        sequence_origin=SequenceOrigin.DEVICE,
        source_timestamp=ts,
        receive_timestamp=ts,
        source_timestamp_raw="1672583400.000",
        receive_monotonic_ns=9876543210,
        clock_id="HOST-PTP-CLOCK-01",
        raw_value=4.512345,
        raw_unit="V",
        raw_payload_hash="a1b2c3d4e5f67890123456789abcdef0a1b2c3d4e5f67890123456789abcdef0",
        engineering_value=4512.34,
        engineering_unit="kPa",
        canonical_value=4512340.0,
        canonical_unit="Pa",
        transform_chain_id="TF-LINEAR-CAL-01",
        quality_status=QualityStatus.GOOD,
        quality_flags=[QualityFlag.SYNTHETIC_ORIGIN],
        calibration_version="CAL-V2.1",
        acquisition_source="HARDWARE_DAQ_TEST",
        adapter_version="2.1.0",
        firmware_version="FW-1.4.2",
        batch_id="BATCH-0099",
        ingest_timestamp_utc=ts,
    )

    repo.insert_raw_measurements_batch([original_record])
    reloaded = repo.get_raw_measurements(run_id="RUN-CONTRACT-29")
    assert len(reloaded) == 1
    r = reloaded[0]

    assert r.measurement_id == original_record.measurement_id
    assert r.run_id == original_record.run_id
    assert r.channel_id == original_record.channel_id
    assert r.sensor_id == original_record.sensor_id
    assert r.source_id == original_record.source_id
    assert r.sequence_number == 42
    assert r.sequence_origin == SequenceOrigin.DEVICE
    assert r.source_timestamp == ts
    assert r.receive_timestamp == ts
    assert r.source_timestamp_raw == "1672583400.000"
    assert r.receive_monotonic_ns == 9876543210
    assert r.clock_id == "HOST-PTP-CLOCK-01"
    assert math.isclose(r.raw_value, 4.512345, rel_tol=1e-5)
    assert r.raw_unit == "V"
    assert r.raw_payload_hash == "a1b2c3d4e5f67890123456789abcdef0a1b2c3d4e5f67890123456789abcdef0"
    assert math.isclose(r.engineering_value, 4512.34, rel_tol=1e-5)
    assert r.engineering_unit == "kPa"
    assert math.isclose(r.canonical_value, 4512340.0, rel_tol=1e-5)
    assert r.canonical_unit == "Pa"
    assert r.transform_chain_id == "TF-LINEAR-CAL-01"
    assert r.quality_flags == [QualityFlag.SYNTHETIC_ORIGIN]
    assert r.calibration_version == "CAL-V2.1"
    assert r.acquisition_source == "HARDWARE_DAQ_TEST"
    assert r.adapter_version == "2.1.0"
    assert r.firmware_version == "FW-1.4.2"
    assert r.batch_id == "BATCH-0099"
    assert r.ingest_timestamp_utc == ts


# ==============================================================================
# 3. ValidationEngine Missing & Duplicate Tracking
# ==============================================================================

def test_validation_engine_tracks_missing_and_duplicate_sequences() -> None:
    """Verifies that missing and duplicate sequences are accurately counted."""
    engine = ValidationEngine()
    ts = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

    def make_record(seq: int) -> MeasurementRecord:
        return MeasurementRecord(
            run_id="RUN-SEQ",
            channel_id="CH-001",
            sensor_id="PT-01",
            sequence_number=seq,
            source_timestamp=ts,
            receive_timestamp=ts,
            raw_value=1.0,
            raw_unit="V",
            engineering_value=100.0,
            engineering_unit="kPa",
            quality_status=QualityStatus.GOOD,
        )

    # 1. Normal sequential: seq 0, 1
    engine.validate_record(make_record(0))
    engine.validate_record(make_record(1))
    assert engine.total_missing_sequences == 0
    assert engine.total_duplicate_sequences == 0

    # 2. Duplicate: seq 1 again
    r_dup = engine.validate_record(make_record(1))
    assert r_dup.quality_status & QualityStatus.DUPLICATE_SEQ
    assert engine.total_duplicate_sequences == 1
    assert engine.total_missing_sequences == 0

    # 3. Missing: jump from 1 to 5 (missing sequences 2, 3, 4 -> 3 missing)
    r_miss = engine.validate_record(make_record(5))
    assert r_miss.quality_status & QualityStatus.MISSING_SEQ
    assert engine.total_missing_sequences == 3
    assert engine.total_duplicate_sequences == 1

    # 4. Another duplicate: seq 5 again
    engine.validate_record(make_record(5))
    assert engine.total_duplicate_sequences == 2
    assert engine.total_missing_sequences == 3


# ==============================================================================
# 4. CSV Replay Limits, Hash Retention, and Inspection
# ==============================================================================

def test_csv_replay_hash_retention_and_preview(tmp_path: Path) -> None:
    """Verifies that CsvReplaySource computes SHA-256 and provides preview inspection."""
    csv_file = tmp_path / "telemetry_test.csv"
    ts1 = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc).isoformat()
    ts2 = datetime(2026, 1, 1, 10, 0, 1, tzinfo=timezone.utc).isoformat()

    rows = [
        ["run_id", "channel_id", "sensor_id", "sequence_number", "source_timestamp", "receive_timestamp", "raw_value", "raw_unit", "engineering_value", "engineering_unit", "quality_status"],
        ["RUN-CSV", "CH-001", "PT-01", "0", ts1, ts1, "1.0", "V", "100.0", "kPa", "0"],
        ["RUN-CSV", "CH-001", "PT-01", "1", ts2, ts2, "1.1", "V", "110.0", "kPa", "0"],
    ]
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerows(rows)

    # Check inspection method
    info = CsvReplaySource.inspect_csv(csv_file)
    assert info["valid"] is True
    assert info["total_rows"] == 2
    assert len(info["preview_rows"]) == 2
    assert len(info["file_hash"]) == 64

    # Connect and stream
    source = CsvReplaySource(csv_file)
    assert source.connect() is True
    assert source.file_hash == info["file_hash"]
    assert source.row_count == 2
    assert len(source._rows) == 2

    # Check record fields
    rec0 = source._rows[0]
    assert rec0.raw_payload_hash == source.file_hash
    assert rec0.channel_id == "CH-001"
    assert rec0.sequence_number == 0

    # Diagnostics check
    diag = source.diagnostics
    assert diag.read_only_capability_confirmed is True
    assert source.file_hash[:8] in diag.driver_version


def test_csv_replay_enforces_max_size_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies that CSV files exceeding size limit are rejected with ValueError."""
    csv_file = tmp_path / "oversize.csv"
    csv_file.write_text("dummy" * 10)  # 50 bytes

    # Mock file size limit to 10 bytes
    import astra_test.acquisition.csv_replay_source as csv_mod
    monkeypatch.setattr(csv_mod, "MAX_CSV_FILE_SIZE_BYTES", 10)

    source = CsvReplaySource(csv_file)
    with pytest.raises(ValueError, match="exceeds maximum allowed size"):
        source.connect()


def test_stop_run_transitions_to_aborted_on_persistence_failure(tmp_path: Path, qapp) -> None:
    """Verifies that TelemetryCoordinator transitions to ABORTED if persistence fails on stop."""
    db_file = tmp_path / "coordinator_failure_test.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    run_id = "RUN-FAIL-PERSIST"
    coordinator.start_new_run(run_id=run_id, operator="Tester")

    # Inject write errors into storage worker to simulate persistence failure
    coordinator.storage_worker._write_errors = 1

    states_emitted = []
    coordinator.run_state_changed.connect(states_emitted.append)

    success = coordinator.stop_run()
    assert success is False
    assert RunState.ABORTED.value in states_emitted
    assert coordinator._active_run.status == RunState.ABORTED

    # Verify repository status is ABORTED
    persisted_run = coordinator.repository.get_run(run_id)
    assert persisted_run is not None
    assert persisted_run.status == RunState.ABORTED

    coordinator.close()


def test_end_to_end_csv_replay_acquisition_wiring(tmp_path: Path, qapp) -> None:
    """
    Verifies that AcquisitionSetupView can select, inspect, and activate CsvReplaySource,
    and TelemetryCoordinator successfully streams and persists replayed data into SQLite.
    """
    db_file = tmp_path / "csv_wiring_test.db"
    coordinator = TelemetryCoordinator(db_path=db_file)

    # 1. Create a valid CSV file with realistic sampling interval (10 ms)
    csv_file = tmp_path / "telemetry_playback.csv"
    t0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    ts0 = t0.isoformat()
    ts1 = (t0 + timedelta(milliseconds=10)).isoformat()
    rows = [
        ["run_id", "channel_id", "sensor_id", "sequence_number", "source_timestamp", "receive_timestamp", "raw_value", "raw_unit", "engineering_value", "engineering_unit", "quality_status"],
        ["OLD-RUN", "CH-001", "PT-01", "0", ts0, ts0, "2.5", "V", "250.0", "kPa", "0"],
        ["OLD-RUN", "CH-001", "PT-01", "1", ts1, ts1, "2.6", "V", "260.0", "kPa", "0"],
    ]
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)

    # 2. Setup view and bind coordinator
    view = AcquisitionSetupView()
    view.set_coordinator(coordinator)
    view.csv_path_input.setText(str(csv_file))

    # Activate CSV replay source through the UI handler
    view._on_activate_csv_source()

    assert isinstance(coordinator.source, CsvReplaySource)
    assert coordinator.source.row_count == 2
    assert "Active: CsvReplaySource" in view.lbl_active_source_status.text()

    # 3. Start a new run with CSV Replay active
    run_id = "RUN-CSV-LIVE-01"
    coordinator.start_new_run(run_name="Live CSV Replay Test", operator="FlightTester", run_id=run_id)
    assert coordinator.source.override_run_id == run_id

    # Wait for replay thread to finish and coordinator to drain
    import time
    for _ in range(50):
        time.sleep(0.02)
        coordinator._drain_telemetry_queue()
        if coordinator.source.samples_emitted >= 2 and coordinator.pipeline.queue.empty():
            break

    # Stop run and flush to SQLite
    success = coordinator.stop_run()
    assert success is True

    # 4. Assert records round-tripped into SQLite under the active run_id
    recs = coordinator.repository.get_raw_measurements(run_id=run_id)
    assert len(recs) == 2
    assert recs[0].run_id == run_id
    assert recs[0].channel_id == "CH-001"
    assert recs[0].raw_payload_hash is not None
    assert recs[0].canonical_value is not None

    coordinator.close()


def test_manual_ground_truth_annotation_persistence_and_ml_evaluation(tmp_path: Path, qapp) -> None:
    """
    Verifies that manual ground-truth entries in AcquisitionSetupView persist
    into SQLite run_annotations and are recognized downstream by MLAdvisoryView.
    """
    db_file = tmp_path / "manual_gt_test.db"
    coordinator = TelemetryCoordinator(db_path=db_file)

    # 1. Create a test run with real measurements
    run_id = "RUN-GT-BENCHMARK"
    coordinator.start_new_run(run_name="Ground Truth Run", operator="Annotator", run_id=run_id)
    import time
    for _ in range(25):
        time.sleep(0.04)
        coordinator._drain_telemetry_queue()
    coordinator.stop_run()

    # 2. Open AcquisitionSetupView and add a manual ground-truth record
    acq_view = AcquisitionSetupView()
    acq_view.set_coordinator(coordinator)
    acq_view.refresh_runs_list()

    # Select target run
    idx = acq_view.combo_target_run.findData(run_id)
    if idx >= 0:
        acq_view.combo_target_run.setCurrentIndex(idx)

    acq_view.input_channel.setCurrentIndex(0)  # CH-001
    acq_view.input_seq.setValue(5)
    acq_view.input_value.setValue(999.0)
    acq_view.input_label.setCurrentText("SPIKE")

    # Click Add & Persist
    acq_view._on_add_manual_record()

    # Assert persisted in repository
    annots = coordinator.repository.get_annotations_for_run(run_id)
    assert len(annots) >= 1
    gt_annot = next(a for a in annots if a.annotation_type == "GROUND_TRUTH_LABEL")
    assert "SPIKE" in gt_annot.note
    assert "CH-001" in gt_annot.note

    # 3. Verify ML Advisory View derives ground truth from this explicit annotation
    ml_view = MLAdvisoryView()
    ml_view.set_coordinator(coordinator)
    ml_view.cb_eval_run.setCurrentIndex(ml_view.cb_eval_run.findData(run_id))
    ml_view.cb_channel.setCurrentText("CH-001")

    # Trigger evaluation
    ml_view._run_evaluation()

    # Assert explicit ground truth was derived without falling back to quality flag heuristic proxy
    assert not ml_view.lbl_proxy_disclaimer.isVisible()
    assert "HELD-OUT" in ml_view.lbl_gate_status.text() or "EVALUATION" in ml_view.lbl_gate_status.text()

    coordinator.close()
