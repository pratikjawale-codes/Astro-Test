"""Non-controlling test sequence and operational workflow guidance engine (Stage 11).

Governing Specifications:
- Master Specification v2.0, Section 14 (Reporting, events, alarms and audit trail)
- Master Specification v2.0, Page 18 (Stage 11: Reports and workflows)
- REQ-SAFE-001 & REQ-SAFE-002: Strictly non-controlling; zero actuation or physical equipment control authority.
- Exit Gate: "reports rebuild from archived inputs and workflow has no control outputs."

Implements:
- NonControllingSequencer: Step-by-step guidance engine for rocket test stand operators.
- create_rocket_test_stand_sequence: Standard standardized test checklist template.
"""

import logging
from datetime import datetime, timezone
from typing import Any

from astro_test.contracts.annotation import RunAnnotation
from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.workflow import (
    WorkflowSequence,
    WorkflowStep,
    WorkflowStepStatus,
    WorkflowStepType,
)
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.workflows.sequencer")


def create_rocket_test_stand_sequence(
    sequence_name: str = "Rocket Engine Hot-Fire & Static Test Procedure",
    operator: str = "Test Operator",
    run_id: str | None = None,
) -> WorkflowSequence:
    """
    Standard pre-configured operational workflow sequence for rocket test stands.
    Guides engineers through pre-test checks, telemetry verification, passive acquisition,
    post-test observations, sign-off, and report generation.
    """
    steps = [
        WorkflowStep(
            step_id="STEP-01-PRETEST-INSPECT",
            step_number=1,
            title="Pre-Test Facility & Pad Physical Inspection",
            description=(
                "Physically inspect test cell, blast barricades, and verify personnel clear of exclusion zone. "
                "Confirm nitrogen purge pressures and ensure physical abort lines are armed on certified facility panel."
            ),
            step_type=WorkflowStepType.CHECKLIST_ITEM,
            is_critical=True,
            requires_operator_signoff=True,
        ),
        WorkflowStep(
            step_id="STEP-02-TEDS-METROLOGY",
            step_number=2,
            title="Sensor TEDS & Calibration Expiration Verification",
            description=(
                "Query IEEE 1451.4 TEDS smart transducers on all active C Series channels. "
                "Verify metrology calibration certificates are accredited and non-expired (SEN-04)."
            ),
            step_type=WorkflowStepType.METROLOGY_AUDIT,
            is_critical=True,
            requires_operator_signoff=True,
        ),
        WorkflowStep(
            step_id="STEP-03-PTP-TSN-SYNC",
            step_number=3,
            title="IEEE 802.1AS TSN Timebase Clock Lock Check",
            description=(
                "Verify NI cDAQ-9189 network chassis has achieved PTP clock lock with Grandmaster. "
                "Confirm phase offset is within IEEE 802.1AS tolerance (< 1 µs) and skew < 50 ppm (REQ-TIME-001)."
            ),
            step_type=WorkflowStepType.TIMING_SYNC_VERIFICATION,
            is_critical=True,
            requires_operator_signoff=True,
        ),
        WorkflowStep(
            step_id="STEP-04-ARM-PIPELINE",
            step_number=4,
            title="Arm Ingestion Pipeline & Background Storage Worker",
            description=(
                "Verify SQLite WAL database connection, pre-allocate circular ring buffer, "
                "and transition acquisition state machine to ARMED mode."
            ),
            step_type=WorkflowStepType.OPERATOR_CONFIRMATION,
            is_critical=True,
            requires_operator_signoff=True,
        ),
        WorkflowStep(
            step_id="STEP-05-ACQUIRE-TELEMETRY",
            step_number=5,
            title="Acquire & Passively Monitor Test Telemetry",
            description=(
                "Begin telemetry recording. Monitor live pressure, thrust, and thermal channels. "
                "Evaluate advisory alarm conditions and verify zero backpressure drops."
            ),
            step_type=WorkflowStepType.TELEMETRY_VERIFICATION,
            is_critical=True,
            requires_operator_signoff=True,
        ),
        WorkflowStep(
            step_id="STEP-06-POSTTEST-INSPECT",
            step_number=6,
            title="Post-Test Inspection & Operational Annotations",
            description=(
                "Perform visual inspection of test article post-firing. "
                "Record qualitative observations, flame trench conditions, nozzle erosion, or leak checks."
            ),
            step_type=WorkflowStepType.ANNOTATION_ENTRY,
            is_critical=False,
            requires_operator_signoff=True,
        ),
        WorkflowStep(
            step_id="STEP-07-ANALYTICAL-REVIEW",
            step_number=7,
            title="Post-Run Analytical Review & Engineering Sign-Off",
            description=(
                "Inspect total samples acquired, data quality flags, dropout intervals, and active alarm events. "
                "Record engineering sign-off decision (ACCEPTED, REJECTED, or FLAGGED)."
            ),
            step_type=WorkflowStepType.OPERATOR_CONFIRMATION,
            is_critical=True,
            requires_operator_signoff=True,
        ),
        WorkflowStep(
            step_id="STEP-08-GENERATE-REPORT",
            step_number=8,
            title="Rebuild & Archive Publication-Ready PDF Report",
            description=(
                "Compile cryptographic SHA-256 PDF engineering report and export synchronized "
                "MDF4 / Parquet telemetry archive bundle with immutable audit trail."
            ),
            step_type=WorkflowStepType.REPORT_GENERATION,
            is_critical=True,
            requires_operator_signoff=True,
        ),
    ]

    return WorkflowSequence(
        name=sequence_name,
        description="Comprehensive operational guidance for rocket propulsion and pressure vessel testing.",
        test_plan_reference="TP-PROPULSION-2026-001",
        steps=steps,
        operator=operator,
        has_control_outputs=False,
    )


class NonControllingSequencer:
    """
    Non-controlling operational workflow sequencer (Stage 11).
    Provides step-by-step human procedure guidance with explicit audit logging.
    Enforces REQ-SAFE-001 & REQ-SAFE-002: Strictly zero physical control outputs.
    """

    def __init__(
        self,
        sequence: WorkflowSequence | None = None,
        repository: TelemetryRepository | None = None,
        run_id: str | None = None,
    ) -> None:
        self.sequence = sequence or create_rocket_test_stand_sequence()
        self.repository = repository
        self.run_id = run_id

    @property
    def has_control_outputs(self) -> bool:
        """
        Stage 11 Exit Gate Invariant: Workflow sequencer has zero control outputs.
        Guarantees that no actuator, valve, relay, or motor control authority exists.
        """
        return False

    def execute_command(self, *args: Any, **kwargs: Any) -> None:
        """
        Strict non-negotiable rejection of any attempted actuation command (REQ-SAFE-001).
        """
        raise RuntimeError(
            "NON-NEGOTIABLE SAFETY VIOLATION: NonControllingSequencer has NO control outputs and cannot command hardware (REQ-SAFE-001, REQ-SAFE-002)."
        )

    def __getattr__(self, name: str) -> Any:
        prohibited_terms = ("actuate", "trip", "abort", "shutdown", "relay", "write", "command", "control")
        if any(term in name.lower() for term in prohibited_terms):
            raise RuntimeError(
                f"NON-NEGOTIABLE SAFETY VIOLATION: Control method '{name}' is forbidden (REQ-SAFE-001, REQ-SAFE-002)."
            )
        raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")

    def get_current_step(self) -> WorkflowStep | None:
        """Returns the currently active workflow guidance step."""
        if self.sequence.is_completed:
            return None
        if 0 <= self.sequence.current_step_index < len(self.sequence.steps):
            return self.sequence.steps[self.sequence.current_step_index]
        return None

    def get_progress_percentage(self) -> float:
        """Calculates workflow completion percentage (0.0% to 100.0%)."""
        if not self.sequence.steps:
            return 100.0
        completed = sum(1 for s in self.sequence.steps if s.status in (WorkflowStepStatus.COMPLETED, WorkflowStepStatus.SKIPPED))
        return round((completed / len(self.sequence.steps)) * 100.0, 1)

    def advance_step(
        self,
        step_id: str,
        operator: str,
        notes: str = "",
        observed_value: float | None = None,
    ) -> WorkflowStep:
        """
        Advances an active workflow step to COMPLETED status upon human operator confirmation.
        Logs an immutable audit event and creates a run annotation if notes are provided.
        """
        curr = self.get_current_step()
        if curr is None or curr.step_id != step_id:
            # Locate step by ID
            matching_idx = next((i for i, s in enumerate(self.sequence.steps) if s.step_id == step_id), None)
            if matching_idx is None:
                raise ValueError(f"Step ID '{step_id}' not found in active workflow sequence.")
            target_idx = matching_idx
        else:
            target_idx = self.sequence.current_step_index

        step = self.sequence.steps[target_idx]
        now_iso = datetime.now(timezone.utc).isoformat()

        # Create updated step
        updated_step = WorkflowStep(
            step_id=step.step_id,
            step_number=step.step_number,
            title=step.title,
            description=step.description,
            step_type=step.step_type,
            status=WorkflowStepStatus.COMPLETED,
            requires_operator_signoff=step.requires_operator_signoff,
            completed_by=operator,
            completed_at_utc=now_iso,
            operator_notes=notes or step.operator_notes,
            verification_channel_id=step.verification_channel_id,
            verification_condition=step.verification_condition,
            observed_value=observed_value if observed_value is not None else step.observed_value,
            is_critical=step.is_critical,
        )

        new_steps = list(self.sequence.steps)
        new_steps[target_idx] = updated_step

        # Move to next step if advancing current step
        next_idx = target_idx + 1 if target_idx == self.sequence.current_step_index else self.sequence.current_step_index
        all_done = next_idx >= len(new_steps)

        self.sequence = WorkflowSequence(
            sequence_id=self.sequence.sequence_id,
            name=self.sequence.name,
            description=self.sequence.description,
            test_plan_reference=self.sequence.test_plan_reference,
            steps=new_steps,
            current_step_index=min(next_idx, len(new_steps) - 1),
            created_at_utc=self.sequence.created_at_utc,
            completed_at_utc=now_iso if all_done else None,
            is_completed=all_done,
            operator=operator,
            has_control_outputs=False,
        )

        # Log immutable audit event
        if self.repository is not None:
            try:
                self.repository.log_audit(
                    AuditEvent(
                        actor=operator,
                        action="WORKFLOW_STEP_COMPLETED",
                        object_type="WORKFLOW_STEP",
                        object_id=step_id,
                        timestamp=datetime.now(timezone.utc),
                        reason=f"Step '{step.title}' marked COMPLETED. Notes: {notes or 'None'}",
                    )
                )
                # If run_id and notes provided, store as RunAnnotation
                if self.run_id and notes:
                    self.repository.add_annotation(
                        RunAnnotation(
                            run_id=self.run_id,
                            timestamp=datetime.now(timezone.utc),
                            relative_time_s=0.0,
                            author=operator,
                            annotation_type=f"WORKFLOW_{step.step_type.value}",
                            note=f"[{step.title}] {notes}",
                        )
                    )
            except Exception as exc:
                logger.warning("Failed to persist workflow audit/annotation: %s", exc)

        logger.info("Workflow step '%s' completed by '%s' (Progress: %.1f%%)",
                    step.step_id, operator, self.get_progress_percentage())
        return updated_step

    def skip_step(self, step_id: str, operator: str, reason: str) -> WorkflowStep:
        """
        Marks an optional workflow step as SKIPPED. Critical steps cannot be skipped.
        """
        target_idx = next((i for i, s in enumerate(self.sequence.steps) if s.step_id == step_id), None)
        if target_idx is None:
            raise ValueError(f"Step ID '{step_id}' not found in sequence.")

        step = self.sequence.steps[target_idx]
        if step.is_critical:
            raise ValueError(f"Cannot skip critical workflow step '{step.title}'. Human completion is mandatory.")

        now_iso = datetime.now(timezone.utc).isoformat()
        updated_step = WorkflowStep(
            step_id=step.step_id,
            step_number=step.step_number,
            title=step.title,
            description=step.description,
            step_type=step.step_type,
            status=WorkflowStepStatus.SKIPPED,
            requires_operator_signoff=step.requires_operator_signoff,
            completed_by=operator,
            completed_at_utc=now_iso,
            operator_notes=f"SKIPPED: {reason}",
            verification_channel_id=step.verification_channel_id,
            verification_condition=step.verification_condition,
            observed_value=step.observed_value,
            is_critical=step.is_critical,
        )

        new_steps = list(self.sequence.steps)
        new_steps[target_idx] = updated_step

        next_idx = target_idx + 1 if target_idx == self.sequence.current_step_index else self.sequence.current_step_index
        all_done = next_idx >= len(new_steps)

        self.sequence = WorkflowSequence(
            sequence_id=self.sequence.sequence_id,
            name=self.sequence.name,
            description=self.sequence.description,
            test_plan_reference=self.sequence.test_plan_reference,
            steps=new_steps,
            current_step_index=min(next_idx, len(new_steps) - 1),
            created_at_utc=self.sequence.created_at_utc,
            completed_at_utc=now_iso if all_done else None,
            is_completed=all_done,
            operator=operator,
            has_control_outputs=False,
        )

        if self.repository is not None:
            try:
                self.repository.log_audit(
                    AuditEvent(
                        actor=operator,
                        action="WORKFLOW_STEP_SKIPPED",
                        object_type="WORKFLOW_STEP",
                        object_id=step_id,
                        timestamp=datetime.now(timezone.utc),
                        reason=f"Step '{step.title}' SKIPPED by '{operator}'. Reason: {reason}",
                    )
                )
            except Exception as exc:
                logger.warning("Failed to persist skip audit: %s", exc)

        return updated_step

    def reset(self, operator: str = "Test Operator") -> None:
        """Resets the workflow sequence to its initial pending state."""
        self.sequence = create_rocket_test_stand_sequence(
            sequence_name=self.sequence.name,
            operator=operator,
            run_id=self.run_id,
        )
