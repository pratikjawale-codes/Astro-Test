"""Operational Workflows and Non-Controlling Test Sequencer View (Stage 11).

Governing Specifications:
- Master Specification v2.0, Section 14 (Reporting, events, alarms and audit trail)
- Master Specification v2.0, Page 18 (Stage 11: Reports and workflows)
- REQ-SAFE-001 & REQ-SAFE-002: Strictly non-controlling; zero physical control outputs.
- Exit Gate: "reports rebuild from archived inputs and workflow has no control outputs."
"""

import logging
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from astro_test.contracts.workflow import (
    ReviewStatusEnum,
    RunReviewRecord,
    WorkflowSequence,
    WorkflowStep,
    WorkflowStepStatus,
)
from astro_test.workflows.sequencer import NonControllingSequencer, create_rocket_test_stand_sequence

logger = logging.getLogger("astro_test.ui.workflows_view")


class WorkflowsView(QWidget):
    """
    Operational Workflows View providing non-controlling procedure guidance,
    step-by-step checklist execution, and post-run engineering sign-off.
    """
    __test__ = False  # Prevent pytest collection

    step_completed = Signal(object)  # WorkflowStep
    run_reviewed = Signal(object)    # RunReviewRecord

    def __init__(self, coordinator=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.coordinator = coordinator
        self.sequencer = NonControllingSequencer(
            repository=coordinator.repository if coordinator else None
        )
        self._build_ui()
        self.refresh_ui()

    def set_coordinator(self, coordinator) -> None:
        """Binds the active telemetry coordinator and repository."""
        self.coordinator = coordinator
        if coordinator and hasattr(coordinator, "repository"):
            self.sequencer.repository = coordinator.repository
        self.refresh_runs_list()
        self.refresh_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        # 1. Non-Negotiable Safety Header Banner
        safety_banner = QFrame()
        safety_banner.setStyleSheet("""
            QFrame {
                background-color: #111111;
                border: 1px solid rgba(242, 242, 242, 0.18);
                border-left: 3px solid #ffb829;
                border-radius: 1px;
                padding: 10px;
            }
        """)
        sb_layout = QVBoxLayout(safety_banner)
        sb_layout.setContentsMargins(8, 4, 8, 4)
        sb_layout.setSpacing(2)

        title = QLabel("OPERATIONAL WORKFLOW SEQUENCER & HUMAN PROCEDURE GUIDANCE")
        title.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 13px; letter-spacing: 0.8px;")
        sb_layout.addWidget(title)

        subtitle = QLabel(
            "SAFETY INVARIANT (REQ-SAFE-001): Strictly non-controlling guidance. "
            "Sequencer assists test stand checklists and analytical review. ZERO hardware control outputs."
        )
        subtitle.setStyleSheet("color: #898989; font-size: 11px;")
        sb_layout.addWidget(subtitle)
        layout.addWidget(safety_banner)

        # Splitter: Left = Active Sequence Steps; Right = Run Review & Sign-Off
        splitter = QSplitter(Qt.Horizontal)

        # Left Column: Step Sequencer Card
        seq_card = QFrame()
        seq_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        seq_layout = QVBoxLayout(seq_card)
        seq_layout.setSpacing(10)

        # Progress bar header
        prog_header = QHBoxLayout()
        self.lbl_seq_title = QLabel(self.sequencer.sequence.name)
        self.lbl_seq_title.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 12px; letter-spacing: 0.5px;")
        prog_header.addWidget(self.lbl_seq_title)
        prog_header.addStretch()

        self.lbl_progress = QLabel("0% Complete")
        self.lbl_progress.setStyleSheet("color: #ffb829; font-weight: 700; font-size: 11px; font-family: 'Geist Mono', monospace;")
        prog_header.addWidget(self.lbl_progress)
        seq_layout.addLayout(prog_header)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setStyleSheet("""
            QProgressBar { background-color: #060709; border-radius: 1px; border: 1px solid rgba(242, 242, 242, 0.15); }
            QProgressBar::chunk { background-color: #ffb829; border-radius: 1px; }
        """)
        seq_layout.addWidget(self.progress_bar)

        # Steps Table
        self.tbl_steps = QTableWidget(0, 5)
        self.tbl_steps.setHorizontalHeaderLabels(["Step", "Procedure Title", "Type", "Status", "Completed By"])
        self.tbl_steps.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl_steps.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tbl_steps.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tbl_steps.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.tbl_steps.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.tbl_steps.setStyleSheet("""
            QTableWidget {
                background-color: #060709; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px;
                gridline-color: rgba(242, 242, 242, 0.10); color: #ededed; font-size: 11px;
            }
            QHeaderView::section {
                background-color: #111111; color: #898989; padding: 6px; font-weight: 700; border: none; border-bottom: 1px solid rgba(242, 242, 242, 0.15);
            }
        """)
        seq_layout.addWidget(self.tbl_steps, 1)

        # Active Step Action Box
        action_box = QFrame()
        action_box.setStyleSheet("background-color: #0d0d0d; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 10px;")
        act_layout = QVBoxLayout(action_box)
        act_layout.setSpacing(6)

        self.lbl_active_step_title = QLabel("ACTIVE STEP: None")
        self.lbl_active_step_title.setStyleSheet("color: #ffb829; font-weight: 700; font-size: 12px; letter-spacing: 0.5px;")
        act_layout.addWidget(self.lbl_active_step_title)

        self.lbl_active_step_desc = QLabel("Instructions will appear here.")
        self.lbl_active_step_desc.setWordWrap(True)
        self.lbl_active_step_desc.setStyleSheet("color: #ededed; font-size: 11px;")
        act_layout.addWidget(self.lbl_active_step_desc)

        notes_row = QHBoxLayout()
        notes_lbl = QLabel("Notes / Obs:")
        notes_lbl.setStyleSheet("color: #898989; font-size: 11px;")
        notes_row.addWidget(notes_lbl)

        self.txt_step_notes = QLineEdit()
        self.txt_step_notes.setPlaceholderText("Enter operator observation or inspection notes...")
        self.txt_step_notes.setStyleSheet("background-color: #060709; color: #ffffff; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px; font-size: 11px;")
        notes_row.addWidget(self.txt_step_notes, 1)
        act_layout.addLayout(notes_row)

        btn_row = QHBoxLayout()
        self.btn_confirm_step = QPushButton("CONFIRM & COMPLETE STEP +")
        self.btn_confirm_step.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #020203; font-weight: 700; font-size: 11px;
                padding: 6px 14px; border: 1px solid #ffb829; border-radius: 1px; letter-spacing: 0.4px;
            }
            QPushButton:hover { background-color: #e5a420; border-color: #ffffff; }
            QPushButton:disabled { background-color: rgba(255, 255, 255, 0.05); border: 1px solid rgba(242, 242, 242, 0.10); color: #5e5e5e; }
        """)
        self.btn_confirm_step.clicked.connect(self._on_confirm_step_clicked)
        btn_row.addWidget(self.btn_confirm_step)

        self.btn_skip_step = QPushButton("SKIP STEP +")
        self.btn_skip_step.setStyleSheet("""
            QPushButton {
                background-color: rgba(227, 227, 227, 0.05); color: #ededed; font-weight: 600; font-size: 11px;
                padding: 6px 12px; border: 1px solid rgba(242, 242, 242, 0.25); border-radius: 1px;
            }
            QPushButton:hover { background-color: rgba(255, 255, 255, 0.12); border-color: #ffffff; color: #ffffff; }
        """)
        self.btn_skip_step.clicked.connect(self._on_skip_step_clicked)
        btn_row.addWidget(self.btn_skip_step)

        self.btn_reset_seq = QPushButton("RESET WORKFLOW +")
        self.btn_reset_seq.setStyleSheet("""
            QPushButton {
                background-color: rgba(220, 38, 38, 0.08); color: #f87171; font-size: 11px;
                padding: 6px 10px; border: 1px solid #dc2626; border-radius: 1px;
            }
            QPushButton:hover { background-color: #dc2626; color: white; }
        """)
        self.btn_reset_seq.clicked.connect(self._on_reset_clicked)
        btn_row.addWidget(self.btn_reset_seq)

        btn_row.addStretch()
        act_layout.addLayout(btn_row)
        seq_layout.addWidget(action_box)

        splitter.addWidget(seq_card)

        # Right Column: Post-Run Review & Sign-Off Card
        rev_card = QFrame()
        rev_card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 12px;")
        rev_layout = QVBoxLayout(rev_card)
        rev_layout.setSpacing(10)

        rev_title = QLabel("POST-RUN ANALYTICAL REVIEW & SIGN-OFF (STAGE 11)")
        rev_title.setStyleSheet("color: #ffffff; font-weight: 700; font-size: 12px; letter-spacing: 0.8px;")
        rev_layout.addWidget(rev_title)

        # Select Run
        run_row = QHBoxLayout()
        run_lbl = QLabel("Target Run:")
        run_lbl.setStyleSheet("color: #898989; font-size: 11px; min-width: 80px;")
        run_row.addWidget(run_lbl)

        self.cb_review_run = QComboBox()
        self.cb_review_run.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px; font-weight: 600;")
        self.cb_review_run.currentIndexChanged.connect(self._on_review_run_changed)
        run_row.addWidget(self.cb_review_run, 1)
        rev_layout.addLayout(run_row)

        # Reviewer Name
        rev_name_row = QHBoxLayout()
        rev_name_lbl = QLabel("Lead Reviewer:")
        rev_name_lbl.setStyleSheet("color: #898989; font-size: 11px; min-width: 80px;")
        rev_name_row.addWidget(rev_name_lbl)

        self.txt_reviewer_name = QLineEdit("Lead Test Director")
        self.txt_reviewer_name.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px; font-weight: 600;")
        rev_name_row.addWidget(self.txt_reviewer_name, 1)
        rev_layout.addLayout(rev_name_row)

        # Review Verdict
        verdict_row = QHBoxLayout()
        verdict_lbl = QLabel("Sign-off Status:")
        verdict_lbl.setStyleSheet("color: #898989; font-size: 11px; min-width: 80px;")
        verdict_row.addWidget(verdict_lbl)

        self.cb_review_status = QComboBox()
        self.cb_review_status.addItems(["ACCEPTED", "REJECTED", "FLAGGED_FOR_RETEST", "PRELIMINARY"])
        self.cb_review_status.setStyleSheet("background-color: #0d0d0d; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.18); border-radius: 1px; padding: 4px 8px; font-weight: 600;")
        verdict_row.addWidget(self.cb_review_status, 1)
        rev_layout.addLayout(verdict_row)

        # Review Commentary Text Box
        comm_lbl = QLabel("Engineering Review Findings & Commentary:")
        comm_lbl.setStyleSheet("color: #898989; font-size: 11px;")
        rev_layout.addWidget(comm_lbl)

        self.txt_review_comments = QTextEdit()
        self.txt_review_comments.setPlaceholderText(
            "Document analytical assessment of telemetry, peak thrust, pressure oscillation, "
            "sensor integrity, or reason for retest flag..."
        )
        self.txt_review_comments.setStyleSheet("background-color: #060709; color: #ededed; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; padding: 6px; font-family: 'Geist Mono', monospace; font-size: 11px;")
        rev_layout.addWidget(self.txt_review_comments, 1)

        # Sign-Off Button
        self.btn_signoff = QPushButton("COMMIT FORMAL SIGN-OFF +")
        self.btn_signoff.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #020203; font-weight: 700; font-size: 12px;
                padding: 8px 16px; border: 1px solid #ffb829; border-radius: 1px; letter-spacing: 0.5px;
            }
            QPushButton:hover { background-color: #e5a420; border-color: #ffffff; }
        """)
        self.btn_signoff.clicked.connect(self._on_signoff_clicked)
        rev_layout.addWidget(self.btn_signoff)

        # Existing Sign-Off Status Display Box
        self.lbl_review_status = QLabel("No review record on file for selected run.")
        self.lbl_review_status.setStyleSheet("color: #898989; font-size: 11px; font-style: italic; font-family: 'Geist Mono', monospace;")
        rev_layout.addWidget(self.lbl_review_status)
        rev_layout.addWidget(self.lbl_review_status)

        splitter.addWidget(rev_card)
        splitter.setSizes([600, 400])
        layout.addWidget(splitter, 1)

    def refresh_runs_list(self) -> None:
        """Populates test run selection dropdown from repository."""
        if not self.coordinator or not self.coordinator.repository:
            return
        self.cb_review_run.blockSignals(True)
        self.cb_review_run.clear()
        try:
            runs = self.coordinator.repository.list_runs()
            for r in runs:
                self.cb_review_run.addItem(f"{r['name']} ({r['run_id']})", r["run_id"])
        except Exception as exc:
            logger.warning("Could not list runs: %s", exc)
        self.cb_review_run.blockSignals(False)
        if self.cb_review_run.count() > 0:
            self._on_review_run_changed(0)

    def refresh_ui(self) -> None:
        """Refreshes step table and active step card from sequencer state."""
        seq = self.sequencer.sequence
        self.lbl_seq_title.setText(seq.name)

        progress = self.sequencer.get_progress_percentage()
        self.progress_bar.setValue(int(progress))
        self.lbl_progress.setText(f"{progress:.1f}% Complete")

        self.tbl_steps.setRowCount(len(seq.steps))
        for i, step in enumerate(seq.steps):
            it_num = QTableWidgetItem(f"#{step.step_number} ({step.step_id})")
            it_num.setTextAlignment(Qt.AlignCenter)
            self.tbl_steps.setItem(i, 0, it_num)

            it_title = QTableWidgetItem(step.title)
            if step.is_critical:
                it_title.setText(f"★ {step.title}")
            self.tbl_steps.setItem(i, 1, it_title)

            it_type = QTableWidgetItem(step.step_type.value)
            it_type.setTextAlignment(Qt.AlignCenter)
            self.tbl_steps.setItem(i, 2, it_type)

            it_status = QTableWidgetItem(step.status.value)
            it_status.setTextAlignment(Qt.AlignCenter)
            if step.status == WorkflowStepStatus.COMPLETED:
                it_status.setForeground(Qt.green)
            elif step.status == WorkflowStepStatus.SKIPPED:
                it_status.setForeground(Qt.yellow)
            elif i == seq.current_step_index and not seq.is_completed:
                it_status.setText("ACTIVE")
                it_status.setForeground(Qt.cyan)
            self.tbl_steps.setItem(i, 3, it_status)

            by_str = step.completed_by or "-"
            it_by = QTableWidgetItem(by_str)
            it_by.setTextAlignment(Qt.AlignCenter)
            self.tbl_steps.setItem(i, 4, it_by)

        # Active step display
        curr = self.sequencer.get_current_step()
        if curr and not seq.is_completed:
            self.lbl_active_step_title.setText(f"ACTIVE STEP #{curr.step_number} [{curr.step_id}]: {curr.title}")
            self.lbl_active_step_desc.setText(curr.description)
            self.btn_confirm_step.setEnabled(True)
            self.btn_skip_step.setEnabled(not curr.is_critical)
        else:
            self.lbl_active_step_title.setText("ALL WORKFLOW STEPS COMPLETED")
            self.lbl_active_step_desc.setText("All procedure checklist items have been satisfied.")
            self.btn_confirm_step.setEnabled(False)
            self.btn_skip_step.setEnabled(False)

    def _on_confirm_step_clicked(self) -> None:
        curr = self.sequencer.get_current_step()
        if not curr:
            return
        operator = self.txt_reviewer_name.text().strip() or "Test Operator"
        notes = self.txt_step_notes.text().strip()
        updated = self.sequencer.advance_step(curr.step_id, operator=operator, notes=notes)
        self.txt_step_notes.clear()
        self.refresh_ui()
        self.step_completed.emit(updated)

    def _on_skip_step_clicked(self) -> None:
        curr = self.sequencer.get_current_step()
        if not curr:
            return
        operator = self.txt_reviewer_name.text().strip() or "Test Operator"
        reason = self.txt_step_notes.text().strip() or "Operator discretion"
        try:
            updated = self.sequencer.skip_step(curr.step_id, operator=operator, reason=reason)
            self.txt_step_notes.clear()
            self.refresh_ui()
            self.step_completed.emit(updated)
        except ValueError as err:
            QMessageBox.warning(self, "Cannot Skip Step", str(err))

    def _on_reset_clicked(self) -> None:
        self.sequencer.reset()
        self.refresh_ui()

    def _on_review_run_changed(self, index: int) -> None:
        run_id = self.cb_review_run.currentData()
        if not run_id or not self.coordinator:
            return
        rev = self.coordinator.get_run_review(run_id)
        if rev:
            self.cb_review_status.setCurrentText(rev.review_status.value)
            self.txt_reviewer_name.setText(rev.reviewer)
            self.txt_review_comments.setText(rev.review_notes)
            self.lbl_review_status.setText(
                f"Signed off as {rev.review_status.value} by {rev.reviewer} on {rev.reviewed_at_utc[:19]} (SHA: {rev.signoff_evidence_sha256[:12]})"
            )
            self.lbl_review_status.setStyleSheet("color: #10b981; font-weight: 600; font-size: 11px;")
        else:
            self.txt_review_comments.clear()
            self.lbl_review_status.setText("No sign-off record on file for selected run.")
            self.lbl_review_status.setStyleSheet("color: #94a3b8; font-size: 11px; font-style: italic;")

    def _on_signoff_clicked(self) -> None:
        run_id = self.cb_review_run.currentData()
        if not run_id:
            QMessageBox.warning(self, "No Run Selected", "Please select a test run to review.")
            return

        reviewer = self.txt_reviewer_name.text().strip() or "Lead Test Director"
        status_val = self.cb_review_status.currentText()
        notes = self.txt_review_comments.toPlainText().strip()
        if not notes:
            QMessageBox.warning(self, "Missing Commentary", "Please provide engineering review findings or notes.")
            return

        if self.coordinator:
            rev = self.coordinator.review_run(
                run_id=run_id,
                review_status=status_val,
                reviewer=reviewer,
                review_notes=notes,
            )
            self._on_review_run_changed(self.cb_review_run.currentIndex())
            self.run_reviewed.emit(rev)
            QMessageBox.information(
                self,
                "Sign-off Recorded",
                f"Formal engineering sign-off ({status_val}) was committed to the audit log for run '{run_id}'.",
            )
