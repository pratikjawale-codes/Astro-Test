"""Home / Dashboard View (UI-01).

Houses real-time operations, channel cards, quality badges, and streaming live plots.
"""

from PySide6.QtWidgets import (
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from astra_test.ui.views.live_monitoring_view import LiveMonitoringView
from astra_test.ui.views.operations_view import OperationsOverviewView
from astra_test.ui.workspace.workspace_view import WorkspaceView


class HomeDashboardView(QWidget):
    """
    UI-01 Home / Dashboard.
    Integrates mission run controls, real-time channel status cards,
    high-speed streaming pyqtgraph trend plots, and modular 12-widget workspaces.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.coordinator = None
        self.view_operations = OperationsOverviewView(self)
        self.view_live_monitoring = LiveMonitoringView(self)
        self.view_workspace = WorkspaceView(parent=self)
        self._build_ui()

    def set_coordinator(self, coordinator) -> None:
        """Propagates telemetry coordinator reference to child workspace views."""
        self.coordinator = coordinator
        self.view_workspace.set_coordinator(coordinator)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.tabs = QTabWidget(self)
        self.tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid #1f2937;
                background-color: #0b0f19;
            }
            QTabBar::tab {
                background-color: #111827;
                color: #94a3b8;
                padding: 10px 20px;
                font-weight: 700;
                font-size: 12px;
                border: 1px solid #1f2937;
                border-bottom: none;
                margin-right: 2px;
            }
            QTabBar::tab:selected {
                background-color: #1e293b;
                color: #38bdf8;
                border-bottom: 2px solid #38bdf8;
            }
        """)

        self.tabs.addTab(self.view_operations, "01. OPERATIONS & TELEMETRY READOUTS")
        self.tabs.addTab(self.view_live_monitoring, "02. REAL-TIME STREAMING TRENDS (pyqtgraph)")
        self.tabs.addTab(self.view_workspace, "03. MODULAR WORKSPACES (12-Widget System)")

        layout.addWidget(self.tabs)
