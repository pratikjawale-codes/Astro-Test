"""Widget 3: Digital Meter Readout Widget (Stage 8).

Features:
- Large high-contrast numerical readout with units and channel tag.
- Peak minimum and maximum indicators.
- Quality status chip (GOOD, SPIKE, OUT_OF_RANGE).
- Dynamic border and value color change when exceeding configured alarm thresholds.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
)

from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.quality_status import QualityStatus
from astra_test.ui.widgets.base_widget import BaseWorkspaceWidget


class DigitalMeterWidget(BaseWorkspaceWidget):
    """Large digital readout meter with peak values and alarm thresholds."""

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"
        self._min_val: float | None = None
        self._max_val: float | None = None
        self._alarm_high = float(self.parameters.get("alarm_high", 1e9))
        self._alarm_low = float(self.parameters.get("alarm_low", -1e9))

        container = QFrame()
        container.setStyleSheet("background-color: #0b0f19; border: 1px solid #1e293b; border-radius: 6px; padding: 12px;")
        vbox = QVBoxLayout(container)
        vbox.setAlignment(Qt.AlignCenter)
        vbox.setSpacing(6)

        # Value + Unit
        self.lbl_value = QLabel("---")
        self.lbl_value.setStyleSheet("color: #38bdf8; font-size: 36px; font-weight: 800; font-family: 'Consolas', monospace;")
        self.lbl_value.setAlignment(Qt.AlignCenter)
        vbox.addWidget(self.lbl_value)

        self.lbl_unit = QLabel("V")
        self.lbl_unit.setStyleSheet("color: #94a3b8; font-size: 13px; font-weight: 600;")
        self.lbl_unit.setAlignment(Qt.AlignCenter)
        vbox.addWidget(self.lbl_unit)

        # Min / Max and Quality Row
        info_row = QHBoxLayout()
        info_row.setContentsMargins(0, 8, 0, 0)

        self.lbl_min = QLabel("MIN: ---")
        self.lbl_min.setStyleSheet("color: #64748b; font-size: 10px; font-weight: 600;")
        info_row.addWidget(self.lbl_min)

        info_row.addStretch(1)

        self.lbl_quality = QLabel("VALID")
        self.lbl_quality.setStyleSheet("background-color: #064e3b; color: #34d399; padding: 1px 6px; border-radius: 3px; font-size: 9px; font-weight: 700;")
        info_row.addWidget(self.lbl_quality)

        info_row.addStretch(1)

        self.lbl_max = QLabel("MAX: ---")
        self.lbl_max.setStyleSheet("color: #64748b; font-size: 10px; font-weight: 600;")
        info_row.addWidget(self.lbl_max)

        vbox.addLayout(info_row)
        layout.addWidget(container, 1)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        if record.channel_id != self.target_channel:
            return

        val = record.engineering_value
        unit = record.engineering_unit or "V"

        if self._min_val is None or val < self._min_val:
            self._min_val = val
        if self._max_val is None or val > self._max_val:
            self._max_val = val

        self.lbl_value.setText(f"{val:.2f}")
        self.lbl_unit.setText(unit)
        self.lbl_min.setText(f"MIN: {self._min_val:.1f}")
        self.lbl_max.setText(f"MAX: {self._max_val:.1f}")

        # Quality Chip
        if record.quality_status == QualityStatus.GOOD or record.quality_status == 0:
            self.lbl_quality.setText("VALID")
            self.lbl_quality.setStyleSheet("background-color: #064e3b; color: #34d399; padding: 1px 6px; border-radius: 3px; font-size: 9px; font-weight: 700;")
        else:
            self.lbl_quality.setText("DEFECT")
            self.lbl_quality.setStyleSheet("background-color: #7f1d1d; color: #f87171; padding: 1px 6px; border-radius: 3px; font-size: 9px; font-weight: 700;")

        # Alarm threshold styling
        if val > self._alarm_high:
            self.lbl_value.setStyleSheet("color: #ef4444; font-size: 36px; font-weight: 800; font-family: 'Consolas', monospace;")
        elif val < self._alarm_low:
            self.lbl_value.setStyleSheet("color: #f59e0b; font-size: 36px; font-weight: 800; font-family: 'Consolas', monospace;")
        else:
            self.lbl_value.setStyleSheet("color: #38bdf8; font-size: 36px; font-weight: 800; font-family: 'Consolas', monospace;")

    def on_refresh(self) -> None:
        self._min_val = None
        self._max_val = None
        self.lbl_value.setText("---")
        self.lbl_min.setText("MIN: ---")
        self.lbl_max.setText("MAX: ---")
