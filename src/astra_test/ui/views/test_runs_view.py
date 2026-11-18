"""Test Runs Management and Configuration View."""

from datetime import datetime
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.storage.repository import TelemetryRepository


class TestRunsView(QWidget):
    """
    Test Run Management view: allows creating new test runs, configuring
    random seeds and operators, and viewing past run history from SQLite.
    """
    __test__ = False  # Prevent pytest from treating this UI view as a test class

    create_run_requested = Signal(str, str, int)  # (run_name, operator, seed)

    def __init__(
        self,
        repository: TelemetryRepository | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.repository = repository
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(14)

        # 1. Header & New Run Creation Form Card
        create_card = QFrame()
        create_card.setStyleSheet("background-color: #1e293b; border: 1px solid #334155; border-radius: 8px; padding: 14px;")
        card_layout = QVBoxLayout(create_card)
        card_layout.setSpacing(10)

        title = QLabel("CONFIGURE NEW TEST RUN")
        title.setStyleSheet("color: #f8fafc; font-weight: 700; font-size: 13px; letter-spacing: 0.5px;")
        card_layout.addWidget(title)

        form_layout = QHBoxLayout()
        form_layout.setSpacing(12)

        # Run Name
        v1 = QVBoxLayout()
        v1.addWidget(QLabel("Run Label / Description:"))
        self.txt_run_name = QLineEdit("Synthetic Test Run — Nominal")
        self.txt_run_name.setStyleSheet("background-color: #0f172a; color: #f8fafc; border: 1px solid #334155; padding: 6px; border-radius: 4px;")
        v1.addWidget(self.txt_run_name)
        form_layout.addLayout(v1, 2)

        # Operator Name
        v2 = QVBoxLayout()
        v2.addWidget(QLabel("Operator Name:"))
        self.txt_operator = QLineEdit("Pratik Jawale")
        self.txt_operator.setStyleSheet("background-color: #0f172a; color: #f8fafc; border: 1px solid #334155; padding: 6px; border-radius: 4px;")
        v2.addWidget(self.txt_operator)
        form_layout.addLayout(v2, 1)

        # Random Seed
        v3 = QVBoxLayout()
        v3.addWidget(QLabel("Random Seed:"))
        self.spin_seed = QSpinBox()
        self.spin_seed.setRange(1, 999999)
        self.spin_seed.setValue(42)
        self.spin_seed.setStyleSheet("background-color: #0f172a; color: #f8fafc; border: 1px solid #334155; padding: 6px; border-radius: 4px;")
        v3.addWidget(self.spin_seed)
        form_layout.addLayout(v3, 1)

        # Submit button
        v4 = QVBoxLayout()
        v4.addSpacing(16)
        self.btn_submit = QPushButton("INITIALIZE RUN")
        self.btn_submit.setStyleSheet("""
            background-color: #0284c7;
            color: #ffffff;
            font-weight: 700;
            padding: 8px 18px;
            border-radius: 4px;
            border: none;
        """)
        self.btn_submit.clicked.connect(self._on_submit_clicked)
        v4.addWidget(self.btn_submit)
        form_layout.addLayout(v4, 1)

        card_layout.addLayout(form_layout)
        layout.addWidget(create_card)

        # 2. Historical Test Runs Table
        table_header = QLabel("TEST RUN ARCHIVE (SQLITE PERSISTED)")
        table_header.setStyleSheet("color: #94a3b8; font-weight: 700; font-size: 11px; letter-spacing: 0.8px;")
        layout.addWidget(table_header)

        self.table = QTableWidget()
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels([
            "Run ID", "Run Name", "Operator", "Status", "Total Samples", "Start Time (UTC)", "Type"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #111827;
                border: 1px solid #1f2937;
                border-radius: 6px;
                gridline-color: #1f2937;
                color: #e2e8f0;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                font-weight: 600;
                font-size: 11px;
                padding: 6px;
                border: 1px solid #1f2937;
            }
        """)
        layout.addWidget(self.table, 1)

        self.refresh_runs_table()

    def set_repository(self, repository: TelemetryRepository) -> None:
        """Sets the repository reference and refreshes the historical run table."""
        self.repository = repository
        self.refresh_runs_table()

    def refresh_runs_table(self) -> None:
        """Reloads test runs from the SQLite database."""
        if not self.repository:
            return

        runs = self.repository.list_runs()
        self.table.setRowCount(len(runs))

        for row, r in enumerate(runs):
            self.table.setItem(row, 0, QTableWidgetItem(r.run_id))
            self.table.setItem(row, 1, QTableWidgetItem(r.name))
            self.table.setItem(row, 2, QTableWidgetItem(r.operator))
            self.table.setItem(row, 3, QTableWidgetItem(r.status.value))
            self.table.setItem(row, 4, QTableWidgetItem(f"{r.total_samples:,}"))
            start_str = r.start_time.strftime("%Y-%m-%d %H:%M:%S") if r.start_time else "—"
            self.table.setItem(row, 5, QTableWidgetItem(start_str))
            self.table.setItem(row, 6, QTableWidgetItem("SYNTHETIC" if r.is_synthetic else "REAL"))

    def _on_submit_clicked(self) -> None:
        name = self.txt_run_name.text().strip() or "Synthetic Run"
        operator = self.txt_operator.text().strip() or "Operator"
        seed = self.spin_seed.value()
        self.create_run_requested.emit(name, operator, seed)
