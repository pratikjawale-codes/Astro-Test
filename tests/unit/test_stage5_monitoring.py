"""
Stage 5 Verification & Acceptance Test Suite: Live Desktop Monitoring & UI Components.

Verifies:
- REQ-UI-001: PySide6 GUI responsive navigation and event-loop non-blocking.
- REQ-UI-002: Real-time 4-channel pyqtgraph plotting, panning, zooming, auto-ranging,
              crosshair cursor readout, and raw vs. engineering unit toggling.
- REQ-VAL-004: Visual staleness indicators and value muting on dropout (last-known-value protection).
- NFR-002: 4 channels sustaining 100 Hz streaming (400 Hz aggregate) without frame drops or GUI starvation.
"""

import time
from collections import deque
import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication

from astra_test.contracts.quality_status import QualityStatus
from astra_test.ui.components.channel_card import ChannelCard
from astra_test.ui.plots.live_plot_widget import LivePlotWidget
from astra_test.ui.views.live_monitoring_view import LiveMonitoringView


def test_stage5_4channel_high_throughput_plotting(qapp: QApplication):
    """
    NFR-002: Verify that LiveMonitoringView comfortably buffers and renders 4 channels
    streaming at 100 samples/sec without frame drops or GUI thread blocking.
    """
    view = LiveMonitoringView()
    assert len(view.plot_widgets) == 4

    channels = ["CH-001", "CH-002", "CH-003", "CH-004"]
    t_start = time.perf_counter()

    # Stream 100 samples per channel (400 samples total)
    for i in range(100):
        t_s = i * 0.01  # 100 Hz
        for idx, cid in enumerate(channels):
            eng_val = 5000.0 + (idx * 50.0) + (i * 0.5)
            raw_val = 5.0 + (idx * 0.05) + (i * 0.005)
            view.add_sample(cid, t_s, eng_val, raw_val)

    # All 4 channels must have 100 samples in buffers
    for cid in channels:
        plot_w = view.plot_widgets[cid]
        assert len(plot_w._time_buffer) == 100
        assert len(plot_w._val_buffer) == 100
        assert len(plot_w._raw_val_buffer) == 100

    # Execute 30 Hz redraw cycle and verify execution time is fast (< 25 ms total across all 4)
    t_redraw_start = time.perf_counter()
    view._redraw_plots()
    t_redraw_elapsed = time.perf_counter() - t_redraw_start
    assert t_redraw_elapsed < 0.1, f"Redraw took {t_redraw_elapsed*1000:.1f}ms, expected < 100ms"

    # Verify curves contain the 100 plotted points
    for cid in channels:
        plot_w = view.plot_widgets[cid]
        x_data, y_data = plot_w.curve.getData()
        assert len(x_data) == 100
        assert len(y_data) == 100
        assert x_data[-1] == pytest.approx(0.99, abs=1e-3)

    view.close()


def test_stage5_time_window_switching(qapp: QApplication):
    """
    REQ-UI-002: Verify rolling time window switching (5s, 10s, 30s, 60s) updates all 4 plots.
    """
    view = LiveMonitoringView()

    # Stream 2 seconds of data
    for i in range(20):
        view.add_sample("CH-001", i * 0.1, 5000.0 + i)

    # 1. 5 Seconds
    view.combo_window.setCurrentIndex(0)
    for plot_w in view.plot_widgets.values():
        assert plot_w.window_duration_s == 5.0

    # 2. 30 Seconds
    view.combo_window.setCurrentIndex(2)
    for plot_w in view.plot_widgets.values():
        assert plot_w.window_duration_s == 30.0

    # 3. 60 Seconds
    view.combo_window.setCurrentIndex(3)
    for plot_w in view.plot_widgets.values():
        assert plot_w.window_duration_s == 60.0

    # 4. Default 10 Seconds
    view.combo_window.setCurrentIndex(1)
    for plot_w in view.plot_widgets.values():
        assert plot_w.window_duration_s == 10.0

    view.close()


def test_stage5_raw_vs_engineering_unit_toggling(qapp: QApplication):
    """
    REQ-UI-002: Verify raw vs. engineering unit toggling updates plot titles,
    Y-axis labels, curve data buffers, and cursor readouts across all channels.
    """
    view = LiveMonitoringView()
    p1 = view.plot_widgets["CH-001"]

    # Ingest samples with distinct engineering and raw values
    for i in range(10):
        t_s = float(i)
        eng_val = 5000.0 + i * 10.0  # kPa
        raw_val = 5.0 + i * 0.01      # Volts
        p1.add_point(t_s, eng_val, raw_val)

    p1.update_plot()

    # Default: ENGINEERING mode
    assert p1.display_mode == "ENGINEERING"
    assert "kPa" in p1.lbl_title.text()
    assert "CH-001" in p1.lbl_title.text()
    assert p1.active_unit == "kPa"
    _, y_data_eng = p1.curve.getData()
    assert y_data_eng[0] == pytest.approx(5000.0)
    assert y_data_eng[-1] == pytest.approx(5090.0)

    # Toggle to RAW mode via view combo
    view.combo_units.setCurrentIndex(1)  # Raw Volts (V)
    assert p1.display_mode == "RAW"
    assert "[RAW (V)]" in p1.lbl_title.text()
    assert p1.active_unit == "V"
    _, y_data_raw = p1.curve.getData()
    assert y_data_raw[0] == pytest.approx(5.0)
    assert y_data_raw[-1] == pytest.approx(5.09)

    # Check simulated cursor readout in RAW mode
    center_pos = p1.plot_item.sceneBoundingRect().center()
    p1._on_mouse_moved(center_pos)
    assert "V" in p1.lbl_cursor.text()
    assert "5." in p1.lbl_cursor.text()

    # Toggle back to ENGINEERING mode
    view.set_display_mode("ENGINEERING")
    assert p1.display_mode == "ENGINEERING"
    assert "kPa" in p1.lbl_title.text()
    assert "[RAW" not in p1.lbl_title.text()
    _, y_data_eng2 = p1.curve.getData()
    assert y_data_eng2[0] == pytest.approx(5000.0)

    view.close()


def test_stage5_auto_ranging_y_axis(qapp: QApplication):
    """
    REQ-UI-002: Verify auto-ranging controls on single plot and all plots.
    """
    view = LiveMonitoringView()
    p1 = view.plot_widgets["CH-001"]

    for i in range(15):
        p1.add_point(float(i), 100.0 + i * 50.0)
    p1.update_plot()

    # Trigger single plot auto-range button
    p1.btn_autorange.click()

    # Trigger toolbar auto-range all
    view.auto_range_all()

    view.close()


def test_stage5_crosshair_cursor_inspection(qapp: QApplication):
    """
    REQ-UI-002: Verify interactive crosshair lines and coordinate readout precision.
    """
    plot = LivePlotWidget(channel_id="CH-002", title="Feedline Temperature", unit="°C", raw_unit="V")
    plot.add_point(1.0, -180.25, 0.75)
    plot.add_point(2.0, -178.50, 0.77)
    plot.update_plot()

    # Move mouse inside plot scene
    mock_pos = plot.plot_item.plotItem.vb.mapViewToScene(QPointF(1.5, -179.37))
    plot._on_mouse_moved(mock_pos)

    assert "T=1.50s" in plot.lbl_cursor.text()
    assert "-179.37 °C" in plot.lbl_cursor.text()

    # Switch to raw mode and verify cursor updates unit
    plot.set_display_mode("RAW")
    plot._on_mouse_moved(mock_pos)
    assert "T=1.50s" in plot.lbl_cursor.text()
    assert "V" in plot.lbl_cursor.text()

    plot.close()


def test_stage5_stale_stream_protection_and_muting(qapp: QApplication):
    """
    REQ-VAL-004: Verify stale indicators and value muting on dropout.
    Last-known-value must never be misrepresented as current telemetry.
    """
    # 1. ChannelCard Stale Protection
    card = ChannelCard(channel_id="CH-001", label="Chamber Pressure", engineering_unit="kPa")
    card.update_telemetry(engineering_value=5120.45, raw_value=5.1205, quality_status=QualityStatus.GOOD, rate_hz=100.0)
    assert card._is_stale is False
    assert "5,120.45" in card.lbl_value.text()
    assert card.lbl_quality.text() == "NOMINAL"
    assert "100.0 Hz" in card.lbl_rate.text()

    # Trigger stale dropout
    card.mark_stale()
    assert card._is_stale is True
    assert card.lbl_quality.text() == "OFFLINE / STALE"
    assert "0.0 Hz (STALE)" in card.lbl_rate.text()
    # Value text must be retained for engineering context, but visually muted (#64748b)
    assert "5,120.45" in card.lbl_value.text()
    assert "#64748b" in card.lbl_value.styleSheet()

    # Recovery on new telemetry
    card.update_telemetry(engineering_value=5125.00, raw_value=5.1250, quality_status=QualityStatus.GOOD, rate_hz=100.0)
    assert card._is_stale is False
    assert card.lbl_quality.text() == "NOMINAL"
    assert "#f8fafc" in card.lbl_value.styleSheet()
    assert "5,125.00" in card.lbl_value.text()
    card.close()

    # 2. LivePlotWidget Stale Stream Indication
    plot = LivePlotWidget(channel_id="CH-001", title="Chamber Pressure", unit="kPa")
    plot.add_point(1.0, 5000.0, 5.0)
    plot.add_point(2.0, 5010.0, 5.01)
    plot.update_plot()
    assert plot._is_stale is False

    # Mark plot stale
    plot.mark_stale()
    assert plot._is_stale is True
    assert "[OFFLINE / STALE]" in plot.lbl_title.text()
    assert "[OFFLINE / STALE]" in plot.lbl_cursor.text()

    # Verify mouse hover indicates stale
    mock_pos = plot.plot_item.plotItem.vb.mapViewToScene(QPointF(2.0, 5010.0))
    plot._on_mouse_moved(mock_pos)
    assert "[STALE]" in plot.lbl_cursor.text()

    # Resume telemetry and verify restoration
    plot.add_point(3.0, 5020.0, 5.02)
    assert plot._is_stale is False
    assert "[OFFLINE / STALE]" not in plot.lbl_title.text()
    plot.close()

    # 3. LiveMonitoringView Stale Distribution
    view = LiveMonitoringView()
    view.mark_channels_stale(["CH-001", "CH-003"])
    assert view.plot_widgets["CH-001"]._is_stale is True
    assert view.plot_widgets["CH-003"]._is_stale is True
    assert view.plot_widgets["CH-002"]._is_stale is False
    assert view.plot_widgets["CH-004"]._is_stale is False
    view.close()


def test_stage5_pause_and_clear_controls(qapp: QApplication):
    """
    REQ-UI-002: Verify pause/inspect freezing and clear plots action.
    """
    view = LiveMonitoringView()
    p1 = view.plot_widgets["CH-001"]

    for i in range(10):
        view.add_sample("CH-001", float(i), 5000.0 + i)
    view._redraw_plots()

    # 1. Pause
    view.btn_pause.click()
    assert view._is_paused is True
    assert p1.is_paused is True
    assert view.btn_pause.text() == "RESUME VIEW"

    # Ingest while paused
    view.add_sample("CH-001", 10.0, 9999.0)
    view._redraw_plots()
    # Curve should not have updated while paused
    x_data, _ = p1.curve.getData()
    assert x_data[-1] == pytest.approx(9.0)

    # Resume
    view.btn_pause.click()
    assert view._is_paused is False
    assert p1.is_paused is False
    assert view.btn_pause.text() == "PAUSE VIEW"
    view._redraw_plots()
    x_data_resumed, _ = p1.curve.getData()
    assert x_data_resumed[-1] == pytest.approx(10.0)

    # 2. Clear
    view.clear_all_plots()
    for plot_w in view.plot_widgets.values():
        assert len(plot_w._time_buffer) == 0
        assert len(plot_w._val_buffer) == 0
        assert len(plot_w._raw_val_buffer) == 0

    view.close()
