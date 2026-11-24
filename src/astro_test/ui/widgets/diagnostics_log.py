"""Widget 12: Durable Audit & Operational Diagnostics Log Widget (Stage 8).

Features:
- Live display of SQLite audit logs (`AuditEvent`).
- Search filter and severity tags (INFO, WARNING, CRITICAL).
- Action indicators: RUN_STARTED, ACQUISITION_CONFIGURED, RECOVERY_RESTORED, TRIGGER_FIRED, etc.
"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget


class DiagnosticsLogWidget(BaseWorkspaceWidget):
    """Durable operational audit and system event log viewer widget."""

    def setup_ui(self, layout: QVBoxLayout) -> None:
        # Search toolbar
        search_bar = QHBoxLayout()
        search_bar.setContentsMargins(0, 0, 0, 4)
        search_bar.setSpacing(6)

        search_bar.addWidget(QLabel("Filter:"))
        self.txt_filter = QLineEdit()
        self.txt_filter.setPlaceholderText("Filter by action or actor...")
        self.txt_filter.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.25); border-radius: 1px; padding: 2px 6px; font-size: 10px;")
        self.txt_filter.textChanged.connect(self._refresh_logs)
        search_bar.addWidget(self.txt_filter)
        layout.addLayout(search_bar)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Timestamp (UTC)", "Action", "Actor", "Object ID"])
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #060709;
                color: #ededed;
                gridline-color: rgba(242, 242, 242, 0.10);
                border: 1px solid rgba(242, 242, 242, 0.18);
                font-size: 10px;
                font-family: 'Geist Mono', 'Consolas', monospace;
            }
            QHeaderView::section {
                background-color: #141414;
                color: #898989;
                padding: 4px;
                border: 1px solid rgba(242, 242, 242, 0.12);
                font-family: 'Switzer', sans-serif;
                font-weight: 700;
                font-size: 9.5px;
                text-transform: uppercase;
            }
        """)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

        # 1 Hz refresh timer
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_logs)
        self._timer.start(1000)
        self._refresh_logs()

    def _refresh_logs(self) -> None:
        if not self.coordinator or not hasattr(self.coordinator, "repository"):
            return

        try:
            logs = self.coordinator.repository.get_audit_logs(limit=50)
        except Exception:
            return

        search = self.txt_filter.text().lower().strip()

        filtered = [
            l for l in logs
            if not search or search in l.action.lower() or search in l.actor.lower() or search in (l.object_id or "").lower()
        ]

        self.table.setRowCount(len(filtered))
        for row_idx, entry in enumerate(filtered):
            ts = entry.timestamp.strftime("%Y-%m-%d %H:%M:%S")
            self.table.setItem(row_idx, 0, QTableWidgetItem(ts))

            action_item = QTableWidgetItem(entry.action)
            if "FAIL" in entry.action or "CRIT" in entry.action or "DROP" in entry.action:
                action_item.setForeground(Qt.red)
            elif "WARN" in entry.action or "TRIGGER" in entry.action:
                action_item.setForeground(Qt.yellow)
            else:
                action_item.setForeground(Qt.cyan)
            self.table.setItem(row_idx, 1, action_item)

            self.table.setItem(row_idx, 2, QTableWidgetItem(entry.actor))
            self.table.setItem(row_idx, 3, QTableWidgetItem(entry.object_id or "---"))

    def on_refresh(self) -> None:
        self._refresh_logs()

    def closeEvent(self, event) -> None:
        if hasattr(self, "_timer") and self._timer.isActive():
            self._timer.stop()
        super().closeEvent(event)
