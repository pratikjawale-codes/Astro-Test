"""Unit tests for Stage 6 Advisory Alarm & Event Management Engine."""

from datetime import datetime, timezone, timedelta
import pytest

from astra_test.alarms.alarm_engine import AlarmEngine
from astra_test.contracts.alarm_rule import AlarmRule, AlarmRuleType, get_default_alarm_rules
from astra_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity
from astra_test.contracts.measurement import MeasurementRecord


def make_sample(
    channel_id: str,
    seq: int,
    eng_val: float,
    ts: datetime,
    run_id: str = "RUN-ALARM-01",
) -> MeasurementRecord:
    """Helper creating a valid MeasurementRecord."""
    return MeasurementRecord(
        run_id=run_id,
        channel_id=channel_id,
        sensor_id="PT-SYNTH-01",
        sequence_number=seq,
        source_timestamp=ts,
        receive_timestamp=ts,
        raw_value=5.0,
        raw_unit="V",
        engineering_value=eng_val,
        engineering_unit="kPa",
        quality_status=0,
        calibration_version="CAL-V1",
        acquisition_source="SIMULATOR",
    )


def test_alarm_rules_initialization():
    """Verify default synthetic alarm rules load with valid properties."""
    rules = get_default_alarm_rules()
    assert len(rules) >= 8
    engine = AlarmEngine(rules=rules)
    assert len(engine.rules) >= 8
    assert "RULE-CH001-HIGH-WARN" in engine.rules
    assert engine.rules["RULE-CH001-HIGH-WARN"].severity == EventSeverity.WARNING


def test_threshold_high_persistence_and_spike_rejection():
    """
    CRITICAL ACCEPTANCE TEST (REQ-ALM-001, REQ-ALM-002):
    Verify that a transient noise spike shorter than persistence_seconds does NOT trigger an alarm,
    but a sustained violation triggers an ACTIVE event once persistence duration elapses.
    """
    rule = AlarmRule(
        rule_id="TEST-HIGH-WARN",
        channel_id="CH-001",
        rule_type=AlarmRuleType.THRESHOLD_HIGH,
        severity=EventSeverity.WARNING,
        threshold_value=7000.0,
        persistence_seconds=0.2,  # 200 ms
        hysteresis_value=200.0,
    )
    engine = AlarmEngine(rules=[rule])
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)

    # 1. Nominal sample (5000 kPa)
    s1 = make_sample("CH-001", 1, 5000.0, t0)
    trig, clr = engine.evaluate_measurement(s1)
    assert len(trig) == 0 and len(clr) == 0
    assert len(engine.active_events) == 0

    # 2. Transient spike (8000 kPa, duration 50 ms < 200 ms persistence)
    s2 = make_sample("CH-001", 2, 8000.0, t0 + timedelta(milliseconds=50))
    trig, clr = engine.evaluate_measurement(s2)
    assert len(trig) == 0, "Transient spike shorter than persistence must NOT trigger alarm"

    # 3. Value returns nominal before persistence duration met (spike ended)
    s3 = make_sample("CH-001", 3, 5000.0, t0 + timedelta(milliseconds=100))
    trig, clr = engine.evaluate_measurement(s3)
    assert len(trig) == 0 and len(engine.active_events) == 0

    # 4. Now begin sustained violation (> 7000 kPa)
    t_viol = t0 + timedelta(milliseconds=200)
    s4 = make_sample("CH-001", 4, 7500.0, t_viol)
    trig, _ = engine.evaluate_measurement(s4)
    assert len(trig) == 0  # t = 0 ms of violation

    # Sample after 100 ms (still < 200 ms)
    s5 = make_sample("CH-001", 5, 7600.0, t_viol + timedelta(milliseconds=100))
    trig, _ = engine.evaluate_measurement(s5)
    assert len(trig) == 0  # t = 100 ms

    # Sample after 250 ms (>= 200 ms persistence met!)
    s6 = make_sample("CH-001", 6, 7700.0, t_viol + timedelta(milliseconds=250))
    trig, _ = engine.evaluate_measurement(s6)
    assert len(trig) == 1, "Sustained violation >= persistence duration must trigger alarm"
    assert trig[0].lifecycle_status == EventLifecycleState.ACTIVE
    assert trig[0].severity == EventSeverity.WARNING
    assert trig[0].observed_value == 7700.0
    assert len(engine.active_events) == 1


def test_hysteresis_deadband_prevents_chattering():
    """
    CRITICAL ACCEPTANCE TEST (REQ-ALM-002):
    Verify that an active alarm does NOT clear when value drops slightly below threshold,
    but only clears when value drops past (threshold - hysteresis_value).
    """
    rule = AlarmRule(
        rule_id="TEST-HYST",
        channel_id="CH-001",
        rule_type=AlarmRuleType.THRESHOLD_HIGH,
        severity=EventSeverity.CRITICAL,
        threshold_value=8000.0,
        persistence_seconds=0.0,  # instantaneous for clear testing
        hysteresis_value=300.0,   # Must drop <= 7700 to clear
    )
    engine = AlarmEngine(rules=[rule])
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)

    # 1. Trigger alarm (8500 kPa > 8000)
    s1 = make_sample("CH-001", 1, 8500.0, t0)
    trig, _ = engine.evaluate_measurement(s1)
    assert len(trig) == 1
    assert len(engine.active_events) == 1

    # 2. Value drops to 7900 kPa (< 8000, but > 7700 deadband)
    s2 = make_sample("CH-001", 2, 7900.0, t0 + timedelta(milliseconds=10))
    trig, clr = engine.evaluate_measurement(s2)
    assert len(clr) == 0, "Alarm must stay active within hysteresis deadband"
    assert len(engine.active_events) == 1

    # 3. Value oscillates back up to 8050 kPa
    s3 = make_sample("CH-001", 3, 8050.0, t0 + timedelta(milliseconds=20))
    trig, clr = engine.evaluate_measurement(s3)
    assert len(trig) == 0 and len(clr) == 0  # Still the same active event, no re-triggering chatter
    assert len(engine.active_events) == 1

    # 4. Value drops cleanly to 7600 kPa (<= 7700 deadband met!)
    s4 = make_sample("CH-001", 4, 7600.0, t0 + timedelta(milliseconds=30))
    trig, clr = engine.evaluate_measurement(s4)
    assert len(clr) == 1, "Alarm must clear once value drops past hysteresis deadband"
    assert clr[0].lifecycle_status == EventLifecycleState.CLEARED
    assert clr[0].cleared_timestamp == s4.source_timestamp
    assert len(engine.active_events) == 0
    assert len(engine.cleared_events) == 1


def test_threshold_low_and_hysteresis():
    """Verify THRESHOLD_LOW rule triggers when below threshold and clears above threshold + hysteresis."""
    rule = AlarmRule(
        rule_id="TEST-LOW-TEMP",
        channel_id="CH-002",
        rule_type=AlarmRuleType.THRESHOLD_LOW,
        severity=EventSeverity.CRITICAL,
        threshold_value=-180.0,
        persistence_seconds=0.05,
        hysteresis_value=10.0,  # Must rise >= -170.0 to clear
    )
    engine = AlarmEngine(rules=[rule])
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)

    # Sustained low temperature: -190°C for 60 ms
    engine.evaluate_measurement(make_sample("CH-002", 1, -190.0, t0))
    trig, _ = engine.evaluate_measurement(make_sample("CH-002", 2, -190.0, t0 + timedelta(milliseconds=60)))
    assert len(trig) == 1

    # Rises to -175°C (> -180, but < -170 deadband)
    _, clr = engine.evaluate_measurement(make_sample("CH-002", 3, -175.0, t0 + timedelta(milliseconds=70)))
    assert len(clr) == 0

    # Rises to -165°C (>= -170 deadband)
    _, clr = engine.evaluate_measurement(make_sample("CH-002", 4, -165.0, t0 + timedelta(milliseconds=80)))
    assert len(clr) == 1
    assert clr[0].lifecycle_status == EventLifecycleState.CLEARED


def test_rate_of_change_alarm():
    """Verify ROC_HIGH rule detects rapid slope changes."""
    rule = AlarmRule(
        rule_id="TEST-ROC",
        channel_id="CH-001",
        rule_type=AlarmRuleType.ROC_HIGH,
        severity=EventSeverity.WARNING,
        threshold_value=2000.0,  # 2000 kPa/s
        persistence_seconds=0.0,
        hysteresis_value=200.0,
        window_seconds=0.5,
    )
    engine = AlarmEngine(rules=[rule])
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)

    # Sample 1: 5000 kPa
    engine.evaluate_measurement(make_sample("CH-001", 1, 5000.0, t0))

    # Sample 2: 5050 kPa after 0.1s -> ROC = 50 / 0.1 = 500 kPa/s (< 2000)
    trig, _ = engine.evaluate_measurement(make_sample("CH-001", 2, 5050.0, t0 + timedelta(seconds=0.1)))
    assert len(trig) == 0

    # Sample 3: 5600 kPa after 0.2s -> ROC = (5600 - 5050) / 0.1 = 5500 kPa/s (> 2000!)
    trig, _ = engine.evaluate_measurement(make_sample("CH-001", 3, 5600.0, t0 + timedelta(seconds=0.2)))
    assert len(trig) == 1
    assert trig[0].event_type == AlarmRuleType.ROC_HIGH.value


def test_flatline_alarm():
    """Verify FLATLINE rule detects zero variance across window."""
    rule = AlarmRule(
        rule_id="TEST-FLATLINE",
        channel_id="CH-001",
        rule_type=AlarmRuleType.FLATLINE,
        severity=EventSeverity.WARNING,
        threshold_value=0.001,
        persistence_seconds=0.0,
        window_seconds=1.0,
    )
    engine = AlarmEngine(rules=[rule])
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)

    # Feed 6 identical points (zero variance)
    triggered_events = []
    for i in range(6):
        trig, _ = engine.evaluate_measurement(make_sample("CH-001", i, 5000.0, t0 + timedelta(milliseconds=i * 50)))
        triggered_events.extend(trig)

    assert len(triggered_events) == 1
    assert triggered_events[0].event_type == AlarmRuleType.FLATLINE.value
    assert len(engine.active_events) == 1


def test_event_lifecycle_full_workflow():
    """
    CRITICAL ACCEPTANCE TEST (REQ-ALM-003):
    Verify complete 4-stage lifecycle transition:
    ACTIVE -> ACKNOWLEDGED -> CLEARED -> REVIEWED
    And verify invalid transitions raise validation errors.
    """
    rule = AlarmRule(
        rule_id="TEST-LIFECYCLE",
        channel_id="CH-001",
        rule_type=AlarmRuleType.THRESHOLD_HIGH,
        severity=EventSeverity.CRITICAL,
        threshold_value=8000.0,
        persistence_seconds=0.0,
        hysteresis_value=100.0,
    )
    engine = AlarmEngine(rules=[rule])
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)

    # Stage 1: Active
    trig, _ = engine.evaluate_measurement(make_sample("CH-001", 1, 9000.0, t0))
    assert len(trig) == 1
    event_id = trig[0].event_id
    assert engine.all_events[0].lifecycle_status == EventLifecycleState.ACTIVE

    # Cannot transition ACTIVE directly to REVIEWED
    with pytest.raises(ValueError, match="Invalid lifecycle transition"):
        engine.review_event(event_id, "Attempt early review", actor="Lead Analyst")

    # Cannot acknowledge with empty operator name
    with pytest.raises(ValueError, match="Operator identification is mandatory"):
        engine.acknowledge_event(event_id=event_id, actor="   ")

    # Cannot acknowledge non-existent event
    with pytest.raises(KeyError, match="Event not found"):
        engine.acknowledge_event(event_id="FAKE-ID", actor="Operator")

    # Stage 2: Acknowledge by operator
    ack_ts = t0 + timedelta(seconds=1)
    ev_ack = engine.acknowledge_event(event_id=event_id, actor="Pratik Jawale", timestamp=ack_ts)
    assert ev_ack.lifecycle_status == EventLifecycleState.ACKNOWLEDGED
    assert ev_ack.acknowledgement_actor == "Pratik Jawale"
    assert ev_ack.acknowledgement_timestamp == ack_ts

    # Acknowledging again must fail (already acknowledged)
    with pytest.raises(ValueError, match="Invalid lifecycle transition"):
        engine.acknowledge_event(event_id=event_id, actor="Another Operator")

    # Stage 3: Cleared when values normalize past hysteresis
    _, clr = engine.evaluate_measurement(make_sample("CH-001", 2, 7800.0, t0 + timedelta(seconds=2)))
    assert len(clr) == 1
    assert clr[0].lifecycle_status == EventLifecycleState.CLEARED
    assert clr[0].cleared_timestamp is not None

    # Cannot acknowledge a CLEARED event
    with pytest.raises(ValueError, match="Invalid lifecycle transition"):
        engine.acknowledge_event(event_id=event_id, actor="Pratik Jawale")

    # Review requires non-empty remarks and non-empty reviewer
    with pytest.raises(ValueError, match="remarks are mandatory"):
        engine.review_event(event_id, "   ", actor="Analyst")

    with pytest.raises(ValueError, match="identification is mandatory"):
        engine.review_event(event_id, "Valid remarks", actor="   ")

    # Stage 4: Reviewed by engineer
    rev_ts = t0 + timedelta(seconds=5)
    ev_rev = engine.review_event(
        event_id=event_id,
        review_note="Verified transient pressure excursion during ignition startup; acceptable per Test Plan Sec 4.",
        actor="Chief Propulsion Analyst",
        timestamp=rev_ts,
    )
    assert ev_rev.lifecycle_status == EventLifecycleState.REVIEWED
    assert ev_rev.review_actor == "Chief Propulsion Analyst"
    assert ev_rev.review_timestamp == rev_ts
    assert "ignition startup" in ev_rev.review_note


def test_dropout_alarm_and_immediate_recovery():
    """Verify DROPOUT rule triggers after rule threshold timeout and recovers on next sample."""
    rule = AlarmRule(
        rule_id="TEST-CH001-DROPOUT",
        channel_id="CH-001",
        rule_type=AlarmRuleType.DROPOUT,
        severity=EventSeverity.WARNING,
        threshold_value=1.0,  # 1.0s timeout
        persistence_seconds=0.0,
    )
    engine = AlarmEngine(rules=[rule], run_id="RUN-DROPOUT-01")
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)

    # 1. First sample received at t0
    engine.evaluate_measurement(make_sample("CH-001", 1, 5000.0, t0, run_id="RUN-DROPOUT-01"))

    # 2. Check at t0 + 0.5s (below 1.0s timeout)
    trig, clr = engine.evaluate_dropout(current_time=t0 + timedelta(seconds=0.5))
    assert len(trig) == 0 and len(clr) == 0

    # 3. Check at t0 + 1.2s (exceeded 1.0s timeout -> Dropout!)
    trig, clr = engine.evaluate_dropout(current_time=t0 + timedelta(seconds=1.2))
    assert len(trig) == 1
    dropout_evt = trig[0]
    assert dropout_evt.lifecycle_status == EventLifecycleState.ACTIVE
    assert dropout_evt.channel_id == "CH-001"
    assert dropout_evt.run_id == "RUN-DROPOUT-01"
    assert dropout_evt.event_id.startswith("EVT-RUN-DROPOUT-01-CH-001-DROPOUT-")
    assert dropout_evt.configured_limit == 1.0
    assert dropout_evt.observed_value >= 1.2

    # 4. Stream resumes: new measurement arrives at t0 + 1.5s -> Immediate Recovery!
    trig2, clr2 = engine.evaluate_measurement(make_sample("CH-001", 2, 5010.0, t0 + timedelta(seconds=1.5), run_id="RUN-DROPOUT-01"))
    assert len(clr2) == 1
    assert clr2[0].lifecycle_status == EventLifecycleState.CLEARED
    assert clr2[0].event_id == dropout_evt.event_id
    assert len(engine.active_events) == 0


def test_event_id_uniqueness_across_consecutive_runs():
    """Verify event IDs contain run_id and do not collide across consecutive runs."""
    rule = AlarmRule(
        rule_id="TEST-HIGH",
        channel_id="CH-001",
        rule_type=AlarmRuleType.THRESHOLD_HIGH,
        severity=EventSeverity.CRITICAL,
        threshold_value=8000.0,
        persistence_seconds=0.0,
    )
    engine = AlarmEngine(rules=[rule])
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)

    # Run 1
    engine.reset(run_id="RUN-SESSION-001")
    trig1, _ = engine.evaluate_measurement(make_sample("CH-001", 1, 8500.0, t0, run_id="RUN-SESSION-001"))
    assert len(trig1) == 1
    id1 = trig1[0].event_id
    assert "RUN-SESSION-001" in id1

    # Run 2
    engine.reset(run_id="RUN-SESSION-002")
    trig2, _ = engine.evaluate_measurement(make_sample("CH-001", 1, 8500.0, t0, run_id="RUN-SESSION-002"))
    assert len(trig2) == 1
    id2 = trig2[0].event_id
    assert "RUN-SESSION-002" in id2

    # Event IDs must be strictly distinct
    assert id1 != id2
