"""Run Analysis View."""

from PySide6.QtWidgets import QWidget
from .base_placeholder import BasePlaceholderView


class RunAnalysisView(BasePlaceholderView):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            view_title="Run Signal Analysis & Diagnostics",
            description="Post-run mathematical analysis: rolling mean, standard deviation, RMS, peak-to-peak swings, linear regression slope, and Welch Power Spectral Density (PSD) spectrum plots.",
            target_stage="Stage 7 (Signal Processing & Analytics)",
            requirements=["REQ-SIG-001", "REQ-SIG-002", "REQ-SIG-003"],
            parent=parent,
        )
