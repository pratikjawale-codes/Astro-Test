"""Operations Overview dashboard view with hierarchical test behavior & KPI results."""

import logging
from typing import Any
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from astro_test.contracts.run import RunState
from astro_test.analytics.channel_router import ChannelRole, ChannelRouter
from astro_test.ui.components.channel_card import ChannelCard
from astro_test.ui.components.run_control_widget import RunControlWidget
from astro_test.ui.dialogs.sensor_recalibration_dialog import SensorRecalibrationDialog
from astro_test.ui.dialogs.unit_converter_dialog import EngineeringUnitConverterDialog

logger = logging.getLogger("astro_test.ui.operations_view")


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
        self.repository = None
        self.channel_cards: dict[str, ChannelCard] = {}
        self.primary_cards: list[ChannelCard] = []
        self.auxiliary_cards: dict[str, ChannelCard] = {}
        self._active_channels_sig: tuple[str, ...] = ()
        self._channel_roles: dict[str, ChannelRole] = {}
        self._peak_pressure = 0.0
        self._max_temp = -999.0
        self._peak_vibe = 0.0
        self._total_flow_sum = 0.0
        self._sample_count = 0
        self._build_ui()

    def _build_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setStyleSheet("""
            QScrollArea {
                background-color: transparent;
                border: none;
            }
            QScrollBar:vertical {
                background: #0e0e0e;
                width: 8px;
                margin: 0px;
            }
            QScrollBar::handle:vertical {
                background: #333333;
                min-height: 24px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical:hover {
                background: #ffb829;
            }
        """)

        container = QWidget()
        container.setObjectName("operationsScrollContainer")
        container.setStyleSheet("#operationsScrollContainer { background-color: transparent; }")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        # 1. Top Run Control & Mission Clock Card
        self.run_control = RunControlWidget(self)
        layout.addWidget(self.run_control)

        # 1B. Quick Test Launcher & Telemetry Ingestion Bar (Immediate Operator Access)
        quick_strip = QFrame()
        quick_strip.setObjectName("quickStrip")
        quick_strip.setStyleSheet("""
            #quickStrip {
                background-color: #111111;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px;
                padding: 6px 12px;
            }
        """)
        qs_layout = QHBoxLayout(quick_strip)
        qs_layout.setContentsMargins(8, 4, 8, 4)
        qs_layout.setSpacing(10)

        lbl_qs = QLabel("⚡ QUICK DATA PRESETS:")
        lbl_qs.setStyleSheet("color: #ffb829; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 10.5px; font-weight: 700; letter-spacing: 0.8px;")
        qs_layout.addWidget(lbl_qs)

        btn_load_7phase = QPushButton("🔥 7-PHASE MULTI-REGIME +")
        btn_load_7phase.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.35);
                border-radius: 1px;
                font-weight: 600;
                font-size: 11px;
                padding: 5px 12px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.12);
                border-color: #ffb829;
                color: #ffb829;
            }
            QPushButton:pressed {
                border-color: #ffb829;
                color: #ffb829;
                padding-top: 7px;
            }
        """)
        btn_load_7phase.clicked.connect(lambda: self.quick_preset_requested.emit("7PHASE"))
        qs_layout.addWidget(btn_load_7phase)

        btn_load_nominal = QPushButton("🚀 NOMINAL 100% +")
        btn_load_nominal.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.35);
                border-radius: 1px;
                font-weight: 600;
                font-size: 11px;
                padding: 5px 10px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.12);
                border-color: #10b981;
                color: #10b981;
            }
            QPushButton:pressed {
                border-color: #10b981;
                color: #10b981;
                padding-top: 7px;
            }
        """)
        btn_load_nominal.clicked.connect(lambda: self.quick_preset_requested.emit("NOMINAL"))
        qs_layout.addWidget(btn_load_nominal)

        btn_load_alarm = QPushButton("⚠️ ALARM STRESS +")
        btn_load_alarm.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.35);
                border-radius: 1px;
                font-weight: 600;
                font-size: 11px;
                padding: 5px 10px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.12);
                border-color: #f59e0b;
                color: #f59e0b;
            }
            QPushButton:pressed {
                border-color: #f59e0b;
                color: #f59e0b;
                padding-top: 7px;
            }
        """)
        btn_load_alarm.clicked.connect(lambda: self.quick_preset_requested.emit("ALARM"))
        qs_layout.addWidget(btn_load_alarm)

        btn_load_sim = QPushButton("🔄 SIMULATOR +")
        btn_load_sim.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #898989;
                border: 1px solid rgba(242, 242, 242, 0.25);
                border-radius: 1px;
                font-weight: 600;
                font-size: 11px;
                padding: 5px 10px;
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
                padding-top: 7px;
            }
        """)
        btn_load_sim.clicked.connect(lambda: self.quick_preset_requested.emit("SIM"))
        qs_layout.addWidget(btn_load_sim)

        btn_browse_csv = QPushButton("📁 IMPORT CSV... +")
        btn_browse_csv.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 184, 41, 0.12);
                color: #ffb829;
                border: 1px solid #ffb829;
                border-radius: 1px;
                font-weight: 700;
                font-size: 11px;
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
                padding-top: 7px;
            }
        """)
        btn_browse_csv.clicked.connect(lambda: self.quick_preset_requested.emit("BROWSE_CSV"))
        qs_layout.addWidget(btn_browse_csv)

        btn_unit_converter = QPushButton("🔄 UNIT CONVERTER +")
        btn_unit_converter.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 184, 41, 0.08);
                color: #ffb829;
                border: 1px solid rgba(255, 184, 41, 0.40);
                border-radius: 1px;
                font-weight: 700;
                font-size: 11px;
                padding: 5px 10px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: #ffb829;
                color: #000000;
            }
        """)
        btn_unit_converter.clicked.connect(self._open_unit_converter_dialog)
        qs_layout.addWidget(btn_unit_converter)

        btn_recalibrate = QPushButton("⚖️ ZERO-TARE / CALIBRATE +")
        btn_recalibrate.setToolTip("Pre-ignition zero-tare and in-situ sensor recalibration (informed by ISO/IEC 17025 and GUM practices)")
        btn_recalibrate.setStyleSheet("""
            QPushButton {
                background-color: rgba(16, 185, 129, 0.10);
                color: #10b981;
                border: 1px solid rgba(16, 185, 129, 0.45);
                border-radius: 1px;
                font-weight: 700;
                font-size: 11px;
                padding: 5px 10px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: #10b981;
                color: #000000;
            }
        """)
        btn_recalibrate.clicked.connect(self._open_sensor_recalibration_dialog)
        qs_layout.addWidget(btn_recalibrate)

        btn_playback = QPushButton("🎬 REPLAY HUD +")
        btn_playback.setToolTip("Open interactive Mission Playback Scrubber and Post-Test Event Replay HUD")
        btn_playback.setStyleSheet("""
            QPushButton {
                background-color: rgba(168, 85, 247, 0.10);
                color: #c084fc;
                border: 1px solid rgba(168, 85, 247, 0.45);
                border-radius: 1px;
                font-weight: 700;
                font-size: 11px;
                padding: 5px 10px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: #a855f7;
                color: #ffffff;
            }
        """)
        btn_playback.clicked.connect(self._open_playback_hud_dialog)
        qs_layout.addWidget(btn_playback)

        qs_layout.addStretch(1)

        self.lbl_active_preset = QLabel("● Active: Simulator (Continuous)")
        self.lbl_active_preset.setStyleSheet("color: #10b981; font-family: 'Geist Mono', 'Consolas', monospace; font-weight: 700; font-size: 11px; padding-left: 6px;")
        qs_layout.addWidget(self.lbl_active_preset)

        layout.addWidget(quick_strip)

        # 2. Executive KPI Summary Bar (Hierarchical High-Level View)
        kpi_bar = QFrame()
        kpi_bar.setStyleSheet("""
            QFrame {
                background-color: #111111;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px;
                padding: 6px 12px;
            }
        """)
        kpi_layout = QHBoxLayout(kpi_bar)
        kpi_layout.setContentsMargins(8, 4, 8, 4)
        kpi_layout.setSpacing(16)

        # KPI 1: Peak Chamber Pressure
        self.kpi_pmax = self._create_kpi_tile("PEAK CHAMBER PRESSURE", "0.0 kPa", "#ffffff")
        kpi_layout.addWidget(self.kpi_pmax)

        # KPI 2: Max Feedline Temp
        self.kpi_tmax = self._create_kpi_tile("MAX FEEDLINE TEMP", "0.0 °C", "#e5bca3")
        kpi_layout.addWidget(self.kpi_tmax)

        # KPI 3: Peak Vibration
        self.kpi_vibe = self._create_kpi_tile("PEAK TURBOPUMP VIBE", "0.0 m/s²", "#ffb829")
        kpi_layout.addWidget(self.kpi_vibe)

        # KPI 4: Mass Flow Rate
        self.kpi_flow = self._create_kpi_tile("PROPELLANT MASS FLOW", "0.0 L/min", "#00c0f0")
        kpi_layout.addWidget(self.kpi_flow)

        # KPI 5: Health & Quality Rate
        self.kpi_health = self._create_kpi_tile("TELEMETRY INTEGRITY", "100.0% NOMINAL", "#10b981")
        kpi_layout.addWidget(self.kpi_health)

        layout.addWidget(kpi_bar)

        # 3. Section Header: Telemetry Channels
        chan_header_row = QHBoxLayout()
        chan_header = QLabel("[ + ] REAL-TIME TRANSDUCER CHANNELS // SPECIFICATIONS [ + ]")
        chan_header.setStyleSheet("color: #898989; font-family: 'Geist Mono', 'Consolas', monospace; font-weight: 700; font-size: 10.5px; letter-spacing: 1px; text-transform: uppercase;")
        chan_header_row.addWidget(chan_header)
        chan_header_row.addStretch(1)

        btn_reset_peaks = QPushButton("RESET PEAKS +")
        btn_reset_peaks.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                border: 1px solid rgba(242, 242, 242, 0.35);
                color: #898989;
                font-size: 10px;
                padding: 3px 8px;
                border-radius: 1px;
                text-transform: uppercase;
            }
            QPushButton:hover { color: #ffffff; border-color: #ffffff; }
            QPushButton:pressed { border-color: #ffb829; color: #ffb829; padding-top: 5px; }
        """)
        btn_reset_peaks.clicked.connect(self.reset_peaks)
        chan_header_row.addWidget(btn_reset_peaks)
        layout.addLayout(chan_header_row)

        # 4. 2x2 Grid of Primary Channel Cards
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
            self.primary_cards.append(card)
            card_grid.addWidget(card, r, c)

        layout.addLayout(card_grid, 1)

        # 4B. Auxiliary Channels Container (For N > 4 Channels)
        self.aux_container = QFrame()
        self.aux_container.setObjectName("auxContainer")
        self.aux_container.setStyleSheet("""
            #auxContainer {
                background-color: #0c0d0f;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                padding: 10px;
            }
        """)
        self.aux_container.setVisible(False)
        aux_box = QVBoxLayout(self.aux_container)
        aux_box.setContentsMargins(4, 4, 4, 4)
        aux_box.setSpacing(8)

        lbl_aux_title = QLabel("[ + ] AUXILIARY TEST CHANNELS // READOUTS [ + ]")
        lbl_aux_title.setStyleSheet("color: #898989; font-family: 'Geist Mono', 'Consolas', monospace; font-weight: 700; font-size: 10px; letter-spacing: 0.8px;")
        aux_box.addWidget(lbl_aux_title)

        self.aux_grid = QGridLayout()
        self.aux_grid.setSpacing(10)
        aux_box.addLayout(self.aux_grid)
        layout.addWidget(self.aux_container)

        # 5. Test Run Results & Behavior Summary Card (Hierarchical Test Summary)
        self.results_summary_card = QFrame()
        self.results_summary_card.setObjectName("resultsSummaryCard")
        self.results_summary_card.setStyleSheet("""
            #resultsSummaryCard {
                background-color: #111111;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px;
                padding: 8px 14px;
            }
        """)
        results_layout = QHBoxLayout(self.results_summary_card)
        results_layout.setContentsMargins(8, 6, 8, 6)
        results_layout.setSpacing(16)

        results_info_layout = QVBoxLayout()
        results_info_layout.setSpacing(2)
        lbl_res_title = QLabel("TEST RUN BEHAVIOR & KEY PERFORMANCE INDICATORS")
        lbl_res_title.setStyleSheet("color: #ffffff; font-size: 11.5px; font-weight: 700; letter-spacing: 0.8px; text-transform: uppercase;")
        self.lbl_res_details = QLabel("Ready for test acquisition. Ingestion pipeline standing by with active validation gates.")
        self.lbl_res_details.setStyleSheet("color: #898989; font-size: 11px;")
        results_info_layout.addWidget(lbl_res_title)
        results_info_layout.addWidget(self.lbl_res_details)
        results_layout.addLayout(results_info_layout, 1)

        btn_go_reports = QPushButton("📄 BUILD PDF REPORT +")
        btn_go_reports.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 184, 41, 0.08);
                color: #ffb829;
                border: 1px solid #ffb829;
                font-weight: 700;
                font-size: 10.5px;
                padding: 6px 14px;
                border-radius: 1px;
                text-transform: uppercase;
                letter-spacing: 0.5px;
            }
            QPushButton:hover {
                background-color: #ffb829;
                color: #000000;
            }
            QPushButton:pressed {
                background-color: #d97706;
                color: #000000;
                padding-top: 8px;
            }
        """)
        btn_go_reports.clicked.connect(self.navigate_to_reports_requested.emit)
        results_layout.addWidget(btn_go_reports)

        btn_go_alarms = QPushButton("🚨 ALARM DIAGNOSTICS +")
        btn_go_alarms.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #ededed;
                border: 1px solid rgba(242, 242, 242, 0.35);
                font-weight: 600;
                font-size: 10.5px;
                padding: 6px 14px;
                border-radius: 1px;
                text-transform: uppercase;
                letter-spacing: 0.5px;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.12);
                border-color: #ffffff;
                color: #ffffff;
            }
            QPushButton:pressed {
                border-color: #ffb829;
                color: #ffb829;
                padding-top: 8px;
            }
        """)
        btn_go_alarms.clicked.connect(self.navigate_to_alarms_requested.emit)
        results_layout.addWidget(btn_go_alarms)

        btn_go_analysis = QPushButton("📈 IN-DEPTH ANALYSIS +")
        btn_go_analysis.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #ededed;
                border: 1px solid rgba(242, 242, 242, 0.35);
                font-weight: 600;
                font-size: 10.5px;
                padding: 6px 14px;
                border-radius: 1px;
                text-transform: uppercase;
                letter-spacing: 0.5px;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.12);
                border-color: #ffffff;
                color: #ffffff;
            }
            QPushButton:pressed {
                border-color: #ffb829;
                color: #ffb829;
                padding-top: 8px;
            }
        """)
        btn_go_analysis.clicked.connect(self.navigate_to_analysis_requested.emit)
        results_layout.addWidget(btn_go_analysis)

        layout.addWidget(self.results_summary_card)

        # 6. System Status & Health Footer Bar
        health_card = QFrame()
        health_card.setStyleSheet("background-color: #060709; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; padding: 4px 12px;")
        health_layout = QHBoxLayout(health_card)
        health_layout.setContentsMargins(8, 4, 8, 4)

        self.lbl_source_health = QLabel("SOURCE: CONNECTED (50 Hz)")
        self.lbl_source_health.setStyleSheet("color: #10b981; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 10px; font-weight: 600; letter-spacing: 0.5px;")
        health_layout.addWidget(self.lbl_source_health)

        health_layout.addStretch(1)

        self.lbl_storage_health = QLabel("STORAGE: SQLITE WAL (ACTIVE)")
        self.lbl_storage_health.setStyleSheet("color: #ffb829; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 10px; font-weight: 600; letter-spacing: 0.5px;")
        health_layout.addWidget(self.lbl_storage_health)

        health_layout.addStretch(1)

        self.lbl_tsn_health = QLabel("CLOCK SYNC: HOST LOCAL (FREE-RUNNING)")
        self.lbl_tsn_health.setStyleSheet("color: #f59e0b; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 10px; font-weight: 600; letter-spacing: 0.5px;")
        self.lbl_tsn_health.setToolTip("Host wall clock is unsynchronized. Configure NTP, PTPv2, GPS, or IRIG-B in Sources & Acquisition.")
        health_layout.addWidget(self.lbl_tsn_health)

        health_layout.addStretch(1)

        self.lbl_alarms_health = QLabel("ADVISORY EVENTS: 0 ACTIVE")
        self.lbl_alarms_health.setStyleSheet("color: #898989; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 10px; font-weight: 600; letter-spacing: 0.5px;")
        health_layout.addWidget(self.lbl_alarms_health)

        layout.addWidget(health_card)
        self.scroll_area.setWidget(container)
        main_layout.addWidget(self.scroll_area)

    def _create_kpi_tile(self, label: str, default_val: str, color: str) -> QFrame:
        tile = QFrame()
        tile.setStyleSheet("background-color: transparent; border: none;")
        t_layout = QVBoxLayout(tile)
        t_layout.setContentsMargins(0, 0, 0, 0)
        t_layout.setSpacing(1)

        lbl = QLabel(label)
        lbl.setStyleSheet("color: #898989; font-size: 8.5px; font-weight: 600; letter-spacing: 0.8px; font-family: 'Geist Mono', 'Consolas', monospace; text-transform: uppercase;")
        val = QLabel(default_val)
        val.setObjectName("kpiVal")
        val.setStyleSheet(f"color: {color}; font-size: 14px; font-weight: 800; font-family: 'Geist Mono', 'Consolas', monospace; letter-spacing: 0.5px;")

        t_layout.addWidget(lbl)
        t_layout.addWidget(val)
        tile._lbl_title = lbl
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
        if not summary_data:
            return

        current_sig = tuple(sorted(summary_data.keys()))
        if current_sig != self._active_channels_sig:
            self._reconfigure_channel_routing(summary_data)
            self._active_channels_sig = current_sig

        for cid, data in summary_data.items():
            if cid in self.channel_cards:
                eng_val = data["engineering_value"]
                self.channel_cards[cid].update_telemetry(
                    engineering_value=eng_val,
                    raw_value=data["raw_value"],
                    quality_status=data["quality_status"],
                    rate_hz=data.get("rate_hz", 0.0),
                    is_replay=bool(data.get("is_replay", False)),
                )

                # Update live executive KPIs dynamically based on routed role
                role = self._channel_roles.get(cid)
                unit = data.get("unit", data.get("engineering_unit", ""))
                disp_unit = "" if (not unit or unit == "unit unknown") else f" {unit}"
                if role == ChannelRole.PRESSURE:
                    if eng_val > self._peak_pressure:
                        self._peak_pressure = eng_val
                        self.kpi_pmax._lbl_val.setText(f"{self._peak_pressure:,.1f}{disp_unit}")
                elif role == ChannelRole.TEMPERATURE:
                    if eng_val > self._max_temp:
                        self._max_temp = eng_val
                        self.kpi_tmax._lbl_val.setText(f"{self._max_temp:,.1f}{disp_unit}")
                elif role == ChannelRole.VIBRATION:
                    if abs(eng_val) > self._peak_vibe:
                        self._peak_vibe = abs(eng_val)
                        self.kpi_vibe._lbl_val.setText(f"{self._peak_vibe:,.1f}{disp_unit}")
                elif role == ChannelRole.THRUST_FLOW:
                    self.kpi_flow._lbl_val.setText(f"{eng_val:,.1f}{disp_unit}")

    def _reconfigure_channel_routing(self, summary_data: dict) -> None:
        """Dynamically reconfigures primary cards and auxiliary channels based on incoming telemetry."""
        specs = []
        for cid, d in summary_data.items():
            raw_lbl = d.get("label")
            if raw_lbl and (raw_lbl.upper() == cid.upper() or raw_lbl.replace(" ", "_").upper() == cid.upper()):
                raw_lbl = None  # Let ChannelRouter aerospace glossary format raw IDs cleanly
            specs.append({
                "channel_id": cid,
                "unit": d.get("unit", d.get("engineering_unit", "unit unknown")),
                "raw_unit": d.get("raw_unit", "V"),
                "label": raw_lbl,
            })

        routed = ChannelRouter.route_channels(specs)
        self.channel_cards.clear()
        self._channel_roles.clear()

        # Reset any unused primary card slots so fewer-than-4-channel files never leave stale labels
        for slot_idx, card in enumerate(self.primary_cards):
            if slot_idx not in routed["primary"]:
                card.set_channel_identity(
                    channel_id=f"CH-{slot_idx + 1:03d}",
                    label="Unassigned Slot",
                    engineering_unit="unit unknown",
                    raw_unit="V",
                )

        # 1. Bind Primary Slots
        for slot_idx, binding in routed["primary"].items():
            if slot_idx < len(self.primary_cards):
                card = self.primary_cards[slot_idx]
                card.set_channel_identity(
                    channel_id=binding.channel_id,
                    label=binding.display_title,
                    engineering_unit=binding.engineering_unit,
                    raw_unit=binding.raw_unit,
                )
                self.channel_cards[binding.channel_id] = card
                self._channel_roles[binding.channel_id] = binding.role

                # Update corresponding KPI title
                if slot_idx == 0:
                    self.kpi_pmax._lbl_title.setText(f"PEAK {binding.display_title.upper()}")
                elif slot_idx == 1:
                    self.kpi_tmax._lbl_title.setText(f"MAX {binding.display_title.upper()}")
                elif slot_idx == 2:
                    self.kpi_vibe._lbl_title.setText(f"PEAK {binding.display_title.upper()}")
                elif slot_idx == 3:
                    self.kpi_flow._lbl_title.setText(f"{binding.display_title.upper()}")

        # 2. Bind Auxiliary Channels
        aux_bindings = routed["auxiliary"]
        if aux_bindings:
            self.aux_container.setVisible(True)
            for aux_idx, (aux_cid, binding) in enumerate(aux_bindings.items()):
                if aux_cid in self.auxiliary_cards:
                    card = self.auxiliary_cards[aux_cid]
                else:
                    card = ChannelCard(
                        channel_id=binding.channel_id,
                        label=binding.display_title,
                        engineering_unit=binding.engineering_unit,
                        raw_unit=binding.raw_unit,
                        parent=self.aux_container,
                    )
                    self.auxiliary_cards[aux_cid] = card
                    row = aux_idx // 2
                    col = aux_idx % 2
                    self.aux_grid.addWidget(card, row, col)

                card.set_channel_identity(
                    channel_id=binding.channel_id,
                    label=binding.display_title,
                    engineering_unit=binding.engineering_unit,
                    raw_unit=binding.raw_unit,
                )
                self.channel_cards[aux_cid] = card
                self._channel_roles[aux_cid] = binding.role
        else:
            self.aux_container.setVisible(False)

    def update_clock_sync_status(self, snapshot: Any) -> None:
        """Updates footer clock synchronisation health badge from real ClockSyncSnapshot telemetry."""
        if not hasattr(self, "lbl_tsn_health"):
            return
        data = snapshot.model_dump(mode="json") if hasattr(snapshot, "model_dump") else dict(snapshot or {})
        raw_proto = data.get("protocol", "HOST_LOCAL")
        proto = str(getattr(raw_proto, "value", raw_proto))
        raw_status = data.get("status", "FREE_RUNNING")
        status = str(getattr(raw_status, "value", raw_status))
        is_synced = bool(data.get("is_synchronized", False))
        offset_ns = float(data.get("offset_ns", 0.0) or 0.0)
        quality = str(data.get("stratum_or_quality", ""))
        detail = str(data.get("detail", ""))

        proto_names = {
            "HOST_LOCAL": "HOST LOCAL",
            "NTP": "NTP",
            "PTP_V2": "PTPv2 / 802.1AS",
            "GPS_NMEA_PPS": "GPS NMEA+PPS",
            "IRIG_B": "IRIG-B",
        }
        p_label = proto_names.get(proto, proto)

        if proto == "HOST_LOCAL":
            text = f"CLOCK SYNC: {p_label} ({status})"
        elif proto == "NTP" and is_synced:
            text = f"CLOCK SYNC: {p_label} ({status}, {offset_ns / 1e6:+.1f} ms)"
        elif proto == "PTP_V2" and is_synced:
            text = f"CLOCK SYNC: {p_label} ({status}, {offset_ns:+.0f} ns)"
        elif quality and is_synced:
            text = f"CLOCK SYNC: {p_label} ({status}, {quality})"
        else:
            text = f"CLOCK SYNC: {p_label} ({status})"

        if is_synced and status in ("LOCKED", "SYNCHRONIZED"):
            color = "#10b981"
        elif status in ("FAULT", "UNAVAILABLE"):
            color = "#ef4444"
        else:
            color = "#f59e0b"

        self.lbl_tsn_health.setText(text)
        self.lbl_tsn_health.setStyleSheet(
            f"color: {color}; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 10px; font-weight: 600; letter-spacing: 0.5px;"
        )
        if detail:
            self.lbl_tsn_health.setToolTip(f"{detail}\nClock ID: {data.get('clock_id', '')}")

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

    def _open_unit_converter_dialog(self) -> None:
        """Opens interactive Engineering Unit Converter dialog."""
        dlg = EngineeringUnitConverterDialog(parent=self)
        dlg.exec()

    def set_repository(self, repository: Any) -> None:
        """Sets the repository reference for persistent sensor metrology access."""
        self.repository = repository

    def _open_sensor_recalibration_dialog(self) -> None:
        """Opens interactive in-situ metrology and sensor recalibration assistant."""
        dlg = SensorRecalibrationDialog(repository=self.repository, parent=self)
        dlg.exec()

    def _open_playback_hud_dialog(self) -> None:
        """Opens interactive Mission Playback Scrubber and Event Replay HUD dialog."""
        from astro_test.ui.widgets.mission_playback_hud import MissionPlaybackDialog

        dlg = MissionPlaybackDialog(repository=self.repository, parent=self)
        dlg.exec()
