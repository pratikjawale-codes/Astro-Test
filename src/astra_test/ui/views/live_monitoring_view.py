"""Live Monitoring View."""

from PySide6.QtWidgets import QWidget
from .base_placeholder import BasePlaceholderView


class LiveMonitoringView(BasePlaceholderView):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            view_title="Live Telemetry Monitoring",
            description="High-speed real-time time-series trend plotting with pyqtgraph. Supports 4 streaming channels, cursor inspection, rolling windows, and raw vs. engineering unit toggles.",
            target_stage="Stage 5 (Live Desktop Monitoring)",
            requirements=["REQ-UI-002", "REQ-VAL-003", "REQ-VAL-004"],
            parent=parent,
        )
