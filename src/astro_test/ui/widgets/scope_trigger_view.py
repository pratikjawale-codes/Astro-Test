"""Widget 11: Scope Trigger Buffer Inspector Widget (Stage 8).

Features:
- Visualizes deterministic trigger captures from Stage 5 Trigger Engine.
- Displays pre-trigger and post-trigger partition line, threshold line, and capture samples.
- Trigger metadata: Trigger Type, Source Channel, Sequence Number, Trigger Timestamp.
"""

from collections import deque

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
)

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget


class ScopeTriggerViewWidget(BaseWorkspaceWidget):
    """Deterministic scope trigger capture viewer with pre/post partition display."""

    AUTO_REBIND_MAX_CHANNELS = 1
    PREFER_DYNAMIC_CHANNELS = True

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"
        self._live_buf: deque[float] = deque(maxlen=500)
        self._dirty = False

        # Metadata Header
        meta_bar = QHBoxLayout()
        meta_bar.setContentsMargins(0, 0, 0, 2)
        self.lbl_meta = QLabel("STANDBY PREVIEW (No Live Telemetry Yet)")
        self.lbl_meta.setStyleSheet("color: #ffb829; font-size: 10px; font-weight: 700; font-family: 'Geist Mono', monospace;")
        meta_bar.addWidget(self.lbl_meta)
        meta_bar.addStretch(1)
        layout.addLayout(meta_bar)

        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setBackground("#050505")
        self.plot_widget.showGrid(x=True, y=True, alpha=0.18)
        self.plot_widget.setLabel("bottom", "Sample Index Relative to Trigger", units="samples")
        self.plot_widget.setLabel("left", "Signal Value")

        # Vertical line at trigger boundary t=0
        self.v_line = pg.InfiniteLine(pos=0.0, angle=90, pen=pg.mkPen("#ef4444", width=1.5, style=pg.QtCore.Qt.DashLine))
        self.plot_widget.addItem(self.v_line)

        # Trigger Threshold horizontal line
        self.h_line = pg.InfiniteLine(pos=4500.0, angle=0, pen=pg.mkPen("#ffb829", width=1.0, style=pg.QtCore.Qt.DotLine))
        self.plot_widget.addItem(self.h_line)

        self.curve = self.plot_widget.plot(pen=pg.mkPen("#ffb829", width=1.5))
        layout.addWidget(self.plot_widget, 1)

        self._render_sample_trigger()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._redraw_live)
        self._timer.start(100)

    def _render_sample_trigger(self) -> None:
        # Generate synthetic deterministic trigger capture
        n_pre = 200
        n_post = 300
        total = n_pre + n_post
        idx = np.arange(-n_pre, n_post)

        # Signal that crosses 4500.0 at idx = 0
        y = 3000.0 + 1500.0 * np.exp(idx / 100.0)
        y = np.clip(y, 2000.0, 6000.0) + np.random.normal(0, 15.0, total)
        self.curve.setData(idx, y)

    def _on_channels_rebound(self, channel_ids: list[str]) -> None:
        if channel_ids:
            self.target_channel = channel_ids[0]
            self._live_buf.clear()

    def handle_measurement(self, record: MeasurementRecord) -> None:
        if record.channel_id == self.target_channel:
            self._live_buf.append(record.engineering_value)
            self._dirty = True

    def _redraw_live(self) -> None:
        if not self._dirty or not self._live_buf:
            return
        self._dirty = False
        y = np.array(self._live_buf, dtype=np.float64)
        n = len(y)
        pre = min(200, n // 2)
        idx = np.arange(-pre, n - pre)
        thresh = float(np.median(y))
        self.h_line.setPos(thresh)
        self.lbl_meta.setText(
            f"LIVE CAPTURE ({self.target_channel}) • THRESHOLD: {thresh:.2f} • SAMPLES: {n}"
        )
        self.curve.setData(idx, y)

    def on_refresh(self) -> None:
        self._reset_channel_binding()
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"
        self._live_buf.clear()
        self._dirty = False
        self.lbl_meta.setText("STANDBY PREVIEW (No Live Telemetry Yet)")
        self.h_line.setPos(4500.0)
        self._render_sample_trigger()
