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
)

from astra_test.ui.widgets.base_widget import BaseWorkspaceWidget


class EventTimelineWidget(BaseWorkspaceWidget):
    """Live advisory event and alarm timeline stream widget."""

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Timestamp", "Severity", "Channel", "Rule / Code", "Description"])
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #0b0f19;
                color: #f8fafc;
                gridline-color: #1e293b;
                border: 1px solid #1e293b;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                padding: 4px;
                border: none;
                font-weight: 700;
                font-size: 10px;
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

        engine = self.coordinator.alarm_engine
        if hasattr(engine, "get_active_alarms"):
            events = engine.get_active_alarms()
        elif hasattr(engine, "active_events"):
            events = engine.active_events
        else:
            events = []
        if not events and hasattr(self.coordinator, "repository"):
            events = self.coordinator.repository.get_all_events(limit=25)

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
