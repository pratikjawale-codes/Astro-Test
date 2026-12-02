"""Widget 2: XY Cross-Channel Parametric Trajectory Plot (Stage 8).

Features:
- Parametric 2D plot mapping Channel X vs Channel Y.
- Useful for Lissajous figures, Stress vs Strain, Pressure vs Temperature.
- Supports trailing points with fading or persistent scatter.
"""

from collections import deque
import pyqtgraph as pg
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget


class XYPlotWidget(BaseWorkspaceWidget):
    """Cross-channel 2D parametric trajectory and phase portrait widget."""

    AUTO_REBIND_MAX_CHANNELS = 2
    PREFER_DYNAMIC_CHANNELS = True

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.ch_x = self.channel_ids[0] if len(self.channel_ids) > 0 else "CH-001"
        self.ch_y = self.channel_ids[1] if len(self.channel_ids) > 1 else "CH-002"

        max_pts = int(self.parameters.get("max_points", 500))
        self._x_buf: deque[float] = deque(maxlen=max_pts)
        self._y_buf: deque[float] = deque(maxlen=max_pts)
        self._last_x: float | None = None
        self._last_y: float | None = None
        self._dirty = False

        # Mini header
        mini_bar = QHBoxLayout()
        mini_bar.setContentsMargins(0, 0, 0, 2)
        self.lbl_mapping = QLabel(f"X: {self.ch_x}  ⟷  Y: {self.ch_y}")
        self.lbl_mapping.setStyleSheet("color: #ffb829; font-size: 10px; font-weight: 700; font-family: 'Geist Mono', monospace;")
        mini_bar.addWidget(self.lbl_mapping)
        mini_bar.addStretch(1)

        btn_clear = QPushButton("CLEAR +")
        btn_clear.setStyleSheet("background-color: #111111; color: #ffffff; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 8px; font-family: 'Geist Mono', monospace; font-size: 10px; font-weight: 700;")
        btn_clear.clicked.connect(self.on_refresh)
        mini_bar.addWidget(btn_clear)
        layout.addLayout(mini_bar)

        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setBackground("#050505")
        self.plot_widget.showGrid(x=True, y=True, alpha=0.18)
        self.plot_widget.getAxis("bottom").setPen("#444444")
        self.plot_widget.getAxis("left").setPen("#444444")
        self.plot_widget.setLabel("bottom", self.ch_x)
        self.plot_widget.setLabel("left", self.ch_y)

        # Line + Scatter trajectory
        self.curve = self.plot_widget.plot(
            pen=pg.mkPen("#ffb829", width=1.5),
            symbol="o",
            symbolSize=4,
            symbolBrush="#ffb829",
        )
        layout.addWidget(self.plot_widget, 1)

        # 30 Hz Timer
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._redraw)
        self._timer.start(33)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        if record.channel_id == self.ch_x:
            self._last_x = record.engineering_value
        elif record.channel_id == self.ch_y:
            self._last_y = record.engineering_value

        if self._last_x is not None and self._last_y is not None:
            self._x_buf.append(self._last_x)
            self._y_buf.append(self._last_y)
            self._last_x = None
            self._last_y = None
            self._dirty = True

    def _redraw(self) -> None:
        if not self.isVisible() or not getattr(self, "_dirty", True):
            return
        if self._x_buf and self._y_buf:
            self._dirty = False
            self.curve.setData(list(self._x_buf), list(self._y_buf))

    def _on_channels_rebound(self, channel_ids: list[str]) -> None:
        if channel_ids:
            self.ch_x = channel_ids[0]
            self.ch_y = channel_ids[1] if len(channel_ids) > 1 else channel_ids[0]
            self.lbl_mapping.setText(f"X: {self.ch_x}  ⟷  Y: {self.ch_y}")
            self.plot_widget.setLabel("bottom", self.ch_x)
            self.plot_widget.setLabel("left", self.ch_y)
            self._last_x = None
            self._last_y = None

    def on_refresh(self) -> None:
        self._reset_channel_binding()
        self.ch_x = self.channel_ids[0] if len(self.channel_ids) > 0 else "CH-001"
        self.ch_y = self.channel_ids[1] if len(self.channel_ids) > 1 else "CH-002"
        self.lbl_mapping.setText(f"X: {self.ch_x}  ⟷  Y: {self.ch_y}")
        self.plot_widget.setLabel("bottom", self.ch_x)
        self.plot_widget.setLabel("left", self.ch_y)
        self._x_buf.clear()
        self._y_buf.clear()
        self._last_x = None
        self._last_y = None
        self._dirty = False
        self.curve.clear()
