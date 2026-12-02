"""Widget 4: Bar / Thermometer Gauge Widget (Stage 8).

Features:
- Visual bar / level indicator with configurable min, max, warn, and crit thresholds.
- Color zones: Normal (Green), Warning (Amber), Critical (Red).
- Dynamic current setpoint needle and percentage readout.
"""

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
)

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget


class BarThermometerWidget(BaseWorkspaceWidget):
    """Bar / thermometer level gauge with visual limit zones."""

    AUTO_REBIND_MAX_CHANNELS = 1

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
        self.lbl_readout.setStyleSheet("color: #ffb829; font-size: 16px; font-weight: 700; font-family: 'Geist Mono', 'Consolas', monospace;")
        h_row.addWidget(self.lbl_readout)

        h_row.addStretch(1)

        self.lbl_pct = QLabel("0%")
        self.lbl_pct.setStyleSheet("color: #888888; font-size: 12px; font-weight: 700; font-family: 'Geist Mono', monospace;")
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
                background-color: #060709;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
            }
            QProgressBar::chunk {
                background-color: #10b981;
                border-radius: 1px;
            }
        """)
        vbox.addWidget(self.bar)

        # Scale limits footer
        scale_row = QHBoxLayout()
        self.lbl_scale_min = QLabel(f"{self._min_val:.0f}")
        self.lbl_scale_min.setStyleSheet("color: #666666; font-size: 9px; font-family: 'Geist Mono', monospace;")
        scale_row.addWidget(self.lbl_scale_min)

        scale_row.addStretch(1)

        self.lbl_scale_warn = QLabel(f"WARN: {self._warn_val:.0f}")
        self.lbl_scale_warn.setStyleSheet("color: #ffb829; font-size: 9px; font-weight: 700; font-family: 'Geist Mono', monospace;")
        scale_row.addWidget(self.lbl_scale_warn)

        scale_row.addStretch(1)

        self.lbl_scale_max = QLabel(f"{self._max_val:.0f}")
        self.lbl_scale_max.setStyleSheet("color: #ef4444; font-size: 9px; font-weight: 700; font-family: 'Geist Mono', monospace;")
        scale_row.addWidget(self.lbl_scale_max)
        vbox.addLayout(scale_row)

        layout.addLayout(vbox)

    def _on_channels_rebound(self, channel_ids: list[str]) -> None:
        if channel_ids:
            self.target_channel = channel_ids[0]
            self._auto_scaled = False

    def on_refresh(self) -> None:
        self._reset_channel_binding()
        self.target_channel = self.channel_ids[0] if self.channel_ids else "CH-001"
        self._min_val = float(self.parameters.get("min_val", 0.0))
        self._max_val = float(self.parameters.get("max_val", 100.0))
        self._warn_val = float(self.parameters.get("warn_val", 75.0))
        self._crit_val = float(self.parameters.get("crit_val", 90.0))
        self._auto_scaled = False
        self.lbl_scale_min.setText(f"{self._min_val:.0f}")
        self.lbl_scale_warn.setText(f"WARN: {self._warn_val:.0f}")
        self.lbl_scale_max.setText(f"{self._max_val:.0f}")
        self.lbl_readout.setText(f"0.00 {self.parameters.get('unit', '')}")
        self.lbl_pct.setText("0%")
        self.bar.setValue(0)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        if record.channel_id != self.target_channel:
            return

        val = record.engineering_value
        unit = record.engineering_unit or ""
        if self._auto_rebound:
            if not getattr(self, "_auto_scaled", False):
                lo = val - max(abs(val) * 0.25, 1e-3) if val < 0 else 0.0
                hi = max(val * 1.5, lo + max(abs(val) * 0.5, 1e-3))
                self._min_val = lo
                self._max_val = hi
                self._auto_scaled = True
            elif val < self._min_val or val > self._max_val:
                self._min_val = min(self._min_val, val)
                self._max_val = max(self._max_val, val * 1.1 if val > 0 else val)
            span_auto = max(1e-9, self._max_val - self._min_val)
            self._warn_val = self._min_val + 0.75 * span_auto
            self._crit_val = self._min_val + 0.90 * span_auto
            fmt_s = ".4f" if span_auto < 2.0 else ".1f"
            self.lbl_scale_min.setText(f"{self._min_val:{fmt_s}}")
            self.lbl_scale_warn.setText(f"WARN: {self._warn_val:{fmt_s}}")
            self.lbl_scale_max.setText(f"{self._max_val:{fmt_s}}")

        fmt_v = ".4f" if (0.0 < abs(val) < 1.0) else ".2f"
        self.lbl_readout.setText(f"{val:{fmt_v}} {unit}")

        span = max(1e-6, self._max_val - self._min_val)
        clamped = max(self._min_val, min(self._max_val, val))
        pct = (clamped - self._min_val) / span
        self.bar.setValue(int(pct * 1000))
        self.lbl_pct.setText(f"{pct * 100:.1f}%")

        # Color zone updates
        if val >= self._crit_val:
            self.bar.setStyleSheet("""
                QProgressBar { background-color: #060709; border: 1px solid #ef4444; border-radius: 1px; }
                QProgressBar::chunk { background-color: #ef4444; border-radius: 1px; }
            """)
        elif val >= self._warn_val:
            self.bar.setStyleSheet("""
                QProgressBar { background-color: #060709; border: 1px solid #ffb829; border-radius: 1px; }
                QProgressBar::chunk { background-color: #ffb829; border-radius: 1px; }
            """)
        else:
            self.bar.setStyleSheet("""
                QProgressBar { background-color: #060709; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; }
                QProgressBar::chunk { background-color: #10b981; border-radius: 1px; }
            """)
