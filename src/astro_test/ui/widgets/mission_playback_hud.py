"""Interactive Mission Playback Scrubber & Post-Test Event Replay HUD.

Governing Specifications:
- Master Specification v2.0, Section 7.2 (Post-Test Analysis & Diagnostic Replay)
- Requirements: REQ-009 (Signal Diagnostics), REQ-UI-001 (High-Performance HUD), REQ-UI-002 (Unit Systems)

Features:
- Time-synchronized 4-channel continuous telemetry scrubber slider
- Real-time Heads-Up Display (HUD) digital telemetry cards with engineering units
- 4 stacked synchronized pyqtgraph time-series plots with sweep crosshairs
- Interactive mission event & anomaly marker timeline (click to scrub)
- Variable playback speeds (0.1x slow-motion to 10.0x fast-forward) with loop support
- High-efficiency vectorized numpy binary search (< 1 us per channel readout)
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Sequence

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSlider,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.ui.mission_playback_hud")


@dataclass
class ReplayEventMarker:
    """Discrete mission milestone, redline trip, or diagnostic anomaly."""

    time_relative_s: float
    severity: str  # NOMINAL, INFO, WARNING, CRITICAL
    channel_id: str
    label: str
    description: str


class MissionPlaybackHUDWidget(QWidget):
    """
    Interactive mission playback console featuring a synchronized timeline scrubber,
    digital HUD telemetry readouts, 4-channel stacked time-series curves,
    and clickable event/anomaly markers.
    """

    time_scrubbed = Signal(float)  # Emits current playback time in relative seconds

    CHANNELS_CONFIG = [
        ("CH-001", "Chamber Pressure", "kPa", "V", "#ffb829"),
        ("CH-002", "Feedline Temp", "°C", "V", "#00c0f0"),
        ("CH-003", "Turbopump Vibe", "m/s²", "V", "#10b981"),
        ("CH-004", "Propellant Flow", "L/min", "V", "#a855f7"),
    ]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._current_run_id = "RUN-SIM-001"
        self._is_playing = False
        self._playback_speed = 1.0
        self._current_time_s = 0.0
        self._duration_s = 21.0
        self._t0_datetime: datetime | None = None

        # Data stores: cid -> (time_array_np, eng_val_array_np, raw_volt_array_np)
        self._channel_arrays: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
        self._event_markers: list[ReplayEventMarker] = []

        # Playback timer (30 Hz = ~33 ms)
        self._playback_timer = QTimer(self)
        self._playback_timer.timeout.connect(self._on_playback_tick)
        self._timer_interval_ms = 33

        self._build_ui()
        self._load_canonical_demo_data()

    def _build_ui(self) -> None:
        self.setStyleSheet("""
            QWidget {
                background-color: #07080a;
                color: #ffffff;
                font-family: 'Segoe UI', -apple-system, sans-serif;
            }
            QLabel {
                color: #ededed;
                font-size: 11px;
            }
            QPushButton {
                background-color: #16181d;
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.20);
                border-radius: 2px;
                font-size: 11px;
                font-weight: 700;
                padding: 5px 12px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: #ffb829;
                color: #000000;
            }
            QPushButton:pressed {
                background-color: #d97706;
                color: #000000;
            }
            QSlider::groove:horizontal {
                height: 8px;
                background: #14161a;
                border: 1px solid rgba(242, 242, 242, 0.20);
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #ffb829;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #ffffff;
                border: 2px solid #ffb829;
                width: 16px;
                margin-top: -5px;
                margin-bottom: -5px;
                border-radius: 8px;
            }
            QSlider::handle:horizontal:hover {
                background: #ffb829;
                border-color: #ffffff;
            }
            QTableWidget {
                background-color: #0c0d10;
                color: #ededed;
                border: 1px solid rgba(242, 242, 242, 0.15);
                gridline-color: rgba(242, 242, 242, 0.08);
                font-size: 10.5px;
                font-family: 'Geist Mono', 'Consolas', monospace;
            }
            QHeaderView::section {
                background-color: #121418;
                color: #898989;
                padding: 4px;
                font-size: 10px;
                font-weight: 700;
                border: none;
                border-bottom: 1px solid rgba(242, 242, 242, 0.15);
                text-transform: uppercase;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(10)

        # 1. Active Anomaly Alert Banner
        self.banner_frame = QFrame()
        self.banner_frame.setStyleSheet("background-color: rgba(16, 185, 129, 0.10); border: 1px solid #10b981; border-radius: 2px; padding: 6px 12px;")
        bf_layout = QHBoxLayout(self.banner_frame)
        bf_layout.setContentsMargins(0, 0, 0, 0)
        bf_layout.setSpacing(10)

        self.lbl_event_banner = QLabel("● T+00:00.000s | NOMINAL MISSION REPLAY READY • READY TO SCRUB")
        self.lbl_event_banner.setStyleSheet("color: #10b981; font-weight: 800; font-size: 11px; font-family: 'Geist Mono', monospace;")
        bf_layout.addWidget(self.lbl_event_banner)
        bf_layout.addStretch(1)

        self.lbl_run_tag = QLabel(f"MISSION RUN: {self._current_run_id}")
        self.lbl_run_tag.setStyleSheet("color: #898989; font-size: 10.5px; font-weight: 700;")
        bf_layout.addWidget(self.lbl_run_tag)

        layout.addWidget(self.banner_frame)

        # 2. Synchronized 4-Channel HUD Digital Readout Cards
        hud_row = QHBoxLayout()
        hud_row.setSpacing(10)

        self.hud_cards: dict[str, dict[str, QLabel]] = {}
        for cid, name, eng_u, raw_u, color in self.CHANNELS_CONFIG:
            card = QFrame()
            card.setStyleSheet(f"""
                QFrame {{
                    background-color: #0f1115;
                    border: 1px solid rgba(242, 242, 242, 0.15);
                    border-left: 3px solid {color};
                    border-radius: 2px;
                    padding: 8px 10px;
                }}
            """)
            c_layout = QVBoxLayout(card)
            c_layout.setContentsMargins(0, 0, 0, 0)
            c_layout.setSpacing(2)

            lbl_title = QLabel(f"{cid} // {name.upper()}")
            lbl_title.setStyleSheet(f"color: {color}; font-size: 10px; font-weight: 700; letter-spacing: 0.5px;")
            c_layout.addWidget(lbl_title)

            lbl_val = QLabel(f"0.00 {eng_u}")
            lbl_val.setStyleSheet(f"color: #ffffff; font-size: 15px; font-weight: 800; font-family: 'Geist Mono', monospace;")
            c_layout.addWidget(lbl_val)

            lbl_sec = QLabel(f"Raw: 0.000 V | dP/dt: 0.0")
            lbl_sec.setStyleSheet("color: #898989; font-size: 9.5px; font-family: 'Geist Mono', monospace;")
            c_layout.addWidget(lbl_sec)

            self.hud_cards[cid] = {"val": lbl_val, "sec": lbl_sec, "unit": eng_u, "raw_unit": raw_u}
            hud_row.addWidget(card)

        layout.addLayout(hud_row)

        # 3. Main Splitter: Multi-Channel Stacked Curves + Event Timeline Table
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: Stacked pyqtgraph Curves
        graph_container = QWidget()
        gc_layout = QVBoxLayout(graph_container)
        gc_layout.setContentsMargins(0, 0, 0, 0)
        gc_layout.setSpacing(2)

        self.plot_layout_widget = pg.GraphicsLayoutWidget()
        self.plot_layout_widget.setBackground("#050608")
        gc_layout.addWidget(self.plot_layout_widget)

        self.plots: dict[str, pg.PlotItem] = {}
        self.curves: dict[str, pg.PlotDataItem] = {}
        self.cursor_lines: dict[str, pg.InfiniteLine] = {}

        # Add 4 stacked plots sharing X axis
        prev_p = None
        for i, (cid, name, eng_u, raw_u, color) in enumerate(self.CHANNELS_CONFIG):
            p = self.plot_layout_widget.addPlot(row=i, col=0)
            p.showGrid(x=True, y=True, alpha=0.18)
            p.setLabel("left", cid, units=eng_u)
            p.getAxis("left").setWidth(60)

            if prev_p is not None:
                p.setXLink(prev_p)
                p.hideAxis("bottom")
            else:
                p.setLabel("bottom", "Mission Elapsed Time", units="s")

            curve = p.plot(pen=pg.mkPen(color, width=1.8))
            cursor_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#ffffff", width=1.5, style=Qt.PenStyle.DashLine))
            p.addItem(cursor_line)

            self.plots[cid] = p
            self.curves[cid] = curve
            self.cursor_lines[cid] = cursor_line
            prev_p = p

        splitter.addWidget(graph_container)

        # Right: Event & Anomaly Markers Table
        events_container = QWidget()
        ec_layout = QVBoxLayout(events_container)
        ec_layout.setContentsMargins(0, 0, 0, 0)
        ec_layout.setSpacing(6)

        lbl_events = QLabel("MISSION EVENT TIMELINE // CLICK TO SCRUB")
        lbl_events.setStyleSheet("color: #ffb829; font-weight: 800; font-size: 10.5px; letter-spacing: 0.5px;")
        ec_layout.addWidget(lbl_events)

        self.tbl_events = QTableWidget(0, 4)
        self.tbl_events.setHorizontalHeaderLabels(["MET (s)", "Severity", "Channel", "Event Description"])
        self.tbl_events.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.tbl_events.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl_events.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_events.cellClicked.connect(self._on_event_row_clicked)
        ec_layout.addWidget(self.tbl_events, 1)

        splitter.addWidget(events_container)
        splitter.setStretchFactor(0, 7)
        splitter.setStretchFactor(1, 3)

        layout.addWidget(splitter, 1)

        # 4. Interactive Scrubber Slider Bar
        scrubber_box = QFrame()
        scrubber_box.setStyleSheet("background-color: #0c0e12; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 2px; padding: 6px 12px;")
        sb_layout = QVBoxLayout(scrubber_box)
        sb_layout.setContentsMargins(4, 4, 4, 4)
        sb_layout.setSpacing(4)

        time_row = QHBoxLayout()
        self.lbl_clock = QLabel("T+ 00:00.000 s / 00:21.000 s")
        self.lbl_clock.setStyleSheet("color: #ffb829; font-weight: 800; font-size: 13px; font-family: 'Geist Mono', 'Consolas', monospace;")
        time_row.addWidget(self.lbl_clock)
        time_row.addStretch(1)

        self.lbl_pct = QLabel("0.0%")
        self.lbl_pct.setStyleSheet("color: #898989; font-weight: 700; font-size: 11px; font-family: 'Geist Mono', monospace;")
        time_row.addWidget(self.lbl_pct)
        sb_layout.addLayout(time_row)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 10000)
        self.slider.setValue(0)
        self.slider.valueChanged.connect(self._on_slider_moved)
        sb_layout.addWidget(self.slider)

        layout.addWidget(scrubber_box)

        # 5. Transport Controls Toolbar
        tb_layout = QHBoxLayout()
        tb_layout.setSpacing(6)

        self.btn_play_pause = QPushButton("▶ PLAY")
        self.btn_play_pause.setStyleSheet("""
            QPushButton {
                background-color: #10b981;
                color: #000000;
                font-weight: 800;
                padding: 6px 16px;
            }
            QPushButton:hover {
                background-color: #34d399;
            }
        """)
        self.btn_play_pause.clicked.connect(self.toggle_play_pause)
        tb_layout.addWidget(self.btn_play_pause)

        btn_stop = QPushButton("⏹ STOP")
        btn_stop.clicked.connect(self.stop)
        tb_layout.addWidget(btn_stop)

        btn_step_back = QPushButton("◀ -0.1s")
        btn_step_back.clicked.connect(lambda: self.seek_relative(-0.1))
        tb_layout.addWidget(btn_step_back)

        btn_step_fwd = QPushButton("▶ +0.1s")
        btn_step_fwd.clicked.connect(lambda: self.seek_relative(+0.1))
        tb_layout.addWidget(btn_step_fwd)

        btn_jump_back = QPushButton("⏪ -1.0s")
        btn_jump_back.clicked.connect(lambda: self.seek_relative(-1.0))
        tb_layout.addWidget(btn_jump_back)

        btn_jump_fwd = QPushButton("⏩ +1.0s")
        btn_jump_fwd.clicked.connect(lambda: self.seek_relative(+1.0))
        tb_layout.addWidget(btn_jump_fwd)

        tb_layout.addSpacing(12)
        tb_layout.addWidget(QLabel("Speed:"))
        self.combo_speed = QComboBox()
        self.combo_speed.addItems([
            "0.1x (Slow-Mo)",
            "0.25x",
            "0.5x",
            "1.0x (Real-Time)",
            "2.0x",
            "5.0x",
            "10.0x",
        ])
        self.combo_speed.setCurrentIndex(3)  # 1.0x default
        self.combo_speed.currentIndexChanged.connect(self._on_speed_changed)
        tb_layout.addWidget(self.combo_speed)

        self.chk_loop = QCheckBox("🔁 Loop")
        self.chk_loop.setChecked(True)
        tb_layout.addWidget(self.chk_loop)

        tb_layout.addStretch(1)

        btn_fit = QPushButton("AUTORANGE")
        btn_fit.clicked.connect(self.auto_range)
        tb_layout.addWidget(btn_fit)

        layout.addLayout(tb_layout)

    # =========================================================================
    # Playback & Scrubbing Core Logic
    # =========================================================================
    def toggle_play_pause(self) -> None:
        """Toggles real-time streaming replay timer."""
        if self._is_playing:
            self.pause()
        else:
            self.play()

    def play(self) -> None:
        """Starts dynamic playback."""
        if self._current_time_s >= self._duration_s:
            self._current_time_s = 0.0
        self._is_playing = True
        self.btn_play_pause.setText("⏸ PAUSE")
        self.btn_play_pause.setStyleSheet("""
            QPushButton {
                background-color: #ffb829;
                color: #000000;
                font-weight: 800;
                padding: 6px 16px;
            }
            QPushButton:hover {
                background-color: #f59e0b;
            }
        """)
        self._playback_timer.start(self._timer_interval_ms)

    def pause(self) -> None:
        """Pauses dynamic playback."""
        self._is_playing = False
        self._playback_timer.stop()
        self.btn_play_pause.setText("▶ PLAY")
        self.btn_play_pause.setStyleSheet("""
            QPushButton {
                background-color: #10b981;
                color: #000000;
                font-weight: 800;
                padding: 6px 16px;
            }
            QPushButton:hover {
                background-color: #34d399;
            }
        """)

    def stop(self) -> None:
        """Stops playback and resets to origin T=0."""
        self.pause()
        self.seek_time(0.0)

    def seek_time(self, time_s: float) -> None:
        """Seeks exactly to a specific timestamp in relative seconds."""
        clamped = max(0.0, min(self._duration_s, time_s))
        self._current_time_s = clamped
        if self._duration_s > 1e-9:
            step = int((clamped / self._duration_s) * 10000.0)
            self.slider.blockSignals(True)
            self.slider.setValue(step)
            self.slider.blockSignals(False)
        self._update_hud_and_cursors(clamped)

    def seek_relative(self, delta_s: float) -> None:
        """Steps forward or backward by delta seconds."""
        self.seek_time(self._current_time_s + delta_s)

    def _on_slider_moved(self, value: int) -> None:
        """Handler for interactive scrubber slider dragging."""
        ratio = value / 10000.0
        t_s = ratio * self._duration_s
        self._current_time_s = t_s
        self._update_hud_and_cursors(t_s)

    def _on_speed_changed(self, idx: int) -> None:
        """Updates playback speed multiplier."""
        speeds = [0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0]
        self._playback_speed = speeds[idx] if idx < len(speeds) else 1.0

    def _on_playback_tick(self) -> None:
        """Timer callback driving simulated real-time playback."""
        dt = (self._timer_interval_ms / 1000.0) * self._playback_speed
        new_time = self._current_time_s + dt

        if new_time >= self._duration_s:
            if self.chk_loop.isChecked():
                new_time = 0.0
            else:
                new_time = self._duration_s
                self.pause()

        self._current_time_s = new_time
        if self._duration_s > 1e-9:
            step = int((new_time / self._duration_s) * 10000.0)
            self.slider.blockSignals(True)
            self.slider.setValue(step)
            self.slider.blockSignals(False)

        self._update_hud_and_cursors(new_time)

    def _update_hud_and_cursors(self, t_s: float) -> None:
        """
        Updates crosshair cursors on all 4 plots and performs high-speed
        vectorized binary search to populate the digital HUD readouts.
        """
        # 1. Update Plot Cursor Lines
        for line in self.cursor_lines.values():
            line.setValue(t_s)

        # 2. Update Clock
        mins = int(t_s // 60)
        secs = t_s % 60
        total_mins = int(self._duration_s // 60)
        total_secs = self._duration_s % 60
        self.lbl_clock.setText(f"T+ {mins:02d}:{secs:06.3f} s / {total_mins:02d}:{total_secs:06.3f} s")
        pct = (t_s / self._duration_s) * 100.0 if self._duration_s > 1e-9 else 0.0
        self.lbl_pct.setText(f"{pct:.1f}%")

        # 3. Vectorized Binary Search for 4 Channels
        for cid, (t_arr, y_arr, v_arr) in self._channel_arrays.items():
            if len(t_arr) == 0:
                continue

            # Fast binary search
            idx = np.searchsorted(t_arr, t_s)
            idx = min(max(0, idx), len(t_arr) - 1)

            val = float(y_arr[idx])
            volt = float(v_arr[idx])

            # Slope d/dt estimate
            rate_str = "0.0"
            if idx > 0:
                dt_step = t_arr[idx] - t_arr[idx - 1]
                if dt_step > 1e-6:
                    rate = (y_arr[idx] - y_arr[idx - 1]) / dt_step
                    rate_str = f"{rate:+.1f}"

            if cid in self.hud_cards:
                c = self.hud_cards[cid]
                c["val"].setText(f"{val:,.2f} {c['unit']}")
                c["sec"].setText(f"Raw: {volt:.3f} {c['raw_unit']} | Rate: {rate_str}/s")

        # 4. Active Event Window Detection (< 0.25s radius)
        active_event = None
        for ev in self._event_markers:
            if abs(t_s - ev.time_relative_s) <= 0.35:
                active_event = ev
                break

        if active_event:
            color = "#ef4444" if active_event.severity == "CRITICAL" else ("#ffb829" if active_event.severity == "WARNING" else "#00c0f0")
            bg = "rgba(239, 68, 68, 0.15)" if active_event.severity == "CRITICAL" else ("rgba(255, 184, 41, 0.15)" if active_event.severity == "WARNING" else "rgba(0, 192, 240, 0.15)")
            self.banner_frame.setStyleSheet(f"background-color: {bg}; border: 1px solid {color}; border-radius: 2px; padding: 6px 12px;")
            self.lbl_event_banner.setText(f"● [T+{active_event.time_relative_s:.3f}s] {active_event.severity}: {active_event.label.upper()} — {active_event.description}")
            self.lbl_event_banner.setStyleSheet(f"color: {color}; font-weight: 800; font-size: 11px; font-family: 'Geist Mono', monospace;")
        else:
            self.banner_frame.setStyleSheet("background-color: rgba(16, 185, 129, 0.10); border: 1px solid #10b981; border-radius: 2px; padding: 6px 12px;")
            self.lbl_event_banner.setText(f"● T+{t_s:.3f}s | NOMINAL MISSION REPLAY IN PROGRESS")
            self.lbl_event_banner.setStyleSheet("color: #10b981; font-weight: 800; font-size: 11px; font-family: 'Geist Mono', monospace;")

        self.time_scrubbed.emit(t_s)

    def _on_event_row_clicked(self, row: int, col: int) -> None:
        """Clicking an event immediately jumps the scrubber cursor to its timestamp."""
        if row < len(self._event_markers):
            ev = self._event_markers[row]
            self.seek_time(ev.time_relative_s)

    def auto_range(self) -> None:
        """Auto-scales all plots to show complete mission time span."""
        for p in self.plots.values():
            p.enableAutoRange(axis=pg.ViewBox.XYAxes)

    # =========================================================================
    # Data Loading & Event Discovery
    # =========================================================================
    def set_run_data(
        self,
        run_id: str,
        records_by_channel: dict[str, Sequence[MeasurementRecord]],
        custom_events: list[ReplayEventMarker] | None = None,
    ) -> None:
        """
        Loads recorded telemetry records into fast contiguous numpy arrays
        and initializes plot curves and event markers.
        """
        self.pause()
        self._current_run_id = run_id
        self.lbl_run_tag.setText(f"MISSION RUN: {run_id}")

        self._channel_arrays.clear()
        max_t = 0.0

        for cid, _, _, _, _ in self.CHANNELS_CONFIG:
            recs = records_by_channel.get(cid, [])
            if not recs:
                self._channel_arrays[cid] = (np.array([]), np.array([]), np.array([]))
                continue

            # Determine t0 from earliest record
            if self._t0_datetime is None and len(recs) > 0:
                self._t0_datetime = recs[0].source_timestamp

            t0 = self._t0_datetime or recs[0].source_timestamp
            t_rel = np.array([(r.source_timestamp - t0).total_seconds() for r in recs], dtype=np.float64)
            y_eng = np.array([r.engineering_value for r in recs], dtype=np.float64)
            v_raw = np.array([r.raw_value for r in recs], dtype=np.float64)

            # Sort by time
            sort_idx = np.argsort(t_rel)
            t_rel = t_rel[sort_idx]
            y_eng = y_eng[sort_idx]
            v_raw = v_raw[sort_idx]

            self._channel_arrays[cid] = (t_rel, y_eng, v_raw)

            if len(t_rel) > 0 and t_rel[-1] > max_t:
                max_t = float(t_rel[-1])

            # Update PyQtGraph Curve
            if cid in self.curves:
                self.curves[cid].setData(t_rel, y_eng)

        self._duration_s = max(1.0, max_t)

        # Setup event markers
        if custom_events is not None:
            self._event_markers = custom_events
        else:
            self._discover_events_from_data()

        self._populate_event_table()
        self.seek_time(0.0)
        self.auto_range()

    def _discover_events_from_data(self) -> None:
        """Automatically scans telemetry arrays for key test milestones and threshold anomalies."""
        events: list[ReplayEventMarker] = []

        # T=0 Ignition
        events.append(ReplayEventMarker(0.0, "INFO", "ALL", "Ignition Command", "Main engine startup sequence initiated."))

        # CH-001 Chamber Pressure Analysis
        if "CH-001" in self._channel_arrays:
            t_arr, y_arr, _ = self._channel_arrays["CH-001"]
            if len(y_arr) > 0:
                # Main Stage Pressure Rise (> 50% max)
                max_p = np.max(y_arr)
                rise_idx = np.where(y_arr >= 0.5 * max_p)[0]
                if len(rise_idx) > 0:
                    events.append(ReplayEventMarker(
                        float(t_arr[rise_idx[0]]),
                        "NOMINAL",
                        "CH-001",
                        "Chamber Pressure Rise",
                        f"Achieved 50% chamber pressure target ({0.5*max_p:.1f} kPa)."
                    ))

                # Max Chamber Peak
                peak_idx = int(np.argmax(y_arr))
                events.append(ReplayEventMarker(
                    float(t_arr[peak_idx]),
                    "WARNING",
                    "CH-001",
                    "Peak Chamber Pressure",
                    f"Maximum combustion chamber pressure reached ({max_p:.1f} kPa)."
                ))

        # CH-003 Structural Vibration Anomaly
        if "CH-003" in self._channel_arrays:
            t_arr, y_arr, _ = self._channel_arrays["CH-003"]
            if len(y_arr) > 0:
                vibe_peak = np.max(y_arr)
                if vibe_peak > 40.0:
                    v_idx = int(np.argmax(y_arr))
                    events.append(ReplayEventMarker(
                        float(t_arr[v_idx]),
                        "CRITICAL",
                        "CH-003",
                        "Acoustic Screech Anomaly",
                        f"High-frequency acoustic excitation peak ({vibe_peak:.1f} m/s²)."
                    ))

        # Cutoff Command at end
        events.append(ReplayEventMarker(self._duration_s, "INFO", "ALL", "Engine Cutoff (MECO)", "Main engine cutoff command issued; post-test purge active."))

        events.sort(key=lambda e: e.time_relative_s)
        self._event_markers = events

    def _populate_event_table(self) -> None:
        """Populates interactive event timeline table."""
        self.tbl_events.setRowCount(len(self._event_markers))
        for row, ev in enumerate(self._event_markers):
            self.tbl_events.setItem(row, 0, QTableWidgetItem(f"{ev.time_relative_s:06.3f}s"))

            it_sev = QTableWidgetItem(ev.severity)
            if ev.severity == "CRITICAL":
                it_sev.setForeground(Qt.GlobalColor.red)
            elif ev.severity == "WARNING":
                it_sev.setForeground(Qt.GlobalColor.yellow)
            elif ev.severity == "NOMINAL":
                it_sev.setForeground(Qt.GlobalColor.green)
            else:
                it_sev.setForeground(Qt.GlobalColor.cyan)
            self.tbl_events.setItem(row, 1, it_sev)

            self.tbl_events.setItem(row, 2, QTableWidgetItem(ev.channel_id))
            self.tbl_events.setItem(row, 3, QTableWidgetItem(f"{ev.label}: {ev.description}"))

    def _load_canonical_demo_data(self) -> None:
        """Generates realistic 21-second 7-phase hot-fire test telemetry for out-of-the-box scrubbing."""
        dt = 0.02  # 50 Hz
        t = np.arange(0.0, 21.0, dt)
        n = len(t)

        # 1. Chamber Pressure (kPa)
        p = np.zeros(n)
        for i, ti in enumerate(t):
            if ti < 0.5:
                p[i] = 101.3
            elif ti < 2.0:
                p[i] = 101.3 + (ti - 0.5) * (7000.0 / 1.5)
            elif ti < 18.0:
                # Steady nominal with small 50 Hz flutter
                p[i] = 7000.0 + 150.0 * np.sin(2.0 * np.pi * 5.0 * ti) + np.random.normal(0, 25.0)
                if 2.2 <= ti <= 3.8:
                    p[i] += 800.0  # Chamber surge
            else:
                # Depressurization
                p[i] = max(101.3, 7000.0 - (ti - 18.0) * (6900.0 / 3.0))

        # 2. Feedline Temperature (°C)
        temp = np.zeros(n)
        for i, ti in enumerate(t):
            if ti < 1.0:
                temp[i] = -180.0
            elif ti < 18.0:
                temp[i] = -180.0 + (ti - 1.0) * 1.2 + np.random.normal(0, 0.3)
            else:
                temp[i] = -160.0 + (ti - 18.0) * 10.0

        # 3. Turbopump Vibration (m/s²)
        vibe = np.zeros(n)
        for i, ti in enumerate(t):
            base_vibe = 8.0 + np.random.normal(0, 1.5)
            if 2.2 <= ti <= 3.8:
                # Acoustic screech resonance!
                base_vibe = 85.0 * np.sin(2.0 * np.pi * 125.0 * ti) + np.random.normal(0, 5.0)
            vibe[i] = abs(base_vibe)

        # 4. Propellant Flow (L/min)
        flow = np.zeros(n)
        for i, ti in enumerate(t):
            if ti < 0.5:
                flow[i] = 0.0
            elif ti < 2.0:
                flow[i] = (ti - 0.5) * (45.0 / 1.5)
            elif ti < 18.0:
                flow[i] = 45.0 + 1.2 * np.sin(ti) + np.random.normal(0, 0.4)
            else:
                flow[i] = max(0.0, 45.0 - (ti - 18.0) * 15.0)

        # Pack into channel arrays
        self._channel_arrays["CH-001"] = (t, p, p / 1000.0)
        self._channel_arrays["CH-002"] = (t, temp, (temp + 200.0) / 50.0)
        self._channel_arrays["CH-003"] = (t, vibe, vibe / 10.0)
        self._channel_arrays["CH-004"] = (t, flow, flow / 50.0)

        for cid, (t_arr, y_arr, _) in self._channel_arrays.items():
            if cid in self.curves:
                self.curves[cid].setData(t_arr, y_arr)

        self._duration_s = 21.0
        self._discover_events_from_data()
        self._populate_event_table()
        self.seek_time(0.0)
        self.auto_range()


class MissionPlaybackDialog(QDialog):
    """Standalone aerospace window for Mission Playback Scrubber and Post-Test Event Replay HUD."""

    def __init__(
        self,
        run_id: str | None = None,
        records_by_channel: dict[str, Sequence[MeasurementRecord]] | None = None,
        repository: Any | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("ASTRO-TEST // Interactive Mission Playback & Event Replay HUD")
        self.resize(1140, 740)
        self.setMinimumSize(900, 600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        self.hud = MissionPlaybackHUDWidget(self)
        layout.addWidget(self.hud)

        if records_by_channel:
            self.hud.set_run_data(run_id or "RUN-REPLAY", records_by_channel)
        elif repository and run_id:
            recs = {}
            for cid in ["CH-001", "CH-002", "CH-003", "CH-004"]:
                ch_recs = repository.get_raw_measurements(run_id, cid)
                if ch_recs:
                    recs[cid] = ch_recs
            if recs:
                self.hud.set_run_data(run_id, recs)

