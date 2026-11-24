"""Telemetry channel status card widget."""

import math
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from astra_test.contracts.quality_status import QualityStatus


class ChannelCard(QFrame):
    """
    Card widget displaying real-time telemetry value, raw volts, quality badge,
    and effective sampling rate for a single channel.
    """

    def __init__(
        self,
        channel_id: str,
        label: str,
        engineering_unit: str,
        raw_unit: str = "V",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.channel_id = channel_id
        self.label_text = label
        self.engineering_unit = engineering_unit
        self.raw_unit = raw_unit

        self._min_val = float('inf')
        self._max_val = float('-inf')
        self._is_stale = False
        self._build_ui()

    def _build_ui(self) -> None:
        self.setObjectName("channelCard")
        self.setStyleSheet("""
            #channelCard {
                background-color: #111111;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px;
                padding: 12px;
            }
            #channelCard:hover {
                border-color: #ffb829;
            }
            #cardChannelId {
                color: #ffb829;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-weight: 700;
                font-size: 11.5px;
                letter-spacing: 1px;
                text-transform: uppercase;
            }
            #cardChannelLabel {
                color: #898989;
                font-size: 11px;
                font-weight: 500;
            }
            #cardValue {
                color: #ffffff;
                font-size: 26px;
                font-weight: 800;
                font-family: 'Geist Mono', 'Consolas', monospace;
                letter-spacing: 0.5px;
            }
            #cardUnit {
                color: #898989;
                font-size: 13px;
                font-weight: 600;
                padding-left: 4px;
            }
            #cardRawValue {
                color: #5e5e5e;
                font-size: 10.5px;
                font-family: 'Geist Mono', 'Consolas', monospace;
            }
            #qualityBadge {
                border-radius: 1px;
                padding: 2px 7px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-weight: 700;
                font-size: 9.5px;
                letter-spacing: 0.5px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        # Header row: Channel ID + Quality Badge
        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)

        id_layout = QVBoxLayout()
        id_layout.setSpacing(1)
        self.lbl_id = QLabel(self.channel_id)
        self.lbl_id.setObjectName("cardChannelId")
        self.lbl_name = QLabel(self.label_text)
        self.lbl_name.setObjectName("cardChannelLabel")
        id_layout.addWidget(self.lbl_id)
        id_layout.addWidget(self.lbl_name)
        header_row.addLayout(id_layout)

        header_row.addStretch(1)

        self.lbl_quality = QLabel("IDLE")
        self.lbl_quality.setObjectName("qualityBadge")
        self._set_badge_style("IDLE", "#1a1a1a", "#888888")
        header_row.addWidget(self.lbl_quality)
        layout.addLayout(header_row)

        layout.addSpacing(4)

        # Value readout row
        val_row = QHBoxLayout()
        val_row.setContentsMargins(0, 0, 0, 0)
        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("cardValue")
        self.lbl_unit = QLabel(self.engineering_unit)
        self.lbl_unit.setObjectName("cardUnit")
        val_row.addWidget(self.lbl_value)
        val_row.addWidget(self.lbl_unit)
        val_row.addStretch(1)
        layout.addLayout(val_row)

        # Peak & Min Range row
        peak_row = QHBoxLayout()
        peak_row.setContentsMargins(0, 0, 0, 0)
        self.lbl_peak_range = QLabel("Peak: — | Min: —")
        self.lbl_peak_range.setStyleSheet("color: #64748b; font-size: 10px; font-family: 'Consolas', monospace;")
        peak_row.addWidget(self.lbl_peak_range)
        peak_row.addStretch(1)
        layout.addLayout(peak_row)

        # Footer row: Raw voltage + rate
        footer_row = QHBoxLayout()
        footer_row.setContentsMargins(0, 0, 0, 0)
        self.lbl_raw = QLabel(f"Raw: — {self.raw_unit}")
        self.lbl_raw.setObjectName("cardRawValue")
        footer_row.addWidget(self.lbl_raw)

        footer_row.addStretch(1)

        self.lbl_rate = QLabel("Rate: 0.0 Hz")
        self.lbl_rate.setStyleSheet("color: #64748b; font-size: 11px;")
        footer_row.addWidget(self.lbl_rate)
        layout.addLayout(footer_row)

    def set_channel_identity(
        self,
        channel_id: str,
        label: str,
        engineering_unit: str,
        raw_unit: str = "V",
    ) -> None:
        """Dynamically rebrands card identity for custom/auto-routed channels."""
        self.channel_id = channel_id
        self.label_text = label
        self.engineering_unit = engineering_unit
        self.raw_unit = raw_unit
        self.lbl_id.setText(channel_id)
        self.lbl_name.setText(label)
        self.lbl_unit.setText(engineering_unit)
        self.lbl_raw.setText(f"Raw: — {raw_unit}")
        self.reset_display()

    def update_telemetry(
        self,
        engineering_value: float,
        raw_value: float,
        quality_status: int,
        rate_hz: float = 0.0,
    ) -> None:
        """Updates the card with new incoming sample values."""
        if self._is_stale:
            self._is_stale = False
            self.lbl_value.setStyleSheet(
                "color: #f8fafc; font-size: 26px; font-weight: 800; font-family: 'Consolas', 'Courier New', monospace;"
            )

        self.lbl_value.setText(f"{engineering_value:,.2f}")
        self.lbl_raw.setText(f"Raw: {raw_value:.4f} {self.raw_unit}")
        if rate_hz > 0:
            self.lbl_rate.setText(f"Rate: {rate_hz:.1f} Hz")

        if math.isfinite(engineering_value):
            if engineering_value > self._max_val:
                self._max_val = engineering_value
            if engineering_value < self._min_val:
                self._min_val = engineering_value
            self.lbl_peak_range.setText(f"Peak: {self._max_val:,.1f} | Min: {self._min_val:,.1f} {self.engineering_unit}")

        # Update quality badge
        quality = QualityStatus(quality_status)
        if quality.is_good():
            self._set_badge_style("NOMINAL", "#064e3b", "#34d399")
        elif quality & QualityStatus.STALE_DROPOUT:
            self._set_badge_style("STALE", "#450a0a", "#f87171")
        elif quality & QualityStatus.OUT_OF_RANGE:
            self._set_badge_style("OUT OF RANGE", "#78350f", "#fbbf24")
        elif quality & QualityStatus.SPIKE_DETECTED:
            self._set_badge_style("SPIKE", "#581c87", "#c084fc")
        elif quality & QualityStatus.FLATLINE:
            self._set_badge_style("FLATLINE", "#713f12", "#fde047")
        elif quality & QualityStatus.NON_FINITE:
            self._set_badge_style("NON-FINITE", "#450a0a", "#ef4444")
        else:
            first_flag = quality.describe()[0]
            self._set_badge_style(first_flag, "#78350f", "#fbbf24")

    def mark_stale(self) -> None:
        """Flags channel as offline/stale when telemetry drops out (REQ-VAL-004)."""
        self._is_stale = True
        self._set_badge_style("OFFLINE / STALE", "#450a0a", "#f87171")
        self.lbl_rate.setText("Rate: 0.0 Hz (STALE)")
        # Visually mute the last-known value so it is never misrepresented as active telemetry
        self.lbl_value.setStyleSheet(
            "color: #64748b; font-size: 26px; font-weight: 800; font-family: 'Consolas', 'Courier New', monospace;"
        )

    def reset_display(self) -> None:
        """Resets display back to honest empty idle state."""
        self._is_stale = False
        self._min_val = float('inf')
        self._max_val = float('-inf')
        self.lbl_peak_range.setText("Peak: — | Min: —")
        self.lbl_value.setStyleSheet(
            "color: #f8fafc; font-size: 26px; font-weight: 800; font-family: 'Consolas', 'Courier New', monospace;"
        )
        self.lbl_value.setText("—")
        self.lbl_raw.setText(f"Raw: — {self.raw_unit}")
        self.lbl_rate.setText("Rate: 0.0 Hz")
        self._set_badge_style("IDLE", "#1a1a1a", "#888888")

    def _set_badge_style(self, text: str, bg_color: str, text_color: str) -> None:
        self.lbl_quality.setText(text)
        self.lbl_quality.setStyleSheet(
            f"background-color: {bg_color}; color: {text_color}; border: 1px solid {text_color}80; border-radius: 1px; padding: 2px 7px; font-family: 'Geist Mono', 'Consolas', monospace; font-weight: 700; font-size: 9.5px;"
        )
