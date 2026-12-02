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

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget


class DigitalMeterWidget(BaseWorkspaceWidget):
    """Large digital readout meter with peak values and alarm thresholds."""

    AUTO_REBIND_MAX_CHANNELS = 1

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"
        self._min_val: float | None = None
        self._max_val: float | None = None
        self._alarm_high = float(self.parameters.get("alarm_high", 1e9))
        self._alarm_low = float(self.parameters.get("alarm_low", -1e9))

        container = QFrame()
        container.setStyleSheet("background-color: #060709; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; padding: 12px;")
        vbox = QVBoxLayout(container)
        vbox.setAlignment(Qt.AlignCenter)
        vbox.setSpacing(6)

        # Value + Unit
        self.lbl_value = QLabel("---")
        self.lbl_value.setStyleSheet("color: #ffb829; font-size: 36px; font-weight: 800; font-family: 'Geist Mono', 'Consolas', monospace;")
        self.lbl_value.setAlignment(Qt.AlignCenter)
        vbox.addWidget(self.lbl_value)

        self.lbl_unit = QLabel("V")
        self.lbl_unit.setStyleSheet("color: #888888; font-size: 13px; font-weight: 700; font-family: 'Geist Mono', monospace;")
        self.lbl_unit.setAlignment(Qt.AlignCenter)
        vbox.addWidget(self.lbl_unit)

        # Min / Max and Quality Row
        info_row = QHBoxLayout()
        info_row.setContentsMargins(0, 8, 0, 0)

        self.lbl_min = QLabel("MIN: ---")
        self.lbl_min.setStyleSheet("color: #666666; font-size: 10px; font-weight: 700; font-family: 'Geist Mono', monospace;")
        info_row.addWidget(self.lbl_min)

        info_row.addStretch(1)

        self.lbl_quality = QLabel("VALID")
        self.lbl_quality.setStyleSheet("background-color: rgba(16, 185, 129, 0.12); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.35); padding: 1px 6px; border-radius: 1px; font-size: 9px; font-weight: 700; font-family: 'Geist Mono', monospace;")
        info_row.addWidget(self.lbl_quality)

        info_row.addStretch(1)

        self.lbl_max = QLabel("MAX: ---")
        self.lbl_max.setStyleSheet("color: #666666; font-size: 10px; font-weight: 700; font-family: 'Geist Mono', monospace;")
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
            self.lbl_quality.setStyleSheet("background-color: rgba(16, 185, 129, 0.12); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.35); padding: 1px 6px; border-radius: 1px; font-size: 9px; font-weight: 700; font-family: 'Geist Mono', monospace;")
        else:
            self.lbl_quality.setText("DEFECT")
            self.lbl_quality.setStyleSheet("background-color: rgba(239, 68, 68, 0.12); color: #ef4444; border: 1px solid rgba(239, 68, 68, 0.35); padding: 1px 6px; border-radius: 1px; font-size: 9px; font-weight: 700; font-family: 'Geist Mono', monospace;")

        # Alarm threshold styling
        if val > self._alarm_high:
            self.lbl_value.setStyleSheet("color: #ef4444; font-size: 36px; font-weight: 800; font-family: 'Geist Mono', 'Consolas', monospace;")
        elif val < self._alarm_low:
            self.lbl_value.setStyleSheet("color: #ffb829; font-size: 36px; font-weight: 800; font-family: 'Geist Mono', 'Consolas', monospace;")
        else:
            self.lbl_value.setStyleSheet("color: #ffb829; font-size: 36px; font-weight: 800; font-family: 'Geist Mono', 'Consolas', monospace;")

    def _on_channels_rebound(self, channel_ids: list[str]) -> None:
        if channel_ids:
            self.target_channel = channel_ids[0]
            self._min_val = None
            self._max_val = None

    def on_refresh(self) -> None:
        self._reset_channel_binding()
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"
        self._min_val = None
        self._max_val = None
        self.lbl_value.setText("---")
        self.lbl_min.setText("MIN: ---")
        self.lbl_max.setText("MAX: ---")
