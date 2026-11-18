"""Sensor & Calibration Registry View."""

from PySide6.QtWidgets import QWidget
from .base_placeholder import BasePlaceholderView


class SensorRegistryView(BasePlaceholderView):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            view_title="Sensor & Calibration Registry",
            description="Registry of physical and synthetic sensors, calibration certificate versions, polynomial coefficients, uncertainty records, and calibration expiration tracking.",
            target_stage="Stage 4 (SQLite Persistence)",
            requirements=["REQ-VAL-002", "REQ-DB-001"],
            parent=parent,
        )
