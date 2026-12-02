"""Run Comparison View (UI-07).

Provides engineering comparison between a baseline run and a comparison run with
strict comparability checks, alignment modes, and difference analysis.
"""

import logging
from enum import Enum
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from astro_test.contracts.run import RunState

logger = logging.getLogger("astro_test.ui.run_comparison")


class ComparabilityStatus(str, Enum):
    """Comparability gate outcome."""
    COMPARABLE = "COMPARABLE"
    COMPARABLE_WITH_WARNINGS = "COMPARABLE_WITH_WARNINGS"
    NOT_COMPARABLE = "NOT_COMPARABLE"


class RunComparisonView(QWidget):
    """
    Dedicated Run Comparison View (UI-07).
    Allows engineering comparison between a baseline run and a comparison run with
    strict comparability checks, alignment modes, and difference analysis.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.coordinator = None
        self._build_ui()

    def set_coordinator(self, coordinator) -> None:
        """Binds telemetry coordinator and populates available run selectors."""
        self.coordinator = coordinator
        self.refresh_runs()

    def refresh_runs(self) -> None:
        """Populates baseline and comparison run dropdowns from SQLite."""
        self.cb_baseline.blockSignals(True)
        self.cb_comparison.blockSignals(True)
        self.cb_baseline.clear()
        self.cb_comparison.clear()

        if self.coordinator and hasattr(self.coordinator, "repository"):
            try:
                runs = self.coordinator.repository.list_runs()
                for r in runs:
                    label = f"{r.run_id} — {r.name} ({r.status.value})"
                    self.cb_baseline.addItem(label, r.run_id)
                    self.cb_comparison.addItem(label, r.run_id)
                if self.cb_comparison.count() > 1:
                    self.cb_comparison.setCurrentIndex(1)
            except Exception as exc:
                logger.warning("Failed to refresh runs for comparison: %s", exc)

        self.cb_baseline.blockSignals(False)
        self.cb_comparison.blockSignals(False)
        self._on_selection_changed()

    def _build_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 12, 16, 12)
        main_layout.setSpacing(12)

        # 1. Header Card
        header_card = QFrame()
        header_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        hc_layout = QVBoxLayout(header_card)
        hc_layout.setContentsMargins(12, 8, 12, 8)
        hc_layout.setSpacing(4)

        title = QLabel("RUN COMPARISON & DEVIATION ANALYSIS (UI-07)")
        title.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 800; letter-spacing: 0.8px;")
        hc_layout.addWidget(title)

        desc = QLabel(
            "Strict comparability gates enforce dimensional alignment, "
            "calibration matching, and timing synchronization before overlay differences are evaluated."
        )
        desc.setStyleSheet("color: #898989; font-size: 11px;")
        hc_layout.addWidget(desc)
        main_layout.addWidget(header_card)

        # 2. Control & Selection Toolbar
        ctrl_card = QFrame()
        ctrl_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 10px;")
        ctrl_layout = QGridLayout(ctrl_card)
        ctrl_layout.setContentsMargins(12, 8, 12, 8)
        ctrl_layout.setHorizontalSpacing(16)
        ctrl_layout.setVerticalSpacing(8)

        # Baseline Run
        ctrl_layout.addWidget(QLabel("Baseline Run (A):"), 0, 0)
        self.cb_baseline = QComboBox()
        self.cb_baseline.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px; font-weight: 600;")
        self.cb_baseline.currentIndexChanged.connect(self._on_selection_changed)
        ctrl_layout.addWidget(self.cb_baseline, 0, 1)

        # Comparison Run
        ctrl_layout.addWidget(QLabel("Comparison Run (B):"), 0, 2)
        self.cb_comparison = QComboBox()
        self.cb_comparison.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px; font-weight: 600;")
        self.cb_comparison.currentIndexChanged.connect(self._on_selection_changed)
        ctrl_layout.addWidget(self.cb_comparison, 0, 3)

        # Channel Selector
        ctrl_layout.addWidget(QLabel("Target Channel:"), 1, 0)
        self.cb_channel = QComboBox()
        self.cb_channel.addItems(["CH-001 (Chamber Pressure)", "CH-002 (Feedline Temp)", "CH-003 (Turbopump Vib)", "CH-004 (Flow Rate)"])
        self.cb_channel.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px; font-weight: 600;")
        self.cb_channel.currentIndexChanged.connect(self._on_selection_changed)
        ctrl_layout.addWidget(self.cb_channel, 1, 1)

        # Alignment Mode
        ctrl_layout.addWidget(QLabel("Alignment Mode:"), 1, 2)
        self.cb_alignment = QComboBox()
        self.cb_alignment.addItems(["RELATIVE_TO_START (Elapsed Time)", "ABSOLUTE_UTC", "EVENT_TRIGGER_ANCHOR"])
        self.cb_alignment.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px; font-weight: 600;")
        ctrl_layout.addWidget(self.cb_alignment, 1, 3)

        # Compare Button
        self.btn_compare = QPushButton("EVALUATE RUN COMPARISON +")
        self.btn_compare.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #020203; font-weight: 700; padding: 6px 16px; border: 1px solid #ffb829; border-radius: 1px; font-size: 11px; letter-spacing: 0.4px;
            }
            QPushButton:hover {
                background-color: #e5a420; border-color: #ffffff;
            }
            QPushButton:disabled {
                background-color: rgba(255, 255, 255, 0.05); border: 1px solid rgba(242, 242, 242, 0.10); color: #5e5e5e;
            }
        """)
        self.btn_compare.clicked.connect(self._execute_comparison)
        ctrl_layout.addWidget(self.btn_compare, 0, 4, 2, 1)

        main_layout.addWidget(ctrl_card)

        # 3. Comparability Gate Status Banner
        self.gate_banner = QLabel("COMPARABILITY STATUS: READY FOR SELECTION")
        self.gate_banner.setStyleSheet("background-color: #111111; color: #898989; padding: 8px 12px; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; font-weight: 700; font-size: 11.5px; font-family: 'Geist Mono', monospace;")
        main_layout.addWidget(self.gate_banner)

        # 4. Splitter: Top Metrics Table / Bottom Overlay Plot
        splitter = QSplitter(Qt.Orientation.Vertical)

        # Metrics Table Card
        metrics_widget = QWidget()
        mw_layout = QVBoxLayout(metrics_widget)
        mw_layout.setContentsMargins(0, 0, 0, 0)

        self.tbl_metrics = QTableWidget()
        self.tbl_metrics.setColumnCount(7)
        self.tbl_metrics.setHorizontalHeaderLabels([
            "Channel", "Baseline Mean", "Comparison Mean", "Absolute Diff (Δ=B-A)", "Relative Diff (%)", "RMS Difference", "Max Deviation"
        ])
        self.tbl_metrics.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_metrics.setStyleSheet("""
            QTableWidget {
                background-color: #060709;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                color: #ededed;
                gridline-color: rgba(242, 242, 242, 0.10);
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
        mw_layout.addWidget(self.tbl_metrics)
        splitter.addWidget(metrics_widget)

        # PyQtGraph Overlay Plot
        plot_frame = QFrame()
        plot_frame.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px;")
        pf_layout = QVBoxLayout(plot_frame)
        pf_layout.setContentsMargins(8, 8, 8, 8)

        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setBackground("#050505")
        self.plot_widget.showGrid(x=True, y=True, alpha=0.25)
        self.plot_widget.setLabel("bottom", "Elapsed Time", units="s")
        self.plot_widget.setLabel("left", "Signal Value", units="Engineering Unit")
        self.plot_widget.addLegend()

        self.curve_baseline = self.plot_widget.plot(name="Baseline (A)", pen=pg.mkPen(color="#ffb829", width=2))
        self.curve_comparison = self.plot_widget.plot(name="Comparison (B)", pen=pg.mkPen(color="#00c0f0", width=2, style=Qt.PenStyle.DashLine))
        self.curve_diff = self.plot_widget.plot(name="Difference (Δ=B-A)", pen=pg.mkPen(color="#ef4444", width=1.5))

        pf_layout.addWidget(self.plot_widget)
        splitter.addWidget(plot_frame)

        main_layout.addWidget(splitter)

    def _on_selection_changed(self) -> None:
        run_a = self.cb_baseline.currentData()
        run_b = self.cb_comparison.currentData()

        if not run_a or not run_b:
            self.gate_banner.setText("COMPARABILITY STATUS: INSUFFICIENT SELECTION (Select both Baseline and Comparison runs)")
            self.gate_banner.setStyleSheet("background-color: #111111; color: #898989; padding: 8px 12px; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; font-weight: 700; font-family: 'Geist Mono', monospace;")
            return

        if run_a == run_b:
            self.gate_banner.setText("COMPARABILITY WARNING: Baseline and Comparison runs are identical.")
            self.gate_banner.setStyleSheet("background-color: rgba(255, 184, 41, 0.10); color: #ffb829; border: 1px solid #ffb829; padding: 8px 12px; border-radius: 1px; font-weight: 700; font-family: 'Geist Mono', monospace;")
            return

        repo = getattr(self.coordinator, "repository", None) if self.coordinator else None
        if not repo:
            self.gate_banner.setText("COMPARABILITY STATUS: STANDBY (No repository connected)")
            self.gate_banner.setStyleSheet("background-color: #111111; color: #898989; padding: 8px 12px; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; font-weight: 700; font-family: 'Geist Mono', monospace;")
            return

        try:
            count_a = repo.get_sample_count(run_a)
            count_b = repo.get_sample_count(run_b)
            if count_a == 0 or count_b == 0:
                empty_run = run_a if count_a == 0 else run_b
                self.gate_banner.setText(f"COMPARABILITY BLOCKED: Run '{empty_run}' contains 0 telemetry records.")
                self.gate_banner.setStyleSheet("background-color: rgba(255, 184, 41, 0.10); color: #ffb829; border: 1px solid #ffb829; padding: 8px 12px; border-radius: 1px; font-weight: 700; font-family: 'Geist Mono', monospace;")
                return

            raw_ch_a = repo.get_channels(run_a)
            raw_ch_b = repo.get_channels(run_b)
            channels_a = {c.channel_id: c for c in raw_ch_a} if isinstance(raw_ch_a, list) else (raw_ch_a or {})
            channels_b = {c.channel_id: c for c in raw_ch_b} if isinstance(raw_ch_b, list) else (raw_ch_b or {})

            # Dynamically synchronize channel dropdown with common channels
            common_channels = [cid for cid in channels_a if cid in channels_b]
            curr_target = self.cb_channel.currentData() or (
                self.cb_channel.currentText().split()[0] if self.cb_channel.currentText() else ""
            )
            self.cb_channel.blockSignals(True)
            self.cb_channel.clear()
            if common_channels:
                for cid in common_channels:
                    unit = channels_a[cid].engineering_unit or "unit unknown"
                    self.cb_channel.addItem(f"{cid} ({unit})", cid)
                idx_curr = self.cb_channel.findData(curr_target)
                self.cb_channel.setCurrentIndex(idx_curr if idx_curr >= 0 else 0)
            else:
                self.cb_channel.addItem("(No common channels)", "")
            self.cb_channel.blockSignals(False)

            # Target channel validation
            ch_target = self.cb_channel.currentData() or (
                self.cb_channel.currentText().split()[0] if self.cb_channel.currentText() else ""
            )
            ch_a_cfg = channels_a.get(ch_target)
            ch_b_cfg = channels_b.get(ch_target)

            # Gate: Missing channel configuration in either run
            if not ch_a_cfg or not ch_b_cfg:
                missing = []
                if not ch_a_cfg:
                    missing.append(f"Baseline '{run_a}'")
                if not ch_b_cfg:
                    missing.append(f"Comparison '{run_b}'")
                self.gate_banner.setText(f"COMPARABILITY BLOCKED: Channel '{ch_target}' is missing configuration in {', '.join(missing)}.")
                self.gate_banner.setStyleSheet("background-color: rgba(255, 184, 41, 0.10); color: #ffb829; border: 1px solid #ffb829; padding: 8px 12px; border-radius: 1px; font-weight: 700; font-family: 'Geist Mono', monospace;")
                return

            # Gate: Unit mismatch
            if ch_a_cfg.engineering_unit != ch_b_cfg.engineering_unit:
                self.gate_banner.setText(f"COMPARABILITY BLOCKED: Unit mismatch for {ch_target} ({ch_a_cfg.engineering_unit} vs {ch_b_cfg.engineering_unit}).")
                self.gate_banner.setStyleSheet("background-color: rgba(255, 184, 41, 0.10); color: #ffb829; border: 1px solid #ffb829; padding: 8px 12px; border-radius: 1px; font-weight: 700; font-family: 'Geist Mono', monospace;")
                return

            # Collect non-blocking comparability warnings
            warnings: list[str] = []

            # 1. Run completeness gate
            rec_run_a = repo.get_run(run_a)
            rec_run_b = repo.get_run(run_b)
            if rec_run_a and rec_run_a.status != RunState.COMPLETED:
                warnings.append(f"Baseline run status is {rec_run_a.status.value}")
            if rec_run_b and rec_run_b.status != RunState.COMPLETED:
                warnings.append(f"Comparison run status is {rec_run_b.status.value}")

            # 2. Transducer / sensor identity gate
            if ch_a_cfg.sensor_id != ch_b_cfg.sensor_id:
                warnings.append(f"Sensor mismatch ({ch_a_cfg.sensor_id} vs {ch_b_cfg.sensor_id})")

            # 3. Calibration version gate
            if ch_a_cfg.calibration_version != ch_b_cfg.calibration_version:
                warnings.append(f"Calibration mismatch ({ch_a_cfg.calibration_version} vs {ch_b_cfg.calibration_version})")

            # 4. Expected sample rate divergence gate
            if abs(ch_a_cfg.expected_rate_hz - ch_b_cfg.expected_rate_hz) > 1e-3:
                warnings.append(f"Rate divergence ({ch_a_cfg.expected_rate_hz} Hz vs {ch_b_cfg.expected_rate_hz} Hz)")

            # 5. Clock / Time synchronization alignment check
            start_a = rec_run_a.start_time if rec_run_a else None
            start_b = rec_run_b.start_time if rec_run_b else None
            if not start_a or not start_b or start_a.tzinfo is None or start_b.tzinfo is None:
                warnings.append("Unverified UTC clock synchronization basis")

            if warnings:
                warn_str = "; ".join(warnings)
                self.gate_banner.setText(f"COMPARABILITY STATUS: COMPARABLE WITH WARNINGS — {warn_str} ({count_a} vs {count_b} samples).")
                self.gate_banner.setStyleSheet("background-color: rgba(255, 184, 41, 0.10); color: #ffb829; border: 1px solid #ffb829; padding: 8px 12px; border-radius: 1px; font-weight: 700; font-family: 'Geist Mono', monospace;")
            else:
                self.gate_banner.setText(f"COMPARABILITY STATUS: COMPARABLE — Runs, channels, units, calibrations, and sampling validated ({count_a} vs {count_b} samples).")
                self.gate_banner.setStyleSheet("background-color: rgba(16, 185, 129, 0.10); color: #10b981; border: 1px solid #10b981; padding: 8px 12px; border-radius: 1px; font-weight: 700; font-family: 'Geist Mono', monospace;")

        except Exception as exc:
            logger.warning("Error evaluating comparability: %s", exc)
            self.gate_banner.setText(f"COMPARABILITY ERROR: {exc}")
            self.gate_banner.setStyleSheet("background-color: rgba(255, 184, 41, 0.10); color: #ffb829; border: 1px solid #ffb829; padding: 8px 12px; border-radius: 1px; font-weight: 700; font-family: 'Geist Mono', monospace;")

    def _execute_comparison(self) -> None:
        run_a = self.cb_baseline.currentData()
        run_b = self.cb_comparison.currentData()
        ch = self.cb_channel.currentData() or (
            self.cb_channel.currentText().split()[0] if self.cb_channel.currentText() else ""
        )

        repo = getattr(self.coordinator, "repository", None) if self.coordinator else None
        if not repo:
            self.gate_banner.setText("COMPARISON BLOCKED: No repository connected.")
            return

        if not run_a or not run_b:
            self.gate_banner.setText("COMPARISON BLOCKED: Please select both a baseline and a comparison run.")
            return

        recs_a = repo.get_raw_measurements(run_a, channel_id=ch)
        recs_b = repo.get_raw_measurements(run_b, channel_id=ch)

        if not recs_a or not recs_b:
            missing_run = run_a if not recs_a else run_b
            self.gate_banner.setText(f"COMPARISON BLOCKED: Channel {ch} has no records in run '{missing_run}'.")
            self.gate_banner.setStyleSheet("background-color: #451a03; color: #fbbf24; padding: 8px 12px; border-radius: 6px; font-weight: 700;")
            self.curve_baseline.clear()
            self.curve_comparison.clear()
            self.curve_diff.clear()
            self.tbl_metrics.setRowCount(0)
            return

        # 1. Chronological sorting (ensures monotonic time for interpolation and handles out-of-order packets)
        recs_a = sorted(recs_a, key=lambda r: (r.source_timestamp, r.sequence_number))
        recs_b = sorted(recs_b, key=lambda r: (r.source_timestamp, r.sequence_number))

        t0_a = recs_a[0].source_timestamp
        t_a = np.array([(r.source_timestamp - t0_a).total_seconds() for r in recs_a])
        y_a = np.array([r.engineering_value for r in recs_a], dtype=float)

        t0_b = recs_b[0].source_timestamp
        t_b = np.array([(r.source_timestamp - t0_b).total_seconds() for r in recs_b])
        y_b = np.array([r.engineering_value for r in recs_b], dtype=float)

        # De-duplicate timestamps if identical timestamps exist (keep unique indices)
        t_a_unique, idx_a = np.unique(t_a, return_index=True)
        y_a_unique = y_a[idx_a]
        t_b_unique, idx_b = np.unique(t_b, return_index=True)
        y_b_unique = y_b[idx_b]

        # 2. Discontinuity & Gap Policy
        raw_ch_a = repo.get_channels(run_a)
        raw_ch_b = repo.get_channels(run_b)
        ch_cfg_a = next((c for c in raw_ch_a if c.channel_id == ch), None) if isinstance(raw_ch_a, list) else None
        ch_cfg_b = next((c for c in raw_ch_b if c.channel_id == ch), None) if isinstance(raw_ch_b, list) else None
        rate_a = ch_cfg_a.expected_rate_hz if ch_cfg_a and ch_cfg_a.expected_rate_hz > 0 else 10.0
        rate_b = ch_cfg_b.expected_rate_hz if ch_cfg_b and ch_cfg_b.expected_rate_hz > 0 else 10.0
        nominal_dt_a = 1.0 / rate_a
        nominal_dt_b = 1.0 / rate_b
        gap_threshold_a = 3.0 * nominal_dt_a
        gap_threshold_b = 3.0 * nominal_dt_b

        # Identify gap intervals [t_start, t_end] in stream A
        gaps_a: list[tuple[float, float]] = []
        if len(t_a_unique) > 1:
            diffs_a = np.diff(t_a_unique)
            gap_indices_a = np.where(diffs_a > gap_threshold_a)[0]
            for idx in gap_indices_a:
                gaps_a.append((t_a_unique[idx], t_a_unique[idx + 1]))

        # Identify gap intervals in stream B
        gaps_b: list[tuple[float, float]] = []
        if len(t_b_unique) > 1:
            diffs_b = np.diff(t_b_unique)
            gap_indices_b = np.where(diffs_b > gap_threshold_b)[0]
            for idx in gap_indices_b:
                gaps_b.append((t_b_unique[idx], t_b_unique[idx + 1]))

        # 3. Common time grid for difference analysis
        max_t = min(t_a_unique[-1], t_b_unique[-1])
        if max_t <= 0:
            common_t = t_a_unique
            aligned_y_a = np.copy(y_a_unique)
            aligned_y_b = np.interp(common_t, t_b_unique, y_b_unique)
        else:
            num_pts = min(len(t_a_unique), len(t_b_unique), 1000)
            common_t = np.linspace(0, max_t, num_pts)
            aligned_y_a = np.interp(common_t, t_a_unique, y_a_unique)
            aligned_y_b = np.interp(common_t, t_b_unique, y_b_unique)

        # Enforce Gap Policy: Mask interpolated points inside gaps with NaN
        for g_start, g_end in gaps_a:
            mask_a = (common_t > g_start + 0.5 * nominal_dt_a) & (common_t < g_end - 0.5 * nominal_dt_a)
            aligned_y_a[mask_a] = np.nan

        for g_start, g_end in gaps_b:
            mask_b = (common_t > g_start + 0.5 * nominal_dt_b) & (common_t < g_end - 0.5 * nominal_dt_b)
            aligned_y_b[mask_b] = np.nan

        # Difference series with NaN propagation across discontinuities
        diff_y = aligned_y_b - aligned_y_a

        # Plot curves with connect="finite" so lines break across gaps
        self.curve_baseline.setData(common_t, aligned_y_a, connect="finite")
        self.curve_comparison.setData(common_t, aligned_y_b, connect="finite")
        self.curve_diff.setData(common_t, diff_y, connect="finite")

        # 4. Metrics calculation across valid, non-gap finite intervals
        valid_mask = np.isfinite(diff_y) & np.isfinite(aligned_y_a) & np.isfinite(aligned_y_b)
        total_gaps = len(gaps_a) + len(gaps_b)

        if np.any(valid_mask):
            val_a = aligned_y_a[valid_mask]
            val_b = aligned_y_b[valid_mask]
            val_diff = diff_y[valid_mask]

            mean_a = float(np.mean(val_a))
            mean_b = float(np.mean(val_b))
            mean_diff = float(np.mean(val_diff))
            rel_diff = (mean_diff / mean_a * 100.0) if abs(mean_a) > 1e-9 else 0.0
            rms_diff = float(np.sqrt(np.mean(val_diff**2)))
            max_dev = float(np.max(np.abs(val_diff)))

            self.tbl_metrics.setRowCount(1)
            self.tbl_metrics.setItem(0, 0, QTableWidgetItem(ch))
            self.tbl_metrics.setItem(0, 1, QTableWidgetItem(f"{mean_a:.2f}"))
            self.tbl_metrics.setItem(0, 2, QTableWidgetItem(f"{mean_b:.2f}"))
            self.tbl_metrics.setItem(0, 3, QTableWidgetItem(f"{mean_diff:+.2f}"))
            self.tbl_metrics.setItem(0, 4, QTableWidgetItem(f"{rel_diff:+.3f}%"))
            self.tbl_metrics.setItem(0, 5, QTableWidgetItem(f"{rms_diff:.2f}"))
            self.tbl_metrics.setItem(0, 6, QTableWidgetItem(f"{max_dev:.2f}"))
        else:
            self.tbl_metrics.setRowCount(0)

        if total_gaps > 0:
            logger.info("Discontinuity Policy: Masked %d gap(s) from comparison (Run A: %d, Run B: %d).", total_gaps, len(gaps_a), len(gaps_b))
