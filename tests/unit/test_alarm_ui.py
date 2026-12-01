"""Unit and integration tests for Advisory Alarm & Event Centre UI."""

import csv
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication

from astro_test.contracts.alarm_rule import AlarmRuleType
from astro_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.ui.main_window import MainWindow
from astro_test.ui.telemetry_coordinator import TelemetryCoordinator
from astro_test.ui.views.alarm_centre_view import AlarmCentreView


def _make_sample(
    channel_id: str,
    val: float,
    ts: datetime | None = None,
    seq: int = 1,
    run_id: str = "RUN-TEST-001",
    sensor_id: str = "PT-101",
) -> MeasurementRecord:
    now = ts or datetime.now(timezone.utc)
    return MeasurementRecord(
        run_id=run_id,
        channel_id=channel_id,
        sensor_id=sensor_id,
        sequence_number=seq,
        source_timestamp=now,
        receive_timestamp=now,
        raw_value=val / 1000.0,
        raw_unit="V",
        engineering_value=val,
        engineering_unit="kPa",
        quality_status=QualityStatus.GOOD,
        calibration_version="1.0.0",
        acquisition_source="SYNTHETIC",
        schema_version="1.0.0",
    )


def test_alarm_centre_view_initial_state(qapp: QApplication):
    """Verify AlarmCentreView builds with zero counts and empty table."""
    view = AlarmCentreView()
    assert view.card_active.lbl_val.text() == "0"
    assert view.card_crit.lbl_val.text() == "0"
    assert view.card_warn.lbl_val.text() == "0"
    assert view.card_acked.lbl_val.text() == "0"
    assert view.card_cleared.lbl_val.text() == "0"
    assert view.table.rowCount() == 0
    view.close()


def test_alarm_centre_event_lifecycle_and_actions(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify AlarmCentreView receives triggered events, updates metrics and table,
    supports operator acknowledgement, handles cleared normalization, and allows
    post-test analytical review with complete metadata and audit trail persistence.
    """
    db_file = tmp_path / "alarm_ui_test.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    view = AlarmCentreView()
    view.set_coordinator(coordinator)

    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    event1 = EventRecord(
        event_id="EVT-RUN-TEST-001-CH-001-0001",
        run_id="RUN-TEST-001",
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

    # 1. Trigger Event
    coordinator.alarm_engine._events_by_id[event1.event_id] = event1
    coordinator.alarm_triggered.emit(event1)
    coordinator._emit_alarm_summary()

    assert view.table.rowCount() == 1
    assert view.table.item(0, 0).text() == "EVT-RUN-TEST-001-CH-001-0001"
    assert view.table.item(0, 1).text() == "CRITICAL"
    assert view.table.item(0, 7).text() == "ACTIVE"
    assert view.card_active.lbl_val.text() == "1"
    assert view.card_crit.lbl_val.text() == "1"

    # Select row and inspect detail audit trail
    view.table.selectRow(0)
    assert "EVT-RUN-TEST-001-CH-001-0001" in view.txt_detail.toPlainText()
    assert "STILL ACTIVE" in view.txt_detail.toPlainText()

    # 2. Operator Acknowledgement
    acked_event = view.acknowledge_selected_with_actor("OP-PROPULSION-01")
    assert acked_event is not None
    assert acked_event.lifecycle_status == EventLifecycleState.ACKNOWLEDGED
    assert acked_event.acknowledgement_actor == "OP-PROPULSION-01"

    # Verify table reflects acknowledgement
    assert view.table.item(0, 7).text() == "ACKNOWLEDGED"
    assert view.table.item(0, 9).text() == "OP-PROPULSION-01"
    assert view.card_acked.lbl_val.text() == "1"

    # 3. Clear Event (Physical normalization)
    t1 = datetime(2026, 11, 18, 12, 0, 5, tzinfo=timezone.utc)
    cleared_event = acked_event.model_copy(
        update={
            "lifecycle_status": EventLifecycleState.CLEARED,
            "cleared_timestamp": t1,
        }
    )
    coordinator.alarm_engine._events_by_id[cleared_event.event_id] = cleared_event
    coordinator.alarm_cleared.emit(cleared_event)
    coordinator._emit_alarm_summary()

    assert view.table.item(0, 7).text() == "CLEARED"
    assert view.table.item(0, 8).text() == "12:00:05.000"
    assert view.card_active.lbl_val.text() == "0"
    assert view.card_cleared.lbl_val.text() == "1"

    # 4. Analytical Post-Test Review
    reviewed_event = view.review_selected_with_note(
        "Root cause: Nominal igniter acoustic pressure wave.",
        actor="Lead Propulsion Engineer",
    )
    assert reviewed_event is not None
    assert reviewed_event.lifecycle_status == EventLifecycleState.REVIEWED
    assert reviewed_event.review_actor == "Lead Propulsion Engineer"
    assert reviewed_event.review_timestamp is not None
    assert "Nominal igniter acoustic" in reviewed_event.review_note
    assert view.table.item(0, 7).text() == "REVIEWED"
    assert view.table.item(0, 10).text() == "Lead Propulsion Engineer"
    assert "Nominal igniter acoustic" in view.table.item(0, 11).text()

    coordinator.close()
    view.close()


def test_alarm_centre_filtering(qapp: QApplication):
    """Verify AlarmCentreView filtering by severity, status, channel, and search text."""
    view = AlarmCentreView()

    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    e1 = EventRecord(
        event_id="EVT-RUN-1-CH-001-0001",
        run_id="RUN-1",
        channel_id="CH-001",
        rule_id="RULE-CH001-HIGH-CRIT",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.CRITICAL,
        detected_timestamp=t0,
        observed_value=8600.0,
        configured_limit=8500.0,
        lifecycle_status=EventLifecycleState.ACTIVE,
    )
    e2 = EventRecord(
        event_id="EVT-RUN-1-CH-002-0002",
        run_id="RUN-1",
        channel_id="CH-002",
        rule_id="RULE-CH002-LOW-WARN",
        rule_version="1.0.0",
        event_type="THRESHOLD_LOW",
        severity=EventSeverity.WARNING,
        detected_timestamp=t0,
        observed_value=-188.0,
        configured_limit=-185.0,
        lifecycle_status=EventLifecycleState.CLEARED,
    )

    view._on_alarm_event_updated(e1)
    view._on_alarm_event_updated(e2)
    assert view.table.rowCount() == 2

    # Filter by Severity = CRITICAL
    view.cb_severity.setCurrentText("CRITICAL")
    assert view.table.rowCount() == 1
    assert view.table.item(0, 0).text() == "EVT-RUN-1-CH-001-0001"

    # Reset severity, filter by Status = CLEARED
    view.cb_severity.setCurrentText("ALL")
    view.cb_status.setCurrentText("CLEARED")
    assert view.table.rowCount() == 1
    assert view.table.item(0, 0).text() == "EVT-RUN-1-CH-002-0002"

    # Reset status, filter by Channel = CH-001
    view.cb_status.setCurrentText("ALL")
    view.cb_channel.setCurrentText("CH-001")
    assert view.table.rowCount() == 1
    assert view.table.item(0, 0).text() == "EVT-RUN-1-CH-001-0001"

    # Filter by search string
    view.cb_channel.setCurrentText("ALL")
    view.txt_search.setText("RULE-CH002")
    assert view.table.rowCount() == 1
    assert view.table.item(0, 0).text() == "EVT-RUN-1-CH-002-0002"

    view.close()


def test_alarm_centre_export_csv(qapp: QApplication, tmp_path: Path):
    """Verify AlarmCentreView exports event logs to compliant CSV format with review metadata."""
    view = AlarmCentreView()
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 18, 12, 5, 0, tzinfo=timezone.utc)
    e1 = EventRecord(
        event_id="EVT-RUN-1-CH-001-0001",
        run_id="RUN-1",
        channel_id="CH-001",
        rule_id="RULE-CH001-HIGH-CRIT",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.CRITICAL,
        detected_timestamp=t0,
        cleared_timestamp=t1,
        observed_value=8700.0,
        configured_limit=8500.0,
        lifecycle_status=EventLifecycleState.REVIEWED,
        acknowledgement_actor="OP-ENG-01",
        acknowledgement_timestamp=t0,
        review_actor="Lead Reviewer",
        review_timestamp=t1,
        review_note="Acoustic pressure transient verified.",
    )
    view._on_alarm_event_updated(e1)

    export_path = tmp_path / "test_events.csv"
    count = view.export_events_to_csv(export_path)
    assert count == 1
    assert export_path.exists()

    with open(export_path, "r", encoding="utf-8") as f:
        reader = list(csv.DictReader(f))
        assert len(reader) == 1
        assert reader[0]["event_id"] == "EVT-RUN-1-CH-001-0001"
        assert reader[0]["severity"] == "CRITICAL"
        assert reader[0]["lifecycle_status"] == "REVIEWED"
        assert reader[0]["review_actor"] == "Lead Reviewer"
        assert "Acoustic pressure transient" in reader[0]["review_note"]

    view.close()


def test_main_window_status_bar_alarm_summary(qapp: QApplication, tmp_path: Path):
    """Verify MainWindow status bar updates advisory alarm counts dynamically."""
    db_file = tmp_path / "main_win_alarm_test.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    window = MainWindow(coordinator=coordinator)

    # Initial nominal state
    coordinator._emit_alarm_summary()
    qapp.processEvents()
    assert "0 ACTIVE (NOMINAL)" in window.lbl_alarms.text()

    # Trigger a warning alarm
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    e_warn = EventRecord(
        event_id="EVT-RUN-1-CH-003-0001",
        run_id="RUN-1",
        channel_id="CH-003",
        rule_id="RULE-CH003-HIGH-WARN",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.WARNING,
        detected_timestamp=t0,
        observed_value=275.0,
        configured_limit=250.0,
        lifecycle_status=EventLifecycleState.ACTIVE,
    )
    coordinator.alarm_engine._events_by_id[e_warn.event_id] = e_warn
    coordinator._emit_alarm_summary()
    qapp.processEvents()

    assert "1 ACTIVE (0 CRIT, 1 WARN)" in window.lbl_alarms.text()

    # Add a critical alarm
    e_crit = EventRecord(
        event_id="EVT-RUN-1-CH-001-0002",
        run_id="RUN-1",
        channel_id="CH-001",
        rule_id="RULE-CH001-HIGH-CRIT",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.CRITICAL,
        detected_timestamp=t0,
        observed_value=8900.0,
        configured_limit=8500.0,
        lifecycle_status=EventLifecycleState.ACTIVE,
    )
    coordinator.alarm_engine._events_by_id[e_crit.event_id] = e_crit
    coordinator._emit_alarm_summary()
    qapp.processEvents()

    assert "2 ACTIVE (1 CRIT, 1 WARN)" in window.lbl_alarms.text()

    coordinator.close()
    window.close()


def test_coordinator_stream_and_alarm_trigger(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify live measurement stream triggers alarm, persists event to SQLite via StorageWorker,
    and updates run summary total_events count upon stop_run.
    """
    db_file = tmp_path / "coordinator_alarm_e2e.db"
    coordinator = TelemetryCoordinator(db_path=db_file)

    triggered_signals: list[EventRecord] = []
    coordinator.alarm_triggered.connect(lambda e: triggered_signals.append(e))

    run_id = coordinator.start_new_run("Alarm E2E Test", "Test Lead")

    # Feed samples exceeding CH-001 HIGH-WARN threshold (7500 kPa)
    s1 = _make_sample("CH-001", 7600.0, ts=datetime(2026, 11, 18, 14, 0, 0, 0, tzinfo=timezone.utc), seq=1, run_id=run_id)
    s2 = _make_sample("CH-001", 7650.0, ts=datetime(2026, 11, 18, 14, 0, 0, 150000, tzinfo=timezone.utc), seq=2, run_id=run_id)

    # Process through pipeline queue
    coordinator.pipeline.queue.put(s1)
    coordinator.pipeline.queue.put(s2)
    coordinator._drain_telemetry_queue()

    assert len(triggered_signals) >= 1
    evt = triggered_signals[0]
    assert evt.rule_id == "RULE-CH001-HIGH-WARN"
    assert evt.channel_id == "CH-001"
    assert evt.lifecycle_status == EventLifecycleState.ACTIVE
    assert run_id in evt.event_id

    # Wait for storage worker flush
    coordinator.storage_worker.flush(timeout=3.0)

    # Check persistence in SQLite
    events_in_db = coordinator.repository.get_events_for_run(run_id)
    assert len(events_in_db) >= 1
    assert events_in_db[0].event_id == evt.event_id

    # Stop run and verify total_events in run summary
    coordinator.stop_run()
    persisted_run = coordinator.repository.get_run(run_id)
    assert persisted_run is not None
    assert persisted_run.total_events >= 1

    coordinator.close()


def test_consecutive_runs_event_id_uniqueness(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that when two consecutive test runs trigger the exact same alarm,
    their event IDs are unique and do NOT collide on the SQLite primary key.
    """
    db_file = tmp_path / "event_id_uniqueness.db"
    coordinator = TelemetryCoordinator(db_path=db_file)

    # Run 1
    run1_id = coordinator.start_new_run("Run 1", "Operator 1")
    s1 = _make_sample("CH-001", 7600.0, ts=datetime(2026, 11, 18, 10, 0, 0, 0, tzinfo=timezone.utc), seq=1, run_id=run1_id)
    s2 = _make_sample("CH-001", 7650.0, ts=datetime(2026, 11, 18, 10, 0, 0, 150000, tzinfo=timezone.utc), seq=2, run_id=run1_id)
    coordinator.pipeline.queue.put(s1)
    coordinator.pipeline.queue.put(s2)
    coordinator._drain_telemetry_queue()
    coordinator.stop_run()

    # Run 2
    run2_id = coordinator.start_new_run("Run 2", "Operator 2")
    s3 = _make_sample("CH-001", 7600.0, ts=datetime(2026, 11, 18, 11, 0, 0, 0, tzinfo=timezone.utc), seq=1, run_id=run2_id)
    s4 = _make_sample("CH-001", 7650.0, ts=datetime(2026, 11, 18, 11, 0, 0, 150000, tzinfo=timezone.utc), seq=2, run_id=run2_id)
    coordinator.pipeline.queue.put(s3)
    coordinator.pipeline.queue.put(s4)
    coordinator._drain_telemetry_queue()
    coordinator.stop_run()

    # Verify both runs have persisted events in SQLite with distinct primary keys
    events_run1 = coordinator.repository.get_events_for_run(run1_id)
    events_run2 = coordinator.repository.get_events_for_run(run2_id)

    assert len(events_run1) >= 1
    assert len(events_run2) >= 1
    assert events_run1[0].event_id != events_run2[0].event_id
    assert run1_id in events_run1[0].event_id
    assert run2_id in events_run2[0].event_id

    coordinator.close()


def test_alarm_event_persistence_off_gui_thread(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that all event persistence operations (insert, clear, acknowledge, review)
    execute strictly on the background StorageWorker thread, completely off the GUI thread.
    """
    db_file = tmp_path / "event_thread_isolation.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    gui_thread_id = threading.get_ident()

    run_id = coordinator.start_new_run("Thread Isolation Test", "Operator")
    worker_thread_id = coordinator.storage_worker.worker_thread_id
    assert worker_thread_id is not None
    assert worker_thread_id != gui_thread_id

    # 1. Trigger alarm via measurement drain
    s1 = _make_sample("CH-001", 7600.0, ts=datetime(2026, 11, 18, 12, 0, 0, 0, tzinfo=timezone.utc), seq=1, run_id=run_id)
    s2 = _make_sample("CH-001", 7650.0, ts=datetime(2026, 11, 18, 12, 0, 0, 150000, tzinfo=timezone.utc), seq=2, run_id=run_id)
    coordinator.pipeline.queue.put(s1)
    coordinator.pipeline.queue.put(s2)
    coordinator._drain_telemetry_queue()

    # Flush worker and verify write executed on worker thread
    coordinator.storage_worker.flush(timeout=3.0)
    assert coordinator.storage_worker.last_write_thread_id == worker_thread_id
    assert coordinator.storage_worker.last_write_thread_id != gui_thread_id

    active_events = coordinator.alarm_engine.active_events
    assert len(active_events) >= 1
    event_id = active_events[0].event_id

    # 2. Acknowledge alarm
    coordinator.acknowledge_alarm(event_id, "OP-TEST-THREAD")
    coordinator.storage_worker.flush(timeout=3.0)
    assert coordinator.storage_worker.last_write_thread_id == worker_thread_id
    assert coordinator.storage_worker.last_write_thread_id != gui_thread_id

    # Verify acknowledgement persisted
    events_in_db = coordinator.repository.get_events_for_run(run_id)
    assert events_in_db[0].lifecycle_status == EventLifecycleState.ACKNOWLEDGED
    assert events_in_db[0].acknowledgement_actor == "OP-TEST-THREAD"

    # 3. Clear alarm
    s3 = _make_sample("CH-001", 7000.0, ts=datetime(2026, 11, 18, 12, 0, 1, 0, tzinfo=timezone.utc), seq=3, run_id=run_id)
    coordinator.pipeline.queue.put(s3)
    coordinator._drain_telemetry_queue()
    coordinator.storage_worker.flush(timeout=3.0)
    assert coordinator.storage_worker.last_write_thread_id == worker_thread_id

    # 4. Review alarm
    coordinator.review_alarm(event_id, "Review conducted on background thread", actor="Analyst Lead")
    coordinator.storage_worker.flush(timeout=3.0)
    assert coordinator.storage_worker.last_write_thread_id == worker_thread_id

    # Verify review persisted with metadata
    events_in_db = coordinator.repository.get_events_for_run(run_id)
    assert events_in_db[0].lifecycle_status == EventLifecycleState.REVIEWED
    assert events_in_db[0].review_actor == "Analyst Lead"
    assert events_in_db[0].review_timestamp is not None
    assert "background thread" in events_in_db[0].review_note

    coordinator.stop_run()
    coordinator.close()


def test_alarm_centre_reloads_persisted_history_after_restart(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that AlarmCentreView reloads complete event history and review metadata from SQLite
    upon application restart or run selection.
    """
    db_file = tmp_path / "alarm_reload_test.db"

    # Phase 1: Run 1 creates and reviews an alarm, then application halts
    coordinator1 = TelemetryCoordinator(db_path=db_file)
    view1 = AlarmCentreView()
    view1.set_coordinator(coordinator1)

    run_id = coordinator1.start_new_run("Historical Run", "Operator Historical")
    s1 = _make_sample("CH-001", 7600.0, ts=datetime(2026, 11, 18, 12, 0, 0, 0, tzinfo=timezone.utc), seq=1, run_id=run_id)
    s2 = _make_sample("CH-001", 7650.0, ts=datetime(2026, 11, 18, 12, 0, 0, 150000, tzinfo=timezone.utc), seq=2, run_id=run_id)
    coordinator1.pipeline.queue.put(s1)
    coordinator1.pipeline.queue.put(s2)
    coordinator1._drain_telemetry_queue()

    evt_id = coordinator1.alarm_engine.active_events[0].event_id
    coordinator1.acknowledge_alarm(evt_id, "OP-INITIAL")

    # Normalize/clear
    s3 = _make_sample("CH-001", 7000.0, ts=datetime(2026, 11, 18, 12, 0, 1, 0, tzinfo=timezone.utc), seq=3, run_id=run_id)
    coordinator1.pipeline.queue.put(s3)
    coordinator1._drain_telemetry_queue()

    # Complete review
    coordinator1.review_alarm(evt_id, "Post-flight review remarks verified.", actor="Lead Reviewer OP")
    coordinator1.stop_run()
    coordinator1.close()
    view1.close()

    # Phase 2: Restart application with fresh coordinator and fresh AlarmCentreView on same DB
    coordinator2 = TelemetryCoordinator(db_path=db_file)
    view2 = AlarmCentreView()
    view2.set_coordinator(coordinator2)

    # Verify AlarmCentreView loaded the historical event from SQLite on startup
    assert view2.table.rowCount() == 1
    assert view2.table.item(0, 0).text() == evt_id
    assert view2.table.item(0, 7).text() == "REVIEWED"
    assert view2.table.item(0, 9).text() == "OP-INITIAL"
    assert view2.table.item(0, 10).text() == "Lead Reviewer OP"
    assert "Post-flight review remarks" in view2.table.item(0, 11).text()

    # Verify run dropdown contains the historical run
    assert view2.cb_run.count() >= 2  # 'ALL RUNS' + run_id
    view2.cb_run.setCurrentText(run_id)
    assert view2.table.rowCount() == 1

    coordinator2.close()
    view2.close()


def test_real_coordinator_dropout_and_recovery(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that default synthetic dropout rules trigger during a real coordinator run
    when a channel drops out, uses the rule's timeout, carries the real run_id, and recovers.
    """
    db_file = tmp_path / "coordinator_dropout_e2e.db"
    coordinator = TelemetryCoordinator(db_path=db_file)

    triggered_dropouts: list[EventRecord] = []
    cleared_dropouts: list[EventRecord] = []
    coordinator.alarm_triggered.connect(lambda e: triggered_dropouts.append(e) if "DROPOUT" in e.event_type else None)
    coordinator.alarm_cleared.connect(lambda e: cleared_dropouts.append(e) if "DROPOUT" in e.event_type else None)

    run_id = coordinator.start_new_run("Dropout Test Run", "Dropout Tester")

    # 1. Feed initial sample on CH-001 at t0
    t0 = datetime(2026, 11, 18, 15, 0, 0, tzinfo=timezone.utc)
    s1 = _make_sample("CH-001", 5000.0, ts=t0, seq=1, run_id=run_id)
    coordinator.pipeline.queue.put(s1)
    coordinator._drain_telemetry_queue()
    assert len(triggered_dropouts) == 0

    # 2. Advance time past rule threshold (1.5s) to t0 + 2.0s without feeding new samples
    now_stale = t0 + timedelta(seconds=2.0)
    drop_trig, _ = coordinator.alarm_engine.evaluate_dropout(current_time=now_stale, run_id=run_id)
    for evt in drop_trig:
        coordinator.storage_worker.enqueue_event_insert(evt)
        coordinator.alarm_triggered.emit(evt)

    assert len(triggered_dropouts) >= 1
    ch1_dropouts = [e for e in triggered_dropouts if e.channel_id == "CH-001"]
    assert len(ch1_dropouts) == 1
    d_evt = ch1_dropouts[0]
    assert d_evt.channel_id == "CH-001"
    assert d_evt.event_type == AlarmRuleType.DROPOUT.value
    assert d_evt.run_id == run_id
    assert run_id in d_evt.event_id
    assert d_evt.lifecycle_status == EventLifecycleState.ACTIVE

    # 3. Stream resumes on CH-001: new sample arrives at t0 + 2.5s -> Immediate Recovery!
    s2 = _make_sample("CH-001", 5020.0, ts=t0 + timedelta(seconds=2.5), seq=2, run_id=run_id)
    coordinator.pipeline.queue.put(s2)
    coordinator._drain_telemetry_queue()

    ch1_clears = [e for e in cleared_dropouts if e.channel_id == "CH-001"]
    assert len(ch1_clears) == 1
    assert ch1_clears[0].event_id == d_evt.event_id
    assert ch1_clears[0].lifecycle_status == EventLifecycleState.CLEARED

    coordinator.stop_run()
    coordinator.close()


def test_post_restart_acknowledgement_and_review(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that persisted events reloaded after an application restart can be:
    1. Acknowledged by an operator if ACTIVE, without KeyError.
    2. Reviewed by an engineer if CLEARED, without KeyError.
    Verify all updated lifecycle states, actors, and timestamps persist into SQLite.
    """
    db_file = tmp_path / "post_restart_lifecycle.db"

    # --- SESSION 1: Initial Run generates 1 ACTIVE and 1 CLEARED event ---
    coordinator1 = TelemetryCoordinator(db_path=db_file)
    run_id1 = coordinator1.start_new_run("Session 1 Run", "Session 1 Operator")

    # Stop and drain the background simulator before injecting deterministic synthetic events
    # so queued nominal samples do not race and auto-clear evt_active during stop_run().
    coordinator1.pipeline.stop()
    while coordinator1.pipeline.queue_depth > 0:
        coordinator1._drain_telemetry_queue()

    t0 = datetime(2026, 11, 18, 16, 0, 0, tzinfo=timezone.utc)

    # Event 1: Unacknowledged ACTIVE event
    evt_active = EventRecord(
        event_id=f"EVT-{run_id1}-CH-001-ACTIVE",
        run_id=run_id1,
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
    coordinator1.alarm_engine.hydrate_event(evt_active)
    coordinator1.storage_worker.enqueue_event_insert(evt_active)

    # Event 2: Normalized CLEARED event ready for engineering review
    t_clear = t0 + timedelta(seconds=10)
    evt_cleared = EventRecord(
        event_id=f"EVT-{run_id1}-CH-002-CLEARED",
        run_id=run_id1,
        channel_id="CH-002",
        rule_id="RULE-CH002-HIGH-WARN",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.WARNING,
        detected_timestamp=t0,
        cleared_timestamp=t_clear,
        observed_value=610.0,
        configured_limit=600.0,
        lifecycle_status=EventLifecycleState.CLEARED,
        acknowledgement_actor="OP-EARLY",
        acknowledgement_timestamp=t0 + timedelta(seconds=2),
    )
    coordinator1.alarm_engine.hydrate_event(evt_cleared)
    coordinator1.storage_worker.enqueue_event_insert(evt_cleared)

    coordinator1.storage_worker.flush(timeout=5.0)
    coordinator1.stop_run()
    coordinator1.close()

    # --- SESSION 2: App Restart (Fresh Coordinator and Fresh View) ---
    coordinator2 = TelemetryCoordinator(db_path=db_file)
    view2 = AlarmCentreView()
    view2.set_coordinator(coordinator2)

    # Both events must be visible in the reloaded view
    assert view2.table.rowCount() == 2
    row_active = 0 if view2.table.item(0, 0).text() == evt_active.event_id else 1
    row_cleared = 1 - row_active

    # 1. Acknowledge the historical ACTIVE event after restart
    view2.table.selectRow(row_active)
    ack_result = view2.acknowledge_selected_with_actor("Operator Restart OP")
    assert ack_result is not None
    assert ack_result.event_id == evt_active.event_id
    assert ack_result.lifecycle_status == EventLifecycleState.ACKNOWLEDGED
    assert ack_result.acknowledgement_actor == "Operator Restart OP"

    # 2. Review the historical CLEARED event after restart
    view2.table.selectRow(row_cleared)
    rev_result = view2.review_selected_with_note(
        "Post-restart analytical verification: transient spike within margin.",
        actor="Chief Propulsion Reviewer",
    )
    assert rev_result is not None
    assert rev_result.event_id == evt_cleared.event_id
    assert rev_result.lifecycle_status == EventLifecycleState.REVIEWED
    assert rev_result.review_actor == "Chief Propulsion Reviewer"
    assert "transient spike" in rev_result.review_note

    coordinator2.storage_worker.flush(timeout=5.0)
    coordinator2.close()
    view2.close()

    # --- SESSION 3: Verify Persistence in SQLite after Second Restart ---
    coordinator3 = TelemetryCoordinator(db_path=db_file)
    p_active = coordinator3.repository.get_event(evt_active.event_id)
    assert p_active is not None
    assert p_active.lifecycle_status == EventLifecycleState.ACKNOWLEDGED
    assert p_active.acknowledgement_actor == "Operator Restart OP"
    assert p_active.acknowledgement_timestamp is not None

    p_cleared = coordinator3.repository.get_event(evt_cleared.event_id)
    assert p_cleared is not None
    assert p_cleared.lifecycle_status == EventLifecycleState.REVIEWED
    assert p_cleared.review_actor == "Chief Propulsion Reviewer"
    assert p_cleared.review_timestamp is not None
    assert "transient spike" in p_cleared.review_note

    coordinator3.close()


def test_reviewer_identity_mandatory_and_no_defaults(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify that authentic reviewer identity is strictly required:
    1. Blank/whitespace reviewer identity is rejected by engine, coordinator, and view.
    2. Blank/whitespace review note is rejected.
    3. No made-up defaults ("Lead Analyst") are used.
    4. Legitimate entered reviewer identity and timestamp are saved and persist into SQLite.
    """
    db_file = tmp_path / "mandatory_reviewer.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    view = AlarmCentreView()
    view.set_coordinator(coordinator)

    run_id = coordinator.start_new_run("Reviewer Identity Test", "Tester")
    t0 = datetime(2026, 11, 18, 17, 0, 0, tzinfo=timezone.utc)
    evt_id = f"EVT-{run_id}-CH-001-REV-TEST"

    evt = EventRecord(
        event_id=evt_id,
        run_id=run_id,
        channel_id="CH-001",
        rule_id="RULE-CH001-HIGH-CRIT",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.CRITICAL,
        detected_timestamp=t0,
        cleared_timestamp=t0 + timedelta(seconds=5),
        observed_value=8700.0,
        configured_limit=8500.0,
        lifecycle_status=EventLifecycleState.CLEARED,
    )
    coordinator.alarm_engine.hydrate_event(evt)
    coordinator.storage_worker.enqueue_event_insert(evt)
    coordinator.storage_worker.flush(timeout=5.0)

    view.load_persisted_events()
    assert view.table.rowCount() == 1
    view.table.selectRow(0)

    # 1. Blank actor rejected by view
    with pytest.raises(ValueError, match="Reviewing engineer identification is mandatory"):
        view.review_selected_with_note("Valid remarks", actor="")

    with pytest.raises(ValueError, match="Reviewing engineer identification is mandatory"):
        view.review_selected_with_note("Valid remarks", actor="   ")

    # 2. Blank actor rejected by coordinator
    with pytest.raises(ValueError, match="Reviewing engineer identification is mandatory"):
        coordinator.review_alarm(evt_id, "Valid remarks", actor="")

    with pytest.raises(ValueError, match="Reviewing engineer identification is mandatory"):
        coordinator.review_alarm(evt_id, "Valid remarks", actor="   ")

    # 3. Blank remarks rejected by engine
    with pytest.raises(ValueError, match="remarks are mandatory"):
        coordinator.review_alarm(evt_id, "", actor="Dr. Pratik")

    with pytest.raises(ValueError, match="remarks are mandatory"):
        coordinator.review_alarm(evt_id, "   ", actor="Dr. Pratik")

    # 4. Legitimate entered identity succeeds
    actual_engineer = "Pratik Jawale (Lead Avionics)"
    t_before = datetime.now(timezone.utc)
    updated = view.review_selected_with_note(
        "Sensor recalibration verified: thermal transient within design limits.",
        actor=actual_engineer,
    )
    assert updated is not None
    assert updated.lifecycle_status == EventLifecycleState.REVIEWED
    assert updated.review_actor == actual_engineer
    assert updated.review_timestamp is not None
    assert updated.review_timestamp >= t_before

    coordinator.storage_worker.flush(timeout=5.0)

    # 5. Verify persisted row in SQLite has the authentic reviewer identity
    persisted = coordinator.repository.get_event(evt_id)
    assert persisted is not None
    assert persisted.lifecycle_status == EventLifecycleState.REVIEWED
    assert persisted.review_actor == actual_engineer
    assert persisted.review_timestamp == updated.review_timestamp
    assert "Sensor recalibration" in persisted.review_note

    coordinator.stop_run()
    coordinator.close()
    view.close()


def test_alarm_limit_editor_crud_persistence_and_trigger(tmp_path: Path):
    """
    STAGE 1 #7 ACCEPTANCE TEST:
    Verify operators can view, create, edit, enable/disable, and delete custom alarm rules
    for arbitrary non-demo channels via AlarmCentreView, with SQLite persistence across restarts
    and FK-safe deactivation for rules referenced by historical events.
    """
    QApplication.instance() or QApplication([])
    db_file = tmp_path / "custom_alarm_rules.db"

    # 1. Create custom rule on a non-demo channel via AlarmCentreView editor
    coord1 = TelemetryCoordinator(db_path=db_file)
    view1 = AlarmCentreView()
    view1.set_coordinator(coord1)
    initial_count = view1.rules_table.rowCount()
    assert initial_count >= 8

    view1.tabs.setCurrentIndex(1)
    view1.prepare_new_rule()
    view1.txt_rule_id.setText("RULE-CUSTOM-PT101-CRIT")
    view1.cb_rule_channel.setCurrentText("PT_CHAMBER_101")
    view1.cb_rule_type.setCurrentText(AlarmRuleType.THRESHOLD_HIGH.value)
    view1.cb_rule_severity.setCurrentText(EventSeverity.CRITICAL.value)
    view1.spin_threshold.setValue(4200.0)
    view1.spin_hysteresis.setValue(100.0)
    view1.spin_persistence.setValue(0.05)
    view1.spin_window.setValue(2.5)
    view1.txt_rule_desc.setText("Custom hot-fire chamber pressure limit")

    saved_rule = view1.save_rule_from_editor(actor="Stand Engineer")
    assert saved_rule.rule_id == "RULE-CUSTOM-PT101-CRIT"
    assert saved_rule.channel_id == "PT_CHAMBER_101"
    assert saved_rule.threshold_value == 4200.0
    assert saved_rule.window_seconds == 2.5
    assert saved_rule.is_synthetic is False
    assert view1.rules_table.rowCount() == initial_count + 1
    assert view1.cb_channel.findText("PT_CHAMBER_101") >= 0

    # Also create an unused scratch rule to verify true deletion
    view1.prepare_new_rule()
    view1.txt_rule_id.setText("RULE-SCRATCH-DELETE")
    view1.cb_rule_channel.setCurrentText("TC_NOZZLE")
    view1.spin_threshold.setValue(900.0)
    view1.save_rule_from_editor(actor="Stand Engineer")
    assert view1.rules_table.rowCount() == initial_count + 2

    # Edit an existing preset rule threshold
    preset_rule = coord1.alarm_engine.rules["RULE-CH001-HIGH-WARN"]
    view1._load_rule_into_editor(preset_rule)
    view1.spin_threshold.setValue(7900.0)
    view1.save_rule_from_editor(actor="Stand Engineer")

    coord1.close()
    view1.close()

    # 2. Restart TelemetryCoordinator & AlarmCentreView: custom rules + edits must reload from SQLite
    coord2 = TelemetryCoordinator(db_path=db_file)
    view2 = AlarmCentreView()
    view2.set_coordinator(coord2)
    assert "RULE-CUSTOM-PT101-CRIT" in coord2.alarm_engine.rules
    reloaded = coord2.alarm_engine.rules["RULE-CUSTOM-PT101-CRIT"]
    assert reloaded.threshold_value == 4200.0
    assert reloaded.window_seconds == 2.5
    assert coord2.alarm_engine.rules["RULE-CH001-HIGH-WARN"].threshold_value == 7900.0

    # 3. Verify custom rule actually evaluates incoming samples for custom channel PT_CHAMBER_101
    t0 = datetime(2026, 11, 30, 12, 0, 0, tzinfo=timezone.utc)
    s1 = MeasurementRecord(
        run_id="RUN-CUSTOM-01",
        channel_id="PT_CHAMBER_101",
        sensor_id="PT-101",
        sequence_number=0,
        source_timestamp=t0,
        receive_timestamp=t0,
        raw_value=4.35,
        raw_unit="V",
        engineering_value=4350.0,
        engineering_unit="kPa",
        quality_status=0,
    )
    s2 = s1.model_copy(
        update={
            "sequence_number": 1,
            "source_timestamp": t0 + timedelta(seconds=0.1),
            "receive_timestamp": t0 + timedelta(seconds=0.1),
        }
    )
    trig1, _ = coord2.alarm_engine.evaluate_measurement(s1)
    assert trig1 == []  # Persistence 0.05s not yet elapsed
    trig2, _ = coord2.alarm_engine.evaluate_measurement(s2)
    assert len(trig2) == 1
    assert trig2[0].rule_id == "RULE-CUSTOM-PT101-CRIT"

    # Persist the triggered event so deleting the referenced rule tests FK-safe deactivation
    from astro_test.contracts.run import RunState, TestRunRecord
    coord2.repository.create_run(
        TestRunRecord(run_id="RUN-CUSTOM-01", name="Custom Rule Run", operator="Stand Engineer", status=RunState.COMPLETED)
    )
    coord2.repository.register_alarm_rule(
        rule_id="RULE-CUSTOM-PT101-CRIT",
        rule_version="1.0.0",
        rule_type="THRESHOLD_HIGH",
        severity="CRITICAL",
        threshold_value=4200.0,
        channel_id="PT_CHAMBER_101",
    )
    coord2.repository.insert_event(trig2[0])

    # Delete referenced rule -> deactivated, NOT crashed by FK constraint
    row_ref = next(
        r for r in range(view2.rules_table.rowCount())
        if view2.rules_table.item(r, 0).text() == "RULE-CUSTOM-PT101-CRIT"
    )
    view2.rules_table.selectRow(row_ref)
    assert view2.delete_selected_rule(actor="Stand Engineer") == "deactivated"
    assert coord2.alarm_engine.rules["RULE-CUSTOM-PT101-CRIT"].is_active is False

    # Delete unreferenced scratch rule -> cleanly deleted from engine and SQLite
    row_del = next(
        r for r in range(view2.rules_table.rowCount())
        if view2.rules_table.item(r, 0).text() == "RULE-SCRATCH-DELETE"
    )
    view2.rules_table.selectRow(row_del)
    assert view2.delete_selected_rule(actor="Stand Engineer") == "deleted"
    assert "RULE-SCRATCH-DELETE" not in coord2.alarm_engine.rules

    coord2.close()
    view2.close()
