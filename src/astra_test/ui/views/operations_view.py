"""Operations Overview dashboard view with hierarchical test behavior & KPI results."""

import logging
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from astra_test.contracts.run import RunState
from astra_test.ui.components.channel_card import ChannelCard
from astra_test.ui.components.run_control_widget import RunControlWidget

logger = logging.getLogger("astra_test.ui.operations_view")


class OperationsOverviewView(QWidget):
    """
    Primary test-stand operations dashboard providing run controls,
    real-time 4-channel telemetry readouts, hierarchical test behavior KPIs,
    quality badges, and system health status.
    """

    navigate_to_reports_requested = Signal()
    navigate_to_analysis_requested = Signal()
    navigate_to_sources_requested = Signal()
    navigate_to_alarms_requested = Signal()
    quick_preset_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.channel_cards: dict[str, ChannelCard] = {}
        self._peak_pressure = 0.0
        self._max_temp = -999.0
        self._peak_vibe = 0.0
        self._total_flow_sum = 0.0
        self._sample_count = 0
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        # 1. Top Run Control & Mission Clock Card
        self.run_control = RunControlWidget(self)
        layout.addWidget(self.run_control)

        # 1B. Quick Test Launcher & Telemetry Ingestion Bar (Immediate Operator Access)
        quick_strip = QFrame()
        quick_strip.setStyleSheet("""
            QFrame {
                background-color: #10151f;
                border: 1px solid #1c2433;
                border-radius: 8px;
                padding: 6px 12px;
            }
        """)
        qs_layout = QHBoxLayout(quick_strip)
        qs_layout.setContentsMargins(8, 4, 8, 4)
        qs_layout.setSpacing(10)

        lbl_qs = QLabel("⚡ QUICK DATA PRESETS:")
        lbl_qs.setStyleSheet("color: #38bdf8; font-size: 11px; font-weight: 800; letter-spacing: 0.5px;")
        qs_layout.addWidget(lbl_qs)

        btn_load_7phase = QPushButton("🔥 7-Phase Multi-Regime (21s)")
        btn_load_7phase.setStyleSheet("background-color: #7c3aed; color: #ffffff; font-weight: 700; font-size: 11px; padding: 5px 12px; border-radius: 4px; border: none;")
        btn_load_7phase.clicked.connect(lambda: self.quick_preset_requested.emit("7PHASE"))
        qs_layout.addWidget(btn_load_7phase)

        btn_load_nominal = QPushButton("🚀 Nominal 100% (5s)")
        btn_load_nominal.setStyleSheet("background-color: #047857; color: #ffffff; font-weight: 700; font-size: 11px; padding: 5px 10px; border-radius: 4px; border: none;")
        btn_load_nominal.clicked.connect(lambda: self.quick_preset_requested.emit("NOMINAL"))
        qs_layout.addWidget(btn_load_nominal)

        btn_load_alarm = QPushButton("⚠️ Alarm Stress (10s)")
        btn_load_alarm.setStyleSheet("background-color: #b45309; color: #ffffff; font-weight: 700; font-size: 11px; padding: 5px 10px; border-radius: 4px; border: none;")
        btn_load_alarm.clicked.connect(lambda: self.quick_preset_requested.emit("ALARM"))
        qs_layout.addWidget(btn_load_alarm)

        btn_load_sim = QPushButton("🔄 Simulator (Continuous)")
        btn_load_sim.setStyleSheet("background-color: #18202e; border: 1px solid #2b374c; color: #94a3b8; font-weight: 600; font-size: 11px; padding: 5px 10px; border-radius: 4px;")
        btn_load_sim.clicked.connect(lambda: self.quick_preset_requested.emit("SIM"))
        qs_layout.addWidget(btn_load_sim)

        qs_layout.addStretch(1)

        self.lbl_active_preset = QLabel("● Active: Simulator (Continuous)")
        self.lbl_active_preset.setStyleSheet("color: #10b981; font-weight: 700; font-size: 11px; padding-left: 6px;")
        qs_layout.addWidget(self.lbl_active_preset)

        layout.addWidget(quick_strip)

        # 2. Executive KPI Summary Bar (Hierarchical High-Level View)
        kpi_bar = QFrame()
        kpi_bar.setStyleSheet("""
            QFrame {
                background-color: #0f172a;
                border: 1px solid #1e293b;
                border-radius: 8px;
                padding: 6px 12px;
            }
        """)
        kpi_layout = QHBoxLayout(kpi_bar)
        kpi_layout.setContentsMargins(8, 4, 8, 4)
        kpi_layout.setSpacing(16)

        # KPI 1: Peak Chamber Pressure
        self.kpi_pmax = self._create_kpi_tile("PEAK CHAMBER PRESSURE", "0.0 kPa", "#38bdf8")
        kpi_layout.addWidget(self.kpi_pmax)

        # KPI 2: Max Feedline Temp
        self.kpi_tmax = self._create_kpi_tile("MAX FEEDLINE TEMP", "0.0 °C", "#f59e0b")
        kpi_layout.addWidget(self.kpi_tmax)

        # KPI 3: Peak Vibration
        self.kpi_vibe = self._create_kpi_tile("PEAK TURBOPUMP VIBE", "0.0 m/s²", "#10b981")
        kpi_layout.addWidget(self.kpi_vibe)

        # KPI 4: Mass Flow Rate
        self.kpi_flow = self._create_kpi_tile("PROPELLANT MASS FLOW", "0.0 L/min", "#c084fc")
        kpi_layout.addWidget(self.kpi_flow)

        # KPI 5: Health & Quality Rate
        self.kpi_health = self._create_kpi_tile("TELEMETRY INTEGRITY", "100.0% NOMINAL", "#10b981")
        kpi_layout.addWidget(self.kpi_health)

        layout.addWidget(kpi_bar)

        # 3. Section Header: Telemetry Channels
        chan_header_row = QHBoxLayout()
        chan_header = QLabel("REAL-TIME TRANSDUCER CHANNELS (CALIBRATED & FILTERED)")
        chan_header.setStyleSheet("color: #94a3b8; font-weight: 700; font-size: 11px; letter-spacing: 0.8px;")
        chan_header_row.addWidget(chan_header)
        chan_header_row.addStretch(1)

        btn_reset_peaks = QPushButton("Reset Peaks")
        btn_reset_peaks.setStyleSheet("""
            QPushButton {
                background-color: #1e293b;
                border: 1px solid #334155;
                color: #94a3b8;
                font-size: 10px;
                padding: 3px 8px;
                border-radius: 4px;
            }
            QPushButton:hover { color: #f8fafc; border-color: #38bdf8; }
            QPushButton:pressed { background-color: #0284c7; padding-top: 5px; }
        """)
        btn_reset_peaks.clicked.connect(self.reset_peaks)
        chan_header_row.addWidget(btn_reset_peaks)
        layout.addLayout(chan_header_row)

        # 4. 2x2 Grid of Channel Cards
        card_grid = QGridLayout()
        card_grid.setSpacing(12)

        channels_info = [
            ("CH-001", "Chamber Pressure", "kPa", "V", 0, 0),
            ("CH-002", "Feedline Temperature", "°C", "V", 0, 1),
            ("CH-003", "Turbopump Vibration", "m/s²", "V", 1, 0),
            ("CH-004", "Propellant Flow Rate", "L/min", "V", 1, 1),
        ]

        for cid, label, eng_unit, raw_unit, r, c in channels_info:
            card = ChannelCard(
                channel_id=cid,
                label=label,
                engineering_unit=eng_unit,
                raw_unit=raw_unit,
                parent=self,
            )
            self.channel_cards[cid] = card
            card_grid.addWidget(card, r, c)

        layout.addLayout(card_grid, 1)

        # 5. Test Run Results & Behavior Summary Card (Hierarchical Test Summary)
        self.results_summary_card = QFrame()
        self.results_summary_card.setStyleSheet("""
            QFrame {
                background-color: #111827;
                border: 1px solid #1f2937;
                border-radius: 8px;
                padding: 8px 14px;
            }
        """)
        results_layout = QHBoxLayout(self.results_summary_card)
        results_layout.setContentsMargins(8, 6, 8, 6)
        results_layout.setSpacing(16)

        results_info_layout = QVBoxLayout()
        results_info_layout.setSpacing(2)
        lbl_res_title = QLabel("TEST RUN BEHAVIOR & KEY PERFORMANCE INDICATORS")
        lbl_res_title.setStyleSheet("color: #38bdf8; font-size: 12px; font-weight: 700; letter-spacing: 0.5px;")
        self.lbl_res_details = QLabel("Ready for test acquisition. Ingestion pipeline standing by with active validation gates.")
        self.lbl_res_details.setStyleSheet("color: #94a3b8; font-size: 11px;")
        results_info_layout.addWidget(lbl_res_title)
        results_info_layout.addWidget(self.lbl_res_details)
        results_layout.addLayout(results_info_layout, 1)

        btn_go_reports = QPushButton("📄 Build PDF Report")
        btn_go_reports.setStyleSheet("""
            QPushButton {
                background-color: #2563eb;
                color: #ffffff;
                font-weight: 700;
                font-size: 11px;
                padding: 6px 14px;
                border-radius: 4px;
                border: none;
            }
            QPushButton:hover { background-color: #3b82f6; }
            QPushButton:pressed { background-color: #1d4ed8; padding-top: 8px; }
        """)
        btn_go_reports.clicked.connect(self.navigate_to_reports_requested.emit)
        results_layout.addWidget(btn_go_reports)

        btn_go_alarms = QPushButton("🚨 Alarm Diagnostics")
        btn_go_alarms.setStyleSheet("""
            QPushButton {
                background-color: #b45309;
                color: #ffffff;
                font-weight: 700;
                font-size: 11px;
                padding: 6px 14px;
                border-radius: 4px;
                border: none;
            }
            QPushButton:hover { background-color: #d97706; }
            QPushButton:pressed { background-color: #92400e; padding-top: 8px; }
        """)
        btn_go_alarms.clicked.connect(self.navigate_to_alarms_requested.emit)
        results_layout.addWidget(btn_go_alarms)

        btn_go_analysis = QPushButton("📈 In-Depth Analysis")
        btn_go_analysis.setStyleSheet("""
            QPushButton {
                background-color: #18202e;
                border: 1px solid #2b374c;
                color: #38bdf8;
                font-weight: 700;
                font-size: 11px;
                padding: 6px 14px;
                border-radius: 4px;
            }
            QPushButton:hover { background-color: #222c40; border-color: #38bdf8; }
            QPushButton:pressed { background-color: #0b0e14; padding-top: 8px; }
        """)
        btn_go_analysis.clicked.connect(self.navigate_to_analysis_requested.emit)
        results_layout.addWidget(btn_go_analysis)

        layout.addWidget(self.results_summary_card)

        # 6. System Status & Health Footer Bar
        health_card = QFrame()
        health_card.setStyleSheet("background-color: #0b0f19; border: 1px solid #1f2937; border-radius: 6px; padding: 4px 12px;")
        health_layout = QHBoxLayout(health_card)
        health_layout.setContentsMargins(8, 4, 8, 4)

        self.lbl_source_health = QLabel("SOURCE: CONNECTED (50 Hz)")
        self.lbl_source_health.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 600;")
        health_layout.addWidget(self.lbl_source_health)

        health_layout.addStretch(1)

        self.lbl_storage_health = QLabel("STORAGE: SQLITE WAL (ACTIVE)")
        self.lbl_storage_health.setStyleSheet("color: #38bdf8; font-size: 11px; font-weight: 600;")
        health_layout.addWidget(self.lbl_storage_health)

        health_layout.addStretch(1)

        self.lbl_tsn_health = QLabel("CLOCK SYNC: IEEE 802.1AS (LOCKED)")
        self.lbl_tsn_health.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 600;")
        health_layout.addWidget(self.lbl_tsn_health)

        health_layout.addStretch(1)

        self.lbl_alarms_health = QLabel("ADVISORY EVENTS: 0 ACTIVE")
        self.lbl_alarms_health.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        health_layout.addWidget(self.lbl_alarms_health)

        layout.addWidget(health_card)

    def _create_kpi_tile(self, label: str, default_val: str, color: str) -> QFrame:
        tile = QFrame()
        tile.setStyleSheet("background-color: transparent; border: none;")
        t_layout = QVBoxLayout(tile)
        t_layout.setContentsMargins(0, 0, 0, 0)
        t_layout.setSpacing(1)

        lbl = QLabel(label)
        lbl.setStyleSheet("color: #64748b; font-size: 9px; font-weight: 700; letter-spacing: 0.5px;")
        val = QLabel(default_val)
        val.setObjectName("kpiVal")
        val.setStyleSheet(f"color: {color}; font-size: 14px; font-weight: 800; font-family: 'Consolas', monospace;")

        t_layout.addWidget(lbl)
        t_layout.addWidget(val)
        tile._lbl_val = val
        return tile

    def reset_peaks(self) -> None:
        """Resets tracked peak KPI metrics."""
        self._peak_pressure = 0.0
        self._max_temp = -999.0
        self._peak_vibe = 0.0
        self._total_flow_sum = 0.0
        self._sample_count = 0
        self.kpi_pmax._lbl_val.setText("0.0 kPa")
        self.kpi_tmax._lbl_val.setText("0.0 °C")
        self.kpi_vibe._lbl_val.setText("0.0 m/s²")
        self.kpi_flow._lbl_val.setText("0.0 L/min")
        self.kpi_health._lbl_val.setText("100.0% NOMINAL")
        for card in self.channel_cards.values():
            card.reset_display()

    def update_channel_data(self, summary_data: dict) -> None:
        """Slot updating all channel cards and executive KPI tiles with latest telemetry."""
        for cid, data in summary_data.items():
            if cid in self.channel_cards:
                eng_val = data["engineering_value"]
                self.channel_cards[cid].update_telemetry(
                    engineering_value=eng_val,
                    raw_value=data["raw_value"],
                    quality_status=data["quality_status"],
                    rate_hz=data.get("rate_hz", 0.0),
                )

                # Update live executive KPIs
                if cid == "CH-001" and eng_val > self._peak_pressure:
                    self._peak_pressure = eng_val
                    self.kpi_pmax._lbl_val.setText(f"{self._peak_pressure:,.1f} kPa")
                elif cid == "CH-002" and eng_val > self._max_temp:
                    self._max_temp = eng_val
                    self.kpi_tmax._lbl_val.setText(f"{self._max_temp:,.1f} °C")
                elif cid == "CH-003" and abs(eng_val) > self._peak_vibe:
                    self._peak_vibe = abs(eng_val)
                    self.kpi_vibe._lbl_val.setText(f"{self._peak_vibe:,.1f} m/s²")
                elif cid == "CH-004":
                    self.kpi_flow._lbl_val.setText(f"{eng_val:,.1f} L/min")

    def mark_channels_stale(self, stale_channel_ids: list[str]) -> None:
        """Marks specified channels with visual stale/offline indicator."""
        for cid in stale_channel_ids:
            if cid in self.channel_cards:
                self.channel_cards[cid].mark_stale()

    def update_run_state(self, state_str: str) -> None:
        """Updates run state badge and test behavior details."""
        self.run_control.update_state(RunState(state_str))
        if state_str == "RUNNING":
            self.lbl_res_details.setText("Test run in progress. Streaming real-time telemetry to SQLite WAL storage.")
            self.lbl_source_health.setText("SOURCE: STREAMING (50 Hz)")
        elif state_str == "COMPLETED":
            self.lbl_res_details.setText(
                f"Test run completed. P_peak={self._peak_pressure:,.1f} kPa, T_max={self._max_temp:,.1f} °C, "
                f"Vibe_peak={self._peak_vibe:,.1f} m/s². Ready for formal reporting."
            )
            self.lbl_source_health.setText("SOURCE: CONNECTED (IDLE)")

    def update_counters(self, total_samples: int, total_defects: int) -> None:
        """Updates run control counters and telemetry health KPI."""
        self.run_control.update_counters(total_samples, total_defects)
        if total_samples > 0:
            pct = 100.0 * (1.0 - (total_defects / total_samples))
            color = "#10b981" if pct >= 99.0 else ("#f59e0b" if pct >= 90.0 else "#ef4444")
            self.kpi_health._lbl_val.setStyleSheet(f"color: {color}; font-size: 14px; font-weight: 800; font-family: 'Consolas', monospace;")
            self.kpi_health._lbl_val.setText(f"{pct:.1f}% ({total_samples:,} pts)")
