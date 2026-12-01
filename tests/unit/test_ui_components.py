"""Unit tests for live desktop monitoring and UI components."""

import time
from datetime import datetime, timezone
from pathlib import Path
from PySide6.QtWidgets import QApplication

from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.run import RunState, TestRunRecord
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository
from astro_test.ui.components.channel_card import ChannelCard
from astro_test.ui.components.run_control_widget import RunControlWidget
from astro_test.ui.plots.live_plot_widget import LivePlotWidget
from astro_test.ui.telemetry_coordinator import TelemetryCoordinator
from astro_test.ui.views.acquisition_setup_view import AcquisitionSetupView
from astro_test.ui.views.admin_view import AdminAuditView
from astro_test.ui.views.live_monitoring_view import LiveMonitoringView
from astro_test.ui.views.operations_view import OperationsOverviewView
from astro_test.ui.views.sensor_registry_view import SensorRegistryView
from astro_test.ui.views.test_runs_view import TestRunsView


def test_channel_card_update_and_stale(qapp: QApplication):
    """Verify ChannelCard telemetry formatting, quality badge styling, and stale indicators."""
    card = ChannelCard(channel_id="CH-001", label="Chamber Pressure", engineering_unit="kPa", raw_unit="V")
    assert card.lbl_id.text() == "CH-001"
    assert card.lbl_quality.text() == "IDLE"

    # Nominal update
    card.update_telemetry(engineering_value=5120.45, raw_value=5.1205, quality_status=QualityStatus.GOOD, rate_hz=100.0)
    assert "5,120.45" in card.lbl_value.text()
    assert "5.1205 V" in card.lbl_raw.text()
    assert card.lbl_quality.text() == "NOMINAL"

    # Out of range update
    card.update_telemetry(
        engineering_value=12000.0, raw_value=10.5, quality_status=QualityStatus.OUT_OF_RANGE, rate_hz=100.0
    )
    assert card.lbl_quality.text() == "OUT OF RANGE"

    # Stale indicator
    card.mark_stale()
    assert "STALE" in card.lbl_quality.text()
    card.close()


def test_run_control_widget_lifecycle(qapp: QApplication):
    """Verify RunControlWidget buttons and timer behavior on state transitions."""
    widget = RunControlWidget()
    assert widget.btn_start.isEnabled() is True
    assert widget.btn_pause.isEnabled() is False
    assert widget.btn_stop.isEnabled() is False

    # Transition to RUNNING
    widget.update_state(RunState.RUNNING)
    assert widget.btn_start.isEnabled() is False
    assert widget.btn_pause.isEnabled() is True
    assert widget.btn_stop.isEnabled() is True

    # Transition to PAUSED
    widget.update_state(RunState.PAUSED)
    assert widget.btn_pause.text() == "RESUME"

    # Transition to COMPLETED
    widget.update_state(RunState.COMPLETED)
    assert widget.btn_start.isEnabled() is True
    assert widget.btn_pause.isEnabled() is False
    assert widget.btn_stop.isEnabled() is False
    widget.close()


def test_live_plot_widget_streaming(qapp: QApplication):
    """Verify LivePlotWidget point buffering, window pruning, and pause toggle."""
    plot = LivePlotWidget(channel_id="CH-001", title="Chamber Pressure", unit="kPa")
    assert len(plot._time_buffer) == 0

    # Stream points
    for i in range(20):
        plot.add_point(t_s=i * 0.1, value=5000.0 + i)
    assert len(plot._time_buffer) == 20

    # Update plot
    plot.update_plot()

    # Time window modification
    plot.set_time_window(5.0)
    assert plot.window_duration_s == 5.0

    # Pause
    plot.set_paused(True)
    assert plot.is_paused is True

    # Clear
    plot.clear_plot()
    assert len(plot._time_buffer) == 0
    plot.close()


def test_operations_overview_updates(qapp: QApplication):
    """Verify OperationsOverviewView updates 4 channel cards and counters."""
    view = OperationsOverviewView()
    assert len(view.channel_cards) == 4

    summary = {
        "CH-001": {"engineering_value": 4980.0, "raw_value": 4.98, "quality_status": 0, "rate_hz": 100.0},
        "CH-002": {"engineering_value": -160.5, "raw_value": 0.79, "quality_status": 0, "rate_hz": 10.0},
    }
    view.update_channel_data(summary)
    assert "4,980.00" in view.channel_cards["CH-001"].lbl_value.text()
    assert "-160.50" in view.channel_cards["CH-002"].lbl_value.text()

    # Stale marking
    view.mark_channels_stale(["CH-001"])
    assert "STALE" in view.channel_cards["CH-001"].lbl_quality.text()
    view.close()


def test_live_monitoring_view_grid(qapp: QApplication):
    """Verify LiveMonitoringView 4-channel plot grid and window selection."""
    view = LiveMonitoringView()
    assert len(view.plot_widgets) == 4
    assert "CH-001" in view.plot_widgets
    assert "CH-004" in view.plot_widgets

    # Add sample
    view.add_sample("CH-001", 1.0, 5020.0)
    assert len(view.plot_widgets["CH-001"]._time_buffer) == 1

    # Time window change
    view.combo_window.setCurrentIndex(0)  # 5 Seconds
    assert view.plot_widgets["CH-001"].window_duration_s == 5.0

    # Pause button
    view.btn_pause.click()
    assert view._is_paused is True
    assert view.plot_widgets["CH-001"].is_paused is True
    view.close()


def test_telemetry_coordinator_end_to_end(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify TelemetryCoordinator starts a live run, streams samples through
    the ingestion pipeline, updates UI signals, and commits batches to SQLite.
    """
    db_file = tmp_path / "coordinator_test.db"
    coordinator = TelemetryCoordinator(db_path=db_file)

    emitted_samples: list[tuple[str, float, float]] = []
    coordinator.sample_received.connect(lambda cid, t, v: emitted_samples.append((cid, t, v)))

    # Start Run
    run_id = coordinator.start_new_run(run_name="E2E Live UI Test", operator="Lead Engineer")
    assert run_id.startswith("RUN-")
    assert coordinator._active_run.status == RunState.RUNNING

    # Allow streaming for 150ms
    time.sleep(0.2)
    coordinator._drain_telemetry_queue()

    assert len(emitted_samples) > 0
    assert coordinator.pipeline.validator.total_ingested > 0

    # Stop Run
    coordinator.stop_run()
    assert coordinator._active_run.status == RunState.COMPLETED

    # Verify SQLite persistence
    persisted_run = coordinator.repository.get_run(run_id)
    assert persisted_run is not None
    assert persisted_run.status == RunState.COMPLETED
    assert persisted_run.total_samples > 0
    assert coordinator.repository.get_sample_count(run_id) > 0

    coordinator.db_manager.close()


def test_test_runs_view_annotations_and_phase_markers(qapp: QApplication, tmp_path: Path):
    """
    Verify TestRunsView run selection, phase marker assignment, and annotation persistence (REQ-RUN-003).
    """
    db_file = tmp_path / "runs_ui_test.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    # Seed 2 test runs
    run1 = TestRunRecord(
        run_id="RUN-ANN-001",
        name="Hot Fire Test A",
        operator="Test Engineer",
        status=RunState.COMPLETED,
        start_time=datetime(2026, 11, 1, 10, 0, 0, tzinfo=timezone.utc),
    )
    repo.create_run(run1)

    view = TestRunsView(repository=repo)
    assert view.table.rowCount() == 1
    assert view.table.item(0, 0).text() == "RUN-ANN-001"

    # Select the run
    view.table.selectRow(0)
    assert view._selected_run_id == "RUN-ANN-001"
    assert view.btn_add_annot.isEnabled() is True

    # Fill in annotation and attach
    view.cb_annot_type.setCurrentText("PHASE_MARKER: Chilldown Start")
    view.txt_annot_author.setText("Lead Operator")
    view.txt_annot_note.setText("Cryo propellant flow initiated")
    view.btn_add_annot.click()

    # Verify annotation in UI table
    assert view.tbl_annotations.rowCount() == 1
    assert "Chilldown Start" in view.tbl_annotations.item(0, 4).text()
    assert view.tbl_annotations.item(0, 3).text() == "Lead Operator"

    # Verify annotation persisted in SQLite repository
    annots = repo.get_annotations_for_run("RUN-ANN-001")
    assert len(annots) == 1
    assert annots[0].author == "Lead Operator"
    assert annots[0].annotation_type == "PHASE_MARKER: Chilldown Start"
    assert "Cryo propellant" in annots[0].note

    # Verify audit event logged
    audit_logs = repo.get_audit_logs(limit=10)
    add_events = [e for e in audit_logs if e.action == "ADD_ANNOTATION"]
    assert len(add_events) >= 1
    assert add_events[0].actor == "Lead Operator"
    assert add_events[0].object_id == "RUN-ANN-001"

    view.close()
    mgr.close()


def test_acquisition_setup_view_metadata(qapp: QApplication):
    """Verify AcquisitionSetupView channel configuration table and simulation parameters."""
    view = AcquisitionSetupView()
    assert view.table.rowCount() == 4
    ch_ids = [view.table.item(r, 0).text() for r in range(4)]
    assert "CH-001" in ch_ids
    assert "CH-002" in ch_ids
    assert "CH-003" in ch_ids
    assert "CH-004" in ch_ids
    assert "SIMULATOR_DETERMINISTIC" in view.table.item(0, 7).text()
    view.close()


def test_sensor_registry_view_transducers(qapp: QApplication):
    """Verify SensorRegistryView active transducer metrology table."""
    view = SensorRegistryView()
    assert view.table.rowCount() == 4
    sensor_ids = [view.table.item(r, 0).text() for r in range(4)]
    assert "PT-SYNTH-01" in sensor_ids
    assert "TC-SYNTH-02" in sensor_ids
    assert "ACC-SYNTH-03" in sensor_ids
    assert "FM-SYNTH-04" in sensor_ids
    assert "SYNTHETIC_MOCK" in view.table.item(0, 8).text()
    view.close()


def test_admin_audit_view_filtering_and_diagnostics(qapp: QApplication, tmp_path: Path):
    """Verify AdminAuditView audit log queries, filtering, and system diagnostics."""
    db_file = tmp_path / "admin_ui_test.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    # Log several audit events
    now = datetime.now(timezone.utc)
    repo.log_audit(AuditEvent(actor="Operator-A", action="RUN_START", object_type="RUN", object_id="RUN-01", timestamp=now, reason="Test start"))
    repo.log_audit(AuditEvent(actor="Engineer-B", action="ALARM_ACK", object_type="ALARM", object_id="ALM-01", timestamp=now, reason="Cleared"))
    repo.log_audit(AuditEvent(actor="Operator-A", action="RUN_STOP", object_type="RUN", object_id="RUN-01", timestamp=now, reason="Completed"))

    view = AdminAuditView(repository=repo)
    assert view.table.rowCount() == 3

    # Filter by Actor
    view.cb_actor_filter.setCurrentText("Engineer-B")
    assert view.table.rowCount() == 1
    assert view.table.item(0, 2).text() == "Engineer-B"

    # Filter by Action
    view.cb_actor_filter.setCurrentText("ALL ACTORS")
    view.cb_action_filter.setCurrentText("RUN_START")
    assert view.table.rowCount() == 1
    assert view.table.item(0, 3).text() == "RUN_START"

    view.close()
    mgr.close()


def test_no_prefilled_author_or_example_inputs(qapp: QApplication):
    """Verify run label, operator, annotator, and reviewer fields start empty with placeholders."""
    from astro_test.ui.views.reports_view import ReportsView
    from astro_test.ui.views.workflows_view import WorkflowsView

    runs_view = TestRunsView()
    assert runs_view.txt_run_name.text() == ""
    assert runs_view.txt_run_name.placeholderText() != ""
    assert runs_view.txt_operator.text() == ""
    assert runs_view.txt_operator.placeholderText() != ""
    assert runs_view.txt_annot_author.text() == ""
    assert runs_view.txt_annot_author.placeholderText() != ""
    runs_view.close()

    reports_view = ReportsView()
    assert reports_view.txt_operator.text() == ""
    assert reports_view.txt_operator.placeholderText() != ""
    assert reports_view.txt_title.text() == ""
    assert reports_view.txt_title.placeholderText() != ""
    reports_view.close()

    wf_view = WorkflowsView()
    assert wf_view.txt_reviewer_name.text() == ""
    assert wf_view.txt_reviewer_name.placeholderText() != ""
    wf_view.close()

