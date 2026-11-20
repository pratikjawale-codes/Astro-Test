"""Test run data contracts and lifecycle state machine."""

from datetime import datetime
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field


class RunState(str, Enum):
    """Formal test run lifecycle state machine."""
    CONFIGURED = "CONFIGURED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    STOPPING = "STOPPING"
    COMPLETED = "COMPLETED"
    ABORTED = "ABORTED"

    def can_transition_to(self, target: "RunState") -> bool:
        """Validates allowable lifecycle transitions."""
        valid_transitions = {
            RunState.CONFIGURED: {RunState.RUNNING, RunState.ABORTED},
            RunState.RUNNING: {RunState.PAUSED, RunState.STOPPING, RunState.ABORTED},
            RunState.PAUSED: {RunState.RUNNING, RunState.STOPPING, RunState.ABORTED},
            RunState.STOPPING: {RunState.COMPLETED, RunState.ABORTED},
            RunState.COMPLETED: set(),  # Terminal state
            RunState.ABORTED: set(),    # Terminal state
        }
        return target in valid_transitions.get(self, set())


class TestRunRecord(BaseModel):
    """
    Metadata and configuration snapshot for an individual test run.
    """
    __test__ = False  # Prevent pytest from treating this data contract as a test case
    model_config = ConfigDict(frozen=True)

    run_id: str = Field(..., description="Unique run identifier (e.g. 'RUN-20261118-001')")
    name: str = Field(..., description="Descriptive run name")
    operator: str = Field(..., description="Operator name or ID")
    test_plan_version: str = Field(default="TP-001-SYNTHETIC", description="Test plan identifier")
    software_version: str = Field(default="0.1.0", description="ASTRA-TEST software version")
    status: RunState = Field(default=RunState.CONFIGURED, description="Current run lifecycle state")
    start_time: datetime | None = Field(default=None, description="UTC start of acquisition")
    end_time: datetime | None = Field(default=None, description="UTC closure of run")
    config_snapshot_json: str = Field(default="{}", description="JSON snapshot of channels and active rules")
    total_samples: int = Field(default=0, ge=0)
    total_missing: int = Field(default=0, ge=0)
    total_duplicates: int = Field(default=0, ge=0)
    total_events: int = Field(default=0, ge=0)
    notes: str | None = Field(default=None, description="Post-test operator remarks")
    is_synthetic: bool = Field(default=True, description="Strictly True for prototype")
    source_file_hashes: list[str] = Field(default_factory=list, description="Hashes of imported source files")
    source_file_path: str | None = Field(default=None, description="Path to primary imported or replayed source file")
    archived_source_path: str | None = Field(default=None, description="Path to byte-for-byte controlled archival copy")
