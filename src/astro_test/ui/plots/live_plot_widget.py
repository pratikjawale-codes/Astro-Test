"""Real-time streaming time-series plot widget using pyqtgraph."""

from collections import deque
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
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
    Displays rolling time-window telemetry with interactive inspection cursors,
    raw vs. engineering unit toggling, and staleness indicators.
    """

    def __init__(
        self,
        channel_id: str,
        title: str,
        unit: str,
        raw_unit: str = "V",
        curve_color: str = "#ffb829",
        max_buffer_points: int = 2000,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.channel_id = channel_id
        self.title_text = title
        self.unit = unit
        self.raw_unit = raw_unit
        self.curve_color = curve_color
        self.max_buffer_points = max_buffer_points

        self.window_duration_s = 10.0
        self.is_paused = False
        self.display_mode = "ENGINEERING"  # "ENGINEERING" or "RAW"
        self._is_stale = False

        self._time_buffer: deque[float] = deque(maxlen=max_buffer_points)
        self._val_buffer: deque[float] = deque(maxlen=max_buffer_points)
        self._raw_val_buffer: deque[float] = deque(maxlen=max_buffer_points)

        self._build_ui()

    def _build_ui(self) -> None:
        self.setObjectName("plotCard")
        self.setStyleSheet("""
            #plotCard {
                background-color: #111111;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px;
            }
            #plotHeaderLabel {
                color: #ffffff;
                font-weight: 700;
                font-size: 12px;
                letter-spacing: 0.2px;
            }
            #plotCursorLabel {
                color: #ffb829;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 10.5px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        # Plot title row
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self.lbl_title = QLabel()
        self.lbl_title.setObjectName("plotHeaderLabel")
        self._update_title_label()
        header.addWidget(self.lbl_title)

        header.addStretch(1)

        self.btn_autorange = QPushButton("AUTO +")
        self.btn_autorange.setToolTip("Auto-range Y-axis to visible telemetry")
        self.btn_autorange.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #ededed;
                border: 1px solid rgba(242, 242, 242, 0.35);
                border-radius: 1px;
                padding: 1px 7px;
                font-size: 9.5px;
                font-weight: 600;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.12);
                border-color: #ffffff;
                color: #ffffff;
            }
            QPushButton:pressed {
                border-color: #ffb829;
                color: #ffb829;
            }
        """)
        self.btn_autorange.clicked.connect(self.auto_range_y)
        header.addWidget(self.btn_autorange)

        self.lbl_cursor = QLabel("Cursor: —")
        self.lbl_cursor.setObjectName("plotCursorLabel")
        header.addWidget(self.lbl_cursor)
        layout.addLayout(header)

        # pyqtgraph PlotWidget setup
        pg.setConfigOption("background", "#050505")
        pg.setConfigOption("foreground", "#898989")
        pg.setConfigOptions(antialias=True)

        self.plot_item = pg.PlotWidget()
        self.plot_item.setMouseEnabled(x=True, y=True)
        self.plot_item.showGrid(x=True, y=True, alpha=0.15)
        self.plot_item.setLabel("bottom", "Time Offset", units="s")
        self.plot_item.setLabel("left", self.title_text, units=self.unit)
        self.plot_item.setDownsampling(auto=True, mode="peak")
        self.plot_item.setClipToView(True)

        # Main curve
        pen = pg.mkPen(color=self.curve_color, width=1.8)
        self.curve = self.plot_item.plot(pen=pen)

        # Crosshair lines in AstroBase Amber
        self.v_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#ffb82980", style=Qt.PenStyle.DashLine))
        self.h_line = pg.InfiniteLine(angle=0, movable=False, pen=pg.mkPen("#ffb82980", style=Qt.PenStyle.DashLine))
        self.plot_item.addItem(self.v_line, ignoreBounds=True)
        self.plot_item.addItem(self.h_line, ignoreBounds=True)

        # Connect mouse hover for crosshair inspection
        self.plot_item.scene().sigMouseMoved.connect(self._on_mouse_moved)

        layout.addWidget(self.plot_item, 1)

    def set_channel_identity(
        self,
        channel_id: str,
        title: str,
        unit: str,
        raw_unit: str = "V",
        curve_color: str | None = None,
    ) -> None:
        """Dynamically rebinds plot identity for custom or auto-routed channels."""
        self.channel_id = channel_id
        self.title_text = title
        self.unit = unit
        self.raw_unit = raw_unit
        if curve_color:
            self.curve_color = curve_color
            pen = pg.mkPen(color=self.curve_color, width=1.8)
            self.curve.setPen(pen)
        self._update_title_label()
        self.plot_item.setLabel("left", self.title_text, units=self.active_unit)

    @property
    def active_unit(self) -> str:
        """Returns the unit corresponding to the active display mode."""
        return self.unit if self.display_mode == "ENGINEERING" else self.raw_unit

    def _update_title_label(self) -> None:
        """Refreshes the card header text with current channel ID, unit, and staleness."""
        if self.display_mode == "ENGINEERING":
            title = f"{self.channel_id} — {self.title_text} ({self.unit})"
        else:
            title = f"{self.channel_id} — {self.title_text} [RAW ({self.raw_unit})]"

        if self._is_stale:
            title += " [OFFLINE / STALE]"

        self.lbl_title.setText(title)

    def set_display_mode(self, mode: str) -> None:
        """
        Toggles between 'ENGINEERING' units and 'RAW' transducer voltage/counts.
        Dynamically updates Y-axis label, plot curve, and cursor formatting.
        """
        mode_upper = mode.upper()
        if mode_upper not in ("ENGINEERING", "RAW") or mode_upper == self.display_mode:
            return

        self.display_mode = mode_upper
        self._update_title_label()

        if self.display_mode == "ENGINEERING":
            self.plot_item.setLabel("left", self.title_text, units=self.unit)
        else:
            self.plot_item.setLabel("left", f"{self.title_text} (Raw)", units=self.raw_unit)

        self.auto_range_y()
        self.update_plot()

    def auto_range_y(self) -> None:
        """Auto-ranges the vertical Y-axis to current data bounds."""
        buf = self._val_buffer if self.display_mode == "ENGINEERING" else self._raw_val_buffer
        if len(buf) >= 2:
            vals = np.array(buf)
            ymin, ymax = float(np.min(vals)), float(np.max(vals))
            margin = max(1e-3, (ymax - ymin) * 0.1)
            self.plot_item.setYRange(ymin - margin, ymax + margin, padding=0.0)
        else:
            self.plot_item.enableAutoRange(axis=pg.ViewBox.YAxis, enable=True)
            self.plot_item.autoRange()

    def mark_stale(self) -> None:
        """Visually flags stream as offline/stale upon watchdog dropout."""
        if self._is_stale:
            return
        self._is_stale = True
        self._update_title_label()
        # Dim curve styling with dashed muted line to avoid misrepresenting frozen data as live
        self.curve.setPen(pg.mkPen(color="#64748b", width=1.5, style=Qt.PenStyle.DashLine))
        self.lbl_cursor.setText("Cursor: [OFFLINE / STALE]")

    def clear_stale(self) -> None:
        """Restores nominal curve and header styling when telemetry resumes."""
        if not self._is_stale:
            return
        self._is_stale = False
        self._update_title_label()
        self.curve.setPen(pg.mkPen(color=self.curve_color, width=1.8))
        self.lbl_cursor.setText("Cursor: —")

    def add_point(self, t_s: float, value: float, raw_value: float | None = None) -> None:
        """Appends a new (timestamp, engineering_value, raw_value) sample to rolling buffers."""
        if self._is_stale:
            self.clear_stale()

        self._time_buffer.append(t_s)
        self._val_buffer.append(value)
        self._raw_val_buffer.append(raw_value if raw_value is not None else value)

    def update_plot(self) -> None:
        """Redraws the plot curve with currently buffered samples according to display mode."""
        if self.is_paused or len(self._time_buffer) < 2:
            return

        t_data = np.array(self._time_buffer)
        v_data = np.array(self._val_buffer if self.display_mode == "ENGINEERING" else self._raw_val_buffer)

        self.curve.setData(t_data, v_data)

        # Rolling time window auto-scroll
        latest_t = t_data[-1]
        min_t = max(0.0, latest_t - self.window_duration_s)
        self.plot_item.setXRange(min_t, latest_t + 0.1, padding=0.02)

    def set_time_window(self, duration_s: float) -> None:
        """Changes the horizontal rolling time window length (e.g. 5s, 10s, 30s)."""
        self.window_duration_s = max(1.0, duration_s)
        if len(self._time_buffer) >= 2:
            latest_t = self._time_buffer[-1]
            min_t = max(0.0, latest_t - self.window_duration_s)
            self.plot_item.setXRange(min_t, latest_t + 0.1, padding=0.02)

    def set_paused(self, paused: bool) -> None:
        """Freezes/unfreezes curve rendering for inspection."""
        self.is_paused = paused

    def clear_plot(self) -> None:
        """Clears all buffered points and resets curve."""
        self._time_buffer.clear()
        self._val_buffer.clear()
        self._raw_val_buffer.clear()
        self.curve.clear()
        self.clear_stale()
        self.lbl_cursor.setText("Cursor: —")

    def _on_mouse_moved(self, pos) -> None:
        """Updates crosshair lines and cursor coordinate readout label."""
        if self.plot_item.sceneBoundingRect().contains(pos):
            mouse_point = self.plot_item.plotItem.vb.mapSceneToView(pos)
            x_val = mouse_point.x()
            y_val = mouse_point.y()
            self.v_line.setPos(x_val)
            self.h_line.setPos(y_val)
            stale_tag = " [STALE]" if self._is_stale else ""
            self.lbl_cursor.setText(f"T={x_val:.2f}s | {y_val:.2f} {self.active_unit}{stale_tag}")
