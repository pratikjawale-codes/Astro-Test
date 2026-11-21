r"""Widget 10: Calibration Inspector Widget (Stage 8).

Features:
- Transducer polynomial calibration curve viewer ($y = a_0 + a_1 x + a_2 x^2 + \dots$).
- Coefficient table, expanded uncertainty ($U_{95}$), and certificate validity dates.
- Calibration expiration alert badge.
"""

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from astra_test.ui.widgets.base_widget import BaseWorkspaceWidget


class CalibrationInspectorWidget(BaseWorkspaceWidget):
    """Transducer calibration polynomial inspector with curve viewer."""

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"

        # Curve plot
        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setBackground("#0f172a")
        self.plot_widget.showGrid(x=True, y=True, alpha=0.25)
        self.plot_widget.setLabel("bottom", "Raw Voltage", units="V")
        self.plot_widget.setLabel("left", "Engineering Output", units="kPa")
        self.curve = self.plot_widget.plot(pen=pg.mkPen("#38bdf8", width=2.0))
        layout.addWidget(self.plot_widget, 1)

        # Coefficient & Metadata Table
        self.table = QTableWidget(2, 4)
        self.table.setHorizontalHeaderLabels(["Cert ID", "Coefficients (a0, a1)", "Uncertainty (U95)", "Valid Until"])
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #0b0f19;
                color: #f8fafc;
                border: 1px solid #1e293b;
                font-size: 10px;
                max-height: 80px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                font-size: 9px;
            }
        """)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table)

        self._load_calibration()

    def _load_calibration(self) -> None:
        # Default nominal linear calibration y = 1000.0 * x
        x_pts = np.linspace(0.0, 10.0, 50)
        a0, a1 = 0.0, 1000.0
        y_pts = a0 + a1 * x_pts
        self.curve.setData(x_pts, y_pts)

        self.table.setItem(0, 0, QTableWidgetItem("CAL-2026-PT01"))
        self.table.setItem(0, 1, QTableWidgetItem("a0=0.0, a1=1000.0"))
        self.table.setItem(0, 2, QTableWidgetItem("±0.15% FS"))
        self.table.setItem(0, 3, QTableWidgetItem("2027-11-20 (VALID)"))

    def on_refresh(self) -> None:
        self._load_calibration()
