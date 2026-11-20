"""
Stage 6 Verification & Acceptance Test Suite: Advisory Alarm & Event Management Engine.

Verifies:
- REQ-ALM-001: Deterministic evaluation of High/Low Threshold, Rate of Change (ROC),
               Sensor Flatline, and Channel Dropout watchdog rules.
- REQ-ALM-002: Persistence timing (spike rejection) and hysteresis deadband (anti-chatter).
               Non-finite (NaN/Inf) robustness to prevent premature alarm clearance.
- REQ-ALM-003: Strict 4-stage lifecycle (ACTIVE -> ACKNOWLEDGED -> CLEARED -> REVIEWED),
               transition validations, mandatory operator/reviewer identity and remarks.
- NFR-005: Audit log persistence for run lifecycle, alarm acknowledgements, and reviews.
"""

import math
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication

from astra_test.alarms.alarm_engine import AlarmEngine
from astra_test.contracts.alarm_rule import AlarmRule, AlarmRuleType, get_default_alarm_rules
from astra_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.quality_status import QualityFlag, QualityStatus
from astra_test.contracts.run import RunState
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository
from astra_test.ui.telemetry_coordinator import TelemetryCoordinator


def _create_sample(
    channel_id: str,
    val: float,
    ts: datetime,
    seq: int = 1,
    run_id: str = "RUN-STAGE6-01",
) -> MeasurementRecord:
    """Helper creating a valid MeasurementRecord fixture."""
    is_finite = math.isfinite(val)
    quality = QualityStatus.GOOD if is_finite else QualityStatus.NON_FINITE
    quality_flags = [] if is_finite else [QualityFlag.NON_FINITE]
    return MeasurementRecord(
        run_id=run_id,
        channel_id=channel_id,
        sensor_id=f"PT-{channel_id}",
        sequence_number=seq,
        source_timestamp=ts,
        receive_timestamp=ts,
        raw_value=val / 1000.0 if is_finite else val,
        raw_unit="V",
        engineering_value=val,
        engineering_unit="kPa" if "001" in channel_id else "°C",
        quality_status=quality,
        quality_flags=quality_flags,
        calibration_version="CAL-V1",
        acquisition_source="SIMULATOR",
    )


def test_stage6_high_threshold_persistence_and_spike_rejection():
    """
    REQ-ALM-001, REQ-ALM-002: Verify that transient spikes (< persistence) are rejected,
    and sustained violations (>= persistence) trigger an ACTIVE alarm.
    """
    rule = AlarmRule(
        rule_id="RULE-CH001-TEST-HIGH",
        channel_id="CH-001",
        rule_type=AlarmRuleType.THRESHOLD_HIGH,
        severity=EventSeverity.CRITICAL,
        threshold_value=7500.0,
        persistence_seconds=0.2,  # 200 ms
        hysteresis_value=200.0,
    )
    engine = AlarmEngine(rules=[rule], run_id="RUN-STAGE6-01")
    t0 = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Nominal telemetry (5000 kPa)
    trig, clr = engine.evaluate_measurement(_create_sample("CH-001", 5000.0, t0, 1))
    assert len(trig) == 0 and len(clr) == 0
    assert len(engine.active_events) == 0

    # 2. Transient noise spike (8000 kPa for 50ms < 200ms)
    t_spike = t0 + timedelta(milliseconds=50)
    trig, _ = engine.evaluate_measurement(_create_sample("CH-001", 8000.0, t_spike, 2))
    assert len(trig) == 0, "Spike shorter than persistence duration must not trigger alarm"

    # Spike returns nominal
    t_rec = t0 + timedelta(milliseconds=100)
    trig, _ = engine.evaluate_measurement(_create_sample("CH-001", 5000.0, t_rec, 3))
    assert len(trig) == 0 and len(engine.active_events) == 0

    # 3. Sustained excursion (8000 kPa >= 200ms)
    t_excursion = t0 + timedelta(milliseconds=200)
    # Sample at t=0ms of excursion
    trig, _ = engine.evaluate_measurement(_create_sample("CH-001", 7800.0, t_excursion, 4))
    assert len(trig) == 0

    # Sample at t=100ms (< 200ms)
    trig, _ = engine.evaluate_measurement(_create_sample("CH-001", 7900.0, t_excursion + timedelta(milliseconds=100), 5))
    assert len(trig) == 0

    # Sample at t=210ms (>= 200ms -> Trigger!)
    trig, _ = engine.evaluate_measurement(_create_sample("CH-001", 8100.0, t_excursion + timedelta(milliseconds=210), 6))
    assert len(trig) == 1
    evt = trig[0]
    assert evt.lifecycle_status == EventLifecycleState.ACTIVE
    assert evt.severity == EventSeverity.CRITICAL
    assert evt.observed_value == 8100.0
    assert evt.configured_limit == 7500.0
    assert len(engine.active_events) == 1


def test_stage6_hysteresis_deadband_anti_chatter():
    """
    REQ-ALM-002: Verify hysteresis deadband prevents alarm chattering.
    Value must cross strictly below (threshold - hysteresis) before clearing.
    """
    rule = AlarmRule(
        rule_id="RULE-CH001-HYST",
        channel_id="CH-001",
        rule_type=AlarmRuleType.THRESHOLD_HIGH,
        severity=EventSeverity.WARNING,
        threshold_value=7000.0,
        persistence_seconds=0.0,
        hysteresis_value=300.0,  # Must drop <= 6700.0 to clear
    )
    engine = AlarmEngine(rules=[rule], run_id="RUN-STAGE6-01")
    t0 = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Trigger alarm (7200 > 7000)
    trig, _ = engine.evaluate_measurement(_create_sample("CH-001", 7200.0, t0, 1))
    assert len(trig) == 1
    assert len(engine.active_events) == 1

    # 2. Drops below threshold to 6900 (< 7000, but > 6700 deadband)
    _, clr = engine.evaluate_measurement(_create_sample("CH-001", 6900.0, t0 + timedelta(milliseconds=20), 2))
    assert len(clr) == 0, "Alarm must not clear inside hysteresis deadband"
    assert len(engine.active_events) == 1

    # 3. Oscillates back to 7050 (> 7000)
    trig2, clr2 = engine.evaluate_measurement(_create_sample("CH-001", 7050.0, t0 + timedelta(milliseconds=40), 3))
    assert len(trig2) == 0 and len(clr2) == 0, "No duplicate trigger chatter while already active"

    # 4. Drops cleanly to 6650 (<= 6700 -> Cleared!)
    t_clear = t0 + timedelta(milliseconds=60)
    _, clr3 = engine.evaluate_measurement(_create_sample("CH-001", 6650.0, t_clear, 4))
    assert len(clr3) == 1
    assert clr3[0].lifecycle_status == EventLifecycleState.CLEARED
    assert clr3[0].cleared_timestamp == t_clear
    assert len(engine.active_events) == 0
    assert len(engine.cleared_events) == 1


def test_stage6_non_finite_sample_protection():
    """
    REQ-ALM-002: Verify that non-finite samples (NaN / Inf) do NOT falsely clear an active alarm.
    A corrupted sample cannot prove that physical conditions have safely normalized.
    """
    rule = AlarmRule(
        rule_id="RULE-CH001-FINITE-GUARD",
        channel_id="CH-001",
        rule_type=AlarmRuleType.THRESHOLD_HIGH,
        severity=EventSeverity.CRITICAL,
        threshold_value=7000.0,
        persistence_seconds=0.0,
        hysteresis_value=200.0,
    )
    engine = AlarmEngine(rules=[rule], run_id="RUN-STAGE6-01")
    t0 = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    # Trigger alarm (7500 > 7000)
    trig, _ = engine.evaluate_measurement(_create_sample("CH-001", 7500.0, t0, 1))
    assert len(trig) == 1
    assert len(engine.active_events) == 1

    # Receive NaN sample (e.g. ADC dropout or sensor defect)
    _, clr_nan = engine.evaluate_measurement(_create_sample("CH-001", float("nan"), t0 + timedelta(milliseconds=20), 2))
    assert len(clr_nan) == 0, "NaN sample must NEVER clear an active critical alarm"
    assert len(engine.active_events) == 1

    # Receive +Infinity sample
    _, clr_inf = engine.evaluate_measurement(_create_sample("CH-001", float("inf"), t0 + timedelta(milliseconds=40), 3))
    assert len(clr_inf) == 0, "Infinity sample must not clear active alarm"
    assert len(engine.active_events) == 1

    # Receive valid nominal sample below deadband (6500 <= 6800) -> Valid Clear!
    _, clr_valid = engine.evaluate_measurement(_create_sample("CH-001", 6500.0, t0 + timedelta(milliseconds=60), 4))
    assert len(clr_valid) == 1
    assert clr_valid[0].lifecycle_status == EventLifecycleState.CLEARED
    assert len(engine.active_events) == 0


def test_stage6_rate_of_change_alarm_and_sliding_window():
    """
    REQ-ALM-001: Verify Rate-of-Change (ROC_HIGH) detection over sliding window.
    """
    rule = AlarmRule(
        rule_id="RULE-ROC-TEST",
        channel_id="CH-001",
        rule_type=AlarmRuleType.ROC_HIGH,
        severity=EventSeverity.WARNING,
        threshold_value=2500.0,  # 2500 kPa/s
        persistence_seconds=0.0,
        hysteresis_value=300.0,
        window_seconds=0.5,
    )
    engine = AlarmEngine(rules=[rule], run_id="RUN-STAGE6-01")
    t0 = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    # Initial sample: 5000 kPa
    engine.evaluate_measurement(_create_sample("CH-001", 5000.0, t0, 1))

    # Slow ramp: +100 kPa over 0.1s -> ROC = 1000 kPa/s (< 2500)
    trig, _ = engine.evaluate_measurement(_create_sample("CH-001", 5100.0, t0 + timedelta(seconds=0.1), 2))
    assert len(trig) == 0

    # Rapid pressure surge: from 5100 to 5700 over 0.1s -> ROC = 6000 kPa/s (> 2500!)
    trig, _ = engine.evaluate_measurement(_create_sample("CH-001", 5700.0, t0 + timedelta(seconds=0.2), 3))
    assert len(trig) == 1
    assert trig[0].event_type == AlarmRuleType.ROC_HIGH.value
    assert trig[0].observed_value == 5700.0

    # Surge abates: steady at 5705 over next 0.4s -> ROC drops below (2500 - 300) = 2200
    _, clr = engine.evaluate_measurement(_create_sample("CH-001", 5705.0, t0 + timedelta(seconds=0.8), 4))
    assert len(clr) == 1
    assert clr[0].lifecycle_status == EventLifecycleState.CLEARED


def test_stage6_sensor_flatline_detection_and_recovery():
    """
    REQ-ALM-001: Verify Sensor Flatline detection when variance < threshold,
    and automatic clearing when signal variability resumes.
    """
    rule = AlarmRule(
        rule_id="RULE-FLATLINE-TEST",
        channel_id="CH-001",
        rule_type=AlarmRuleType.FLATLINE,
        severity=EventSeverity.WARNING,
        threshold_value=0.01,  # variance < 0.01
        persistence_seconds=0.0,
        hysteresis_value=0.05,
        window_seconds=1.0,
    )
    engine = AlarmEngine(rules=[rule], run_id="RUN-STAGE6-01")
    t0 = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    # Feed 6 identical constant samples (zero variance)
    trig_events = []
    for i in range(6):
        trig, _ = engine.evaluate_measurement(_create_sample("CH-001", 5000.0, t0 + timedelta(milliseconds=i * 50), i + 1))
        trig_events.extend(trig)

    assert len(trig_events) == 1
    flat_evt = trig_events[0]
    assert flat_evt.event_type == AlarmRuleType.FLATLINE.value
    assert flat_evt.lifecycle_status == EventLifecycleState.ACTIVE

    # Signal begins varying actively again
    varying_values = [5000.0, 5020.0, 4980.0, 5050.0, 4960.0, 5010.0]
    clr_events = []
    for idx, v in enumerate(varying_values):
        _, clr = engine.evaluate_measurement(_create_sample("CH-001", v, t0 + timedelta(seconds=1.0 + idx * 0.1), 10 + idx))
        clr_events.extend(clr)

    assert len(clr_events) >= 1
    assert clr_events[0].lifecycle_status == EventLifecycleState.CLEARED
    assert len(engine.active_events) == 0


def test_stage6_channel_dropout_and_start_time_watchdog():
    """
    REQ-ALM-001: Verify Channel Dropout watchdog triggers when no sample received
    within rule timeout, both from run start time and after previous sample.
    """
    rule = AlarmRule(
        rule_id="RULE-CH002-DROPOUT",
        channel_id="CH-002",
        rule_type=AlarmRuleType.DROPOUT,
        severity=EventSeverity.WARNING,
        threshold_value=1.5,  # 1.5s timeout
        persistence_seconds=0.0,
    )
    engine = AlarmEngine(rules=[rule], run_id="RUN-STAGE6-01")
    t_start = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Run starts, but CH-002 sends no samples for 2.0s (> 1.5s timeout)
    trig, _ = engine.evaluate_dropout(
        current_time=t_start + timedelta(seconds=2.0),
        run_id="RUN-STAGE6-01",
        run_start_time=t_start,
    )
    assert len(trig) == 1
    drop_evt = trig[0]
    assert drop_evt.channel_id == "CH-002"
    assert drop_evt.event_type == AlarmRuleType.DROPOUT.value
    assert drop_evt.lifecycle_status == EventLifecycleState.ACTIVE

    # 2. Channel recovers: sample arrives at t_start + 2.5s -> Cleared immediately!
    _, clr = engine.evaluate_measurement(_create_sample("CH-002", -160.0, t_start + timedelta(seconds=2.5), 1))
    assert len(clr) == 1
    assert clr[0].lifecycle_status == EventLifecycleState.CLEARED
    assert len(engine.active_events) == 0


def test_stage6_lifecycle_state_machine_strict_enforcement():
    """
    REQ-ALM-003: Strict state machine validation:
    ACTIVE -> ACKNOWLEDGED -> CLEARED -> REVIEWED
    And assertion that illegal transitions and missing actors raise ValueError.
    """
    rule = AlarmRule(
        rule_id="RULE-LIFECYCLE-STRICT",
        channel_id="CH-001",
        rule_type=AlarmRuleType.THRESHOLD_HIGH,
        severity=EventSeverity.CRITICAL,
        threshold_value=8000.0,
        persistence_seconds=0.0,
        hysteresis_value=100.0,
    )
    engine = AlarmEngine(rules=[rule], run_id="RUN-STAGE6-01")
    t0 = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Trigger ACTIVE
    trig, _ = engine.evaluate_measurement(_create_sample("CH-001", 8500.0, t0, 1))
    assert len(trig) == 1
    eid = trig[0].event_id

    # ILLEGAL: Attempting review while ACTIVE
    with pytest.raises(ValueError, match="Invalid lifecycle transition"):
        engine.review_event(eid, "Premature review note", actor="Lead Analyst")

    # ILLEGAL: Acknowledging with empty actor
    with pytest.raises(ValueError, match="Operator identification is mandatory"):
        engine.acknowledge_event(eid, actor="   ")

    # 2. Valid Acknowledge (ACTIVE -> ACKNOWLEDGED)
    t_ack = t0 + timedelta(seconds=1)
    ev_ack = engine.acknowledge_event(eid, actor="Lead Operator A", timestamp=t_ack)
    assert ev_ack.lifecycle_status == EventLifecycleState.ACKNOWLEDGED
    assert ev_ack.acknowledgement_actor == "Lead Operator A"
    assert ev_ack.acknowledgement_timestamp == t_ack

    # ILLEGAL: Acknowledging already acknowledged event
    with pytest.raises(ValueError, match="Invalid lifecycle transition"):
        engine.acknowledge_event(eid, actor="Lead Operator B")

    # 3. Value normalizes (ACKNOWLEDGED -> CLEARED)
    t_clr = t0 + timedelta(seconds=2)
    _, clr = engine.evaluate_measurement(_create_sample("CH-001", 7800.0, t_clr, 2))
    assert len(clr) == 1
    ev_clr = clr[0]
    assert ev_clr.lifecycle_status == EventLifecycleState.CLEARED
    assert ev_clr.cleared_timestamp == t_clr
    # Must retain original acknowledgement metadata
    assert ev_clr.acknowledgement_actor == "Lead Operator A"
    assert ev_clr.acknowledgement_timestamp == t_ack

    # ILLEGAL: Review with empty remarks
    with pytest.raises(ValueError, match="remarks are mandatory"):
        engine.review_event(eid, review_note="   ", actor="Chief Reviewer")

    # ILLEGAL: Review with empty reviewer actor
    with pytest.raises(ValueError, match="identification is mandatory"):
        engine.review_event(eid, review_note="Acceptable excursion", actor="   ")

    # 4. Valid Review (CLEARED -> REVIEWED)
    t_rev = t0 + timedelta(seconds=5)
    ev_rev = engine.review_event(
        eid,
        review_note="Excursion verified as ignition shockwave; within structural limits per test matrix.",
        actor="Chief Propulsion Engineer",
        timestamp=t_rev,
    )
    assert ev_rev.lifecycle_status == EventLifecycleState.REVIEWED
    assert ev_rev.review_actor == "Chief Propulsion Engineer"
    assert ev_rev.review_timestamp == t_rev
    assert "ignition shockwave" in ev_rev.review_note

    # ILLEGAL: Any transition from terminal REVIEWED state
    with pytest.raises(ValueError, match="Invalid lifecycle transition"):
        engine.acknowledge_event(eid, actor="Operator")


def test_stage6_run_finalization_clears_active_events():
    """
    REQ-ALM-003: Verify that when a test stand shuts down / completes a run,
    any remaining ACTIVE or ACKNOWLEDGED events are transitioned to CLEARED
    with the run end timestamp so they can be reviewed post-test.
    """
    rule = AlarmRule(
        rule_id="RULE-UNRESOLVED",
        channel_id="CH-001",
        rule_type=AlarmRuleType.THRESHOLD_HIGH,
        severity=EventSeverity.CRITICAL,
        threshold_value=7000.0,
        persistence_seconds=0.0,
    )
    engine = AlarmEngine(rules=[rule], run_id="RUN-FINAL-01")
    t0 = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)

    # Event 1: ACTIVE
    trig1, _ = engine.evaluate_measurement(_create_sample("CH-001", 7500.0, t0, 1))
    assert len(trig1) == 1
    assert len(engine.active_events) == 1

    # Finalize run at end_time
    t_end = t0 + timedelta(seconds=10)
    cleared = engine.finalize_run_events(end_time=t_end)
    assert len(cleared) == 1
    assert cleared[0].lifecycle_status == EventLifecycleState.CLEARED
    assert cleared[0].cleared_timestamp == t_end
    assert len(engine.active_events) == 0

    # Engineer can now conduct post-test review
    reviewed = engine.review_event(
        cleared[0].event_id,
        review_note="Post-shutdown review: Over-pressure terminated with test stand power-down.",
        actor="Lead Reviewer",
    )
    assert reviewed.lifecycle_status == EventLifecycleState.REVIEWED


def test_stage6_end_to_end_audit_and_persistence(qapp: QApplication, tmp_path: Path):
    """
    NFR-005, REQ-ALM-003: End-to-end integration test verifying that:
    1. Alarm triggering, acknowledgement, clearing, and review persist to SQLite.
    2. Audit logs record RUN_START, ALARM_ACK, ALARM_REVIEW, and RUN_STOP.
    3. Reopening database reloads all events and audit trail with 100% fidelity.
    """
    db_file = tmp_path / "stage6_audit_test.db"
    coordinator = TelemetryCoordinator(db_path=db_file)

    run_id = coordinator.start_new_run(run_name="Stage 6 Lifecycle Run", operator="Flight Operator 01")
    assert run_id.startswith("RUN-")

    t0 = datetime.now(timezone.utc)
    evt = EventRecord(
        event_id=f"EVT-{run_id}-CH-001-0001",
        run_id=run_id,
        channel_id="CH-001",
        rule_id="RULE-CH001-HIGH-CRIT",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.CRITICAL,
        detected_timestamp=t0,
        observed_value=8650.0,
        configured_limit=8500.0,
        lifecycle_status=EventLifecycleState.ACTIVE,
    )

    # 1. Trigger event
    coordinator.alarm_engine._events_by_id[evt.event_id] = evt
    coordinator.storage_worker.enqueue_event_insert(evt)
    coordinator.storage_worker.flush(timeout=3.0)

    # 2. Operator Acknowledges Event
    acked = coordinator.acknowledge_alarm(evt.event_id, actor="Operator Sarah")
    assert acked.lifecycle_status == EventLifecycleState.ACKNOWLEDGED
    coordinator.storage_worker.flush(timeout=3.0)

    # 3. Condition Clears
    t_clr = t0 + timedelta(seconds=2)
    cleared = acked.model_copy(update={"lifecycle_status": EventLifecycleState.CLEARED, "cleared_timestamp": t_clr})
    coordinator.alarm_engine._events_by_id[cleared.event_id] = cleared
    coordinator.storage_worker.enqueue_event_update(
        event_id=cleared.event_id,
        new_status=EventLifecycleState.CLEARED,
        timestamp=t_clr,
    )
    coordinator.storage_worker.flush(timeout=3.0)

    # 4. Reviewer conducts post-test review
    reviewed = coordinator.review_alarm(
        cleared.event_id,
        review_note="Telemetry excursion investigated and reconciled against chamber thermal model.",
        actor="Chief Engineer Dave",
    )
    assert reviewed.lifecycle_status == EventLifecycleState.REVIEWED
    coordinator.storage_worker.flush(timeout=3.0)

    # 5. Stop Run
    stopped = coordinator.stop_run(flush_timeout=3.0)
    assert stopped is True
    coordinator.close()

    # 6. Reopen Database & Validate Persistence & Auditability (NFR-005)
    db_mgr2 = DatabaseManager(db_path=db_file)
    repo2 = TelemetryRepository(db_manager=db_mgr2)

    persisted_events = repo2.get_events_for_run(run_id)
    assert len(persisted_events) == 1
    p_evt = persisted_events[0]
    assert p_evt.event_id == evt.event_id
    assert p_evt.lifecycle_status == EventLifecycleState.REVIEWED
    assert p_evt.acknowledgement_actor == "Operator Sarah"
    assert p_evt.review_actor == "Chief Engineer Dave"
    assert "chamber thermal model" in (p_evt.review_note or "")

    # Verify immutable audit log records (NFR-005)
    audit_logs = repo2.get_audit_logs_for_run(run_id)
    actions = [a.action for a in audit_logs]
    assert "RUN_START" in actions
    assert "ALARM_ACK" in actions
    assert "ALARM_REVIEW" in actions
    assert "RUN_STOP" in actions

    # Verify actors in audit trail
    ack_audit = next(a for a in audit_logs if a.action == "ALARM_ACK")
    assert ack_audit.actor == "Operator Sarah"
    assert ack_audit.object_id == evt.event_id

    rev_audit = next(a for a in audit_logs if a.action == "ALARM_REVIEW")
    assert rev_audit.actor == "Chief Engineer Dave"
    assert rev_audit.object_id == evt.event_id

    db_mgr2.close()
