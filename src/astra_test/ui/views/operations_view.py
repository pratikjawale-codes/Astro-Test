"""Operations Overview View."""

from PySide6.QtWidgets import QWidget
from .base_placeholder import BasePlaceholderView


class OperationsOverviewView(BasePlaceholderView):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            view_title="Operations Overview",
            description="High-level dashboard displaying active run state, channel telemetry summary cards, aggregate data quality indicators, and active advisory event counts.",
            target_stage="Stage 5 (Live Desktop Monitoring)",
            requirements=["REQ-UI-001", "REQ-UI-003", "REQ-VAL-004"],
            parent=parent,
        )
