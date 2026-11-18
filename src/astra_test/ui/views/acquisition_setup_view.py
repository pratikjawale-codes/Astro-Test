"""Acquisition Setup and Channel Mapping View."""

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

from astra_test.contracts.channel import get_default_synthetic_channels
from .base_placeholder import BasePlaceholderView


class AcquisitionSetupView(BasePlaceholderView):
    """
    Acquisition Setup View: Configuration interface for data sources,
    hardware/synthetic channel mapping, sampling rates, physical units,
    and deterministic source adapter parameters (REQ-SIM-001, REQ-SIM-002, REQ-VAL-001).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            view_title="Acquisition Setup & Channel Mapping",
            description="Hardware and synthetic source configuration, transducer channel mapping, sampling rates, and deterministic fault injection parameters.",
            target_stage="Stage 2 (Simulator) & Stage 3 (Acquisition)",
            requirements=["REQ-SIM-001", "REQ-SIM-002", "REQ-VAL-001"],
            parent=parent,
        )
        self._build_acquisition_ui()

    def _build_acquisition_ui(self) -> None:
        # Get existing layout from BasePlaceholderView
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

        title = QLabel("TELEMETRY CHANNEL MAPPING & SOURCE TOPOLOGY")
        title.setStyleSheet("color: #38bdf8; font-size: 14px; font-weight: 700; letter-spacing: 0.8px;")
        hc_layout.addWidget(title)

        desc = QLabel(
            "Governing Requirements: REQ-SIM-001 (Deterministic Telemetry), REQ-SIM-002 (Fault Injection), "
            "REQ-VAL-001 (Range & Quality Validation). Telemetry source is locked to passive synthetic simulation."
        )
        desc.setStyleSheet("color: #94a3b8; font-size: 11px;")
        desc.setWordWrap(True)
        hc_layout.addWidget(desc)
        base_layout.addWidget(header_card)

        # 2. Channel Configuration Table
        table_card = QFrame()
        table_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 12px;")
        tc_layout = QVBoxLayout(table_card)
        tc_layout.setContentsMargins(12, 10, 12, 10)
        tc_layout.setSpacing(8)

        tbl_title = QLabel("CONFIGURED TELEMETRY CHANNELS (DEFAULT SYNTHETIC DAQ)")
        tbl_title.setStyleSheet("color: #f1f5f9; font-size: 12px; font-weight: 700;")
        tc_layout.addWidget(tbl_title)

        self.table = QTableWidget()
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels([
            "Channel ID", "Sensor ID", "Signal Label", "Quantity", "Nominal Range", "Unit", "Rate (Hz)", "Source Adapter"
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
        base_layout.addWidget(table_card, 1)

        # 3. Fault Injection & Source Architecture Card
        fault_card = QFrame()
        fault_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 12px;")
        fc_layout = QVBoxLayout(fault_card)
        fc_layout.setContentsMargins(12, 10, 12, 10)
        fc_layout.setSpacing(6)

        fc_title = QLabel("DETERMINISTIC SIMULATION CAPABILITIES (REQ-SIM-002)")
        fc_title.setStyleSheet("color: #f1f5f9; font-size: 12px; font-weight: 700;")
        fc_layout.addWidget(fc_title)

        fc_desc = QLabel(
            "• Reproducible Random Seeds: Guarantees 100% bit-exact time series regeneration across runs.\n"
            "• Programmable Fault Injection: Noise injection, spike anomalies, dropouts, flatlines, and out-of-range excursions.\n"
            "• Rate Synchronization: Thread-safe queue delivery with independent sampling rates (100 Hz / 10 Hz).\n"
            "• Passive Safety Boundary: Complete software and process isolation from test-stand hardware actuators."
        )
        fc_desc.setStyleSheet("color: #94a3b8; font-size: 11px; line-height: 1.5;")
        fc_layout.addWidget(fc_desc)
        base_layout.addWidget(fault_card)
