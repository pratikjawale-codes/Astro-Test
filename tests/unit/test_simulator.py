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
    produce 100% bit-for-bit identical measurement sequences, including timestamps and IDs.
    """
    fixed_epoch = datetime(2026, 11, 19, 12, 0, 0, tzinfo=timezone.utc)
    sim_a = DeterministicSimulator(run_id="REPLAY-FIXED", seed=42, start_time=fixed_epoch)
    sim_b = DeterministicSimulator(run_id="REPLAY-FIXED", seed=42, start_time=fixed_epoch)

    seq_a = sim_a.generate_sequence(duration_s=2.0, sample_rate_hz=10.0)
    seq_b = sim_b.generate_sequence(duration_s=2.0, sample_rate_hz=10.0)

    assert len(seq_a) == len(seq_b)
    assert len(seq_a) == 80  # 4 channels * 20 steps

    for rec_a, rec_b in zip(seq_a, seq_b):
        assert rec_a.measurement_id == rec_b.measurement_id
        assert rec_a.channel_id == rec_b.channel_id
        assert rec_a.sequence_number == rec_b.sequence_number
        assert rec_a.source_timestamp == rec_b.source_timestamp
        assert rec_a.receive_timestamp == rec_b.receive_timestamp
        assert rec_a.raw_value == rec_b.raw_value
        assert rec_a.engineering_value == rec_b.engineering_value
        assert rec_a.quality_status == rec_b.quality_status
        assert rec_a.quality_flags == rec_b.quality_flags
        assert rec_a == rec_b

    # Also verify default initialization (no start_time passed) is fully deterministic
    sim_def_a = DeterministicSimulator(run_id="DEF-01", seed=100)
    sim_def_b = DeterministicSimulator(run_id="DEF-01", seed=100)
    def_a = sim_def_a.generate_sequence(duration_s=1.0, sample_rate_hz=10.0)
    def_b = sim_def_b.generate_sequence(duration_s=1.0, sample_rate_hz=10.0)
    assert def_a == def_b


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


def test_fault_delayed_samples_holds_and_bursts():
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that DELAYED_SAMPLES fault holds samples in an internal buffer during
    the delay interval and emits them later as a burst delivery once the delay elapses.
    """
    delay_fault = FaultConfig(
        fault_id="F-DELAY",
        fault_type=FaultType.DELAYED_SAMPLES,
        target_channels=["CH-001"],
        start_time_s=1.0,
        duration_s=0.2,
        parameters={"delay_seconds": 0.5},
    )
    start_ts = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    sim = DeterministicSimulator(faults=[delay_fault], seed=42, start_time=start_ts)

    # 1. Before fault (t=0.5): All 4 channels emitted normally
    recs_pre = sim.generate_step(t=0.5)
    assert len(recs_pre) == 4
    ch1_pre = [r for r in recs_pre if r.channel_id == "CH-001"][0]
    assert ch1_pre.source_timestamp == ch1_pre.receive_timestamp

    # 2. At t=1.05 (during delay fault): CH-001 sample is held back in buffer, not emitted!
    recs_hold = sim.generate_step(t=1.05)
    ch1_hold = [r for r in recs_hold if r.channel_id == "CH-001"]
    assert len(ch1_hold) == 0  # Held back!
    assert len(recs_hold) == 3  # Only CH-002, CH-003, CH-004

    # 3. At t=1.15 (still during fault window 1.0 to 1.2, before release time 1.05+0.5=1.55): CH-001 still held
    recs_hold2 = sim.generate_step(t=1.15)
    assert len([r for r in recs_hold2 if r.channel_id == "CH-001"]) == 0

    # 4. At t=1.6 (release time 1.55 has elapsed): Delayed sample is released in burst delivery!
    recs_burst = sim.generate_step(t=1.6)
    ch1_burst = [r for r in recs_burst if r.channel_id == "CH-001"]
    # Should include current nominal sample (t=1.6) PLUS previously held delayed samples
    assert len(ch1_burst) >= 2
    # Find the held sample that was delayed
    delayed_items = [r for r in ch1_burst if (r.receive_timestamp - r.source_timestamp).total_seconds() >= 0.49]
    assert len(delayed_items) >= 1
    delayed_item = delayed_items[0]
    assert delayed_items[0].sequence_number < ch1_burst[0].sequence_number


def test_generate_sequence_delayed_samples_drained():
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that when a DELAYED_SAMPLES fault schedules delivery past the end of
    a finite sequence, generate_sequence(drain_pending=True) automatically drains
    and appends all buffered delayed samples so none are silently lost.
    """
    # 1.0s sequence with 10 Hz (10 steps: t=0.0 to 0.9s).
    # Fault triggers at t=0.8s with delay=0.5s -> scheduled release at t=1.3s (beyond sequence end!).
    late_delay_fault = FaultConfig(
        fault_id="F-LATE-DELAY",
        fault_type=FaultType.DELAYED_SAMPLES,
        target_channels=["CH-001"],
        start_time_s=0.75,
        duration_s=0.2,
        parameters={"delay_seconds": 0.5},
    )
    start_ts = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    sim = DeterministicSimulator(faults=[late_delay_fault], seed=42, start_time=start_ts)

    # Generate sequence with default drain_pending=True
    seq = sim.generate_sequence(duration_s=1.0, sample_rate_hz=10.0, drain_pending=True)

    # Verify buffer is completely drained
    assert sim.pending_delayed_count == 0
    assert sim.has_pending_delayed is False

    # Verify total samples: 4 channels * 10 steps = 40 samples expected
    # The delayed CH-001 sample at t=0.8s MUST be included in the sequence output!
    assert len(seq) == 40
    ch1_samples = [r for r in seq if r.channel_id == "CH-001"]
    assert len(ch1_samples) == 10

    # Verify the delayed samples have receive_timestamp shifted by 0.5s
    # Steps at t=0.8s and t=0.9s fell within [0.75, 0.95] fault window, so 2 samples were delayed
    delayed_samples = [r for r in ch1_samples if (r.receive_timestamp - r.source_timestamp).total_seconds() >= 0.49]
    assert len(delayed_samples) == 2
    for s in delayed_samples:
        assert s.channel_id == "CH-001"


def test_generate_sequence_undrained_preserves_pending_status():
    """
    Verify that with drain_pending=False, samples delayed past the sequence end
    remain in the buffer, pending_delayed_count accurately reflects them, and
    drain_delayed_samples() retrieves them on demand.
    """
    late_delay_fault = FaultConfig(
        fault_id="F-LATE-DELAY",
        fault_type=FaultType.DELAYED_SAMPLES,
        target_channels=["CH-001"],
        start_time_s=0.75,
        duration_s=0.2,
        parameters={"delay_seconds": 0.5},
    )
    start_ts = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    sim = DeterministicSimulator(faults=[late_delay_fault], seed=42, start_time=start_ts)

    # Generate without auto-drain
    seq = sim.generate_sequence(duration_s=1.0, sample_rate_hz=10.0, drain_pending=False)

    # 2 samples are held back in buffer (at t=0.8 and t=0.9)
    assert sim.pending_delayed_count == 2
    assert sim.has_pending_delayed is True
    assert len(seq) == 38  # 40 - 2 held

    # Manually drain
    drained = sim.drain_delayed_samples()
    assert len(drained) == 2
    for item in drained:
        assert item.channel_id == "CH-001"
    assert sim.pending_delayed_count == 0
    assert sim.has_pending_delayed is False
