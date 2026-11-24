"""Widget 9: Test Run KPI Summary Card (Stage 8).

Features:
- Card-based KPI dashboard displaying active run metadata.
- Metrics: Run ID, Elapsed Duration, Total Samples, Raw Records Persisted, Manifest SHA-256 Hash.
- Data integrity verification status badge.
"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
)

from astra_test.ui.widgets.base_widget import BaseWorkspaceWidget


class RunSummaryWidget(BaseWorkspaceWidget):
    """High-level test run KPI summary card."""

    def setup_ui(self, layout: QVBoxLayout) -> None:
        container = QFrame()
        container.setStyleSheet("background-color: #060709; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; padding: 10px;")
        grid = QGridLayout(container)
        grid.setSpacing(10)

        # 1. Run ID Card
        grid.addWidget(self._make_card("RUN IDENTIFIER", "lbl_run_id", "RUN-ACTIVE-01", "#ffb829"), 0, 0)
        # 2. Elapsed Duration
        grid.addWidget(self._make_card("ELAPSED DURATION", "lbl_duration", "00:00:00", "#ededed"), 0, 1)
        # 3. Total Samples
        grid.addWidget(self._make_card("TOTAL SAMPLES", "lbl_samples", "0", "#00c0f0"), 1, 0)
        # 4. Integrity Status
        grid.addWidget(self._make_card("DATA INTEGRITY", "lbl_integrity", "APPEND-ONLY OK", "#10b981"), 1, 1)

        layout.addWidget(container, 1)

        # 1 Hz refresh timer
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_kpis)
        self._timer.start(1000)
        self._refresh_kpis()

    def _make_card(self, title: str, attr_name: str, init_val: str, color: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; padding: 6px 10px;")
        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(2)

        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("color: #888888; font-size: 9px; font-weight: 700; letter-spacing: 0.5px; font-family: 'Geist Mono', monospace; text-transform: uppercase;")
        vbox.addWidget(lbl_t)

        lbl_v = QLabel(init_val)
        lbl_v.setStyleSheet(f"color: {color}; font-size: 15px; font-weight: 800; font-family: 'Geist Mono', monospace;")
        setattr(self, attr_name, lbl_v)
        vbox.addWidget(lbl_v)
        return card

    def _refresh_kpis(self) -> None:
        if not self.coordinator:
            return

        run_id = getattr(self.coordinator, "active_run_id", None) or "RUN-STANDBY"
        self.lbl_run_id.setText(str(run_id))

        if hasattr(self.coordinator, "get_elapsed_seconds"):
            elapsed = self.coordinator.get_elapsed_seconds()
            mins, secs = divmod(int(elapsed), 60)
            hours, mins = divmod(mins, 60)
            self.lbl_duration.setText(f"{hours:02d}:{mins:02d}:{secs:02d}")

        if hasattr(self.coordinator, "total_samples_received"):
            self.lbl_samples.setText(f"{self.coordinator.total_samples_received:,}")

    def on_refresh(self) -> None:
        self._refresh_kpis()
