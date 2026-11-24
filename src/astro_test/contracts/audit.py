"""Audit logging data contracts."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class AuditEvent(BaseModel):
    """
    Immutable audit log entry recording actions, state changes, and operator commands.
    """
    model_config = ConfigDict(frozen=True)

    audit_id: int | None = Field(default=None, description="Database auto-increment primary key")
    actor: str = Field(..., description="User ID, operator name, or subsystem")
    action: str = Field(..., description="RUN_START, RUN_STOP, CONFIG_CHANGE, ALARM_ACK, REPORT_GEN")
    object_type: str = Field(..., description="RUN, CHANNEL, RULE, REPORT, SYSTEM")
    object_id: str = Field(..., description="ID of affected entity")
    timestamp: datetime = Field(..., description="UTC timestamp of the action")
    before_state: str | None = Field(default=None, description="JSON representation of state prior to change")
    after_state: str | None = Field(default=None, description="JSON representation of state after change")
    reason: str | None = Field(default=None, description="Operator justification for action")
