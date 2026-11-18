"""Alarm & Event Centre View."""

from PySide6.QtWidgets import QWidget
from .base_placeholder import BasePlaceholderView


class AlarmCentreView(BasePlaceholderView):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            view_title="Alarm & Event Centre",
            description="Advisory event lifecycle manager (Active -> Acknowledged -> Cleared -> Reviewed). Displays threshold alarms, rate-of-change notices, flatline warnings, and audit comments.",
            target_stage="Stage 6 (Advisory Events & Alarms)",
            requirements=["REQ-ALM-001", "REQ-ALM-002", "REQ-ALM-003"],
            parent=parent,
        )
