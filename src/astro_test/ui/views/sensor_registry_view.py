"""Sensor and Calibration Registry View."""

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

from astro_test.storage.repository import TelemetryRepository
from .base_placeholder import BasePlaceholderView


class SensorRegistryView(BasePlaceholderView):
    """
    Sensor & Calibration Registry View: Registry of physical and synthetic sensors,
    calibration certificate versions, polynomial coefficients, uncertainty records,
    and calibration expiration tracking (REQ-VAL-002, REQ-DB-001).
    """

    def __init__(
        self,
        repository: TelemetryRepository | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            view_title="Sensor & Calibration Registry",
            description="Registry of physical and synthetic sensors, calibration certificate versions, polynomial coefficients, uncertainty records, and calibration expiration tracking.",
            target_stage="Sensor Metrology & Calibration",
            requirements=["REQ-VAL-002", "REQ-DB-001"],
            parent=parent,
        )
        self.repository = repository
        self._build_registry_ui()
        self.refresh_sensors_table()

    def set_repository(self, repository: TelemetryRepository) -> None:
        """Sets the repository reference and refreshes the transducer metrology ledger."""
        self.repository = repository
        self.refresh_sensors_table()

    def _build_registry_ui(self) -> None:
        base_layout = self.layout()
        if base_layout is None:
            base_layout = QVBoxLayout(self)
        base_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        base_layout.setContentsMargins(20, 20, 20, 20)
        base_layout.setSpacing(14)

        # 1. Header Card
        header_card = QFrame()
        header_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        hc_layout = QVBoxLayout(header_card)
        hc_layout.setContentsMargins(12, 10, 12, 10)
        hc_layout.setSpacing(6)

        title = QLabel("SENSOR & CALIBRATION METROLOGY LEDGER")
        title.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 700; letter-spacing: 0.8px;")
        hc_layout.addWidget(title)

        desc = QLabel(
            "Governing Requirements: REQ-VAL-002 (Calibration Traceability), REQ-DB-001 (SQLite Metrology Schema). "
            "Raw transducer voltages are preserved prior to engineering unit transformation."
        )
        desc.setStyleSheet("color: #898989; font-size: 11px;")
        desc.setWordWrap(True)
        hc_layout.addWidget(desc)

        # Explicit Synthetic Fixture Notice Banner
        synthetic_notice = QLabel(
            "METROLOGY NOTICE: In software-only simulation mode, all transducer records, serial numbers, "
            "and calibration certificates are synthetic mock fixtures for algorithmic testing. "
            "No physical NIST/ISO-17025 certification or factory calibration is asserted."
        )
        synthetic_notice.setStyleSheet("background-color: rgba(255, 184, 41, 0.10); color: #ffb829; border: 1px solid #ffb829; border-radius: 1px; padding: 6px 10px; font-size: 11px; font-weight: 600; font-family: 'Geist Mono', monospace;")
        synthetic_notice.setWordWrap(True)
        hc_layout.addWidget(synthetic_notice)
        base_layout.addWidget(header_card)

        # 2. Registered Sensors Table
        table_card = QFrame()
        table_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        tc_layout = QVBoxLayout(table_card)
        tc_layout.setContentsMargins(12, 10, 12, 10)
        tc_layout.setSpacing(8)

        tbl_bar = QHBoxLayout()
        tbl_title = QLabel("ACTIVE TRANSDUCERS & CALIBRATION POLYNOMIALS (BACKED BY SQLITE)")
        tbl_title.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 700; letter-spacing: 0.5px;")
        tbl_bar.addWidget(tbl_title)
        tbl_bar.addStretch(1)

        btn_recal = QPushButton("⚖️ IN-SITU RECALIBRATION ASSISTANT +")
        btn_recal.setStyleSheet("""
            QPushButton {
                background-color: rgba(16, 185, 129, 0.12);
                color: #10b981;
                border: 1px solid #10b981;
                border-radius: 1px;
                font-size: 11px;
                font-weight: 700;
                padding: 5px 12px;
                text-transform: uppercase;
            }
            QPushButton:hover {
                background-color: #10b981;
                color: #000000;
            }
        """)
        btn_recal.clicked.connect(self._open_recalibration_assistant)
        tbl_bar.addWidget(btn_recal)
        tc_layout.addLayout(tbl_bar)

        self.table = QTableWidget()
        self.table.setColumnCount(9)
        self.table.setHorizontalHeaderLabels([
            "Sensor ID", "Quantity", "Manufacturer", "Model", "Serial #", "Transfer Function", "Cal Cert #", "Expiration", "Status"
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

        tc_layout.addWidget(self.table)
        base_layout.addWidget(table_card, 1)

        # 3. Metrological Integrity Notice Card
        notice_card = QFrame()
        notice_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        nc_layout = QVBoxLayout(notice_card)
        nc_layout.setContentsMargins(12, 10, 12, 10)
        nc_layout.setSpacing(6)

        nc_title = QLabel("CALIBRATION IMMUTABILITY & AUDIT PROVENANCE (REQ-VAL-002)")
        nc_title.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 700; letter-spacing: 0.5px;")
        nc_layout.addWidget(nc_title)

        nc_desc = QLabel(
            "• Append-Only Calibration Ledger: Transducer coefficients cannot be overwritten once associated with an active run.\n"
            "• Dual-Field Storage: Raw ADC voltage (V) and derived physical values are stored side-by-side in SQLite measurements_raw.\n"
            "• Illustrative Fixtures: All calibration records shown are deterministic synthetic fixtures. Physical hardware integration requires verified NIST/ISO-17025 certificates."
        )
        nc_desc.setStyleSheet("color: #898989; font-size: 11px; line-height: 1.5;")
        nc_layout.addWidget(nc_desc)
        base_layout.addWidget(notice_card)

    def refresh_sensors_table(self) -> None:
        """Populates transducer table from database repository or default mock fixtures."""
        default_sensors_data = [
            ("PT-SYNTH-01", "Pressure", "Synthetic Metrology", "PT-2000X", "SN-SYNTH-P01", "y = 1000.0 * V + 0.0 (kPa)", "MOCK-SYNTH-PT01", "2028-12-31", "SYNTHETIC_MOCK (NO PHYSICAL CALIBRATION)"),
            ("TC-SYNTH-02", "Temperature", "Synthetic Metrology", "TC-K-TYPE", "SN-SYNTH-T02", "y = 50.0 * V - 200.0 (°C)", "MOCK-SYNTH-TC02", "2028-12-31", "SYNTHETIC_MOCK (NO PHYSICAL CALIBRATION)"),
            ("ACC-SYNTH-03", "Vibration", "Synthetic Metrology", "ACCEL-3D", "SN-SYNTH-A03", "y = 100.0 * V - 500.0 (m/s²)", "MOCK-SYNTH-AC03", "2028-12-31", "SYNTHETIC_MOCK (NO PHYSICAL CALIBRATION)"),
            ("FM-SYNTH-04", "Flow", "Synthetic Metrology", "FLOW-MAG", "SN-SYNTH-F04", "y = 50.0 * V + 0.0 (L/min)", "MOCK-SYNTH-FM04", "2028-12-31", "SYNTHETIC_MOCK (NO PHYSICAL CALIBRATION)"),
        ]

        if self.repository:
            try:
                from astro_test.services.calibration_service import CalibrationService, CalibrationStatusEnum
                cal_service = CalibrationService(self.repository)
                db_sensors = self.repository.get_sensors()
                db_cals = {c["sensor_id"]: c for c in self.repository.get_calibration_records()}
                rows = []
                transfer_funcs = {
                    "PT-SYNTH-01": "y = 1000.0 * V + 0.0 (kPa)",
                    "TC-SYNTH-02": "y = 50.0 * V - 200.0 (°C)",
                    "ACC-SYNTH-03": "y = 100.0 * V - 500.0 (m/s²)",
                    "FM-SYNTH-04": "y = 50.0 * V + 0.0 (L/min)",
                }
                for s in db_sensors:
                    sid = s["sensor_id"]
                    cal = db_cals.get(sid, {})
                    cal_cert = s.get("calibration_reference") or cal.get("calibration_id") or "MOCK-SYNTH-01"
                    due = s.get("calibration_due_date") or cal.get("valid_until") or "2028-12-31"
                    t_func = transfer_funcs.get(sid, "y = 1.0 * V + 0.0")
                    audit = cal_service.audit_sensor(sid)
                    if s.get("is_synthetic", 1):
                        status = f"SYNTHETIC_MOCK ({audit.status.value})"
                    else:
                        status = f"{audit.status.value} (Cert: {cal_cert})"
                    rows.append((
                        sid,
                        s.get("physical_quantity", "Unknown"),
                        s.get("manufacturer", "Synthetic Metrology"),
                        s.get("model", "VIRTUAL_TRANSDUCER"),
                        s.get("serial_number", "SN-SYNTH"),
                        t_func,
                        cal_cert,
                        due,
                        status,
                    ))
                if db_sensors:
                    default_sensors_data = rows
            except Exception:
                pass

        self.table.setRowCount(len(default_sensors_data))
        for row, data in enumerate(default_sensors_data):
            for col, val in enumerate(data):
                item = QTableWidgetItem(str(val))
                if col == 8:  # Status
                    val_str = str(val).upper()
                    if "EXPIRED" in val_str:
                        item.setForeground(Qt.GlobalColor.red)
                    elif "MISSING" in val_str:
                        item.setForeground(Qt.GlobalColor.magenta)
                    elif "NOT_YET_VALID" in val_str:
                        item.setForeground(Qt.GlobalColor.yellow)
                    elif "SYNTHETIC" in val_str:
                        item.setForeground(Qt.GlobalColor.cyan)
                    else:
                        item.setForeground(Qt.GlobalColor.green)
                self.table.setItem(row, col, item)

    def _open_recalibration_assistant(self) -> None:
        """Opens the in-situ metrology and recalibration assistant dialog."""
        from astro_test.ui.dialogs.sensor_recalibration_dialog import SensorRecalibrationDialog

        dlg = SensorRecalibrationDialog(repository=self.repository, parent=self)
        dlg.calibration_applied.connect(lambda sid: self.refresh_sensors_table())
        dlg.exec()
        self.refresh_sensors_table()
