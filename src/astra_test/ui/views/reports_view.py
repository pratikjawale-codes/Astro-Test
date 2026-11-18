"""Reports & Run Comparison View."""

from PySide6.QtWidgets import QWidget
from .base_placeholder import BasePlaceholderView


class ReportsView(BasePlaceholderView):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            view_title="Reports & Run Comparison",
            description="Generate publication-ready PDF engineering test reports with ReportLab and export complete raw/derived telemetry datasets to CSV with full metadata provenance.",
            target_stage="Stage 8 (Engineering Reporting)",
            requirements=["REQ-REP-001", "REQ-REP-002"],
            parent=parent,
        )
