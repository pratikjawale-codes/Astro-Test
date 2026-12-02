"""Real-time streaming time-series plot widget using pyqtgraph."""

from collections import deque
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from astro_test.analytics.envelope_decimator import (
    MinMaxEnvelopeDecimator,
)
from astro_test.services.unit_service import unit_service


class LivePlotWidget(QFrame):
    """
    High-performance real-time streaming plot widget powered by pyqtgraph.
    Displays rolling time-window telemetry with interactive inspection cursors,
    raw vs. engineering unit toggling, interactive unit conversion, and staleness indicators.
    """

    unit_changed = Signal(str, str)  # (channel_id, new_unit)

    def __init__(
        self,
        channel_id: str,
        title: str,
        unit: str,
        raw_unit: str = "V",
        curve_color: str = "#ffb829",
        max_buffer_points: int = 500_000,
        lod_target_points: int = 2000,
        lod_mode: str = "LTTB",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.channel_id = channel_id
        self.title_text = title
        self.unit = unit
        self.base_unit = unit
        self.display_unit = unit
        self.raw_unit = raw_unit
        self.curve_color = curve_color
        self.max_buffer_points = max_buffer_points
        self.lod_target_points = max(50, lod_target_points)
        self.lod_mode = lod_mode.upper()
        self._last_rendered_points = 0
        self._last_total_points = 0

        self.window_duration_s = 10.0
        self.is_paused = False
        self.display_mode = "ENGINEERING"  # "ENGINEERING" or "RAW"
        self._is_stale = False

        self._time_buffer: deque[float] = deque(maxlen=max_buffer_points)
        self._val_buffer: deque[float] = deque(maxlen=max_buffer_points)
        self._raw_val_buffer: deque[float] = deque(maxlen=max_buffer_points)
        self._dirty: bool = True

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

        # Interactive Unit Conversion Dropdown
        self.combo_unit = QComboBox()
        self.combo_unit.setObjectName("plotUnitCombo")
        self.combo_unit.setToolTip("Switch plot Y-axis engineering unit")
        self.combo_unit.setStyleSheet("""
            QComboBox {
                background-color: rgba(255, 184, 41, 0.08);
                color: #ffb829;
                border: 1px solid rgba(255, 184, 41, 0.40);
                border-radius: 1px;
                padding: 1px 5px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 10px;
                font-weight: 700;
            }
            QComboBox:hover {
                background-color: rgba(255, 184, 41, 0.20);
                border-color: #ffb829;
            }
            QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 12px;
                border-left: none;
            }
            QComboBox QAbstractItemView {
                background-color: #161616;
                color: #ffffff;
                selection-background-color: #ffb829;
                selection-color: #000000;
                border: 1px solid #333333;
            }
        """)
        self._populate_unit_combo(self.unit)
        self.combo_unit.currentIndexChanged.connect(self._on_unit_combo_changed)
        header.addWidget(self.combo_unit)

        # Dynamic Level of Detail (LOD) Downsampler Selector
        self.combo_lod = QComboBox()
        self.combo_lod.setObjectName("plotLodCombo")
        self.combo_lod.setToolTip("Dynamic Level-of-Detail Decimation (LTTB / Min-Max / Raw 1:1)")
        self.combo_lod.addItems(["LOD: LTTB", "LOD: Min-Max", "LOD: Off (1:1)"])
        self.combo_lod.setStyleSheet("""
            QComboBox {
                background-color: rgba(0, 192, 240, 0.08);
                color: #00c0f0;
                border: 1px solid rgba(0, 192, 240, 0.40);
                border-radius: 1px;
                padding: 1px 5px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 10px;
                font-weight: 700;
            }
            QComboBox:hover {
                background-color: rgba(0, 192, 240, 0.20);
                border-color: #00c0f0;
            }
            QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 12px;
                border-left: none;
            }
            QComboBox QAbstractItemView {
                background-color: #161616;
                color: #ffffff;
                selection-background-color: #00c0f0;
                selection-color: #000000;
                border: 1px solid #333333;
            }
        """)
        lod_idx_map = {"LTTB": 0, "MIN_MAX": 1, "OFF": 2}
        self.combo_lod.setCurrentIndex(lod_idx_map.get(self.lod_mode, 0))
        self.combo_lod.currentIndexChanged.connect(self._on_lod_combo_changed)
        header.addWidget(self.combo_lod)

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

    def _populate_unit_combo(self, base_unit: str) -> None:
        """Populates plot header unit dropdown with compatible engineering units."""
        self.combo_unit.blockSignals(True)
        self.combo_unit.clear()
        units = unit_service.get_compatible_units(base_unit)
        self.combo_unit.addItems(units)
        idx = self.combo_unit.findText(self.display_unit)
        if idx >= 0:
            self.combo_unit.setCurrentIndex(idx)
        else:
            self.combo_unit.setCurrentIndex(0)
            self.display_unit = self.combo_unit.currentText()
        self.combo_unit.blockSignals(False)

    def _on_unit_combo_changed(self, index: int) -> None:
        """Handler for plot header unit dropdown change."""
        if index < 0:
            return
        new_unit = self.combo_unit.currentText()
        self.set_display_unit(new_unit)
        self.unit_changed.emit(self.channel_id, new_unit)

    def _on_lod_combo_changed(self, index: int) -> None:
        """Handler for LOD downsampler dropdown change."""
        lod_modes = {0: "LTTB", 1: "MIN_MAX", 2: "OFF"}
        self.lod_mode = lod_modes.get(index, "LTTB")
        self._dirty = True
        self.update_plot()

    def set_lod_mode(self, mode: str) -> None:
        """Programmatically sets the LOD downsampling mode ('LTTB', 'MIN_MAX', or 'OFF')."""
        mode_upper = mode.upper()
        if mode_upper in ("LTTB", "MIN_MAX", "OFF"):
            self.lod_mode = mode_upper
            lod_idx_map = {"LTTB": 0, "MIN_MAX": 1, "OFF": 2}
            self.combo_lod.blockSignals(True)
            self.combo_lod.setCurrentIndex(lod_idx_map[mode_upper])
            self.combo_lod.blockSignals(False)
            self._dirty = True
            self.update_plot()

    def set_display_unit(self, unit_str: str) -> None:
        """Dynamically switches displayed engineering unit on Y-axis and plot data."""
        if self.display_unit == unit_str and self.combo_unit.currentText() == unit_str:
            return

        self.display_unit = unit_str
        self.combo_unit.blockSignals(True)
        idx = self.combo_unit.findText(unit_str)
        if idx >= 0:
            self.combo_unit.setCurrentIndex(idx)
        else:
            self.combo_unit.addItem(unit_str)
            self.combo_unit.setCurrentText(unit_str)
        self.combo_unit.blockSignals(False)

        self._update_title_label()
        if self.display_mode == "ENGINEERING":
            self.plot_item.setLabel("left", self.title_text, units=self.display_unit)
        self._dirty = True
        self.auto_range_y()
        self.update_plot()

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
        self.base_unit = unit
        self.display_unit = unit
        self.raw_unit = raw_unit
        if curve_color:
            self.curve_color = curve_color
            pen = pg.mkPen(color=self.curve_color, width=1.8)
            self.curve.setPen(pen)
        self._populate_unit_combo(unit)
        self._update_title_label()
        self.plot_item.setLabel("left", self.title_text, units=self.active_unit)

    @property
    def active_unit(self) -> str:
        """Returns the unit corresponding to the active display mode."""
        return self.display_unit if self.display_mode == "ENGINEERING" else self.raw_unit

    def _update_title_label(self) -> None:
        """Refreshes the card header text with clear engineering title, channel ID, unit, and staleness."""
        if self.display_mode == "ENGINEERING":
            title = f"{self.title_text} [{self.channel_id}] ({self.display_unit})"
        else:
            title = f"{self.title_text} [{self.channel_id}] [RAW ({self.raw_unit})]"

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
            self.plot_item.setLabel("left", self.title_text, units=self.display_unit)
            self.combo_unit.setEnabled(True)
        else:
            self.plot_item.setLabel("left", f"{self.title_text} (Raw)", units=self.raw_unit)
            self.combo_unit.setEnabled(False)

        self._dirty = True
        self.auto_range_y()
        self.update_plot()

    def auto_range_y(self) -> None:
        """Auto-ranges the vertical Y-axis to current data bounds."""
        buf = self._val_buffer if self.display_mode == "ENGINEERING" else self._raw_val_buffer
        if len(buf) >= 2:
            vals = np.array(buf)
            if self.display_mode == "ENGINEERING" and self.display_unit != self.base_unit:
                cache_key = (self.base_unit, self.display_unit)
                if cache_key in unit_service._display_conversion_cache:
                    m, c = unit_service._display_conversion_cache[cache_key]
                else:
                    unit_service.convert_display_fast(1.0, self.base_unit, self.display_unit)
                    m, c = unit_service._display_conversion_cache.get(cache_key, (1.0, 0.0))
                vals = vals * m + c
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
        self._dirty = True

    def add_points(self, points: list[tuple[float, float, float | None]]) -> None:
        """Batch appends [(timestamp, engineering_value, raw_value)] samples to rolling buffers."""
        if not points:
            return
        if self._is_stale:
            self.clear_stale()
        for t_s, value, raw_value in points:
            self._time_buffer.append(t_s)
            self._val_buffer.append(value)
            self._raw_val_buffer.append(raw_value if raw_value is not None else value)
        self._dirty = True

    def update_plot(self) -> None:
        """Redraws the plot curve with currently buffered samples according to display mode, active unit, and LOD decimation."""
        if self.is_paused or not self._dirty or len(self._time_buffer) < 2:
            return
        self._dirty = False

        t_data = np.asarray(self._time_buffer, dtype=np.float64)
        if self.display_mode == "ENGINEERING":
            v_data = np.asarray(self._val_buffer, dtype=np.float64)
            if self.display_unit != self.base_unit:
                cache_key = (self.base_unit, self.display_unit)
                if cache_key in unit_service._display_conversion_cache:
                    m, c = unit_service._display_conversion_cache[cache_key]
                else:
                    unit_service.convert_display_fast(1.0, self.base_unit, self.display_unit)
                    m, c = unit_service._display_conversion_cache.get(cache_key, (1.0, 0.0))
                v_data = v_data * m + c
        else:
            v_data = np.asarray(self._raw_val_buffer, dtype=np.float64)

        # Slice visible window
        latest_t = float(t_data[-1])
        t_first = float(t_data[0])
        if self.window_duration_s > 0:
            target_min = latest_t - self.window_duration_s
            min_t = max(t_first, target_min)
            if t_data[0] < min_t:
                start_idx = min(len(t_data) - 1, int(np.searchsorted(t_data, min_t)))
                t_vis = t_data[start_idx:]
                v_vis = v_data[start_idx:]
            else:
                t_vis = t_data
                v_vis = v_data
        else:
            # Full Run / Overview mode
            min_t = t_first
            t_vis = t_data
            v_vis = v_data

        if len(t_vis) < 2 and len(t_data) >= 2:
            t_vis = t_data[-2:]
            v_vis = v_data[-2:]

        self._last_total_points = len(t_vis)

        # Dynamic Level of Detail (LOD) downsampling (auto-select fast Min-Max above 20k points)
        if self.lod_mode != "OFF" and len(t_vis) > self.lod_target_points:
            if self.lod_mode == "LTTB" and len(t_vis) <= 20_000:
                t_render, v_render, _ = MinMaxEnvelopeDecimator.decimate_lttb(
                    t_vis, v_vis, target_points=self.lod_target_points
                )
            else:
                t_render, v_render, _ = MinMaxEnvelopeDecimator.decimate_arrays(
                    t_vis, v_vis, target_points=self.lod_target_points
                )
            self.curve.setData(t_render, v_render)
            self._last_rendered_points = len(t_render)
        else:
            self.curve.setData(t_vis, v_vis)
            self._last_rendered_points = len(t_vis)

        # Update X-axis range strictly guaranteeing x_min < x_max
        if self.window_duration_s > 0:
            x_min = min(min_t, latest_t)
            x_max = max(min_t + 0.1, latest_t + 0.1)
            self.plot_item.setXRange(x_min, x_max, padding=0.02)
        elif len(t_data) >= 2:
            x_min = min(t_data[0], t_data[-1])
            x_max = max(t_data[0] + 0.1, t_data[-1] + 0.1)
            self.plot_item.setXRange(x_min, x_max, padding=0.02)

    def set_time_window(self, duration_s: float) -> None:
        """Changes the horizontal rolling time window length (e.g. 5s, 10s, 30s, 60s, or 0.0 for Full Run)."""
        self.window_duration_s = max(0.0, duration_s)
        self._dirty = True
        if len(self._time_buffer) >= 2:
            latest_t = float(self._time_buffer[-1])
            first_t = float(self._time_buffer[0])
            if self.window_duration_s > 0:
                min_t = max(first_t, latest_t - self.window_duration_s)
                self.plot_item.setXRange(min(min_t, latest_t), max(min_t + 0.1, latest_t + 0.1), padding=0.02)
            else:
                self.plot_item.setXRange(min(first_t, latest_t), max(first_t + 0.1, latest_t + 0.1), padding=0.02)

    def set_paused(self, paused: bool) -> None:
        """Freezes/unfreezes curve rendering for inspection."""
        self.is_paused = paused

    def clear_plot(self) -> None:
        """Clears all buffered points and resets curve."""
        self._time_buffer.clear()
        self._val_buffer.clear()
        self._raw_val_buffer.clear()
        self._last_rendered_points = 0
        self._last_total_points = 0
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
