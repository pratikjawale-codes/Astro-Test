"""Sensor and Calibration Registry View."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .base_placeholder import BasePlaceholderView


class SensorRegistryView(BasePlaceholderView):
    """
    Sensor & Calibration Registry View: Registry of physical and synthetic sensors,
    calibration certificate versions, polynomial coefficients, uncertainty records,
    and calibration expiration tracking (REQ-VAL-002, REQ-DB-001).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            view_title="Sensor & Calibration Registry",
            description="Registry of physical and synthetic sensors, calibration certificate versions, polynomial coefficients, uncertainty records, and calibration expiration tracking.",
            target_stage="Stage 4 (SQLite Persistence)",
            requirements=["REQ-VAL-002", "REQ-DB-001"],
            parent=parent,
        )
        self._build_registry_ui()

    def _build_registry_ui(self) -> None:
        base_layout = self.layout()
        if base_layout is None:
            base_layout = QVBoxLayout(self)
        base_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        base_layout.setContentsMargins(20, 20, 20, 20)
        base_layout.setSpacing(14)

        # 1. Header Card
        header_card = QFrame()
        header_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 12px;")
        hc_layout = QVBoxLayout(header_card)
        hc_layout.setContentsMargins(12, 10, 12, 10)
        hc_layout.setSpacing(6)

        title = QLabel("SENSOR & CALIBRATION METROLOGY LEDGER")
        title.setStyleSheet("color: #38bdf8; font-size: 14px; font-weight: 700; letter-spacing: 0.8px;")
        hc_layout.addWidget(title)

        desc = QLabel(
            "Governing Requirements: REQ-VAL-002 (Calibration Traceability), REQ-DB-001 (SQLite Metrology Schema). "
            "Raw transducer voltages are preserved prior to engineering unit transformation."
        )
        desc.setStyleSheet("color: #94a3b8; font-size: 11px;")
        desc.setWordWrap(True)
        hc_layout.addWidget(desc)
        base_layout.addWidget(header_card)

        # 2. Registered Sensors Table
        table_card = QFrame()
        table_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 12px;")
        tc_layout = QVBoxLayout(table_card)
        tc_layout.setContentsMargins(12, 10, 12, 10)
        tc_layout.setSpacing(8)

        tbl_title = QLabel("ACTIVE TRANSDUCERS & CALIBRATION POLYNOMIALS")
        tbl_title.setStyleSheet("color: #f1f5f9; font-size: 12px; font-weight: 700;")
        tc_layout.addWidget(tbl_title)

        self.table = QTableWidget()
        self.table.setColumnCount(9)
        self.table.setHorizontalHeaderLabels([
            "Sensor ID", "Quantity", "Manufacturer", "Model", "Serial #", "Transfer Function", "Cal Cert #", "Expiration", "Status"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #0f172a;
                border: 1px solid #1f2937;
                border-radius: 6px;
                gridline-color: #1f2937;
                color: #e2e8f0;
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

        sensors_data = [
            ("PT-SYNTH-01", "Pressure", "Synthetic Metrology", "PT-2000X", "SN-SYNTH-P01", "y = 1000.0 * V + 0.0 (kPa)", "CERT-2024-PT01", "2028-12-31", "VALIDATED"),
            ("TC-SYNTH-02", "Temperature", "Synthetic Metrology", "TC-K-TYPE", "SN-SYNTH-T02", "y = 50.0 * V - 200.0 (°C)", "CERT-2024-TC02", "2028-12-31", "VALIDATED"),
            ("ACC-SYNTH-03", "Vibration", "Synthetic Metrology", "ACCEL-3D", "SN-SYNTH-A03", "y = 10.0 * V + 0.0 (g)", "CERT-2024-AC03", "2028-12-31", "VALIDATED"),
            ("FM-SYNTH-04", "Mass Flow", "Synthetic Metrology", "FLOW-MAG", "SN-SYNTH-F04", "y = 5.0 * V + 0.0 (kg/s)", "CERT-2024-FM04", "2028-12-31", "VALIDATED"),
        ]

        self.table.setRowCount(len(sensors_data))
        for row, data in enumerate(sensors_data):
            for col, val in enumerate(data):
                item = QTableWidgetItem(val)
                if col == 8:  # Status
                    item.setForeground(Qt.GlobalColor.green)
                self.table.setItem(row, col, item)

        tc_layout.addWidget(self.table)
        base_layout.addWidget(table_card, 1)

        # 3. Metrological Integrity Notice Card
        notice_card = QFrame()
        notice_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 12px;")
        nc_layout = QVBoxLayout(notice_card)
        nc_layout.setContentsMargins(12, 10, 12, 10)
        nc_layout.setSpacing(6)

        nc_title = QLabel("CALIBRATION IMMUTABILITY & AUDIT PROVENANCE (REQ-VAL-002)")
        nc_title.setStyleSheet("color: #f1f5f9; font-size: 12px; font-weight: 700;")
        nc_layout.addWidget(nc_title)

        nc_desc = QLabel(
            "• Append-Only Calibration Ledger: Transducer coefficients cannot be overwritten once associated with an active run.\n"
            "• Dual-Field Storage: Raw ADC voltage (V) and derived physical values are stored side-by-side in SQLite measurements_raw.\n"
            "• Expiration Watchdog: Samples acquired under expired calibration certificates are tagged with QualityStatus bitmask warnings."
        )
        nc_desc.setStyleSheet("color: #94a3b8; font-size: 11px; line-height: 1.5;")
        nc_layout.addWidget(nc_desc)
        base_layout.addWidget(notice_card)
