"""Real-time streaming time-series plot widget using pyqtgraph."""

from collections import deque
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class LivePlotWidget(QFrame):
    """
    High-performance real-time streaming plot widget powered by pyqtgraph.
    Displays rolling time-window telemetry with interactive inspection cursors.
    """

    def __init__(
        self,
        channel_id: str,
        title: str,
        unit: str,
        curve_color: str = "#38bdf8",
        max_buffer_points: int = 2000,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.channel_id = channel_id
        self.title_text = title
        self.unit = unit
        self.curve_color = curve_color
        self.max_buffer_points = max_buffer_points

        self.window_duration_s = 10.0
        self.is_paused = False

        self._time_buffer = deque(maxlen=max_buffer_points)
        self._val_buffer = deque(maxlen=max_buffer_points)

        self._build_ui()

    def _build_ui(self) -> None:
        self.setObjectName("plotCard")
        self.setStyleSheet("""
            #plotCard {
                background-color: #111827;
                border: 1px solid #1f2937;
                border-radius: 8px;
            }
            #plotHeaderLabel {
                color: #f8fafc;
                font-weight: 700;
                font-size: 13px;
            }
            #plotCursorLabel {
                color: #38bdf8;
                font-family: 'Consolas', monospace;
                font-size: 11px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        # Plot title row
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self.lbl_title = QLabel(f"{self.channel_id} — {self.title_text} ({self.unit})")
        self.lbl_title.setObjectName("plotHeaderLabel")
        header.addWidget(self.lbl_title)

        header.addStretch(1)

        self.lbl_cursor = QLabel("Cursor: —")
        self.lbl_cursor.setObjectName("plotCursorLabel")
        header.addWidget(self.lbl_cursor)
        layout.addLayout(header)

        # pyqtgraph PlotWidget setup
        pg.setConfigOption("background", "#0f172a")
        pg.setConfigOption("foreground", "#94a3b8")
        pg.setConfigOptions(antialias=True)

        self.plot_item = pg.PlotWidget()
        self.plot_item.showGrid(x=True, y=True, alpha=0.25)
        self.plot_item.setLabel("bottom", "Time Offset", units="s")
        self.plot_item.setLabel("left", self.title_text, units=self.unit)

        # Main curve
        pen = pg.mkPen(color=self.curve_color, width=1.8)
        self.curve = self.plot_item.plot(pen=pen)

        # Crosshair lines
        self.v_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#475569", style=Qt.PenStyle.DashLine))
        self.h_line = pg.InfiniteLine(angle=0, movable=False, pen=pg.mkPen("#475569", style=Qt.PenStyle.DashLine))
        self.plot_item.addItem(self.v_line, ignoreBounds=True)
        self.plot_item.addItem(self.h_line, ignoreBounds=True)

        # Connect mouse hover for crosshair inspection
        self.plot_item.scene().sigMouseMoved.connect(self._on_mouse_moved)

        layout.addWidget(self.plot_item, 1)

    def add_point(self, t_s: float, value: float) -> None:
        """Appends a new (timestamp, value) sample to the rolling buffer."""
        self._time_buffer.append(t_s)
        self._val_buffer.append(value)

    def update_plot(self) -> None:
        """Redraws the plot curve with currently buffered samples."""
        if self.is_paused or len(self._time_buffer) < 2:
            return

        t_data = np.array(self._time_buffer)
        v_data = np.array(self._val_buffer)

        self.curve.setData(t_data, v_data)

        # Rolling time window auto-scroll
        latest_t = t_data[-1]
        min_t = max(0.0, latest_t - self.window_duration_s)
        self.plot_item.setXRange(min_t, latest_t + 0.1, padding=0.02)

    def set_time_window(self, duration_s: float) -> None:
        """Changes the horizontal rolling time window length (e.g. 5s, 10s, 30s)."""
        self.window_duration_s = max(1.0, duration_s)

    def set_paused(self, paused: bool) -> None:
        """Freezes/unfreezes curve rendering for inspection."""
        self.is_paused = paused

    def clear_plot(self) -> None:
        """Clears all buffered points and resets curve."""
        self._time_buffer.clear()
        self._val_buffer.clear()
        self.curve.clear()
        self.lbl_cursor.setText("Cursor: —")

    def _on_mouse_moved(self, pos) -> None:
        """Updates crosshair lines and cursor coordinate readout label."""
        if self.plot_item.sceneBoundingRect().contains(pos):
            mouse_point = self.plot_item.plotItem.vb.mapSceneToView(pos)
            x_val = mouse_point.x()
            y_val = mouse_point.y()
            self.v_line.setPos(x_val)
            self.h_line.setPos(y_val)
            self.lbl_cursor.setText(f"T={x_val:.2f}s | {y_val:.2f} {self.unit}")
