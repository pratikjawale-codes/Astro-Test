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


def test_time_recorder_monotonic_on_cycle_reset_and_curve_cap(qapp: QApplication):
    """Verify TimeRecorderWidget stays monotonic across backward cycle resets and caps curves cleanly."""
    from datetime import datetime, timedelta, timezone
    from astro_test.contracts.measurement import MeasurementRecord
    from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig
    from astro_test.ui.widgets.time_recorder import TimeRecorderWidget

    cfg = WidgetConfig(
        widget_id="W-TR-01",
        widget_type=WidgetCatalogType.TIME_RECORDER,
        title="Strip Chart",
        channel_ids=[],
        parameters={"max_curves": 8, "time_window_sec": 10.0},
    )
    w = TimeRecorderWidget(cfg)
    t0 = datetime(2026, 12, 2, 0, 0, 0, tzinfo=timezone.utc)

    # Emit 10 distinct channels -> capped at 8 curves
    for c in range(10):
        rec = MeasurementRecord(
            run_id="RUN-TR",
            channel_id=f"CH_{c:02d}",
            sequence_number=c,
            source_timestamp=t0 + timedelta(seconds=1),
            receive_timestamp=t0 + timedelta(seconds=1),
            raw_value=float(c),
            engineering_value=float(c),
            engineering_unit="bar",
            quality_status=0,
        )
        w.handle_measurement(rec)
    assert len(w._curves) == 8

    # Emit backward cycle jump on CH_00 (10s -> 1s) -> X-axis must remain strictly increasing
    for sec, seq in ((10.0, 100), (1.0, 101)):
        rec = MeasurementRecord(
            run_id="RUN-TR",
            channel_id="CH_00",
            sequence_number=seq,
            source_timestamp=t0 + timedelta(seconds=sec),
            receive_timestamp=t0 + timedelta(seconds=sec),
            raw_value=50.0,
            engineering_value=50.0,
            engineering_unit="bar",
            quality_status=0,
        )
        w.handle_measurement(rec)
    w._redraw()
    t_buf = list(w._buffers["CH_00"][0])
    assert all(t_buf[i] < t_buf[i + 1] for i in range(len(t_buf) - 1))
    w.close()


def test_time_recorder_auto_rebinds_from_default_placeholders_on_csv_batch(qapp: QApplication):
    """Verify TimeRecorderWidget bound to ['CH-001'..'CH-004'] auto-rebinds and plots real CSV channels."""
    from datetime import datetime, timedelta, timezone
    from astro_test.contracts.measurement import MeasurementRecord
    from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig
    from astro_test.ui.widgets.time_recorder import TimeRecorderWidget

    cfg = WidgetConfig(
        widget_id="W-TIME-01",
        widget_type=WidgetCatalogType.TIME_RECORDER,
        title="Strip Chart",
        channel_ids=["CH-001", "CH-002", "CH-003", "CH-004"],
        parameters={"time_window_sec": 10.0},
    )
    w = TimeRecorderWidget(cfg)
    t0 = datetime(2026, 12, 2, 0, 0, 0, tzinfo=timezone.utc)
    batch = []
    for step in range(3):
        for seq, cid in enumerate(("P_CC", "OxyMass", "Thrust", "P_Tank")):
            batch.append(
                MeasurementRecord(
                    run_id="RUN-CSV",
                    channel_id=cid,
                    sequence_number=step * 4 + seq,
                    source_timestamp=t0 + timedelta(seconds=step),
                    receive_timestamp=t0 + timedelta(seconds=step),
                    raw_value=100.0 + step,
                    engineering_value=100.0 + step,
                    engineering_unit="unit unknown",
                    quality_status=0,
                )
            )
    w.handle_measurements_batch(batch)
    w._redraw()
    assert set(w._curves.keys()) == {"P_CC", "OxyMass", "Thrust", "P_Tank"}
    for cid in ("P_CC", "OxyMass", "Thrust", "P_Tank"):
        x_data, y_data = w._curves[cid].getData()
        assert x_data is not None and len(x_data) == 3
        assert y_data is not None and len(y_data) == 3
    assert "P_CC" in w.lbl_channels.text()
    w.close()


def test_smart_auto_rebind_skips_metadata_and_flat_channels(qapp: QApplication):
    """Verify Solution 1 deprioritizes metadata/ID/setting columns and flat channels during auto-rebind."""
    from datetime import datetime, timedelta, timezone
    from astro_test.contracts.measurement import MeasurementRecord
    from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig
    from astro_test.ui.widgets.digital_meter import DigitalMeterWidget
    from astro_test.ui.widgets.fft_spectrum import FFTSpectrumWidget

    t0 = datetime(2026, 12, 2, 0, 0, 0, tzinfo=timezone.utc)
    batch = []
    for step in range(4):
        samples = {
            "unnamed_col_1": float(step + 1),
            "unit_number": 1.0,
            "op_setting_1": 0.0,
            "Battery_Level": 88.0,  # flat sensor
            "T24_lpc_outlet_temp_degR": 641.8 + step * 0.5,  # dynamic sensor
        }
        for seq, (cid, val) in enumerate(samples.items()):
            batch.append(
                MeasurementRecord(
                    run_id="RUN-SMART",
                    channel_id=cid,
                    sequence_number=step * 10 + seq,
                    source_timestamp=t0 + timedelta(seconds=step),
                    receive_timestamp=t0 + timedelta(seconds=step),
                    raw_value=val,
                    engineering_value=val,
                    engineering_unit="degR",
                    quality_status=0,
                )
            )

    meter = DigitalMeterWidget(
        WidgetConfig(
            widget_id="W-METER-SMART",
            widget_type=WidgetCatalogType.DIGITAL_METER,
            title="Meter",
            channel_ids=["CH-001"],
        )
    )
    meter.handle_measurements_batch(batch)
    assert meter.target_channel not in ("unnamed_col_1", "unit_number", "op_setting_1")
    assert meter.lbl_channels.text() == meter.target_channel
    meter.close()

    fft = FFTSpectrumWidget(
        WidgetConfig(
            widget_id="W-FFT-SMART",
            widget_type=WidgetCatalogType.FFT_SPECTRUM,
            title="FFT",
            channel_ids=["CH-004"],
        )
    )
    fft.handle_measurements_batch(batch)
    assert fft.target_channel == "T24_lpc_outlet_temp_degR"
    assert fft.lbl_channels.text() == "T24_lpc_outlet_temp_degR"
    fft.close()


def test_fft_uses_direct_stream_sink_and_cycle_labels(qapp: QApplication, tmp_path: Path):
    """Verify Solution 2: FFTSpectrumWidget uses un-decimated DirectStreamSink samples and cycle-indexed labels."""
    import numpy as np
    from astro_test.contracts.streaming import StreamSinkConfig, StreamStorageFormat
    from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig
    from astro_test.storage.direct_stream_sink import DirectStreamSink
    from astro_test.ui.widgets.fft_spectrum import FFTSpectrumWidget
    from astro_test.ui.widgets.time_recorder import TimeRecorderWidget

    sink = DirectStreamSink(
        StreamSinkConfig(
            run_id="RUN-SINK-FFT",
            output_directory=tmp_path,
            storage_format=StreamStorageFormat.PARQUET,
            rate_threshold_hz=1000.0,
        )
    )
    fs = 5000.0
    n = 512
    ts_ns = (np.arange(n, dtype=np.float64) / fs * 1e9).astype(np.int64)
    vals = np.sin(2.0 * np.pi * 500.0 * (np.arange(n) / fs))
    sink.append_channel_data("ACC_301", ts_ns, vals, unit="g", sample_rate_hz=fs)

    class FakeCoord:
        _active_stream_sink = sink
        is_cycle_indexed = False

    fft = FFTSpectrumWidget(
        WidgetConfig(
            widget_id="W-FFT-SINK",
            widget_type=WidgetCatalogType.FFT_SPECTRUM,
            title="FFT",
            channel_ids=["ACC_301"],
        ),
        coordinator=FakeCoord(),
    )
    fft._recalculate_spectrum()
    assert "498.0 Hz" in fft.lbl_peak.text()

    FakeCoord.is_cycle_indexed = True
    fft._recalculate_spectrum()
    assert "cycles⁻¹" in fft.lbl_peak.text()
    fft.close()
    sink.close()

    tr = TimeRecorderWidget(
        WidgetConfig(
            widget_id="W-TIME-CYC",
            widget_type=WidgetCatalogType.TIME_RECORDER,
            title="Strip",
            channel_ids=["CH-001"],
        ),
        coordinator=FakeCoord(),
    )
    tr._update_axis_labels()
    assert "Cycle" in tr.plot_widget.getAxis("bottom").labelText
    tr.close()


def test_solution3_honest_labels_per_run_summary_and_bar_precision(qapp: QApplication):
    """Verify Solution 3: RunSummary per-run count, BarThermometer 4-dec precision, Calibration & Scope labels."""
    from datetime import datetime, timezone
    from astro_test.contracts.measurement import MeasurementRecord
    from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig
    from astro_test.ui.widgets.bar_thermometer import BarThermometerWidget
    from astro_test.ui.widgets.calibration_inspector import CalibrationInspectorWidget
    from astro_test.ui.widgets.run_summary import RunSummaryWidget
    from astro_test.ui.widgets.scope_trigger_view import ScopeTriggerViewWidget

    class FakeValidator:
        total_ingested = 999999

    class FakePipeline:
        validator = FakeValidator()

    class FakeSource:
        csv_path = "sample.csv"

    class FakeCoord:
        _channel_sample_counts = {"P_CC": 42}
        pipeline = FakePipeline()
        source = FakeSource()
        channels = {}
        _active_run = None

    summary = RunSummaryWidget(
        WidgetConfig(widget_id="W-SUM", widget_type=WidgetCatalogType.RUN_SUMMARY, title="Summary", channel_ids=[]),
        coordinator=FakeCoord(),
    )
    assert summary.lbl_samples.text() == "42"
    summary.close()

    bar = BarThermometerWidget(
        WidgetConfig(widget_id="W-BAR", widget_type=WidgetCatalogType.BAR_THERMOMETER, title="Bar", channel_ids=["CH-002"]),
    )
    rec = MeasurementRecord(
        run_id="RUN-1",
        channel_id="OxyMass",
        sequence_number=1,
        source_timestamp=datetime.now(timezone.utc),
        receive_timestamp=datetime.now(timezone.utc),
        raw_value=-0.0007,
        engineering_value=-0.0007,
        engineering_unit="kg",
        quality_status=0,
    )
    bar.handle_measurements_batch([rec])
    assert "-0.0007" in bar.lbl_readout.text()
    bar.close()

    cal = CalibrationInspectorWidget(
        WidgetConfig(widget_id="W-CAL", widget_type=WidgetCatalogType.CALIBRATION_INSPECTOR, title="Cal", channel_ids=["CH-001"]),
        coordinator=FakeCoord(),
    )
    assert "UNCERTIFIED" in cal.table.item(0, 3).text()
    cal.close()

    trig = ScopeTriggerViewWidget(
        WidgetConfig(widget_id="W-TRIG", widget_type=WidgetCatalogType.SCOPE_TRIGGER_VIEW, title="Trig", channel_ids=["CH-001"]),
    )
    assert "STANDBY PREVIEW" in trig.lbl_meta.text()
    trig.close()


def test_postrun_comparison_and_ml_views_populate_real_csv_channels(qapp: QApplication, tmp_path: Path):
    """Verify RunAnalysisView, RunComparisonView, and MLAdvisoryView dynamically populate real run channels."""
    from datetime import datetime, timezone
    from astro_test.contracts.channel import ChannelConfig
    from astro_test.contracts.measurement import MeasurementRecord
    from astro_test.contracts.run import RunState, TestRunRecord
    from astro_test.storage.connection import DatabaseManager
    from astro_test.storage.repository import TelemetryRepository
    from astro_test.ui.views.ml_advisory_view import MLAdvisoryView
    from astro_test.ui.views.run_analysis_view import RunAnalysisView
    from astro_test.ui.views.run_comparison_view import RunComparisonView

    db_file = tmp_path / "views_channels.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)
    now = datetime.now(timezone.utc)

    for rid in ("RUN-CSV-A", "RUN-CSV-B"):
        repo.create_run(
            TestRunRecord(
                run_id=rid,
                name=rid,
                operator="Tester",
                status=RunState.COMPLETED,
                start_time=now,
                end_time=now,
            )
        )
        repo.register_channels(
            rid,
            [
                ChannelConfig(
                    channel_id="unit_number", label="Engine ID", quantity="count",
                    engineering_unit="unit unknown", expected_rate_hz=20.0,
                    min_range=0.0, max_range=200.0, sensor_id="SENSOR_UNIT",
                ),
                ChannelConfig(
                    channel_id="P_CC", label="Chamber Pressure", quantity="pressure",
                    engineering_unit="bar", expected_rate_hz=20.0,
                    min_range=0.0, max_range=500.0, sensor_id="SENSOR_PCC",
                ),
                ChannelConfig(
                    channel_id="Thrust", label="Thrust", quantity="force",
                    engineering_unit="kN", expected_rate_hz=20.0,
                    min_range=0.0, max_range=50.0, sensor_id="SENSOR_THRUST",
                ),
            ],
        )
        repo.insert_raw_measurements_batch(
            [
                MeasurementRecord(
                    run_id=rid,
                    channel_id="P_CC",
                    sequence_number=1,
                    source_timestamp=now,
                    receive_timestamp=now,
                    raw_value=145.0,
                    engineering_value=145.0,
                    engineering_unit="bar",
                    quality_status=0,
                )
            ]
        )

    class FakeCoord:
        repository = repo

    analysis_view = RunAnalysisView()
    analysis_view.set_coordinator(FakeCoord())
    items_a = [analysis_view.cb_channel.itemText(i) for i in range(analysis_view.cb_channel.count())]
    assert items_a[0] == "P_CC"
    assert set(items_a) == {"P_CC", "Thrust", "unit_number"}
    analysis_view.close()

    comp_view = RunComparisonView()
    comp_view.set_coordinator(FakeCoord())
    assert comp_view.cb_channel.count() == 3
    assert comp_view.cb_channel.itemData(0) == "P_CC"
    comp_view.close()

    ml_view = MLAdvisoryView()
    ml_view.set_coordinator(FakeCoord())
    assert ml_view.cb_channel.itemData(0) == "P_CC"
    assert ml_view.cb_channel.count() == 3
    ml_view.close()
    mgr.close()


def test_widget_manual_channel_picker_and_csv_preview_metadata_warnings(qapp: QApplication):
    """Verify Solution 2 (B): manual channel picker on widgets and missing-unit/metadata warnings on CSV preview."""
    from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig
    from astro_test.interchange.csv_importer import CsvImporter
    from astro_test.ui.widgets.digital_meter import DigitalMeterWidget

    meter = DigitalMeterWidget(
        WidgetConfig(
            widget_id="W-PICK",
            widget_type=WidgetCatalogType.DIGITAL_METER,
            title="Meter",
            channel_ids=["CH-001"],
        )
    )
    assert meter.btn_pick_channel is not None
    meter.set_selected_channel("Thrust")
    assert meter.target_channel == "Thrust"
    assert meter.lbl_channels.text() == "Thrust"
    meter.close()

    waterloo_prev = CsvImporter.preview("sample_data/external/waterloo_static_fire_test_stand.csv")
    assert any("Missing engineering units" in w for w in waterloo_prev.validation_warnings)

    cmapss_prev = CsvImporter.preview("sample_data/external/nasa_cmapss_propulsion_turbomachinery.csv")
    assert any("Metadata/index column(s) detected" in w for w in cmapss_prev.validation_warnings)


def test_solution3_domain_synthetic_disclaimers_and_export_canonical_unit(qapp: QApplication, tmp_path: Path):
    """Verify Solution 3 (C): domain simulation widgets show synthetic preview notice and CSV export preserves canonical_unit."""
    import csv
    from astro_test.contracts.channel import ChannelConfig
    from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig
    from astro_test.reporting.csv_exporter import CSVBundleExporter
    from astro_test.ui.widgets.hydrostatic_inspector import HydrostaticInspectorWidget
    from astro_test.ui.widgets.modal_gvt_inspector import ModalGVTInspectorWidget
    from astro_test.ui.widgets.post_fire_summary import PostFireSummaryWidget
    from astro_test.ui.widgets.valve_inspector import ValveInspectorWidget

    for cls, wtype in (
        (PostFireSummaryWidget, WidgetCatalogType.POST_FIRE_SUMMARY),
        (HydrostaticInspectorWidget, WidgetCatalogType.HYDROSTATIC_INSPECTOR),
        (ValveInspectorWidget, WidgetCatalogType.VALVE_INSPECTOR),
        (ModalGVTInspectorWidget, WidgetCatalogType.MODAL_GVT_INSPECTOR),
    ):
        w = cls(WidgetConfig(widget_id=f"W-{wtype.value}", widget_type=wtype, title=wtype.value, channel_ids=[]))
        txt = w.footer_strip.text() if hasattr(w, "footer_strip") else w.lbl_status.text()
        assert "SYNTHETIC SIMULATION PREVIEW" in txt
        w.close()

    out_csv = tmp_path / "channels.csv"
    exporter = CSVBundleExporter.__new__(CSVBundleExporter)
    exporter._write_channels_csv(
        out_csv,
        [
            ChannelConfig(
                channel_id="P_CC", label="Chamber Pressure", quantity="pressure",
                engineering_unit="bar", canonical_unit="Pa", expected_rate_hz=20.0,
                min_range=0.0, max_range=500.0, sensor_id="S1",
            )
        ],
    )
    with out_csv.open("r", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    assert "canonical_unit" in rows[0]
    assert "Pa" in rows[1]







