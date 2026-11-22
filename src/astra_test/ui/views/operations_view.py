"""Operations Overview dashboard view."""

from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from astra_test.contracts.run import RunState
from astra_test.ui.components.channel_card import ChannelCard
from astra_test.ui.components.run_control_widget import RunControlWidget


class OperationsOverviewView(QWidget):
    """
    Primary test-stand operations dashboard providing run controls,
    real-time 4-channel telemetry readouts, quality badges, and system health status.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.channel_cards: dict[str, ChannelCard] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(14)

        # 1. Top Run Control & Mission Clock Card
        self.run_control = RunControlWidget(self)
        layout.addWidget(self.run_control)

        # 2. Section Header: Telemetry Channels
        chan_header = QLabel("REAL-TIME TELEMETRY CHANNELS (SYNTHETIC)")
        chan_header.setStyleSheet("color: #94a3b8; font-weight: 700; font-size: 11px; letter-spacing: 0.8px;")
        layout.addWidget(chan_header)

        # 3. 2x2 Grid of Channel Cards
        card_grid = QGridLayout()
        card_grid.setSpacing(12)

        channels_info = [
            ("CH-001", "Chamber Pressure", "kPa", "V", 0, 0),
            ("CH-002", "Feedline Temperature", "°C", "V", 0, 1),
            ("CH-003", "Turbopump Vibration", "m/s²", "V", 1, 0),
            ("CH-004", "Propellant Flow Rate", "L/min", "V", 1, 1),
        ]

        for cid, label, eng_unit, raw_unit, r, c in channels_info:
            card = ChannelCard(
                channel_id=cid,
                label=label,
                engineering_unit=eng_unit,
                raw_unit=raw_unit,
                parent=self,
            )
            self.channel_cards[cid] = card
            card_grid.addWidget(card, r, c)

        layout.addLayout(card_grid, 1)

        # 4. System Status & Health Footer Bar
        health_card = QFrame()
        health_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 6px; padding: 6px 12px;")
        health_layout = QHBoxLayout(health_card)
        health_layout.setContentsMargins(8, 4, 8, 4)

        self.lbl_source_health = QLabel("SOURCE: CONNECTED (50 Hz)")
        self.lbl_source_health.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 600;")
        health_layout.addWidget(self.lbl_source_health)

        health_layout.addStretch(1)

        self.lbl_storage_health = QLabel("STORAGE: SQLITE WAL (ACTIVE)")
        self.lbl_storage_health.setStyleSheet("color: #38bdf8; font-size: 11px; font-weight: 600;")
        health_layout.addWidget(self.lbl_storage_health)

        health_layout.addStretch(1)

        self.lbl_tsn_health = QLabel("CLOCK SYNC: IEEE 802.1AS (LOCKED)")
        self.lbl_tsn_health.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 600;")
        health_layout.addWidget(self.lbl_tsn_health)

        health_layout.addStretch(1)

        self.lbl_alarms_health = QLabel("ADVISORY EVENTS: 0 ACTIVE")
        self.lbl_alarms_health.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
        health_layout.addWidget(self.lbl_alarms_health)

        layout.addWidget(health_card)

    def update_channel_data(self, summary_data: dict) -> None:
        """Slot updating all channel cards with latest telemetry data dictionary."""
        for cid, data in summary_data.items():
            if cid in self.channel_cards:
                self.channel_cards[cid].update_telemetry(
                    engineering_value=data["engineering_value"],
                    raw_value=data["raw_value"],
                    quality_status=data["quality_status"],
                    rate_hz=data.get("rate_hz", 0.0),
                )

    def mark_channels_stale(self, stale_channel_ids: list[str]) -> None:
        """Marks specified channels with visual stale/offline indicator."""
        for cid in stale_channel_ids:
            if cid in self.channel_cards:
                self.channel_cards[cid].mark_stale()

    def update_run_state(self, state_str: str) -> None:
        """Updates run state badge."""
        self.run_control.update_state(RunState(state_str))

    def update_counters(self, total_samples: int, total_defects: int) -> None:
        """Updates run control counters."""
        self.run_control.update_counters(total_samples, total_defects)
