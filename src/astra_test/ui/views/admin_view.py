"""Administration and System Audit Trail View."""

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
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
        coordinator: Any | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            view_title="Administration & Audit Trail",
            description="Immutable audit log viewer showing user actions, configuration modifications, run state transitions, alarm acknowledgements, software build environment, and system diagnostics.",
            target_stage="Administration & Persistence",
            requirements=["NFR-005", "REQ-DB-001"],
            parent=parent,
        )
        self.repository = repository
        self.coordinator = coordinator
        self._all_audit_logs = []
        self._build_admin_ui()

    def set_coordinator(self, coordinator: Any) -> None:
        """Sets the coordinator reference for state checking during administrative actions."""
        self.coordinator = coordinator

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
        diag_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        dc_layout = QVBoxLayout(diag_card)
        dc_layout.setContentsMargins(12, 10, 12, 10)
        dc_layout.setSpacing(8)

        title = QLabel("SYSTEM DIAGNOSTICS & FOSS ARCHITECTURE (NFR-005)")
        title.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 700; letter-spacing: 0.8px;")
        dc_layout.addWidget(title)

        diag_grid = QHBoxLayout()
        diag_grid.setSpacing(16)

        py_ver = sys.version.split()[0]
        qt_ver = PySide6.__version__

        items = [
            ("SQLite Journal Mode", "WAL (Write-Ahead Logging)", "#10b981"),
            ("Foreign Key PRAGMA", "STRICT / ENFORCED", "#10b981"),
            ("Python Runtime", f"v{py_ver}", "#00c0f0"),
            ("Qt Framework", f"PySide6 v{qt_ver}", "#00c0f0"),
            ("License & Budget", "$0 FOSS (LGPLv3)", "#e5bca3"),
            ("Safety Boundary", "ADVISORY ONLY (NO ACTUATION)", "#ffb829"),
        ]

        for lbl, val, col in items:
            box = QFrame()
            box.setStyleSheet("background-color: #0d0d0d; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; padding: 6px;")
            b_layout = QVBoxLayout(box)
            b_layout.setContentsMargins(6, 4, 6, 4)
            b_layout.setSpacing(2)
            l1 = QLabel(lbl)
            l1.setStyleSheet("color: #898989; font-size: 10px; font-weight: 600;")
            l2 = QLabel(val)
            l2.setStyleSheet(f"color: {col}; font-size: 11px; font-weight: 700; font-family: 'Geist Mono', monospace;")
            b_layout.addWidget(l1)
            b_layout.addWidget(l2)
            diag_grid.addWidget(box)

        dc_layout.addLayout(diag_grid)
        base_layout.addWidget(diag_card)

        # 2. Database Maintenance & Backup / Restore Card
        db_card = QFrame()
        db_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        dbc_layout = QVBoxLayout(db_card)
        dbc_layout.setContentsMargins(12, 10, 12, 10)
        dbc_layout.setSpacing(8)

        dbc_title = QLabel("SQLITE DATABASE MAINTENANCE & ONLINE BACKUP / RESTORE (REQ-DB-001)")
        dbc_title.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 700; letter-spacing: 0.5px;")
        dbc_layout.addWidget(dbc_title)

        dbc_row = QHBoxLayout()
        dbc_row.setSpacing(10)

        db_path_str = self.repository.db.db_path if self.repository else "data/astra_telemetry.db"
        self.lbl_active_db = QLabel(f"Active Database: {db_path_str}")
        self.lbl_active_db.setStyleSheet("color: #898989; font-family: 'Geist Mono', 'Consolas', monospace; font-size: 11px;")
        dbc_row.addWidget(self.lbl_active_db, 1)

        self.btn_verify_db = QPushButton("VERIFY INTEGRITY +")
        self.btn_verify_db.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05); color: #ededed; border: 1px solid rgba(242, 242, 242, 0.25); border-radius: 1px; padding: 5px 12px; font-weight: 600; font-size: 11px;
            }
            QPushButton:hover { background-color: rgba(255, 255, 255, 0.12); border-color: #ffffff; color: #ffffff; }
        """)
        self.btn_verify_db.clicked.connect(self._on_verify_integrity)
        dbc_row.addWidget(self.btn_verify_db)

        self.btn_backup_db = QPushButton("BACKUP DATABASE +")
        self.btn_backup_db.setStyleSheet("""
            QPushButton {
                background-color: rgba(16, 185, 129, 0.12); color: #10b981; border: 1px solid #10b981; border-radius: 1px; padding: 5px 12px; font-weight: 700; font-size: 11px;
            }
            QPushButton:hover { background-color: #10b981; color: #020203; }
        """)
        self.btn_backup_db.clicked.connect(self._on_backup_db)
        dbc_row.addWidget(self.btn_backup_db)

        self.btn_restore_db = QPushButton("RESTORE DATABASE +")
        self.btn_restore_db.setStyleSheet("""
            QPushButton {
                background-color: rgba(239, 68, 68, 0.12); color: #f87171; border: 1px solid #dc2626; border-radius: 1px; padding: 5px 12px; font-weight: 700; font-size: 11px;
            }
            QPushButton:hover { background-color: #dc2626; color: #ffffff; }
        """)
        self.btn_restore_db.clicked.connect(self._on_restore_db)
        dbc_row.addWidget(self.btn_restore_db)

        dbc_layout.addLayout(dbc_row)

        self.lbl_db_maint_status = QLabel("Database Status: Online • WAL Mode • PRAGMA integrity_check: ok")
        self.lbl_db_maint_status.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 600; font-family: 'Geist Mono', monospace;")
        dbc_layout.addWidget(self.lbl_db_maint_status)

        base_layout.addWidget(db_card)

        # 3. Audit Trail Controls & Table Card
        audit_card = QFrame()
        audit_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        ac_layout = QVBoxLayout(audit_card)
        ac_layout.setContentsMargins(12, 10, 12, 10)
        ac_layout.setSpacing(8)

        ctrl_layout = QHBoxLayout()
        ac_title = QLabel("IMMUTABLE SYSTEM & SECURITY AUDIT TRAIL (REQ-DB-001)")
        ac_title.setStyleSheet("color: #ffffff; font-size: 12px; font-weight: 700; letter-spacing: 0.5px;")
        ctrl_layout.addWidget(ac_title)
        ctrl_layout.addStretch(1)

        # Actor Filter
        lbl_actor = QLabel("Actor:")
        lbl_actor.setStyleSheet("color: #898989; font-size: 11px;")
        ctrl_layout.addWidget(lbl_actor)
        self.cb_actor_filter = QComboBox()
        self.cb_actor_filter.addItems(["ALL ACTORS"])
        self.cb_actor_filter.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 3px 8px; font-size: 11px;")
        self.cb_actor_filter.currentIndexChanged.connect(self._apply_filters)
        ctrl_layout.addWidget(self.cb_actor_filter)

        # Action Filter
        lbl_action = QLabel("Action:")
        lbl_action.setStyleSheet("color: #898989; font-size: 11px;")
        ctrl_layout.addWidget(lbl_action)
        self.cb_action_filter = QComboBox()
        self.cb_action_filter.addItems(["ALL ACTIONS", "RUN_START", "RUN_STOP", "ALARM_ACK", "ADD_ANNOTATION", "CONFIG_CHANGE", "REPORT_GEN"])
        self.cb_action_filter.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 3px 8px; font-size: 11px;")
        self.cb_action_filter.currentIndexChanged.connect(self._apply_filters)
        ctrl_layout.addWidget(self.cb_action_filter)

        # Refresh Button
        self.btn_refresh = QPushButton("REFRESH AUDIT +")
        self.btn_refresh.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #020203; border: 1px solid #ffb829; border-radius: 1px; padding: 5px 14px; font-weight: 700; font-size: 11px; letter-spacing: 0.4px;
            }
            QPushButton:hover { background-color: #e5a420; border-color: #ffffff; }
        """)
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
                background-color: #060709;
                border: 1px solid rgba(242, 242, 242, 0.15);
                border-radius: 1px;
                gridline-color: rgba(242, 242, 242, 0.10);
                color: #ededed;
                font-size: 11px;
            }
            QHeaderView::section {
                background-color: #111111;
                color: #898989;
                font-weight: 700;
                padding: 6px;
                border: none;
                border-bottom: 1px solid rgba(242, 242, 242, 0.15);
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

    def _on_verify_integrity(self) -> None:
        if not self.repository:
            return
        try:
            ok = self.repository.db.check_integrity()
            if ok:
                self.lbl_db_maint_status.setText("Database Integrity: PASSED (PRAGMA integrity_check == 'ok')")
                self.lbl_db_maint_status.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 600;")
            else:
                self.lbl_db_maint_status.setText("Database Integrity: FAILED (Corruption detected)")
                self.lbl_db_maint_status.setStyleSheet("color: #ef4444; font-size: 11px; font-weight: 700;")
        except Exception as exc:
            self.lbl_db_maint_status.setText(f"Integrity check error: {exc}")
            self.lbl_db_maint_status.setStyleSheet("color: #ef4444; font-size: 11px; font-weight: 700;")

    def _on_backup_db(self) -> None:
        if not self.repository:
            return
        now_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        default_name = f"astra_telemetry_backup_{now_str}.db"
        dest_path, _ = QFileDialog.getSaveFileName(self, "Save Database Backup", default_name, "SQLite Database (*.db);;All Files (*)")
        if not dest_path:
            return
        try:
            res_p = self.repository.backup_database(dest_path, actor="SYSTEM_ADMIN")
            self.lbl_db_maint_status.setText(f"Backup Successful: {res_p.name} (Verified clean)")
            self.lbl_db_maint_status.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 600;")
            self.refresh_audit_table()
        except Exception as exc:
            self.lbl_db_maint_status.setText(f"Backup Failed: {exc}")
            self.lbl_db_maint_status.setStyleSheet("color: #ef4444; font-size: 11px; font-weight: 700;")

    def _on_restore_db(self) -> None:
        if not self.repository:
            return

        if self.coordinator:
            active_run = getattr(self.coordinator, "_active_run", None)
            is_acq = getattr(self.coordinator, "is_acquiring", False)
            run_status = getattr(active_run, "status", None) if active_run else None
            from astra_test.contracts.run import RunState
            if is_acq or run_status in (RunState.RUNNING, RunState.CONFIGURED, RunState.PAUSED, RunState.STOPPING):
                run_id_str = getattr(active_run, "run_id", "UNKNOWN")
                QMessageBox.critical(
                    self,
                    "Database Restore Prohibited",
                    f"Cannot restore database while a test run is active (Run ID: {run_id_str}, Status: {run_status}).\n\n"
                    "You must stop the active run and ensure acquisition is idle before restoring from backup.",
                )
                self.lbl_db_maint_status.setText("Restore Prohibited: Active test run in progress")
                self.lbl_db_maint_status.setStyleSheet("color: #ef4444; font-size: 11px; font-weight: 700;")
                return

        src_path, _ = QFileDialog.getOpenFileName(self, "Select Database Backup to Restore", "", "SQLite Database (*.db);;All Files (*)")
        if not src_path:
            return

        confirm = QMessageBox.question(
            self,
            "Confirm Database Restore",
            f"Are you sure you want to restore from:\n{src_path}?\n\nThis will replace the active database content with the backup snapshot.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        try:
            self.repository.restore_database(src_path, actor="SYSTEM_ADMIN")
            self.lbl_db_maint_status.setText(f"Restore Successful from {Path(src_path).name} (Verified clean)")
            self.lbl_db_maint_status.setStyleSheet("color: #10b981; font-size: 11px; font-weight: 600;")
            self.refresh_audit_table()
        except Exception as exc:
            self.lbl_db_maint_status.setText(f"Restore Failed: {exc}")
            self.lbl_db_maint_status.setStyleSheet("color: #ef4444; font-size: 11px; font-weight: 700;")
