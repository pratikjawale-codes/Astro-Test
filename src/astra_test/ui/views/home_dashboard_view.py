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
        self.view_live_monitoring.set_coordinator(coordinator)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.tabs = QTabWidget(self)
        self.tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid rgba(242, 242, 242, 0.18);
                background-color: #020203;
            }
            QTabBar::tab {
                background-color: #0d0d0d;
                color: #898989;
                padding: 9px 18px;
                font-weight: 600;
                font-size: 11px;
                text-transform: uppercase;
                letter-spacing: 0.6px;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-bottom: none;
                border-radius: 1px;
                margin-right: 2px;
            }
            QTabBar::tab:hover {
                background-color: #171717;
                color: #ffffff;
                border-color: rgba(242, 242, 242, 0.35);
            }
            QTabBar::tab:selected {
                background-color: #141414;
                color: #ffb829;
                border: 1px solid rgba(242, 242, 242, 0.25);
                border-bottom: 2px solid #ffb829;
                font-weight: 700;
            }
        """)

        self.tabs.addTab(self.view_operations, "01. OPERATIONS & TELEMETRY READOUTS +")
        self.tabs.addTab(self.view_live_monitoring, "02. REAL-TIME STREAMING TRENDS (pyqtgraph) +")
        self.tabs.addTab(self.view_workspace, "03. MODULAR WORKSPACES (12-Widget System) +")

        layout.addWidget(self.tabs)
