"""Test Runs Management and Configuration View."""

from datetime import datetime, timezone
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from astra_test.contracts.annotation import RunAnnotation
from astra_test.contracts.audit import AuditEvent
from astra_test.storage.repository import TelemetryRepository
from astra_test.ui.views.workflows_view import WorkflowsView


class TestRunsView(QWidget):
    """
    Test Run Management view: allows creating new test runs, configuring
    random seeds and operators, viewing past run history from SQLite,
    and attaching timestamped annotations and phase markers (REQ-RUN-003).
    """
    __test__ = False  # Prevent pytest from treating this UI view as a test class

    create_run_requested = Signal(str, str, int)  # (run_name, operator, seed)

    def __init__(
        self,
        repository: TelemetryRepository | None = None,
        coordinator=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.repository = repository
        self.coordinator = coordinator
        self._selected_run_id: str | None = None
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

        # 2. Main Content Splitter (Runs Table & Annotations Panel)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)

        # 2A. Historical Test Runs Table Card
        runs_card = QFrame()
        runs_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 6px;")
        rc_vbox = QVBoxLayout(runs_card)
        rc_vbox.setContentsMargins(6, 6, 6, 6)
        rc_vbox.setSpacing(6)

        table_header = QLabel("TEST RUN ARCHIVE (SQLITE PERSISTED)")
        table_header.setStyleSheet("color: #94a3b8; font-weight: 700; font-size: 11px; letter-spacing: 0.8px;")
        rc_vbox.addWidget(table_header)

        self.table = QTableWidget()
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels([
            "Run ID", "Run Name", "Operator", "Status", "Total Samples", "Start Time (UTC)", "Type"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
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
                font-weight: 600;
                font-size: 11px;
                padding: 6px;
                border: 1px solid #1f2937;
            }
        """)
        self.table.itemSelectionChanged.connect(self._on_run_selected)
        rc_vbox.addWidget(self.table)
        splitter.addWidget(runs_card)

        # 2B. Annotations & Phase Markers Panel (REQ-RUN-003)
        annot_card = QFrame()
        annot_card.setStyleSheet("background-color: #111827; border: 1px solid #1f2937; border-radius: 8px; padding: 6px;")
        ac_vbox = QVBoxLayout(annot_card)
        ac_vbox.setContentsMargins(6, 6, 6, 6)
        ac_vbox.setSpacing(8)

        ac_header = QHBoxLayout()
        self.lbl_annot_title = QLabel("RUN PHASE MARKERS & OPERATOR ANNOTATIONS (REQ-RUN-003) — SELECT A RUN ABOVE")
        self.lbl_annot_title.setStyleSheet("color: #38bdf8; font-weight: 700; font-size: 11px; letter-spacing: 0.5px;")
        ac_header.addWidget(self.lbl_annot_title)
        ac_header.addStretch(1)
        ac_vbox.addLayout(ac_header)

        # Annotations Table
        self.tbl_annotations = QTableWidget()
        self.tbl_annotations.setColumnCount(5)
        self.tbl_annotations.setHorizontalHeaderLabels(["ID", "Timestamp (UTC)", "Rel Time (s)", "Author", "Type & Note"])
        self.tbl_annotations.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_annotations.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_annotations.setStyleSheet("""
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
                font-weight: 600;
                font-size: 11px;
                padding: 4px;
                border: 1px solid #1f2937;
            }
        """)
        ac_vbox.addWidget(self.tbl_annotations, 1)

        # Add Annotation Row
        annot_input_layout = QHBoxLayout()
        annot_input_layout.setSpacing(8)

        annot_input_layout.addWidget(QLabel("Phase / Type:"))
        self.cb_annot_type = QComboBox()
        self.cb_annot_type.addItems([
            "PHASE_MARKER: Chilldown Start",
            "PHASE_MARKER: Ignition Sequence",
            "PHASE_MARKER: Mainstage Cutoff",
            "PHASE_MARKER: Post-fire Purge",
            "OPERATOR_NOTE",
            "TEST_ANOMALY",
            "FACILITY_CHECK",
        ])
        self.cb_annot_type.setStyleSheet("background-color: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 4px; padding: 4px;")
        annot_input_layout.addWidget(self.cb_annot_type)

        annot_input_layout.addWidget(QLabel("Author:"))
        self.txt_annot_author = QLineEdit("Pratik Jawale")
        self.txt_annot_author.setMaximumWidth(140)
        self.txt_annot_author.setStyleSheet("background-color: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 4px; padding: 4px;")
        annot_input_layout.addWidget(self.txt_annot_author)

        annot_input_layout.addWidget(QLabel("Note:"))
        self.txt_annot_note = QLineEdit()
        self.txt_annot_note.setPlaceholderText("Enter test observation or milestone details...")
        self.txt_annot_note.setStyleSheet("background-color: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 4px; padding: 4px;")
        annot_input_layout.addWidget(self.txt_annot_note, 1)

        self.btn_add_annot = QPushButton("ATTACH ANNOTATION")
        self.btn_add_annot.setStyleSheet("""
            QPushButton {
                background-color: #0284c7; color: white; font-weight: 700; padding: 6px 14px; border-radius: 4px; border: none; font-size: 11px;
            }
            QPushButton:hover { background-color: #0369a1; }
            QPushButton:disabled { background-color: #334155; color: #64748b; }
        """)
        self.btn_add_annot.setEnabled(False)
        self.btn_add_annot.clicked.connect(self._on_add_annotation_clicked)
        annot_input_layout.addWidget(self.btn_add_annot)

        ac_vbox.addLayout(annot_input_layout)
        splitter.addWidget(annot_card)
        splitter.setSizes([320, 240])

        # Tabbed container housing Run Configuration & Operational Workflows
        tabs = QTabWidget()
        tabs.setStyleSheet("""
            QTabWidget::pane { border: 1px solid #334155; background-color: #0f172a; border-radius: 6px; }
            QTabBar::tab { background: #1e293b; color: #94a3b8; padding: 8px 16px; font-weight: 700; font-size: 11px; }
            QTabBar::tab:selected { background: #0f172a; color: #38bdf8; border-bottom: 2px solid #38bdf8; }
        """)

        page_run_mgr = QWidget()
        prm_layout = QVBoxLayout(page_run_mgr)
        prm_layout.setContentsMargins(12, 10, 12, 10)
        prm_layout.setSpacing(12)
        prm_layout.addWidget(create_card)
        prm_layout.addWidget(splitter, 1)
        tabs.addTab(page_run_mgr, "Run Configuration & Milestone Annotations")

        self.workflows_view = WorkflowsView(coordinator=self.coordinator, parent=self)
        tabs.addTab(self.workflows_view, "Operational Workflows & Non-Controlling Sequencer (Stage 11)")

        layout.addWidget(tabs, 1)

        self.refresh_runs_table()

    def set_repository(self, repository: TelemetryRepository) -> None:
        """Sets the repository reference and refreshes the historical run table."""
        self.repository = repository
        if hasattr(self, "workflows_view") and self.workflows_view is not None:
            self.workflows_view.sequencer.repository = repository
            self.workflows_view.refresh_runs_list()
        self.refresh_runs_table()

    def set_coordinator(self, coordinator) -> None:
        """Sets telemetry coordinator and updates child views."""
        self.coordinator = coordinator
        if hasattr(self, "workflows_view") and self.workflows_view is not None:
            self.workflows_view.set_coordinator(coordinator)
        if coordinator and hasattr(coordinator, "repository"):
            self.set_repository(coordinator.repository)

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

        if self.table.rowCount() > 0 and self.table.currentRow() < 0:
            self.table.selectRow(0)

    def _on_run_selected(self) -> None:
        """Updates annotations panel when user selects a run in the archive table."""
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows or not self.repository:
            self._selected_run_id = None
            self.lbl_annot_title.setText("RUN PHASE MARKERS & OPERATOR ANNOTATIONS (REQ-RUN-003) — SELECT A RUN ABOVE")
            self.btn_add_annot.setEnabled(False)
            self.tbl_annotations.setRowCount(0)
            return

        row = selected_rows[0].row()
        run_id_item = self.table.item(row, 0)
        if not run_id_item:
            return

        run_id = run_id_item.text()
        self._selected_run_id = run_id
        self.lbl_annot_title.setText(f"ANNOTATIONS & PHASE MARKERS FOR RUN: {run_id}")
        self.btn_add_annot.setEnabled(True)
        self._refresh_annotations_table(run_id)

    def _refresh_annotations_table(self, run_id: str) -> None:
        """Populates annotations table for the selected run."""
        if not self.repository:
            return
        annots = self.repository.get_annotations_for_run(run_id)
        self.tbl_annotations.setRowCount(len(annots))
        for idx, a in enumerate(annots):
            ts_str = a.timestamp.strftime("%Y-%m-%d %H:%M:%S")
            rel_str = f"{a.relative_time_s:.2f}s" if a.relative_time_s is not None else "0.00s"
            self.tbl_annotations.setItem(idx, 0, QTableWidgetItem(str(a.annotation_id or (idx + 1))))
            self.tbl_annotations.setItem(idx, 1, QTableWidgetItem(ts_str))
            self.tbl_annotations.setItem(idx, 2, QTableWidgetItem(rel_str))
            self.tbl_annotations.setItem(idx, 3, QTableWidgetItem(a.author))
            self.tbl_annotations.setItem(idx, 4, QTableWidgetItem(f"[{a.annotation_type}] {a.note}"))

    def _on_add_annotation_clicked(self) -> None:
        """Appends an operator note or phase marker to the selected run in SQLite."""
        if not self._selected_run_id or not self.repository:
            return

        annot_type = self.cb_annot_type.currentText()
        author = self.txt_annot_author.text().strip() or "Operator"
        note = self.txt_annot_note.text().strip()
        if not note:
            note = annot_type.replace("PHASE_MARKER: ", "")

        # Compute relative time from run start time if available
        rel_time = 0.0
        run = self.repository.get_run(self._selected_run_id)
        now_utc = datetime.now(timezone.utc)
        if run and run.start_time:
            rel_time = max(0.0, (now_utc - run.start_time).total_seconds())

        annot = RunAnnotation(
            run_id=self._selected_run_id,
            timestamp=now_utc,
            relative_time_s=rel_time,
            author=author,
            annotation_type=annot_type,
            note=note,
        )

        try:
            self.repository.add_annotation(annot)
            self.repository.log_audit(
                AuditEvent(
                    actor=author,
                    action="ADD_ANNOTATION",
                    object_type="RUN_ANNOTATION",
                    object_id=self._selected_run_id,
                    timestamp=now_utc,
                    reason=f"Added annotation: {annot_type} - {note}",
                )
            )
            self.txt_annot_note.clear()
            self._refresh_annotations_table(self._selected_run_id)
        except Exception as exc:
            QMessageBox.critical(self, "Annotation Error", f"Failed to persist annotation: {exc}")

    def _on_submit_clicked(self) -> None:
        name = self.txt_run_name.text().strip() or "Synthetic Run"
        operator = self.txt_operator.text().strip() or "Operator"
        seed = self.spin_seed.value()
        self.create_run_requested.emit(name, operator, seed)
