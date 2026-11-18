"""Run Analysis & Spectral Diagnostics View (Stage 7)."""

import logging
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from astra_test.analytics.signal_analyzer import SignalAnalyzer
from astra_test.contracts.analysis import (
    FFTAnalysisResult,
    RunAnalysisSummary,
    SignalStatisticsResult,
    SpectralAnalysisResult,
)
from astra_test.ui.views.analysis_worker import AnalysisWorker

logger = logging.getLogger("astra_test.ui.run_analysis")


class RunAnalysisView(QWidget):
    """
    Post-run mathematical signal analysis and spectral diagnostics dashboard.
    Implements REQ-009: summary statistics (mean, variance, std dev, RMS, peak-to-peak, slope),
    Welch Power Spectral Density (PSD) estimation, and cross-channel Pearson correlation.
    """
    __test__ = False  # Prevent pytest from collecting this class as a test

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.coordinator = None
        self._current_summary: RunAnalysisSummary | None = None
        self._current_records: dict[str, list] = {}
        self._selected_channel = "CH-001"
        self._worker: AnalysisWorker | None = None
        self._is_truncated = False

        self._build_ui()

    def set_coordinator(self, coordinator) -> None:
        """Binds the telemetry coordinator and refreshes available runs."""
        self.coordinator = coordinator
        self.refresh_runs_list()

    def refresh_runs_list(self) -> None:
        """Refreshes test runs dropdown from SQLite repository."""
        current = self.cb_run.currentText()
        self.cb_run.blockSignals(True)
        self.cb_run.clear()

        if self.coordinator and hasattr(self.coordinator, "repository"):
            try:
                runs = self.coordinator.repository.list_runs()
                for r in runs:
                    self.cb_run.addItem(f"{r.run_id} — {r.name}", r.run_id)
            except Exception as exc:
                logger.warning("Failed to query runs from repository: %s", exc)

        idx = self.cb_run.findData(current)
        if idx >= 0:
            self.cb_run.setCurrentIndex(idx)
        elif self.cb_run.count() > 0:
            self.cb_run.setCurrentIndex(0)
        self.cb_run.blockSignals(False)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)

        # 1. Header Toolbar
        header_frame = QFrame()
        header_frame.setStyleSheet("background-color: #1e293b; border: 1px solid #334155; border-radius: 8px; padding: 8px 12px;")
        h_layout = QHBoxLayout(header_frame)
        h_layout.setContentsMargins(0, 0, 0, 0)

        title_vbox = QVBoxLayout()
        title_vbox.setSpacing(2)
        lbl_title = QLabel("SIGNAL ANALYSIS & SPECTRAL DIAGNOSTICS")
        lbl_title.setStyleSheet("color: #f8fafc; font-size: 15px; font-weight: 700; letter-spacing: 0.5px;")
        lbl_subtitle = QLabel("Post-run mathematical evaluation: summary statistics, time trends, Welch PSD spectrum, and cross-channel correlations")
        lbl_subtitle.setStyleSheet("color: #94a3b8; font-size: 11px;")
        title_vbox.addWidget(lbl_title)
        title_vbox.addWidget(lbl_subtitle)
        h_layout.addLayout(title_vbox, 1)

        badge_synthetic = QLabel("SYNTHETIC MONITORING • NO ACTUATION")
        badge_synthetic.setStyleSheet("background-color: #0f172a; border: 1px solid #0284c7; color: #38bdf8; padding: 4px 8px; border-radius: 4px; font-size: 11px; font-weight: 600;")
        h_layout.addWidget(badge_synthetic)
        layout.addWidget(header_frame)

        # 2. Controls Row: Run selector, channel selector, analyze button, export buttons
        controls_layout = QHBoxLayout()
        controls_layout.setSpacing(10)

        controls_layout.addWidget(QLabel("Test Run:"))
        self.cb_run = QComboBox()
        self.cb_run.setMinimumWidth(240)
        self.cb_run.setStyleSheet("background-color: #0f172a; color: #f8fafc; border: 1px solid #334155; border-radius: 4px; padding: 4px 8px; font-weight: 600;")
        controls_layout.addWidget(self.cb_run)

        self.btn_analyze = QPushButton("COMPUTE ANALYSIS")
        self.btn_analyze.setStyleSheet("""
            QPushButton {
                background-color: #0284c7; color: white; border: none; border-radius: 4px; padding: 6px 14px; font-weight: 700; font-size: 11px;
            }
            QPushButton:hover { background-color: #0369a1; }
            QPushButton:disabled { background-color: #334155; color: #64748b; }
        """)
        self.btn_analyze.clicked.connect(self.run_analysis)
        controls_layout.addWidget(self.btn_analyze)

        self.lbl_status = QLabel("Ready")
        self.lbl_status.setStyleSheet("color: #38bdf8; font-size: 11px; font-weight: 600;")
        controls_layout.addWidget(self.lbl_status)

        controls_layout.addSpacing(15)

        controls_layout.addWidget(QLabel("Channel:"))
        self.cb_channel = QComboBox()
        self.cb_channel.setMinimumWidth(120)
        self.cb_channel.setStyleSheet("background-color: #0f172a; color: #f8fafc; border: 1px solid #334155; border-radius: 4px; padding: 4px 8px; font-weight: 600;")
        self.cb_channel.addItems(["CH-001", "CH-002", "CH-003", "CH-004"])
        self.cb_channel.currentIndexChanged.connect(self._on_channel_changed)
        controls_layout.addWidget(self.cb_channel)

        controls_layout.addStretch(1)

        self.btn_export_csv = QPushButton("EXPORT CSV")
        self.btn_export_csv.setStyleSheet("background-color: #1e293b; color: #94a3b8; border: 1px solid #334155; border-radius: 4px; padding: 6px 12px; font-weight: 600; font-size: 11px;")
        self.btn_export_csv.clicked.connect(self._on_export_csv_clicked)
        controls_layout.addWidget(self.btn_export_csv)

        self.btn_export_json = QPushButton("EXPORT JSON")
        self.btn_export_json.setStyleSheet("background-color: #1e293b; color: #94a3b8; border: 1px solid #334155; border-radius: 4px; padding: 6px 12px; font-weight: 600; font-size: 11px;")
        self.btn_export_json.clicked.connect(self._on_export_json_clicked)
        controls_layout.addWidget(self.btn_export_json)

        layout.addLayout(controls_layout)

        # 2B. Spectral & Quality Configuration Controls
        config_frame = QFrame()
        config_frame.setStyleSheet("background-color: #0f172a; border: 1px solid #1e293b; border-radius: 6px; padding: 4px 8px;")
        config_layout = QHBoxLayout(config_frame)
        config_layout.setContentsMargins(6, 4, 6, 4)
        config_layout.setSpacing(12)

        config_layout.addWidget(QLabel("Spectrum:"))
        self.cb_spectrum_type = QComboBox()
        self.cb_spectrum_type.addItems(["Welch PSD (Power Spectral Density)", "FFT Amplitude Spectrum"])
        self.cb_spectrum_type.setStyleSheet("background-color: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 4px; padding: 2px 6px;")
        self.cb_spectrum_type.currentIndexChanged.connect(self._on_spectrum_type_changed)
        config_layout.addWidget(self.cb_spectrum_type)

        config_layout.addWidget(QLabel("Window:"))
        self.cb_window = QComboBox()
        self.cb_window.addItems(["hann", "hamming", "boxcar", "blackman", "flattop"])
        self.cb_window.setStyleSheet("background-color: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 4px; padding: 2px 6px;")
        config_layout.addWidget(self.cb_window)

        config_layout.addWidget(QLabel("Segment (nperseg):"))
        self.cb_nperseg = QComboBox()
        self.cb_nperseg.addItems(["64", "128", "256", "512", "1024"])
        self.cb_nperseg.setCurrentText("256")
        self.cb_nperseg.setStyleSheet("background-color: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 4px; padding: 2px 6px;")
        config_layout.addWidget(self.cb_nperseg)

        config_layout.addWidget(QLabel("Overlap:"))
        self.cb_overlap = QComboBox()
        self.cb_overlap.addItems(["0%", "25%", "50%", "75%"])
        self.cb_overlap.setCurrentText("50%")
        self.cb_overlap.setStyleSheet("background-color: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 4px; padding: 2px 6px;")
        config_layout.addWidget(self.cb_overlap)

        self.chk_filter_invalid = QCheckBox("Filter Defective Samples")
        self.chk_filter_invalid.setChecked(True)
        self.chk_filter_invalid.setStyleSheet("color: #38bdf8; font-weight: 600;")
        config_layout.addWidget(self.chk_filter_invalid)

        config_layout.addWidget(QLabel("Sample Limit:"))
        self.cb_sample_limit = QComboBox()
        self.cb_sample_limit.addItems(["Full Run (Unlimited)", "10,000 max", "50,000 max"])
        self.cb_sample_limit.setStyleSheet("background-color: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 4px; padding: 2px 6px;")
        config_layout.addWidget(self.cb_sample_limit)

        config_layout.addStretch(1)
        layout.addWidget(config_frame)

        # 3. Metric Summary Cards
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)
        self.card_mean = self._create_metric_card("MEAN (x_bar)", "—", "#38bdf8", "Central tendency level")
        self.card_std = self._create_metric_card("STD DEV (s)", "—", "#a855f7", "Sample dispersion")
        self.card_rms = self._create_metric_card("RMS (x_rms)", "—", "#ec4899", "Effective signal power")
        self.card_pk_to_pk = self._create_metric_card("PEAK-TO-PEAK", "—", "#f59e0b", "Max - Min excursion")
        self.card_slope = self._create_metric_card("SLOPE (dx/dt)", "—", "#10b981", "Linear rate of change")
        self.card_rate = self._create_metric_card("SAMPLING RATE", "—", "#64748b", "Observed frequency fs")

        cards_layout.addWidget(self.card_mean)
        cards_layout.addWidget(self.card_std)
        cards_layout.addWidget(self.card_rms)
        cards_layout.addWidget(self.card_pk_to_pk)
        cards_layout.addWidget(self.card_slope)
        cards_layout.addWidget(self.card_rate)
        layout.addLayout(cards_layout)

        # 4. Plots Splitter (Time Series & Welch PSD)
        plots_splitter = QSplitter(Qt.Orientation.Horizontal)
        plots_splitter.setChildrenCollapsible(False)

        # 4A. Time-series Plot
        ts_card = QFrame()
        ts_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px;")
        ts_vbox = QVBoxLayout(ts_card)
        ts_vbox.setContentsMargins(10, 8, 10, 8)
        ts_vbox.setSpacing(6)

        ts_header = QHBoxLayout()
        self.lbl_ts_title = QLabel("TIME-SERIES WAVEFORM")
        self.lbl_ts_title.setStyleSheet("color: #f8fafc; font-weight: 700; font-size: 12px;")
        self.lbl_ts_cursor = QLabel("Cursor: —")
        self.lbl_ts_cursor.setStyleSheet("color: #38bdf8; font-family: 'Consolas', monospace; font-size: 11px;")
        ts_header.addWidget(self.lbl_ts_title)
        ts_header.addStretch(1)
        ts_header.addWidget(self.lbl_ts_cursor)
        ts_vbox.addLayout(ts_header)

        self.plot_ts = pg.PlotWidget()
        self.plot_ts.showGrid(x=True, y=True, alpha=0.25)
        self.plot_ts.setLabel("bottom", "Elapsed Time", units="s")
        self.plot_ts.setLabel("left", "Engineering Value")
        self.curve_ts = self.plot_ts.plot(pen=pg.mkPen(color="#38bdf8", width=1.8))
        self.ts_v_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#475569", style=Qt.PenStyle.DashLine))
        self.ts_h_line = pg.InfiniteLine(angle=0, movable=False, pen=pg.mkPen("#475569", style=Qt.PenStyle.DashLine))
        self.plot_ts.addItem(self.ts_v_line, ignoreBounds=True)
        self.plot_ts.addItem(self.ts_h_line, ignoreBounds=True)
        self.plot_ts.scene().sigMouseMoved.connect(self._on_ts_mouse_moved)
        ts_vbox.addWidget(self.plot_ts, 1)

        plots_splitter.addWidget(ts_card)

        # 4B. Welch PSD Spectrum Plot
        psd_card = QFrame()
        psd_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px;")
        psd_vbox = QVBoxLayout(psd_card)
        psd_vbox.setContentsMargins(10, 8, 10, 8)
        psd_vbox.setSpacing(6)

        psd_header = QHBoxLayout()
        self.lbl_psd_title = QLabel("POWER SPECTRAL DENSITY (WELCH PSD)")
        self.lbl_psd_title.setStyleSheet("color: #f8fafc; font-weight: 700; font-size: 12px;")
        self.lbl_psd_dominant = QLabel("Dominant Peak: —")
        self.lbl_psd_dominant.setStyleSheet("color: #f59e0b; font-weight: 700; font-size: 11px;")
        psd_header.addWidget(self.lbl_psd_title)
        psd_header.addStretch(1)
        psd_header.addWidget(self.lbl_psd_dominant)
        psd_vbox.addLayout(psd_header)

        self.plot_psd = pg.PlotWidget()
        self.plot_psd.showGrid(x=True, y=True, alpha=0.25)
        self.plot_psd.setLabel("bottom", "Frequency", units="Hz")
        self.plot_psd.setLabel("left", "Spectral Density", units="unit^2/Hz")
        self.curve_psd = self.plot_psd.plot(pen=pg.mkPen(color="#f59e0b", width=1.8))
        self.psd_peak_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#ef4444", width=1.5, style=Qt.PenStyle.DashLine))
        self.plot_psd.addItem(self.psd_peak_line, ignoreBounds=True)
        psd_vbox.addWidget(self.plot_psd, 1)

        plots_splitter.addWidget(psd_card)
        layout.addWidget(plots_splitter, 1)

        # 5. Tables Row: Detailed Statistics Table & Cross-Channel Correlation Matrix
        tables_layout = QHBoxLayout()
        tables_layout.setSpacing(10)

        # 5A. Detailed Statistics Table
        table_card = QFrame()
        table_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 6px;")
        t_vbox = QVBoxLayout(table_card)
        t_vbox.setContentsMargins(6, 6, 6, 6)
        t_vbox.setSpacing(6)
        lbl_tbl_title = QLabel("CHANNEL PARAMETERS & ROBUST METRICS")
        lbl_tbl_title.setStyleSheet("color: #f8fafc; font-weight: 700; font-size: 11px;")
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
                background-color: #0f172a;
                color: #e2e8f0;
                gridline-color: #1e293b;
                border: 1px solid #1e293b;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                padding: 4px;
                border: none;
                font-weight: 700;
            }
        """)
        t_vbox.addWidget(self.table_stats)
        tables_layout.addWidget(table_card, 1)

        # 5B. Cross-Channel Correlation Matrix
        corr_card = QFrame()
        corr_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 6px;")
        c_vbox = QVBoxLayout(corr_card)
        c_vbox.setContentsMargins(6, 6, 6, 6)
        c_vbox.setSpacing(6)
        lbl_corr_title = QLabel("CROSS-CHANNEL SYNCHRONIZED CORRELATION (PEARSON)")
        lbl_corr_title.setStyleSheet("color: #f8fafc; font-weight: 700; font-size: 11px;")
        c_vbox.addWidget(lbl_corr_title)

        self.table_corr = QTableWidget()
        self.table_corr.setColumnCount(4)
        self.table_corr.setHorizontalHeaderLabels(["Channel A", "Channel B", "Pearson rho", "Relationship Strength"])
        self.table_corr.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table_corr.verticalHeader().setVisible(False)
        self.table_corr.setStyleSheet("""
            QTableWidget {
                background-color: #0f172a;
                color: #e2e8f0;
                gridline-color: #1e293b;
                border: 1px solid #1e293b;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                padding: 4px;
                border: none;
                font-weight: 700;
            }
        """)
        c_vbox.addWidget(self.table_corr)
        tables_layout.addWidget(corr_card, 1)

        layout.addLayout(tables_layout)

    def _create_metric_card(self, title: str, init_val: str, accent_color: str, tooltip: str) -> QFrame:
        card = QFrame()
        card.setToolTip(tooltip)
        card.setStyleSheet(f"""
            QFrame {{
                background-color: #1e293b;
                border: 1px solid #334155;
                border-top: 3px solid {accent_color};
                border-radius: 6px;
                padding: 8px 10px;
            }}
        """)
        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(2)

        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("color: #94a3b8; font-size: 10px; font-weight: 700; letter-spacing: 0.5px;")
        lbl_v = QLabel(init_val)
        lbl_v.setStyleSheet(f"color: {accent_color}; font-size: 16px; font-weight: 800; font-family: 'Consolas', monospace;")
        card.lbl_val = lbl_v  # Store handle for updating
        vbox.addWidget(lbl_t)
        vbox.addWidget(lbl_v)
        return card

    def select_run(self, run_id: str) -> None:
        """Programmatic helper to select a run by run_id."""
        for i in range(self.cb_run.count()):
            if self.cb_run.itemData(i) == run_id:
                self.cb_run.setCurrentIndex(i)
                return

    def select_channel(self, channel_id: str) -> None:
        """Programmatic helper to select active channel."""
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

        limit_text = self.cb_sample_limit.currentText()
        if "10,000" in limit_text:
            sample_limit = 10000
        elif "50,000" in limit_text:
            sample_limit = 50000
        else:
            sample_limit = None

        if sync:
            # Query channel list on caller thread for synchronous test mode
            channels = self.coordinator.repository.get_channels(run_id)
            if not channels:
                channels_map = getattr(self.coordinator, "channels", {})
                channel_ids = list(channels_map.keys()) if channels_map else ["CH-001", "CH-002", "CH-003", "CH-004"]
            else:
                channel_ids = [c.channel_id for c in channels]

            records_by_channel = {}
            is_truncated = False
            for cid in channel_ids:
                recs = self.coordinator.repository.get_raw_measurements(
                    run_id=run_id, channel_id=cid, limit=sample_limit
                )
                if recs:
                    records_by_channel[cid] = recs
                    if sample_limit is not None and len(recs) >= sample_limit:
                        is_truncated = True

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
        if is_truncated:
            self.lbl_status.setText("Analysis complete (Note: truncated by query limit).")
        else:
            self.lbl_status.setText("Analysis completed successfully.")
        self._render_channel_display()
        self._render_correlation_table()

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
        self.card_rate.lbl_val.setText(f"{stats.sampling_rate_hz:.1f} Hz (N={stats.sample_count})")

        # 2. Update Detailed Stats Table
        trunc_str = "TRUNCATED (Query limit reached)" if stats.is_truncated else "COMPLETE (Full run analyzed)"
        rows_data = [
            ("Valid Sample Count (N)", f"{stats.sample_count}", "samples", "Total discrete valid measurements"),
            ("Total Records Extracted", f"{stats.total_records}", "records", "Raw database records fetched"),
            ("Defective / Excluded", f"{stats.invalid_sample_count}", "samples", "Samples excluded by quality filter"),
            ("Dataset Completeness", trunc_str, "status", "Whether query limit truncated the run"),
            ("Observed Sampling Rate (fs)", f"{stats.sampling_rate_hz:.2f}", "Hz", "fs = (N - 1) / Delta_t observed rate"),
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
            "Export Analysis Dossier (JSON)",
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
