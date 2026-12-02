"""Acquisition Setup, Channel Mapping, and CSV Import / Labelled Data View."""

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from astro_test.acquisition.clock_sync import ClockSyncProtocol
from astro_test.acquisition.csv_replay_source import CsvReplaySource
from astro_test.acquisition.simulator_source import SimulatorSource
from astro_test.analytics.channel_alias_manager import ChannelAliasManager
from astro_test.config.paths import resolve_resource_path
from astro_test.contracts.annotation import RunAnnotation
from astro_test.contracts.channel import get_default_synthetic_channels
from astro_test.ui.dialogs.telemetry_ingestion_wizard_dialog import TelemetryIngestionWizardDialog
from .base_placeholder import BasePlaceholderView

logger = logging.getLogger("astro_test.ui.acq_setup")


class AcquisitionSetupView(BasePlaceholderView):
    """
    Acquisition Setup View: Configuration interface for data sources,
    hardware/synthetic channel mapping, sampling rates, physical units,
    CSV replay integrity validation, and manual ground-truth telemetry entry.
    Governing Requirements: REQ-SIM-001, REQ-SIM-002, REQ-VAL-001.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            view_title="Acquisition Setup & Channel Mapping",
            description="Hardware and synthetic source configuration, transducer channel mapping, sampling rates, CSV replay validation, and ground-truth entry.",
            target_stage="Acquisition Pipeline & Simulator",
            requirements=["REQ-SIM-001", "REQ-SIM-002", "REQ-VAL-001"],
            parent=parent,
        )
        self.coordinator = None
        self._manual_records: list[dict] = []
        self._active_csv_source: CsvReplaySource | None = None
        self._alias_mgr = ChannelAliasManager()
        self._build_acquisition_ui()

    def set_coordinator(self, coordinator: Any) -> None:
        """Binds the central telemetry coordinator to enable live acquisition source swapping."""
        self.coordinator = coordinator
        self.refresh_runs_list()
        if coordinator is not None:
            if hasattr(coordinator, "clock_sync_updated"):
                coordinator.clock_sync_updated.connect(self.update_clock_sync_display)
            if hasattr(coordinator, "get_clock_sync_snapshot"):
                self.update_clock_sync_display(coordinator.get_clock_sync_snapshot())

    def refresh_runs_list(self) -> None:
        """Refreshes the run selector for manual ground-truth annotations."""
        if not hasattr(self, "combo_target_run"):
            return
        self.combo_target_run.blockSignals(True)
        self.combo_target_run.clear()
        self.combo_target_run.addItem("(Benchmark Baseline Run)", "RUN-MANUAL-BENCHMARK")

        if self.coordinator and hasattr(self.coordinator, "repository"):
            try:
                runs = self.coordinator.repository.list_runs()
                for r in runs:
                    self.combo_target_run.addItem(f"{r.run_id} — {r.name}", r.run_id)
            except Exception as exc:
                logger.debug("Failed to list runs in AcquisitionSetupView: %s", exc)

        self.combo_target_run.blockSignals(False)

    def _build_acquisition_ui(self) -> None:
        # Hide the dummy empty-state placeholder card so operational controls are visible immediately
        for card in self.findChildren(QFrame):
            if card.objectName() == "placeholderCard":
                card.hide()

        base_layout = self.layout()
        if base_layout is None:
            base_layout = QVBoxLayout(self)
        base_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        base_layout.setContentsMargins(16, 16, 16, 16)
        base_layout.setSpacing(12)

        # Scroll area for clean layout
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background-color: transparent;")

        container = QWidget()
        container.setStyleSheet("background-color: transparent;")
        c_layout = QVBoxLayout(container)
        c_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(12)

        # 1. Header Card
        header_card = QFrame()
        header_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        hc_layout = QVBoxLayout(header_card)
        hc_layout.setContentsMargins(12, 10, 12, 10)
        hc_layout.setSpacing(8)

        title = QLabel("TELEMETRY CHANNEL MAPPING & SOURCE TOPOLOGY")
        title.setStyleSheet("color: #ffffff; font-size: 13px; font-weight: 700; letter-spacing: 0.8px; text-transform: uppercase;")
        hc_layout.addWidget(title)

        desc = QLabel(
            "Governing Requirements: REQ-SIM-001 (Deterministic Telemetry), REQ-SIM-002 (Fault Injection), "
            "REQ-VAL-001 (Range & Quality Validation). Configures active acquisition topology, transducer calibrations, "
            "CSV replay integrity verification, and operator-confirmed ground-truth annotations."
        )
        desc.setStyleSheet("color: #898989; font-size: 11px;")
        desc.setWordWrap(True)
        hc_layout.addWidget(desc)

        # Source Selection Bar
        src_row = QHBoxLayout()
        src_row.setSpacing(10)
        src_lbl = QLabel("Active Ingestion Source:")
        src_lbl.setStyleSheet("color: #ededed; font-weight: 600; font-size: 11.5px;")
        src_row.addWidget(src_lbl)

        self.source_selector = QComboBox()
        self.source_selector.addItems([
            "Deterministic Synthetic Simulator (Standard DAQ Simulation)",
            "CSV Telemetry Replay Source (File Import & Playback)",
            "Manual Ground-Truth Labelled Annotator (Verification & QA)",
            "National Instruments cDAQ & C Series Adapter (Read-Only DAQmx)",
        ])
        self.source_selector.setStyleSheet("""
            QComboBox {
                background-color: #0d0d0d;
                border: 1px solid rgba(242, 242, 242, 0.25);
                border-radius: 1px;
                color: #ededed;
                padding: 4px 8px;
                font-size: 11px;
                min-width: 380px;
            }
        """)
        self.source_selector.currentIndexChanged.connect(self._on_source_mode_changed)
        src_row.addWidget(self.source_selector)

        self.lbl_active_source_status = QLabel("● Active: SimulatorSource (SIM_SOURCE_01)")
        self.lbl_active_source_status.setStyleSheet("color: #10b981; font-family: 'Geist Mono', monospace; font-size: 11px; font-weight: 700; padding-left: 8px;")
        src_row.addWidget(self.lbl_active_source_status)
        src_row.addStretch()
        hc_layout.addLayout(src_row)

        c_layout.addWidget(header_card)

        # 1b. Clock Synchronisation & Hardware Timebase Card
        self.clock_sync_card = QFrame()
        self.clock_sync_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 10px;")
        cs_layout = QVBoxLayout(self.clock_sync_card)
        cs_layout.setContentsMargins(12, 8, 12, 8)
        cs_layout.setSpacing(6)

        cs_title = QLabel("CLOCK SYNCHRONISATION & HARDWARE TIMEBASE (IRIG-B / GPS / NTP / PTPv2)")
        cs_title.setStyleSheet("color: #ffffff; font-size: 11.5px; font-weight: 700; letter-spacing: 0.5px;")
        cs_layout.addWidget(cs_title)

        cs_row = QHBoxLayout()
        cs_row.setSpacing(8)
        lbl_proto = QLabel("Protocol:")
        lbl_proto.setStyleSheet("color: #ededed; font-size: 11px;")
        cs_row.addWidget(lbl_proto)

        self.combo_clock_protocol = QComboBox()
        self.combo_clock_protocol.addItem("Host Local Clock (Free-Running)", ClockSyncProtocol.HOST_LOCAL.value)
        self.combo_clock_protocol.addItem("NTP (RFC 5905 Network Time)", ClockSyncProtocol.NTP.value)
        self.combo_clock_protocol.addItem("PTPv2 / IEEE 802.1AS (TSN)", ClockSyncProtocol.PTP_V2.value)
        self.combo_clock_protocol.addItem("GPS (NMEA-0183 + 1PPS)", ClockSyncProtocol.GPS_NMEA_PPS.value)
        self.combo_clock_protocol.addItem("IRIG-B (IEEE 1344 / PFI)", ClockSyncProtocol.IRIG_B.value)
        self.combo_clock_protocol.setStyleSheet("background-color: #0d0d0d; border: 1px solid rgba(242, 242, 242, 0.25); color: #ededed; padding: 4px 8px; font-size: 11px;")
        self.combo_clock_protocol.currentIndexChanged.connect(self._on_clock_protocol_changed)
        cs_row.addWidget(self.combo_clock_protocol)

        lbl_target = QLabel("Endpoint / Domain:")
        lbl_target.setStyleSheet("color: #898989; font-size: 11px;")
        cs_row.addWidget(lbl_target)
        self.input_clock_target = QLineEdit()
        self.input_clock_target.setPlaceholderText("e.g. pool.ntp.org, 127.0.0.1:2947, domain 0, or PFI0")
        self.input_clock_target.setStyleSheet("background-color: #0d0d0d; border: 1px solid rgba(242, 242, 242, 0.25); color: #ededed; padding: 4px 8px; font-size: 11px;")
        cs_row.addWidget(self.input_clock_target, 1)

        lbl_refclk = QLabel("NI RefClk:")
        lbl_refclk.setStyleSheet("color: #898989; font-size: 11px;")
        cs_row.addWidget(lbl_refclk)
        self.input_ref_clk_src = QLineEdit("OnboardClock")
        self.input_ref_clk_src.setToolTip("Optional NI hardware Reference / Sample Clock terminal (e.g. OnboardClock, /cDAQ1/PFI0, PXI_Clk10)")
        self.input_ref_clk_src.setStyleSheet("background-color: #0d0d0d; border: 1px solid rgba(242, 242, 242, 0.25); color: #ededed; padding: 4px 8px; font-size: 11px; max-width: 150px;")
        cs_row.addWidget(self.input_ref_clk_src)

        self.btn_sync_clock = QPushButton("SYNC & MEASURE CLOCK +")
        self.btn_sync_clock.setStyleSheet("""
            QPushButton {
                background-color: rgba(16, 185, 129, 0.12);
                color: #10b981;
                border: 1px solid #10b981;
                border-radius: 1px;
                padding: 5px 12px;
                font-weight: 700;
                font-size: 11px;
            }
            QPushButton:hover { background-color: #10b981; color: #000000; }
        """)
        self.btn_sync_clock.clicked.connect(self._on_sync_clock_clicked)
        cs_row.addWidget(self.btn_sync_clock)
        cs_layout.addLayout(cs_row)

        self.lbl_clock_sync_status = QLabel("● Clock: HOST:LOCAL_SYSTEM — FREE_RUNNING (Host OS Wall Clock)")
        self.lbl_clock_sync_status.setWordWrap(True)
        self.lbl_clock_sync_status.setStyleSheet("color: #f59e0b; font-family: 'Geist Mono', monospace; font-size: 11px;")
        cs_layout.addWidget(self.lbl_clock_sync_status)
        c_layout.addWidget(self.clock_sync_card)

        # 2. CSV Import, Replay & Quick Presets Card (Promoted to Top for Operator Efficiency)
        self.csv_card = QFrame()
        self.csv_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        csv_layout = QVBoxLayout(self.csv_card)
        csv_layout.setContentsMargins(12, 10, 12, 10)
        csv_layout.setSpacing(10)

        csv_title = QLabel("CSV TELEMETRY REPLAY & INTEGRITY PREVIEW")
        csv_title.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 700; letter-spacing: 0.5px; text-transform: uppercase;")
        csv_layout.addWidget(csv_title)

        # Quick Presets Row
        presets_box = QFrame()
        presets_box.setStyleSheet("background-color: #060709; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; padding: 6px 10px;")
        pb_layout = QHBoxLayout(presets_box)
        pb_layout.setContentsMargins(4, 2, 4, 2)
        pb_layout.setSpacing(10)

        lbl_presets = QLabel("⚡ QUICK DATA PRESETS:")
        lbl_presets.setStyleSheet("color: #ffb829; font-family: 'Geist Mono', monospace; font-size: 10.5px; font-weight: 700; letter-spacing: 0.8px;")
        pb_layout.addWidget(lbl_presets)

        self.btn_preset_hotfire = QPushButton("🚀 NOMINAL (5.0s) +")
        self.btn_preset_hotfire.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.35);
                border-radius: 1px;
                padding: 5px 10px;
                font-weight: 600;
                font-size: 11px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.12);
                border-color: #10b981;
                color: #10b981;
            }
        """)
        self.btn_preset_hotfire.clicked.connect(self._load_hotfire_preset)
        pb_layout.addWidget(self.btn_preset_hotfire)

        self.btn_preset_7phase = QPushButton("🔥 7-PHASE MULTI-REGIME +")
        self.btn_preset_7phase.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.35);
                border-radius: 1px;
                padding: 5px 12px;
                font-weight: 600;
                font-size: 11px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.12);
                border-color: #ffb829;
                color: #ffb829;
            }
        """)
        self.btn_preset_7phase.clicked.connect(self._load_7phase_preset)
        pb_layout.addWidget(self.btn_preset_7phase)

        self.btn_preset_alarm = QPushButton("⚠️ ALARM STRESS +")
        self.btn_preset_alarm.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.35);
                border-radius: 1px;
                padding: 5px 10px;
                font-weight: 600;
                font-size: 11px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.12);
                border-color: #f59e0b;
                color: #f59e0b;
            }
        """)
        self.btn_preset_alarm.clicked.connect(self._load_alarm_preset)
        pb_layout.addWidget(self.btn_preset_alarm)

        self.btn_preset_sim = QPushButton("🔄 RESET TO SIMULATOR +")
        self.btn_preset_sim.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #898989;
                border: 1px solid rgba(242, 242, 242, 0.25);
                border-radius: 1px;
                padding: 5px 12px;
                font-weight: 600;
                font-size: 11px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.12);
                border-color: #ffffff;
                color: #ffffff;
            }
        """)
        self.btn_preset_sim.clicked.connect(self._reset_to_simulator)
        pb_layout.addWidget(self.btn_preset_sim)

        pb_layout.addStretch(1)
        csv_layout.addWidget(presets_box)

        csv_file_row = QHBoxLayout()
        csv_file_row.setSpacing(8)
        self.csv_path_input = QLineEdit()
        self.csv_path_input.setPlaceholderText("Select CSV telemetry file path for replay...")
        self.csv_path_input.setStyleSheet("background-color: #0d0d0d; border: 1px solid rgba(242, 242, 242, 0.25); border-radius: 1px; color: #ededed; padding: 5px;")
        csv_file_row.addWidget(self.csv_path_input, 1)

        self.btn_browse_csv = QPushButton("BROWSE CSV... +")
        self.btn_browse_csv.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.35);
                border-radius: 1px;
                padding: 5px 12px;
                font-weight: 600;
                font-size: 11px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.12);
                border-color: #ffffff;
            }
        """)
        self.btn_browse_csv.clicked.connect(self._on_browse_csv)
        csv_file_row.addWidget(self.btn_browse_csv)

        self.btn_wizard = QPushButton("⚡ INGESTION WIZARD +")
        self.btn_wizard.setToolTip("Open Universal Ingestion Wizard for automated delimiter detection, preamble stripping, and channel mapping")
        self.btn_wizard.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 184, 41, 0.12);
                color: #ffb829;
                border: 1px solid #ffb829;
                border-radius: 1px;
                padding: 5px 12px;
                font-weight: 700;
                font-size: 11px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: #ffb829;
                color: #000000;
            }
        """)
        self.btn_wizard.clicked.connect(lambda: self._open_ingestion_wizard())
        csv_file_row.addWidget(self.btn_wizard)

        self.btn_inspect_csv = QPushButton("VALIDATE & PREVIEW +")
        self.btn_inspect_csv.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05);
                color: #10b981;
                border: 1px solid #10b981;
                border-radius: 1px;
                padding: 5px 12px;
                font-weight: 600;
                font-size: 11px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: #10b981;
                color: #000000;
                font-weight: 700;
            }
        """)
        self.btn_inspect_csv.clicked.connect(self._on_inspect_csv)
        csv_file_row.addWidget(self.btn_inspect_csv)

        self.btn_activate_csv = QPushButton("ACTIVATE CSV SOURCE +")
        self.btn_activate_csv.setStyleSheet("""
            QPushButton {
                background-color: rgba(255, 184, 41, 0.08);
                color: #ffb829;
                border: 1px solid #ffb829;
                border-radius: 1px;
                padding: 5px 14px;
                font-weight: 700;
                font-size: 11px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: #ffb829;
                color: #000000;
            }
        """)
        self.btn_activate_csv.clicked.connect(self._on_activate_csv_source)
        csv_file_row.addWidget(self.btn_activate_csv)

        csv_layout.addLayout(csv_file_row)

        # Options Row: Delimiter, Encoding, Timezone, and Data Lineage
        opts_row = QHBoxLayout()
        opts_row.setSpacing(10)

        lbl_delim = QLabel("Delimiter:")
        lbl_delim.setStyleSheet("color: #94a3b8; font-size: 11px;")
        opts_row.addWidget(lbl_delim)
        self.combo_delimiter = QComboBox()
        self.combo_delimiter.addItem("Comma (,)", ",")
        self.combo_delimiter.addItem("Semicolon (;)", ";")
        self.combo_delimiter.addItem("Tab (\\t)", "\t")
        self.combo_delimiter.addItem("Pipe (|)", "|")
        self.combo_delimiter.addItem("Whitespace ( )", " ")
        self.combo_delimiter.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px; font-size: 11px;")
        opts_row.addWidget(self.combo_delimiter)

        lbl_enc = QLabel("Encoding:")
        lbl_enc.setStyleSheet("color: #898989; font-size: 11px;")
        opts_row.addWidget(lbl_enc)
        self.combo_encoding = QComboBox()
        self.combo_encoding.addItems(["utf-8", "utf-8-sig", "latin-1", "iso-8859-1", "ascii"])
        self.combo_encoding.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px; font-size: 11px;")
        opts_row.addWidget(self.combo_encoding)

        lbl_tz_opt = QLabel("Timezone:")
        lbl_tz_opt.setStyleSheet("color: #898989; font-size: 11px;")
        opts_row.addWidget(lbl_tz_opt)
        self.combo_tz = QComboBox()
        self.combo_tz.addItems(["UTC", "Local"])
        self.combo_tz.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px; font-size: 11px;")
        self.combo_tz.currentIndexChanged.connect(self._on_inspect_csv)
        opts_row.addWidget(self.combo_tz)

        lbl_spd = QLabel("Speed:")
        lbl_spd.setStyleSheet("color: #898989; font-size: 11px;")
        opts_row.addWidget(lbl_spd)
        self.combo_speed = QComboBox()
        self.combo_speed.addItem("1.0x Real-Time", 1.0)
        self.combo_speed.addItem("0.5x Slow-Mo", 0.5)
        self.combo_speed.addItem("2.0x Fast", 2.0)
        self.combo_speed.addItem("5.0x Turbo", 5.0)
        self.combo_speed.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px; font-size: 11px;")
        opts_row.addWidget(self.combo_speed)

        lbl_alias = QLabel("Alias Profile:")
        lbl_alias.setStyleSheet("color: #898989; font-size: 11px;")
        opts_row.addWidget(lbl_alias)
        self.combo_alias_profile = QComboBox()
        self.combo_alias_profile.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px; font-size: 11px;")
        self._populate_alias_profiles()
        self.combo_alias_profile.currentIndexChanged.connect(self._on_inspect_csv)
        opts_row.addWidget(self.combo_alias_profile)

        self.chk_is_synthetic = QCheckBox("Synthetic Simulation Data (Uncheck for physical/imported test data)")
        self.chk_is_synthetic.setChecked(True)
        self.chk_is_synthetic.setStyleSheet("color: #ffb829; font-size: 11px; font-weight: 600;")
        opts_row.addWidget(self.chk_is_synthetic)

        opts_row.addStretch()
        csv_layout.addLayout(opts_row)

        # Integrity badges row
        badges_row = QHBoxLayout()
        badges_row.setSpacing(12)
        self.lbl_hash = QLabel("SHA-256: Not calculated")
        self.lbl_hash.setStyleSheet("background-color: #0d0d0d; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; color: #ffb829; padding: 4px 8px; font-family: 'Geist Mono', monospace; font-size: 11px;")
        badges_row.addWidget(self.lbl_hash)

        self.lbl_size = QLabel("File Size: — (Limit: 500 MB)")
        self.lbl_size.setStyleSheet("background-color: #0d0d0d; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; color: #898989; padding: 4px 8px; font-size: 11px;")
        badges_row.addWidget(self.lbl_size)

        self.lbl_rows = QLabel("Rows: — (Limit: 1,000,000)")
        self.lbl_rows.setStyleSheet("background-color: #0d0d0d; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; color: #898989; padding: 4px 8px; font-size: 11px;")
        badges_row.addWidget(self.lbl_rows)

        self.lbl_tz = QLabel("Timezone: Confirmed UTC")
        self.lbl_tz.setStyleSheet("background-color: #0d0d0d; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; color: #10b981; padding: 4px 8px; font-size: 11px;")
        badges_row.addWidget(self.lbl_tz)

        badges_row.addStretch()
        csv_layout.addLayout(badges_row)

        # Validation / Nyquist / Synthetic Warnings Banner
        self.lbl_csv_warnings = QLabel("")
        self.lbl_csv_warnings.setWordWrap(True)
        self.lbl_csv_warnings.setStyleSheet(
            "background-color: #272115; border: 1px solid #d97706; border-radius: 2px; "
            "color: #fde68a; padding: 6px 10px; font-size: 11px; margin-top: 4px; margin-bottom: 4px;"
        )
        self.lbl_csv_warnings.setVisible(False)
        csv_layout.addWidget(self.lbl_csv_warnings)

        # CSV Preview Table
        self.csv_preview_table = QTableWidget()
        self.csv_preview_table.setColumnCount(6)
        self.csv_preview_table.setHorizontalHeaderLabels([
            "Channel", "Seq", "Timestamp (UTC)", "Raw Value", "Eng Value", "Unit"
        ])
        self.csv_preview_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.csv_preview_table.setStyleSheet("""
            QTableWidget {
                background-color: #060709;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                gridline-color: rgba(242, 242, 242, 0.10);
                color: #ededed;
                font-size: 11px;
                max-height: 120px;
            }
            QHeaderView::section {
                background-color: #111111;
                color: #898989;
                font-weight: 700;
                padding: 4px;
                border: none;
                border-bottom: 1px solid rgba(242, 242, 242, 0.15);
            }
        """)
        csv_layout.addWidget(self.csv_preview_table)
        c_layout.addWidget(self.csv_card)

        # 3. Channel Configuration Table Card (Secondary Metrology Schema)
        self.table_card = QFrame()
        self.table_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        tc_layout = QVBoxLayout(self.table_card)
        tc_layout.setContentsMargins(12, 10, 12, 10)
        tc_layout.setSpacing(8)

        tbl_title = QLabel("CONFIGURED TELEMETRY CHANNELS & CALIBRATION METROLOGY")
        tbl_title.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 700; letter-spacing: 0.5px;")
        tc_layout.addWidget(tbl_title)

        self.table = QTableWidget()
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels([
            "Channel ID", "Sensor ID", "Signal Label", "Quantity", "Nominal Range", "Unit", "Rate (Hz)", "Source Adapter"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #060709;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                gridline-color: rgba(242, 242, 242, 0.10);
                color: #ededed;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #111111;
                color: #898989;
                font-weight: 700;
                padding: 6px;
                border: none;
                border-bottom: 1px solid rgba(242, 242, 242, 0.15);
            }
        """)

        default_channels = list(get_default_synthetic_channels().values())
        self.table.setRowCount(len(default_channels))
        for row, ch in enumerate(default_channels):
            self.table.setItem(row, 0, QTableWidgetItem(ch.channel_id))
            self.table.setItem(row, 1, QTableWidgetItem(ch.sensor_id))
            self.table.setItem(row, 2, QTableWidgetItem(ch.label))
            self.table.setItem(row, 3, QTableWidgetItem(ch.quantity))
            self.table.setItem(row, 4, QTableWidgetItem(f"{ch.min_range:.1f} .. {ch.max_range:.1f}"))
            self.table.setItem(row, 5, QTableWidgetItem(ch.engineering_unit))
            self.table.setItem(row, 6, QTableWidgetItem(f"{ch.expected_rate_hz:.0f} Hz"))
            self.table.setItem(row, 7, QTableWidgetItem(ch.source_adapter))

        tc_layout.addWidget(self.table)
        c_layout.addWidget(self.table_card)

        # 4. Manual Ground-Truth Labelled Data Entry Card
        self.manual_card = QFrame()
        self.manual_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        mc_layout = QVBoxLayout(self.manual_card)
        mc_layout.setContentsMargins(12, 10, 12, 10)
        mc_layout.setSpacing(8)

        mc_title = QLabel("MANUAL LABELLED TELEMETRY ENTRY & GROUND-TRUTH ANNOTATION")
        mc_title.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 700; letter-spacing: 0.5px;")
        mc_layout.addWidget(mc_title)

        form_row = QHBoxLayout()
        form_row.setSpacing(8)

        # Target Run Selector for ground truth persistence
        self.combo_target_run = QComboBox()
        self.combo_target_run.addItem("(Benchmark Baseline Run)", "RUN-MANUAL-BENCHMARK")
        self.combo_target_run.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px; min-width: 180px;")
        form_row.addWidget(self.combo_target_run)

        self.input_channel = QComboBox()
        self.input_channel.addItems(["CH-001 (Pressure)", "CH-002 (Temperature)", "CH-003 (Vibration)", "CH-004 (Flow)"])
        self.input_channel.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        form_row.addWidget(self.input_channel)

        self.input_seq = QSpinBox()
        self.input_seq.setRange(0, 1000000)
        self.input_seq.setPrefix("Seq: ")
        self.input_seq.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        form_row.addWidget(self.input_seq)

        self.input_value = QDoubleSpinBox()
        self.input_value.setRange(-100000.0, 100000.0)
        self.input_value.setValue(100.0)
        self.input_value.setPrefix("Val: ")
        self.input_value.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        form_row.addWidget(self.input_value)

        self.input_label = QComboBox()
        self.input_label.addItems(["NORMAL", "SPIKE", "STEP_OFFSET", "DRIFT", "NOISE_BURST", "FLATLINE", "OUT_OF_RANGE"])
        self.input_label.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        form_row.addWidget(self.input_label)

        self.btn_add_manual = QPushButton("ADD & PERSIST GROUND-TRUTH +")
        self.btn_add_manual.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #020203; border: 1px solid #ffb829; border-radius: 1px; padding: 4px 12px; font-weight: 700; font-size: 11px; letter-spacing: 0.4px;
            }
            QPushButton:hover { background-color: #e5a420; border-color: #ffffff; }
        """)
        self.btn_add_manual.clicked.connect(self._on_add_manual_record)
        form_row.addWidget(self.btn_add_manual)

        mc_layout.addLayout(form_row)

        self.lbl_manual_status = QLabel("Ready to record verified ground-truth annotations.")
        self.lbl_manual_status.setStyleSheet("color: #898989; font-size: 11px;")
        mc_layout.addWidget(self.lbl_manual_status)

        self.manual_table = QTableWidget()
        self.manual_table.setColumnCount(7)
        self.manual_table.setHorizontalHeaderLabels([
            "Run ID", "Channel", "Seq", "Timestamp (UTC)", "Value", "Unit", "Ground-Truth Class"
        ])
        self.manual_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.manual_table.setStyleSheet("""
            QTableWidget {
                background-color: #060709;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                gridline-color: rgba(242, 242, 242, 0.10);
                color: #ededed;
                font-size: 11px;
                max-height: 120px;
            }
            QHeaderView::section {
                background-color: #111111;
                color: #898989;
                font-weight: 700;
                padding: 4px;
                border: none;
                border-bottom: 1px solid rgba(242, 242, 242, 0.15);
            }
        """)
        mc_layout.addWidget(self.manual_table)
        c_layout.addWidget(self.manual_card)

        # 5. Fault Injection & Source Architecture Card
        fault_card = QFrame()
        fault_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        fc_layout = QVBoxLayout(fault_card)
        fc_layout.setContentsMargins(12, 10, 12, 10)
        fc_layout.setSpacing(6)

        fc_title = QLabel("DETERMINISTIC SIMULATION CAPABILITIES (REQ-SIM-002)")
        fc_title.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 700; letter-spacing: 0.5px;")
        fc_layout.addWidget(fc_title)

        fc_desc = QLabel(
            "• Reproducible Random Seeds: Guarantees 100% bit-exact time series regeneration across runs.\n"
            "• Programmable Fault Injection: Noise injection, spike anomalies, dropouts, flatlines, and out-of-range excursions.\n"
            "• Rate Synchronization: Thread-safe queue delivery with independent sampling rates (100 Hz / 10 Hz).\n"
            "• Passive Safety Boundary: Complete software and process isolation from test-stand hardware actuators."
        )
        fc_desc.setStyleSheet("color: #898989; font-size: 11px; line-height: 1.5;")
        fc_layout.addWidget(fc_desc)
        c_layout.addWidget(fault_card)

        scroll.setWidget(container)
        base_layout.addWidget(scroll, 1)

    def _on_source_mode_changed(self, index: int) -> None:
        """Toggles active acquisition source in coordinator based on selected mode."""
        if not self.coordinator:
            return

        if index == 0:  # Synthetic Simulator
            try:
                sim_source = SimulatorSource(simulator=self.coordinator.simulator, sample_rate_hz=50.0)
                self.coordinator.set_acquisition_source(sim_source)
                self.lbl_active_source_status.setText("● Active: SimulatorSource (SIM_SOURCE_01)")
                self.lbl_active_source_status.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 700; padding-left: 8px;")
            except Exception as exc:
                logger.error("Failed to switch to SimulatorSource: %s", exc)

        elif index == 1:  # CSV Replay
            path_str = self.csv_path_input.text().strip()
            if path_str and Path(path_str).exists():
                self._on_activate_csv_source()
            else:
                self.lbl_active_source_status.setText("○ CSV Mode (Browse & Activate CSV below)")
                self.lbl_active_source_status.setStyleSheet("color: #f59e0b; font-size: 11px; font-weight: 700; padding-left: 8px;")

        elif index == 2:  # Manual Annotator
            self.lbl_active_source_status.setText("● Manual Ground-Truth Annotator (Verification)")
            self.lbl_active_source_status.setStyleSheet("color: #a855f7; font-size: 11px; font-weight: 700; padding-left: 8px;")

        elif index == 3:  # National Instruments cDAQ DAQmx
            try:
                from astro_test.acquisition.adapters import (
                    MockDaqmxBackend,
                    NIDaqmxAdapter,
                    NIDaqmxSource,
                    PhysicalDaqmxBackend,
                )
                ref_clk_text = self.input_ref_clk_src.text().strip() if hasattr(self, "input_ref_clk_src") else ""
                ref_clk = ref_clk_text if (ref_clk_text and ref_clk_text.lower() != "onboardclock") else None
                daqmx_source = NIDaqmxSource(
                    reference_clock_source=ref_clk,
                    clock_sync_service=getattr(self.coordinator, "clock_sync_service", None) if self.coordinator else None,
                )
                devs = daqmx_source.adapter.enumerate_devices()
                diag = daqmx_source.adapter.diagnostics()

                if isinstance(daqmx_source.adapter.backend, PhysicalDaqmxBackend):
                    if devs:
                        daqmx_source.device_id = devs[0].device_id
                        if self.coordinator:
                            self.coordinator.set_acquisition_source(daqmx_source)
                        if diag.eligible_for_physical_acquisition:
                            self.lbl_active_source_status.setText(
                                f"● Active: NI cDAQ Physical Hardware ({devs[0].device_id})"
                            )
                            self.lbl_active_source_status.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 700; padding-left: 8px;")
                        else:
                            self.lbl_active_source_status.setText(
                                f"● Active: NI-DAQmx Simulated NI MAX Device ({devs[0].device_id})"
                            )
                            self.lbl_active_source_status.setStyleSheet("color: #ffb829; font-size: 11px; font-weight: 700; padding-left: 8px;")
                    else:
                        # Driver installed, no chassis attached yet -> switch cleanly to HIL Mock backend
                        daqmx_source = NIDaqmxSource(
                            adapter=NIDaqmxAdapter(backend=MockDaqmxBackend()),
                            reference_clock_source=ref_clk,
                            clock_sync_service=getattr(self.coordinator, "clock_sync_service", None) if self.coordinator else None,
                        )
                        if self.coordinator:
                            self.coordinator.set_acquisition_source(daqmx_source)
                        self.lbl_active_source_status.setText(
                            "● Active: NI cDAQ HIL Emulation (NI-DAQmx installed, 0 hardware devices)"
                        )
                        self.lbl_active_source_status.setStyleSheet("color: #ffb829; font-size: 11px; font-weight: 700; padding-left: 8px;")
                else:
                    if self.coordinator:
                        self.coordinator.set_acquisition_source(daqmx_source)
                    self.lbl_active_source_status.setText(
                        "● Active: NI cDAQ HIL Emulation (No Physical Driver Installed)"
                    )
                    self.lbl_active_source_status.setStyleSheet("color: #ffb829; font-size: 11px; font-weight: 700; padding-left: 8px;")
            except Exception as exc:
                logger.error("Failed to switch to NIDaqmxSource: %s", exc)
                self.lbl_active_source_status.setText(f"○ NI-DAQmx Error: {exc}")
                self.lbl_active_source_status.setStyleSheet("color: #ef4444; font-size: 11px; font-weight: 700; padding-left: 8px;")

    def _on_clock_protocol_changed(self, _index: int = 0) -> None:
        if not hasattr(self, "combo_clock_protocol") or not hasattr(self, "input_clock_target"):
            return
        proto = self.combo_clock_protocol.currentData()
        defaults = {
            ClockSyncProtocol.HOST_LOCAL.value: "",
            ClockSyncProtocol.NTP.value: "pool.ntp.org",
            ClockSyncProtocol.PTP_V2.value: "0",
            ClockSyncProtocol.GPS_NMEA_PPS.value: "127.0.0.1:2947",
            ClockSyncProtocol.IRIG_B.value: "PFI0",
        }
        if not self.input_clock_target.text().strip() or self.input_clock_target.text().strip() in defaults.values():
            self.input_clock_target.setText(defaults.get(proto, ""))

    def _on_sync_clock_clicked(self) -> None:
        if not self.coordinator or not hasattr(self.coordinator, "configure_clock_sync"):
            return
        proto = self.combo_clock_protocol.currentData() or ClockSyncProtocol.HOST_LOCAL.value
        target = self.input_clock_target.text().strip()
        ref_clk = self.input_ref_clk_src.text().strip()
        snap = self.coordinator.configure_clock_sync(
            protocol=proto,
            target=target or None,
            reference_clock_source=ref_clk or None,
        )
        self.update_clock_sync_display(snap)

    def update_clock_sync_display(self, snapshot: Any) -> None:
        """Refreshes Clock Synchronisation badge from live ClockSyncSnapshot."""
        if not hasattr(self, "lbl_clock_sync_status"):
            return
        data = snapshot.model_dump(mode="json") if hasattr(snapshot, "model_dump") else dict(snapshot or {})
        clk_id = str(data.get("clock_id", "HOST:LOCAL_SYSTEM"))
        raw_status = data.get("status", "FREE_RUNNING")
        status = str(getattr(raw_status, "value", raw_status))
        is_synced = bool(data.get("is_synchronized", False))
        is_hw = bool(data.get("is_hardware_synced", False))
        offset_ns = float(data.get("offset_ns", 0.0) or 0.0)
        delay_ns = float(data.get("mean_delay_ns", 0.0) or 0.0)
        detail = str(data.get("detail", ""))
        hw_tag = " [HW-SYNC]" if is_hw else ""

        if is_synced:
            color = "#10b981"
            bullet = "●"
            metric = (
                f" | offset={offset_ns:+.1f} ns, delay={delay_ns:.1f} ns"
                if abs(offset_ns) < 1_000_000.0
                else f" | offset={offset_ns / 1e6:+.3f} ms, RTT={delay_ns / 1e6:.3f} ms"
            )
        elif status in ("FAULT", "UNAVAILABLE"):
            color = "#ef4444"
            bullet = "○"
            metric = ""
        else:
            color = "#f59e0b"
            bullet = "●"
            metric = ""

        self.lbl_clock_sync_status.setText(f"{bullet} Clock: {clk_id} — {status}{hw_tag}{metric} | {detail}")
        self.lbl_clock_sync_status.setStyleSheet(f"color: {color}; font-family: 'Geist Mono', monospace; font-size: 11px;")

    def _populate_alias_profiles(self) -> None:
        if not hasattr(self, "combo_alias_profile"):
            return
        self.combo_alias_profile.clear()
        self.combo_alias_profile.addItem("None (Raw Headers)", None)
        try:
            profiles = self._alias_mgr.list_profiles()
            for prof in profiles:
                label = f"{prof.profile_id} ({prof.stand_id})"
                self.combo_alias_profile.addItem(label, prof.aliases)
        except Exception as exc:
            logger.warning("Failed to populate channel alias profiles: %s", exc)

    def _get_wizard_overrides_for_path(self, path_str: str) -> dict[str, Any]:
        wiz = getattr(self, "_wizard_result", None)
        if wiz and wiz.get("file_path") == path_str:
            return wiz
        return {}

    def _open_ingestion_wizard(self, initial_path: str | None = None) -> None:
        """Opens the Universal Telemetry Data Ingestion Wizard dialog and configures replay."""
        path = initial_path or self.csv_path_input.text().strip() or None
        dlg = TelemetryIngestionWizardDialog(self, initial_file_path=path, alias_manager=self.alias_manager)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            res = dlg.get_ingestion_result()
            self._wizard_result = res
            chosen_path = res["file_path"]
            self.csv_path_input.setText(chosen_path)
            delim = res["delimiter"]
            for i in range(self.combo_delimiter.count()):
                if self.combo_delimiter.itemData(i) == delim:
                    self.combo_delimiter.setCurrentIndex(i)
                    break
            enc_target = str(res["encoding"]).lower()
            for i in range(self.combo_encoding.count()):
                if self.combo_encoding.itemText(i).lower() == enc_target:
                    self.combo_encoding.setCurrentIndex(i)
                    break
            if res.get("default_timezone") == timezone.utc:
                self.combo_tz.setCurrentIndex(0)
            else:
                self.combo_tz.setCurrentIndex(1)
            # Default external files outside sample_data/ as real/non-synthetic data unless explicitly toggled
            if "sample_data" not in str(chosen_path).replace("\\", "/"):
                self.chk_is_synthetic.setChecked(False)
            self._on_inspect_csv()
            self._on_activate_csv_source()

    def _on_browse_csv(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Telemetry Replay CSV File",
            "",
            "Telemetry Files (*.csv *.tsv *.txt *.dat);;All Files (*.*)",
        )
        if file_path:
            self._wizard_result = None
            self.csv_path_input.setText(file_path)
            if "sample_data" not in str(file_path).replace("\\", "/"):
                self.chk_is_synthetic.setChecked(False)
            self._on_inspect_csv()

    def _on_inspect_csv(self) -> None:
        path_str = self.csv_path_input.text().strip()
        if not path_str:
            return

        wiz = self._get_wizard_overrides_for_path(path_str)
        delim = self.combo_delimiter.currentData() or ","
        enc = self.combo_encoding.currentText()
        tz_choice = self.combo_tz.currentText()
        tz_sel = datetime.now().astimezone().tzinfo if tz_choice == "Local" else timezone.utc
        alias_map = wiz.get("alias_map") or (self.combo_alias_profile.currentData() if hasattr(self, "combo_alias_profile") else None)

        info = CsvReplaySource.inspect_csv(
            path_str,
            max_preview=5,
            delimiter=delim,
            encoding=enc,
            default_timezone=tz_sel,
            column_mapping=alias_map,
            format_profile=wiz.get("format_profile"),
        )
        try:
            mtime_ns = Path(path_str).stat().st_mtime_ns
        except OSError:
            mtime_ns = 0
        self._last_inspect_key = (path_str, mtime_ns, delim, enc, tz_choice, str(alias_map or ""))
        self._last_inspect_info = info
        if not info.get("valid"):
            err = info.get("error", "Unknown error")
            self.lbl_hash.setText(f"Validation Error: {err}")
            self.lbl_hash.setStyleSheet("background-color: #450a0a; border: 1px solid #ef4444; border-radius: 4px; color: #fca5a5; padding: 4px 8px; font-size: 11px;")
            self.lbl_size.setText("File Size: — (Rejected)")
            self.lbl_rows.setText("Rows: 0 (Validation Failed)")
            self.lbl_tz.setText("Timezone: —")
            self.csv_preview_table.setRowCount(0)
            if hasattr(self, "lbl_csv_warnings"):
                self.lbl_csv_warnings.setStyleSheet(
                    "background-color: #450a0a; border: 1px solid #ef4444; border-radius: 2px; "
                    "color: #fecaca; padding: 6px 10px; font-size: 11px; margin-top: 4px; margin-bottom: 4px;"
                )
                self.lbl_csv_warnings.setText(f"<b>✕ File Validation Rejected:</b><br>• {err}")
                self.lbl_csv_warnings.setVisible(True)
            return

        h = info["file_hash"]
        self.lbl_hash.setText(f"SHA-256: {h[:12]}...{h[-8:]}")
        self.lbl_hash.setStyleSheet("background-color: #0d0d0d; border: 1px solid #10b981; border-radius: 1px; color: #10b981; padding: 4px 8px; font-family: 'Geist Mono', monospace; font-size: 11px;")

        size_kb = info["file_size_bytes"] / 1024.0
        self.lbl_size.setText(f"File Size: {size_kb:.1f} KB (Pass)")

        tot = info["total_rows"]
        self.lbl_rows.setText(f"Rows: {tot:,} (Pass - All Rows Validated)")
        if info.get("is_relative_time"):
            self.lbl_tz.setText(f"Timezone: Relative Time → Anchored to Today's UTC Clock ({tz_choice})")
        else:
            self.lbl_tz.setText(f"Timezone: Confirmed {tz_choice}")

        # Render warnings (synthetic clock, Nyquist acoustic limits, preamble lines)
        warnings = info.get("validation_warnings", [])
        if hasattr(self, "lbl_csv_warnings"):
            if warnings:
                self.lbl_csv_warnings.setStyleSheet(
                    "background-color: #272115; border: 1px solid #d97706; border-radius: 2px; "
                    "color: #fde68a; padding: 6px 10px; font-size: 11px; margin-top: 4px; margin-bottom: 4px;"
                )
                warn_text = "<b>Telemetry Replay Advisory Warnings:</b><br>• " + "<br>• ".join(warnings)
                self.lbl_csv_warnings.setText(warn_text)
                self.lbl_csv_warnings.setVisible(True)
            else:
                self.lbl_csv_warnings.setText("")
                self.lbl_csv_warnings.setVisible(False)

        preview = info.get("preview_rows", [])
        if info.get("is_wide"):
            headers = info.get("headers", [])
            self.csv_preview_table.setColumnCount(len(headers))
            self.csv_preview_table.setHorizontalHeaderLabels(headers)
            self.csv_preview_table.setRowCount(len(preview))
            for r_idx, r in enumerate(preview):
                for c_idx, h in enumerate(headers):
                    self.csv_preview_table.setItem(r_idx, c_idx, QTableWidgetItem(str(r.get(h, ""))))
        else:
            self.csv_preview_table.setColumnCount(6)
            self.csv_preview_table.setHorizontalHeaderLabels([
                "Channel", "Seq", "Timestamp (UTC)", "Raw Value", "Eng Value", "Unit"
            ])
            self.csv_preview_table.setRowCount(len(preview))
            for r_idx, r in enumerate(preview):
                self.csv_preview_table.setItem(r_idx, 0, QTableWidgetItem(str(r.get("channel_id", ""))))
                self.csv_preview_table.setItem(r_idx, 1, QTableWidgetItem(str(r.get("sequence_number", ""))))
                self.csv_preview_table.setItem(r_idx, 2, QTableWidgetItem(str(r.get("source_timestamp", ""))))
                self.csv_preview_table.setItem(r_idx, 3, QTableWidgetItem(str(r.get("raw_value", ""))))
                self.csv_preview_table.setItem(r_idx, 4, QTableWidgetItem(str(r.get("engineering_value", ""))))
                self.csv_preview_table.setItem(r_idx, 5, QTableWidgetItem(str(r.get("engineering_unit", ""))))

    def _on_activate_csv_source(self) -> None:
        """Instantiates CsvReplaySource, preserves archival copy, and configures coordinator to stream from CSV."""
        path_str = self.csv_path_input.text().strip()
        if not path_str or not Path(path_str).exists():
            self.lbl_active_source_status.setText("Error: Select a valid CSV file first")
            self.lbl_active_source_status.setStyleSheet("color: #ef4444; font-size: 11px; font-weight: 700;")
            return

        wiz = self._get_wizard_overrides_for_path(path_str)
        delim = self.combo_delimiter.currentData() or ","
        enc = self.combo_encoding.currentText()
        tz_choice = self.combo_tz.currentText()
        tz_sel = datetime.now().astimezone().tzinfo if tz_choice == "Local" else timezone.utc
        is_syn = self.chk_is_synthetic.isChecked()
        alias_map = wiz.get("alias_map") or (self.combo_alias_profile.currentData() if hasattr(self, "combo_alias_profile") else None)

        try:
            mtime_ns = Path(path_str).stat().st_mtime_ns
        except OSError:
            mtime_ns = 0
        cache_key = (path_str, mtime_ns, delim, enc, tz_choice, str(alias_map or ""))
        if getattr(self, "_last_inspect_key", None) == cache_key and getattr(self, "_last_inspect_info", None) is not None:
            info = self._last_inspect_info
        else:
            info = CsvReplaySource.inspect_csv(
                path_str,
                max_preview=1,
                delimiter=delim,
                encoding=enc,
                default_timezone=tz_sel,
                column_mapping=alias_map,
                format_profile=wiz.get("format_profile"),
            )
            self._last_inspect_key = cache_key
            self._last_inspect_info = info
        if not info.get("valid"):
            err = info.get("error", "CSV file failed integrity check")
            self._active_csv_source = None
            self.lbl_active_source_status.setText(f"✕ Rejected: {err}")
            self.lbl_active_source_status.setStyleSheet("color: #ef4444; font-size: 11px; font-weight: 700;")
            self._on_inspect_csv()
            return

        try:
            if self._active_csv_source is not None:
                try:
                    self._active_csv_source.disconnect()
                except Exception:
                    pass
                self._active_csv_source = None
            spd = float(self.combo_speed.currentData() or 1.0)
            csv_source = CsvReplaySource(
                path_str,
                playback_speed=spd,
                delimiter=delim,
                encoding=enc,
                default_timezone=tz_sel,
                column_mapping=alias_map,
                is_synthetic=is_syn,
                format_profile=wiz.get("format_profile"),
                units_override=wiz.get("units_override"),
                ignored_columns=wiz.get("ignored_columns"),
            )
            if not csv_source.connect():
                reason = csv_source.last_error or "CSV file failed connection/parsing"
                self._active_csv_source = None
                self.lbl_active_source_status.setText(f"✕ Rejected: {reason}")
                self.lbl_active_source_status.setStyleSheet("color: #ef4444; font-size: 11px; font-weight: 700;")
                return
            if self.coordinator:
                from astro_test.contracts.run import RunState
                if getattr(self.coordinator, "_active_run", None) and self.coordinator._active_run.status == RunState.RUNNING:
                    self.coordinator.stop_run()
                self.coordinator.set_acquisition_source(csv_source)
                self._active_csv_source = csv_source
                file_name = Path(path_str).name
                syn_label = "Synthetic" if is_syn else "Physical/Imported"
                self.lbl_active_source_status.setText(f"● Active: CsvReplaySource ({file_name} • {syn_label})")
                self.lbl_active_source_status.setStyleSheet("color: #ffb829; font-size: 11px; font-weight: 700; padding-left: 8px;")
                # Switch dropdown selection to CSV
                self.source_selector.blockSignals(True)
                self.source_selector.setCurrentIndex(1)
                self.source_selector.blockSignals(False)
                logger.info("Activated CSV replay source for next runs: %s", file_name)
        except Exception as exc:
            logger.error("Failed to activate CSV replay source: %s", exc)
            self.lbl_active_source_status.setText(f"Activation Failed: {exc}")
            self.lbl_active_source_status.setStyleSheet("color: #ef4444; font-size: 11px; font-weight: 700;")

    def _load_hotfire_preset(self) -> None:
        """Loads verified nominal hot-fire sample dataset with one click."""
        p = resolve_resource_path("sample_data/hotfire_test_sample.csv")
        if p.exists():
            self.csv_path_input.setText(str(p.resolve()))
            self._on_inspect_csv()
            self._on_activate_csv_source()
            self.lbl_active_source_status.setText("● Active: Replay Hot-Fire Nominal (5.0s, 50 Hz)")
            self.lbl_active_source_status.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 700; padding-left: 8px;")

    def _load_alarm_preset(self) -> None:
        """Loads verified alarm stress test dataset with one click."""
        p = resolve_resource_path("sample_data/alarm_stress_test_dataset.csv")
        if p.exists():
            self.csv_path_input.setText(str(p.resolve()))
            self._on_inspect_csv()
            self._on_activate_csv_source()
            self.lbl_active_source_status.setText("● Active: Replay Alarm Stress Test (10.0s, Limits Exceeded)")
            self.lbl_active_source_status.setStyleSheet("color: #f59e0b; font-size: 11px; font-weight: 700; padding-left: 8px;")

    def _load_7phase_preset(self) -> None:
        """Loads verified 7-phase multi-regime hot-fire dataset (Normal->Normal->High->Risky->High->Normal->Normal)."""
        p = resolve_resource_path("sample_data/seven_phase_hotfire_test.csv")
        if p.exists():
            self.csv_path_input.setText(str(p.resolve()))
            self._on_inspect_csv()
            self._on_activate_csv_source()
            self.lbl_active_source_status.setText("● Active: Replay 7-Phase Multi-Regime Test (21.0s, 7 Regimes)")
            self.lbl_active_source_status.setStyleSheet("color: #a855f7; font-size: 11px; font-weight: 700; padding-left: 8px;")

    def _reset_to_simulator(self) -> None:
        """Resets active acquisition back to continuous synthetic simulator."""
        self.source_selector.setCurrentIndex(0)

    def _on_add_manual_record(self) -> None:
        """Adds an annotated ground-truth record, persists to SQLite, and registers for downstream ML."""
        ch_text = self.input_channel.currentText().split()[0]
        units = {"CH-001": "kPa", "CH-002": "°C", "CH-003": "m/s²", "CH-004": "L/min"}
        now_dt = datetime.now(timezone.utc)
        target_run_id = self.combo_target_run.currentData() or "RUN-MANUAL-BENCHMARK"
        seq_num = self.input_seq.value()
        val = self.input_value.value()
        label = self.input_label.currentText()

        rec = {
            "run_id": target_run_id,
            "channel_id": ch_text,
            "sequence_number": seq_num,
            "timestamp": now_dt.isoformat(),
            "value": val,
            "unit": units.get(ch_text, "V"),
            "label": label,
        }
        self._manual_records.append(rec)
        self.input_seq.setValue(seq_num + 1)

        # 1. Update UI Table
        row = self.manual_table.rowCount()
        self.manual_table.insertRow(row)
        self.manual_table.setItem(row, 0, QTableWidgetItem(target_run_id))
        self.manual_table.setItem(row, 1, QTableWidgetItem(rec["channel_id"]))
        self.manual_table.setItem(row, 2, QTableWidgetItem(str(rec["sequence_number"])))
        self.manual_table.setItem(row, 3, QTableWidgetItem(rec["timestamp"]))
        self.manual_table.setItem(row, 4, QTableWidgetItem(f"{rec['value']:.2f}"))
        self.manual_table.setItem(row, 5, QTableWidgetItem(rec["unit"]))
        self.manual_table.setItem(row, 6, QTableWidgetItem(rec["label"]))

        # 2. Persist downstream into SQLite run_annotations for ML evaluation
        persisted_ann = False
        if self.coordinator and hasattr(self.coordinator, "repository"):
            try:
                ann = RunAnnotation(
                    run_id=target_run_id,
                    timestamp=now_dt,
                    relative_time_s=0.0,
                    author="QA_Annotator",
                    annotation_type="GROUND_TRUTH_LABEL",
                    note=f"FAULT:{label}; Channel={ch_text}; Value={val}; Duration=1.0",
                )
                ann_id = self.coordinator.repository.add_annotation(ann)
                persisted_ann = True
                self.lbl_manual_status.setText(
                    f"✓ Persisted ground-truth annotation to run '{target_run_id}' (Annotation ID #{ann_id}). Downstream ML Advisory will use this."
                )
                self.lbl_manual_status.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 600;")
                logger.info("Persisted manual ground-truth annotation #%d for run %s", ann_id, target_run_id)
            except Exception as exc:
                logger.warning("Could not persist ground truth annotation to SQLite: %s", exc)
                self.lbl_manual_status.setText(f"Added to local buffer (DB note: {exc})")
                self.lbl_manual_status.setStyleSheet("color: #f59e0b; font-size: 11px;")

        if not persisted_ann:
            self.lbl_manual_status.setText(f"Added ground-truth record for {ch_text} (local session buffer).")
