"""Role-Based Permission Model (Demo, No Authentication) (Phase 7.3).

Governing Specifications:
- NASA-STD-5001 / AIAA S-080
- Master Production Readiness Checklist Phase 7.3
- REQ-SAFE-001: Strict non-actuation, read-only supervisory workstation boundary
"""

from datetime import datetime, timezone
import logging
import sqlite3
from typing import Optional

from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.rbac import (
    Permission,
    ROLE_PERMISSIONS,
    UserProfile,
    UserRole,
)
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.safety.rbac")


class RBACManager:
    """
    Role-based permission model (demo, no authentication).
    Enforces role-based action permissions once a role is selected via switch_user()
    without credential verification, logging role switches and permission denials to audit_log.
    """

    def __init__(
        self,
        repository: Optional[TelemetryRepository] = None,
        default_role: UserRole = UserRole.OPERATOR,
        default_user: str = "operator_default",
    ) -> None:
        self.repository = repository
        self.current_user = UserProfile(
            username=default_user,
            full_name="Standard Console Operator",
            role=default_role,
        )

    def switch_user(self, username: str, role: UserRole, full_name: Optional[str] = None) -> UserProfile:
        """Switches active console operator and records an auditable login event."""
        prev_user = self.current_user.username
        prev_role = self.current_user.role.value

        self.current_user = UserProfile(
            username=username,
            full_name=full_name or username.replace("_", " ").title(),
            role=role,
        )

        logger.info("RBAC user switched: '%s' (%s) -> '%s' (%s)", prev_user, prev_role, username, role.value)
        self._record_audit(
            action="RBAC_USER_LOGIN",
            details=f"Switched user from {prev_user} ({prev_role}) to {username} ({role.value})",
        )
        return self.current_user

    def has_permission(self, permission: Permission, role: Optional[UserRole] = None) -> bool:
        """Evaluates whether the specified or currently active role has permission."""
        target_role = role or self.current_user.role
        allowed = ROLE_PERMISSIONS.get(target_role, set())
        return permission in allowed

    def enforce_permission(self, permission: Permission, action_name: Optional[str] = None) -> None:
        """
        Enforces permission check.
        Raises PermissionError and logs RBAC_AUTHORIZATION_DENIED if unauthorized.
        """
        user = self.current_user
        action = action_name or permission.value

        if not self.has_permission(permission):
            err_msg = (
                f"RBAC ACCESS DENIED: User '{user.username}' with role '{user.role.value}' "
                f"is not authorized to perform '{action}'. "
                f"Required permission: '{permission.value}'."
            )
            logger.warning(err_msg)
            self._record_audit(
                action="RBAC_AUTHORIZATION_DENIED",
                details=err_msg,
            )
            raise PermissionError(err_msg)

        logger.debug("RBAC access granted for '%s' to '%s'", user.username, action)

    def _record_audit(self, action: str, details: str) -> None:
        """Appends immutable audit log entry if repository is connected."""
        if not self.repository:
            return
        try:
            self.repository.log_audit(
                AuditEvent(
                    timestamp=datetime.now(timezone.utc),
                    action=action,
                    actor=self.current_user.username,
                    object_type="RBAC_SECURITY",
                    object_id=self.current_user.role.value,
                    details=details,
                )
            )
        except (sqlite3.Error, OSError, ValueError, RuntimeError) as exc:
            logger.error("Failed to write RBAC audit event: %s", exc, exc_info=True)
