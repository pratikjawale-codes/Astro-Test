"""Automated acceptance test suite for Reports and Workflows.

Governing Specifications:
- Master Specification v2.0, Section 14 (Reporting, events, alarms and audit trail)
- REQ-SAFE-001 & REQ-SAFE-002: Strictly non-controlling; zero physical control outputs.
- Rebuild Exit Gate: "reports rebuild from archived inputs and workflow has no control outputs."
"""

import hashlib
import json
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest

from astro_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.report import ReportConfig, ReportManifest, ReportTemplateType
from astro_test.contracts.run import RunState, TestRunRecord
from astro_test.contracts.workflow import (
    ReviewStatusEnum,
    RunReviewRecord,
    WorkflowSequence,
    WorkflowStep,
    WorkflowStepStatus,
    WorkflowStepType,
)
from astro_test.reporting.pdf_generator import PDFReportGenerator
from astro_test.services.run_review_service import RunReviewService
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository
from astro_test.ui.telemetry_coordinator import TelemetryCoordinator
from astro_test.ui.views.reports_view import ReportsView
from astro_test.ui.views.test_runs_view import TestRunsView
from astro_test.ui.views.workflows_view import WorkflowsView
from astro_test.workflows.sequencer import (
    NonControllingSequencer,
    create_rocket_test_stand_sequence,
)


@pytest.fixture
def repo_with_test_run(tmp_path: Path):
    """Provides a fresh repository pre-seeded with a completed test run and measurement samples."""
    db_file = tmp_path / "reports_workflows_test.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_mgr)

    run_id = "RUN-PROPULSION-HOTFIRE-001"
    now_dt = datetime.now(timezone.utc)

    # Register Run
    test_run = TestRunRecord(
        run_id=run_id,
        name="Hot-Fire Propulsion Burn — Verification Test",
        operator="Pratik Jawale (Lead Test Director)",
        software_version="0.1.0",
        test_plan_version="TP-PROPULSION-2026-001",
        config_snapshot_json=json.dumps({"rules": [], "sample_rate": 100.0}),
        notes="Nominal 10-second static test burn.",
        is_synthetic=True,
    )
    repo.create_run(test_run)
    repo.update_run_status(run_id, RunState.COMPLETED, end_time=now_dt)

    # Register Channels
    synth_channels = get_default_synthetic_channels()
    ch1 = synth_channels["CH-001"]
    ch2 = synth_channels["CH-002"]
    repo.register_channels(run_id, [ch1, ch2])

    # Insert sample measurements
    recs = []
    base_t = now_dt - timedelta(seconds=10)
    for i in range(50):
        t = base_t + timedelta(milliseconds=i * 100)
        recs.append(MeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=i,
            source_timestamp=t,
            receive_timestamp=t,
            raw_value=4.5 + (i * 0.01),
            raw_unit="V",
            engineering_value=4500.0 + (i * 10.0),
            engineering_unit="kPa",
            quality_status=0,
            calibration_version="CAL-SYNTH-V1.0",
            acquisition_source="SIMULATOR_DETERMINISTIC",
        ))
        recs.append(MeasurementRecord(
            run_id=run_id,
            channel_id="CH-002",
            sensor_id="TT-SYNTH-01",
            sequence_number=i,
            source_timestamp=t,
            receive_timestamp=t,
            raw_value=0.5 + (i * 0.005),
            raw_unit="V",
            engineering_value=500.0 + (i * 5.0),
            engineering_unit="degC",
            quality_status=0,
            calibration_version="CAL-SYNTH-V1.0",
            acquisition_source="SIMULATOR_DETERMINISTIC",
        ))
    repo.insert_raw_measurements_batch(recs)
    repo.update_run_summary(run_id, total_samples=100, total_missing=0, total_duplicates=0, total_events=0)

    yield repo, run_id

    # Windows clean SQLite file closing
    repo.db.connection.close()


# ==============================================================================
# 1. Non-Controlling Safety Invariant Tests (REQ-SAFE-001, REQ-SAFE-002, Exit Gate)
# ==============================================================================

class TestSequencerSafetyInvariant:
    """Verifies that the workflow sequencer is strictly non-controlling with zero control outputs."""

    def test_has_control_outputs_is_false(self):
        seq = NonControllingSequencer()
        assert seq.has_control_outputs is False
        assert seq.sequence.has_control_outputs is False

    def test_workflow_sequence_rejects_control_outputs(self):
        """WorkflowSequence validator forbids has_control_outputs=True."""
        with pytest.raises(ValueError, match="NON-NEGOTIABLE SAFETY VIOLATION"):
            WorkflowSequence(
                name="Illegal Control Sequence",
                description="Testing rejection of actuator control",
                steps=[],
                has_control_outputs=True,  # Forbidden
            )

    def test_rejection_of_actuation_commands(self):
        """Calling any control or actuation method on sequencer raises immediate RuntimeError."""
        seq = NonControllingSequencer()

        with pytest.raises(RuntimeError, match="NON-NEGOTIABLE SAFETY VIOLATION"):
            seq.execute_command("VALVE_OPEN", target="LOX_MAIN")

        with pytest.raises(RuntimeError, match="Control method 'actuate' is forbidden"):
            seq.actuate("IGNITER_RELAY", state=True)

        with pytest.raises(RuntimeError, match="Control method 'trip_hardware' is forbidden"):
            seq.trip_hardware("FACILITY_ESTOP")


# ==============================================================================
# 2. Workflow Sequencer Step Progression & Audit Tests
# ==============================================================================

class TestWorkflowSequencerProgression:
    """Verifies step-by-step guidance, confirmation, skipping, and audit logging."""

    def test_standard_sequence_initialization(self):
        seq = create_rocket_test_stand_sequence(operator="Pratik Jawale")
        assert len(seq.steps) == 8
        assert seq.steps[0].step_id == "STEP-01-PRETEST-INSPECT"
        assert seq.steps[0].status == WorkflowStepStatus.PENDING
        assert seq.steps[0].is_critical is True
        assert seq.current_step_index == 0
        assert seq.is_completed is False

    def test_step_progression_and_progress_percentage(self, repo_with_test_run):
        repo, run_id = repo_with_test_run
        sequencer = NonControllingSequencer(repository=repo, run_id=run_id)

        assert sequencer.get_progress_percentage() == 0.0
        step1 = sequencer.get_current_step()
        assert step1 is not None
        assert step1.step_id == "STEP-01-PRETEST-INSPECT"

        # Advance Step 1
        updated1 = sequencer.advance_step(
            step_id="STEP-01-PRETEST-INSPECT",
            operator="Pratik Jawale",
            notes="Pad perimeter secured and nitrogen pressure nominal at 200 bar.",
        )
        assert updated1.status == WorkflowStepStatus.COMPLETED
        assert updated1.completed_by == "Pratik Jawale"
        assert updated1.completed_at_utc is not None
        assert sequencer.get_progress_percentage() == 12.5  # 1/8

        # Current step is now Step 2
        step2 = sequencer.get_current_step()
        assert step2 is not None
        assert step2.step_id == "STEP-02-TEDS-METROLOGY"

        # Verify audit log in SQLite repository
        audits = repo.get_audit_logs()
        step1_audit = next((a for a in audits if a.object_id == "STEP-01-PRETEST-INSPECT"), None)
        assert step1_audit is not None
        assert step1_audit.action == "WORKFLOW_STEP_COMPLETED"
        assert "Pad perimeter secured" in step1_audit.reason

        # Verify run annotation created in repository
        annots = repo.get_annotations_for_run(run_id)
        assert len(annots) >= 1
        assert "Pad perimeter secured" in annots[-1].note

    def test_skip_optional_step(self, repo_with_test_run):
        repo, run_id = repo_with_test_run
        sequencer = NonControllingSequencer(repository=repo, run_id=run_id)

        # Step 6 (Post-Test Inspection) is optional (is_critical=False)
        step6 = next(s for s in sequencer.sequence.steps if s.step_id == "STEP-06-POSTTEST-INSPECT")
        assert step6.is_critical is False

        updated_skip = sequencer.skip_step(
            step_id="STEP-06-POSTTEST-INSPECT",
            operator="Test Operator",
            reason="Night test; visual post-fire inspection deferred to daylight crew.",
        )
        assert updated_skip.status == WorkflowStepStatus.SKIPPED
        assert "SKIPPED" in updated_skip.operator_notes

        # Attempting to skip a critical step raises ValueError
        with pytest.raises(ValueError, match="Cannot skip critical workflow step"):
            sequencer.skip_step("STEP-01-PRETEST-INSPECT", operator="Operator", reason="Rushing test")

    def test_full_sequence_completion(self):
        sequencer = NonControllingSequencer()
        for s in list(sequencer.sequence.steps):
            if s.is_critical:
                sequencer.advance_step(s.step_id, operator="Lead Director", notes="Confirmed nominal.")
            else:
                sequencer.skip_step(s.step_id, operator="Lead Director", reason="Waived.")

        assert sequencer.get_progress_percentage() == 100.0
        assert sequencer.sequence.is_completed is True
        assert sequencer.get_current_step() is None


# ==============================================================================
# 3. Run Review & Post-Run Sign-Off Service Tests
# ==============================================================================

class TestRunReviewService:
    """Verifies formal analytical review, quality assessment, and cryptographic binding."""

    def test_review_run_and_persistence(self, repo_with_test_run):
        repo, run_id = repo_with_test_run
        rev_svc = RunReviewService(repository=repo)

        # Initial review lookup is None
        assert rev_svc.get_run_review(run_id) is None

        # Execute review sign-off
        review_record = rev_svc.review_run(
            run_id=run_id,
            review_status=ReviewStatusEnum.ACCEPTED,
            reviewer="Dr. Vikram Sarabhai",
            review_notes="Chamber pressure oscillations within 1.2% RMS limit. Test objectives 100% satisfied.",
            quality_rating="NOMINAL",
        )

        assert isinstance(review_record, RunReviewRecord)
        assert review_record.run_id == run_id
        assert review_record.review_status == ReviewStatusEnum.ACCEPTED
        assert review_record.reviewer == "Dr. Vikram Sarabhai"
        assert len(review_record.signoff_evidence_sha256) == 64

        # Query review back from service
        retrieved = rev_svc.get_run_review(run_id)
        assert retrieved is not None
        assert retrieved.review_status == ReviewStatusEnum.ACCEPTED
        assert retrieved.signoff_evidence_sha256 == review_record.signoff_evidence_sha256

        # Check repository audit log
        audits = repo.get_audit_logs()
        rev_audit = next((a for a in audits if a.action == "RUN_REVIEW_SIGNOFF" and a.object_id == run_id), None)
        assert rev_audit is not None
        assert "ACCEPTED" in rev_audit.reason

    def test_summarize_run_for_review(self, repo_with_test_run):
        repo, run_id = repo_with_test_run
        rev_svc = RunReviewService(repository=repo)

        summary = rev_svc.summarize_run_for_review(run_id)
        assert summary["run_id"] == run_id
        assert summary["status"] == "COMPLETED"
        assert summary["total_samples"] == 100
        assert summary["is_degraded"] is False
        assert summary["existing_review"] is None


# ==============================================================================
# 4. Report Rebuild from Archived Inputs Tests
# ==============================================================================

class TestReportRebuildExitGate:
    """Verifies the Exit Gate: 'reports rebuild from archived inputs'."""

    def test_generate_and_rebuild_report(self, repo_with_test_run, tmp_path: Path):
        repo, run_id = repo_with_test_run
        generator = PDFReportGenerator(repository=repo)

        # 1. Sign off on the run first
        rev_svc = RunReviewService(repository=repo)
        rev_svc.review_run(
            run_id=run_id,
            review_status=ReviewStatusEnum.ACCEPTED,
            reviewer="Pratik Jawale",
            review_notes="Telemetry verified against pressure safety envelope. All channels nominal.",
        )

        # 2. Generate original report
        out_pdf = tmp_path / "original_report.pdf"
        fixed_time = datetime(2026, 11, 22, 10, 0, 0, tzinfo=timezone.utc)
        cfg = ReportConfig(
            run_id=run_id,
            template_type=ReportTemplateType.DETAILED_ENGINEERING,
            operator="Pratik Jawale",
            title="ASTRO-TEST Rebuild Verification Report",
            include_plots=True,
            generation_timestamp=fixed_time,
            output_path=out_pdf,
        )
        orig_manifest = generator.generate_report(run_id, cfg)
        assert out_pdf.exists()
        assert orig_manifest.file_size_bytes > 0
        assert orig_manifest.sha256_checksum == hashlib.sha256(out_pdf.read_bytes()).hexdigest()

        # 3. Execute Exit Gate Rebuild
        rebuilt_pdf, is_verified = generator.rebuild_report_from_manifest(
            orig_manifest,
            output_path=tmp_path / "rebuilt_report.pdf",
        )
        assert rebuilt_pdf.exists()
        assert is_verified is True
        assert rebuilt_pdf.stat().st_size > 0

        # Check that rebuild audit entry was recorded
        audits = repo.get_audit_logs()
        rebuild_audit = next((a for a in audits if a.action == "REBUILD_REPORT_PDF"), None)
        assert rebuild_audit is not None
        assert "Rebuilt report from archived inputs" in rebuild_audit.reason

    def test_rebuild_report_by_id(self, repo_with_test_run, tmp_path: Path):
        repo, run_id = repo_with_test_run
        generator = PDFReportGenerator(repository=repo)

        cfg = ReportConfig(
            run_id=run_id,
            template_type=ReportTemplateType.EXECUTIVE,
            operator="Test Operator",
            output_path=tmp_path / "exec_report.pdf",
        )
        manifest = generator.generate_report(run_id, cfg)

        # Rebuild using report_id
        rebuilt_path, verified = generator.rebuild_report_by_id(
            manifest.report_id,
            output_path=tmp_path / "rebuilt_exec.pdf",
        )
        assert rebuilt_path.exists()
        assert verified is True


# ==============================================================================
# 5. UI Integration Tests
# ==============================================================================

class TestUIWorkflowsReportsIntegration:
    """Verifies WorkflowsView, TestRunsView tabs, and ReportsView rebuild button."""

    def test_workflows_view_ui(self, qtbot, repo_with_test_run):
        repo, run_id = repo_with_test_run
        coord = TelemetryCoordinator(db_path=":memory:")
        try:
            coord.repository = repo

            view = WorkflowsView(coordinator=coord)
            qtbot.addWidget(view)

            # Verify step table rendered with 8 rocket checklist steps
            assert view.tbl_steps.rowCount() == 8
            assert "STEP-01" in view.tbl_steps.item(0, 0).text() or "STEP-01" in view.lbl_active_step_title.text()
            assert view.progress_bar.value() == 0

            # Confirm step
            view.txt_step_notes.setText("Pre-test inspection complete.")
            view.btn_confirm_step.click()

            # Step 1 should now be COMPLETED
            assert view.tbl_steps.item(0, 3).text() == "COMPLETED"
            assert view.progress_bar.value() > 0
        finally:
            coord.close()

    def test_test_runs_view_tabs_and_coordinator(self, qtbot, repo_with_test_run):
        repo, run_id = repo_with_test_run
        coord = TelemetryCoordinator(db_path=":memory:")
        try:
            coord.repository = repo

            view = TestRunsView(repository=repo, coordinator=coord)
            qtbot.addWidget(view)

            # Verify workflows_view is instantiated as child
            assert hasattr(view, "workflows_view")
            assert view.workflows_view is not None
            assert view.tbl_annotations is not None
        finally:
            coord.close()

    def test_reports_view_rebuild_button(self, qtbot, repo_with_test_run, tmp_path: Path):
        repo, run_id = repo_with_test_run
        coord = TelemetryCoordinator(db_path=":memory:")
        try:
            coord.repository = repo

            # Generate a sample report in repo
            gen = PDFReportGenerator(repository=repo)
            manifest = gen.generate_report(
                run_id,
                ReportConfig(run_id=run_id, output_path=tmp_path / "test_rep.pdf"),
            )

            r_view = ReportsView()
            r_view._suppress_dialogs_for_test = True
            r_view.set_coordinator(coord)
            qtbot.addWidget(r_view)

            # Verify history table contains the report and actions cell
            assert r_view.tbl_history.rowCount() >= 1
            actions_widget = r_view.tbl_history.cellWidget(0, 5)
            assert actions_widget is not None

            # Rebuild report via view
            r_view._rebuild_report(manifest)
            assert "Rebuild completed" in r_view.lbl_status.text()
        finally:
            coord.close()
