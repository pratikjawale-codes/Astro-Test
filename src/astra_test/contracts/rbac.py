"""Data Contracts for Role-Based Access Control (RBAC) & Action Permissions (Phase 7.3).

Governing Specifications:
- NASA-STD-5001 / AIAA S-080 (Rocket Propulsion Test Stand Roles & Command Boundaries)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Workstation Boundary
- Master Production Readiness Checklist Phase 7.3
"""

from datetime import datetime, timezone
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field


class UserRole(str, Enum):
    """Certified user permission tiers in rocket test cell operations."""
    OPERATOR = "OPERATOR"                      # Start/stop recording, load presets, acknowledge alarms, generate reports
    TEST_DIRECTOR = "TEST_DIRECTOR"            # Modify alarm thresholds, arm test runs, sign off review notes
    METROLOGY_ENGINEER = "METROLOGY_ENGINEER"  # Edit sensor calibrations, change physical channel assignments
    ADMINISTRATOR = "ADMINISTRATOR"            # Database purge, system diagnostics, audit log exports


class Permission(str, Enum):
    """Explicit granular action permissions."""
    # Operator Tier
    START_STOP_RECORDING = "START_STOP_RECORDING"
    LOAD_PRESETS = "LOAD_PRESETS"
    ACK_ALARMS = "ACK_ALARMS"
    GENERATE_REPORTS = "GENERATE_REPORTS"

    # Test Director / Lead Tier
    MODIFY_ALARM_THRESHOLDS = "MODIFY_ALARM_THRESHOLDS"
    ARM_TEST_RUN = "ARM_TEST_RUN"
    SIGNOFF_REVIEW = "SIGNOFF_REVIEW"

    # Metrology Engineer Tier
    EDIT_CALIBRATIONS = "EDIT_CALIBRATIONS"
    CHANGE_CHANNEL_ASSIGNMENTS = "CHANGE_CHANNEL_ASSIGNMENTS"

    # Administrator Tier
    DATABASE_PURGE = "DATABASE_PURGE"
    SYSTEM_DIAGNOSTICS = "SYSTEM_DIAGNOSTICS"
    EXPORT_AUDIT_LOG = "EXPORT_AUDIT_LOG"


ROLE_PERMISSIONS: dict[UserRole, set[Permission]] = {
    UserRole.OPERATOR: {
        Permission.START_STOP_RECORDING,
        Permission.LOAD_PRESETS,
        Permission.ACK_ALARMS,
        Permission.GENERATE_REPORTS,
    },
    UserRole.TEST_DIRECTOR: {
        Permission.START_STOP_RECORDING,
        Permission.LOAD_PRESETS,
        Permission.ACK_ALARMS,
        Permission.GENERATE_REPORTS,
        Permission.MODIFY_ALARM_THRESHOLDS,
        Permission.ARM_TEST_RUN,
        Permission.SIGNOFF_REVIEW,
    },
    UserRole.METROLOGY_ENGINEER: {
        Permission.LOAD_PRESETS,
        Permission.GENERATE_REPORTS,
        Permission.EDIT_CALIBRATIONS,
        Permission.CHANGE_CHANNEL_ASSIGNMENTS,
    },
    UserRole.ADMINISTRATOR: {
        Permission.START_STOP_RECORDING,
        Permission.LOAD_PRESETS,
        Permission.ACK_ALARMS,
        Permission.GENERATE_REPORTS,
        Permission.MODIFY_ALARM_THRESHOLDS,
        Permission.ARM_TEST_RUN,
        Permission.SIGNOFF_REVIEW,
        Permission.EDIT_CALIBRATIONS,
        Permission.CHANGE_CHANNEL_ASSIGNMENTS,
        Permission.DATABASE_PURGE,
        Permission.SYSTEM_DIAGNOSTICS,
        Permission.EXPORT_AUDIT_LOG,
    },
}


class UserProfile(BaseModel):
    """Active operator user profile and role assignment."""
    username: str = Field(..., description="Unique operator system handle")
    full_name: str = Field(..., description="Human-readable engineer name")
    role: UserRole = Field(..., description="Assigned authorization role")
    created_at_utc: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    model_config = ConfigDict(frozen=True)
