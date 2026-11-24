"""Widget 7: Event & Alarm Timeline Stream Widget (Stage 8).

Features:
- Live chronological stream of advisory alarms and system events.
- Severity color badges: INFO (Blue), WARNING (Yellow), CRITICAL (Red).
- Displays message, source channel, rule ID, and acknowledgment status.
"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from astra_test.contracts.workspace import WidgetCatalogType, WidgetConfig
from astra_test.ui.widgets.base_widget import BaseWorkspaceWidget


class EventTimelineWidget(BaseWorkspaceWidget):
    """Live advisory event and alarm timeline stream widget."""

    def __init__(
        self,
        config: WidgetConfig | None = None,
        coordinator=None,
        parent: QWidget | None = None,
    ) -> None:
        if config is None:
            config = WidgetConfig(
                widget_type=WidgetCatalogType.EVENT_TIMELINE,
                title="Alarm Annunciator & Redlines",
            )
        super().__init__(config=config, coordinator=coordinator, parent=parent)

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Timestamp", "Severity", "Channel", "Rule / Code", "Description"])
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #060709;
                color: #ededed;
                gridline-color: rgba(242, 242, 242, 0.10);
                border: 1px solid rgba(242, 242, 242, 0.18);
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 10px;
            }
            QHeaderView::section {
                background-color: #141414;
                color: #898989;
                padding: 4px;
                border: 1px solid rgba(242, 242, 242, 0.12);
                font-family: 'Switzer', sans-serif;
                font-weight: 700;
                font-size: 10px;
                text-transform: uppercase;
            }
        """)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

        # Refresh timer (1 Hz)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_events)
        self._timer.start(1000)
        self._refresh_events()

    def _refresh_events(self) -> None:
        if not self.coordinator or not hasattr(self.coordinator, "alarm_engine"):
            return

        try:
            engine = self.coordinator.alarm_engine
            if hasattr(engine, "get_active_alarms"):
                events = engine.get_active_alarms()
            elif hasattr(engine, "active_events"):
                events = engine.active_events
            else:
                events = []
            if not events and hasattr(self.coordinator, "repository"):
                events = self.coordinator.repository.get_all_events(limit=25)
        except Exception:
            return

        self.table.setRowCount(len(events))
        for row_idx, ev in enumerate(events):
            if hasattr(ev, "detected_timestamp") and ev.detected_timestamp:
                ts = ev.detected_timestamp.strftime("%H:%M:%S")
            elif hasattr(ev, "timestamp") and ev.timestamp:
                ts = ev.timestamp.strftime("%H:%M:%S")
            else:
                ts = "---"
            sev = ev.severity.value if hasattr(ev.severity, "value") else str(ev.severity)
            ch = ev.channel_id or "SYSTEM"
            rule = ev.rule_id or "ALARM"
            msg = getattr(ev, "message", getattr(ev, "event_type", ""))

            self.table.setItem(row_idx, 0, QTableWidgetItem(ts))

            # Severity badge
            sev_item = QTableWidgetItem(sev)
            if sev == "CRITICAL":
                sev_item.setForeground(Qt.red)
            elif sev == "WARNING":
                sev_item.setForeground(Qt.yellow)
            else:
                sev_item.setForeground(Qt.cyan)
            sev_item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row_idx, 1, sev_item)

            self.table.setItem(row_idx, 2, QTableWidgetItem(ch))
            self.table.setItem(row_idx, 3, QTableWidgetItem(rule))
            self.table.setItem(row_idx, 4, QTableWidgetItem(msg))

    def on_refresh(self) -> None:
        self._refresh_events()

    def closeEvent(self, event) -> None:
        if hasattr(self, "_timer") and self._timer.isActive():
            self._timer.stop()
        super().closeEvent(event)
