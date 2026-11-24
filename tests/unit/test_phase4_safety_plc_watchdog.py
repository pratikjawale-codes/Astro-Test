"""Unit and integration test suite for Phase 4: Safety Watchdog & External Hardware PLC Interface.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 7).
Requirements:
- REQ-SAFE-001: Passive Supervisory Only, Zero Actuator Authority, Safety PLC Watchdog Heartbeat & Physical E-Stop
- REQ-SAFE-002: Advisory-Only Data Acquisition Boundary & Supervisory Redline Latency < 5ms
"""

from datetime import datetime, timezone
from pathlib import Path
import time
import pytest

from astro_test.alarms.alarm_engine import AlarmEngine
from astro_test.contracts.alarm_rule import get_default_alarm_rules
from astro_test.contracts.measurement import MeasurementRecord, QualityStatus
from astro_test.contracts.run import RunState
from astro_test.safety import (
    EmergencyStopMonitor,
    EStopDigitalSource,
    EStopState,
    HeartbeatHealthFlags,
    MockEStopRelaySource,
    NegativeControlEnforcer,
    PlcHeartbeatEmitter,
    PlcHeartbeatPacket,
    RedlineSafetyValidator,
    SafetyPlcWatchdog,
)
from astro_test.ui.telemetry_coordinator import TelemetryCoordinator


def test_plc_heartbeat_packet_binary_serialization():
    """Verify 60-byte deterministic binary packet packing, unpacking and CRC32 verification."""
    seq = 42
    ts_us = int(time.time() * 1_000_000)
    flags = int(HeartbeatHealthFlags.ALL_HEALTHY)
    run_id = "RUN-HOTFIRE-77"

    pkt = PlcHeartbeatPacket(sequence=seq, timestamp_us=ts_us, health_flags=flags, run_id=run_id)
    raw = pkt.pack()

    assert len(raw) == 60
    assert raw[:8] == b"ASTRO_HB"

    # Unpack valid packet
    unpacked = PlcHeartbeatPacket.unpack(raw)
    assert unpacked.sequence == seq
    assert unpacked.timestamp_us == ts_us
    assert unpacked.health_flags == flags
    assert unpacked.run_id == run_id

    # Test CRC corruption rejection
    corrupted = bytearray(raw)
    corrupted[10] ^= 0xFF
    with pytest.raises(ValueError, match="CRC32 mismatch"):
        PlcHeartbeatPacket.unpack(bytes(corrupted))

    # Test wrong packet length
    with pytest.raises(ValueError, match="Invalid packet size"):
        PlcHeartbeatPacket.unpack(raw[:50])


def test_plc_heartbeat_emitter_and_watchdog_timeout():
    """Verify UDP heartbeat streaming at 20Hz and autonomous fail-safe abort when interrupted > 200ms."""
    port = 56123
    abort_events: list[str] = []

    watchdog = SafetyPlcWatchdog(
        bind_host="127.0.0.1",
        bind_port=port,
        timeout_ms=150.0,  # 150ms timeout for rapid deterministic unit test
        on_abort_callback=lambda reason: abort_events.append(reason),
    )
    emitter = PlcHeartbeatEmitter(
        target_host="127.0.0.1",
        target_port=port,
        rate_hz=20.0,
    )

    try:
        watchdog.start()
        emitter.start()

        # Let heartbeat flow for 120ms
        time.sleep(0.12)
        assert watchdog.packets_received >= 2
        assert watchdog.abort_tripped is False
        assert len(abort_events) == 0

        # Simulate AstroBase crash / stall: stop emitter
        emitter.stop()

        # Wait past 150ms timeout
        time.sleep(0.20)
        assert watchdog.abort_tripped is True
        assert len(abort_events) == 1
        assert "PLC WATCHDOG TIMEOUT" in watchdog.abort_reason
    finally:
        emitter.stop()
        watchdog.stop()


def test_estop_physical_relay_interlock_logic():
    """Verify DIN-rail relay loop transitions between HEALTHY_CLOSED and TRIPPED_OPEN."""
    source = MockEStopRelaySource(initially_closed=True)
    trip_notifications: list[str] = []
    reset_count = 0

    def on_trip(msg: str):
        trip_notifications.append(msg)

    def on_reset():
        nonlocal reset_count
        reset_count += 1

    monitor = EmergencyStopMonitor(
        source=source,
        poll_interval_s=0.01,
        on_estop_tripped=on_trip,
        on_estop_reset=on_reset,
    )

    # Initial state: 24V loop healthy
    state = monitor.poll_once()
    assert state == EStopState.HEALTHY_CLOSED
    assert monitor.is_safe_to_operate is True

    # Physical button press: loop opens, voltage drops to 0V
    source.trip()
    state = monitor.poll_once()
    assert state == EStopState.TRIPPED_OPEN
    assert monitor.is_safe_to_operate is False
    assert len(trip_notifications) == 1
    assert "EMERGENCY STOP TRIPPED" in trip_notifications[0]

    # Twist-release reset: loop closes, voltage returns to 24V
    source.reset()
    state = monitor.poll_once()
    assert state == EStopState.HEALTHY_CLOSED
    assert monitor.is_safe_to_operate is True
    assert reset_count == 1


def test_telemetry_coordinator_estop_interlock_enforcement(tmp_path: Path):
    """Verify TelemetryCoordinator blocks run start and aborts active run upon physical E-stop trip."""
    db_path = tmp_path / "coord_safety.db"
    coord = TelemetryCoordinator(db_path=db_path)

    try:
        # 1. Trip E-stop before start
        coord.estop_source.trip()
        coord.estop_monitor.poll_once()
        assert not coord.estop_monitor.is_safe_to_operate

        # Attempting start_new_run while E-stop is tripped must be blocked
        with pytest.raises(RuntimeError, match="Physical E-Stop loop is TRIPPED"):
            coord.start_new_run(run_name="Illegal Run")

        # 2. Reset E-stop and start run cleanly
        coord.estop_source.reset()
        coord.estop_monitor.poll_once()
        assert coord.estop_monitor.is_safe_to_operate

        run_id = coord.start_new_run(run_name="Supervised Hotfire")
        assert coord._active_run is not None
        assert coord._active_run.status == RunState.RUNNING

        # 3. Simulate mid-fire physical E-stop trip
        coord.estop_source.trip()
        coord.estop_monitor.poll_once()

        # Run must be halted automatically
        assert coord._active_run.status in (RunState.COMPLETED, RunState.ABORTED)

        # Audit log must contain the ESTOP_ACTIVATION events (both pre-run and in-run)
        events = coord.repository.get_audit_logs()
        estop_audit = [e for e in events if e.action == "ESTOP_ACTIVATION"]
        assert len(estop_audit) == 2
        run_estop = [e for e in estop_audit if e.object_id == run_id]
        assert len(run_estop) == 1
        assert run_estop[0].object_type == "SAFETY"
    finally:
        coord.close()


def test_req_safe_001_negative_control_enforcement():
    """Verify REQ-SAFE-001 negative control boundary: zero actuator authority, strictly read-only."""
    # 1. Negative control auditor rejects prohibited actuator methods
    class RogueActuatorController:
        def open_valve(self): pass
        def fire_igniter(self): pass

    rogue = RogueActuatorController()
    violations = NegativeControlEnforcer.audit_object_safety(rogue)
    assert "open_valve" in violations
    assert "fire_igniter" in violations

    with pytest.raises(PermissionError, match="REQ-SAFE-001 SAFETY VIOLATION"):
        NegativeControlEnforcer.assert_zero_actuator_authority(rogue)

    # 2. Output channel types strictly prohibited
    with pytest.raises(PermissionError, match="Output channels are strictly forbidden"):
        NegativeControlEnforcer.assert_channel_read_only("ANALOG_OUTPUT")

    with pytest.raises(PermissionError, match="Output channels are strictly forbidden"):
        NegativeControlEnforcer.assert_channel_read_only("DO")

    # 3. Passive input channel types allowed
    NegativeControlEnforcer.assert_channel_read_only("AI")
    NegativeControlEnforcer.assert_channel_read_only("DI")


def test_supervisory_redline_alert_latency():
    """Verify supervisory redline threshold evaluations occur within < 5ms of sample arrival."""
    engine = AlarmEngine(rules=get_default_alarm_rules())
    engine.reset(run_id="RUN-REDLINE-LATENCY")

    now = datetime.now(timezone.utc)
    sample = MeasurementRecord(
        run_id="RUN-REDLINE-LATENCY",
        channel_id="CH-001",
        sensor_id="PT-01",
        sequence_number=1,
        source_timestamp=now,
        receive_timestamp=now,
        raw_value=9.5,
        raw_unit="V",
        engineering_value=95.0,  # exceeds nominal max 70 bar
        engineering_unit="bar",
        canonical_value=95.0,
        canonical_unit="bar",
        quality_status=QualityStatus(0),
        calibration_version="1.0",
        acquisition_source="SIM",
        schema_version="2.0.0",
    )

    metrics = RedlineSafetyValidator.measure_evaluation_latency(engine, sample, iterations=100)

    assert metrics["within_5ms_budget"] is True
    assert metrics["p95_ms"] < 5.0
    assert metrics["mean_ms"] < 1.0  # Typically < 0.05 ms

    rule_audit = RedlineSafetyValidator.audit_redline_rules(engine)
    assert rule_audit["has_critical_redlines"] is True
    assert rule_audit["critical_redlines"] >= 1
