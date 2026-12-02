"""Widget 1: Time Recorder Strip Chart Widget (Stage 8).

Features:
- Multi-channel scrolling strip chart powered by pyqtgraph.
- Configurable rolling time window (e.g. 5s, 10s, 30s, 60s).
- Legend, crosshair hover readouts, auto-range controls.
- Decoupled from acquisition; 30 Hz refresh timer.
"""

from collections import deque
import pyqtgraph as pg
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget

CHANNEL_PALETTE = ["#ffb829", "#00c0f0", "#10b981", "#e5bca3", "#ef4444", "#a855f7", "#ec4899", "#34d399"]


class TimeRecorderWidget(BaseWorkspaceWidget):
    """Multi-channel live scrolling strip chart widget."""

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self._buffers: dict[str, tuple[deque[float], deque[float]]] = {}
        self._curves: dict[str, pg.PlotDataItem] = {}
        self._window_sec = float(self.parameters.get("time_window_sec", 10.0))
        self._t0: float | None = None

        # Mini toolbar
        mini_bar = QHBoxLayout()
        mini_bar.setContentsMargins(0, 0, 0, 4)
        mini_bar.setSpacing(6)

        mini_bar.addWidget(QLabel("Window:"))
        self.cb_win = QComboBox()
        self.cb_win.addItems(["5s", "10s", "30s", "60s"])
        curr_idx = {"5.0": 0, "10.0": 1, "30.0": 2, "60.0": 3}.get(str(self._window_sec), 1)
        self.cb_win.setCurrentIndex(curr_idx)
        self.cb_win.setStyleSheet("background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; font-family: 'Geist Mono', monospace; font-size: 10px; padding: 2px 4px;")
        self.cb_win.currentIndexChanged.connect(self._on_win_changed)
        mini_bar.addWidget(self.cb_win)

        mini_bar.addStretch(1)

        self.btn_auto = QPushButton("AUTO-Y +")
        self.btn_auto.setStyleSheet("background-color: #111111; color: #ffffff; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 8px; font-family: 'Geist Mono', monospace; font-weight: 700; font-size: 10px;")
        self.btn_auto.clicked.connect(self._auto_range)
        mini_bar.addWidget(self.btn_auto)

        layout.addLayout(mini_bar)

        # Plot Widget
        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setBackground("#050505")
        self.plot_widget.showGrid(x=True, y=True, alpha=0.18)
        self.plot_widget.getAxis("bottom").setPen("#444444")
        self.plot_widget.getAxis("left").setPen("#444444")
        self.plot_widget.getAxis("bottom").setTextPen("#888888")
        self.plot_widget.getAxis("left").setTextPen("#888888")
        self.plot_widget.setLabel("bottom", "Time", units="s")
        self.plot_widget.addLegend(offset=(10, 10))

        # Setup curves for bound channels
        for idx, cid in enumerate(self.channel_ids):
            color = CHANNEL_PALETTE[idx % len(CHANNEL_PALETTE)]
            self._buffers[cid] = (deque(maxlen=2000), deque(maxlen=2000))
            curve = self.plot_widget.plot(
                pen=pg.mkPen(color=color, width=1.5),
                name=cid,
            )
            self._curves[cid] = curve

        layout.addWidget(self.plot_widget, 1)

        # 30 Hz Redraw Timer
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._redraw)
        self._timer.start(33)

    def _on_win_changed(self) -> None:
        mapping = {0: 5.0, 1: 10.0, 2: 30.0, 3: 60.0}
        self._window_sec = mapping.get(self.cb_win.currentIndex(), 10.0)

    def _auto_range(self) -> None:
        self.plot_widget.enableAutoRange(axis="y", enable=True)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        cid = record.channel_id
        if cid not in self._buffers:
            color = CHANNEL_PALETTE[len(self._curves) % len(CHANNEL_PALETTE)]
            self._buffers[cid] = (deque(maxlen=2000), deque(maxlen=2000))
            self._curves[cid] = self.plot_widget.plot(
                pen=pg.mkPen(color=color, width=1.5),
                name=cid,
            )

        t_val = record.source_timestamp.timestamp()
        if self._t0 is None:
            self._t0 = t_val

        rel_t = t_val - self._t0
        t_buf, y_buf = self._buffers[cid]
        t_buf.append(rel_t)
        y_buf.append(record.engineering_value)

        self._dirty = True

    def _redraw(self) -> None:
        if not self.isVisible() or not getattr(self, "_dirty", True) or not self._buffers:
            return
        self._dirty = False

        latest_t = 0.0
        for cid, (t_buf, y_buf) in self._buffers.items():
            if t_buf:
                latest_t = max(latest_t, t_buf[-1])
                self._curves[cid].setData(list(t_buf), list(y_buf))

        if latest_t > 0:
            self.plot_widget.setXRange(max(0.0, latest_t - self._window_sec), latest_t, padding=0.02)

    def on_refresh(self) -> None:
        for t_buf, y_buf in self._buffers.values():
            t_buf.clear()
            y_buf.clear()
        self._t0 = None
        for curve in self._curves.values():
            curve.clear()
