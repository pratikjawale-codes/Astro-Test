"""Automated In-Situ Metrology & Sensor Recalibration Assistant Dialog.

Methods informed by ISO/IEC 17025 and GUM practices, REQ-VAL-002, SEN-01..SEN-04 (prototype; not certified or accredited).
Features:
- Pre-ignition 1-click in-situ Zero-Tare with drift % FS guarding
- Multi-point least-squares polynomial curve fitting with interactive pyqtgraph curve
- Goodness-of-fit threshold gates (R^2 >= 0.9999, residual <= 0.10% FS, RMSE <= 0.05% FS)
- Wheatstone bridge shunt calibration verification
- Cryptographic SHA-256 append-only audit trail explorer and calibration record viewer (illustrative)
"""

from datetime import datetime, timezone
import json
from typing import Any
import uuid

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from astro_test.metrology.in_situ_calibration import (
    CalibrationAuditLedger,
    CalibrationAuditRecord,
    CalibrationType,
    InSituCalibrationEngine,
    ZeroTareResult,
)


class SensorRecalibrationDialog(QDialog):
    """
    Dedicated aerospace metrology assistant for in-situ sensor recalibration,
    zero-taring, polynomial curve fitting, and audit trail generation.
    """

    calibration_applied = Signal(str)  # Emits sensor_id when calibration committed

    DEFAULT_SENSORS: list[dict[str, Any]] = [
        {
            "sensor_id": "PT-SYNTH-01",
            "quantity": "Pressure",
            "unit": "kPa",
            "full_scale": 1000.0,
            "coefficients": [0.0, 1000.0],
            "cert_id": "CAL-MOCK-PT01",
            "valid_until": "2028-12-31",
        },
        {
            "sensor_id": "TC-SYNTH-02",
            "quantity": "Temperature",
            "unit": "°C",
            "full_scale": 500.0,
            "coefficients": [-200.0, 50.0],
            "cert_id": "CAL-MOCK-TC02",
            "valid_until": "2028-12-31",
        },
        {
            "sensor_id": "ACC-SYNTH-03",
            "quantity": "Vibration",
            "unit": "m/s²",
            "full_scale": 1000.0,
            "coefficients": [-500.0, 100.0],
            "cert_id": "CAL-MOCK-ACC03",
            "valid_until": "2028-12-31",
        },
        {
            "sensor_id": "FM-SYNTH-04",
            "quantity": "Flow",
            "unit": "L/min",
            "full_scale": 200.0,
            "coefficients": [0.0, 50.0],
            "cert_id": "CAL-MOCK-FM04",
            "valid_until": "2028-12-31",
        },
    ]

    def __init__(
        self,
        repository: Any | None = None,
        parent: QWidget | None = None,
        preselect_sensor_id: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.repository = repository
        self.audit_ledger = CalibrationAuditLedger()
        self.current_sensors = list(self.DEFAULT_SENSORS)

        self._active_sensor_data: dict[str, Any] = {}
        self._last_zero_tare_result: ZeroTareResult | None = None

        self.setWindowTitle("ASTRO-TEST // Automated Metrology & In-Situ Recalibration Assistant")
        self.resize(1020, 720)
        self.setMinimumSize(880, 620)

        self._load_transducers_from_repo()
        self._build_ui()

        if preselect_sensor_id:
            idx = self.combo_sensor.findData(preselect_sensor_id)
            if idx >= 0:
                self.combo_sensor.setCurrentIndex(idx)

        self._on_sensor_changed()

    def _load_transducers_from_repo(self) -> None:
        """Pulls physical and synthetic transducers from active SQLite repository."""
        if not self.repository:
            return

        try:
            db_sensors = self.repository.get_sensors()
            db_cals = {c["sensor_id"]: c for c in self.repository.get_calibration_records()}

            if db_sensors:
                loaded = []
                for s in db_sensors:
                    sid = s["sensor_id"]
                    cal = db_cals.get(sid, {})
                    cert_id = s.get("calibration_reference") or cal.get("calibration_id") or "CAL-UNREGISTERED"
                    due = s.get("calibration_due_date") or cal.get("valid_until") or "2028-12-31"

                    poly = [0.0, 1.0]
                    if "polynomial_coefficients_json" in cal:
                        try:
                            p_raw = json.loads(cal["polynomial_coefficients_json"])
                            if isinstance(p_raw, list):
                                poly = p_raw
                            elif isinstance(p_raw, dict):
                                poly = [float(p_raw.get("offset", 0.0)), float(p_raw.get("gain", 1.0))]
                        except Exception:
                            pass

                    qty = s.get("physical_quantity", "General")
                    unit = "kPa" if "pressure" in qty.lower() else ("°C" if "temp" in qty.lower() else "V")

                    loaded.append({
                        "sensor_id": sid,
                        "quantity": qty,
                        "unit": unit,
                        "full_scale": 1000.0,
                        "coefficients": poly,
                        "cert_id": cert_id,
                        "valid_until": due,
                    })
                if loaded:
                    self.current_sensors = loaded
        except Exception:
            pass

    def _build_ui(self) -> None:
        self.setStyleSheet("""
            QDialog {
                background-color: #0c0d0f;
                color: #ffffff;
                font-family: 'Segoe UI', -apple-system, sans-serif;
            }
            QLabel {
                color: #ededed;
                font-size: 11px;
            }
            QComboBox, QDoubleSpinBox, QSpinBox, QLineEdit {
                background-color: #14161a;
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 2px;
                padding: 4px 8px;
                font-size: 11px;
                font-family: 'Geist Mono', 'Consolas', monospace;
            }
            QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus, QLineEdit:focus {
                border-color: #ffb829;
            }
            QTabWidget::pane {
                border: 1px solid rgba(242, 242, 242, 0.15);
                background-color: #0e1014;
                border-radius: 2px;
            }
            QTabBar::tab {
                background-color: #14161a;
                color: #898989;
                padding: 8px 16px;
                font-size: 11px;
                font-weight: 700;
                border: 1px solid rgba(242, 242, 242, 0.12);
                border-bottom: none;
                margin-right: 2px;
                text-transform: uppercase;
            }
            QTabBar::tab:selected {
                background-color: #0e1014;
                color: #ffb829;
                border-top: 2px solid #ffb829;
            }
            QPushButton {
                background-color: #1a1e24;
                color: #ffffff;
                border: 1px solid rgba(242, 242, 242, 0.20);
                border-radius: 2px;
                font-size: 11px;
                font-weight: 700;
                padding: 6px 14px;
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
            QTableWidget {
                background-color: #07080a;
                color: #ededed;
                border: 1px solid rgba(242, 242, 242, 0.15);
                gridline-color: rgba(242, 242, 242, 0.10);
                font-size: 11px;
                font-family: 'Geist Mono', 'Consolas', monospace;
            }
            QHeaderView::section {
                background-color: #121418;
                color: #898989;
                padding: 5px;
                font-size: 10px;
                font-weight: 700;
                border: none;
                border-bottom: 1px solid rgba(242, 242, 242, 0.15);
                text-transform: uppercase;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        # 1. Header Card
        header_card = QFrame()
        header_card.setStyleSheet("background-color: #121418; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 2px; padding: 10px 14px;")
        hc_layout = QVBoxLayout(header_card)
        hc_layout.setContentsMargins(0, 0, 0, 0)
        hc_layout.setSpacing(4)

        lbl_title = QLabel("ASTRO-TEST // IN-SITU METROLOGY & RECALIBRATION ASSISTANT")
        lbl_title.setStyleSheet("color: #ffb829; font-size: 13px; font-weight: 800; letter-spacing: 0.6px;")
        hc_layout.addWidget(lbl_title)

        lbl_sub = QLabel(
            "In-Situ Sensor Recalibration (Prototype) • Pre-Ignition Zero-Tare • Polynomial Fitting (ISO 17025 / GUM-Informed) • Audit Ledger"
        )
        lbl_sub.setStyleSheet("color: #898989; font-size: 10.5px;")
        hc_layout.addWidget(lbl_sub)
        layout.addWidget(header_card)

        # 2. Transducer Selection & Status Bar
        selector_card = QFrame()
        selector_card.setStyleSheet("background-color: #111317; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 2px; padding: 10px 14px;")
        sc_layout = QHBoxLayout(selector_card)
        sc_layout.setContentsMargins(6, 4, 6, 4)
        sc_layout.setSpacing(12)

        sc_layout.addWidget(QLabel("SELECT TRANSDUCER:"))
        self.combo_sensor = QComboBox()
        self.combo_sensor.setMinimumWidth(220)
        for s in self.current_sensors:
            self.combo_sensor.addItem(f"{s['sensor_id']} ({s['quantity']})", s["sensor_id"])
        self.combo_sensor.currentIndexChanged.connect(self._on_sensor_changed)
        sc_layout.addWidget(self.combo_sensor)

        sc_layout.addWidget(QLabel("OPERATOR ID:"))
        self.edit_operator = QComboBox()
        self.edit_operator.setEditable(True)
        self.edit_operator.addItems(["METROLOGY_LEAD_01", "TEST_CONDUCTOR_01", "PROPULSION_ENG_02", "CAL_TECH_NIST"])
        self.edit_operator.setCurrentText("METROLOGY_LEAD_01")
        sc_layout.addWidget(self.edit_operator)

        sc_layout.addStretch(1)

        self.lbl_active_cal = QLabel("Active: y = 0.00 + 1000.00·V (kPa) | Cert: CAL-MOCK-PT01")
        self.lbl_active_cal.setStyleSheet("color: #10b981; font-family: 'Geist Mono', monospace; font-size: 11px; font-weight: 700;")
        sc_layout.addWidget(self.lbl_active_cal)

        layout.addWidget(selector_card)

        # 3. Main Tabs
        self.tabs = QTabWidget()
        self.tab_zero = QWidget()
        self.tab_poly = QWidget()
        self.tab_shunt = QWidget()
        self.tab_audit = QWidget()

        self._build_tab_zero_tare()
        self._build_tab_polynomial()
        self._build_tab_shunt()
        self._build_tab_audit()

        self.tabs.addTab(self.tab_zero, "⚖️ 1. PRE-TEST ZERO-TARE")
        self.tabs.addTab(self.tab_poly, "📈 2. MULTI-POINT POLYNOMIAL FIT")
        self.tabs.addTab(self.tab_shunt, "⚡ 3. SHUNT VERIFICATION")
        self.tabs.addTab(self.tab_audit, "📜 4. AUDIT TRAIL & CERTIFICATES")

        layout.addWidget(self.tabs, 1)

        # 4. Footer
        footer = QHBoxLayout()
        self.lbl_footer_status = QLabel("Ready for in-situ sensor verification and calibration.")
        self.lbl_footer_status.setStyleSheet("color: #898989; font-size: 11px;")
        footer.addWidget(self.lbl_footer_status)

        footer.addStretch(1)

        btn_close = QPushButton("CLOSE")
        btn_close.clicked.connect(self.accept)
        footer.addWidget(btn_close)

        layout.addLayout(footer)

    def _on_sensor_changed(self) -> None:
        """Updates active sensor parameters when dropdown selection shifts."""
        sensor_id = self.combo_sensor.currentData()
        match = next((s for s in self.current_sensors if s["sensor_id"] == sensor_id), None)
        if not match:
            return

        self._active_sensor_data = match
        coeffs = match["coefficients"]
        poly_str = " + ".join([f"{c:.2f}·V^{i}" if i > 1 else (f"{c:.2f}·V" if i == 1 else f"{c:.2f}") for i, c in enumerate(coeffs)])

        self.lbl_active_cal.setText(f"Active: y = {poly_str} ({match['unit']}) | Cert: {match['cert_id']}")
        self.spin_full_scale.setValue(float(match["full_scale"]))
        self.lbl_zero_unit.setText(match["unit"])

        # Reset zero tare preview
        self._last_zero_tare_result = None
        self._calculate_zero_tare_preview()

    # =========================================================================
    # TAB 1: PRE-TEST ZERO-TARE
    # =========================================================================
    def _build_tab_zero_tare(self) -> None:
        layout = QVBoxLayout(self.tab_zero)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        intro = QLabel(
            "<b>Pre-Ignition In-Situ Zero-Tare:</b> Corrects for transducer mounting mechanical preload, thermal shift, "
            "and atmospheric pressure drift prior to hot-fire ignition. Computes offset Δc₀ while maintaining "
            "higher-order calibration sensitivity terms intact."
        )
        intro.setStyleSheet("color: #b3b3b3; line-height: 1.4;")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        # Input Card
        grid_card = QFrame()
        grid_card.setStyleSheet("background-color: #121418; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 2px; padding: 12px;")
        grid = QGridLayout(grid_card)
        grid.setSpacing(10)

        grid.addWidget(QLabel("Measured Zero Voltage (V):"), 0, 0)
        self.spin_measured_v = QDoubleSpinBox()
        self.spin_measured_v.setDecimals(5)
        self.spin_measured_v.setRange(-10.0, 10.0)
        self.spin_measured_v.setValue(0.01250)
        self.spin_measured_v.valueChanged.connect(self._calculate_zero_tare_preview)
        grid.addWidget(self.spin_measured_v, 0, 1)

        btn_sample_live = QPushButton("⚡ SAMPLE LIVE VOLTAGE")
        btn_sample_live.setStyleSheet("background-color: rgba(255, 184, 41, 0.12); color: #ffb829; border: 1px solid #ffb829;")
        btn_sample_live.clicked.connect(self._sample_live_voltage)
        grid.addWidget(btn_sample_live, 0, 2)

        grid.addWidget(QLabel("Target Physical Zero:"), 1, 0)
        zero_box = QHBoxLayout()
        self.spin_target_zero = QDoubleSpinBox()
        self.spin_target_zero.setDecimals(3)
        self.spin_target_zero.setRange(-100000.0, 100000.0)
        self.spin_target_zero.setValue(0.0)
        self.spin_target_zero.valueChanged.connect(self._calculate_zero_tare_preview)
        zero_box.addWidget(self.spin_target_zero)
        self.lbl_zero_unit = QLabel("kPa")
        self.lbl_zero_unit.setStyleSheet("color: #898989; font-weight: 700; padding-left: 4px;")
        zero_box.addWidget(self.lbl_zero_unit)
        grid.addLayout(zero_box, 1, 1)

        grid.addWidget(QLabel("Full-Scale Range (FS):"), 2, 0)
        self.spin_full_scale = QDoubleSpinBox()
        self.spin_full_scale.setDecimals(1)
        self.spin_full_scale.setRange(0.1, 1_000_000.0)
        self.spin_full_scale.setValue(1000.0)
        self.spin_full_scale.valueChanged.connect(self._calculate_zero_tare_preview)
        grid.addWidget(self.spin_full_scale, 2, 1)

        layout.addWidget(grid_card)

        # Before & After Comparison Card
        self.preview_card = QFrame()
        self.preview_card.setStyleSheet("background-color: #07080a; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 2px; padding: 14px;")
        pc_layout = QVBoxLayout(self.preview_card)
        pc_layout.setSpacing(8)

        lbl_pc_title = QLabel("ZERO-TARE ADJUSTMENT PREVIEW")
        lbl_pc_title.setStyleSheet("color: #ffb829; font-weight: 700; font-size: 11px;")
        pc_layout.addWidget(lbl_pc_title)

        self.lbl_preview_math = QLabel("Offset Shift: Δc₀ = -12.500 kPa | New Offset: c₀' = -12.500 kPa")
        self.lbl_preview_math.setStyleSheet("color: #ffffff; font-family: 'Geist Mono', monospace; font-size: 12px; font-weight: 700;")
        pc_layout.addWidget(self.lbl_preview_math)

        self.lbl_preview_poly = QLabel("Transfer Model: y = -12.500 + 1000.000·V (kPa)")
        self.lbl_preview_poly.setStyleSheet("color: #00c0f0; font-family: 'Geist Mono', monospace; font-size: 11.5px;")
        pc_layout.addWidget(self.lbl_preview_poly)

        self.lbl_drift_badge = QLabel("● DRIFT: 1.25% FS (NOMINAL PRE-TEST DRIFT)")
        self.lbl_drift_badge.setStyleSheet("color: #10b981; font-weight: 700; font-size: 11px;")
        pc_layout.addWidget(self.lbl_drift_badge)

        layout.addWidget(self.preview_card)

        layout.addStretch(1)

        # Action Button Strip
        btn_apply_zero = QPushButton("✓ APPLY IN-SITU ZERO-TARE & SEAL TO AUDIT TRAIL")
        btn_apply_zero.setStyleSheet("""
            QPushButton {
                background-color: #10b981;
                color: #000000;
                font-weight: 800;
                font-size: 12px;
                padding: 10px 16px;
                border-radius: 2px;
            }
            QPushButton:hover {
                background-color: #34d399;
            }
        """)
        btn_apply_zero.clicked.connect(self._apply_zero_tare)
        layout.addWidget(btn_apply_zero)

    def _sample_live_voltage(self) -> None:
        """Samples simulated live voltage with realistic physical noise."""
        noise = float(np.random.normal(loc=0.0085, scale=0.0015))
        self.spin_measured_v.setValue(round(noise, 5))

    def _calculate_zero_tare_preview(self) -> None:
        """Recalculates zero tare preview dynamically."""
        if not self._active_sensor_data:
            return

        sid = self._active_sensor_data["sensor_id"]
        v_meas = self.spin_measured_v.value()
        y_target = self.spin_target_zero.value()
        coeffs = self._active_sensor_data["coefficients"]
        fs = self.spin_full_scale.value()

        res = InSituCalibrationEngine.zero_tare(
            sensor_id=sid,
            measured_voltage_v=v_meas,
            current_coefficients=coeffs,
            target_zero_val=y_target,
            full_scale_span=fs,
        )
        self._last_zero_tare_result = res

        c0_old = coeffs[0] if coeffs else 0.0
        c0_new = res.new_coefficients[0]
        delta = res.delta_offset
        unit = self._active_sensor_data["unit"]

        self.lbl_preview_math.setText(
            f"Offset Shift: Δc₀ = {delta:+.4f} {unit} | Old c₀ = {c0_old:.4f} → New c₀' = {c0_new:.4f} {unit}"
        )

        poly_parts = []
        for i, c in enumerate(res.new_coefficients):
            if i == 0:
                poly_parts.append(f"{c:+.4f}")
            elif i == 1:
                poly_parts.append(f"{c:+.4f}·V")
            else:
                poly_parts.append(f"{c:+.4f}·V^{i}")
        self.lbl_preview_poly.setText(f"Calibrated Transfer Model: y = {' '.join(poly_parts)} ({unit})")

        if res.is_warning:
            self.lbl_drift_badge.setText(f"⚠️ HIGH DRIFT WARNING: {res.drift_pct_fs:.2f}% FS (EXCEEDS 5% FS THRESHOLD)")
            self.lbl_drift_badge.setStyleSheet("color: #ef4444; font-weight: 800; font-size: 11px;")
        else:
            self.lbl_drift_badge.setText(f"● NOMINAL ZERO DRIFT: {res.drift_pct_fs:.2f}% FS (< 5.0% FS SAFE LIMIT)")
            self.lbl_drift_badge.setStyleSheet("color: #10b981; font-weight: 700; font-size: 11px;")

    def _apply_zero_tare(self) -> None:
        """Applies zero tare offset and commits cryptographically to ledger & repository."""
        if not self._last_zero_tare_result or not self._active_sensor_data:
            return

        res = self._last_zero_tare_result
        sid = res.sensor_id
        op_id = self.edit_operator.currentText().strip() or "METROLOGY_LEAD"
        cert_id = f"CAL-ZERO-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

        audit_rec = CalibrationAuditRecord(
            audit_id=str(uuid.uuid4()),
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            operator_id=op_id,
            sensor_id=sid,
            channel_id=res.channel_id,
            calibration_type=CalibrationType.ZERO_TARE.value,
            previous_coefficients=res.previous_coefficients,
            new_coefficients=res.new_coefficients,
            zero_offset_shift=res.delta_offset,
            raw_voltage_sample=res.measured_zero_voltage_v,
            target_engineering_value=res.target_zero_engineering_val,
            r_squared=1.0,
            rmse_pct_fs=res.drift_pct_fs,
            max_residual_pct_fs=res.drift_pct_fs,
            iso_17025_compliant=not res.is_warning,
            certificate_id=cert_id,
            notes=f"In-situ pre-test zero-tare adjustment. Drift: {res.drift_pct_fs:.2f}% FS.",
        )

        sha = InSituCalibrationEngine.commit_recalibration(
            audit_record=audit_rec,
            ledger=self.audit_ledger,
            repository=self.repository,
        )

        # Update local memory
        self._active_sensor_data["coefficients"] = res.new_coefficients
        self._active_sensor_data["cert_id"] = cert_id
        self._on_sensor_changed()
        self._refresh_audit_table()

        self.calibration_applied.emit(sid)
        self.lbl_footer_status.setText(f"✓ Zero-tare applied to {sid}. Sealed SHA-256: {sha[:16]}...")

        QMessageBox.information(
            self,
            "Zero-Tare Sealed",
            f"Transducer {sid} successfully zero-tared.\n\n"
            f"Certificate ID: {cert_id}\n"
            f"Offset Shift: {res.delta_offset:+.4f} {self._active_sensor_data['unit']}\n"
            f"Drift: {res.drift_pct_fs:.2f}% FS\n"
            f"Audit SHA-256: {sha[:16]}...\n\n"
            "Ledger updated and saved to data/calibration_audit_trail.jsonl",
        )

    # =========================================================================
    # TAB 2: MULTI-POINT POLYNOMIAL FIT
    # =========================================================================
    def _build_tab_polynomial(self) -> None:
        layout = QHBoxLayout(self.tab_poly)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Column: Table & Controls
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(10)

        # Degree & Presets Toolbar
        tb = QHBoxLayout()
        tb.addWidget(QLabel("FIT DEGREE:"))
        self.combo_degree = QComboBox()
        self.combo_degree.addItems(["Degree 1 (Linear)", "Degree 2 (Quadratic)", "Degree 3 (Cubic)"])
        self.combo_degree.setCurrentIndex(1)
        self.combo_degree.currentIndexChanged.connect(self._fit_polynomial)
        tb.addWidget(self.combo_degree)

        btn_load_bench = QPushButton("⚡ 5-PT BENCH")
        btn_load_bench.setToolTip("Load standard 5-point calibration bench data")
        btn_load_bench.clicked.connect(self._load_5pt_preset)
        tb.addWidget(btn_load_bench)

        btn_add_pt = QPushButton("+ PT")
        btn_add_pt.clicked.connect(self._add_point_row)
        tb.addWidget(btn_add_pt)

        btn_del_pt = QPushButton("- PT")
        btn_del_pt.clicked.connect(self._delete_point_row)
        tb.addWidget(btn_del_pt)

        left_layout.addLayout(tb)

        # Points Table
        self.tbl_points = QTableWidget(5, 5)
        self.tbl_points.setHorizontalHeaderLabels([
            "Voltage (V)", "Value (Y)", "Fitted Y", "Residual", "Residual % FS"
        ])
        self.tbl_points.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_points.cellChanged.connect(lambda r, c: self._fit_polynomial())
        left_layout.addWidget(self.tbl_points, 1)

        # Quality Metrics Box
        self.qm_card = QFrame()
        self.qm_card.setStyleSheet("background-color: #07080a; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 2px; padding: 10px;")
        qm_layout = QVBoxLayout(self.qm_card)
        qm_layout.setSpacing(4)

        self.lbl_qm_r2 = QLabel("R²: 0.999998 (ISO Limit >= 0.999900)")
        self.lbl_qm_r2.setStyleSheet("color: #10b981; font-family: 'Geist Mono', monospace; font-weight: 700;")
        qm_layout.addWidget(self.lbl_qm_r2)

        self.lbl_qm_rmse = QLabel("RMSE: 0.021% FS (ISO Limit <= 0.050% FS)")
        self.lbl_qm_rmse.setStyleSheet("color: #10b981; font-family: 'Geist Mono', monospace; font-weight: 700;")
        qm_layout.addWidget(self.lbl_qm_rmse)

        self.lbl_qm_maxres = QLabel("Max Residual: 0.035% FS (ISO Limit <= 0.100% FS)")
        self.lbl_qm_maxres.setStyleSheet("color: #10b981; font-family: 'Geist Mono', monospace; font-weight: 700;")
        qm_layout.addWidget(self.lbl_qm_maxres)

        self.lbl_qm_status = QLabel("● FIT THRESHOLDS MET (ILLUSTRATIVE)")
        self.lbl_qm_status.setStyleSheet("color: #10b981; font-weight: 800; font-size: 11px;")
        qm_layout.addWidget(self.lbl_qm_status)

        left_layout.addWidget(self.qm_card)

        btn_apply_poly = QPushButton("✓ APPLY CALIBRATION CURVE & SEAL")
        btn_apply_poly.setStyleSheet("""
            QPushButton {
                background-color: #ffb829;
                color: #000000;
                font-weight: 800;
                font-size: 11px;
                padding: 8px 14px;
            }
            QPushButton:hover {
                background-color: #f59e0b;
            }
        """)
        btn_apply_poly.clicked.connect(self._apply_polynomial_calibration)
        left_layout.addWidget(btn_apply_poly)

        splitter.addWidget(left_widget)

        # Right Column: Curve Plot
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(6)

        lbl_plot_title = QLabel("CALIBRATION CURVE & RESIDUAL ERROR VIEW")
        lbl_plot_title.setStyleSheet("color: #ffb829; font-weight: 700; font-size: 11px;")
        right_layout.addWidget(lbl_plot_title)

        self.poly_plot = pg.PlotWidget()
        self.poly_plot.setBackground("#050608")
        self.poly_plot.showGrid(x=True, y=True, alpha=0.20)
        self.poly_plot.setLabel("bottom", "Raw Excitation Voltage", units="V")
        self.poly_plot.setLabel("left", "Engineering Output")

        self.curve_fit = self.poly_plot.plot(pen=pg.mkPen("#ffb829", width=2.0))
        self.scatter_pts = pg.ScatterPlotItem(size=10, pen=pg.mkPen("#000000", width=1), brush=pg.mkBrush("#00c0f0"))
        self.poly_plot.addItem(self.scatter_pts)

        right_layout.addWidget(self.poly_plot, 1)
        splitter.addWidget(right_widget)

        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 6)
        layout.addWidget(splitter)

        # Populate initial 5-point preset
        self._load_5pt_preset()

    def _load_5pt_preset(self) -> None:
        """Loads a realistic 5-point pressure calibration bench dataset."""
        unit = self._active_sensor_data.get("unit", "kPa")
        fs = self._active_sensor_data.get("full_scale", 1000.0)
        pts = [
            (0.000, 0.0),
            (1.250, fs * 0.25),
            (2.500, fs * 0.50),
            (3.750, fs * 0.75),
            (5.000, fs * 1.00),
        ]
        self.tbl_points.blockSignals(True)
        self.tbl_points.setRowCount(len(pts))
        for row, (v, y) in enumerate(pts):
            self.tbl_points.setItem(row, 0, QTableWidgetItem(f"{v:.4f}"))
            self.tbl_points.setItem(row, 1, QTableWidgetItem(f"{y:.2f}"))
            self.tbl_points.setItem(row, 2, QTableWidgetItem(""))
            self.tbl_points.setItem(row, 3, QTableWidgetItem(""))
            self.tbl_points.setItem(row, 4, QTableWidgetItem(""))
        self.tbl_points.blockSignals(False)
        self._fit_polynomial()

    def _add_point_row(self) -> None:
        """Adds a blank point row to the calibration table."""
        row = self.tbl_points.rowCount()
        self.tbl_points.insertRow(row)
        self.tbl_points.setItem(row, 0, QTableWidgetItem("0.0"))
        self.tbl_points.setItem(row, 1, QTableWidgetItem("0.0"))

    def _delete_point_row(self) -> None:
        """Removes the selected row or last row from table."""
        sel = self.tbl_points.currentRow()
        if sel >= 0:
            self.tbl_points.removeRow(sel)
        elif self.tbl_points.rowCount() > 0:
            self.tbl_points.removeRow(self.tbl_points.rowCount() - 1)
        self._fit_polynomial()

    def _fit_polynomial(self) -> None:
        """Computes least-squares polynomial fit and updates plot + metrics."""
        volts = []
        vals = []
        for r in range(self.tbl_points.rowCount()):
            it_v = self.tbl_points.item(r, 0)
            it_y = self.tbl_points.item(r, 1)
            if it_v and it_y:
                try:
                    v = float(it_v.text())
                    y = float(it_y.text())
                    volts.append(v)
                    vals.append(y)
                except ValueError:
                    continue

        deg = self.combo_degree.currentIndex() + 1
        if len(volts) <= deg:
            self.lbl_qm_status.setText(f"Requires at least {deg + 1} points for degree {deg}")
            self.lbl_qm_status.setStyleSheet("color: #f59e0b;")
            return

        try:
            res = InSituCalibrationEngine.multi_point_polynomial(
                voltages=volts,
                engineering_values=vals,
                degree=deg,
            )
            self._last_poly_result = res

            # Update metrics badges
            self.lbl_qm_r2.setText(f"R²: {res.r_squared:.6f} (ISO >= 0.999900)")
            self.lbl_qm_rmse.setText(f"RMSE: {res.rmse_pct_fs:.4f}% FS (ISO <= 0.050% FS)")
            self.lbl_qm_maxres.setText(f"Max Res: {res.max_residual_pct_fs:.4f}% FS (ISO <= 0.100% FS)")

            if res.is_valid:
                self.lbl_qm_status.setText("● FIT THRESHOLDS MET (ILLUSTRATIVE)")
                self.lbl_qm_status.setStyleSheet("color: #10b981; font-weight: 800; font-size: 11px;")
            else:
                self.lbl_qm_status.setText(f"⚠️ REJECTED: {res.rejection_reason or 'Residual exceedance'}")
                self.lbl_qm_status.setStyleSheet("color: #ef4444; font-weight: 800; font-size: 11px;")

            # Update Table Fitted & Residual values
            self.tbl_points.blockSignals(True)
            coeffs = res.coefficients
            for r in range(len(volts)):
                v = volts[r]
                y_act = vals[r]
                y_fit = sum(c * (v ** i) for i, c in enumerate(coeffs))
                res_err = y_act - y_fit
                res_pct = (abs(res_err) / res.full_scale_span) * 100.0

                self.tbl_points.setItem(r, 2, QTableWidgetItem(f"{y_fit:.3f}"))
                self.tbl_points.setItem(r, 3, QTableWidgetItem(f"{res_err:+.3f}"))
                self.tbl_points.setItem(r, 4, QTableWidgetItem(f"{res_pct:.3f}%"))
            self.tbl_points.blockSignals(False)

            # Update PyQtGraph
            x_dense = np.linspace(min(volts), max(volts), 150)
            y_dense = sum(c * (x_dense ** i) for i, c in enumerate(coeffs))
            self.curve_fit.setData(x_dense, y_dense)
            self.scatter_pts.setData(volts, vals)

        except Exception as exc:
            self.lbl_qm_status.setText(f"Fit error: {exc}")
            self.lbl_qm_status.setStyleSheet("color: #ef4444;")

    def _apply_polynomial_calibration(self) -> None:
        """Applies polynomial curve and logs to audit ledger."""
        if not hasattr(self, "_last_poly_result") or not self._last_poly_result:
            return

        res = self._last_poly_result
        sid = self._active_sensor_data["sensor_id"]
        op_id = self.edit_operator.currentText().strip() or "METROLOGY_LEAD"
        cert_id = f"CAL-POLY-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

        audit_rec = CalibrationAuditRecord(
            audit_id=str(uuid.uuid4()),
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            operator_id=op_id,
            sensor_id=sid,
            channel_id=None,
            calibration_type=CalibrationType.MULTI_POINT_POLYNOMIAL.value,
            previous_coefficients=self._active_sensor_data["coefficients"],
            new_coefficients=res.coefficients,
            zero_offset_shift=res.coefficients[0] - (self._active_sensor_data["coefficients"][0] if self._active_sensor_data["coefficients"] else 0.0),
            raw_voltage_sample=None,
            target_engineering_value=None,
            r_squared=res.r_squared,
            rmse_pct_fs=res.rmse_pct_fs,
            max_residual_pct_fs=res.max_residual_pct_fs,
            iso_17025_compliant=res.is_valid,
            certificate_id=cert_id,
            notes=f"Multi-point polynomial calibration (deg {res.degree}, {res.points_count} pts).",
        )

        sha = InSituCalibrationEngine.commit_recalibration(
            audit_record=audit_rec,
            ledger=self.audit_ledger,
            repository=self.repository,
        )

        self._active_sensor_data["coefficients"] = res.coefficients
        self._active_sensor_data["cert_id"] = cert_id
        self._on_sensor_changed()
        self._refresh_audit_table()

        self.calibration_applied.emit(sid)
        self.lbl_footer_status.setText(f"✓ Polynomial calibration applied to {sid}. SHA-256: {sha[:16]}...")

        QMessageBox.information(
            self,
            "Calibration Committed",
            f"Polynomial transfer function applied to {sid}.\n\n"
            f"Certificate ID: {cert_id}\n"
            f"R²: {res.r_squared:.6f}\n"
            f"RMSE: {res.rmse_pct_fs:.4f}% FS\n"
            f"Fit Gates (GUM / ISO 17025-informed): {'PASS' if res.is_valid else 'FAIL'}\n"
            f"SHA-256 Digest: {sha[:16]}...",
        )

    # =========================================================================
    # TAB 3: SHUNT CALIBRATION
    # =========================================================================
    def _build_tab_shunt(self) -> None:
        layout = QVBoxLayout(self.tab_shunt)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        intro = QLabel(
            "<b>Automated Wheatstone Bridge Shunt Verification:</b> Simulates physical strain by shunting "
            "one arm of the bridge with precision resistor R_shunt. Confirms signal conditioning gain and "
            "analog wiring integrity within ±0.1% strict tolerance."
        )
        intro.setStyleSheet("color: #b3b3b3; line-height: 1.4;")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        # Form Card
        fc = QFrame()
        fc.setStyleSheet("background-color: #121418; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 2px; padding: 12px;")
        grid = QGridLayout(fc)
        grid.setSpacing(10)

        grid.addWidget(QLabel("Nominal Bridge Resistance (Ω):"), 0, 0)
        self.spin_rg = QDoubleSpinBox()
        self.spin_rg.setRange(100.0, 10000.0)
        self.spin_rg.setValue(350.0)
        grid.addWidget(self.spin_rg, 0, 1)

        grid.addWidget(QLabel("Gauge Factor (GF):"), 0, 2)
        self.spin_gf = QDoubleSpinBox()
        self.spin_gf.setDecimals(3)
        self.spin_gf.setRange(1.0, 5.0)
        self.spin_gf.setValue(2.000)
        grid.addWidget(self.spin_gf, 0, 3)

        grid.addWidget(QLabel("Shunt Resistor R_shunt (Ω):"), 1, 0)
        self.spin_rshunt = QDoubleSpinBox()
        self.spin_rshunt.setRange(1000.0, 1000000.0)
        self.spin_rshunt.setValue(100000.0)
        grid.addWidget(self.spin_rshunt, 1, 1)

        grid.addWidget(QLabel("Bridge Excitation (V):"), 1, 2)
        self.spin_vex = QDoubleSpinBox()
        self.spin_vex.setRange(1.0, 24.0)
        self.spin_vex.setValue(5.0)
        grid.addWidget(self.spin_vex, 1, 3)

        layout.addWidget(fc)

        # Results Card
        self.shunt_res_card = QFrame()
        self.shunt_res_card.setStyleSheet("background-color: #07080a; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 2px; padding: 14px;")
        sc_layout = QVBoxLayout(self.shunt_res_card)
        sc_layout.setSpacing(8)

        self.lbl_shunt_theor = QLabel("Theoretical Simulated Strain: -1,743.896 με")
        self.lbl_shunt_theor.setStyleSheet("color: #ffffff; font-family: 'Geist Mono', monospace; font-size: 12px; font-weight: 700;")
        sc_layout.addWidget(self.lbl_shunt_theor)

        self.lbl_shunt_meas = QLabel("Measured Shunt Strain: -1,743.896 με (Error: 0.000%)")
        self.lbl_shunt_meas.setStyleSheet("color: #00c0f0; font-family: 'Geist Mono', monospace; font-size: 11.5px;")
        sc_layout.addWidget(self.lbl_shunt_meas)

        self.lbl_shunt_status = QLabel("● STATUS: WITHIN ±0.1% TOLERANCE (ILLUSTRATIVE)")
        self.lbl_shunt_status.setStyleSheet("color: #10b981; font-weight: 800; font-size: 11px;")
        sc_layout.addWidget(self.lbl_shunt_status)

        layout.addWidget(self.shunt_res_card)

        layout.addStretch(1)

        # Action Buttons
        btn_box = QHBoxLayout()
        btn_verify = QPushButton("⚡ VERIFY SHUNT CALIBRATION STEP")
        btn_verify.clicked.connect(self._verify_shunt)
        btn_box.addWidget(btn_verify)

        btn_commit_shunt = QPushButton("✓ LOG SHUNT VERIFICATION TO AUDIT LEDGER")
        btn_commit_shunt.setStyleSheet("background-color: #10b981; color: #000000; font-weight: 800;")
        btn_commit_shunt.clicked.connect(self._commit_shunt_audit)
        btn_box.addWidget(btn_commit_shunt)

        layout.addLayout(btn_box)

        self._verify_shunt()

    def _verify_shunt(self) -> None:
        """Executes shunt calculation."""
        rg = self.spin_rg.value()
        gf = self.spin_gf.value()
        rshunt = self.spin_rshunt.value()
        vex = self.spin_vex.value()

        res = InSituCalibrationEngine.verify_shunt(
            nominal_bridge_ohms=rg,
            gauge_factor=gf,
            shunt_resistance_ohms=rshunt,
            bridge_excitation_v=vex,
        )
        self._last_shunt_res = res

        self.lbl_shunt_theor.setText(f"Theoretical Simulated Strain: {res.theoretical_simulated_strain_ue:.3f} με")
        self.lbl_shunt_meas.setText(f"Measured Shunt Strain: {res.measured_simulated_strain_ue:.3f} με (Relative Error: {res.relative_error_pct:.4f}%)")

        if res.within_tolerance:
            self.lbl_shunt_status.setText(f"● STATUS: {res.calibration_status} (WITHIN ±{res.tolerance_pct:.1f}% TOLERANCE)")
            self.lbl_shunt_status.setStyleSheet("color: #10b981; font-weight: 800; font-size: 11px;")
        else:
            self.lbl_shunt_status.setText(f"⚠️ REJECTED: {res.calibration_status} (EXCEEDS ±{res.tolerance_pct:.1f}% TOLERANCE)")
            self.lbl_shunt_status.setStyleSheet("color: #ef4444; font-weight: 800; font-size: 11px;")

    def _commit_shunt_audit(self) -> None:
        """Commits shunt verification to audit trail."""
        if not hasattr(self, "_last_shunt_res") or not self._last_shunt_res:
            return

        res = self._last_shunt_res
        sid = self._active_sensor_data["sensor_id"]
        op_id = self.edit_operator.currentText().strip() or "METROLOGY_LEAD"
        cert_id = f"CAL-SHUNT-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

        audit_rec = CalibrationAuditRecord(
            audit_id=str(uuid.uuid4()),
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            operator_id=op_id,
            sensor_id=sid,
            channel_id=None,
            calibration_type=CalibrationType.SHUNT_VERIFICATION.value,
            previous_coefficients=self._active_sensor_data["coefficients"],
            new_coefficients=self._active_sensor_data["coefficients"],
            zero_offset_shift=0.0,
            raw_voltage_sample=None,
            target_engineering_value=res.theoretical_simulated_strain_ue,
            r_squared=1.0,
            rmse_pct_fs=res.relative_error_pct,
            max_residual_pct_fs=res.relative_error_pct,
            iso_17025_compliant=res.within_tolerance,
            certificate_id=cert_id,
            notes=f"Wheatstone bridge shunt verification: error {res.relative_error_pct:.4f}%, status {res.calibration_status}.",
        )

        sha = self.audit_ledger.append_record(audit_rec)
        self._refresh_audit_table()

        QMessageBox.information(
            self,
            "Shunt Verification Logged",
            f"Wheatstone shunt verification logged to audit ledger.\n\n"
            f"Sensor ID: {sid}\n"
            f"Status: {res.calibration_status}\n"
            f"Error: {res.relative_error_pct:.4f}%\n"
            f"SHA-256 Digest: {sha[:16]}...",
        )

    # =========================================================================
    # TAB 4: AUDIT TRAIL EXPLORER & CERTIFICATES
    # =========================================================================
    def _build_tab_audit(self) -> None:
        layout = QVBoxLayout(self.tab_audit)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        # Toolbar
        tb = QHBoxLayout()
        btn_refresh = QPushButton("🔄 REFRESH LEDGER")
        btn_refresh.clicked.connect(self._refresh_audit_table)
        tb.addWidget(btn_refresh)

        btn_view_cert = QPushButton("📄 VIEW CALIBRATION RECORD")
        btn_view_cert.clicked.connect(self._view_selected_certificate)
        tb.addWidget(btn_view_cert)

        btn_export = QPushButton("💾 EXPORT AUDIT TRAIL (JSON)")
        btn_export.clicked.connect(self._export_audit_json)
        tb.addWidget(btn_export)

        tb.addStretch(1)
        self.lbl_audit_count = QLabel("0 records")
        self.lbl_audit_count.setStyleSheet("color: #898989; font-weight: 700;")
        tb.addWidget(self.lbl_audit_count)

        layout.addLayout(tb)

        # Audit Table
        self.tbl_audit = QTableWidget(0, 8)
        self.tbl_audit.setHorizontalHeaderLabels([
            "Timestamp (UTC)", "Type", "Sensor ID", "Operator", "Offset Shift (Δc₀)", "R² Score", "Gate Status", "SHA-256 Digest"
        ])
        self.tbl_audit.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_audit.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_audit.doubleClicked.connect(lambda idx: self._view_selected_certificate())
        layout.addWidget(self.tbl_audit, 1)

        self._refresh_audit_table()

    def _refresh_audit_table(self) -> None:
        """Reloads records from persistent audit ledger."""
        records = self.audit_ledger.get_records(limit=200)
        self._cached_audit_records = records
        self.tbl_audit.setRowCount(len(records))
        self.lbl_audit_count.setText(f"{len(records)} audit records logged")

        for row, r in enumerate(records):
            self.tbl_audit.setItem(row, 0, QTableWidgetItem(r.timestamp_utc[:19]))
            self.tbl_audit.setItem(row, 1, QTableWidgetItem(r.calibration_type))
            self.tbl_audit.setItem(row, 2, QTableWidgetItem(r.sensor_id))
            self.tbl_audit.setItem(row, 3, QTableWidgetItem(r.operator_id))
            self.tbl_audit.setItem(row, 4, QTableWidgetItem(f"{r.zero_offset_shift:+.4f}"))
            r2_str = f"{r.r_squared:.5f}" if r.r_squared is not None else "N/A"
            self.tbl_audit.setItem(row, 5, QTableWidgetItem(r2_str))

            item_iso = QTableWidgetItem("PASS" if r.iso_17025_compliant else "REJECTED")
            item_iso.setForeground(Qt.GlobalColor.green if r.iso_17025_compliant else Qt.GlobalColor.red)
            self.tbl_audit.setItem(row, 6, item_iso)

            self.tbl_audit.setItem(row, 7, QTableWidgetItem(r.sha256_hash[:16] + "..."))

    def _view_selected_certificate(self) -> None:
        """Displays illustrative calibration record markdown for selected audit row."""
        sel = self.tbl_audit.currentRow()
        if sel < 0 or sel >= len(getattr(self, "_cached_audit_records", [])):
            QMessageBox.warning(self, "No Selection", "Please select a calibration record to view its details.")
            return

        rec = self._cached_audit_records[sel]
        cert_md = self.audit_ledger.generate_iso_17025_certificate_markdown(rec)

        dlg = QDialog(self)
        dlg.setWindowTitle(f"ASTRO-TEST // Calibration Record (Illustrative) [{rec.certificate_id}]")
        dlg.resize(680, 560)
        dlg_layout = QVBoxLayout(dlg)

        view = QTextEdit()
        view.setReadOnly(True)
        view.setMarkdown(cert_md)
        view.setStyleSheet("""
            QTextEdit {
                background-color: #07080a;
                color: #ededed;
                font-family: 'Consolas', 'Geist Mono', monospace;
                font-size: 11px;
                border: 1px solid rgba(242, 242, 242, 0.15);
                padding: 12px;
            }
        """)
        dlg_layout.addWidget(view)

        btn_row = QHBoxLayout()
        btn_copy = QPushButton("COPY CERTIFICATE TEXT")
        btn_copy.clicked.connect(lambda: view.selectAll() or view.copy())
        btn_row.addWidget(btn_copy)

        btn_row.addStretch(1)

        btn_dlg_close = QPushButton("CLOSE")
        btn_dlg_close.clicked.connect(dlg.accept)
        btn_row.addWidget(btn_dlg_close)

        dlg_layout.addLayout(btn_row)
        dlg.exec()

    def _export_audit_json(self) -> None:
        """Exports audit ledger to user-specified JSON file."""
        default_path = f"calibration_audit_export_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"
        dest, _ = QFileDialog.getSaveFileName(self, "Export Metrology Audit Trail", default_path, "JSON Files (*.json)")
        if not dest:
            return

        out = self.audit_ledger.export_audit_json(dest)
        QMessageBox.information(
            self,
            "Export Successful",
            f"Complete metrology audit trail exported to:\n{out}",
        )
