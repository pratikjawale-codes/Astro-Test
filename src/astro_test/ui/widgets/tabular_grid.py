"""Widget 6: Live Tabular Measurement Grid (Stage 8).

Features:
- Real-time rolling table displaying newest measurements across all bound channels.
- Columns: Timestamp (UTC), Channel ID, Sequence, Value, Unit, Raw Volts, Quality.
- Color-coded quality status indicators.
"""

from collections import deque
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


class TabularGridWidget(BaseWorkspaceWidget):
    """Real-time multi-channel measurement table widget."""

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self._max_rows = int(self.parameters.get("max_rows", 25))
        self._queue: deque[MeasurementRecord] = deque(maxlen=self._max_rows)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([
            "Timestamp (UTC)", "Channel", "Seq #", "Value", "Unit", "Raw Volts", "Quality"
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
                padding: 4px;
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

        # 10 Hz table batch flush timer
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._flush_table)
        self._timer.start(100)

    def handle_measurement(self, record: MeasurementRecord) -> None:
        self._queue.append(record)

    def _flush_table(self) -> None:
        if not self._queue:
            return

        records = list(self._queue)
        # Display newest at top
        records.reverse()

        self.table.setRowCount(len(records))
        for row_idx, r in enumerate(records):
            ts_str = r.source_timestamp.strftime("%H:%M:%S.%f")[:-3]
            self.table.setItem(row_idx, 0, QTableWidgetItem(ts_str))
            self.table.setItem(row_idx, 1, QTableWidgetItem(r.channel_id))
            self.table.setItem(row_idx, 2, QTableWidgetItem(str(r.sequence_number)))

            item_val = QTableWidgetItem(f"{r.engineering_value:.2f}")
            item_val.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(row_idx, 3, item_val)

            self.table.setItem(row_idx, 4, QTableWidgetItem(r.engineering_unit or "V"))

            item_raw = QTableWidgetItem(f"{r.raw_value:.4f}")
            item_raw.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(row_idx, 5, item_raw)

            # Quality
            is_good = (r.quality_status == QualityStatus.GOOD or r.quality_status == 0)
            q_item = QTableWidgetItem("GOOD" if is_good else "DEFECT")
            q_item.setForeground(Qt.green if is_good else Qt.red)
            q_item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row_idx, 6, q_item)

    def on_refresh(self) -> None:
        self._reset_channel_binding()
        self._queue.clear()
        self.table.setRowCount(0)
