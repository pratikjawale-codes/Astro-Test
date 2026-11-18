"""Unit and integration tests for Advisory Alarm & Event Centre UI (Stage 6)."""

import csv
import threading
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication

from astra_test.contracts.alarm_rule import AlarmRule, AlarmRuleType
from astra_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.quality_status import QualityStatus
from astra_test.contracts.run import RunState
from astra_test.ui.main_window import MainWindow
from astra_test.ui.telemetry_coordinator import TelemetryCoordinator
from astra_test.ui.views.alarm_centre_view import AlarmCentreView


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
    t_start = datetime(2026, 11, 18, 14, 0, 0, tzinfo=timezone.utc)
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
