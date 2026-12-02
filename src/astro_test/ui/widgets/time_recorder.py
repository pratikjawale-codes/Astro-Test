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

    AUTO_REBIND_MAX_CHANNELS = 8
    PREFER_DYNAMIC_CHANNELS = True

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self._buffers: dict[str, tuple[deque[float], deque[float]]] = {}
        self._curves: dict[str, pg.PlotDataItem] = {}
        self._window_sec = float(self.parameters.get("time_window_sec", 10.0))
        self._max_curves = max(1, int(self.parameters.get("max_curves", 8)))
        self.AUTO_REBIND_MAX_CHANNELS = self._max_curves
        self._t0: float | None = None
        self._last_raw_t: dict[str, float] = {}
        self._mono_offset: dict[str, float] = {}
        self._dirty: bool = False
        self._has_received_bound_channel: bool = False
        self._auto_rebound: bool = False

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
        self._dirty = True

    def _auto_range(self) -> None:
        self.plot_widget.enableAutoRange(axis="y", enable=True)

    def _update_axis_labels(self) -> None:
        is_cycle = bool(getattr(self.coordinator, "is_cycle_indexed", False))
        self.plot_widget.setLabel(
            "bottom",
            "Cycle" if is_cycle else "Elapsed Time",
            units="cyc" if is_cycle else "s",
        )

    def _on_channels_rebound(self, channel_ids: list[str]) -> None:
        self._update_axis_labels()
        for old_curve in self._curves.values():
            self.plot_widget.removeItem(old_curve)
        self._curves.clear()
        self._buffers.clear()
        for cid in channel_ids[: self._max_curves]:
            color = CHANNEL_PALETTE[len(self._curves) % len(CHANNEL_PALETTE)]
            self._buffers[cid] = (deque(maxlen=2000), deque(maxlen=2000))
            self._curves[cid] = self.plot_widget.plot(
                pen=pg.mkPen(color=color, width=1.5),
                name=cid,
            )

    def handle_measurements_batch(self, records: list[MeasurementRecord]) -> None:
        """Dispatches batch measurements, using smart sensor-prioritized auto-rebind."""
        self._maybe_rebind_channels(records)
        for r in records:
            if not self.channel_ids or r.channel_id in self.channel_ids:
                self.handle_measurement(r)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        cid = record.channel_id
        if self.channel_ids and not self._auto_rebound and cid in self.channel_ids:
            self._has_received_bound_channel = True

        if cid not in self._buffers:
            if self.channel_ids and not self._auto_rebound and cid not in self.channel_ids:
                if not self._has_received_bound_channel:
                    # Single-record fallback: clear unused synthetic placeholder curves and rebind
                    if self._is_metadata_channel(cid) and self.coordinator and hasattr(self.coordinator, "channels"):
                        non_meta = [c for c in self.coordinator.channels if not self._is_metadata_channel(c)]
                        if non_meta:
                            return
                    for old_curve in self._curves.values():
                        self.plot_widget.removeItem(old_curve)
                    self._curves.clear()
                    self._buffers.clear()
                    self.channel_ids = [cid]
                    self._auto_rebound = True
                    self._update_channel_badge()
                else:
                    return
            if len(self._buffers) >= self._max_curves:
                return
            color = CHANNEL_PALETTE[len(self._curves) % len(CHANNEL_PALETTE)]
            self._buffers[cid] = (deque(maxlen=2000), deque(maxlen=2000))
            self._curves[cid] = self.plot_widget.plot(
                pen=pg.mkPen(color=color, width=1.5),
                name=cid,
            )

        t_val = record.source_timestamp.timestamp()
        if self._t0 is None:
            self._t0 = t_val

        raw_rel_t = t_val - self._t0
        prev_raw = self._last_raw_t.get(cid)
        if prev_raw is not None and raw_rel_t < prev_raw:
            # Keep stripchart monotonic when multi-unit/cycle datasets reset cycle_index
            self._mono_offset[cid] = self._mono_offset.get(cid, 0.0) + (prev_raw - raw_rel_t) + 1.0
        self._last_raw_t[cid] = raw_rel_t

        rel_t = raw_rel_t + self._mono_offset.get(cid, 0.0)
        t_buf, y_buf = self._buffers[cid]
        t_buf.append(rel_t)
        y_buf.append(record.engineering_value)

        self._dirty = True

    def _redraw(self) -> None:
        if (self.parent() is not None and not self.isVisible()) or not getattr(self, "_dirty", True) or not self._buffers:
            return
        self._dirty = False

        latest_t: float | None = None
        for cid, (t_buf, y_buf) in self._buffers.items():
            if t_buf:
                latest_t = t_buf[-1] if latest_t is None else max(latest_t, t_buf[-1])
                self._curves[cid].setData(list(t_buf), list(y_buf))

        if latest_t is not None:
            x_min = max(0.0, latest_t - self._window_sec)
            x_max = max(x_min + 0.1, latest_t)
            self.plot_widget.setXRange(x_min, x_max, padding=0.02)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._redraw()

    def on_refresh(self) -> None:
        self._reset_channel_binding()
        self._update_axis_labels()
        for old_curve in self._curves.values():
            self.plot_widget.removeItem(old_curve)
        self._curves.clear()
        self._buffers.clear()
        for cid in self.channel_ids[: self._max_curves]:
            color = CHANNEL_PALETTE[len(self._curves) % len(CHANNEL_PALETTE)]
            self._buffers[cid] = (deque(maxlen=2000), deque(maxlen=2000))
            self._curves[cid] = self.plot_widget.plot(
                pen=pg.mkPen(color=color, width=1.5),
                name=cid,
            )
        self._t0 = None
        self._last_raw_t.clear()
        self._mono_offset.clear()
        self._dirty = False
