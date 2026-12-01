"""Unit tests for Ingestion Validation Engine."""

from datetime import datetime, timezone, timedelta
import pytest

from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.validation.validation_engine import ValidationEngine
from astro_test.validation.validation_policy import ValidationPolicy


@pytest.fixture
def channel_config() -> ChannelConfig:
    return ChannelConfig(
        channel_id="CH-001",
        label="Test Channel",
        quantity="Pressure",
        raw_unit="V",
        engineering_unit="kPa",
        expected_rate_hz=100.0,
        min_range=0.0,
        max_range=10000.0,
        sensor_id="PT-01",
    )


@pytest.fixture
def base_record() -> MeasurementRecord:
    now = datetime.now(timezone.utc)
    return MeasurementRecord(
        run_id="RUN-VAL-01",
        channel_id="CH-001",
        sensor_id="PT-01",
        sequence_number=1,
        source_timestamp=now,
        receive_timestamp=now,
        raw_value=5.0,
        raw_unit="V",
        engineering_value=5000.0,
        engineering_unit="kPa",
        quality_status=0,
        calibration_version="CAL-V1",
        acquisition_source="TEST",
    )


def test_validation_nominal_sample(base_record: MeasurementRecord, channel_config: ChannelConfig):
    """Verify nominal sample passes validation without defect flags."""
    validator = ValidationEngine()
    result = validator.validate_record(base_record, channel_config)
    assert result.quality_status == QualityStatus.GOOD
    assert validator.total_ingested == 1
    assert validator.total_valid == 1
    assert validator.total_defective == 0


def test_validation_non_finite(base_record: MeasurementRecord, channel_config: ChannelConfig):
    """Verify NaN and Inf values are flagged NON_FINITE."""
    validator = ValidationEngine()
    nan_record = base_record.model_copy(update={"engineering_value": float("nan")})
    result = validator.validate_record(nan_record, channel_config)
    assert result.quality_status & QualityStatus.NON_FINITE
    assert validator.total_defective == 1


def test_validation_out_of_range(base_record: MeasurementRecord, channel_config: ChannelConfig):
    """Verify samples exceeding min/max limits are flagged OUT_OF_RANGE."""
    validator = ValidationEngine()
    oor_record = base_record.model_copy(update={"engineering_value": 15000.0})  # max is 10000
    result = validator.validate_record(oor_record, channel_config)
    assert result.quality_status & QualityStatus.OUT_OF_RANGE


def test_validation_sequence_continuity(base_record: MeasurementRecord, channel_config: ChannelConfig):
    """Verify sequence duplicate, out-of-order, and missing sequence detection."""
    validator = ValidationEngine()

    # Sample 1: Seq 1
    r1 = base_record.model_copy(update={"sequence_number": 1})
    res1 = validator.validate_record(r1, channel_config)
    assert res1.quality_status == QualityStatus.GOOD

    # Sample 2: Duplicate Seq 1
    r2 = base_record.model_copy(update={"sequence_number": 1})
    res2 = validator.validate_record(r2, channel_config)
    assert res2.quality_status & QualityStatus.DUPLICATE_SEQ

    # Sample 3: Missing sequence gap (jump from 1 to 5)
    r3 = base_record.model_copy(update={"sequence_number": 5})
    res3 = validator.validate_record(r3, channel_config)
    assert res3.quality_status & QualityStatus.MISSING_SEQ

    # Sample 4: Out of order (jump back to 2)
    r4 = base_record.model_copy(update={"sequence_number": 2})
    res4 = validator.validate_record(r4, channel_config)
    assert res4.quality_status & QualityStatus.OUT_OF_ORDER


def test_validation_future_time_skew(base_record: MeasurementRecord, channel_config: ChannelConfig):
    """Verify source timestamp in future is flagged TIME_SKEW_FUTURE."""
    validator = ValidationEngine()
    future_ts = base_record.receive_timestamp + timedelta(seconds=10.0)
    skew_record = base_record.model_copy(update={"source_timestamp": future_ts})
    result = validator.validate_record(skew_record, channel_config)
    assert result.quality_status & QualityStatus.TIME_SKEW_FUTURE


def test_validation_latency_stale_skew(base_record: MeasurementRecord, channel_config: ChannelConfig):
    """Verify transmission latency exceeding policy limit is flagged STALE_DROPOUT."""
    policy = ValidationPolicy(max_latency_seconds=3.0)
    validator = ValidationEngine(policy=policy)
    stale_source_ts = base_record.receive_timestamp - timedelta(seconds=6.0)
    stale_record = base_record.model_copy(update={"source_timestamp": stale_source_ts})
    result = validator.validate_record(stale_record, channel_config)
    assert result.quality_status & QualityStatus.STALE_DROPOUT


def test_validation_quality_flags_synchronization(base_record: MeasurementRecord, channel_config: ChannelConfig):
    """Verify that validated record has quality_flags synchronized with bitmask."""
    from astro_test.contracts.quality_status import QualityFlag
    validator = ValidationEngine()
    oor_record = base_record.model_copy(update={"engineering_value": 99999.0})
    result = validator.validate_record(oor_record, channel_config)
    assert result.quality_status & QualityStatus.OUT_OF_RANGE
    assert QualityFlag.OUT_OF_RANGE in result.quality_flags


def test_validation_flatline_detection(base_record: MeasurementRecord, channel_config: ChannelConfig):
    """Verify consecutive identical samples trigger FLATLINE flag."""
    policy = ValidationPolicy(flatline_window_size=5, flatline_variance_threshold=1e-5)
    validator = ValidationEngine(policy=policy)

    for seq in range(4):
        rec = base_record.model_copy(update={"sequence_number": seq, "engineering_value": 5000.0})
        res = validator.validate_record(rec, channel_config)
        assert (res.quality_status & QualityStatus.FLATLINE) == 0

    # 5th identical sample reaches window threshold
    rec_5 = base_record.model_copy(update={"sequence_number": 4, "engineering_value": 5000.0})
    res_5 = validator.validate_record(rec_5, channel_config)
    assert res_5.quality_status & QualityStatus.FLATLINE


def test_raw_data_immutability(base_record: MeasurementRecord, channel_config: ChannelConfig):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that validation updates quality_status but leaves raw values,
    units, and timestamps completely unmodified.
    """
    validator = ValidationEngine()
    oor_record = base_record.model_copy(update={"engineering_value": 99999.0})
    validated = validator.validate_record(oor_record, channel_config)

    assert validated.raw_value == base_record.raw_value
    assert validated.raw_unit == base_record.raw_unit
    assert validated.source_timestamp == base_record.source_timestamp
    assert validated.receive_timestamp == base_record.receive_timestamp
    assert validated.sequence_number == base_record.sequence_number
    # Only quality status changed
    assert validated.quality_status != base_record.quality_status


def test_validation_unit_notation_equivalence_and_real_mismatch(base_record: MeasurementRecord):
    """Verify equivalent ASCII/Unicode units pass while actual unit mismatches flag MALFORMED."""
    validator = ValidationEngine()
    ch_vib = ChannelConfig(
        channel_id="CH-003",
        label="Vibration",
        quantity="Vibration",
        raw_unit="V",
        engineering_unit="m/s²",
        expected_rate_hz=500.0,
        min_range=-500.0,
        max_range=500.0,
        sensor_id="ACC-03",
    )
    ascii_rec = base_record.model_copy(
        update={
            "channel_id": "CH-003",
            "engineering_value": 12.5,
            "engineering_unit": "m/s2",
        }
    )
    ok_res = validator.validate_record(ascii_rec, ch_vib)
    assert (ok_res.quality_status & QualityStatus.MALFORMED) == 0

    wrong_unit_rec = base_record.model_copy(
        update={
            "channel_id": "CH-003",
            "sequence_number": 2,
            "engineering_value": 12.5,
            "engineering_unit": "bar",
        }
    )
    bad_res = validator.validate_record(wrong_unit_rec, ch_vib)
    assert bad_res.quality_status & QualityStatus.MALFORMED


def test_hotfire_demo_datasets_100_percent_nominal_quality():
    """Verify canonical demo hot-fire CSVs validate cleanly at 100% nominal quality."""
    from pathlib import Path
    from astro_test.acquisition.csv_replay_source import CsvReplaySource
    from astro_test.contracts.channel import get_default_synthetic_channels

    channels = get_default_synthetic_channels()
    for csv_rel in ("sample_data/seven_phase_hotfire_test.csv", "sample_data/hotfire_test_sample.csv"):
        csv_path = Path(csv_rel)
        if not csv_path.exists():
            pytest.skip(f"Demo dataset missing: {csv_rel}")
        src = CsvReplaySource(csv_path, playback_speed=0.0)
        assert src.connect() is True
        ve = ValidationEngine()
        for rec in src._rows:
            ve.validate_record(rec, channels.get(rec.channel_id))
        assert ve.total_ingested > 0
        assert ve.total_valid == ve.total_ingested, f"Defects in {csv_rel}: {ve.channel_defect_counts}"
        src.disconnect()


def test_validation_duplicate_timestamp_warning(base_record: MeasurementRecord, channel_config: ChannelConfig, caplog):
    """Verify duplicate source timestamps on a channel increment duplicate_timestamp_count and log a warning."""
    import logging

    validator = ValidationEngine()
    with caplog.at_level(logging.WARNING, logger="astro_test.validation.validation_engine"):
        validator.validate_record(base_record, channel_config)
        dup_rec = base_record.model_copy(update={"sequence_number": 2, "engineering_value": 51.0})
        validator.validate_record(dup_rec, channel_config)

    assert validator.duplicate_timestamp_count == 1
    assert any("Duplicate timestamp detected" in msg for msg in caplog.messages)

    validator.reset()
    assert validator.duplicate_timestamp_count == 0
