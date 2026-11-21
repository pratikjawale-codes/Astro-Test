"""Unit tests for Stage 5: Deterministic Trigger Engine.

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 8.2).
Validates:
1. REQ-TRIG-001: Pre/post trigger circular ring buffer FIFO eviction and bounded capacity.
2. REQ-TRIG-001: Deterministic rising and falling edge triggers with hysteresis.
3. REQ-TRIG-001: Window enter and window exit boundary triggers.
4. REQ-TRIG-001: Slope (dV/dt) gradient trigger evaluation.
5. REQ-TRIG-001: Pulse width duration trigger evaluation.
6. REQ-TRIG-001: Delta instantaneous step change trigger evaluation.
7. REQ-TRIG-001: Exact sample inclusion boundaries (pre + trigger + post = total).
8. REQ-TRIG-001: Auto-rearm multi-event capture behavior.
9. REQ-TRIG-001: TriggerService SQLite persistence and durable AuditEvent logging.
"""

from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest

from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.contracts.trigger import (
    TriggerCaptureRecord,
    TriggerConfig,
    TriggerRearmMode,
    TriggerState,
    TriggerType,
)
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository
from astra_test.trigger.ring_buffer import CircularRingBuffer
from astra_test.trigger.trigger_engine import TriggerDetector, TriggerEngine
from astra_test.trigger.trigger_service import TriggerService


def _sample(
    seq: int,
    val: float,
    channel_id: str = "CH-001",
    t_offset_s: float = 0.0,
    base_time: datetime | None = None,
) -> MeasurementRecord:
    t0 = base_time or datetime(2026, 11, 21, 12, 0, 0, tzinfo=timezone.utc)
    t = t0 + timedelta(seconds=t_offset_s)
    return MeasurementRecord(
        run_id="RUN-TRIG-TEST",
        channel_id=channel_id,
        sequence_number=seq,
        source_timestamp=t,
        receive_timestamp=t,
        raw_value=val / 10.0,
        raw_unit="V",
        engineering_value=val,
        engineering_unit="bar",
        canonical_value=val * 1e5,
        canonical_unit="Pa",
        quality_status=0,
    )


# ============================================================================
# 1. Circular Ring Buffer FIFO Eviction Tests
# ============================================================================

def test_circular_ring_buffer_fifo_eviction():
    """Verify bounded ring buffer evicts oldest items while preserving chronological sequence."""
    buf = CircularRingBuffer(capacity=5)
    assert buf.capacity == 5
    assert buf.size == 0
    assert buf.is_full is False

    # Append 10 samples (seq 0 to 9)
    for i in range(10):
        buf.append(_sample(seq=i, val=float(i)))

    assert buf.size == 5
    assert buf.is_full is True

    # Snapshot should contain exactly the 5 newest samples (seq 5, 6, 7, 8, 9)
    snap = buf.snapshot()
    assert len(snap) == 5
    assert [s.sequence_number for s in snap] == [5, 6, 7, 8, 9]

    # Verify clear
    buf.clear()
    assert buf.size == 0
    assert buf.is_full is False


# ============================================================================
# 2. Rising & Falling Edge Triggers with Exact Boundaries
# ============================================================================

def test_trigger_edge_rising_with_exact_boundaries():
    """
    Verify rising edge trigger detects threshold crossing and packages exact
    pre-trigger, trigger, and post-trigger sample window boundaries.
    """
    cfg = TriggerConfig(
        trigger_id="TRIG-EDGE-UP-01",
        name="Chamber Pressure Rising Edge > 50 bar",
        source_channel_id="CH-001",
        trigger_type=TriggerType.EDGE_RISING,
        threshold_primary=50.0,
        pre_trigger_samples=3,
        post_trigger_samples=2,
        rearm_mode=TriggerRearmMode.SINGLE,
    )
    detector = TriggerDetector(config=cfg, run_id="RUN-TRIG-01")

    # Feed sequence: 20, 30, 40 (pre-samples), 55 (trigger instant), 60, 65 (post-samples)
    values = [20.0, 30.0, 40.0, 55.0, 60.0, 65.0, 70.0]
    captures = []
    for seq, val in enumerate(values):
        s = _sample(seq=seq, val=val, t_offset_s=seq * 0.01)
        cap = detector.process_sample(s)
        if cap:
            captures.append(cap)

    assert len(captures) == 1
    capture = captures[0]

    assert capture.trigger_type == TriggerType.EDGE_RISING
    assert capture.triggered_channel_id == "CH-001"
    assert capture.trigger_sequence_number == 3
    assert capture.trigger_value == 55.0
    assert capture.pre_trigger_count == 3
    assert capture.post_trigger_count == 2
    assert capture.total_samples == 6  # 3 pre + 1 trigger + 2 post = 6

    # Verify exact boundary sample sequence numbers and values
    sample_seqs = [s.sequence_number for s in capture.samples]
    sample_vals = [s.engineering_value for s in capture.samples]
    assert sample_seqs == [0, 1, 2, 3, 4, 5]
    assert sample_vals == [20.0, 30.0, 40.0, 55.0, 60.0, 65.0]

    # Verify cryptographic hash exists and is reproducible
    assert len(capture.capture_sha256) == 64
    assert capture.capture_sha256 == capture.compute_hash()


def test_trigger_edge_falling_with_hysteresis():
    """Verify falling edge trigger respects hysteresis band."""
    cfg = TriggerConfig(
        trigger_id="TRIG-EDGE-DOWN-01",
        name="Feedline Pressure Falling Edge < 30 bar with 5 bar hysteresis",
        source_channel_id="CH-001",
        trigger_type=TriggerType.EDGE_FALLING,
        threshold_primary=30.0,
        hysteresis=5.0,  # Requires prev >= 35.0 to arm crossing
        pre_trigger_samples=1,
        post_trigger_samples=1,
    )
    detector = TriggerDetector(config=cfg)

    # 1. 32 -> 28: Although below 30, prev=32 was not above (30 + 5 = 35), so no trigger
    assert detector.process_sample(_sample(seq=0, val=32.0, t_offset_s=0.0)) is None
    assert detector.process_sample(_sample(seq=1, val=28.0, t_offset_s=0.01)) is None

    # 2. Reset and feed: 40 (above 35) -> 25 (below 30): MUST TRIGGER!
    detector.reset()
    detector.arm()
    detector.process_sample(_sample(seq=2, val=40.0, t_offset_s=0.02))
    detector.process_sample(_sample(seq=3, val=25.0, t_offset_s=0.03))  # Trigger instant
    cap = detector.process_sample(_sample(seq=4, val=20.0, t_offset_s=0.04))  # Post sample

    assert cap is not None
    assert cap.trigger_type == TriggerType.EDGE_FALLING
    assert cap.trigger_sequence_number == 3
    assert cap.trigger_value == 25.0


# ============================================================================
# 3. Window Enter and Exit Triggers
# ============================================================================

def test_trigger_window_enter_and_exit():
    """Verify window enter and window exit triggers detect band crossings."""
    # Window: [40.0, 60.0]
    enter_cfg = TriggerConfig(
        trigger_id="TRIG-WIN-ENTER",
        name="Enter Operational Window [40, 60]",
        source_channel_id="CH-001",
        trigger_type=TriggerType.WINDOW_ENTER,
        threshold_primary=60.0,
        threshold_secondary=40.0,
        pre_trigger_samples=1,
        post_trigger_samples=0,
    )
    exit_cfg = TriggerConfig(
        trigger_id="TRIG-WIN-EXIT",
        name="Exit Operational Window [40, 60]",
        source_channel_id="CH-001",
        trigger_type=TriggerType.WINDOW_EXIT,
        threshold_primary=60.0,
        threshold_secondary=40.0,
        pre_trigger_samples=1,
        post_trigger_samples=0,
    )

    det_enter = TriggerDetector(config=enter_cfg)
    det_exit = TriggerDetector(config=exit_cfg)

    # 1. Enter Window: 30 (outside) -> 45 (inside window)
    det_enter.process_sample(_sample(seq=0, val=30.0, t_offset_s=0.0))
    cap_enter = det_enter.process_sample(_sample(seq=1, val=45.0, t_offset_s=0.01))
    assert cap_enter is not None
    assert cap_enter.trigger_sequence_number == 1

    # 2. Exit Window: 55 (inside) -> 65 (outside window)
    det_exit.process_sample(_sample(seq=0, val=55.0, t_offset_s=0.0))
    cap_exit = det_exit.process_sample(_sample(seq=1, val=65.0, t_offset_s=0.01))
    assert cap_exit is not None
    assert cap_exit.trigger_sequence_number == 1


# ============================================================================
# 4. Slope (dV/dt) and Delta Step Change Triggers
# ============================================================================

def test_trigger_slope_rate_of_change():
    """Verify slope trigger calculates gradient dV/dt correctly."""
    # Threshold: 500 bar/sec
    cfg = TriggerConfig(
        trigger_id="TRIG-SLOPE-01",
        name="Water Hammer Slope dV/dt >= 500 bar/s",
        source_channel_id="CH-001",
        trigger_type=TriggerType.SLOPE,
        threshold_primary=500.0,
        pre_trigger_samples=1,
        post_trigger_samples=0,
    )
    detector = TriggerDetector(config=cfg)

    # dt = 0.01s. Sample 0: 10.0 bar. Sample 1: 12.0 bar -> dV/dt = 2.0 / 0.01 = 200 bar/s (below 500)
    detector.process_sample(_sample(seq=0, val=10.0, t_offset_s=0.00))
    assert detector.process_sample(_sample(seq=1, val=12.0, t_offset_s=0.01)) is None

    # Sample 2: 20.0 bar -> dV/dt = (20.0 - 12.0) / 0.01 = 800 bar/s (>= 500 bar/s) -> TRIGGERS!
    cap = detector.process_sample(_sample(seq=2, val=20.0, t_offset_s=0.02))
    assert cap is not None
    assert cap.trigger_sequence_number == 2
    assert cap.trigger_value == 20.0


def test_trigger_delta_step_change():
    """Verify delta trigger detects instantaneous steps regardless of dt."""
    cfg = TriggerConfig(
        trigger_id="TRIG-DELTA-01",
        name="Pressure Delta >= 25 bar",
        source_channel_id="CH-001",
        trigger_type=TriggerType.DELTA,
        threshold_primary=25.0,
        pre_trigger_samples=1,
        post_trigger_samples=0,
    )
    detector = TriggerDetector(config=cfg)

    detector.process_sample(_sample(seq=0, val=50.0))
    # Step to 60 (delta = 10 < 25)
    assert detector.process_sample(_sample(seq=1, val=60.0)) is None
    # Step to 90 (delta = 30 >= 25) -> TRIGGERS!
    cap = detector.process_sample(_sample(seq=2, val=90.0))
    assert cap is not None
    assert cap.trigger_sequence_number == 2


# ============================================================================
# 5. Pulse Width Duration Trigger
# ============================================================================

def test_trigger_pulse_width_timing():
    """Verify pulse width trigger requires threshold exceeded for duration >= min_duration."""
    cfg = TriggerConfig(
        trigger_id="TRIG-PULSE-01",
        name="Ignition Pulse >= 0.05s",
        source_channel_id="CH-001",
        trigger_type=TriggerType.PULSE_WIDTH,
        threshold_primary=80.0,
        min_pulse_duration_s=0.05,
        pre_trigger_samples=0,
        post_trigger_samples=0,
    )
    detector = TriggerDetector(config=cfg)

    # 1. Short pulse: 85 bar at t=0.00, drops to 20 bar at t=0.02 -> duration 0.02s < 0.05s -> NO TRIGGER
    detector.process_sample(_sample(seq=0, val=20.0, t_offset_s=0.00))
    detector.process_sample(_sample(seq=1, val=85.0, t_offset_s=0.01))
    detector.process_sample(_sample(seq=2, val=20.0, t_offset_s=0.02))
    assert detector.state == TriggerState.ARMED

    # 2. Sustained pulse: 85 bar at t=0.10, 86 bar at t=0.16 -> duration 0.06s >= 0.05s -> TRIGGERS!
    detector.process_sample(_sample(seq=3, val=85.0, t_offset_s=0.10))
    cap = detector.process_sample(_sample(seq=4, val=86.0, t_offset_s=0.16))
    assert cap is not None
    assert cap.trigger_sequence_number == 4


# ============================================================================
# 6. Auto-Rearm Multi-Event Capture Tests
# ============================================================================

def test_trigger_auto_rearm_multiple_captures():
    """Verify AUTO_REARM automatically resets and catches repeated trigger events."""
    cfg = TriggerConfig(
        trigger_id="TRIG-MULTI-01",
        name="Continuous Cycle Monitor > 70 bar",
        source_channel_id="CH-001",
        trigger_type=TriggerType.EDGE_RISING,
        threshold_primary=70.0,
        pre_trigger_samples=1,
        post_trigger_samples=1,
        rearm_mode=TriggerRearmMode.AUTO_REARM,
    )
    engine = TriggerEngine(run_id="RUN-MULTI", configs=[cfg])

    captured: list[TriggerCaptureRecord] = []
    engine.on_capture_completed = captured.append

    # Cycle 1: 50 -> 75 (trigger) -> 80 (post sample)
    engine.process_sample(_sample(seq=0, val=50.0, t_offset_s=0.0))
    engine.process_sample(_sample(seq=1, val=75.0, t_offset_s=0.01))
    engine.process_sample(_sample(seq=2, val=80.0, t_offset_s=0.02))
    assert len(captured) == 1
    assert captured[0].trigger_sequence_number == 1

    # Cycle 2: 40 -> 72 (trigger) -> 74 (post sample)
    engine.process_sample(_sample(seq=3, val=40.0, t_offset_s=0.03))
    engine.process_sample(_sample(seq=4, val=72.0, t_offset_s=0.04))
    engine.process_sample(_sample(seq=5, val=74.0, t_offset_s=0.05))
    assert len(captured) == 2
    assert captured[1].trigger_sequence_number == 4


# ============================================================================
# 7. TriggerService SQLite Persistence and Audit Logging
# ============================================================================

def test_trigger_service_persistence_and_audit(tmp_path: Path):
    """Verify TriggerService coordinates capture persistence and logs durable audit events."""
    db_file = tmp_path / "trigger_persistence_test.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=db_mgr)

    run_id = "RUN-TRIG-SVC-01"
    run = TestRunRecord(
        run_id=run_id,
        name="Trigger Service Test",
        operator="Test Engineer",
        status=RunState.RUNNING,
    )
    repo.create_run(run)

    events_fired = []
    service = TriggerService(
        repository=repo,
        run_id=run_id,
        on_capture_event=events_fired.append,
    )

    cfg = TriggerConfig(
        trigger_id="TRIG-VALVE-SEAT",
        name="Valve Seating Spike > 90 bar",
        source_channel_id="CH-001",
        trigger_type=TriggerType.EDGE_RISING,
        threshold_primary=90.0,
        pre_trigger_samples=2,
        post_trigger_samples=1,
    )
    service.add_trigger(cfg)

    # Feed telemetry
    service.process_sample(_sample(seq=0, val=30.0, t_offset_s=0.0))
    service.process_sample(_sample(seq=1, val=40.0, t_offset_s=0.01))
    service.process_sample(_sample(seq=2, val=95.0, t_offset_s=0.02))  # Trigger instant
    service.process_sample(_sample(seq=3, val=80.0, t_offset_s=0.03))  # Post sample

    assert len(events_fired) == 1
    cap = events_fired[0]
    assert cap.trigger_id == "TRIG-VALVE-SEAT"
    assert cap.total_samples == 4  # 2 pre + 1 trig + 1 post

    # Verify capture persisted in SQLite trigger_captures table
    db_captures = repo.get_trigger_captures(run_id)
    assert len(db_captures) == 1
    assert db_captures[0].capture_id == cap.capture_id
    assert db_captures[0].capture_sha256 == cap.capture_sha256
    assert db_captures[0].total_samples == 4

    # Verify durable AuditEvent was recorded in audit_log
    audit_logs = repo.get_audit_logs_for_run(run_id=run_id)
    trigger_audits = [a for a in audit_logs if a.action == "TRIGGER_FIRED"]
    assert len(trigger_audits) == 1
    assert "TRIG-VALVE-SEAT" in trigger_audits[0].reason

    db_mgr.close()
