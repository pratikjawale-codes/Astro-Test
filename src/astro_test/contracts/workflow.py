"""Workflow guidance, test procedure sequencer, and post-run review contracts (Stage 11).

Governing Specifications:
- Master Specification v2.0, Section 14 (Reporting, events, alarms and audit trail)
- Master Specification v2.0, Page 18 (Stage 11: Reports and workflows)
- REQ-SAFE-001 & REQ-SAFE-002: Strictly non-controlling; zero actuation or physical equipment control authority.

Implements:
- WorkflowStepType: Category of human guidance procedure step
- WorkflowStepStatus: Progression status of individual step
- WorkflowStep: Immutable snapshot of an operator procedure step
- WorkflowSequence: Ordered collection of procedure steps defining an operational run lifecycle
- RunReviewRecord: Formal analytical sign-off and review record for completed test runs
"""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, model_validator


class WorkflowStepType(str, Enum):
    """Category of operational workflow step."""
    CHECKLIST_ITEM = "CHECKLIST_ITEM"                     # Physical pre-test or post-test inspection
    TELEMETRY_VERIFICATION = "TELEMETRY_VERIFICATION"     # Read-only passive measurement check
    METROLOGY_AUDIT = "METROLOGY_AUDIT"                   # Calibration expiration audit (SEN-04)
    TIMING_SYNC_VERIFICATION = "TIMING_SYNC_VERIFICATION" # IEEE 802.1AS clock sync check (REQ-TIME-001)
    OPERATOR_CONFIRMATION = "OPERATOR_CONFIRMATION"       # Human operator explicit confirmation
    ANNOTATION_ENTRY = "ANNOTATION_ENTRY"                 # Capture qualitative observations / test notes
    REPORT_GENERATION = "REPORT_GENERATION"               # PDF report and archive export compilation


class WorkflowStepStatus(str, Enum):
    """Lifecycle state of an operational workflow step."""
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    SKIPPED = "SKIPPED"
    BLOCKED = "BLOCKED"


class ReviewStatusEnum(str, Enum):
    """Engineering post-run review and sign-off status."""
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    FLAGGED_FOR_RETEST = "FLAGGED_FOR_RETEST"
    PRELIMINARY = "PRELIMINARY"


class WorkflowStep(BaseModel):
    """
    Individual operational procedure step within a non-controlling workflow sequence.
    Provides human guidance with explicit sign-off; does not command physical machinery.
    """
    model_config = ConfigDict(frozen=True)

    step_id: str = Field(..., description="Unique step identifier (e.g. 'STEP-PRE-01')")
    step_number: int = Field(..., ge=1, description="Sequential 1-based order within workflow")
    title: str = Field(..., description="Short descriptive title of the procedure step")
    description: str = Field(..., description="Detailed instructions for the human operator")
    step_type: WorkflowStepType = Field(..., description="Category of the guidance step")
    status: WorkflowStepStatus = Field(default=WorkflowStepStatus.PENDING, description="Current execution state")
    requires_operator_signoff: bool = Field(default=True, description="True if step requires manual human confirmation")
    completed_by: str | None = Field(default=None, description="Operator or engineer who completed this step")
    completed_at_utc: str | None = Field(default=None, description="ISO timestamp of step completion")
    operator_notes: str | None = Field(default=None, description="Qualitative observations entered by operator")
    verification_channel_id: str | None = Field(default=None, description="Optional telemetry channel to passively verify")
    verification_condition: str | None = Field(default=None, description="Human-readable verification condition")
    observed_value: float | None = Field(default=None, description="Observed numeric value during passive verification")
    is_critical: bool = Field(default=False, description="True if workflow cannot proceed without completion")


class WorkflowSequence(BaseModel):
    """
    Ordered operational sequence guiding human operators through rocket test stand workflows.
    Enforces Non-Negotiable Safety Boundary: strictly read-only, non-controlling guidance.
    """
    model_config = ConfigDict(frozen=True)

    sequence_id: str = Field(default_factory=lambda: str(uuid.uuid4()), description="Unique sequence UUID")
    name: str = Field(..., description="Sequence name (e.g. 'Standard Rocket Engine Static Fire Workflow')")
    description: str = Field(..., description="Summary of the operational procedure")
    test_plan_reference: str = Field(default="TP-STD-001", description="Governing test plan document reference")
    steps: list[WorkflowStep] = Field(..., description="Ordered list of guidance steps")
    current_step_index: int = Field(default=0, ge=0, description="Index of currently active step")
    created_at_utc: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="Timestamp sequence was initialized",
    )
    completed_at_utc: str | None = Field(default=None, description="Timestamp sequence reached final completion")
    is_completed: bool = Field(default=False, description="True if all required steps have completed or skipped")
    operator: str = Field(default="Test Operator", description="Assigned operator managing the workflow")
    has_control_outputs: bool = Field(
        default=False,
        description="Invariant flag: MUST always be False. Zero hardware actuator authority (REQ-SAFE-001).",
    )

    @model_validator(mode="after")
    def validate_safety_boundary(self) -> "WorkflowSequence":
        if self.has_control_outputs is True:
            raise ValueError(
                "NON-NEGOTIABLE SAFETY VIOLATION: WorkflowSequence cannot have control outputs (REQ-SAFE-001, REQ-SAFE-002)."
            )
        return self


class RunReviewRecord(BaseModel):
    """
    Formal analytical post-run review and engineering sign-off record (Stage 11).
    Preserves engineer notes, review verdict, quality rating, and cryptographic digest.
    """
    model_config = ConfigDict(frozen=True)

    review_id: str = Field(default_factory=lambda: str(uuid.uuid4()), description="Unique review identifier")
    run_id: str = Field(..., description="Target test run UUID")
    review_status: ReviewStatusEnum = Field(..., description="Engineering sign-off status")
    reviewer: str = Field(..., description="Engineer or test director performing the review")
    review_notes: str = Field(..., description="Detailed engineering commentary and findings")
    quality_rating: str = Field(
        default="NOMINAL",
        description="Assessment of data completeness ('NOMINAL', 'DEGRADED', 'INCOMPLETE')",
    )
    reviewed_at_utc: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="Timestamp of review sign-off",
    )
    signoff_evidence_sha256: str = Field(
        ...,
        description="Cryptographic SHA-256 digest binding review content to run data",
    )
