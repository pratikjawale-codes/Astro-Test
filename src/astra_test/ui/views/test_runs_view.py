"""Test Runs View."""

from PySide6.QtWidgets import QWidget
from .base_placeholder import BasePlaceholderView


class TestRunsView(BasePlaceholderView):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            view_title="Test Runs Management",
            description="Control station to configure, start, pause, resume, annotate, and close test runs with formal state-machine validation and configuration snapshotting.",
            target_stage="Stage 4 (SQLite Persistence) & Stage 5 (Live UI)",
            requirements=["REQ-RUN-001", "REQ-RUN-002", "REQ-RUN-003", "REQ-RUN-004"],
            parent=parent,
        )
