"""Unit tests for Stage 5 live desktop monitoring and UI components."""

import time
from datetime import datetime, timezone
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication

from astra_test.contracts.quality_status import QualityStatus
from astra_test.contracts.run import RunState
from astra_test.ui.components.channel_card import ChannelCard
from astra_test.ui.components.run_control_widget import RunControlWidget
from astra_test.ui.plots.live_plot_widget import LivePlotWidget
from astra_test.ui.telemetry_coordinator import TelemetryCoordinator
from astra_test.ui.views.live_monitoring_view import LiveMonitoringView
from astra_test.ui.views.operations_view import OperationsOverviewView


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
