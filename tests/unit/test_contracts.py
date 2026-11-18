"""Unit tests for telemetry data contracts (Stage 2)."""

from datetime import datetime, timezone
import pytest
from pydantic import ValidationError

from astra_test.contracts.quality_status import QualityStatus
from astra_test.contracts.measurement import MeasurementRecord, DerivedMeasurementRecord
from astra_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astra_test.contracts.fault import FaultConfig, FaultType


def test_quality_status_bitmask():
    """Verify QualityStatus bitmask behavior and helper methods."""
    nominal = QualityStatus.GOOD
    assert nominal.is_good() is True
    assert nominal.describe() == ["GOOD"]

    defective = QualityStatus.OUT_OF_RANGE | QualityStatus.SPIKE_DETECTED
    assert defective.is_good() is False
    assert "OUT_OF_RANGE" in defective.describe()
    assert "SPIKE_DETECTED" in defective.describe()
    assert defective & QualityStatus.OUT_OF_RANGE


def test_measurement_record_validation():
    """Verify MeasurementRecord contract requires all 14 mandatory fields."""
    now = datetime.now(timezone.utc)
    record = MeasurementRecord(
        run_id="RUN-TEST-001",
        channel_id="CH-001",
        sensor_id="PT-SYNTH-01",
        sequence_number=0,
        source_timestamp=now,
        receive_timestamp=now,
        raw_value=5.0,
        raw_unit="V",
        engineering_value=5000.0,
        engineering_unit="kPa",
        quality_status=0,
        calibration_version="CAL-V1",
        acquisition_source="TEST_SOURCE",
        schema_version="1.0.0",
    )

    assert record.run_id == "RUN-TEST-001"
    assert record.engineering_value == 5000.0
    assert record.quality_status == QualityStatus.GOOD

    # Test immutability (frozen=True)
    with pytest.raises(ValidationError):
        record.raw_value = 10.0


def test_measurement_record_rejects_missing_fields():
    """Verify validation error when mandatory fields are omitted."""
    now = datetime.now(timezone.utc)
    with pytest.raises(ValidationError):
        # Missing channel_id and raw_value
        MeasurementRecord(
            run_id="RUN-TEST-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=0,
            source_timestamp=now,
            receive_timestamp=now,
        )


def test_default_synthetic_channels():
    """Verify the four illustrative synthetic channels from Blueprint Section 05."""
    channels = get_default_synthetic_channels()
    assert len(channels) == 4
    expected_ids = {"CH-001", "CH-002", "CH-003", "CH-004"}
    assert set(channels.keys()) == expected_ids

    for cid, cfg in channels.items():
        assert cfg.is_synthetic is True
        assert cfg.enabled is True
        assert cfg.expected_rate_hz > 0.0
        assert cfg.min_range < cfg.max_range


def test_fault_config_active_window():
    """Verify FaultConfig time-window calculation."""
    fault = FaultConfig(
        fault_id="F-01",
        fault_type=FaultType.SPIKE,
        target_channels=["CH-001"],
        start_time_s=10.0,
        duration_s=2.0,
        parameters={"magnitude": 3000.0},
    )

    assert fault.is_active_at(9.99) is False
    assert fault.is_active_at(10.0) is True
    assert fault.is_active_at(11.0) is True
    assert fault.is_active_at(11.99) is True
    assert fault.is_active_at(12.0) is False
