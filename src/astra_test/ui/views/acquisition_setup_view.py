"""Acquisition Setup View."""

from PySide6.QtWidgets import QWidget
from .base_placeholder import BasePlaceholderView


class AcquisitionSetupView(BasePlaceholderView):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            view_title="Acquisition Setup",
            description="Configuration interface for data sources (Deterministic Simulator, CSV Replay), channel mapping, sampling rates, physical units, and source adapter parameters.",
            target_stage="Stage 2 (Simulator) & Stage 3 (Acquisition)",
            requirements=["REQ-SIM-001", "REQ-SIM-002", "REQ-VAL-001"],
            parent=parent,
        )
