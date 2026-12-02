"""Widget 8: Channel Ingestion Health Matrix Widget (Stage 8).

Features:
- Diagnostic grid showing channel status across all active channels.
- Metrics: Nominal Rate Hz, Actual Sampling Rate Hz, Total Ingested, Dropped / Defective Counts, Status.
"""

from collections import defaultdict
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget


class ChannelHealthMatrixWidget(BaseWorkspaceWidget):
    """Channel ingestion diagnostic matrix showing rates, drops, and health flags."""

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self._counts = defaultdict(int)
        self._defects = defaultdict(int)
        self._last_times = {}
        self._rates = defaultdict(float)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([
            "Channel ID", "Nominal Hz", "Live Hz", "Total Samples", "Defect Count", "Health"
        ])
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #060709;
                color: #ededed;
                gridline-color: rgba(242, 242, 242, 0.08);
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                font-family: 'Geist Mono', 'Consolas', monospace;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #141414;
                color: #898989;
                padding: 5px;
                border: 1px solid rgba(242, 242, 242, 0.12);
                font-family: 'Switzer', sans-serif;
                font-weight: 700;
                font-size: 10px;
                text-transform: uppercase;
            }
        """)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)

        # 2 Hz update timer
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._render_matrix)
        self._timer.start(500)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        cid = record.channel_id
        self._counts[cid] += 1

        is_good = (record.quality_status == QualityStatus.GOOD or record.quality_status == 0)
        if not is_good:
            self._defects[cid] += 1

        t_now = record.source_timestamp.timestamp()
        if cid in self._last_times:
            dt = t_now - self._last_times[cid]
            if dt > 0:
                inst_rate = 1.0 / dt
                self._rates[cid] = 0.9 * self._rates[cid] + 0.1 * inst_rate if self._rates[cid] > 0 else inst_rate
        self._last_times[cid] = t_now

    def _render_matrix(self) -> None:
        channel_list = list(self._counts.keys()) or self.channel_ids or ["CH-001", "CH-002", "CH-003", "CH-004"]
        self.table.setRowCount(len(channel_list))

        coord_channels = getattr(self.coordinator, "channels", {}) if self.coordinator else {}
        for row_idx, cid in enumerate(channel_list):
            cnt = self._counts[cid]
            defects = self._defects[cid]
            rate = self._rates[cid]
            ch_cfg = coord_channels.get(cid)
            nom_hz = f"{getattr(ch_cfg, 'nominal_sample_rate_hz', 100.0):.1f}" if ch_cfg else "100.0"

            self.table.setItem(row_idx, 0, QTableWidgetItem(cid))
            self.table.setItem(row_idx, 1, QTableWidgetItem(nom_hz))
            self.table.setItem(row_idx, 2, QTableWidgetItem(f"{rate:.1f}" if rate > 0 else "---"))
            self.table.setItem(row_idx, 3, QTableWidgetItem(str(cnt)))

            item_def = QTableWidgetItem(str(defects))
            item_def.setForeground(Qt.red if defects > 0 else Qt.gray)
            self.table.setItem(row_idx, 4, item_def)

            status_item = QTableWidgetItem("HEALTHY" if defects == 0 else "DEGRADED")
            status_item.setForeground(Qt.green if defects == 0 else Qt.yellow)
            status_item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row_idx, 5, status_item)

    def _on_channels_rebound(self, channel_ids: list[str]) -> None:
        self._counts.clear()
        self._defects.clear()
        self._rates.clear()
        self._last_times.clear()

    def on_refresh(self) -> None:
        self._reset_channel_binding()
        self._counts.clear()
        self._defects.clear()
        self._rates.clear()
        self._last_times.clear()
        self._render_matrix()
