"""Advisory alarm and event data contracts."""

from datetime import datetime
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field


class EventSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class EventLifecycleState(str, Enum):
    ACTIVE = "ACTIVE"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    CLEARED = "CLEARED"
    REVIEWED = "REVIEWED"

    def can_transition_to(self, target: "EventLifecycleState") -> bool:
        valid_transitions = {
            EventLifecycleState.ACTIVE: {EventLifecycleState.ACKNOWLEDGED, EventLifecycleState.CLEARED},
            EventLifecycleState.ACKNOWLEDGED: {EventLifecycleState.CLEARED},
            EventLifecycleState.CLEARED: {EventLifecycleState.REVIEWED},
            EventLifecycleState.REVIEWED: set(),
        }
        return target in valid_transitions.get(self, set())


class EventRecord(BaseModel):
    """
    Advisory telemetry event record.
    SAFETY NOTE: Alarms are advisory only and possess no hardware actuation or abort authority.
    """
    model_config = ConfigDict(frozen=True)

    event_id: str = Field(..., description="Unique event identifier (e.g. 'EVT-001')")
    run_id: str = Field(..., description="Associated run ID")
    channel_id: str | None = Field(default=None, description="Associated channel ID (None for system events)")
    rule_id: str = Field(..., description="ID of triggering alarm rule")
    rule_version: str = Field(default="1.0.0", description="Version of the evaluated alarm rule")
    event_type: str = Field(..., description="THRESHOLD_HIGH, THRESHOLD_LOW, ROC, DROPOUT, FLATLINE")
    severity: EventSeverity = Field(..., description="INFO, WARNING, or CRITICAL")
    detected_timestamp: datetime = Field(..., description="Timestamp when event condition met (UTC)")
    cleared_timestamp: datetime | None = Field(default=None, description="Timestamp when condition normalized (UTC)")
    observed_value: float = Field(..., description="Observed value at time of trigger")
    configured_limit: float = Field(..., description="Violated limit or threshold")
    lifecycle_status: EventLifecycleState = Field(default=EventLifecycleState.ACTIVE)
    acknowledgement_actor: str | None = Field(default=None, description="Operator who acknowledged event")
    acknowledgement_timestamp: datetime | None = Field(default=None, description="UTC timestamp of acknowledgement")

    @property
    def message(self) -> str:
        """Formatted human-readable event message."""
        ch = f" on {self.channel_id}" if self.channel_id else ""
        return f"{self.event_type}{ch}: observed {self.observed_value:.2f} (limit: {self.configured_limit:.2f})"
    review_actor: str | None = Field(default=None, description="Reviewing engineer who conducted post-test review")
    review_timestamp: datetime | None = Field(default=None, description="UTC timestamp of analytical review")
    review_note: str | None = Field(default=None, description="Post-test engineering evaluation notes")
    schema_version: str = Field(default="1.2.0")
