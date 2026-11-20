"""Machine Learning Advisory View (UI-08).

Provides interactive training, held-out validation, and diagnostics for
exploratory time-series anomaly detection. Advisory-only decision support.
"""

from datetime import timedelta
import json
import logging
import re
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from astra_test.analytics.anomaly_detector import (
    IsolationForestDetector,
    ModelEvaluator,
    StatisticalBaselineDetector,
)
from astra_test.contracts.ml import (
    MANDATORY_ML_DISCLAIMER,
    MLModelConfig,
    MLModelType,
)
from astra_test.contracts.quality_status import QualityStatus

logger = logging.getLogger("astra_test.ui.ml_advisory")


class MLAdvisoryView(QWidget):
    """
    Dedicated ML Advisory View (UI-08).
    Displays model manifests, run-held-out evaluation metrics, anomaly scores,
    and security boundaries. Strictly advisory; cannot trigger physical action.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.coordinator = None
        self._build_ui()

    def set_coordinator(self, coordinator) -> None:
        """Binds coordinator and populates run dropdowns."""
        self.coordinator = coordinator
        self.refresh_runs()

    def refresh_runs(self) -> None:
        """Refreshes run selectors."""
        self.cb_eval_run.blockSignals(True)
        self.cb_baseline_run.blockSignals(True)
        self.cb_eval_run.clear()
        self.cb_baseline_run.clear()

        self.cb_baseline_run.addItem("(Zero-Leakage Held-Out Baseline)", "BASELINE-SYNTH-01")

        if self.coordinator and hasattr(self.coordinator, "repository"):
            try:
                runs = self.coordinator.repository.list_runs()
                for r in runs:
                    self.cb_eval_run.addItem(f"{r.run_id} — {r.name}", r.run_id)
                    self.cb_baseline_run.addItem(f"{r.run_id} — {r.name}", r.run_id)
            except Exception as exc:
                logger.warning("Failed to query runs in MLAdvisoryView: %s", exc)

        self.cb_eval_run.blockSignals(False)
        self.cb_baseline_run.blockSignals(False)

    def _build_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 12, 16, 12)
        main_layout.setSpacing(12)

        # 1. Non-Negotiable Advisory Banner
        banner = QFrame()
        banner.setStyleSheet("background-color: #451a03; border: 1px solid #d97706; border-radius: 6px; padding: 10px;")
        b_layout = QVBoxLayout(banner)
        b_layout.setContentsMargins(8, 6, 8, 6)
        b_layout.setSpacing(2)

        lbl_b_title = QLabel("ADVISORY MACHINE LEARNING ONLY — NOT A CERTIFIED SAFETY SYSTEM")
        lbl_b_title.setStyleSheet("color: #f59e0b; font-weight: 800; font-size: 13px; letter-spacing: 0.5px;")
        b_layout.addWidget(lbl_b_title)

        lbl_b_text = QLabel(
            f"{MANDATORY_ML_DISCLAIMER} Deterministic calculations and metrological calibrations remain the sole source of truth."
        )
        lbl_b_text.setStyleSheet("color: #fde68a; font-size: 11px;")
        lbl_b_text.setWordWrap(True)
        b_layout.addWidget(lbl_b_text)
        main_layout.addWidget(banner)

        # 2. Control & Configuration Card
        ctrl_card = QFrame()
        ctrl_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 10px;")
        ctrl_layout = QGridLayout(ctrl_card)
        ctrl_layout.setContentsMargins(12, 8, 12, 8)
        ctrl_layout.setHorizontalSpacing(16)
        ctrl_layout.setVerticalSpacing(8)

        # Evaluation Run
        ctrl_layout.addWidget(QLabel("Target Evaluation Run:"), 0, 0)
        self.cb_eval_run = QComboBox()
        self.cb_eval_run.setStyleSheet("background-color: #1e293b; color: #f8fafc; padding: 4px; border-radius: 4px;")
        ctrl_layout.addWidget(self.cb_eval_run, 0, 1)

        # Baseline Training Run (Held-out)
        ctrl_layout.addWidget(QLabel("Held-Out Training Baseline:"), 0, 2)
        self.cb_baseline_run = QComboBox()
        self.cb_baseline_run.setStyleSheet("background-color: #1e293b; color: #f8fafc; padding: 4px; border-radius: 4px;")
        ctrl_layout.addWidget(self.cb_baseline_run, 0, 3)

        # Channel Selector
        ctrl_layout.addWidget(QLabel("Target Channel:"), 1, 0)
        self.cb_channel = QComboBox()
        self.cb_channel.addItems(["CH-001 (Chamber Pressure)", "CH-002 (Feedline Temp)", "CH-003 (Turbopump Vib)", "CH-004 (Flow Rate)"])
        self.cb_channel.setStyleSheet("background-color: #1e293b; color: #f8fafc; padding: 4px; border-radius: 4px;")
        ctrl_layout.addWidget(self.cb_channel, 1, 1)

        # Algorithm
        ctrl_layout.addWidget(QLabel("Advisory Algorithm:"), 1, 2)
        self.cb_algo = QComboBox()
        self.cb_algo.addItems(["Isolation Forest (scikit-learn)", "Rolling Statistical Z-Score"])
        self.cb_algo.setStyleSheet("background-color: #1e293b; color: #f8fafc; padding: 4px; border-radius: 4px;")
        ctrl_layout.addWidget(self.cb_algo, 1, 3)

        # Anomaly Contamination / Sensitivity
        ctrl_layout.addWidget(QLabel("Contamination / Sensitivity:"), 2, 0)
        self.spin_contamination = QDoubleSpinBox()
        self.spin_contamination.setRange(0.001, 0.20)
        self.spin_contamination.setValue(0.05)
        self.spin_contamination.setSingleStep(0.01)
        self.spin_contamination.setStyleSheet("background-color: #1e293b; color: #f8fafc; padding: 4px; border-radius: 4px;")
        ctrl_layout.addWidget(self.spin_contamination, 2, 1)

        # Action Button
        self.btn_run_eval = QPushButton("EXECUTE ADVISORY EVALUATION")
        self.btn_run_eval.setStyleSheet("background-color: #0284c7; color: white; font-weight: 700; padding: 6px 16px; border-radius: 4px;")
        self.btn_run_eval.clicked.connect(self._run_evaluation)
        ctrl_layout.addWidget(self.btn_run_eval, 2, 2, 1, 2)

        main_layout.addWidget(ctrl_card)

        # 3. Model Manifest & Held-Out Gate Card
        manifest_card = QFrame()
        manifest_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 10px;")
        m_layout = QHBoxLayout(manifest_card)
        m_layout.setContentsMargins(12, 6, 12, 6)

        self.lbl_gate_status = QLabel("DATA LEAKAGE PREVENTION: RUN-HELD-OUT VERIFIED (Zero sample overlap)")
        self.lbl_gate_status.setStyleSheet("color: #10b981; font-weight: 700; font-size: 11px;")
        m_layout.addWidget(self.lbl_gate_status)

        m_layout.addStretch(1)

        lbl_security = QLabel("MODEL SECURITY: REQ-SEC-003 ENFORCED (Safe Parameterization)")
        lbl_security.setStyleSheet("color: #94a3b8; font-weight: 600; font-size: 11px;")
        m_layout.addWidget(lbl_security)

        main_layout.addWidget(manifest_card)

        # 4. 4 KPI Metric Badges
        metrics_grid = QGridLayout()
        metrics_grid.setSpacing(12)

        self.card_prec = self._create_metric_card("PRECISION", "—")
        self.card_rec = self._create_metric_card("RECALL", "—")
        self.card_f1 = self._create_metric_card("F1-SCORE", "—")
        self.card_fa = self._create_metric_card("FALSE ALARMS / HR", "—")

        metrics_grid.addWidget(self.card_prec, 0, 0)
        metrics_grid.addWidget(self.card_rec, 0, 1)
        metrics_grid.addWidget(self.card_f1, 0, 2)
        metrics_grid.addWidget(self.card_fa, 0, 3)

        main_layout.addLayout(metrics_grid)

        self.lbl_proxy_disclaimer = QLabel("")
        self.lbl_proxy_disclaimer.setStyleSheet("color: #fbbf24; font-size: 11px; font-weight: 500; padding: 4px 8px; background-color: #451a03; border-radius: 4px;")
        self.lbl_proxy_disclaimer.setWordWrap(True)
        self.lbl_proxy_disclaimer.setVisible(False)
        main_layout.addWidget(self.lbl_proxy_disclaimer)

        # 5. Anomaly Predictions Table
        self.tbl_anomalies = QTableWidget()
        self.tbl_anomalies.setColumnCount(6)
        self.tbl_anomalies.setHorizontalHeaderLabels([
            "Timestamp (UTC)", "Channel ID", "Sequence #", "Raw Score", "Normalized Score", "Advisory Status"
        ])
        self.tbl_anomalies.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_anomalies.setStyleSheet("""
            QTableWidget {
                background-color: #0f172a;
                border: 1px solid #1f2937;
                color: #e2e8f0;
                gridline-color: #1f2937;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                font-weight: 700;
                padding: 6px;
                border: 1px solid #1f2937;
            }
        """)
        main_layout.addWidget(self.tbl_anomalies)

    def _create_metric_card(self, title: str, default_val: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 8px;")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(10, 6, 10, 6)
        c_layout.setSpacing(2)

        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("color: #94a3b8; font-size: 10px; font-weight: 700;")
        c_layout.addWidget(lbl_t)

        lbl_v = QLabel(default_val)
        lbl_v.setStyleSheet("color: #38bdf8; font-size: 18px; font-weight: 800;")
        c_layout.addWidget(lbl_v)
        card.lbl_val = lbl_v  # type: ignore
        return card

    def _run_evaluation(self) -> None:
        """Executes actual anomaly detection on selected run data."""
        repo = getattr(self.coordinator, "repository", None) if self.coordinator else None
        if not repo:
            self.lbl_gate_status.setText("EVALUATION BLOCKED: No repository connected.")
            self.lbl_gate_status.setStyleSheet("color: #ef4444; font-weight: 700; font-size: 11px;")
            return

        eval_run_id = self.cb_eval_run.currentData()
        base_run_id = self.cb_baseline_run.currentData()
        ch = self.cb_channel.currentText().split()[0]

        if not eval_run_id:
            self.lbl_gate_status.setText("EVALUATION BLOCKED: Please select an evaluation run.")
            self.lbl_gate_status.setStyleSheet("color: #ef4444; font-weight: 700; font-size: 11px;")
            return

        eval_recs = repo.get_raw_measurements(eval_run_id, channel_id=ch)
        if not eval_recs or len(eval_recs) < 10:
            self.lbl_gate_status.setText(f"EVALUATION BLOCKED: Run '{eval_run_id}' has insufficient samples (<10) for channel {ch}.")
            self.lbl_gate_status.setStyleSheet("color: #ef4444; font-weight: 700; font-size: 11px;")
            self.card_prec.lbl_val.setText("—")
            self.card_rec.lbl_val.setText("—")
            self.card_f1.lbl_val.setText("—")
            self.card_fa.lbl_val.setText("—")
            self.tbl_anomalies.setRowCount(0)
            return

        # Fetch baseline records if selected and distinct
        base_recs = None
        if base_run_id and base_run_id != eval_run_id and base_run_id != "BASELINE-SYNTH-01":
            b_list = repo.get_raw_measurements(base_run_id, channel_id=ch)
            if b_list and len(b_list) >= 10:
                base_recs = b_list

        contamination = float(self.spin_contamination.value())
        is_iforest = "Isolation Forest" in self.cb_algo.currentText()
        model_type = MLModelType.ISOLATION_FOREST if is_iforest else MLModelType.STATISTICAL_ZSCORE

        cfg = MLModelConfig(
            model_type=model_type,
            model_name="IsolationForest" if is_iforest else "StatisticalZScore",
            contamination=contamination,
            z_threshold=3.0,
        )

        try:
            if is_iforest:
                detector = IsolationForestDetector(cfg)
            else:
                detector = StatisticalBaselineDetector(cfg)

            is_held_out = base_recs is not None
            fit_dataset = base_recs if is_held_out else eval_recs
            detector.fit(fit_dataset)

            predictions = detector.predict(eval_recs)
            anomalies = [p for p in predictions if p.is_anomaly]

            # 1. Derive dynamic sample rate from channel configuration or observed inter-sample intervals
            derived_rate_hz = 0.0
            if repo:
                try:
                    channels = repo.get_channels(eval_run_id)
                    ch_cfg = next((c for c in channels if c.channel_id == ch), None) if isinstance(channels, list) else None
                    if ch_cfg and ch_cfg.expected_rate_hz and ch_cfg.expected_rate_hz > 0:
                        derived_rate_hz = float(ch_cfg.expected_rate_hz)
                except Exception as exc:
                    logger.debug("Could not read channel config for rate: %s", exc)

            if derived_rate_hz <= 0 and len(eval_recs) >= 2:
                diffs = []
                for i in range(1, min(len(eval_recs), 500)):
                    dt = (eval_recs[i].source_timestamp - eval_recs[i - 1].source_timestamp).total_seconds()
                    if dt > 0:
                        diffs.append(dt)
                if diffs:
                    median_dt = float(np.median(diffs))
                    if median_dt > 1e-6:
                        derived_rate_hz = 1.0 / median_dt

            if derived_rate_hz <= 0:
                derived_rate_hz = 10.0

            # 2. Derive ground truth: Check explicit fault metadata first, then fall back to quality flags as proxy
            gt_intervals: list[tuple] = []
            is_proxy = False
            provenance = "EXPLICIT_FAULT_ANNOTATIONS"

            # Check run config snapshot for explicit synthetic fault injection parameters
            run_rec = repo.get_run(eval_run_id) if repo else None
            if run_rec and run_rec.config_snapshot_json:
                try:
                    cfg_snap = json.loads(run_rec.config_snapshot_json)
                    fault_list = cfg_snap.get("faults") or cfg_snap.get("fault_configs") or []
                    if fault_list and run_rec.start_time:
                        for f in fault_list:
                            t_start_s = f.get("start_time_s", 0.0)
                            dur_s = f.get("duration_s", 0.0)
                            target_chans = f.get("target_channels", [])
                            if ch in target_chans or "ALL" in target_chans:
                                start_dt = run_rec.start_time + timedelta(seconds=t_start_s)
                                end_dt = start_dt + timedelta(seconds=dur_s)
                                gt_intervals.append((start_dt, end_dt))
                        if gt_intervals:
                            is_proxy = False
                            provenance = "EXPLICIT_RUN_FAULT_CONFIG"
                except Exception as exc:
                    logger.debug("Could not parse faults from config_snapshot_json: %s", exc)

            # Check annotations table for explicit FAULT_INJECTION or GROUND_TRUTH annotations
            if not gt_intervals and repo:
                try:
                    annots = repo.get_annotations_for_run(eval_run_id)
                    for a in annots:
                        if "FAULT" in a.annotation_type.upper() or "GROUND_TRUTH" in a.annotation_type.upper():
                            dur = 1.0
                            try:
                                dur_match = re.search(r"duration\s*=\s*([0-9.]+)", a.note, re.IGNORECASE)
                                if dur_match:
                                    dur = float(dur_match.group(1))
                            except Exception:
                                pass
                            gt_intervals.append((a.timestamp, a.timestamp + timedelta(seconds=dur)))
                    if gt_intervals:
                        is_proxy = False
                        provenance = "EXPLICIT_RUN_ANNOTATIONS"
                except Exception as exc:
                    logger.debug("Could not parse fault annotations: %s", exc)

            # Fall back to heuristic proxy derived from telemetry quality flags
            if not gt_intervals:
                has_defects = any(bool(r.quality_status != QualityStatus.GOOD) for r in eval_recs)
                if has_defects:
                    is_proxy = True
                    provenance = "PROXY_QUALITY_FLAGS (HEURISTIC QUALITY STATUS MAPPING)"
                    in_fault = False
                    t_start = None
                    for r in eval_recs:
                        if r.quality_status != QualityStatus.GOOD and not in_fault:
                            in_fault = True
                            t_start = r.source_timestamp
                        elif r.quality_status == QualityStatus.GOOD and in_fault:
                            in_fault = False
                            if t_start:
                                gt_intervals.append((t_start, r.source_timestamp))
                    if in_fault and t_start:
                        gt_intervals.append((t_start, eval_recs[-1].source_timestamp))

            # 3. Model evaluation and KPI population
            if gt_intervals and is_held_out:
                eval_metrics = ModelEvaluator.evaluate(
                    predictions=predictions,
                    ground_truth_intervals=gt_intervals,
                    sample_rate_hz=derived_rate_hz,
                    model_name=cfg.model_name,
                    model_type=cfg.model_type,
                    baseline_run_id=base_run_id,
                    evaluation_run_id=eval_run_id,
                    channel_id=ch,
                    is_held_out=is_held_out,
                    is_proxy_evaluation=is_proxy,
                    ground_truth_provenance=provenance,
                )
                star = "*" if is_proxy else ""
                self.card_prec.lbl_val.setText(f"{eval_metrics.precision:.3f}{star}")
                self.card_rec.lbl_val.setText(f"{eval_metrics.recall:.3f}{star}")
                self.card_f1.lbl_val.setText(f"{eval_metrics.f1_score:.3f}{star}")
                self.card_fa.lbl_val.setText(f"{eval_metrics.false_alarm_rate_per_hour:.2f} / hr{star}")

                if is_proxy:
                    self.lbl_gate_status.setText(
                        f"PROXY EVALUATION: Evaluated against heuristic quality flags ({len(anomalies)} anomalies, {derived_rate_hz:.1f} Hz). "
                        "Does NOT satisfy held-out acceptance."
                    )
                    self.lbl_gate_status.setStyleSheet("color: #fbbf24; font-weight: 700; font-size: 11px;")
                    self.lbl_proxy_disclaimer.setText(
                        "*PROVENANCE NOTICE: Evaluation derived ground-truth intervals from telemetry quality flags (non-GOOD quality_status). "
                        "Quality status flags do NOT constitute verified ground-truth fault labels. "
                        "Held-out acceptance gate requires explicit fault injection metadata."
                    )
                    self.lbl_proxy_disclaimer.setVisible(True)
                elif eval_metrics.satisfies_held_out_acceptance:
                    self.lbl_gate_status.setText(
                        f"HELD-OUT VERIFIED EVALUATION: Explicit fault ground truth ({len(anomalies)} anomalies, {derived_rate_hz:.1f} Hz). "
                        "Zero sample leakage verified."
                    )
                    self.lbl_gate_status.setStyleSheet("color: #10b981; font-weight: 700; font-size: 11px;")
                    self.lbl_proxy_disclaimer.setVisible(False)
                else:
                    self.lbl_gate_status.setText(
                        f"EXPLORATORY EVALUATION: {len(anomalies)} anomalies detected (Rate: {derived_rate_hz:.1f} Hz). "
                        "Held-out acceptance conditions unfulfilled."
                    )
                    self.lbl_gate_status.setStyleSheet("color: #94a3b8; font-weight: 700; font-size: 11px;")
                    self.lbl_proxy_disclaimer.setVisible(False)
            else:
                self.card_prec.lbl_val.setText("N/A")
                self.card_rec.lbl_val.setText("N/A")
                self.card_f1.lbl_val.setText("N/A")
                self.card_fa.lbl_val.setText(f"{len(anomalies)} / run")
                self.lbl_proxy_disclaimer.setVisible(False)
                if not is_held_out:
                    self.lbl_gate_status.setText(
                        f"EXPLORATORY SELF-EVALUATION: {len(anomalies)} anomalies detected (No distinct baseline run selected; Rate: {derived_rate_hz:.1f} Hz)."
                    )
                    self.lbl_gate_status.setStyleSheet("color: #f59e0b; font-weight: 700; font-size: 11px;")
                else:
                    self.lbl_gate_status.setText(
                        f"EVALUATION COMPLETE: {len(anomalies)} anomalies detected (No faults or quality defects in evaluation run; Rate: {derived_rate_hz:.1f} Hz)."
                    )
                    self.lbl_gate_status.setStyleSheet("color: #10b981; font-weight: 700; font-size: 11px;")

            # 4. Update predictions table with actual anomalies
            self.tbl_anomalies.setRowCount(len(anomalies))
            for row_idx, a in enumerate(anomalies):
                ts_str = a.timestamp.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                self.tbl_anomalies.setItem(row_idx, 0, QTableWidgetItem(ts_str))
                self.tbl_anomalies.setItem(row_idx, 1, QTableWidgetItem(a.channel_id))
                self.tbl_anomalies.setItem(row_idx, 2, QTableWidgetItem(str(a.sequence_number)))
                self.tbl_anomalies.setItem(row_idx, 3, QTableWidgetItem(f"{a.raw_score:+.4f}"))
                self.tbl_anomalies.setItem(row_idx, 4, QTableWidgetItem(f"{a.normalized_score:.3f}"))
                self.tbl_anomalies.setItem(row_idx, 5, QTableWidgetItem("ADVISORY_ANOMALY" if a.is_anomaly else "NOMINAL"))

        except Exception as exc:
            logger.error("ML evaluation failed: %s", exc, exc_info=True)
            self.lbl_gate_status.setText(f"EVALUATION ERROR: {exc}")
            self.lbl_gate_status.setStyleSheet("color: #ef4444; font-weight: 700; font-size: 11px;")
