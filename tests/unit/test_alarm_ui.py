"""Unit and integration tests for Advisory Alarm & Event Centre UI (Stage 6)."""

import csv
import time
from datetime import datetime, timezone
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
    post-test analytical review with audit trail persistence.
    """
    db_file = tmp_path / "alarm_ui_test.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    view = AlarmCentreView()
    view.set_coordinator(coordinator)

    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    event1 = EventRecord(
        event_id="EVT-CH-001-0001",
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
    assert view.table.item(0, 0).text() == "EVT-CH-001-0001"
    assert view.table.item(0, 1).text() == "CRITICAL"
    assert view.table.item(0, 7).text() == "ACTIVE"
    assert view.card_active.lbl_val.text() == "1"
    assert view.card_crit.lbl_val.text() == "1"

    # Select row and inspect detail audit trail
    view.table.selectRow(0)
    assert "EVT-CH-001-0001" in view.txt_detail.toPlainText()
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
    reviewed_event = view.review_selected_with_note("Root cause: Nominal igniter acoustic pressure wave.")
    assert reviewed_event is not None
    assert reviewed_event.lifecycle_status == EventLifecycleState.REVIEWED
    assert "Nominal igniter acoustic" in reviewed_event.review_note
    assert view.table.item(0, 7).text() == "REVIEWED"
    assert "Nominal igniter acoustic" in view.table.item(0, 10).text()

    coordinator.close()
    view.close()


def test_alarm_centre_filtering(qapp: QApplication):
    """Verify AlarmCentreView filtering by severity, status, channel, and search text."""
    view = AlarmCentreView()

    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    e1 = EventRecord(
        event_id="EVT-CH-001-0001",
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
        event_id="EVT-CH-002-0002",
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
    assert view.table.item(0, 0).text() == "EVT-CH-001-0001"

    # Reset severity, filter by Status = CLEARED
    view.cb_severity.setCurrentText("ALL")
    view.cb_status.setCurrentText("CLEARED")
    assert view.table.rowCount() == 1
    assert view.table.item(0, 0).text() == "EVT-CH-002-0002"

    # Reset status, filter by Channel = CH-001
    view.cb_status.setCurrentText("ALL")
    view.cb_channel.setCurrentText("CH-001")
    assert view.table.rowCount() == 1
    assert view.table.item(0, 0).text() == "EVT-CH-001-0001"

    # Filter by search string
    view.cb_channel.setCurrentText("ALL")
    view.txt_search.setText("RULE-CH002")
    assert view.table.rowCount() == 1
    assert view.table.item(0, 0).text() == "EVT-CH-002-0002"

    view.close()


def test_alarm_centre_export_csv(qapp: QApplication, tmp_path: Path):
    """Verify AlarmCentreView exports event logs to compliant CSV format."""
    view = AlarmCentreView()
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    e1 = EventRecord(
        event_id="EVT-CH-001-0001",
        run_id="RUN-1",
        channel_id="CH-001",
        rule_id="RULE-CH001-HIGH-CRIT",
        rule_version="1.0.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.CRITICAL,
        detected_timestamp=t0,
        observed_value=8700.0,
        configured_limit=8500.0,
        lifecycle_status=EventLifecycleState.ACTIVE,
    )
    view._on_alarm_event_updated(e1)

    export_path = tmp_path / "test_events.csv"
    count = view.export_events_to_csv(export_path)
    assert count == 1
    assert export_path.exists()

    with open(export_path, "r", encoding="utf-8") as f:
        reader = list(csv.DictReader(f))
        assert len(reader) == 1
        assert reader[0]["event_id"] == "EVT-CH-001-0001"
        assert reader[0]["severity"] == "CRITICAL"
        assert reader[0]["lifecycle_status"] == "ACTIVE"
        assert float(reader[0]["observed_value"]) == 8700.0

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
        event_id="EVT-CH-003-0001",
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
        event_id="EVT-CH-001-0002",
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
    Verify live measurement stream triggers alarm, persists event to SQLite,
    and updates run summary total_events count upon stop_run.
    """
    db_file = tmp_path / "coordinator_alarm_e2e.db"
    coordinator = TelemetryCoordinator(db_path=db_file)

    triggered_signals: list[EventRecord] = []
    coordinator.alarm_triggered.connect(lambda e: triggered_signals.append(e))

    run_id = coordinator.start_new_run("Alarm E2E Test", "Test Lead")

    # Feed samples exceeding CH-001 HIGH-WARN threshold (7500 kPa)
    # Rule requires persistence >= 0.1s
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
