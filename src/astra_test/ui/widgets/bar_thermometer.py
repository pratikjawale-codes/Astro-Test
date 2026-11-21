"""Widget 4: Bar / Thermometer Gauge Widget (Stage 8).

Features:
- Visual bar / level indicator with configurable min, max, warn, and crit thresholds.
- Color zones: Normal (Green), Warning (Amber), Critical (Red).
- Dynamic current setpoint needle and percentage readout.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
)

from astra_test.contracts.measurement import MeasurementRecord
from astra_test.ui.widgets.base_widget import BaseWorkspaceWidget


class BarThermometerWidget(BaseWorkspaceWidget):
    """Bar / thermometer level gauge with visual limit zones."""

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"
        self._min_val = float(self.parameters.get("min_val", 0.0))
        self._max_val = float(self.parameters.get("max_val", 100.0))
        self._warn_val = float(self.parameters.get("warn_val", 75.0))
        self._crit_val = float(self.parameters.get("crit_val", 90.0))

        vbox = QVBoxLayout()
        vbox.setSpacing(6)

        # Header readout
        h_row = QHBoxLayout()
        self.lbl_readout = QLabel(f"0.00 {self.parameters.get('unit', '')}")
        self.lbl_readout.setStyleSheet("color: #f8fafc; font-size: 16px; font-weight: 700; font-family: 'Consolas', monospace;")
        h_row.addWidget(self.lbl_readout)

        h_row.addStretch(1)

        self.lbl_pct = QLabel("0%")
        self.lbl_pct.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 600;")
        h_row.addWidget(self.lbl_pct)
        vbox.addLayout(h_row)

        # Progress bar gauge
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(24)
        self.bar.setStyleSheet("""
            QProgressBar {
                background-color: #1e293b;
                border: 1px solid #334155;
                border-radius: 4px;
            }
            QProgressBar::chunk {
                background-color: #10b981;
                border-radius: 3px;
            }
        """)
        vbox.addWidget(self.bar)

        # Scale limits footer
        scale_row = QHBoxLayout()
        lbl_min = QLabel(f"{self._min_val:.0f}")
        lbl_min.setStyleSheet("color: #64748b; font-size: 9px;")
        scale_row.addWidget(lbl_min)

        scale_row.addStretch(1)

        lbl_warn = QLabel(f"WARN: {self._warn_val:.0f}")
        lbl_warn.setStyleSheet("color: #f59e0b; font-size: 9px; font-weight: 600;")
        scale_row.addWidget(lbl_warn)

        scale_row.addStretch(1)

        lbl_max = QLabel(f"{self._max_val:.0f}")
        lbl_max.setStyleSheet("color: #ef4444; font-size: 9px; font-weight: 600;")
        scale_row.addWidget(lbl_max)
        vbox.addLayout(scale_row)

        layout.addLayout(vbox)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        if record.channel_id != self.target_channel:
            return

        val = record.engineering_value
        unit = record.engineering_unit or ""
        self.lbl_readout.setText(f"{val:.2f} {unit}")

        span = max(1e-6, self._max_val - self._min_val)
        clamped = max(self._min_val, min(self._max_val, val))
        pct = (clamped - self._min_val) / span
        self.bar.setValue(int(pct * 1000))
        self.lbl_pct.setText(f"{pct * 100:.1f}%")

        # Color zone updates
        if val >= self._crit_val:
            self.bar.setStyleSheet("""
                QProgressBar { background-color: #1e293b; border: 1px solid #ef4444; border-radius: 4px; }
                QProgressBar::chunk { background-color: #ef4444; border-radius: 3px; }
            """)
        elif val >= self._warn_val:
            self.bar.setStyleSheet("""
                QProgressBar { background-color: #1e293b; border: 1px solid #f59e0b; border-radius: 4px; }
                QProgressBar::chunk { background-color: #f59e0b; border-radius: 3px; }
            """)
        else:
            self.bar.setStyleSheet("""
                QProgressBar { background-color: #1e293b; border: 1px solid #334155; border-radius: 4px; }
                QProgressBar::chunk { background-color: #10b981; border-radius: 3px; }
            """)
