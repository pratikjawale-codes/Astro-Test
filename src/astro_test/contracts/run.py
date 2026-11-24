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
    software_version: str = Field(default="0.1.0", description="ASTRO-TEST software version")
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
    is_degraded: bool = Field(default=False, description="True if queue overflow or data loss occurred")
    queue_drops: int = Field(default=0, ge=0, description="Total samples dropped due to buffer overflow")
    source_file_hashes: list[str] = Field(default_factory=list, description="Hashes of imported source files")
    source_file_path: str | None = Field(default=None, description="Path to primary imported or replayed source file")
    archived_source_path: str | None = Field(default=None, description="Path to byte-for-byte controlled archival copy")


class RunManifestContract(BaseModel):
    """
    Cryptographic Run Manifest per REQ-DATA-002 and DATA_CONTRACTS.md Section 6.1.
    Committed at the conclusion of each test run or upon recovery.
    """
    model_config = ConfigDict(frozen=True)

    manifest_version: str = Field(default="2.0.0", description="Manifest schema version")
    manifest_id: str = Field(..., description="Unique manifest UUID")
    run_id: str = Field(..., description="Owning run UUID")
    project_id: str = Field(default="DEFAULT_PROJECT", description="Project identifier")
    run_status: str = Field(..., description="COMPLETE, INCOMPLETE, ABORTED_OPERATOR, CRASH_RECOVERED")
    start_time_utc: str = Field(..., description="ISO-8601 acquisition start instant")
    stop_time_utc: str = Field(..., description="ISO-8601 acquisition stop instant")
    software_version: str = Field(default="0.2.0", description="ASTRO-TEST software release version")
    git_commit_hash: str = Field(default="UNKNOWN", description="Exact git commit hash of software build")
    devices: list[dict] = Field(default_factory=list, description="List of connected acquisition devices and serials")
    channels: list[dict] = Field(default_factory=list, description="Snapshot of active channel definitions")
    sensors: list[dict] = Field(default_factory=list, description="Snapshot of mapped sensors and calibrations")
    total_samples_acquired: int = Field(default=0, ge=0, description="Total samples ingested across all channels")
    total_samples_persisted: int = Field(default=0, ge=0, description="Total samples written to durable storage")
    dropped_sample_count: int = Field(default=0, ge=0, description="Total samples dropped due to buffer overflow")
    chunk_inventory: list[dict] = Field(default_factory=list, description="List of chunk IDs, record ranges, and SHA-256 hashes")
    manifest_sha256: str = Field(default="", description="Cryptographic SHA-256 hash of this manifest document")

    def compute_hash(self) -> str:
        """Computes SHA-256 digest over all fields excluding manifest_sha256."""
        data = self.model_dump(mode="json", exclude={"manifest_sha256"})
        import hashlib
        import json
        payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def with_computed_hash(self) -> "RunManifestContract":
        """Returns a copy with manifest_sha256 populated."""
        digest = self.compute_hash()
        return self.model_copy(update={"manifest_sha256": digest})


class RecoveryJournalContract(BaseModel):
    """
    Crash Recovery Journal per REQ-DATA-002 and DATA_CONTRACTS.md Section 6.2.
    Records recovery action and state when an interrupted run is restored.
    """
    model_config = ConfigDict(frozen=True)

    journal_id: str = Field(..., description="Unique recovery journal UUID")
    run_id: str = Field(..., description="The unfinalized run recovered")
    detected_state: str = Field(..., description="Run state prior to recovery (e.g. RUNNING, CONFIGURED)")
    last_persisted_sequence: int = Field(default=0, ge=0, description="Highest sequence number safely committed")
    last_persisted_timestamp_utc: str | None = Field(default=None, description="Timestamp of last committed sample")
    total_persisted_samples: int = Field(default=0, ge=0, description="Count of persisted samples recovered")
    recovery_action_taken: str = Field(
        default="AUTO_MARKED_INCOMPLETE_WITH_EVIDENCE",
        description="Formal recovery resolution action"
    )
    recovered_at_utc: str = Field(..., description="ISO-8601 recovery timestamp")
    database_integrity_clean: bool = Field(default=True, description="Result of PRAGMA integrity_check")
    operator_acknowledgment: str | None = Field(default=None, description="Operator sign-off remarks")
    journal_sha256: str = Field(default="", description="Cryptographic SHA-256 hash of this recovery journal")

    def compute_hash(self) -> str:
        """Computes SHA-256 digest over all fields excluding journal_sha256."""
        data = self.model_dump(mode="json", exclude={"journal_sha256"})
        import hashlib
        import json
        payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def with_computed_hash(self) -> "RecoveryJournalContract":
        """Returns a copy with journal_sha256 populated."""
        digest = self.compute_hash()
        return self.model_copy(update={"journal_sha256": digest})

