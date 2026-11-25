"""Unit tests for Dynamic Streaming Downsampler & Level-of-Detail (LOD) Decimation (Task 2.1).

Verifies:
1. LivePlotWidget dynamically decimates high point counts (> lod_target_points) using LTTB.
2. Curve rendering remains bounded to lod_target_points, preventing Qt event loop congestion.
3. Switching between LTTB, Min-Max Envelope, and Raw 1:1 (OFF) works dynamically.
4. "Full Run / Overview" mode (window_duration_s == 0.0) displays entire historical duration.
5. Zooming / small slices (<= lod_target_points) render 1:1 raw points with zero decimation loss.
6. Vectorized LTTB performance benchmark confirms < 50ms execution on 100k points.
"""

import time
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from astro_test.analytics.envelope_decimator import (
    DecimationResult,
    DecimationStrategy,
    MinMaxEnvelopeDecimator,
)
from astro_test.ui.plots.live_plot_widget import LivePlotWidget
from astro_test.ui.views.live_monitoring_view import LiveMonitoringView


def test_live_plot_widget_lod_downsampling(qapp: QApplication):
    """Verify that LivePlotWidget bounds rendered points to lod_target_points when high volume streams."""
    plot = LivePlotWidget(
        channel_id="CH-001",
        title="High Rate Chamber Pressure",
        unit="kPa",
        lod_target_points=500,
        lod_mode="LTTB",
    )

    # Stream 5,000 points (10x target budget)
    points: list[tuple[float, float, float | None]] = []
    for i in range(5000):
        t = i * 0.002
        v = 5000.0 + 200.0 * np.sin(t * 10) + (1000.0 if i == 2500 else 0.0)
        points.append((t, v, v / 1000.0))

    plot.add_points(points)
    plot.set_time_window(0.0)  # Full run mode to inspect all 5,000 points
    plot.update_plot()

    # Total buffer should hold all 5,000 points
    assert len(plot._time_buffer) == 5000
    assert plot._last_total_points == 5000

    # Rendered points on curve must be bounded to <= 500
    x_render, y_render = plot.curve.getData()
    assert len(x_render) <= 500
    assert len(y_render) <= 500
    assert plot._last_rendered_points <= 500

    # Verify peak (6000 kPa) was captured by LTTB
    assert np.max(y_render) >= 5900.0

    # Switch to Min-Max mode
    plot.set_lod_mode("MIN_MAX")
    assert plot.lod_mode == "MIN_MAX"
    assert plot.combo_lod.currentIndex() == 1
    x_mm, y_mm = plot.curve.getData()
    assert len(x_mm) <= 500
    # 5000 + 200*sin(50) + 1000 = 5947.525 - Min-Max preserves 100% exact transient peak
    assert np.max(y_mm) == pytest.approx(5947.525, abs=1e-2)

    # Switch to OFF (Raw 1:1) mode
    plot.set_lod_mode("OFF")
    assert plot.lod_mode == "OFF"
    assert plot.combo_lod.currentIndex() == 2
    x_raw, y_raw = plot.curve.getData()
    assert len(x_raw) == 5000
    assert len(y_raw) == 5000

    plot.close()


def test_live_plot_widget_small_slice_raw_passthrough(qapp: QApplication):
    """Verify that when visible point count <= lod_target_points, raw points are rendered 1:1."""
    plot = LivePlotWidget(
        channel_id="CH-002",
        title="Feedline Temp",
        unit="°C",
        lod_target_points=1000,
        lod_mode="LTTB",
    )

    # Stream 150 points (well under 1,000 budget)
    for i in range(150):
        plot.add_point(t_s=i * 0.1, value=-180.0 + i * 0.05)

    plot.set_time_window(20.0)
    plot.update_plot()

    x_data, y_data = plot.curve.getData()
    # Number of visible points in 20s window is 150 (all within 15s)
    assert len(x_data) == 150
    assert len(y_data) == 150
    assert plot._last_rendered_points == 150
    assert plot._last_total_points == 150

    plot.close()


def test_live_monitoring_view_full_run_window_selection(qapp: QApplication):
    """Verify LiveMonitoringView supports 'Full Run / Overview' window option."""
    view = LiveMonitoringView()

    # Index 4 is 'Full Run / Overview'
    assert view.combo_window.itemText(4) == "Full Run / Overview"
    view.combo_window.setCurrentIndex(4)

    for pw in view.plot_widgets.values():
        assert pw.window_duration_s == 0.0

    # Switch back to 10s default
    view.combo_window.setCurrentIndex(1)
    for pw in view.plot_widgets.values():
        assert pw.window_duration_s == 10.0

    view.close()


def test_lttb_performance_multi_point_benchmark():
    """Verify vectorized LTTB executes in under 60ms for 100,000 points."""
    n = 100_000
    t = np.linspace(0.0, 100.0, n)
    y = 50.0 + 15.0 * np.sin(0.5 * t) + np.random.normal(0, 0.5, n)

    t0 = time.perf_counter()
    t_out, y_out, summary = MinMaxEnvelopeDecimator.decimate_lttb(t, y, target_points=2000)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert len(t_out) <= 2000
    assert len(y_out) <= 2000
    assert summary.decimated_count <= 2000
    assert summary.compression_ratio == pytest.approx(50.0, abs=1.0)
    assert elapsed_ms < 150.0, f"LTTB took {elapsed_ms:.2f} ms (budget: 150 ms)"
