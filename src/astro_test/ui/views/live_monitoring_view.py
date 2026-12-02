"""Live Telemetry Monitoring View featuring 4-channel pyqtgraph plots with multi-layout display options."""

import logging
from typing import Any
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from astro_test.analytics.channel_router import ChannelRouter
from astro_test.services.unit_service import unit_service
from astro_test.ui.dialogs.unit_converter_dialog import EngineeringUnitConverterDialog
from astro_test.ui.plots.live_plot_widget import LivePlotWidget

logger = logging.getLogger("astro_test.ui.live_monitoring")


class LiveMonitoringView(QWidget):
    """
    Real-time multi-channel time-series monitoring dashboard powered by pyqtgraph.
    Displays rolling time windows, crosshair readouts, pause/inspection controls,
    and flexible layout modes (2x2 Quad Grid, Stacked Stripcharts, Single Channel Focus).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.plot_widgets: dict[str, LivePlotWidget] = {}
        self.primary_plots: list[LivePlotWidget] = []
        self.auxiliary_plots: dict[str, LivePlotWidget] = {}
        self._received_sample_counts: dict[str, int] = {}
        self._is_paused = False
        self.coordinator: Any = None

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

        title_lbl = QLabel("LIVE TELEMETRY MONITORING // HUD")
        title_lbl.setStyleSheet("color: #ffffff; font-weight: 800; font-size: 13px; letter-spacing: 1.2px; text-transform: uppercase;")
        toolbar.addWidget(title_lbl)

        # 1-Click Customer Demonstration Button
        self.btn_demo = QPushButton("⚡ LAUNCH HOT-FIRE DEMO +")
        self.btn_demo.setToolTip("Immediately load canonical 7-phase hot-fire test telemetry and start live streaming playback")
        self.btn_demo.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 184, 41, 0.10);
                color: #ffb829;
                border: 1px solid #ffb829;
                border-radius: 1px;
                padding: 5px 14px;
                font-weight: 700;
                font-size: 11px;
                letter-spacing: 0.6px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: #ffb829;
                color: #000000;
                font-weight: 800;
            }
            QPushButton:pressed {
                background-color: #d97706;
                color: #000000;
                padding-top: 6px;
            }
        """)
        self.btn_demo.clicked.connect(self._on_launch_hotfire_demo)
        toolbar.addWidget(self.btn_demo)

        self.btn_playback_scrubber = QPushButton("🎬 PLAYBACK SCRUBBER +")
        self.btn_playback_scrubber.setToolTip("Open interactive Mission Playback Scrubber and Post-Test Event Replay HUD")
        self.btn_playback_scrubber.setStyleSheet("""
            QPushButton {
                background-color: rgba(168, 85, 247, 0.10);
                color: #c084fc;
                border: 1px solid rgba(168, 85, 247, 0.45);
                border-radius: 1px;
                padding: 5px 12px;
                font-weight: 700;
                font-size: 11px;
                letter-spacing: 0.5px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: #a855f7;
                color: #ffffff;
            }
        """)
        self.btn_playback_scrubber.clicked.connect(self._open_playback_scrubber_dialog)
        toolbar.addWidget(self.btn_playback_scrubber)

        toolbar.addStretch(1)

        # Layout Selector (Display Options)
        toolbar.addWidget(QLabel("Display Layout:"))
        self.combo_layout = QComboBox()
        self.combo_layout.addItems([
            "2x2 Quad Grid",
            "Stacked Stripcharts (Wide)",
            "All Channels Grid (Scrollable)",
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
        self.combo_window.addItems(["5 Seconds", "10 Seconds", "30 Seconds", "60 Seconds", "Full Run / Overview"])
        self.combo_window.setCurrentIndex(1)  # 10s default
        self.combo_window.currentIndexChanged.connect(self._on_window_changed)
        toolbar.addWidget(self.combo_window)

        # Unit Toggle (REQ-UI-002: Raw vs. Engineering Unit Toggling)
        toolbar.addWidget(QLabel("Units:"))
        self.combo_units = QComboBox()
        self.combo_units.addItems(["Engineering Units", "Raw Volts (V)"])
        self.combo_units.currentIndexChanged.connect(self._on_units_changed)
        toolbar.addWidget(self.combo_units)

        # Global System Unit Standard Selector
        toolbar.addWidget(QLabel("System:"))
        self.combo_unit_system = QComboBox()
        self.combo_unit_system.addItems([
            "Default (Configured)",
            "SI Metric (bar, °C, kN)",
            "Aerospace / US (psi, °F, lbf)",
            "Base SI (Pa, K, N)",
        ])
        self.combo_unit_system.currentIndexChanged.connect(self._on_unit_system_changed)
        toolbar.addWidget(self.combo_unit_system)

        # Interactive Unit Converter Tool Button
        self.btn_converter = QPushButton("🔄 CONVERTER +")
        self.btn_converter.setToolTip("Open interactive multi-quantity Engineering Unit Converter")
        self.btn_converter.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 184, 41, 0.08);
                color: #ffb829;
                border: 1px solid rgba(255, 184, 41, 0.40);
                border-radius: 1px;
                padding: 5px 10px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-weight: 700;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #ffb829;
                color: #000000;
            }
        """)
        self.btn_converter.clicked.connect(self._open_unit_converter_dialog)
        toolbar.addWidget(self.btn_converter)

        # Auto-range All Y axes
        btn_autorange = QPushButton("AUTORANGE +")
        btn_autorange.setStyleSheet("""
            QPushButton {
                background-color: #111111;
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px;
                padding: 5px 12px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-weight: 700;
                font-size: 11px;
            }
            QPushButton:hover { background-color: #1a1a1a; color: #ffb829; border-color: #ffb829; }
            QPushButton:pressed { background-color: #222222; }
        """)
        btn_autorange.clicked.connect(self.auto_range_all)
        toolbar.addWidget(btn_autorange)

        # Pause / Inspect Toggle
        self.btn_pause = QPushButton("PAUSE VIEW")
        self.btn_pause.setCheckable(True)
        self.btn_pause.setStyleSheet("""
            QPushButton {
                background-color: #111111;
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px;
                padding: 5px 12px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-weight: 700;
                font-size: 11px;
            }
            QPushButton:hover { background-color: #1a1a1a; color: #ffb829; border-color: #ffb829; }
            QPushButton:checked {
                background-color: #ffb829;
                color: #000000;
                border-color: #ffb829;
            }
            QPushButton:pressed { background-color: #e5a625; }
        """)
        self.btn_pause.toggled.connect(self._on_pause_toggled)
        toolbar.addWidget(self.btn_pause)

        # Clear Plot Curves
        btn_clear = QPushButton("CLEAR PLOTS +")
        btn_clear.setStyleSheet("""
            QPushButton {
                background-color: #111111;
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px;
                padding: 5px 12px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-weight: 700;
                font-size: 11px;
            }
            QPushButton:hover { background-color: #1a0808; color: #ef4444; border-color: #ef4444; }
            QPushButton:pressed { background-color: #2a0c0c; }
        """)
        btn_clear.clicked.connect(self.clear_all_plots)
        toolbar.addWidget(btn_clear)

        layout.addLayout(toolbar)

        # Scrollable Grid of Live Plots (supports 4-channel quad up to 80+ channel stripcharts)
        self.plot_scroll_area = QScrollArea()
        self.plot_scroll_area.setWidgetResizable(True)
        self.plot_scroll_area.setStyleSheet("QScrollArea { background-color: #020203; border: none; }")
        self.plot_container = QWidget()
        self.plot_container.setStyleSheet("background-color: #020203;")
        self.grid = QGridLayout(self.plot_container)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)

        channels_info = [
            ("CH-001", "Chamber Pressure", "kPa", "#00c0f0", 0, 0),
            ("CH-002", "Feedline Temperature", "°C", "#ffb829", 0, 1),
            ("CH-003", "Turbopump Vibration", "m/s²", "#10b981", 1, 0),
            ("CH-004", "Propellant Flow Rate", "L/min", "#e5bca3", 1, 1),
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
            self.primary_plots.append(plot_w)
            self.grid.addWidget(plot_w, row, col)

        self.plot_scroll_area.setWidget(self.plot_container)
        layout.addWidget(self.plot_scroll_area, 1)

    def _on_layout_changed(self, index: int) -> None:
        """Dynamically arranges plots based on selected layout mode."""
        for cid, widget in self.plot_widgets.items():
            self.grid.removeWidget(widget)
            widget.setVisible(True)

        if index == 0:  # 2x2 Quad Grid
            active_list = list(self.plot_widgets.values())
            for i, pw in enumerate(active_list[:4]):
                pw.setMinimumHeight(0)
                row = i // 2
                col = i % 2
                self.grid.addWidget(pw, row, col)
                pw.setVisible(True)
            for pw in active_list[4:]:
                pw.setVisible(False)

        elif index == 1:  # Stacked Stripcharts (Wide, Scrollable)
            active_list = list(self.plot_widgets.values())
            for r_idx, pw in enumerate(active_list):
                pw.setMinimumHeight(240)
                self.grid.addWidget(pw, r_idx, 0)
                pw.setVisible(True)

        elif index == 2:  # All Channels Grid (2-Column Scrollable)
            active_list = list(self.plot_widgets.values())
            for i, pw in enumerate(active_list):
                pw.setMinimumHeight(250)
                self.grid.addWidget(pw, i // 2, i % 2)
                pw.setVisible(True)

        else:  # Single Channel Focus
            target_cid = self.combo_layout.itemData(index)
            for cid, widget in self.plot_widgets.items():
                widget.setMinimumHeight(0)
                if cid == target_cid:
                    self.grid.addWidget(widget, 0, 0)
                    widget.setVisible(True)
                else:
                    widget.setVisible(False)

        self.auto_range_all()

    def add_sample(self, channel_id: str, t_offset_s: float, value: float, raw_value: float | None = None) -> None:
        """Adds a sample point to the target channel plot buffer, dynamically registering if new."""
        if channel_id not in self.plot_widgets:
            self._register_new_channel(channel_id)

        if channel_id in self.plot_widgets:
            self._received_sample_counts[channel_id] = self._received_sample_counts.get(channel_id, 0) + 1
            self.plot_widgets[channel_id].add_point(t_offset_s, value, raw_value)

    def add_samples_batch(self, batch_points: dict[str, list[tuple[float, float, float | None]]]) -> None:
        """Batch routes telemetry samples per channel to plot buffers (high-throughput coalescing)."""
        for channel_id, points in batch_points.items():
            if not points:
                continue
            if channel_id not in self.plot_widgets:
                self._register_new_channel(channel_id)
            if channel_id in self.plot_widgets:
                self._received_sample_counts[channel_id] = self._received_sample_counts.get(channel_id, 0) + len(points)
                self.plot_widgets[channel_id].add_points(points)

    def _register_new_channel(self, channel_id: str) -> None:
        """Dynamically registers or rebinds a plot widget for an arbitrary custom channel ID."""
        coord_ch = None
        if self.coordinator and hasattr(self.coordinator, "channels") and isinstance(self.coordinator.channels, dict):
            coord_ch = self.coordinator.channels.get(channel_id)
        unit = (coord_ch.engineering_unit if coord_ch and coord_ch.engineering_unit else "unit unknown")
        raw_unit = (coord_ch.raw_unit if coord_ch and coord_ch.raw_unit else "V")
        role = ChannelRouter.classify_channel(channel_id, unit=unit)
        title = (coord_ch.label if coord_ch and coord_ch.label else None) or ChannelRouter.format_display_title(channel_id, role)

        # Check if any default primary plot has received 0 samples
        unclaimed_primary = None
        for p in self.primary_plots:
            if self._received_sample_counts.get(p.channel_id, 0) == 0:
                unclaimed_primary = p
                break

        if unclaimed_primary is not None:
            old_cid = unclaimed_primary.channel_id
            if old_cid in self.plot_widgets:
                del self.plot_widgets[old_cid]
            unclaimed_primary.set_channel_identity(channel_id, title, unit, raw_unit=raw_unit)
            self.plot_widgets[channel_id] = unclaimed_primary
        else:
            # Allocate auxiliary plot (hidden by default unless active in current layout)
            color = ChannelRouter.AUXILIARY_COLORS[len(self.auxiliary_plots) % len(ChannelRouter.AUXILIARY_COLORS)]
            aux_w = LivePlotWidget(
                channel_id=channel_id,
                title=title,
                unit=unit,
                raw_unit=raw_unit,
                curve_color=color,
                parent=self,
            )
            aux_w.setVisible(False)
            self.plot_widgets[channel_id] = aux_w
            self.auxiliary_plots[channel_id] = aux_w

        self._refresh_layout_combobox()

    def _refresh_layout_combobox(self) -> None:
        """Refreshes layout dropdown with currently active channels."""
        curr_idx = self.combo_layout.currentIndex()
        self.combo_layout.blockSignals(True)
        self.combo_layout.clear()
        self.combo_layout.addItem("2x2 Quad Grid")
        self.combo_layout.addItem("Stacked Stripcharts (Wide)")
        self.combo_layout.addItem("All Channels Grid (Scrollable)")
        for cid, pw in self.plot_widgets.items():
            self.combo_layout.addItem(f"Focus: {cid} — {pw.title_text}", cid)
        if 0 <= curr_idx < self.combo_layout.count():
            self.combo_layout.setCurrentIndex(curr_idx)
        else:
            self.combo_layout.setCurrentIndex(0)
        self.combo_layout.blockSignals(False)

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
        """Periodic 30 Hz timer slot to update pyqtgraph curves. Only redraws visible viewport plots."""
        if self._is_paused or (self.parent() is not None and not self.isVisible()):
            return

        # Viewport optimization: only update plots that are currently active in the current layout
        layout_idx = self.combo_layout.currentIndex()
        if layout_idx == 0:  # 2x2 Quad Grid (standard view: 4 primary plots only)
            active_widgets = [p for p in self.primary_plots[:4] if not p.isHidden()]
        elif layout_idx > 2:  # Focused single channel
            target_cid = self.combo_layout.itemData(layout_idx)
            target_w = self.plot_widgets.get(target_cid)
            active_widgets = [target_w] if target_w and not target_w.isHidden() else []
        else:  # Stacked Stripcharts or All Channels Scrollable Grid
            active_widgets = [w for w in self.plot_widgets.values() if not w.isHidden()]

        for widget in active_widgets:
            widget.update_plot()

    def _on_window_changed(self, index: int) -> None:
        durations = [5.0, 10.0, 30.0, 60.0, 0.0]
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

    def reset_for_new_source(self) -> None:
        """Resets curves, sample counters, and auxiliary plot visibility when switching sources."""
        self.clear_all_plots()
        self._received_sample_counts.clear()
        for aux_w in self.auxiliary_plots.values():
            aux_w.setVisible(False)

    def set_coordinator(self, coordinator: Any) -> None:
        """Sets telemetry coordinator reference for interactive toolbar operations."""
        self.coordinator = coordinator

    def _on_launch_hotfire_demo(self) -> None:
        """Slot triggered by '⚡ LAUNCH HOT-FIRE DEMO' toolbar button."""
        if not self.coordinator:
            logger.warning("Telemetry coordinator not set on LiveMonitoringView.")
            return

        try:
            self.clear_all_plots()
            run_id = self.coordinator.launch_hotfire_demo()
            self.auto_range_all()
            logger.info("LiveMonitoringView initiated 1-click hot-fire demo run: %s", run_id)
        except Exception as exc:
            logger.error("Failed to launch hot-fire demonstration: %s", exc, exc_info=True)

    def _on_unit_system_changed(self, index: int) -> None:
        """Applies global unit system standard across all active plot widgets."""
        if index == 0:
            for pw in self.plot_widgets.values():
                pw.set_display_unit(pw.base_unit)
        else:
            sys_keys = ["", "SI_METRIC", "AEROSPACE_IMPERIAL", "BASE_SI"]
            sys_key = sys_keys[index] if index < len(sys_keys) else "SI_METRIC"
            for pw in self.plot_widgets.values():
                target_unit = unit_service.get_system_unit(pw.base_unit, sys_key)
                pw.set_display_unit(target_unit)

    def _open_unit_converter_dialog(self) -> None:
        """Opens interactive Engineering Unit Converter dialog."""
        dlg = EngineeringUnitConverterDialog(parent=self)
        dlg.exec()

    def _open_playback_scrubber_dialog(self) -> None:
        """Opens interactive Mission Playback Scrubber & Event Replay HUD."""
        from astro_test.ui.widgets.mission_playback_hud import MissionPlaybackDialog

        repo = getattr(self.coordinator, "repository", None) if self.coordinator else None
        dlg = MissionPlaybackDialog(repository=repo, parent=self)
        dlg.exec()
