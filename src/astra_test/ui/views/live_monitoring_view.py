"""Live Telemetry Monitoring View featuring 4-channel pyqtgraph plots with multi-layout display options."""

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from astra_test.ui.plots.live_plot_widget import LivePlotWidget


class LiveMonitoringView(QWidget):
    """
    Real-time multi-channel time-series monitoring dashboard powered by pyqtgraph.
    Displays rolling time windows, crosshair readouts, pause/inspection controls,
    and flexible layout modes (2x2 Quad Grid, Stacked Stripcharts, Single Channel Focus).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.plot_widgets: dict[str, LivePlotWidget] = {}
        self._is_paused = False

        self._build_ui()

        # 30 Hz plot redraw timer
        self._plot_timer = QTimer(self)
        self._plot_timer.timeout.connect(self._redraw_plots)
        self._plot_timer.start(33)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)

        # Toolbar controls row
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(10)

        title_lbl = QLabel("LIVE TELEMETRY MONITORING")
        title_lbl.setStyleSheet("color: #f8fafc; font-weight: 800; font-size: 15px; letter-spacing: 0.5px;")
        toolbar.addWidget(title_lbl)

        toolbar.addStretch(1)

        # Layout Selector (Display Options)
        toolbar.addWidget(QLabel("Display Layout:"))
        self.combo_layout = QComboBox()
        self.combo_layout.addItems([
            "2x2 Quad Grid",
            "Stacked Stripcharts (Wide)",
            "Focus: CH-001 Chamber Pressure",
            "Focus: CH-002 Feedline Temp",
            "Focus: CH-003 Turbopump Vibe",
            "Focus: CH-004 Propellant Flow",
        ])
        self.combo_layout.currentIndexChanged.connect(self._on_layout_changed)
        toolbar.addWidget(self.combo_layout)

        # Time Window selector
        toolbar.addWidget(QLabel("Window:"))
        self.combo_window = QComboBox()
        self.combo_window.addItems(["5 Seconds", "10 Seconds", "30 Seconds", "60 Seconds"])
        self.combo_window.setCurrentIndex(1)  # 10s default
        self.combo_window.currentIndexChanged.connect(self._on_window_changed)
        toolbar.addWidget(self.combo_window)

        # Unit Toggle (REQ-UI-002: Raw vs. Engineering Unit Toggling)
        toolbar.addWidget(QLabel("Units:"))
        self.combo_units = QComboBox()
        self.combo_units.addItems(["Engineering Units", "Raw Volts (V)"])
        self.combo_units.currentIndexChanged.connect(self._on_units_changed)
        toolbar.addWidget(self.combo_units)

        # Auto-range All Y axes
        btn_autorange = QPushButton("AUTO-RANGE ALL")
        btn_autorange.setStyleSheet("""
            QPushButton {
                background-color: #18202e;
                color: #94a3b8;
                border: 1px solid #2b374c;
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: 600;
                font-size: 11px;
            }
            QPushButton:hover { background-color: #222c40; color: #f8fafc; border-color: #38bdf8; }
            QPushButton:pressed { background-color: #2563eb; color: #ffffff; padding-top: 7px; }
        """)
        btn_autorange.clicked.connect(self.auto_range_all)
        toolbar.addWidget(btn_autorange)

        # Pause / Inspect Toggle
        self.btn_pause = QPushButton("PAUSE VIEW")
        self.btn_pause.setCheckable(True)
        self.btn_pause.setStyleSheet("""
            QPushButton {
                background-color: #18202e;
                color: #94a3b8;
                border: 1px solid #2b374c;
                border-radius: 4px;
                padding: 5px 12px;
                font-weight: 600;
                font-size: 11px;
            }
            QPushButton:hover { background-color: #222c40; color: #f8fafc; border-color: #38bdf8; }
            QPushButton:checked {
                background-color: #d97706;
                color: #ffffff;
                border-color: #f59e0b;
            }
            QPushButton:pressed { background-color: #b45309; padding-top: 7px; }
        """)
        self.btn_pause.toggled.connect(self._on_pause_toggled)
        toolbar.addWidget(self.btn_pause)

        # Clear Plot Curves
        btn_clear = QPushButton("CLEAR PLOTS")
        btn_clear.setStyleSheet("""
            QPushButton {
                background-color: #18202e;
                color: #94a3b8;
                border: 1px solid #2b374c;
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: 600;
                font-size: 11px;
            }
            QPushButton:hover { background-color: #222c40; color: #f8fafc; border-color: #ef4444; }
            QPushButton:pressed { background-color: #dc2626; color: #ffffff; padding-top: 7px; }
        """)
        btn_clear.clicked.connect(self.clear_all_plots)
        toolbar.addWidget(btn_clear)

        layout.addLayout(toolbar)

        # Grid of Live Plots
        self.grid = QGridLayout()
        self.grid.setSpacing(10)

        channels_info = [
            ("CH-001", "Chamber Pressure", "kPa", "#38bdf8", 0, 0),
            ("CH-002", "Feedline Temperature", "°C", "#f59e0b", 0, 1),
            ("CH-003", "Turbopump Vibration", "m/s²", "#10b981", 1, 0),
            ("CH-004", "Propellant Flow Rate", "L/min", "#c084fc", 1, 1),
        ]

        for cid, name, unit, color, row, col in channels_info:
            plot_w = LivePlotWidget(
                channel_id=cid,
                title=name,
                unit=unit,
                raw_unit="V",
                curve_color=color,
                parent=self,
            )
            self.plot_widgets[cid] = plot_w
            self.grid.addWidget(plot_w, row, col)

        layout.addLayout(self.grid, 1)

    def _on_layout_changed(self, index: int) -> None:
        """Dynamically arranges plots based on selected layout mode."""
        for cid, widget in self.plot_widgets.items():
            self.grid.removeWidget(widget)
            widget.setVisible(True)

        if index == 0:  # 2x2 Quad Grid
            self.grid.addWidget(self.plot_widgets["CH-001"], 0, 0)
            self.grid.addWidget(self.plot_widgets["CH-002"], 0, 1)
            self.grid.addWidget(self.plot_widgets["CH-003"], 1, 0)
            self.grid.addWidget(self.plot_widgets["CH-004"], 1, 1)

        elif index == 1:  # Stacked Stripcharts (Wide)
            self.grid.addWidget(self.plot_widgets["CH-001"], 0, 0)
            self.grid.addWidget(self.plot_widgets["CH-002"], 1, 0)
            self.grid.addWidget(self.plot_widgets["CH-003"], 2, 0)
            self.grid.addWidget(self.plot_widgets["CH-004"], 3, 0)

        else:  # Single Channel Focus (indices 2, 3, 4, 5)
            focus_channels = ["CH-001", "CH-002", "CH-003", "CH-004"]
            selected_cid = focus_channels[index - 2]
            for cid, widget in self.plot_widgets.items():
                if cid == selected_cid:
                    self.grid.addWidget(widget, 0, 0)
                    widget.setVisible(True)
                else:
                    widget.setVisible(False)

        self.auto_range_all()

    def add_sample(self, channel_id: str, t_offset_s: float, value: float, raw_value: float | None = None) -> None:
        """Adds a sample point to the target channel plot buffer."""
        if channel_id in self.plot_widgets:
            self.plot_widgets[channel_id].add_point(t_offset_s, value, raw_value)

    def mark_channels_stale(self, stale_channel_ids: list[str]) -> None:
        """Flags specified channels as stale upon watchdog dropout (REQ-VAL-004)."""
        for cid in stale_channel_ids:
            if cid in self.plot_widgets:
                self.plot_widgets[cid].mark_stale()

    def set_display_mode(self, mode: str) -> None:
        """Sets display mode ('ENGINEERING' or 'RAW') across all channel plots."""
        idx = 0 if mode.upper() == "ENGINEERING" else 1
        self.combo_units.setCurrentIndex(idx)
        for widget in self.plot_widgets.values():
            widget.set_display_mode(mode)

    def auto_range_all(self) -> None:
        """Auto-ranges the vertical axes across all live plot curves."""
        for widget in self.plot_widgets.values():
            if widget.isVisible():
                widget.auto_range_y()

    def _on_units_changed(self, index: int) -> None:
        mode = "ENGINEERING" if index == 0 else "RAW"
        for widget in self.plot_widgets.values():
            widget.set_display_mode(mode)

    def _redraw_plots(self) -> None:
        """Periodic 30 Hz timer slot to update pyqtgraph curves."""
        if self._is_paused:
            return
        for widget in self.plot_widgets.values():
            if widget.isVisible():
                widget.update_plot()

    def _on_window_changed(self, index: int) -> None:
        durations = [5.0, 10.0, 30.0, 60.0]
        dur = durations[index] if index < len(durations) else 10.0
        for widget in self.plot_widgets.values():
            widget.set_time_window(dur)

    def _on_pause_toggled(self, checked: bool) -> None:
        self._is_paused = checked
        self.btn_pause.setText("RESUME VIEW" if checked else "PAUSE VIEW")
        for widget in self.plot_widgets.values():
            widget.set_paused(checked)

    def clear_all_plots(self) -> None:
        """Clears all curves in all plot widgets."""
        for widget in self.plot_widgets.values():
            widget.clear_plot()
