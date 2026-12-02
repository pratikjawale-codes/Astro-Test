"""Run Analysis & Spectral Diagnostics View (Stage 7 & Stage 8) + Exploratory ML (Stage 9)."""

import logging
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from astro_test.analytics.signal_analyzer import SignalAnalyzer
from astro_test.contracts.analysis import (
    FFTAnalysisResult,
    RunAnalysisSummary,
    SignalStatisticsResult,
    SpectralAnalysisResult,
)
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.ml import (
    AnomalyScoreRecord,
    MLEvaluationMetrics,
    MLModelConfig,
    MLModelType,
)
from astro_test.ui.views.analysis_worker import AnalysisWorker, load_run_records_by_channel
from astro_test.ui.views.ml_worker import MLEvaluationWorker
from astro_test.ui.widgets.mission_playback_hud import MissionPlaybackHUDWidget

logger = logging.getLogger("astro_test.ui.run_analysis")


class RunAnalysisView(QWidget):
    """
    Post-run mathematical signal analysis and spectral diagnostics dashboard.
    Implements REQ-009: summary statistics (mean, variance, std dev, RMS, peak-to-peak, slope),
    Welch Power Spectral Density (PSD) estimation, and cross-channel Pearson correlation.
    Implements REQ-ML-001 & REQ-ML-002: Exploratory ML anomaly detection (Isolation Forest & Statistical Z-Score).
    """
    __test__ = False  # Prevent pytest from collecting this class as a test

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.coordinator = None
        self._current_summary: RunAnalysisSummary | None = None
        self._current_records: dict[str, list[MeasurementRecord]] = {}
        self._selected_channel = "CH-001"
        self._worker: AnalysisWorker | None = None
        self._ml_worker: MLEvaluationWorker | None = None
        self._current_ml_metrics: MLEvaluationMetrics | None = None
        self._current_ml_predictions: list[AnomalyScoreRecord] = []
        self._is_truncated = False

        self._build_ui()

    def set_coordinator(self, coordinator) -> None:
        """Binds the telemetry coordinator and refreshes available runs."""
        self.coordinator = coordinator
        self.refresh_runs_list()

    def refresh_runs_list(self) -> None:
        """Refreshes test runs dropdown from SQLite repository."""
        current = self.cb_run.currentData()
        self.cb_run.blockSignals(True)
        self.cb_run.clear()

        # Also refresh baseline training run selector for ML
        self.cb_ml_baseline.blockSignals(True)
        self.cb_ml_baseline.clear()
        self.cb_ml_baseline.addItem("(Exploratory Only) Target Run Inliers — No Held-Out Claim", "")

        if self.coordinator and hasattr(self.coordinator, "repository"):
            try:
                runs = self.coordinator.repository.list_runs()
                for r in runs:
                    self.cb_run.addItem(f"{r.run_id} — {r.name}", r.run_id)
                    self.cb_ml_baseline.addItem(f"{r.run_id} — {r.name}", r.run_id)
            except Exception as exc:
                logger.warning("Failed to query runs from repository: %s", exc)

        idx = self.cb_run.findData(current)
        if idx >= 0:
            self.cb_run.setCurrentIndex(idx)
        elif self.cb_run.count() > 0:
            self.cb_run.setCurrentIndex(0)
        self.cb_run.blockSignals(False)
        self.cb_ml_baseline.blockSignals(False)
        self._refresh_channels_for_selected_run()
        self._on_ml_baseline_changed()

        # Refresh ML evaluations table for selected run
        self.refresh_ml_evaluations()

    def _refresh_channels_for_selected_run(self) -> None:
        """Populates cb_channel with the actual channels registered for the selected run."""
        run_id = self.cb_run.currentData()
        if not run_id or not self.coordinator or not hasattr(self.coordinator, "repository"):
            return
        try:
            channels = self.coordinator.repository.get_channels(run_id)
        except Exception as exc:
            logger.debug("Could not query channels for %s: %s", run_id, exc)
            return
        if not channels:
            return
        from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget

        curr = self.cb_channel.currentText()
        ordered = [c.channel_id for c in channels if not BaseWorkspaceWidget._is_metadata_channel(c.channel_id)]
        ordered.extend(c.channel_id for c in channels if BaseWorkspaceWidget._is_metadata_channel(c.channel_id))
        self.cb_channel.blockSignals(True)
        self.cb_channel.clear()
        self.cb_channel.addItems(ordered)
        if curr in ordered:
            self.cb_channel.setCurrentText(curr)
        else:
            self.cb_channel.setCurrentIndex(0)
        self._selected_channel = self.cb_channel.currentText()
        self.cb_channel.blockSignals(False)

    def select_run(self, run_id: str) -> None:
        """Programmatically select a run by its ID."""
        idx = self.cb_run.findData(run_id)
        if idx >= 0:
            self.cb_run.setCurrentIndex(idx)
        self._on_ml_baseline_changed()
        self.refresh_ml_evaluations()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)

        # 1. Header Toolbar
        header_frame = QFrame()
        header_frame.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 8px 12px;")
        h_layout = QHBoxLayout(header_frame)
        h_layout.setContentsMargins(0, 0, 0, 0)

        title_vbox = QVBoxLayout()
        title_vbox.setSpacing(2)
        lbl_title = QLabel("SIGNAL ANALYSIS & EXPLORATORY ANOMALY DETECTION")
        lbl_title.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 700; letter-spacing: 0.8px;")
        lbl_subtitle = QLabel("Post-run mathematical diagnostics: statistics, Welch PSD, cross-correlations, and unsupervised ML anomaly evaluation")
        lbl_subtitle.setStyleSheet("color: #898989; font-size: 11px;")
        title_vbox.addWidget(lbl_title)
        title_vbox.addWidget(lbl_subtitle)
        h_layout.addLayout(title_vbox, 1)

        badge_synthetic = QLabel("SYNTHETIC MONITORING • NO ACTUATION")
        badge_synthetic.setStyleSheet("background-color: rgba(255, 184, 41, 0.10); border: 1px solid #ffb829; color: #ffb829; padding: 4px 8px; border-radius: 1px; font-size: 10.5px; font-weight: 600; font-family: 'Geist Mono', 'Consolas', monospace;")
        h_layout.addWidget(badge_synthetic)
        layout.addWidget(header_frame)

        # 2. Controls Row: Run selector, channel selector, analyze button, export buttons
        controls_layout = QHBoxLayout()
        controls_layout.setSpacing(10)

        controls_layout.addWidget(QLabel("Test Run:"))
        self.cb_run = QComboBox()
        self.cb_run.setMinimumWidth(240)
        self.cb_run.setStyleSheet("background-color: #0d0d0d; color: #ffffff; border: 1px solid rgba(242, 242, 242, 0.20); border-radius: 1px; padding: 4px 8px; font-weight: 600;")
        self.cb_run.currentIndexChanged.connect(self._on_run_selection_changed)
        controls_layout.addWidget(self.cb_run)

        self.btn_analyze = QPushButton("COMPUTE ANALYSIS +")
        self.btn_analyze.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #020203; border: 1px solid #ffb829; border-radius: 1px; padding: 6px 14px; font-weight: 700; font-size: 11px; letter-spacing: 0.4px;
            }
            QPushButton:hover { background-color: #e5a420; border-color: #ffffff; }
            QPushButton:disabled { background-color: rgba(255, 255, 255, 0.05); border: 1px solid rgba(242, 242, 242, 0.10); color: #5e5e5e; }
        """)
        self.btn_analyze.clicked.connect(self.run_analysis)
        controls_layout.addWidget(self.btn_analyze)

        self.btn_open_playback = QPushButton("🎬 REPLAY HUD +")
        self.btn_open_playback.setToolTip("Open Mission Playback Scrubber and Synchronized Event Replay HUD")
        self.btn_open_playback.setStyleSheet("""
            QPushButton {
                background-color: rgba(0, 192, 240, 0.12); color: #00c0f0; border: 1px solid #00c0f0; border-radius: 1px; padding: 6px 14px; font-weight: 700; font-size: 11px;
            }
            QPushButton:hover { background-color: #00c0f0; color: #000000; }
        """)
        self.btn_open_playback.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        controls_layout.addWidget(self.btn_open_playback)

        self.lbl_status = QLabel("Ready")
        self.lbl_status.setStyleSheet("color: #ffb829; font-size: 11px; font-weight: 600; font-family: 'Geist Mono', monospace;")
        controls_layout.addWidget(self.lbl_status)

        controls_layout.addSpacing(15)

        controls_layout.addWidget(QLabel("Channel:"))
        self.cb_channel = QComboBox()
        self.cb_channel.setMinimumWidth(120)
        self.cb_channel.setStyleSheet("background-color: #0d0d0d; color: #ffffff; border: 1px solid rgba(242, 242, 242, 0.20); border-radius: 1px; padding: 4px 8px; font-weight: 600;")
        self.cb_channel.addItems(["CH-001", "CH-002", "CH-003", "CH-004"])
        self.cb_channel.currentIndexChanged.connect(self._on_channel_changed)
        controls_layout.addWidget(self.cb_channel)

        controls_layout.addStretch(1)

        self.btn_export_csv = QPushButton("EXPORT CSV +")
        self.btn_export_csv.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05); color: #ededed; border: 1px solid rgba(242, 242, 242, 0.25); border-radius: 1px; padding: 6px 12px; font-weight: 600; font-size: 11px;
            }
            QPushButton:hover { background-color: rgba(255, 255, 255, 0.12); border-color: #ffffff; color: #ffffff; }
        """)
        self.btn_export_csv.clicked.connect(self._on_export_csv_clicked)
        controls_layout.addWidget(self.btn_export_csv)

        self.btn_export_json = QPushButton("EXPORT JSON +")
        self.btn_export_json.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05); color: #ededed; border: 1px solid rgba(242, 242, 242, 0.25); border-radius: 1px; padding: 6px 12px; font-weight: 600; font-size: 11px;
            }
            QPushButton:hover { background-color: rgba(255, 255, 255, 0.12); border-color: #ffffff; color: #ffffff; }
        """)
        self.btn_export_json.clicked.connect(self._on_export_json_clicked)
        controls_layout.addWidget(self.btn_export_json)

        layout.addLayout(controls_layout)

        # 3. Main Tabs: Signal & Spectral Diagnostics vs Exploratory ML
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid rgba(242, 242, 242, 0.18);
                background-color: #020203;
                border-radius: 1px;
            }
            QTabBar::tab {
                background-color: #0d0d0d;
                color: #898989;
                padding: 8px 18px;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-bottom: 2px solid transparent;
                border-radius: 1px;
                font-weight: 600;
                font-size: 11px;
                text-transform: uppercase;
                letter-spacing: 0.5px;
                margin-right: 2px;
            }
            QTabBar::tab:selected {
                background-color: #141414;
                color: #ffb829;
                border-bottom: 2px solid #ffb829;
                font-weight: 700;
            }
            QTabBar::tab:hover:!selected {
                background-color: #1a1a1a;
                color: #ffffff;
            }
        """)

        # Tab 1: Signal & Spectral Diagnostics
        tab_signal = QWidget()
        self._build_signal_tab(tab_signal)
        self.tabs.addTab(tab_signal, "Signal & Spectral Diagnostics")

        # Tab 2: Exploratory ML Anomaly Detection (Stage 9)
        tab_ml = QWidget()
        self._build_ml_tab(tab_ml)
        self.tabs.addTab(tab_ml, "Exploratory ML Anomaly Detection")

        # Tab 3: Mission Playback Scrubber & Event Replay HUD (Stage 8)
        self.tab_playback = MissionPlaybackHUDWidget()
        self.tabs.addTab(self.tab_playback, "🎬 Mission Playback & Event Scrubber HUD")

        layout.addWidget(self.tabs, 1)

    def _build_signal_tab(self, parent: QWidget) -> None:
        """Constructs Tab 1: Signal Statistics, PSD Spectrum, and Correlation Matrix."""
        sig_layout = QVBoxLayout(parent)
        sig_layout.setContentsMargins(10, 10, 10, 10)
        sig_layout.setSpacing(10)

        # Spectral Configuration Controls
        config_frame = QFrame()
        config_frame.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px;")
        config_layout = QHBoxLayout(config_frame)
        config_layout.setContentsMargins(6, 4, 6, 4)
        config_layout.setSpacing(12)

        config_layout.addWidget(QLabel("Spectrum:"))
        self.cb_spectrum_type = QComboBox()
        self.cb_spectrum_type.addItems(["Welch PSD (Power Spectral Density)", "FFT Amplitude Spectrum"])
        self.cb_spectrum_type.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        self.cb_spectrum_type.currentIndexChanged.connect(self._on_spectrum_type_changed)
        config_layout.addWidget(self.cb_spectrum_type)

        config_layout.addWidget(QLabel("Window:"))
        self.cb_window = QComboBox()
        self.cb_window.addItems(["hann", "hamming", "boxcar", "blackman", "flattop"])
        self.cb_window.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        config_layout.addWidget(self.cb_window)

        config_layout.addWidget(QLabel("Segment (nperseg):"))
        self.cb_nperseg = QComboBox()
        self.cb_nperseg.addItems(["64", "128", "256", "512", "1024"])
        self.cb_nperseg.setCurrentText("256")
        self.cb_nperseg.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        config_layout.addWidget(self.cb_nperseg)

        config_layout.addWidget(QLabel("Overlap:"))
        self.cb_overlap = QComboBox()
        self.cb_overlap.addItems(["0%", "25%", "50%", "75%"])
        self.cb_overlap.setCurrentText("50%")
        self.cb_overlap.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        config_layout.addWidget(self.cb_overlap)

        self.chk_filter_invalid = QCheckBox("Filter Defective Samples")
        self.chk_filter_invalid.setChecked(True)
        self.chk_filter_invalid.setStyleSheet("color: #ffb829; font-weight: 600;")
        config_layout.addWidget(self.chk_filter_invalid)

        self.chk_canonical_si = QCheckBox("Canonical SI (Pa, K, m/s²)")
        self.chk_canonical_si.setChecked(False)
        self.chk_canonical_si.setStyleSheet("color: #00c0f0; font-weight: 600;")
        config_layout.addWidget(self.chk_canonical_si)

        config_layout.addWidget(QLabel("Sample Limit:"))
        self.cb_sample_limit = QComboBox()
        self.cb_sample_limit.addItems(["Full Run (Unlimited)", "10,000 max", "50,000 max"])
        self.cb_sample_limit.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        config_layout.addWidget(self.cb_sample_limit)

        config_layout.addStretch(1)
        sig_layout.addWidget(config_frame)

        # Metric Summary Cards
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)
        self.card_mean = self._create_metric_card("MEAN (x_bar)", "—", "#00c0f0", "Central tendency level")
        self.card_std = self._create_metric_card("STD DEV (s)", "—", "#e5bca3", "Sample dispersion")
        self.card_rms = self._create_metric_card("RMS (x_rms)", "—", "#ffb829", "Effective signal power")
        self.card_pk_to_pk = self._create_metric_card("PEAK-TO-PEAK", "—", "#f59e0b", "Max - Min excursion")
        self.card_slope = self._create_metric_card("SLOPE (dx/dt)", "—", "#10b981", "Linear rate of change")
        self.card_rate = self._create_metric_card("SAMPLING RATE", "—", "#898989", "Observed frequency fs")

        cards_layout.addWidget(self.card_mean)
        cards_layout.addWidget(self.card_std)
        cards_layout.addWidget(self.card_rms)
        cards_layout.addWidget(self.card_pk_to_pk)
        cards_layout.addWidget(self.card_slope)
        cards_layout.addWidget(self.card_rate)
        sig_layout.addLayout(cards_layout)

        # Plots Splitter
        plots_splitter = QSplitter(Qt.Orientation.Horizontal)
        plots_splitter.setChildrenCollapsible(False)

        # Time-series Plot
        ts_card = QFrame()
        ts_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px;")
        ts_vbox = QVBoxLayout(ts_card)
        ts_vbox.setContentsMargins(10, 8, 10, 8)
        ts_vbox.setSpacing(6)

        ts_header = QHBoxLayout()
        self.lbl_ts_title = QLabel("TIME-SERIES WAVEFORM")
        self.lbl_ts_title.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 12px; letter-spacing: 0.5px;")
        self.lbl_ts_cursor = QLabel("Cursor: —")
        self.lbl_ts_cursor.setStyleSheet("color: #ffb829; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 11px;")
        ts_header.addWidget(self.lbl_ts_title)
        ts_header.addStretch(1)
        ts_header.addWidget(self.lbl_ts_cursor)
        ts_vbox.addLayout(ts_header)

        self.plot_ts = pg.PlotWidget()
        self.plot_ts.setBackground("#050505")
        self.plot_ts.showGrid(x=True, y=True, alpha=0.25)
        self.plot_ts.setLabel("bottom", "Elapsed Time", units="s")
        self.plot_ts.setLabel("left", "Engineering Value")
        self.curve_ts = self.plot_ts.plot(pen=pg.mkPen(color="#ffb829", width=1.8))
        self.ts_v_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#ffb82980", style=Qt.PenStyle.DashLine))
        self.ts_h_line = pg.InfiniteLine(angle=0, movable=False, pen=pg.mkPen("#ffb82980", style=Qt.PenStyle.DashLine))
        self.plot_ts.addItem(self.ts_v_line, ignoreBounds=True)
        self.plot_ts.addItem(self.ts_h_line, ignoreBounds=True)
        self.plot_ts.scene().sigMouseMoved.connect(self._on_ts_mouse_moved)
        ts_vbox.addWidget(self.plot_ts, 1)
        plots_splitter.addWidget(ts_card)

        # Welch PSD Spectrum Plot
        psd_card = QFrame()
        psd_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px;")
        psd_vbox = QVBoxLayout(psd_card)
        psd_vbox.setContentsMargins(10, 8, 10, 8)
        psd_vbox.setSpacing(6)

        psd_header = QHBoxLayout()
        self.lbl_psd_title = QLabel("POWER SPECTRAL DENSITY (WELCH PSD)")
        self.lbl_psd_title.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 12px; letter-spacing: 0.5px;")
        self.lbl_psd_dominant = QLabel("Dominant Peak: —")
        self.lbl_psd_dominant.setStyleSheet("color: #00c0f0; font-weight: 700; font-size: 11px; font-family: 'Geist Mono', monospace;")
        psd_header.addWidget(self.lbl_psd_title)
        psd_header.addStretch(1)
        psd_header.addWidget(self.lbl_psd_dominant)
        psd_vbox.addLayout(psd_header)

        self.plot_psd = pg.PlotWidget()
        self.plot_psd.setBackground("#050505")
        self.plot_psd.showGrid(x=True, y=True, alpha=0.25)
        self.plot_psd.setLabel("bottom", "Frequency", units="Hz")
        self.plot_psd.setLabel("left", "Spectral Density", units="unit^2/Hz")
        self.curve_psd = self.plot_psd.plot(pen=pg.mkPen(color="#00c0f0", width=1.8))
        self.psd_peak_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#ef4444", width=1.5, style=Qt.PenStyle.DashLine))
        self.plot_psd.addItem(self.psd_peak_line, ignoreBounds=True)
        psd_vbox.addWidget(self.plot_psd, 1)
        plots_splitter.addWidget(psd_card)

        sig_layout.addWidget(plots_splitter, 1)

        # Detailed Tables
        tables_layout = QHBoxLayout()
        tables_layout.setSpacing(10)

        # Stats Table
        table_card = QFrame()
        table_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 6px;")
        t_vbox = QVBoxLayout(table_card)
        t_vbox.setContentsMargins(6, 6, 6, 6)
        t_vbox.setSpacing(6)
        lbl_tbl_title = QLabel("CHANNEL PARAMETERS & ROBUST METRICS")
        lbl_tbl_title.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 11px; letter-spacing: 0.5px;")
        t_vbox.addWidget(lbl_tbl_title)

        self.table_stats = QTableWidget()
        self.table_stats.setColumnCount(4)
        self.table_stats.setHorizontalHeaderLabels(["Metric", "Calculated Value", "Unit", "Mathematical Method / Definition"])
        self.table_stats.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table_stats.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table_stats.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table_stats.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table_stats.verticalHeader().setVisible(False)
        self.table_stats.setStyleSheet("""
            QTableWidget {
                background-color: #060709; color: #ededed; gridline-color: rgba(242, 242, 242, 0.10); border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; font-size: 11px;
            }
            QHeaderView::section {
                background-color: #111111; color: #898989; padding: 5px; border: none; border-bottom: 1px solid rgba(242, 242, 242, 0.15); font-weight: 700;
            }
        """)
        t_vbox.addWidget(self.table_stats)
        tables_layout.addWidget(table_card, 1)

        # Correlation Table
        corr_card = QFrame()
        corr_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 6px;")
        c_vbox = QVBoxLayout(corr_card)
        c_vbox.setContentsMargins(6, 6, 6, 6)
        c_vbox.setSpacing(6)
        lbl_corr_title = QLabel("CROSS-CHANNEL SYNCHRONIZED CORRELATION (PEARSON)")
        lbl_corr_title.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 11px; letter-spacing: 0.5px;")
        c_vbox.addWidget(lbl_corr_title)

        self.table_corr = QTableWidget()
        self.table_corr.setColumnCount(4)
        self.table_corr.setHorizontalHeaderLabels(["Channel A", "Channel B", "Pearson rho", "Relationship Strength"])
        self.table_corr.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table_corr.verticalHeader().setVisible(False)
        self.table_corr.setStyleSheet("""
            QTableWidget {
                background-color: #060709; color: #ededed; gridline-color: rgba(242, 242, 242, 0.10); border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; font-size: 11px;
            }
            QHeaderView::section {
                background-color: #111111; color: #898989; padding: 5px; border: none; border-bottom: 1px solid rgba(242, 242, 242, 0.15); font-weight: 700;
            }
        """)
        c_vbox.addWidget(self.table_corr)
        tables_layout.addWidget(corr_card, 1)

        sig_layout.addLayout(tables_layout)

    def _build_ml_tab(self, parent: QWidget) -> None:
        """Constructs Tab 2: Exploratory ML Anomaly Detection (Stage 9)."""
        ml_layout = QVBoxLayout(parent)
        ml_layout.setContentsMargins(10, 10, 10, 10)
        ml_layout.setSpacing(10)

        # 1. Mandatory Disclaimer Banner (REQ-ML-002)
        disclaimer_frame = QFrame()
        disclaimer_frame.setStyleSheet("background-color: rgba(255, 184, 41, 0.06); border: 1px solid #ffb829; border-radius: 1px; padding: 8px 12px;")
        d_layout = QVBoxLayout(disclaimer_frame)
        d_layout.setContentsMargins(0, 0, 0, 0)
        d_layout.setSpacing(2)

        lbl_disc_title = QLabel("ADVISORY EXPLORATORY DETECTION ONLY")
        lbl_disc_title.setStyleSheet("color: #ffb829; font-weight: 800; font-size: 11px; letter-spacing: 0.6px;")
        lbl_disc_body = QLabel(
            "Machine learning anomaly scores and predictions are exploratory decision-support indicators. "
            "They do NOT represent probability of physical component failure, structural damage, or safety shutdown authority. "
            "All decisions remain subject to deterministic rules and qualified human engineering review."
        )
        lbl_disc_body.setStyleSheet("color: #e5bca3; font-size: 10px; line-height: 1.4;")
        lbl_disc_body.setWordWrap(True)
        d_layout.addWidget(lbl_disc_title)
        d_layout.addWidget(lbl_disc_body)
        ml_layout.addWidget(disclaimer_frame)

        # 2. ML Parameter Controls Row
        ml_ctrl_frame = QFrame()
        ml_ctrl_frame.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px;")
        ctrl_layout = QHBoxLayout(ml_ctrl_frame)
        ctrl_layout.setContentsMargins(6, 4, 6, 4)
        ctrl_layout.setSpacing(10)

        ctrl_layout.addWidget(QLabel("Baseline Run:"))
        self.cb_ml_baseline = QComboBox()
        self.cb_ml_baseline.setMinimumWidth(220)
        self.cb_ml_baseline.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        self.cb_ml_baseline.addItem("(Exploratory Only) Target Run Inliers — No Held-Out Claim", "")
        self.cb_ml_baseline.currentIndexChanged.connect(self._on_ml_baseline_changed)
        ctrl_layout.addWidget(self.cb_ml_baseline)

        self.lbl_ml_baseline_badge = QLabel("BASELINE: (EXPLORATORY ONLY) — NO HELD-OUT CLAIM")
        self.lbl_ml_baseline_badge.setStyleSheet("color: #ffb829; font-size: 10px; font-weight: 700; padding: 2px 6px; background-color: rgba(255, 184, 41, 0.12); border-radius: 1px; border: 1px solid #ffb829;")
        ctrl_layout.addWidget(self.lbl_ml_baseline_badge)

        ctrl_layout.addWidget(QLabel("Model:"))
        self.cb_ml_model_type = QComboBox()
        self.cb_ml_model_type.addItems(["Isolation Forest (Unsupervised)", "Statistical Rolling Z-Score"])
        self.cb_ml_model_type.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        ctrl_layout.addWidget(self.cb_ml_model_type)

        ctrl_layout.addWidget(QLabel("Window (W):"))
        self.spn_ml_window = QSpinBox()
        self.spn_ml_window.setRange(3, 500)
        self.spn_ml_window.setValue(20)
        self.spn_ml_window.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        ctrl_layout.addWidget(self.spn_ml_window)

        ctrl_layout.addWidget(QLabel("Contamination:"))
        self.spn_ml_contamination = QDoubleSpinBox()
        self.spn_ml_contamination.setDecimals(3)
        self.spn_ml_contamination.setRange(0.001, 0.50)
        self.spn_ml_contamination.setSingleStep(0.005)
        self.spn_ml_contamination.setValue(0.005)
        self.spn_ml_contamination.setToolTip(
            "Expected outlier fraction (default 0.005). Lowering reduces clean-run false alarms at the cost of lower recall on subtle faults."
        )
        self.spn_ml_contamination.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 2px 6px;")
        ctrl_layout.addWidget(self.spn_ml_contamination)

        self.btn_run_ml = QPushButton("RUN ML EVALUATION +")
        self.btn_run_ml.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #020203; border: 1px solid #ffb829; border-radius: 1px; padding: 6px 14px; font-weight: 700; font-size: 11px; letter-spacing: 0.4px;
            }
            QPushButton:hover { background-color: #e5a420; border-color: #ffffff; }
            QPushButton:disabled { background-color: rgba(255, 255, 255, 0.05); border: 1px solid rgba(242, 242, 242, 0.10); color: #5e5e5e; }
        """)
        self.btn_run_ml.clicked.connect(self.run_ml_evaluation)
        ctrl_layout.addWidget(self.btn_run_ml)

        self.lbl_ml_status = QLabel("Ready")
        self.lbl_ml_status.setStyleSheet("color: #ffb829; font-size: 11px; font-weight: 600; font-family: 'Geist Mono', monospace;")
        ctrl_layout.addWidget(self.lbl_ml_status)
        ctrl_layout.addStretch(1)
        ml_layout.addWidget(ml_ctrl_frame)

        # Acceptance Gate Banner Frame
        gate_frame = QFrame()
        gate_frame.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px;")
        gate_layout = QHBoxLayout(gate_frame)
        gate_layout.setContentsMargins(6, 4, 6, 4)
        self.lbl_ml_gate_status = QLabel("HELD-OUT ACCEPTANCE GATE: AWAITING EVALUATION")
        self.lbl_ml_gate_status.setStyleSheet("color: #898989; font-size: 11px; font-weight: 600; padding: 2px 6px; font-family: 'Geist Mono', monospace;")
        gate_layout.addWidget(self.lbl_ml_gate_status)
        gate_layout.addStretch(1)
        ml_layout.addWidget(gate_frame)

        # 3. Metric Summary Cards
        ml_cards_layout = QHBoxLayout()
        ml_cards_layout.setSpacing(10)
        self.card_ml_precision = self._create_metric_card("PRECISION (TP / [TP+FP])", "—", "#10b981", "Fraction of predicted anomalies that are real faults")
        self.card_ml_recall = self._create_metric_card("RECALL (TP / [TP+FN])", "—", "#00c0f0", "Fraction of ground-truth faults detected")
        self.card_ml_f1 = self._create_metric_card("F1-SCORE", "—", "#e5bca3", "Harmonic mean of precision and recall")
        self.card_ml_delay = self._create_metric_card("DETECTION DELAY", "—", "#ffb829", "Time elapsed from fault onset to first detection")
        self.card_ml_far = self._create_metric_card("FALSE ALARM RATE", "—", "#f87171", "False alarms per 1,000 normal samples")
        self.card_ml_detections = self._create_metric_card("CONFUSION MATRIX", "—", "#898989", "TP / FP / FN / TN counts")

        ml_cards_layout.addWidget(self.card_ml_precision)
        ml_cards_layout.addWidget(self.card_ml_recall)
        ml_cards_layout.addWidget(self.card_ml_f1)
        ml_cards_layout.addWidget(self.card_ml_delay)
        ml_cards_layout.addWidget(self.card_ml_far)
        ml_cards_layout.addWidget(self.card_ml_detections)
        ml_layout.addLayout(ml_cards_layout)

        # 4. Plots Splitter (Waveform with Anomaly Overlays & Continuous Anomaly Scores)
        ml_plots_splitter = QSplitter(Qt.Orientation.Horizontal)
        ml_plots_splitter.setChildrenCollapsible(False)

        # 4A. Signal Waveform + Anomaly Scatter Plot
        wf_card = QFrame()
        wf_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px;")
        wf_vbox = QVBoxLayout(wf_card)
        wf_vbox.setContentsMargins(10, 8, 10, 8)
        wf_vbox.setSpacing(6)

        wf_header = QHBoxLayout()
        self.lbl_ml_wf_title = QLabel("SIGNAL WAVEFORM & ANOMALY DETECTIONS")
        self.lbl_ml_wf_title.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 12px; letter-spacing: 0.5px;")
        wf_header.addWidget(self.lbl_ml_wf_title)
        wf_header.addStretch(1)
        wf_vbox.addLayout(wf_header)

        self.plot_ml_signal = pg.PlotWidget()
        self.plot_ml_signal.setBackground("#050505")
        self.plot_ml_signal.showGrid(x=True, y=True, alpha=0.25)
        self.plot_ml_signal.setLabel("bottom", "Elapsed Time", units="s")
        self.plot_ml_signal.setLabel("left", "Engineering Value")
        self.curve_ml_signal = self.plot_ml_signal.plot(pen=pg.mkPen(color="#00c0f0", width=1.8))
        self.scatter_ml_anomalies = pg.ScatterPlotItem(
            size=9, pen=pg.mkPen("#ef4444", width=1.5), brush=pg.mkBrush(239, 68, 68, 220), symbol="o"
        )
        self.plot_ml_signal.addItem(self.scatter_ml_anomalies)
        wf_vbox.addWidget(self.plot_ml_signal, 1)
        ml_plots_splitter.addWidget(wf_card)

        # 4B. Anomaly Scores Plot
        score_card = QFrame()
        score_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px;")
        sc_vbox = QVBoxLayout(score_card)
        sc_vbox.setContentsMargins(10, 8, 10, 8)
        sc_vbox.setSpacing(6)

        sc_header = QHBoxLayout()
        self.lbl_ml_score_title = QLabel("CONTINUOUS ANOMALY SCORE [0.0 - 1.0]")
        self.lbl_ml_score_title.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 12px; letter-spacing: 0.5px;")
        sc_header.addWidget(self.lbl_ml_score_title)
        sc_header.addStretch(1)
        sc_vbox.addLayout(sc_header)

        self.plot_ml_scores = pg.PlotWidget()
        self.plot_ml_scores.setBackground("#050505")
        self.plot_ml_scores.showGrid(x=True, y=True, alpha=0.25)
        self.plot_ml_scores.setLabel("bottom", "Elapsed Time", units="s")
        self.plot_ml_scores.setLabel("left", "Anomaly Confidence", units="norm")
        self.plot_ml_scores.setYRange(0.0, 1.05)
        self.curve_ml_scores = self.plot_ml_scores.plot(pen=pg.mkPen(color="#ffb829", width=1.8))
        self.line_ml_thresh = pg.InfiniteLine(angle=0, movable=False, pen=pg.mkPen("#ef4444", style=Qt.PenStyle.DashLine, width=1.5))
        self.line_ml_thresh.setValue(0.5)
        self.plot_ml_scores.addItem(self.line_ml_thresh)
        sc_vbox.addWidget(self.plot_ml_scores, 1)
        ml_plots_splitter.addWidget(score_card)

        ml_layout.addWidget(ml_plots_splitter, 1)

        # 5. History Table of ML Evaluations
        eval_tbl_card = QFrame()
        eval_tbl_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 6px;")
        et_vbox = QVBoxLayout(eval_tbl_card)
        et_vbox.setContentsMargins(6, 6, 6, 6)
        et_vbox.setSpacing(6)
        lbl_et_title = QLabel("ARCHIVED ML EVALUATIONS FOR RUN (SQLITE REPOSITORY)")
        lbl_et_title.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 11px; letter-spacing: 0.5px;")
        et_vbox.addWidget(lbl_et_title)

        self.table_ml_evaluations = QTableWidget()
        self.table_ml_evaluations.setColumnCount(14)
        self.table_ml_evaluations.setHorizontalHeaderLabels([
            "Evaluation Time", "Model", "Channel", "Held-Out Gate", "Baseline Source",
            "GT Provenance", "Samples", "GT Faults", "Predicted", "Precision", "Recall", "F1-Score", "Delay (s)", "FAR / 1k"
        ])
        self.table_ml_evaluations.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table_ml_evaluations.verticalHeader().setVisible(False)
        self.table_ml_evaluations.setStyleSheet("""
            QTableWidget {
                background-color: #060709; color: #ededed; gridline-color: rgba(242, 242, 242, 0.10); border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; font-size: 11px;
            }
            QHeaderView::section {
                background-color: #111111; color: #898989; padding: 5px; border: none; border-bottom: 1px solid rgba(242, 242, 242, 0.15); font-weight: 700;
            }
        """)
        et_vbox.addWidget(self.table_ml_evaluations)
        ml_layout.addWidget(eval_tbl_card)

    def _create_metric_card(self, title: str, init_val: str, accent_color: str, tooltip: str) -> QFrame:
        card = QFrame()
        card.setToolTip(tooltip)
        card.setStyleSheet(f"""
            QFrame {{
                background-color: #111111;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-top: 2px solid {accent_color};
                border-radius: 1px;
                padding: 8px 10px;
            }}
        """)
        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(2)

        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("color: #898989; font-size: 10px; font-weight: 700; letter-spacing: 0.5px;")
        lbl_v = QLabel(init_val)
        lbl_v.setStyleSheet(f"color: {accent_color}; font-size: 16px; font-weight: 800; font-family: 'Geist Mono', 'Consolas', monospace;")
        card.lbl_val = lbl_v  # Store handle for updating
        vbox.addWidget(lbl_t)
        vbox.addWidget(lbl_v)
        return card

    def select_channel(self, channel_id: str) -> None:
        """Programmatically select a channel by its ID."""
        idx = self.cb_channel.findText(channel_id)
        if idx >= 0:
            self.cb_channel.setCurrentIndex(idx)

    def run_analysis(self, sync: bool = False) -> RunAnalysisSummary | None:
        """
        Executes complete signal analysis for the selected test run across all channels.
        By default, runs asynchronously via AnalysisWorker on a dedicated background thread (REQ-009).
        If sync=True, executes synchronously (useful for deterministic headless testing).
        """
        if not self.coordinator or not hasattr(self.coordinator, "repository"):
            QMessageBox.warning(self, "No Connection", "Coordinator repository not available.")
            return None

        if self.cb_run.count() == 0:
            QMessageBox.information(self, "No Runs", "No test runs found in the repository.")
            return None

        run_id = self.cb_run.currentData()
        if not run_id:
            return None

        # Parse settings from UI controls
        window = self.cb_window.currentText()
        nperseg = int(self.cb_nperseg.currentText())
        overlap_str = self.cb_overlap.currentText().replace("%", "")
        overlap_ratio = float(overlap_str) / 100.0
        filter_invalid = self.chk_filter_invalid.isChecked()
        use_canonical_si = self.chk_canonical_si.isChecked()

        limit_text = self.cb_sample_limit.currentText()
        if "10,000" in limit_text:
            sample_limit = 10000
        elif "50,000" in limit_text:
            sample_limit = 50000
        else:
            sample_limit = None

        stream_dirs = (
            [Path(self.coordinator.stream_output_dir)]
            if hasattr(self.coordinator, "stream_output_dir") and self.coordinator.stream_output_dir
            else None
        )

        if sync:
            channels_map = getattr(self.coordinator, "channels", {})
            fallback_cids = list(channels_map.keys()) if channels_map else None
            records_by_channel, is_truncated = load_run_records_by_channel(
                repository=self.coordinator.repository,
                run_id=run_id,
                fallback_channel_ids=fallback_cids,
                sample_limit=sample_limit,
                stream_dirs=stream_dirs,
            )

            if not records_by_channel:
                QMessageBox.information(
                    self,
                    "No Data",
                    f"No measurement records found in database for run '{run_id}'.",
                )
                return None

            summary = SignalAnalyzer.analyze_run(
                records_by_channel=records_by_channel,
                run_id=run_id,
                nperseg=nperseg,
                window=window,
                overlap_ratio=overlap_ratio,
                fft_window=window,
                filter_invalid=filter_invalid,
                is_truncated=is_truncated,
                use_canonical_si=use_canonical_si,
            )

            try:
                self.coordinator.repository.save_analysis_summary(summary)
            except Exception as exc:
                logger.warning("Could not persist analysis summary to DB: %s", exc)

            self._on_analysis_finished(summary, records_by_channel, is_truncated)
            return summary

        # Asynchronous background thread execution: ZERO database I/O on UI thread
        self.btn_analyze.setEnabled(False)
        self.lbl_status.setText(f"Starting background analysis for {run_id}...")

        self._worker = AnalysisWorker(
            repository=self.coordinator.repository,
            run_id=run_id,
            channel_ids=None,
            nperseg=nperseg,
            window=window,
            overlap_ratio=overlap_ratio,
            fft_window=window,
            filter_invalid=filter_invalid,
            sample_limit=sample_limit,
            use_canonical_si=use_canonical_si,
            stream_dirs=stream_dirs,
            parent=self,
        )
        self._worker.progress.connect(self._on_analysis_progress)
        self._worker.finished_analysis.connect(self._on_analysis_finished)
        self._worker.failed_analysis.connect(self._on_analysis_failed)
        self._worker.start()
        return None

    def _on_analysis_progress(self, message: str, percent: int) -> None:
        self.lbl_status.setText(f"{message} ({percent}%)")

    def _on_analysis_finished(self, summary: RunAnalysisSummary, records_by_channel: dict, is_truncated: bool) -> None:
        self._current_summary = summary
        self._current_records = records_by_channel
        self._is_truncated = is_truncated
        self.btn_analyze.setEnabled(True)

        # Dynamically refresh cb_channel with actual channels from the analyzed run
        if records_by_channel:
            active_channels = list(records_by_channel.keys())
            curr_ch = self.cb_channel.currentText()
            self.cb_channel.blockSignals(True)
            self.cb_channel.clear()
            self.cb_channel.addItems(active_channels)
            if curr_ch in active_channels:
                self.cb_channel.setCurrentText(curr_ch)
            else:
                self.cb_channel.setCurrentIndex(0)
            self._selected_channel = self.cb_channel.currentText()
            self.cb_channel.blockSignals(False)

        if is_truncated:
            self.lbl_status.setText("Analysis complete (Note: truncated by query limit).")
        else:
            self.lbl_status.setText("Analysis completed successfully.")
        self._render_channel_display()
        self._render_correlation_table()
        if hasattr(self, "tab_playback") and self.tab_playback and records_by_channel:
            run_id = self.cb_run.currentData() or "RUN-ANALYZED"
            self.tab_playback.set_run_data(run_id, records_by_channel)

    def _on_analysis_failed(self, error_message: str) -> None:
        self.btn_analyze.setEnabled(True)
        self.lbl_status.setText(f"Analysis failed: {error_message}")
        QMessageBox.critical(self, "Analysis Error", f"Failed to compute signal analysis:\n{error_message}")

    def _on_channel_changed(self) -> None:
        self._selected_channel = self.cb_channel.currentText()
        if self._current_summary:
            self._render_channel_display()

    def _on_spectrum_type_changed(self) -> None:
        if self._current_summary:
            self._render_spectral_plot()

    def _render_spectral_plot(self) -> None:
        """Renders either Welch PSD or FFT Amplitude Spectrum depending on cb_spectrum_type."""
        if not self._current_summary:
            self.curve_psd.clear()
            self.lbl_psd_dominant.setText("Dominant Peak: —")
            return

        cid = self._selected_channel
        stats = self._current_summary.channel_stats.get(cid)
        unit = stats.engineering_unit if stats else ""

        is_fft = "FFT" in self.cb_spectrum_type.currentText()
        if is_fft:
            fft: FFTAnalysisResult | None = self._current_summary.fft_results.get(cid)
            if fft and len(fft.frequencies) > 0:
                self.lbl_psd_title.setText(f"FFT AMPLITUDE SPECTRUM ({fft.window.upper()})")
                self.plot_psd.setLabel("left", "Amplitude", units=unit)
                freq_arr = np.array(fft.frequencies, dtype=np.float64)
                amp_arr = np.array(fft.amplitudes, dtype=np.float64)
                self.curve_psd.setData(freq_arr, amp_arr)
                self.psd_peak_line.setValue(fft.peak_frequency_hz)
                self.lbl_psd_dominant.setText(f"FFT Peak: {fft.peak_frequency_hz:.2f} Hz (Amp: {fft.peak_amplitude:.4f} {unit})")
                self.plot_psd.autoRange()
            else:
                self.curve_psd.clear()
                self.lbl_psd_dominant.setText("FFT Peak: —")
        else:
            psd: SpectralAnalysisResult | None = self._current_summary.spectral_results.get(cid)
            if psd and len(psd.frequencies) > 0:
                self.lbl_psd_title.setText(f"POWER SPECTRAL DENSITY ({psd.window.upper()} • NPERSEG={psd.nperseg})")
                self.plot_psd.setLabel("left", "Spectral Density", units=f"{unit}^2/Hz")
                freq_arr = np.array(psd.frequencies, dtype=np.float64)
                psd_arr = np.array(psd.psd, dtype=np.float64)
                self.curve_psd.setData(freq_arr, psd_arr)
                self.psd_peak_line.setValue(psd.peak_frequency_hz)
                self.lbl_psd_dominant.setText(f"Welch Peak: {psd.peak_frequency_hz:.2f} Hz ({psd.peak_power:.2e} {unit}²/Hz)")
                self.plot_psd.autoRange()
            else:
                self.curve_psd.clear()
                self.lbl_psd_dominant.setText("Welch Peak: —")

    def _render_channel_display(self) -> None:
        """Renders metrics cards, detailed stats table, time-series plot, and PSD plot for active channel."""
        cid = self._selected_channel
        stats: SignalStatisticsResult | None = self._current_summary.channel_stats.get(cid) if self._current_summary else None
        records = self._current_records.get(cid, [])

        if not stats:
            self.card_mean.lbl_val.setText("—")
            self.card_std.lbl_val.setText("—")
            self.card_rms.lbl_val.setText("—")
            self.card_pk_to_pk.lbl_val.setText("—")
            self.card_slope.lbl_val.setText("—")
            self.card_rate.lbl_val.setText("—")
            self.table_stats.setRowCount(0)
            self.curve_ts.clear()
            self.curve_psd.clear()
            self.lbl_psd_dominant.setText("Dominant Peak: —")
            return

        unit = stats.engineering_unit

        # 1. Update metric cards
        self.card_mean.lbl_val.setText(f"{stats.mean:.2f} {unit}")
        self.card_std.lbl_val.setText(f"{stats.std_dev:.2f} {unit}")
        self.card_rms.lbl_val.setText(f"{stats.rms:.2f} {unit}")
        self.card_pk_to_pk.lbl_val.setText(f"{stats.peak_to_peak:.2f} {unit}")
        self.card_slope.lbl_val.setText(f"{stats.slope:+.2f} {unit}/s")
        fs_rate_str = f"{stats.sampling_rate_hz:.1f} Hz" if stats.sampling_rate_hz is not None else "N/A"
        self.card_rate.lbl_val.setText(f"{fs_rate_str} (N={stats.sample_count})")

        # 2. Update Detailed Stats Table
        trunc_str = "TRUNCATED (Query limit reached)" if stats.is_truncated else "COMPLETE (Full run analyzed)"
        fs_detail = f"{stats.sampling_rate_hz:.2f}" if stats.sampling_rate_hz is not None else "N/A"
        fs_unit = "Hz" if stats.sampling_rate_hz is not None else "—"
        rows_data = [
            ("Valid Sample Count (N)", f"{stats.sample_count}", "samples", "Total discrete valid measurements"),
            ("Total Records Extracted", f"{stats.total_records}", "records", "Raw database records fetched"),
            ("Defective / Excluded", f"{stats.invalid_sample_count}", "samples", "Samples excluded by quality filter"),
            ("Dataset Completeness", trunc_str, "status", "Whether query limit truncated the run"),
            ("Observed Sampling Rate (fs)", fs_detail, fs_unit, "fs = (N - 1) / Delta_t observed rate"),
            ("Arithmetic Mean (x_bar)", f"{stats.mean:.4f}", unit, "sum(x_i) / N central tendency"),
            ("Sample Variance (s^2)", f"{stats.variance:.4f}", f"{unit}^2", "sum(x_i - x_bar)^2 / (N - 1) dispersion"),
            ("Standard Deviation (s)", f"{stats.std_dev:.4f}", unit, "sqrt(s^2) spread"),
            ("Root Mean Square (RMS)", f"{stats.rms:.4f}", unit, "sqrt(sum(x_i^2) / N) effective signal energy"),
            ("Minimum Value", f"{stats.min_value:.4f}", unit, "min(x) lowest observed excursion"),
            ("Maximum Value", f"{stats.max_value:.4f}", unit, "max(x) highest observed excursion"),
            ("Peak-to-Peak Range", f"{stats.peak_to_peak:.4f}", unit, "max(x) - min(x) extreme span"),
            ("Linear Slope (dx/dt)", f"{stats.slope:+.4f}", f"{unit}/s", "Linear regression rate of change"),
            ("Median (50th percentile)", f"{stats.median:.4f}", unit, "Robust outlier-insensitive median"),
            ("Median Absolute Deviation (MAD)", f"{stats.mad:.4f}", unit, "median(|x - median(x)|) robust dispersion"),
            ("Analysis Window Duration", f"{stats.duration_seconds:.3f}", "seconds", "t_end - t_start observed duration"),
        ]

        if self._current_summary:
            psd = self._current_summary.spectral_results.get(cid)
            if psd:
                rows_data.append((
                    "Dominant Welch Frequency",
                    f"{psd.peak_frequency_hz:.2f}",
                    "Hz",
                    f"Welch PSD peak: {psd.peak_power:.4e} {unit}^2/Hz (res: {psd.frequency_resolution_hz:.2f} Hz, win: {psd.window})",
                ))
            fft = self._current_summary.fft_results.get(cid)
            if fft:
                rows_data.append((
                    "Dominant FFT Frequency",
                    f"{fft.peak_frequency_hz:.2f}",
                    "Hz",
                    f"FFT amplitude peak: {fft.peak_amplitude:.4f} {unit} (res: {fft.frequency_resolution_hz:.2f} Hz, win: {fft.window})",
                ))

        self.table_stats.setRowCount(len(rows_data))
        for r_idx, (m_label, m_val, m_unit, m_desc) in enumerate(rows_data):
            it0 = QTableWidgetItem(m_label)
            it0.setForeground(Qt.GlobalColor.white)
            it1 = QTableWidgetItem(m_val)
            it1.setForeground(Qt.GlobalColor.cyan)
            it2 = QTableWidgetItem(m_unit)
            it2.setForeground(Qt.GlobalColor.lightGray)
            it3 = QTableWidgetItem(m_desc)
            it3.setForeground(Qt.GlobalColor.gray)
            self.table_stats.setItem(r_idx, 0, it0)
            self.table_stats.setItem(r_idx, 1, it1)
            self.table_stats.setItem(r_idx, 2, it2)
            self.table_stats.setItem(r_idx, 3, it3)

        # 3. Render Time Series Plot
        if records:
            t0 = records[0].source_timestamp
            x_times = np.array([(r.source_timestamp - t0).total_seconds() for r in records], dtype=np.float64)
            y_vals = np.array([r.engineering_value for r in records], dtype=np.float64)
            self.plot_ts.setLabel("left", f"{cid} Value", units=unit)
            self.curve_ts.setData(x_times, y_vals)
            self.plot_ts.autoRange()

        # 4. Render Spectral Plot (Welch PSD or FFT Spectrum)
        self._render_spectral_plot()

    def _render_correlation_table(self) -> None:
        """Renders the pairwise cross-channel correlation matrix table."""
        if not self._current_summary or not self._current_summary.correlations:
            self.table_corr.setRowCount(0)
            return

        corrs = self._current_summary.correlations
        self.table_corr.setRowCount(len(corrs))

        for idx, corr in enumerate(corrs):
            val = corr.correlation_coefficient
            if val >= 0.8:
                strength = "Strong Positive Correlation"
                color = Qt.GlobalColor.green
            elif val >= 0.4:
                strength = "Moderate Positive Correlation"
                color = Qt.GlobalColor.cyan
            elif val <= -0.8:
                strength = "Strong Negative Correlation"
                color = Qt.GlobalColor.red
            elif val <= -0.4:
                strength = "Moderate Negative Correlation"
                color = Qt.GlobalColor.magenta
            else:
                strength = "Weak / Uncorrelated"
                color = Qt.GlobalColor.gray

            it_a = QTableWidgetItem(corr.channel_a)
            it_b = QTableWidgetItem(corr.channel_b)
            it_val = QTableWidgetItem(f"{val:+.4f}")
            it_val.setForeground(color)
            it_strength = QTableWidgetItem(f"{strength} (N={corr.sample_count})")
            it_strength.setForeground(color)

            self.table_corr.setItem(idx, 0, it_a)
            self.table_corr.setItem(idx, 1, it_b)
            self.table_corr.setItem(idx, 2, it_val)
            self.table_corr.setItem(idx, 3, it_strength)

    def _on_ts_mouse_moved(self, pos) -> None:
        """Updates crosshair cursor inspection readout."""
        mouse_point = self.plot_ts.plotItem.vb.mapSceneToView(pos)
        self.ts_v_line.setPos(mouse_point.x())
        self.ts_h_line.setPos(mouse_point.y())
        self.lbl_ts_cursor.setText(f"t={mouse_point.x():.2f}s, y={mouse_point.y():.2f}")

    def _on_run_selection_changed(self) -> None:
        self._refresh_channels_for_selected_run()
        self._on_ml_baseline_changed()
        self.refresh_ml_evaluations()

    def _on_ml_baseline_changed(self) -> None:
        if not hasattr(self, "lbl_ml_baseline_badge") or not hasattr(self, "cb_ml_baseline") or not hasattr(self, "cb_run"):
            return
        eval_run = self.cb_run.currentData()
        base_run = self.cb_ml_baseline.currentData()
        if not base_run or (eval_run and base_run == eval_run):
            self.lbl_ml_baseline_badge.setText("BASELINE: (EXPLORATORY ONLY) — NO HELD-OUT CLAIM")
            self.lbl_ml_baseline_badge.setStyleSheet("color: #f59e0b; font-size: 10px; font-weight: 700; padding: 2px 6px; background-color: #451a03; border-radius: 4px; border: 1px solid #b45309;")
        else:
            self.lbl_ml_baseline_badge.setText("BASELINE: DISTINCT RUN — HELD-OUT ELIGIBLE")
            self.lbl_ml_baseline_badge.setStyleSheet("color: #10b981; font-size: 10px; font-weight: 700; padding: 2px 6px; background-color: #064e3b; border-radius: 4px; border: 1px solid #059669;")

    # -------------------------------------------------------------------------
    # Exploratory ML Anomaly Detection Actions (Stage 9)
    # -------------------------------------------------------------------------
    def run_ml_evaluation(self, sync: bool = False) -> MLEvaluationMetrics | None:
        """
        Executes exploratory ML anomaly detection and evaluation against ground truth.
        Supports async QThread execution by default, or sync=True for tests.
        """
        eval_run_id = self.cb_run.currentData()
        if not eval_run_id:
            self.lbl_ml_status.setText("Select an evaluation test run first.")
            return None

        baseline_run_id = self.cb_ml_baseline.currentData()
        channel_id = self.cb_channel.currentText() or "CH-001"
        is_iforest = "Isolation" in self.cb_ml_model_type.currentText()
        model_type = MLModelType.ISOLATION_FOREST if is_iforest else MLModelType.STATISTICAL_ZSCORE
        model_name = "IsolationForest" if is_iforest else "StatisticalRollingZScore"

        config = MLModelConfig(
            model_type=model_type,
            model_name=model_name,
            window_size=self.spn_ml_window.value(),
            contamination=self.spn_ml_contamination.value(),
            z_threshold=3.0,
            n_estimators=100,
            random_state=42,
        )

        repo = self.coordinator.repository if self.coordinator else None
        if not repo:
            self.lbl_ml_status.setText("Repository unavailable.")
            return None

        self.btn_run_ml.setEnabled(False)
        self.lbl_ml_status.setText(f"Starting {model_name} evaluation...")

        allow_self_run = not baseline_run_id or (baseline_run_id == eval_run_id)

        self._ml_worker = MLEvaluationWorker(
            repository=repo,
            evaluation_run_id=eval_run_id,
            baseline_run_id=baseline_run_id if baseline_run_id else None,
            channel_id=channel_id,
            model_config=config,
            allow_self_run=allow_self_run,
            operator="Lead Analyst",
            parent=self,
        )

        if sync:
            self._ml_worker.run()
            evals = repo.get_ml_evaluations(eval_run_id)
            if evals:
                metrics = evals[0]
                self._current_ml_metrics = metrics
                eval_records = repo.get_raw_measurements(eval_run_id, channel_id)
                last_preds = getattr(self._ml_worker, "last_predictions", [])
                self._update_ml_display(metrics, last_preds, eval_records)
                self.refresh_ml_evaluations()
                self.btn_run_ml.setEnabled(True)
                return metrics
            self.btn_run_ml.setEnabled(True)
            return None

        self._ml_worker.progress.connect(lambda msg, pct: self.lbl_ml_status.setText(f"{msg} ({pct}%)"))
        self._ml_worker.finished_evaluation.connect(self._on_ml_evaluation_finished)
        self._ml_worker.failed_evaluation.connect(self._on_ml_evaluation_failed)
        self._ml_worker.start()
        return None

    def _on_ml_evaluation_finished(self, metrics: MLEvaluationMetrics, predictions: list[AnomalyScoreRecord]) -> None:
        self.btn_run_ml.setEnabled(True)
        self.lbl_ml_status.setText("ML Evaluation complete.")
        self._current_ml_metrics = metrics
        self._current_ml_predictions = predictions

        repo = self.coordinator.repository if self.coordinator else None
        records = repo.get_raw_measurements(metrics.evaluation_run_id, metrics.channel_id) if repo else []
        self._update_ml_display(metrics, predictions, records)
        self.refresh_ml_evaluations()

    def _on_ml_evaluation_failed(self, error_msg: str) -> None:
        self.btn_run_ml.setEnabled(True)
        self.lbl_ml_status.setText(f"Evaluation failed: {error_msg}")
        QMessageBox.critical(self, "ML Evaluation Error", f"Anomaly detection evaluation failed:\n{error_msg}")

    def _update_ml_display(
        self,
        metrics: MLEvaluationMetrics,
        predictions: list[AnomalyScoreRecord],
        records: list[MeasurementRecord],
    ) -> None:
        """Updates ML metric cards, waveform plot with anomaly scatter, and score curves."""
        self.card_ml_precision.lbl_val.setText(f"{metrics.precision * 100.0:.1f}%")
        self.card_ml_recall.lbl_val.setText(f"{metrics.recall * 100.0:.1f}%")
        self.card_ml_f1.lbl_val.setText(f"{metrics.f1_score:.3f}")
        delay_str = f"{metrics.detection_delay_seconds:.3f} s" if metrics.detection_delay_seconds is not None else "N/A"
        if metrics.fault_events_total > 0:
            delay_str = f"{delay_str} (missed {metrics.fault_events_missed}/{metrics.fault_events_total})"
        self.card_ml_delay.lbl_val.setText(delay_str)
        self.card_ml_far.lbl_val.setText(f"{metrics.false_alarm_rate_per_1000:.1f} / 1k")
        self.card_ml_detections.lbl_val.setText(f"TP:{metrics.true_positives} FP:{metrics.false_positives} FN:{metrics.false_negatives}")

        # Update Held-Out Acceptance Gate Banner
        if hasattr(self, "lbl_ml_gate_status"):
            if metrics.satisfies_held_out_acceptance:
                gate_text = (
                    f"HELD-OUT ACCEPTANCE GATE: SATISFIED (Baseline: {metrics.baseline_source} "
                    f"[Used={metrics.baseline_samples_used}, Excluded={metrics.baseline_filtered_count}] | "
                    f"GT: {metrics.ground_truth_provenance})"
                )
                self.lbl_ml_gate_status.setText(gate_text)
                self.lbl_ml_gate_status.setStyleSheet(
                    "color: #10b981; font-weight: 700; font-size: 11px; padding: 4px 8px; background-color: rgba(16, 185, 129, 0.12); border-radius: 1px; border: 1px solid #10b981;"
                )
            else:
                gate_text = (
                    f"HELD-OUT ACCEPTANCE GATE: NOT SATISFIED (Source: {metrics.baseline_source} "
                    f"[Used={metrics.baseline_samples_used}, Excluded={metrics.baseline_filtered_count}] | "
                    f"GT: {metrics.ground_truth_provenance})"
                )
                self.lbl_ml_gate_status.setText(gate_text)
                self.lbl_ml_gate_status.setStyleSheet(
                    "color: #ffb829; font-weight: 700; font-size: 11px; padding: 4px 8px; background-color: rgba(255, 184, 41, 0.12); border-radius: 1px; border: 1px solid #ffb829;"
                )

        if records:
            t0 = records[0].source_timestamp
            times = [(r.source_timestamp - t0).total_seconds() for r in records]
            vals = [r.engineering_value for r in records]
            self.curve_ml_signal.setData(times, vals)
            self.plot_ml_signal.autoRange()

            # Scatter anomaly markers
            if predictions:
                anom_times = [times[i] for i, p in enumerate(predictions) if p.is_anomaly and i < len(times)]
                anom_vals = [vals[i] for i, p in enumerate(predictions) if p.is_anomaly and i < len(vals)]
                self.scatter_ml_anomalies.setData(anom_times, anom_vals)

                # Continuous anomaly score curve
                scores = [p.normalized_score for p in predictions]
                self.curve_ml_scores.setData(times[: len(scores)], scores)
                self.plot_ml_scores.autoRange()

    def refresh_ml_evaluations(self) -> None:
        """Populates the archived ML evaluations table for the currently selected test run."""
        run_id = self.cb_run.currentData()
        if not run_id or not self.coordinator or not hasattr(self.coordinator, "repository"):
            self.table_ml_evaluations.setRowCount(0)
            return

        evals: list[MLEvaluationMetrics] = self.coordinator.repository.get_ml_evaluations(run_id)
        self.table_ml_evaluations.setRowCount(len(evals))

        for idx, ev in enumerate(evals):
            ts_str = ev.evaluated_timestamp.strftime("%Y-%m-%d %H:%M:%S")
            delay_str = f"{ev.detection_delay_seconds:.2f}s" if ev.detection_delay_seconds is not None else "N/A"
            gate_str = (
                "SATISFIED"
                if ev.satisfies_held_out_acceptance
                else ("PROXY" if ev.is_proxy_evaluation else ("NO FAULTS" if ev.ground_truth_count == 0 else "EXPLORATORY"))
            )
            gate_item = QTableWidgetItem(gate_str)
            if ev.satisfies_held_out_acceptance:
                gate_item.setForeground(Qt.GlobalColor.green)
            else:
                gate_item.setForeground(Qt.GlobalColor.yellow)

            self.table_ml_evaluations.setItem(idx, 0, QTableWidgetItem(ts_str))
            self.table_ml_evaluations.setItem(idx, 1, QTableWidgetItem(ev.model_name))
            self.table_ml_evaluations.setItem(idx, 2, QTableWidgetItem(ev.channel_id))
            self.table_ml_evaluations.setItem(idx, 3, gate_item)
            self.table_ml_evaluations.setItem(idx, 4, QTableWidgetItem(ev.baseline_source))
            self.table_ml_evaluations.setItem(idx, 5, QTableWidgetItem(ev.ground_truth_provenance))
            self.table_ml_evaluations.setItem(idx, 6, QTableWidgetItem(str(ev.total_samples)))
            self.table_ml_evaluations.setItem(idx, 7, QTableWidgetItem(str(ev.ground_truth_count)))
            self.table_ml_evaluations.setItem(idx, 8, QTableWidgetItem(str(ev.predicted_count)))
            self.table_ml_evaluations.setItem(idx, 9, QTableWidgetItem(f"{ev.precision * 100:.1f}%"))
            self.table_ml_evaluations.setItem(idx, 10, QTableWidgetItem(f"{ev.recall * 100:.1f}%"))
            self.table_ml_evaluations.setItem(idx, 11, QTableWidgetItem(f"{ev.f1_score:.3f}"))
            self.table_ml_evaluations.setItem(idx, 12, QTableWidgetItem(delay_str))
            self.table_ml_evaluations.setItem(idx, 13, QTableWidgetItem(f"{ev.false_alarm_rate_per_1000:.1f}"))

    # -------------------------------------------------------------------------
    # Export Helpers
    # -------------------------------------------------------------------------
    def _on_export_csv_clicked(self) -> None:
        if not self._current_summary:
            QMessageBox.information(self, "No Analysis", "Please run analysis first before exporting.")
            return

        run_id = self._current_summary.run_id
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Analysis Summary (CSV)",
            f"signal_analysis_{run_id}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv",
            "CSV Files (*.csv)",
        )
        if file_path:
            self.export_csv(file_path)

    def _on_export_json_clicked(self) -> None:
        if not self._current_summary:
            QMessageBox.information(self, "No Analysis", "Please run analysis first before exporting.")
            return

        run_id = self._current_summary.run_id
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Analysis Summary (JSON)",
            f"signal_analysis_{run_id}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json",
            "JSON Files (*.json)",
        )
        if file_path:
            self.export_json(file_path)

    def export_csv(self, file_path: Path | str) -> int:
        """Exports analysis summary to CSV."""
        if not self._current_summary:
            raise RuntimeError("No analysis summary available to export.")
        return SignalAnalyzer.export_analysis_to_csv(self._current_summary, file_path)

    def export_json(self, file_path: Path | str) -> None:
        """Exports analysis summary to JSON."""
        if not self._current_summary:
            raise RuntimeError("No analysis summary available to export.")
        SignalAnalyzer.export_analysis_to_json(self._current_summary, file_path)
