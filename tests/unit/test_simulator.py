"""Unit tests for deterministic synthetic sensor simulator and fault injection (Stage 2)."""

from datetime import datetime, timezone
import pytest

from astra_test.contracts.fault import FaultConfig, FaultType
from astra_test.contracts.quality_status import QualityStatus
from astra_test.simulator.deterministic_simulator import DeterministicSimulator


def test_deterministic_seed_repeatability():
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that two simulator instances initialized with identical seed and settings
    produce 100% bit-for-bit identical measurement sequences.
    """
    sim_a = DeterministicSimulator(run_id="REPLAY-A", seed=42)
    sim_b = DeterministicSimulator(run_id="REPLAY-B", seed=42)

    seq_a = sim_a.generate_sequence(duration_s=2.0, sample_rate_hz=10.0)
    seq_b = sim_b.generate_sequence(duration_s=2.0, sample_rate_hz=10.0)

    assert len(seq_a) == len(seq_b)
    assert len(seq_a) == 80  # 4 channels * 20 steps

    for rec_a, rec_b in zip(seq_a, seq_b):
        assert rec_a.channel_id == rec_b.channel_id
        assert rec_a.sequence_number == rec_b.sequence_number
        assert rec_a.raw_value == rec_b.raw_value
        assert rec_a.engineering_value == rec_b.engineering_value
        assert rec_a.quality_status == rec_b.quality_status


def test_seed_sensitivity():
    """Verify that different random seeds produce distinct stochastic trajectories."""
    sim_1 = DeterministicSimulator(seed=123)
    sim_2 = DeterministicSimulator(seed=999)

    records_1 = sim_1.generate_step(t=0.5)
    records_2 = sim_2.generate_step(t=0.5)

    vals_1 = [r.engineering_value for r in records_1]
    vals_2 = [r.engineering_value for r in records_2]

    assert vals_1 != vals_2


def test_fault_spike_injection():
    """Verify spike injection surges value and sets SPIKE_DETECTED flag."""
    fault = FaultConfig(
        fault_id="F-SPIKE",
        fault_type=FaultType.SPIKE,
        target_channels=["CH-001"],
        start_time_s=1.0,
        duration_s=0.2,
        parameters={"magnitude": 4000.0},
    )
    sim = DeterministicSimulator(faults=[fault], seed=42)

    # Before fault (t=0.5)
    rec_nominal = [r for r in sim.generate_step(t=0.5) if r.channel_id == "CH-001"][0]
    assert rec_nominal.engineering_value < 6000.0
    assert (rec_nominal.quality_status & QualityStatus.SPIKE_DETECTED) == 0

    # During fault (t=1.05)
    rec_fault = [r for r in sim.generate_step(t=1.05) if r.channel_id == "CH-001"][0]
    assert rec_fault.engineering_value > 8000.0
    assert rec_fault.quality_status & QualityStatus.SPIKE_DETECTED


def test_fault_drift_injection():
    """Verify drift injection adds slope * elapsed time."""
    fault = FaultConfig(
        fault_id="F-DRIFT",
        fault_type=FaultType.DRIFT,
        target_channels=["CH-002"],
        start_time_s=1.0,
        duration_s=5.0,
        parameters={"slope": 20.0},  # +20 °C per second
    )
    sim = DeterministicSimulator(faults=[fault], seed=42)

    rec_t1 = [r for r in sim.generate_step(t=2.0) if r.channel_id == "CH-002"][0]
    rec_t2 = [r for r in sim.generate_step(t=4.0) if r.channel_id == "CH-002"][0]

    # At t=4.0 (3s into fault), value should be approx 40 °C higher than at t=2.0 (1s into fault)
    diff = rec_t2.engineering_value - rec_t1.engineering_value
    assert diff > 30.0  # Accounting for baseline noise


def test_fault_flatline_injection():
    """Verify flatline locks value and sets FLATLINE flag."""
    fault = FaultConfig(
        fault_id="F-FLAT",
        fault_type=FaultType.FLATLINE,
        target_channels=["CH-001"],
        start_time_s=1.0,
        duration_s=2.0,
    )
    sim = DeterministicSimulator(faults=[fault], seed=42)

    rec_1 = [r for r in sim.generate_step(t=1.1) if r.channel_id == "CH-001"][0]
    rec_2 = [r for r in sim.generate_step(t=1.5) if r.channel_id == "CH-001"][0]

    assert rec_1.engineering_value == rec_2.engineering_value
    assert rec_1.raw_value == rec_2.raw_value
    assert rec_1.quality_status & QualityStatus.FLATLINE


def test_fault_dropout_injection():
    """Verify dropout drops sample to 0.0 and flags STALE_DROPOUT."""
    fault = FaultConfig(
        fault_id="F-DROP",
        fault_type=FaultType.DROPOUT,
        target_channels=["CH-004"],
        start_time_s=2.0,
        duration_s=1.0,
        parameters={"dropout_value": 0.0},
    )
    sim = DeterministicSimulator(faults=[fault], seed=42)

    rec_drop = [r for r in sim.generate_step(t=2.5) if r.channel_id == "CH-004"][0]
    assert rec_drop.engineering_value == 0.0
    assert rec_drop.quality_status & QualityStatus.STALE_DROPOUT


def test_fault_missing_samples():
    """Verify missing sample fault omits record emission."""
    fault = FaultConfig(
        fault_id="F-MISS",
        fault_type=FaultType.MISSING_SAMPLES,
        target_channels=["CH-003"],
        start_time_s=1.0,
        duration_s=0.5,
    )
    sim = DeterministicSimulator(faults=[fault], seed=42)

    step_records = sim.generate_step(t=1.2)
    chan_ids = [r.channel_id for r in step_records]

    # CH-003 was dropped, only CH-001, CH-002, CH-004 emitted
    assert "CH-003" not in chan_ids
    assert len(step_records) == 3


def test_fault_time_skew():
    """Verify time skew advances source timestamp and sets TIME_SKEW_FUTURE."""
    fault = FaultConfig(
        fault_id="F-SKEW",
        fault_type=FaultType.TIME_SKEW,
        target_channels=["CH-001"],
        start_time_s=1.0,
        duration_s=1.0,
        parameters={"skew_seconds": 10.0},
    )
    start_ts = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    sim = DeterministicSimulator(faults=[fault], seed=42, start_time=start_ts)

    rec = [r for r in sim.generate_step(t=1.5) if r.channel_id == "CH-001"][0]
    # Expected source_ts: 12:00:00 + 1.5s + 10.0s skew = 12:00:11.5
    expected_ts = datetime(2026, 11, 18, 12, 0, 11, 500000, tzinfo=timezone.utc)
    assert rec.source_timestamp == expected_ts
    assert rec.quality_status & QualityStatus.TIME_SKEW_FUTURE
