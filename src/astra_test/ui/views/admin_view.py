"""Administration and System Audit Trail View."""

import sys
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import PySide6
from astra_test.storage.repository import TelemetryRepository
from .base_placeholder import BasePlaceholderView


class AdminAuditView(BasePlaceholderView):
    """
    Administration & Audit View: Immutable audit log viewer showing user actions,
    configuration modifications, run state transitions, alarm acknowledgements,
    software build environment, and system diagnostics (NFR-005, REQ-DB-001).
    """

    def __init__(
        self,
        repository: TelemetryRepository | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            view_title="Administration & Audit Trail",
            description="Immutable audit log viewer showing user actions, configuration modifications, run state transitions, alarm acknowledgements, software build environment, and system diagnostics.",
            target_stage="Stage 4 (SQLite Persistence) & Stage 10 (Hardening)",
            requirements=["NFR-005", "REQ-DB-001"],
            parent=parent,
        )
        self.repository = repository
        self._all_audit_logs = []
        self._build_admin_ui()

    def set_repository(self, repository: TelemetryRepository) -> None:
        """Sets the repository reference and refreshes the audit trail."""
        self.repository = repository
        self.refresh_audit_table()

    def _build_admin_ui(self) -> None:
        base_layout = self.layout()
        if base_layout is None:
            base_layout = QVBoxLayout(self)
        base_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        base_layout.setContentsMargins(20, 20, 20, 20)
        base_layout.setSpacing(14)

        # 1. Header Card with Diagnostics
        diag_card = QFrame()
        diag_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 12px;")
        dc_layout = QVBoxLayout(diag_card)
        dc_layout.setContentsMargins(12, 10, 12, 10)
        dc_layout.setSpacing(8)

        title = QLabel("SYSTEM DIAGNOSTICS & FOSS ARCHITECTURE (NFR-005)")
        title.setStyleSheet("color: #38bdf8; font-size: 14px; font-weight: 700; letter-spacing: 0.8px;")
        dc_layout.addWidget(title)

        diag_grid = QHBoxLayout()
        diag_grid.setSpacing(16)

        py_ver = sys.version.split()[0]
        qt_ver = PySide6.__version__

        items = [
            ("SQLite Journal Mode", "WAL (Write-Ahead Logging)", "#10b981"),
            ("Foreign Key PRAGMA", "STRICT / ENFORCED", "#10b981"),
            ("Python Runtime", f"v{py_ver}", "#38bdf8"),
            ("Qt Framework", f"PySide6 v{qt_ver}", "#38bdf8"),
            ("License & Budget", "$0 FOSS (LGPLv3)", "#a855f7"),
            ("Safety Boundary", "ADVISORY ONLY (NO ACTUATION)", "#f59e0b"),
        ]

        for lbl, val, col in items:
            box = QFrame()
            box.setStyleSheet("background-color: #1e293b; border-radius: 6px; padding: 6px;")
            b_layout = QVBoxLayout(box)
            b_layout.setContentsMargins(6, 4, 6, 4)
            b_layout.setSpacing(2)
            l1 = QLabel(lbl)
            l1.setStyleSheet("color: #94a3b8; font-size: 10px; font-weight: 600;")
            l2 = QLabel(val)
            l2.setStyleSheet(f"color: {col}; font-size: 11px; font-weight: 700;")
            b_layout.addWidget(l1)
            b_layout.addWidget(l2)
            diag_grid.addWidget(box)

        dc_layout.addLayout(diag_grid)
        base_layout.addWidget(diag_card)

        # 2. Audit Trail Controls & Table Card
        audit_card = QFrame()
        audit_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 12px;")
        ac_layout = QVBoxLayout(audit_card)
        ac_layout.setContentsMargins(12, 10, 12, 10)
        ac_layout.setSpacing(8)

        ctrl_layout = QHBoxLayout()
        ac_title = QLabel("IMMUTABLE SYSTEM & SECURITY AUDIT TRAIL (REQ-DB-001)")
        ac_title.setStyleSheet("color: #f1f5f9; font-size: 12px; font-weight: 700;")
        ctrl_layout.addWidget(ac_title)
        ctrl_layout.addStretch(1)

        # Actor Filter
        lbl_actor = QLabel("Actor:")
        lbl_actor.setStyleSheet("color: #94a3b8; font-size: 11px;")
        ctrl_layout.addWidget(lbl_actor)
        self.cb_actor_filter = QComboBox()
        self.cb_actor_filter.addItems(["ALL ACTORS"])
        self.cb_actor_filter.setStyleSheet("background-color: #1e293b; color: #e2e8f0; padding: 3px 8px; border-radius: 4px; font-size: 11px;")
        self.cb_actor_filter.currentIndexChanged.connect(self._apply_filters)
        ctrl_layout.addWidget(self.cb_actor_filter)

        # Action Filter
        lbl_action = QLabel("Action:")
        lbl_action.setStyleSheet("color: #94a3b8; font-size: 11px;")
        ctrl_layout.addWidget(lbl_action)
        self.cb_action_filter = QComboBox()
        self.cb_action_filter.addItems(["ALL ACTIONS", "RUN_START", "RUN_STOP", "ALARM_ACK", "ADD_ANNOTATION", "CONFIG_CHANGE", "REPORT_GEN"])
        self.cb_action_filter.setStyleSheet("background-color: #1e293b; color: #e2e8f0; padding: 3px 8px; border-radius: 4px; font-size: 11px;")
        self.cb_action_filter.currentIndexChanged.connect(self._apply_filters)
        ctrl_layout.addWidget(self.cb_action_filter)

        # Refresh Button
        self.btn_refresh = QPushButton("REFRESH AUDIT")
        self.btn_refresh.setStyleSheet("background-color: #0284c7; color: white; font-weight: 700; padding: 4px 12px; border-radius: 4px; border: none; font-size: 11px;")
        self.btn_refresh.clicked.connect(self.refresh_audit_table)
        ctrl_layout.addWidget(self.btn_refresh)

        ac_layout.addLayout(ctrl_layout)

        # Table
        self.table = QTableWidget()
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels([
            "Audit ID", "Timestamp (UTC)", "Actor", "Action", "Object Type", "Object ID", "Reason / Audit Details"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 70)
        self.table.setColumnWidth(1, 140)
        self.table.setColumnWidth(2, 100)
        self.table.setColumnWidth(3, 120)
        self.table.setColumnWidth(4, 110)
        self.table.setColumnWidth(5, 120)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #0f172a;
                border: 1px solid #1f2937;
                border-radius: 6px;
                gridline-color: #1f2937;
                color: #e2e8f0;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                font-weight: 700;
                padding: 6px;
                border: 1px solid #1f2937;
            }
        """)
        ac_layout.addWidget(self.table)
        base_layout.addWidget(audit_card, 1)

        self.refresh_audit_table()

    def refresh_audit_table(self) -> None:
        """Fetches latest audit entries from SQLite repository."""
        if not self.repository:
            return

        try:
            self._all_audit_logs = self.repository.get_audit_logs(limit=250)
            self._update_actor_filter_items()
            self._apply_filters()
        except Exception:
            pass

    def _update_actor_filter_items(self) -> None:
        current = self.cb_actor_filter.currentText()
        actors = sorted({e.actor for e in self._all_audit_logs if e.actor})
        self.cb_actor_filter.blockSignals(True)
        self.cb_actor_filter.clear()
        self.cb_actor_filter.addItem("ALL ACTORS")
        for actor in actors:
            self.cb_actor_filter.addItem(actor)
        idx = self.cb_actor_filter.findText(current)
        if idx >= 0:
            self.cb_actor_filter.setCurrentIndex(idx)
        self.cb_actor_filter.blockSignals(False)

    def _apply_filters(self) -> None:
        if not hasattr(self, "table"):
            return

        actor_filter = self.cb_actor_filter.currentText()
        action_filter = self.cb_action_filter.currentText()

        filtered = [
            e for e in self._all_audit_logs
            if (actor_filter == "ALL ACTORS" or e.actor == actor_filter)
            and (action_filter == "ALL ACTIONS" or e.action == action_filter)
        ]

        self.table.setRowCount(len(filtered))
        for row, entry in enumerate(filtered):
            ts_str = entry.timestamp.strftime("%Y-%m-%d %H:%M:%S")
            self.table.setItem(row, 0, QTableWidgetItem(str(entry.audit_id or (row + 1))))
            self.table.setItem(row, 1, QTableWidgetItem(ts_str))
            self.table.setItem(row, 2, QTableWidgetItem(entry.actor))
            self.table.setItem(row, 3, QTableWidgetItem(entry.action))
            self.table.setItem(row, 4, QTableWidgetItem(entry.object_type))
            self.table.setItem(row, 5, QTableWidgetItem(entry.object_id))
            self.table.setItem(row, 6, QTableWidgetItem(entry.reason or ""))
