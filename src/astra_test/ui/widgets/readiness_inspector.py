"""Widget 15: Automated Pre-Fire Readiness & Chilldown Advisory Inspector (Gap 9).

Governing Specifications:
- NASA-STD-5001 / AIAA S-080 (Rocket Propulsion Test Stand Instrumentation & Readiness)
- REQ-UI-001: Decoupled UI Rendering, Widget Catalog Integration
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Advisory Safety Boundary
"""

from typing import Optional
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from astra_test.analytics.readiness_engine import PreFireReadinessEngine
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.readiness import (
    CheckStatus,
    ReadinessEvaluationConfig,
    ReadinessEvaluationReport,
    ReadinessVerdict,
)
from astra_test.ui.widgets.base_widget import BaseWorkspaceWidget


class ReadinessInspectorWidget(BaseWorkspaceWidget):
    """
    Workspace Widget 15: Terminal Countdown Pre-Fire Readiness Inspector.
    Audits cryogenic chilldown, tank pressures, acoustic stiffness margins, thrust tare zeroing,
    metrological integrity, and DAQ storage readiness.
    Displays clear, unambiguous advisory GO_FOR_HOTFIRE vs NO_GO_HOLD status.
    """

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.engine = PreFireReadinessEngine()
        self.last_report: Optional[ReadinessEvaluationReport] = None

        # 1. Top Readiness Banner Card
        self.banner_frame = QFrame()
        self.banner_frame.setStyleSheet("""
            QFrame {
                background-color: #064e3b;
                border: 2px solid #10b981;
                border-radius: 6px;
                padding: 8px;
            }
        """)
        banner_layout = QVBoxLayout(self.banner_frame)
        banner_layout.setContentsMargins(6, 6, 6, 6)
        banner_layout.setSpacing(4)

        header_row = QHBoxLayout()
        self.lbl_verdict = QLabel("GO FOR HOTFIRE")
        self.lbl_verdict.setStyleSheet("color: #34d399; font-size: 16px; font-weight: 900; letter-spacing: 1px;")
        header_row.addWidget(self.lbl_verdict)
        header_row.addStretch(1)

        self.btn_reevaluate = QPushButton("⟳ Re-Evaluate")
        self.btn_reevaluate.setStyleSheet("""
            QPushButton {
                background-color: #1e293b;
                color: #f8fafc;
                border: 1px solid #475569;
                border-radius: 4px;
                padding: 3px 8px;
                font-weight: 700;
                font-size: 10px;
            }
            QPushButton:hover { background-color: #334155; color: #38bdf8; }
        """)
        self.btn_reevaluate.clicked.connect(self.run_nominal_evaluation)
        header_row.addWidget(self.btn_reevaluate)

        banner_layout.addLayout(header_row)

        self.lbl_summary = QLabel("All 12 pre-fire critical prerequisites verified nominal.")
        self.lbl_summary.setStyleSheet("color: #cbd5e1; font-size: 10px; font-weight: 500;")
        banner_layout.addWidget(self.lbl_summary)

        layout.addWidget(self.banner_frame)

        # 2. Checklist Line-Item Audit Table
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["Subsystem", "Check Name", "Measured", "Criteria", "Status"])
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #0b0f19;
                color: #f8fafc;
                gridline-color: #1e293b;
                border: 1px solid #334155;
                font-size: 10px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                font-weight: 700;
                font-size: 10px;
                border: 1px solid #334155;
                padding: 3px;
            }
        """)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

        # 3. Hold Reasons & Advisory Footer
        self.hold_box = QLabel("No active holds. Ready for test conductor authorization.")
        self.hold_box.setStyleSheet(
            "background-color: #0f172a; color: #94a3b8; border: 1px solid #334155; border-radius: 4px; padding: 4px; font-size: 9px;"
        )
        self.hold_box.setWordWrap(True)
        layout.addWidget(self.hold_box)

        # Run initial evaluation
        self.run_nominal_evaluation()

    def run_nominal_evaluation(self) -> ReadinessEvaluationReport:
        """Executes evaluation with nominal telemetry parameters."""
        report = self.engine.evaluate_readiness(
            run_id="RUN-COUNTDOWN-01",
            cryo_lox_temp_k=88.5,
            cryo_lox_slope_k_s=0.012,
            cryo_fuel_temp_k=295.0,
            is_fuel_cryogenic=False,
            ox_tank_pressure_bar=55.0,
            fuel_tank_pressure_bar=58.0,
            chamber_pressure_target_bar=40.0,
            injector_delta_p_ox_bar=8.0,    # 20.0% stiff
            injector_delta_p_fuel_bar=8.5,  # 21.25% stiff
            thrust_stand_tare_offsets_pct=[0.05, -0.04, 0.08, 0.02, -0.03, 0.01],
            thrust_stand_excitation_v=10.01,
            thrust_stand_cal_valid=True,
            sensor_calibration_expired=[],
            ingestion_dropped_samples=0,
            direct_sink_armed=True,
            available_disk_space_gb=85.0,
            prefire_acoustic_psd_db=-28.5,
        )
        self.display_report(report)
        return report

    def run_hold_evaluation(self) -> ReadinessEvaluationReport:
        """Executes evaluation with injected failure conditions (e.g. warm LOX, dropped frames)."""
        report = self.engine.evaluate_readiness(
            run_id="RUN-COUNTDOWN-01",
            cryo_lox_temp_k=98.2,  # WARM LOX!
            cryo_lox_slope_k_s=0.15,  # Unsteady!
            cryo_fuel_temp_k=295.0,
            is_fuel_cryogenic=False,
            ox_tank_pressure_bar=22.0,  # LOW TANK PRESSURE!
            fuel_tank_pressure_bar=58.0,
            chamber_pressure_target_bar=40.0,
            injector_delta_p_ox_bar=4.0,  # 10.0% stiff (<15% chug risk!)
            injector_delta_p_fuel_bar=8.5,
            thrust_stand_tare_offsets_pct=[0.05, -0.04, 0.08, 0.02, -0.03, 0.01],
            thrust_stand_excitation_v=10.01,
            sensor_calibration_expired=["PT-OX-INJ-01"],  # EXPIRED CERT!
            ingestion_dropped_samples=42,  # DROPPED SAMPLES!
            direct_sink_armed=False,  # SINK NOT ARMED!
            available_disk_space_gb=85.0,
            prefire_acoustic_psd_db=-28.5,
        )
        self.display_report(report)
        return report

    def display_report(self, report: ReadinessEvaluationReport) -> None:
        """Renders report items and updates banner colors."""
        self.last_report = report
        self.lbl_verdict.setText(report.verdict.value.replace("_", " "))

        if report.verdict == ReadinessVerdict.GO_FOR_HOTFIRE:
            self.banner_frame.setStyleSheet("""
                QFrame {
                    background-color: #064e3b;
                    border: 2px solid #10b981;
                    border-radius: 6px;
                    padding: 8px;
                }
            """)
            self.lbl_verdict.setStyleSheet("color: #34d399; font-size: 16px; font-weight: 900; letter-spacing: 1px;")
            self.lbl_summary.setText(f"All {report.total_checks} prerequisites satisfied. Zero critical holds.")
            self.hold_box.setText("No active holds. Metrological readiness verified (REQ-SAFE-001/002).")
            self.hold_box.setStyleSheet("background-color: #0f172a; color: #34d399; border: 1px solid #065f46; border-radius: 4px; padding: 4px; font-size: 9px;")
        elif report.verdict == ReadinessVerdict.NO_GO_HOLD:
            self.banner_frame.setStyleSheet("""
                QFrame {
                    background-color: #7f1d1d;
                    border: 2px solid #ef4444;
                    border-radius: 6px;
                    padding: 8px;
                }
            """)
            self.lbl_verdict.setStyleSheet("color: #f87171; font-size: 16px; font-weight: 900; letter-spacing: 1px;")
            self.lbl_summary.setText(f"TEST HOLD RECOMMENDED: {report.failed_checks} critical failures detected!")
            holds_text = "ACTIVE CRITICAL HOLDS:\n" + "\n".join(f"• {h}" for h in report.hold_reasons)
            self.hold_box.setText(holds_text)
            self.hold_box.setStyleSheet("background-color: #450a0a; color: #fca5a5; border: 1px solid #b91c1c; border-radius: 4px; padding: 4px; font-size: 9px; font-weight: 600;")
        else:  # ADVISORY_WARN
            self.banner_frame.setStyleSheet("""
                QFrame {
                    background-color: #78350f;
                    border: 2px solid #f59e0b;
                    border-radius: 6px;
                    padding: 8px;
                }
            """)
            self.lbl_verdict.setStyleSheet("color: #fbbf24; font-size: 16px; font-weight: 900; letter-spacing: 1px;")
            self.lbl_summary.setText(f"Advisory Warning: {report.warning_checks} non-critical warnings raised.")

        # Populate table
        self.table.setRowCount(len(report.items))
        for row, it in enumerate(report.items):
            item_sub = QTableWidgetItem(it.subsystem.value.replace("_", " "))
            item_name = QTableWidgetItem(it.name)
            item_meas = QTableWidgetItem(f"{it.measured_value} {it.unit}".strip())
            item_crit = QTableWidgetItem(it.allowable_range)
            item_status = QTableWidgetItem(it.status.value)

            # Colors
            if it.status == CheckStatus.PASS:
                item_status.setForeground(Qt.green)
            elif it.status == CheckStatus.FAIL:
                item_status.setForeground(Qt.red)
            else:
                item_status.setForeground(Qt.yellow)

            self.table.setItem(row, 0, item_sub)
            self.table.setItem(row, 1, item_name)
            self.table.setItem(row, 2, item_meas)
            self.table.setItem(row, 3, item_crit)
            self.table.setItem(row, 4, item_status)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        """Optional telemetry streaming handler."""
        pass

    def on_refresh(self) -> None:
        """Refreshes evaluation."""
        self.run_nominal_evaluation()
