"""Telemetry channel status card widget."""

import math
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from astro_test.contracts.quality_status import QualityStatus
from astro_test.services.unit_service import unit_service


class ChannelCard(QFrame):
    """
    Card widget displaying real-time telemetry value, raw volts, quality badge,
    effective sampling rate, and interactive unit conversion for a single channel.
    """

    unit_changed = Signal(str, str)  # (channel_id, new_unit)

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
        self.base_unit = engineering_unit
        self.current_display_unit = engineering_unit
        self.raw_unit = raw_unit

        self._min_val = float('inf')
        self._max_val = float('-inf')
        self._last_raw_engineering_val: float | None = None
        self._last_raw_val: float | None = None
        self._last_rate_hz: float = 0.0
        self._last_quality_status: int = 0
        self._is_stale = False
        self._build_ui()

    def _build_ui(self) -> None:
        self.setObjectName("channelCard")
        self.setMinimumHeight(135)
        self.setMinimumWidth(220)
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
                font-family: 'Consolas', 'Segoe UI', monospace;
                font-weight: 700;
                font-size: 11.5px;
            }
            #cardChannelLabel {
                color: #898989;
                font-family: 'Segoe UI', sans-serif;
                font-size: 11px;
                font-weight: 500;
            }
            #cardValue {
                color: #ffffff;
                font-size: 26px;
                font-weight: 800;
                font-family: 'Consolas', 'Segoe UI', monospace;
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
                font-family: 'Consolas', 'Segoe UI', monospace;
            }
            #qualityBadge {
                border-radius: 1px;
                padding: 2px 7px;
                font-family: 'Consolas', 'Segoe UI', monospace;
                font-weight: 700;
                font-size: 9.5px;
            }
            QComboBox#cardUnitCombo {
                background-color: rgba(255, 184, 41, 0.08);
                color: #ffb829;
                border: 1px solid rgba(255, 184, 41, 0.40);
                border-radius: 1px;
                padding: 1px 6px;
                font-family: 'Consolas', 'Segoe UI', monospace;
                font-size: 11px;
                font-weight: 700;
            }
            QComboBox#cardUnitCombo:hover {
                background-color: rgba(255, 184, 41, 0.20);
                border-color: #ffb829;
            }
            QComboBox#cardUnitCombo::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 14px;
                border-left: none;
            }
            QComboBox#cardUnitCombo QAbstractItemView {
                background-color: #161616;
                color: #ffffff;
                selection-background-color: #ffb829;
                selection-color: #000000;
                border: 1px solid #333333;
                padding: 2px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        # Header row: Channel ID + Quality Badge
        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)

        id_layout = QVBoxLayout()
        id_layout.setSpacing(3)
        self.lbl_id = QLabel(self.channel_id)
        self.lbl_id.setObjectName("cardChannelId")
        self.lbl_name = QLabel(self.label_text)
        self.lbl_name.setObjectName("cardChannelLabel")
        if self.label_text and self.label_text.replace(" ", "_").upper() == self.channel_id.upper():
            self.lbl_name.setVisible(False)
        id_layout.addWidget(self.lbl_id)
        id_layout.addWidget(self.lbl_name)
        header_row.addLayout(id_layout)

        header_row.addStretch(1)

        self._last_badge_state: tuple[str, str, str] | None = None
        self.lbl_quality = QLabel("IDLE")
        self.lbl_quality.setObjectName("qualityBadge")
        self._set_badge_style("IDLE", "#1a1a1a", "#888888")
        header_row.addWidget(self.lbl_quality)
        layout.addLayout(header_row)

        layout.addSpacing(4)

        # Value readout row
        val_row = QHBoxLayout()
        val_row.setContentsMargins(0, 0, 0, 0)
        val_row.setSpacing(6)
        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("cardValue")
        val_row.addWidget(self.lbl_value)

        # Synchronized label for backward compatibility
        self.lbl_unit = QLabel(self.engineering_unit)
        self.lbl_unit.setObjectName("cardUnit")
        self.lbl_unit.setVisible(False)
        val_row.addWidget(self.lbl_unit)

        # Interactive Unit Conversion Dropdown
        self.combo_unit = QComboBox()
        self.combo_unit.setObjectName("cardUnitCombo")
        self.combo_unit.setFixedHeight(22)
        self.combo_unit.setMinimumWidth(55)
        self.combo_unit.setMaximumWidth(90)
        self.combo_unit.setToolTip("Click to convert readings to another engineering unit")
        self._populate_unit_combo(self.engineering_unit)
        self.combo_unit.currentIndexChanged.connect(self._on_unit_combo_changed)
        val_row.addWidget(self.combo_unit)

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

    def _populate_unit_combo(self, base_unit: str) -> None:
        """Populates unit combo box with compatible engineering units."""
        self.combo_unit.blockSignals(True)
        self.combo_unit.clear()
        units = unit_service.get_compatible_units(base_unit)
        self.combo_unit.addItems(units)
        idx = self.combo_unit.findText(self.current_display_unit)
        if idx >= 0:
            self.combo_unit.setCurrentIndex(idx)
        else:
            self.combo_unit.setCurrentIndex(0)
            self.current_display_unit = self.combo_unit.currentText()
        self.lbl_unit.setText(self.current_display_unit)
        self.combo_unit.blockSignals(False)

    def _on_unit_combo_changed(self, index: int) -> None:
        """Handler for operator unit dropdown change."""
        if index < 0:
            return
        new_unit = self.combo_unit.currentText()
        self.set_display_unit(new_unit)
        self.unit_changed.emit(self.channel_id, new_unit)

    def set_display_unit(self, unit_str: str) -> None:
        """Dynamically switches displayed engineering unit and recomputes all readouts."""
        if self.current_display_unit == unit_str and self.combo_unit.currentText() == unit_str:
            return

        self.current_display_unit = unit_str
        self.lbl_unit.setText(unit_str)

        self.combo_unit.blockSignals(True)
        idx = self.combo_unit.findText(unit_str)
        if idx >= 0:
            self.combo_unit.setCurrentIndex(idx)
        else:
            self.combo_unit.addItem(unit_str)
            self.combo_unit.setCurrentText(unit_str)
        self.combo_unit.blockSignals(False)

        # Re-render current telemetry in new unit
        if self._last_raw_engineering_val is not None:
            self.update_telemetry(
                engineering_value=self._last_raw_engineering_val,
                raw_value=self._last_raw_val or 0.0,
                quality_status=self._last_quality_status,
                rate_hz=self._last_rate_hz,
            )

    def set_channel_identity(
        self,
        channel_id: str,
        label: str,
        engineering_unit: str,
        raw_unit: str = "V",
    ) -> None:
        """Dynamically rebrands card identity for custom/auto-routed channels."""
        if (
            self.channel_id == channel_id
            and self.label_text == label
            and self.engineering_unit == engineering_unit
            and self.raw_unit == raw_unit
        ):
            return  # Idempotent: retain live telemetry and peak tracking

        self.channel_id = channel_id
        self.label_text = label
        self.engineering_unit = engineering_unit
        self.base_unit = engineering_unit
        self.current_display_unit = engineering_unit
        self.raw_unit = raw_unit
        self.lbl_id.setText(channel_id)
        self.lbl_name.setText(label or "")
        if label and channel_id and channel_id.upper() != label.upper() and channel_id.upper() != label.replace(" ", "_").upper():
            self.lbl_name.setVisible(True)
        else:
            self.lbl_name.setVisible(False)
        self.lbl_unit.setText(engineering_unit)
        self._populate_unit_combo(engineering_unit)
        self.lbl_raw.setText(f"Raw: — {raw_unit}")
        self.reset_display()

    def update_telemetry(
        self,
        engineering_value: float,
        raw_value: float,
        quality_status: int,
        rate_hz: float = 0.0,
        is_replay: bool = False,
    ) -> None:
        """Updates the card with new incoming sample values, converted to active display unit."""
        self._last_raw_engineering_val = engineering_value
        self._last_raw_val = raw_value
        self._last_quality_status = quality_status
        self._last_rate_hz = rate_hz

        if self._is_stale:
            self._is_stale = False
            self.lbl_value.setStyleSheet(
                "color: #f8fafc; font-size: 26px; font-weight: 800; font-family: 'Consolas', 'Courier New', monospace;"
            )

        # Dynamic unit conversion for display readout
        if self.current_display_unit != self.base_unit and math.isfinite(engineering_value):
            disp_val = unit_service.convert_display_fast(engineering_value, self.base_unit, self.current_display_unit)
        else:
            disp_val = engineering_value

        self.lbl_value.setText(f"{disp_val:,.2f}")
        self.lbl_raw.setText(f"Raw: {raw_value:.4f} {self.raw_unit}")
        if rate_hz > 0:
            rate_suffix = " (File)" if is_replay else ""
            self.lbl_rate.setText(f"Rate: {rate_hz:.1f} Hz{rate_suffix}")

        if math.isfinite(engineering_value):
            if engineering_value > self._max_val:
                self._max_val = engineering_value
            if engineering_value < self._min_val:
                self._min_val = engineering_value

            if self.current_display_unit != self.base_unit:
                disp_min = unit_service.convert_display_fast(self._min_val, self.base_unit, self.current_display_unit)
                disp_max = unit_service.convert_display_fast(self._max_val, self.base_unit, self.current_display_unit)
            else:
                disp_min = self._min_val
                disp_max = self._max_val

            self.lbl_peak_range.setText(f"Peak: {disp_max:,.1f} | Min: {disp_min:,.1f} {self.current_display_unit}")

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
        self._last_raw_engineering_val = None
        self._last_raw_val = None
        self.lbl_peak_range.setText("Peak: — | Min: —")
        self.lbl_value.setStyleSheet(
            "color: #f8fafc; font-size: 26px; font-weight: 800; font-family: 'Consolas', 'Courier New', monospace;"
        )
        self.lbl_value.setText("—")
        self.lbl_raw.setText(f"Raw: — {self.raw_unit}")
        self.lbl_rate.setText("Rate: 0.0 Hz")
        self._set_badge_style("IDLE", "#1a1a1a", "#888888")

    def _set_badge_style(self, text: str, bg_color: str, text_color: str) -> None:
        state = (text, bg_color, text_color)
        if getattr(self, "_last_badge_state", None) == state:
            return
        self._last_badge_state = state
        self.lbl_quality.setText(text)
        self.lbl_quality.setStyleSheet(
            f"background-color: {bg_color}; color: {text_color}; border: 1px solid {text_color}80; border-radius: 1px; padding: 2px 7px; font-family: 'Consolas', 'Segoe UI', monospace; font-weight: 700; font-size: 9.5px;"
        )
