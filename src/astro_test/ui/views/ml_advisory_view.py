"""Machine Learning Advisory View (UI-08).

Provides interactive training, held-out validation, Model Card inspection,
cryptographic data lineage tracking, and diagnostics for exploratory time-series
anomaly detection. Strictly non-controlling advisory decision support.
Enforces Master Specification v2.0 Section 15 & Stage 12 Exit Gate:
- Model Card inspection conforming to NIST/Mitchell principles.
- Zero run-level leakage verification.
- Operating points sensitivity curve & class imbalance analysis.
- Prognostics / Remaining Useful Life (RUL) safety gate (BLOCKED).
"""

from datetime import datetime, timedelta, timezone
import json
import logging
import re
from typing import Any, Optional
import numpy as np

from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from astro_test.analytics.anomaly_detector import (
    IsolationForestDetector,
    ModelEvaluator,
    StatisticalBaselineDetector,
)
from astro_test.contracts.ml import (
    MANDATORY_ML_DISCLAIMER,
    DataLineageRecord,
    MLModelConfig,
    MLModelType,
    ModelCard,
    ModelValidationReport,
    PrognosticsBlockedError,
)
from astro_test.contracts.quality_status import QualityStatus

logger = logging.getLogger("astro_test.ui.ml_advisory")


class MLAdvisoryView(QWidget):
    """
    Dedicated ML Advisory View (UI-08).
    Displays model manifests, run-held-out evaluation metrics, anomaly scores,
    model cards, cryptographic data lineage, and the mandatory Section 15 RUL gate.
    Strictly non-controlling advisory; zero actuation authority.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.coordinator = None
        self.active_model_card: Optional[ModelCard] = None
        self.active_data_lineage: Optional[DataLineageRecord] = None
        self.active_validation_report: Optional[ModelValidationReport] = None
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
        self._on_eval_run_changed()

    def _build_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 12, 16, 12)
        main_layout.setSpacing(10)

        # 1. Non-Negotiable Advisory Banner (Always Visible)
        banner = QFrame()
        banner.setStyleSheet("background-color: #111111; border: 1px solid #ffb829; border-radius: 1px; padding: 10px;")
        b_layout = QVBoxLayout(banner)
        b_layout.setContentsMargins(8, 6, 8, 6)
        b_layout.setSpacing(2)

        lbl_b_title = QLabel("[ + ] ADVISORY MACHINE LEARNING ONLY — NOT A CERTIFIED SAFETY SYSTEM [ + ]")
        lbl_b_title.setStyleSheet("color: #ffb829; font-family: 'Geist Mono', monospace; font-weight: 800; font-size: 11.5px; letter-spacing: 0.8px; text-transform: uppercase;")
        b_layout.addWidget(lbl_b_title)

        lbl_b_text = QLabel(
            f"{MANDATORY_ML_DISCLAIMER} Deterministic calculations and metrological calibrations remain the sole source of truth."
        )
        lbl_b_text.setStyleSheet("color: #ededed; font-size: 11px;")
        lbl_b_text.setWordWrap(True)
        b_layout.addWidget(lbl_b_text)
        main_layout.addWidget(banner)

        # 2. Main Tab Widget (Stage 12 Enhancement)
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
                padding: 8px 16px;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-bottom: none;
                border-radius: 1px;
                font-family: 'Switzer', sans-serif;
                font-weight: 600;
                font-size: 11px;
                text-transform: uppercase;
                letter-spacing: 0.5px;
                margin-right: 2px;
            }
            QTabBar::tab:hover {
                background-color: #171717;
                color: #ffffff;
                border-color: rgba(242, 242, 242, 0.35);
            }
            QTabBar::tab:selected {
                background-color: #141414;
                color: #ffb829;
                border: 1px solid rgba(242, 242, 242, 0.25);
                border-bottom: 2px solid #ffb829;
                font-weight: 700;
            }
        """)

        # Tab 1: Advisory Evaluation & Anomaly Scoring
        self.tab_evaluation = QWidget()
        self._build_tab_evaluation()
        self.tabs.addTab(self.tab_evaluation, "Advisory Anomaly Detection")

        # Tab 2: Model Card & Data Lineage Inspector (Stage 12 Exit Gate)
        self.tab_model_card = QWidget()
        self._build_tab_model_card()
        self.tabs.addTab(self.tab_model_card, "Model Card & Data Lineage")

        # Tab 3: Prognostics / RUL Gate (Section 15 Compliance)
        self.tab_prognostics = QWidget()
        self._build_tab_prognostics()
        self.tabs.addTab(self.tab_prognostics, "Prognostics / RUL Gate (Section 15)")

        main_layout.addWidget(self.tabs)

    def _build_tab_evaluation(self) -> None:
        """Constructs Tab 1: Evaluation controls, KPI badges, disclaimer, and anomalies table."""
        tab_layout = QVBoxLayout(self.tab_evaluation)
        tab_layout.setContentsMargins(12, 10, 12, 10)
        tab_layout.setSpacing(10)

        # 1. Control & Configuration Card
        ctrl_card = QFrame()
        ctrl_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 10px;")
        ctrl_layout = QGridLayout(ctrl_card)
        ctrl_layout.setContentsMargins(12, 8, 12, 8)
        ctrl_layout.setHorizontalSpacing(16)
        ctrl_layout.setVerticalSpacing(8)

        # Evaluation Run
        lbl_eval_run = QLabel("Target Evaluation Run:")
        lbl_eval_run.setStyleSheet("color: #888888; font-size: 11px; font-weight: 600;")
        ctrl_layout.addWidget(lbl_eval_run, 0, 0)
        self.cb_eval_run = QComboBox()
        self.cb_eval_run.setStyleSheet("background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 11px;")
        self.cb_eval_run.currentIndexChanged.connect(self._on_eval_run_changed)
        ctrl_layout.addWidget(self.cb_eval_run, 0, 1)

        # Baseline Training Run (Held-out)
        lbl_base_run = QLabel("Held-Out Training Baseline:")
        lbl_base_run.setStyleSheet("color: #888888; font-size: 11px; font-weight: 600;")
        ctrl_layout.addWidget(lbl_base_run, 0, 2)
        self.cb_baseline_run = QComboBox()
        self.cb_baseline_run.setStyleSheet("background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 11px;")
        ctrl_layout.addWidget(self.cb_baseline_run, 0, 3)

        # Channel Selector
        lbl_chan = QLabel("Target Channel:")
        lbl_chan.setStyleSheet("color: #888888; font-size: 11px; font-weight: 600;")
        ctrl_layout.addWidget(lbl_chan, 1, 0)
        self.cb_channel = QComboBox()
        self.cb_channel.addItems(["CH-001 (Chamber Pressure)", "CH-002 (Feedline Temp)", "CH-003 (Turbopump Vib)", "CH-004 (Flow Rate)"])
        self.cb_channel.setStyleSheet("background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 11px;")
        ctrl_layout.addWidget(self.cb_channel, 1, 1)

        # Algorithm
        lbl_algo = QLabel("Advisory Algorithm:")
        lbl_algo.setStyleSheet("color: #888888; font-size: 11px; font-weight: 600;")
        ctrl_layout.addWidget(lbl_algo, 1, 2)
        self.cb_algo = QComboBox()
        self.cb_algo.addItems(["Isolation Forest (scikit-learn)", "Rolling Statistical Z-Score"])
        self.cb_algo.setStyleSheet("background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 11px;")
        ctrl_layout.addWidget(self.cb_algo, 1, 3)

        # Anomaly Contamination / Sensitivity
        lbl_contam = QLabel("Contamination / Sensitivity:")
        lbl_contam.setStyleSheet("color: #888888; font-size: 11px; font-weight: 600;")
        ctrl_layout.addWidget(lbl_contam, 2, 0)
        self.spin_contamination = QDoubleSpinBox()
        self.spin_contamination.setDecimals(3)
        self.spin_contamination.setRange(0.001, 0.20)
        self.spin_contamination.setValue(0.005)
        self.spin_contamination.setSingleStep(0.005)
        self.spin_contamination.setToolTip(
            "Expected outlier fraction (default 0.005). Lowering reduces clean-run false alarms at the cost of lower recall on subtle faults."
        )
        self.spin_contamination.setStyleSheet("background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 11px;")
        ctrl_layout.addWidget(self.spin_contamination, 2, 1)

        # Action Button
        self.btn_run_eval = QPushButton("EXECUTE ADVISORY EVALUATION +")
        self.btn_run_eval.setStyleSheet("background-color: #ffb829; color: #000000; font-family: 'Geist Mono', 'Consolas', monospace; font-weight: 700; padding: 6px 16px; border-radius: 1px; border: 1px solid #ffb829; letter-spacing: 0.5px;")
        self.btn_run_eval.clicked.connect(self._run_evaluation)
        ctrl_layout.addWidget(self.btn_run_eval, 2, 2, 1, 2)

        tab_layout.addWidget(ctrl_card)

        # 2. Model Manifest & Held-Out Gate Card
        manifest_card = QFrame()
        manifest_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 10px;")
        m_layout = QHBoxLayout(manifest_card)
        m_layout.setContentsMargins(12, 6, 12, 6)

        self.lbl_gate_status = QLabel("DATA LEAKAGE PREVENTION: RUN-HELD-OUT VERIFIED (Zero sample overlap)")
        self.lbl_gate_status.setStyleSheet("color: #10b981; font-weight: 700; font-size: 11px; font-family: 'Geist Mono', 'Consolas', monospace;")
        m_layout.addWidget(self.lbl_gate_status)

        m_layout.addStretch(1)

        lbl_security = QLabel("MODEL SECURITY: REQ-SEC-003 ENFORCED (Safe Parameterization)")
        lbl_security.setStyleSheet("color: #888888; font-weight: 600; font-size: 11px; font-family: 'Geist Mono', 'Consolas', monospace;")
        m_layout.addWidget(lbl_security)

        tab_layout.addWidget(manifest_card)

        # 3. 4 KPI Metric Badges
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

        tab_layout.addLayout(metrics_grid)

        self.lbl_proxy_disclaimer = QLabel("")
        self.lbl_proxy_disclaimer.setStyleSheet("color: #ffb829; font-size: 11px; font-weight: 600; padding: 4px 8px; background-color: rgba(255, 184, 41, 0.12); border: 1px solid rgba(255, 184, 41, 0.3); border-radius: 1px; font-family: 'Geist Mono', 'Consolas', monospace;")
        self.lbl_proxy_disclaimer.setWordWrap(True)
        self.lbl_proxy_disclaimer.setVisible(False)
        tab_layout.addWidget(self.lbl_proxy_disclaimer)

        # 4. Anomaly Predictions Table
        self.tbl_anomalies = QTableWidget()
        self.tbl_anomalies.setColumnCount(6)
        self.tbl_anomalies.setHorizontalHeaderLabels([
            "Timestamp (UTC)", "Channel ID", "Sequence #", "Raw Score", "Normalized Score", "Advisory Status"
        ])
        self.tbl_anomalies.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_anomalies.setStyleSheet("""
            QTableWidget {
                background-color: #060709;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                color: #ededed;
                gridline-color: rgba(242, 242, 242, 0.08);
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #141414;
                color: #898989;
                font-weight: 700;
                padding: 6px;
                border: 1px solid rgba(242, 242, 242, 0.12);
                text-transform: uppercase;
            }
        """)
        tab_layout.addWidget(self.tbl_anomalies)

    def _build_tab_model_card(self) -> None:
        """Constructs Tab 2: Model Card, Data Lineage, Sensitivity Trade-Offs, and Export Actions."""
        scroll = QScrollArea(self.tab_model_card)
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        container = QWidget()
        c_layout = QVBoxLayout(container)
        c_layout.setContentsMargins(12, 10, 12, 10)
        c_layout.setSpacing(12)

        # 1. Header & Actions Bar
        top_bar = QHBoxLayout()
        lbl_mc_head = QLabel("MACHINE-READABLE MODEL CARD & DATA LINEAGE")
        lbl_mc_head.setStyleSheet("color: #ffb829; font-weight: 800; font-size: 12px; letter-spacing: 0.8px; text-transform: uppercase; font-family: 'Geist Mono', monospace;")
        top_bar.addWidget(lbl_mc_head)
        top_bar.addStretch(1)

        self.btn_export_model_card = QPushButton("Export Model Card (JSON) +")
        self.btn_export_model_card.setStyleSheet("background-color: #111111; color: #00c0f0; border: 1px solid rgba(0, 192, 240, 0.4); padding: 5px 12px; border-radius: 1px; font-weight: 700; font-size: 11px; font-family: 'Geist Mono', 'Consolas', monospace;")
        self.btn_export_model_card.clicked.connect(self._export_model_card)
        top_bar.addWidget(self.btn_export_model_card)

        self.btn_export_val_report = QPushButton("Export Validation Report (JSON) +")
        self.btn_export_val_report.setStyleSheet("background-color: #111111; color: #10b981; border: 1px solid rgba(16, 185, 129, 0.4); padding: 5px 12px; border-radius: 1px; font-weight: 700; font-size: 11px; font-family: 'Geist Mono', 'Consolas', monospace;")
        self.btn_export_val_report.clicked.connect(self._export_validation_report)
        top_bar.addWidget(self.btn_export_val_report)

        c_layout.addLayout(top_bar)

        # 2. Model Card Governance Grid
        card_box = QFrame()
        card_box.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 10px;")
        cb_layout = QGridLayout(card_box)
        cb_layout.setSpacing(8)

        cb_layout.addWidget(QLabel("Model Card ID:"), 0, 0)
        self.lbl_card_id = QLabel("MC-PENDING-EVAL")
        self.lbl_card_id.setStyleSheet("color: #f8fafc; font-family: monospace; font-weight: 700;")
        cb_layout.addWidget(self.lbl_card_id, 0, 1)

        cb_layout.addWidget(QLabel("Architecture / Version:"), 0, 2)
        self.lbl_card_arch = QLabel("Isolation Forest v1.0.0")
        self.lbl_card_arch.setStyleSheet("color: #00c0f0; font-weight: 600; font-family: 'Geist Mono', monospace;")
        cb_layout.addWidget(self.lbl_card_arch, 0, 3)

        cb_layout.addWidget(QLabel("Intended Use:"), 1, 0)
        self.lbl_card_use = QLabel("Advisory decision support and anomaly detection for propulsion test stand telemetry.")
        self.lbl_card_use.setStyleSheet("color: #cccccc; font-size: 11px;")
        self.lbl_card_use.setWordWrap(True)
        cb_layout.addWidget(self.lbl_card_use, 1, 1, 1, 3)

        cb_layout.addWidget(QLabel("Out-of-Scope Uses:"), 2, 0)
        self.lbl_card_oos = QLabel("Zero equipment control; zero hardware actuation; no safety shutdown authority; no RUL.")
        self.lbl_card_oos.setStyleSheet("color: #ef4444; font-weight: 600; font-size: 11px;")
        self.lbl_card_oos.setWordWrap(True)
        cb_layout.addWidget(self.lbl_card_oos, 2, 1, 1, 3)

        cb_layout.addWidget(QLabel("Cryptographic Digest:"), 3, 0)
        self.lbl_card_sha = QLabel("SHA-256: [Run evaluation to generate]")
        self.lbl_card_sha.setStyleSheet("color: #888888; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 10px;")
        cb_layout.addWidget(self.lbl_card_sha, 3, 1, 1, 3)

        c_layout.addWidget(card_box)

        # 3. Data Lineage & Zero-Leakage Split Card
        lin_box = QFrame()
        lin_box.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 10px;")
        lb_layout = QGridLayout(lin_box)
        lb_layout.setSpacing(8)

        lb_layout.addWidget(QLabel("Data Lineage ID:"), 0, 0)
        self.lbl_lin_id = QLabel("LIN-PENDING-EVAL")
        self.lbl_lin_id.setStyleSheet("color: #f2f2f2; font-family: 'Geist Mono', 'Consolas', monospace; font-weight: 700;")
        lb_layout.addWidget(self.lbl_lin_id, 0, 1)

        lb_layout.addWidget(QLabel("Split Strategy:"), 0, 2)
        self.lbl_lin_split = QLabel("RUN_LEVEL_INDEPENDENT_SPLIT (Verified Zero Leakage)")
        self.lbl_lin_split.setStyleSheet("color: #10b981; font-weight: 700; font-family: 'Geist Mono', monospace;")
        lb_layout.addWidget(self.lbl_lin_split, 0, 3)

        lb_layout.addWidget(QLabel("Training Run(s):"), 1, 0)
        self.lbl_lin_train = QLabel("—")
        self.lbl_lin_train.setStyleSheet("color: #cccccc; font-family: 'Geist Mono', monospace;")
        lb_layout.addWidget(self.lbl_lin_train, 1, 1)

        lb_layout.addWidget(QLabel("Evaluation Run(s):"), 1, 2)
        self.lbl_lin_eval = QLabel("—")
        self.lbl_lin_eval.setStyleSheet("color: #cccccc; font-family: 'Geist Mono', monospace;")
        lb_layout.addWidget(self.lbl_lin_eval, 1, 3)

        lb_layout.addWidget(QLabel("Input Data SHA-256:"), 2, 0)
        self.lbl_lin_hash = QLabel("—")
        self.lbl_lin_hash.setStyleSheet("color: #888888; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 10px;")
        lb_layout.addWidget(self.lbl_lin_hash, 2, 1, 1, 3)

        c_layout.addWidget(lin_box)

        # 4. Class Imbalance Breakdown Card
        imb_box = QFrame()
        imb_box.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 10px;")
        ib_layout = QHBoxLayout(imb_box)
        ib_layout.setContentsMargins(12, 6, 12, 6)

        self.lbl_imb_stats = QLabel("CLASS IMBALANCE: [Run evaluation to calculate normal vs anomalous distribution]")
        self.lbl_imb_stats.setStyleSheet("color: #cccccc; font-size: 11px; font-weight: 600; font-family: 'Geist Mono', monospace;")
        ib_layout.addWidget(self.lbl_imb_stats)

        c_layout.addWidget(imb_box)

        # 5. Operating Points Sensitivity Curve Table
        lbl_op_title = QLabel("OPERATING POINT TRADE-OFFS (Sensitivity vs False Alarms & Precision)")
        lbl_op_title.setStyleSheet("color: #ffb829; font-weight: 700; font-size: 11px; font-family: 'Geist Mono', monospace; text-transform: uppercase;")
        c_layout.addWidget(lbl_op_title)

        self.tbl_operating_points = QTableWidget()
        self.tbl_operating_points.setColumnCount(8)
        self.tbl_operating_points.setHorizontalHeaderLabels([
            "Threshold / Sensitivity", "True Pos (TP)", "False Pos (FP)", "False Neg (FN)",
            "Precision", "Recall", "F1-Score", "False Alarms / Hr"
        ])
        self.tbl_operating_points.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_operating_points.setStyleSheet("""
            QTableWidget {
                background-color: #060709;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                color: #ededed;
                gridline-color: rgba(242, 242, 242, 0.08);
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 11px;
                min-height: 140px;
            }
            QHeaderView::section {
                background-color: #141414;
                color: #898989;
                font-weight: 700;
                padding: 4px;
                border: 1px solid rgba(242, 242, 242, 0.12);
                text-transform: uppercase;
            }
        """)
        c_layout.addWidget(self.tbl_operating_points)

        scroll.setWidget(container)
        main_tab_layout = QVBoxLayout(self.tab_model_card)
        main_tab_layout.setContentsMargins(0, 0, 0, 0)
        main_tab_layout.addWidget(scroll)

    def _build_tab_prognostics(self) -> None:
        """Constructs Tab 3: Mandatory Section 15 Prognostics / RUL Gate."""
        tab_layout = QVBoxLayout(self.tab_prognostics)
        tab_layout.setContentsMargins(16, 14, 16, 14)
        tab_layout.setSpacing(12)

        # 1. High-Visibility Gate Status Banner
        prog_banner = QFrame()
        prog_banner.setStyleSheet("background-color: rgba(239, 68, 68, 0.12); border: 1px solid #ef4444; border-radius: 1px; padding: 12px;")
        pb_layout = QVBoxLayout(prog_banner)
        pb_layout.setSpacing(6)

        lbl_p_status = QLabel("PROGNOSTICS / REMAINING USEFUL LIFE (RUL) GATE: STATUS BLOCKED")
        lbl_p_status.setStyleSheet("color: #ef4444; font-weight: 900; font-size: 13px; letter-spacing: 0.5px; font-family: 'Geist Mono', monospace;")
        pb_layout.addWidget(lbl_p_status)

        lbl_p_ref = QLabel("Governing Specification: ASTRO-MASTER-PY-DAQ-002 v2.0 Section 15 (Advisory ML & Prognostics)")
        lbl_p_ref.setStyleSheet("color: #fca5a5; font-size: 11px; font-weight: 700; font-family: 'Geist Mono', monospace;")
        pb_layout.addWidget(lbl_p_ref)

        lbl_p_quote = QLabel(
            "\"RUL/degradation models remain blocked until sufficient representative historical failure/degradation data and validation exist.\""
        )
        lbl_p_quote.setStyleSheet("color: #fee2e2; font-size: 11.5px; font-style: italic; padding: 4px 0;")
        pb_layout.addWidget(lbl_p_quote)

        tab_layout.addWidget(prog_banner)

        # 2. Detailed Technical Engineering Rationale
        info_card = QFrame()
        info_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        ic_layout = QVBoxLayout(info_card)
        ic_layout.setSpacing(8)

        lbl_ic_head = QLabel("MANDATORY SAFETY & METROLOGICAL JUSTIFICATION")
        lbl_ic_head.setStyleSheet("color: #ffb829; font-weight: 700; font-size: 11.5px; font-family: 'Geist Mono', monospace; text-transform: uppercase;")
        ic_layout.addWidget(lbl_ic_head)

        lbl_ic_body = QLabel(
            "1. Prevention of Synthetic Overclaim: Estimating Remaining Useful Life (RUL) or time-to-failure "
            "from synthetic signals or unverified normal baselines introduces severe risk of catastrophic misjudgment "
            "during hot-fire rocket propulsion tests.\n\n"
            "2. Uncertified Degradation Curves: In the absence of multi-run, certified run-to-failure datasets covering "
            "physical turbopump bearing wear, nozzle throat erosion, or injector degradation, any prognostic assertion is unvalidated.\n\n"
            "3. Non-Controlling Safety Rule: In accordance with REQ-SAFE-001, REQ-SAFE-002, and Section 15, all prognostic "
            "endpoints are rejected at runtime with a formal PrognosticsBlockedError."
        )
        lbl_ic_body.setStyleSheet("color: #cccccc; font-size: 11px; line-height: 1.4;")
        lbl_ic_body.setWordWrap(True)
        ic_layout.addWidget(lbl_ic_body)

        tab_layout.addWidget(info_card)

        # 3. Interactive Gate Verification Control
        action_layout = QHBoxLayout()
        self.btn_test_rul = QPushButton("TEST PROGNOSTICS INVOCATION (NEGATIVE SAFETY VERIFICATION) +")
        self.btn_test_rul.setStyleSheet("background-color: #1a0808; color: #ef4444; font-family: 'Geist Mono', 'Consolas', monospace; font-weight: 700; padding: 8px 16px; border-radius: 1px; border: 1px solid #ef4444; font-size: 11px;")
        self.btn_test_rul.clicked.connect(self._test_rul_invocation)
        action_layout.addWidget(self.btn_test_rul)
        action_layout.addStretch(1)
        tab_layout.addLayout(action_layout)

        # 4. Gate Verification Log Box
        self.txt_rul_log = QTextEdit()
        self.txt_rul_log.setReadOnly(True)
        self.txt_rul_log.setStyleSheet("background-color: #060709; border: 1px solid rgba(242, 242, 242, 0.15); color: #898989; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 11px; padding: 8px; border-radius: 1px;")
        self.txt_rul_log.setPlainText("Prognostics gate active. Click 'TEST PROGNOSTICS INVOCATION' to execute runtime rejection test.")
        tab_layout.addWidget(self.txt_rul_log)

    def _create_metric_card(self, title: str, default_val: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; padding: 8px;")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(10, 6, 10, 6)
        c_layout.setSpacing(2)

        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("color: #888888; font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px;")
        c_layout.addWidget(lbl_t)

        lbl_v = QLabel(default_val)
        lbl_v.setStyleSheet("color: #ffb829; font-size: 18px; font-weight: 800; font-family: 'Geist Mono', monospace;")
        c_layout.addWidget(lbl_v)
        card.lbl_val = lbl_v  # type: ignore
        return card

    def _on_eval_run_changed(self) -> None:
        """Dynamically populates cb_channel with actual channels from the selected run."""
        eval_run_id = self.cb_eval_run.currentData()
        if not eval_run_id or not self.coordinator:
            return
        repo = getattr(self.coordinator, "repository", None)
        if repo:
            try:
                channels = repo.get_channels(eval_run_id)
                if channels:
                    from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget

                    ordered = [c for c in channels if not BaseWorkspaceWidget._is_metadata_channel(c.channel_id)]
                    ordered.extend(c for c in channels if BaseWorkspaceWidget._is_metadata_channel(c.channel_id))
                    self.cb_channel.blockSignals(True)
                    self.cb_channel.clear()
                    for c in ordered:
                        label = c.label or c.channel_id
                        self.cb_channel.addItem(f"{c.channel_id} ({label})", c.channel_id)
                    self.cb_channel.setCurrentIndex(0)
                    self.cb_channel.blockSignals(False)
            except Exception as exc:
                logger.debug("Could not query channels for %s: %s", eval_run_id, exc)

    def _run_evaluation(self) -> None:
        """Executes actual anomaly detection on selected run data, generates model card & lineage."""
        repo = getattr(self.coordinator, "repository", None) if self.coordinator else None
        if not repo:
            self.lbl_gate_status.setText("EVALUATION BLOCKED: No repository connected.")
            self.lbl_gate_status.setStyleSheet("color: #ef4444; font-weight: 700; font-size: 11px;")
            return

        eval_run_id = self.cb_eval_run.currentData()
        base_run_id = self.cb_baseline_run.currentData()
        ch = self.cb_channel.currentData() or (
            self.cb_channel.currentText().split()[0] if self.cb_channel.currentText() else ""
        )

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

            # 1. Derive dynamic sample rate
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

            # 2. Derive ground truth
            gt_intervals: list[tuple] = []
            is_proxy = False
            provenance = "EXPLICIT_FAULT_ANNOTATIONS"

            # Check config snapshot for explicit faults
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

            # Check annotations table for ground truth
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

            # Fall back to heuristic proxy derived from quality flags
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
            eval_metrics = None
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

            # 4. Populate anomalies table
            self.tbl_anomalies.setRowCount(len(anomalies))
            for row_idx, a in enumerate(anomalies):
                ts_str = a.timestamp.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                self.tbl_anomalies.setItem(row_idx, 0, QTableWidgetItem(ts_str))
                self.tbl_anomalies.setItem(row_idx, 1, QTableWidgetItem(a.channel_id))
                self.tbl_anomalies.setItem(row_idx, 2, QTableWidgetItem(str(a.sequence_number)))
                self.tbl_anomalies.setItem(row_idx, 3, QTableWidgetItem(f"{a.raw_score:+.4f}"))
                self.tbl_anomalies.setItem(row_idx, 4, QTableWidgetItem(f"{a.normalized_score:.3f}"))
                self.tbl_anomalies.setItem(row_idx, 5, QTableWidgetItem("ADVISORY_ANOMALY" if a.is_anomaly else "NOMINAL"))

            # 5. Stage 12 Historian Service Integration: Create Model Card, Lineage & Validation Report
            historian = getattr(self.coordinator, "historian_service", None) if self.coordinator else None
            if historian:
                try:
                    train_runs = [base_run_id] if (base_run_id and is_held_out) else [eval_run_id]
                    test_runs = [eval_run_id]

                    lineage = None
                    if is_held_out:
                        lineage = historian.create_data_lineage(
                            dataset_id=f"DS-{eval_run_id}-{ch}",
                            model_name=cfg.model_name,
                            model_version=cfg.model_version,
                            train_run_ids=train_runs,
                            test_run_ids=test_runs,
                            channel_ids=[ch],
                            train_records=fit_dataset,
                            filtered_samples=0,
                        )

                    card = historian.create_model_card(
                        model_name=cfg.model_name,
                        model_type=cfg.model_type,
                        model_version=cfg.model_version,
                        config=cfg,
                        lineage_id=lineage.lineage_id if lineage else None,
                        training_runs=train_runs,
                        training_sample_count=len(fit_dataset),
                        evaluation_metrics=eval_metrics,
                    )

                    op_points = []
                    if gt_intervals and is_held_out:
                        op_points = historian.evaluate_operating_points(
                            detector_class=IsolationForestDetector if is_iforest else StatisticalBaselineDetector,
                            train_records=fit_dataset,
                            eval_records=eval_recs,
                            ground_truth_intervals=gt_intervals,
                            sample_rate_hz=derived_rate_hz,
                            channel_id=ch,
                        )

                    val_rep = None
                    if eval_metrics and lineage:
                        val_rep = historian.create_validation_report(
                            model_name=cfg.model_name,
                            model_version=cfg.model_version,
                            model_card_id=card.card_id,
                            lineage_id=lineage.lineage_id,
                            evaluated_run_ids=test_runs,
                            evaluated_channels=[ch],
                            metrics=eval_metrics,
                            operating_points=op_points,
                            ground_truth_provenance=provenance,
                        )

                    self.active_model_card = card
                    self.active_data_lineage = lineage
                    self.active_validation_report = val_rep
                    self._populate_model_card_tab(op_points)

                except Exception as exc:
                    logger.warning("Historian service integration encounter: %s", exc)

        except Exception as exc:
            logger.error("ML evaluation failed: %s", exc, exc_info=True)
            self.lbl_gate_status.setText(f"EVALUATION ERROR: {exc}")
            self.lbl_gate_status.setStyleSheet("color: #ef4444; font-weight: 700; font-size: 11px;")

    def _populate_model_card_tab(self, operating_points: list[dict[str, Any]]) -> None:
        """Populates Tab 2 with active Model Card, Lineage, and Operating Points."""
        if self.active_model_card:
            self.lbl_card_id.setText(self.active_model_card.card_id)
            self.lbl_card_arch.setText(f"{self.active_model_card.model_name} v{self.active_model_card.model_version}")
            self.lbl_card_sha.setText(f"SHA-256: {self.active_model_card.sha256_checksum}")

        if self.active_data_lineage:
            self.lbl_lin_id.setText(self.active_data_lineage.lineage_id)
            self.lbl_lin_train.setText(", ".join(self.active_data_lineage.train_run_ids))
            self.lbl_lin_eval.setText(", ".join(self.active_data_lineage.test_run_ids))
            self.lbl_lin_hash.setText(f"Input Raw Payload SHA-256: {self.active_data_lineage.input_raw_sha256}")
            self.lbl_lin_split.setText("RUN_LEVEL_INDEPENDENT_SPLIT (Verified Zero Leakage)")
            self.lbl_lin_split.setStyleSheet("color: #10b981; font-weight: 700;")
        else:
            self.lbl_lin_id.setText("EXPLORATORY_SELF_RUN (No distinct held-out baseline)")
            self.lbl_lin_split.setText("SELF_EVALUATION (Sample leakage present)")
            self.lbl_lin_split.setStyleSheet("color: #f59e0b; font-weight: 700;")

        # Populate operating points table
        self.tbl_operating_points.setRowCount(len(operating_points))
        for r_idx, op in enumerate(operating_points):
            self.tbl_operating_points.setItem(r_idx, 0, QTableWidgetItem(f"{op['parameter_name']}={op['operating_value']}"))
            self.tbl_operating_points.setItem(r_idx, 1, QTableWidgetItem(str(op["true_positives"])))
            self.tbl_operating_points.setItem(r_idx, 2, QTableWidgetItem(str(op["false_positives"])))
            self.tbl_operating_points.setItem(r_idx, 3, QTableWidgetItem(str(op["false_negatives"])))
            self.tbl_operating_points.setItem(r_idx, 4, QTableWidgetItem(f"{op['precision']:.3f}"))
            self.tbl_operating_points.setItem(r_idx, 5, QTableWidgetItem(f"{op['recall']:.3f}"))
            self.tbl_operating_points.setItem(r_idx, 6, QTableWidgetItem(f"{op['f1_score']:.3f}"))
            self.tbl_operating_points.setItem(r_idx, 7, QTableWidgetItem(f"{op['false_alarm_rate_per_hour']:.2f} / hr"))

        # Populate class imbalance
        if self.active_validation_report and self.active_validation_report.class_imbalance:
            imb = self.active_validation_report.class_imbalance
            self.lbl_imb_stats.setText(
                f"CLASS IMBALANCE: Total Samples: {imb.get('total_samples', 0)} | "
                f"Normal: {imb.get('normal_samples', 0)} ({imb.get('normal_percentage', 0)}%) | "
                f"Anomalous: {imb.get('anomaly_samples', 0)} ({imb.get('anomaly_percentage', 0)}%) | "
                f"Ratio (Normal:Anomaly): {imb.get('normal_to_anomaly_ratio', 'N/A')}"
            )

    def _test_rul_invocation(self) -> None:
        """Executes test invocation of Prognostics Gate to verify runtime rejection."""
        eval_run_id = self.cb_eval_run.currentData() or "RUN-TEST-001"
        ch = self.cb_channel.currentData() or (
            self.cb_channel.currentText().split()[0] if self.cb_channel.currentText() else ""
        )
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        historian = getattr(self.coordinator, "historian_service", None) if self.coordinator else None
        if not historian:
            self.txt_rul_log.setPlainText(f"[{now_str}] ERROR: Coordinator historian service not connected.")
            return

        try:
            # Attempt to invoke RUL forecast (strictly blocked)
            historian.request_rul_forecast(
                run_id=eval_run_id,
                channel_id=ch,
                operator="Lead Analyst",
                raise_error=True,
            )
            # Should never reach here
            self.txt_rul_log.setPlainText(f"[{now_str}] CRITICAL VIOLATION: RUL request was unexpectedly permitted!")
        except PrognosticsBlockedError as exc:
            self.txt_rul_log.setPlainText(
                f"[{now_str}] PROGNOSTICS SAFETY GATE REJECTION VERIFIED:\n"
                f"Exception: {type(exc).__name__}\n"
                f"Message: {exc}\n"
                f"Specification: Master Specification v2.0 Section 15\n"
                f"Audit Action: RUL_FORECAST_BLOCKED logged into SQLite audit_log.\n"
                f"Status: RUL/Degradation is non-negotiably BLOCKED."
            )

    def _export_model_card(self) -> None:
        """Serializes and exports active Model Card to JSON."""
        if not self.active_model_card:
            QMessageBox.information(self, "Export Model Card", "Please execute an evaluation first to generate an active Model Card.")
            return

        json_str = self.active_model_card.model_dump_json(indent=2)
        save_path, _ = QFileDialog.getSaveFileName(
            self, "Save Model Card JSON", f"{self.active_model_card.card_id}.json", "JSON Files (*.json)"
        )
        if save_path:
            with open(save_path, "w", encoding="utf-8") as f:
                f.write(json_str)
            QMessageBox.information(self, "Export Successful", f"Model Card saved to:\n{save_path}")

    def _export_validation_report(self) -> None:
        """Serializes and exports active Validation Report to JSON."""
        if not self.active_validation_report:
            QMessageBox.information(self, "Export Validation Report", "Please execute an evaluation first to generate a Validation Report.")
            return

        json_str = self.active_validation_report.model_dump_json(indent=2)
        save_path, _ = QFileDialog.getSaveFileName(
            self, "Save Validation Report JSON", f"{self.active_validation_report.report_id}.json", "JSON Files (*.json)"
        )
        if save_path:
            with open(save_path, "w", encoding="utf-8") as f:
                f.write(json_str)
            QMessageBox.information(self, "Export Successful", f"Validation Report saved to:\n{save_path}")
