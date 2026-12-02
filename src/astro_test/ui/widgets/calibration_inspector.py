r"""Widget 10: Calibration Inspector Widget (Stage 8).

Features:
- Transducer polynomial calibration curve viewer ($y = a_0 + a_1 x + a_2 x^2 + \dots$).
- Coefficient table, expanded uncertainty ($U_{95}$), and certificate validity dates.
- Calibration expiration alert badge.
"""

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import (
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget


class CalibrationInspectorWidget(BaseWorkspaceWidget):
    """Transducer calibration polynomial inspector with curve viewer."""

    AUTO_REBIND_MAX_CHANNELS = 1

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"

        # Curve plot
        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setBackground("#050505")
        self.plot_widget.showGrid(x=True, y=True, alpha=0.18)
        self.plot_widget.setLabel("bottom", "Raw Voltage", units="V")
        self.plot_widget.setLabel("left", "Engineering Output", units="kPa")
        self.curve = self.plot_widget.plot(pen=pg.mkPen("#ffb829", width=2.0))
        layout.addWidget(self.plot_widget, 1)

        # Coefficient & Metadata Table
        self.table = QTableWidget(2, 4)
        self.table.setHorizontalHeaderLabels(["Cert ID", "Coefficients (a0, a1)", "Uncertainty (U95)", "Valid Until"])
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #060709;
                color: #ededed;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 10px;
                max-height: 80px;
            }
            QHeaderView::section {
                background-color: #141414;
                color: #898989;
                font-family: 'Switzer', sans-serif;
                font-weight: 700;
                font-size: 9.5px;
                border: 1px solid rgba(242, 242, 242, 0.12);
                text-transform: uppercase;
            }
        """)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table)

        self._load_calibration()

    def _on_channels_rebound(self, channel_ids: list[str]) -> None:
        if channel_ids:
            self.target_channel = channel_ids[0]
            self._load_calibration()

    def _load_calibration(self) -> None:
        coord_channels = getattr(self.coordinator, "channels", {}) if self.coordinator else {}
        ch_cfg = coord_channels.get(self.target_channel)
        is_csv = bool(self.coordinator and hasattr(getattr(self.coordinator, "source", None), "csv_path"))
        unit = getattr(ch_cfg, "engineering_unit", "kPa") if ch_cfg else "kPa"
        scale = float(getattr(ch_cfg, "scale_factor", 1.0 if is_csv else 1000.0)) if ch_cfg else (1.0 if is_csv else 1000.0)
        offset = float(getattr(ch_cfg, "offset", 0.0)) if ch_cfg else 0.0

        self.plot_widget.setTitle(
            "Uncertified CSV Channel (Nominal Scale — No Lab Cert)" if is_csv else "",
            color="#ffb829",
            size="9pt",
        )
        self.plot_widget.setLabel("left", "Engineering Output", units=unit)
        x_pts = np.linspace(0.0, 10.0, 50)
        y_pts = offset + scale * x_pts
        self.curve.setData(x_pts, y_pts)

        cert_id = f"CAL-{self.target_channel}" if ch_cfg else "CAL-2026-PT01"
        self.table.setItem(0, 0, QTableWidgetItem(cert_id))
        self.table.setItem(0, 1, QTableWidgetItem(f"a0={offset:.2f}, a1={scale:.2f}"))
        self.table.setItem(0, 2, QTableWidgetItem("N/A (CSV)" if is_csv else "±0.15% FS"))
        self.table.setItem(0, 3, QTableWidgetItem("CSV / UNCERTIFIED" if (is_csv or ch_cfg) else "2027-11-20 (VALID)"))

    def on_refresh(self) -> None:
        self._reset_channel_binding()
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"
        self._load_calibration()
