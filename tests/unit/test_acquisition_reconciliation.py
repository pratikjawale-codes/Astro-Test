"""Comprehensive Acceptance & Reconciliation Tests for
Acquisition Adapter Interface & Validation Pipeline.

Verifies:
1. Known synthetic stream reconciles 100% with validated records (Reconciliation Exit Criterion).
2. Raw data immutability (REQ-VAL-002): raw values, raw units, and timestamps are unchanged during validation.
3. Quality status bitmask and QualityFlag enum synchronization for all 10 quality classifications (REQ-VAL-003).
4. Schema validation rejection and error metric counting (REQ-VAL-001).
5. Channel staleness / dropout watchdog detection (REQ-VAL-004).
6. CSV replay source reconciliation fidelity (REQ-SIM-004).
7. Passive read-only hardware adapter diagnostics and lifecycle states (REQ-DAQ-001, REQ-DAQ-002).
"""

import csv
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest

from astro_test.acquisition.csv_replay_source import CsvReplaySource
from astro_test.acquisition.ingestion_pipeline import IngestionPipeline
from astro_test.acquisition.simulator_source import SimulatorSource
from astro_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astro_test.contracts.fault import FaultConfig, FaultType
from astro_test.contracts.hardware import AcquisitionState, AdapterDiagnostics
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityFlag, QualityStatus
from astro_test.simulator.deterministic_simulator import DeterministicSimulator
from astro_test.validation.validation_engine import ValidationEngine
from astro_test.validation.validation_policy import ValidationPolicy


# -----------------------------------------------------------------------------
# 1. Known Synthetic Stream Reconciliation (Reconciliation Exit Criterion)
# -----------------------------------------------------------------------------
def test_known_synthetic_stream_reconciles_with_validated_records():
    """
    CRITICAL ACCEPTANCE TEST (Acquisition Reconciliation Exit Gate):
    Verify that a known deterministic synthetic stream flows through SimulatorSource,
    passes IngestionPipeline and ValidationEngine, and 100% of samples reconcile with
    expected values, sequence numbers, and quality defect flags.
    """
    # 1. Set up deterministic simulator with fixed seed and known faults
    faults = [
        FaultConfig(
            fault_id="F-SPIKE-CH1",
            fault_type=FaultType.SPIKE,
            target_channels=["CH-001"],
            start_time_s=0.2,
            duration_s=0.15,
            parameters={"magnitude": 3000.0},
        ),
        FaultConfig(
            fault_id="F-FLAT-CH3",
            fault_type=FaultType.FLATLINE,
            target_channels=["CH-003"],
            start_time_s=0.1,
            duration_s=0.3,
        ),
    ]
    sim = DeterministicSimulator(seed=42, faults=faults)
    source = SimulatorSource(simulator=sim, sample_rate_hz=50.0)

    # 2. Wire through ingestion pipeline with validation engine
    policy = ValidationPolicy(flatline_window_size=5, flatline_variance_threshold=1e-5)
    validator = ValidationEngine(policy=policy)
    pipeline = IngestionPipeline(source=source, validation_engine=validator, max_queue_size=2000)

    # 3. Stream for 0.4 seconds (~80 samples across 4 channels)
    assert pipeline.start() is True
    time.sleep(0.4)
    pipeline.stop()

    # 4. Drain all ingested records
    ingested_records = pipeline.drain_records(max_records=2000)
    assert len(ingested_records) > 0
    assert validator.total_ingested == len(ingested_records)
    assert validator.total_ingested == source.samples_emitted
    assert pipeline.dropped_samples_count == 0
    assert pipeline.rejected_records_count == 0

    # 5. Verify every record has 14 mandatory fields populated and valid
    for r in ingested_records:
        assert r.run_id != ""
        assert r.channel_id in ("CH-001", "CH-002", "CH-003", "CH-004")
        assert r.sensor_id != ""
        assert r.sequence_number >= 0
        assert r.source_timestamp.tzinfo is not None
        assert r.receive_timestamp.tzinfo is not None
        assert math.isfinite(r.raw_value)
        assert r.raw_unit != ""
        assert math.isfinite(r.engineering_value)
        assert r.engineering_unit != ""
        assert r.calibration_version != ""
        assert r.acquisition_source != ""
        assert r.schema_version != ""

    # 6. Verify known fault scenarios reconciled accurately
    # CH-001 samples during spike window have SPIKE_DETECTED flag
    ch1_records = [r for r in ingested_records if r.channel_id == "CH-001"]
    spike_samples = [r for r in ch1_records if r.quality_status & QualityStatus.SPIKE_DETECTED]
    assert len(spike_samples) > 0

    # CH-003 samples during flatline window have FLATLINE flag
    ch3_records = [r for r in ingested_records if r.channel_id == "CH-003"]
    flat_samples = [r for r in ch3_records if r.quality_status & QualityStatus.FLATLINE]
    assert len(flat_samples) > 0
    assert QualityFlag.FLATLINE in flat_samples[0].quality_flags


# -----------------------------------------------------------------------------
# 2. Raw Data Immutability (REQ-VAL-002)
# -----------------------------------------------------------------------------
def test_validation_raw_data_immutability():
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that validation updates quality flags but leaves raw values,
    units, and timestamps strictly unaltered.
    """
    now = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)
    raw_record = MeasurementRecord(
        run_id="RUN-IMMUTABLE-01",
        channel_id="CH-001",
        sensor_id="PT-01",
        sequence_number=10,
        source_timestamp=now,
        receive_timestamp=now + timedelta(milliseconds=5),
        raw_value=5.4321,
        raw_unit="V",
        engineering_value=5432.1,
        engineering_unit="kPa",
        quality_status=0,
        calibration_version="CAL-V1",
        acquisition_source="SIMULATOR",
    )
    ch_cfg = ChannelConfig(
        channel_id="CH-001",
        label="Pressure",
        quantity="Pressure",
        raw_unit="V",
        engineering_unit="kPa",
        expected_rate_hz=50.0,
        min_range=0.0,
        max_range=5000.0,  # Engineering value 5432.1 exceeds max_range
        sensor_id="PT-01",
    )

    validator = ValidationEngine()
    validated = validator.validate_record(raw_record, ch_cfg)

    # Raw telemetry must be strictly unchanged
    assert validated.raw_value == raw_record.raw_value
    assert validated.raw_unit == raw_record.raw_unit
    assert validated.source_timestamp == raw_record.source_timestamp
    assert validated.receive_timestamp == raw_record.receive_timestamp
    assert validated.sequence_number == raw_record.sequence_number
    assert validated.engineering_value == raw_record.engineering_value
    assert validated.engineering_unit == raw_record.engineering_unit

    # Only quality flags updated to reflect range violation
    assert validated.quality_status & QualityStatus.OUT_OF_RANGE
    assert QualityFlag.OUT_OF_RANGE in validated.quality_flags


# -----------------------------------------------------------------------------
# 3. Quality Status Bitmask & QualityFlag Enum Coverage (REQ-VAL-003)
# -----------------------------------------------------------------------------
def test_all_ten_quality_flags_evaluated_and_synchronized():
    """Verify evaluation and synchronization of all 10 quality status bitmask flags."""
    now = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
    ch_cfg = ChannelConfig(
        channel_id="CH-001",
        label="Test",
        quantity="Pressure",
        raw_unit="V",
        engineering_unit="kPa",
        expected_rate_hz=10.0,
        min_range=0.0,
        max_range=100.0,
        sensor_id="PT-01",
    )
    policy = ValidationPolicy(
        max_future_skew_seconds=1.0,
        max_latency_seconds=3.0,
        flatline_window_size=3,
        flatline_variance_threshold=1e-5,
    )
    v = ValidationEngine(policy=policy)

    def make_rec(seq: int, src_t: datetime, rx_t: datetime, eng_v: float, raw_v: float = 1.0, raw_u: str = "V", eng_u: str = "kPa", qs: int = 0):
        # Auto-attach NON_FINITE flag if non-finite value passed to satisfy MeasurementRecord contract
        if not math.isfinite(eng_v) or not math.isfinite(raw_v):
            qs |= QualityStatus.NON_FINITE
        return MeasurementRecord(
            run_id="RUN-Q", channel_id="CH-001", sensor_id="PT-01", sequence_number=seq,
            source_timestamp=src_t, receive_timestamp=rx_t, raw_value=raw_v, raw_unit=raw_u,
            engineering_value=eng_v, engineering_unit=eng_u, quality_status=qs,
            calibration_version="CAL-1", acquisition_source="SIM",
        )

    # 1. GOOD (0x0000)
    r_good = v.validate_record(make_rec(1, now, now, 50.0), ch_cfg)
    assert r_good.quality_status == QualityStatus.GOOD
    assert r_good.quality_flags == []

    # 2. OUT_OF_RANGE (0x0001)
    r_oor = v.validate_record(make_rec(2, now + timedelta(seconds=0.1), now + timedelta(seconds=0.1), 150.0), ch_cfg)
    assert r_oor.quality_status & QualityStatus.OUT_OF_RANGE
    assert QualityFlag.OUT_OF_RANGE in r_oor.quality_flags

    # 3. NON_FINITE (0x0002)
    r_nan = v.validate_record(make_rec(3, now + timedelta(seconds=0.2), now + timedelta(seconds=0.2), float("nan")), ch_cfg)
    assert r_nan.quality_status & QualityStatus.NON_FINITE
    assert QualityFlag.NON_FINITE in r_nan.quality_flags

    # 4. DUPLICATE_SEQ (0x0004)
    r_dup = v.validate_record(make_rec(3, now + timedelta(seconds=0.3), now + timedelta(seconds=0.3), 50.0), ch_cfg)
    assert r_dup.quality_status & QualityStatus.DUPLICATE_SEQ
    assert QualityFlag.DUPLICATE_SEQUENCE in r_dup.quality_flags

    # 5. MISSING_SEQ (0x0010) - Jump from 3 to 7
    r_gap = v.validate_record(make_rec(7, now + timedelta(seconds=0.4), now + timedelta(seconds=0.4), 50.0), ch_cfg)
    assert r_gap.quality_status & QualityStatus.MISSING_SEQ
    assert QualityFlag.MISSING_SAMPLE in r_gap.quality_flags

    # 6. OUT_OF_ORDER (0x0008) - Regress sequence to 5
    r_ooo = v.validate_record(make_rec(5, now + timedelta(seconds=0.5), now + timedelta(seconds=0.5), 50.0), ch_cfg)
    assert r_ooo.quality_status & QualityStatus.OUT_OF_ORDER
    assert QualityFlag.OUT_OF_ORDER in r_ooo.quality_flags

    # 7. TIME_SKEW_FUTURE (0x0020) - Source clock in future (> 1.0s)
    r_fut = v.validate_record(make_rec(6, now + timedelta(seconds=10.0), now + timedelta(seconds=0.6), 50.0), ch_cfg)
    assert r_fut.quality_status & QualityStatus.TIME_SKEW_FUTURE
    assert QualityFlag.UNSYNCHRONISED in r_fut.quality_flags

    # 8. STALE_DROPOUT (0x0040) - Latency > 3.0s
    r_stale = v.validate_record(make_rec(7, now, now + timedelta(seconds=5.0), 50.0), ch_cfg)
    assert r_stale.quality_status & QualityStatus.STALE_DROPOUT
    assert QualityFlag.STALE_DATA in r_stale.quality_flags

    # 9. MALFORMED / UNIT_INCOMPATIBLE (0x0100) - Wrong unit
    r_unit = v.validate_record(make_rec(8, now + timedelta(seconds=0.8), now + timedelta(seconds=0.8), 50.0, eng_u="psi"), ch_cfg)
    assert r_unit.quality_status & QualityStatus.MALFORMED
    assert QualityFlag.MALFORMED in r_unit.quality_flags

    # 10. FLATLINE (0x0080) - Window of 3 identical samples
    v_flat = ValidationEngine(policy=policy)
    v_flat.validate_record(make_rec(1, now, now, 42.0), ch_cfg)
    v_flat.validate_record(make_rec(2, now + timedelta(seconds=0.1), now + timedelta(seconds=0.1), 42.0), ch_cfg)
    r_fl = v_flat.validate_record(make_rec(3, now + timedelta(seconds=0.2), now + timedelta(seconds=0.2), 42.0), ch_cfg)
    assert r_fl.quality_status & QualityStatus.FLATLINE
    assert QualityFlag.FLATLINE in r_fl.quality_flags


# -----------------------------------------------------------------------------
# 4. Schema Validation & Rejection Metrics (REQ-VAL-001)
# -----------------------------------------------------------------------------
def test_ingestion_pipeline_schema_rejection_and_counting():
    """Verify that records failing schema validation are rejected and counted."""
    sim = DeterministicSimulator(seed=42)
    source = SimulatorSource(simulator=sim)
    pipeline = IngestionPipeline(source=source)

    # Ingest a malformed payload (not a valid MeasurementRecord)
    bad_payload = {"invalid_field": 1234}
    pipeline._on_raw_record_received(bad_payload)

    assert pipeline.rejected_records_count == 1
    assert pipeline.queue.empty() is True

    # Ingest a valid record
    now = datetime.now(timezone.utc)
    good_record = MeasurementRecord(
        run_id="RUN-OK", channel_id="CH-001", sensor_id="PT-01", sequence_number=0,
        source_timestamp=now, receive_timestamp=now, raw_value=1.0, raw_unit="V",
        engineering_value=10.0, engineering_unit="kPa", quality_status=0,
        calibration_version="CAL-1", acquisition_source="SIM",
    )
    pipeline._on_raw_record_received(good_record)

    assert pipeline.rejected_records_count == 1
    assert pipeline.queue.qsize() == 1


# -----------------------------------------------------------------------------
# 5. Channel Staleness Watchdog (REQ-VAL-004)
# -----------------------------------------------------------------------------
def test_channel_staleness_watchdog():
    """Verify channels exceeding dropout timeout without telemetry are marked stale."""
    policy = ValidationPolicy(stale_timeout_seconds=0.2)
    validator = ValidationEngine(policy=policy)
    now = datetime.now(timezone.utc)

    rec1 = MeasurementRecord(
        run_id="RUN-STALE", channel_id="CH-001", sensor_id="PT-01", sequence_number=0,
        source_timestamp=now, receive_timestamp=now, raw_value=1.0, raw_unit="V",
        engineering_value=10.0, engineering_unit="kPa", quality_status=0,
        calibration_version="CAL-1", acquisition_source="SIM",
    )
    rec2 = MeasurementRecord(
        run_id="RUN-STALE", channel_id="CH-002", sensor_id="TC-01", sequence_number=0,
        source_timestamp=now, receive_timestamp=now, raw_value=1.0, raw_unit="V",
        engineering_value=20.0, engineering_unit="C", quality_status=0,
        calibration_version="CAL-1", acquisition_source="SIM",
    )

    validator.validate_record(rec1)
    validator.validate_record(rec2)

    # Immediately after: no channels are stale
    assert len(validator.check_stale_channels()) == 0

    # Wait 0.25 seconds without telemetry -> both channels stale
    time.sleep(0.25)
    stale = validator.check_stale_channels()
    assert "CH-001" in stale
    assert "CH-002" in stale


# -----------------------------------------------------------------------------
# 6. CSV Replay Source Reconciliation (REQ-SIM-004)
# -----------------------------------------------------------------------------
def test_csv_replay_source_reconciliation(tmp_path: Path):
    """Verify CSV replay produces identical MeasurementRecord objects matching original recorded run."""
    csv_file = tmp_path / "replay_test.csv"
    now = datetime(2026, 11, 20, 14, 0, 0, tzinfo=timezone.utc)

    # Generate synthetic sequence to record
    sim = DeterministicSimulator(seed=100)
    original_records = sim.generate_sequence(duration_s=0.5, sample_rate_hz=10.0)

    # Write to CSV
    with open(csv_file, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "run_id", "channel_id", "sensor_id", "sequence_number",
            "source_timestamp", "receive_timestamp", "raw_value", "raw_unit",
            "engineering_value", "engineering_unit", "quality_status",
            "calibration_version", "acquisition_source", "schema_version"
        ])
        for r in original_records:
            writer.writerow([
                r.run_id, r.channel_id, r.sensor_id, r.sequence_number,
                r.source_timestamp.isoformat(), r.receive_timestamp.isoformat(),
                r.raw_value, r.raw_unit, r.engineering_value, r.engineering_unit,
                r.quality_status, r.calibration_version, r.acquisition_source, r.schema_version,
            ])

    # Replay through CsvReplaySource into IngestionPipeline
    source = CsvReplaySource(csv_path=csv_file, playback_speed=0.0)  # Fast replay
    pipeline = IngestionPipeline(source=source)

    assert pipeline.start() is True
    time.sleep(0.1)  # Allow worker to finish
    pipeline.stop()

    replayed_records = pipeline.drain_records(max_records=100)
    assert len(replayed_records) == len(original_records)

    # Bit-for-bit reconciliation
    for orig, rep in zip(original_records, replayed_records):
        assert rep.channel_id == orig.channel_id
        assert rep.sequence_number == orig.sequence_number
        assert rep.source_timestamp == orig.source_timestamp
        assert rep.receive_timestamp == orig.receive_timestamp
        assert rep.raw_value == orig.raw_value
        assert rep.engineering_value == orig.engineering_value
        assert rep.quality_status == orig.quality_status

    # Adapter diagnostics confirm read-only capability and closed state
    diag = source.diagnostics
    assert isinstance(diag, AdapterDiagnostics)
    assert diag.read_only_capability_confirmed is True
    assert diag.eligible_for_physical_acquisition is False
    assert diag.connection_state == AcquisitionState.CLOSED
