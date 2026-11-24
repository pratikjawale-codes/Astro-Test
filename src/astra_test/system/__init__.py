"""System-level OS hardening, process priority, and power management utilities for ASTRA-TEST."""

from astra_test.system.os_hardening import (
    ES_AWAYMODE_REQUIRED,
    ES_CONTINUOUS,
    ES_SYSTEM_REQUIRED,
    HIGH_PRIORITY_CLASS,
    NORMAL_PRIORITY_CLASS,
    RealTimeArmedSession,
    audit_os_realtime_readiness,
    get_process_memory_mb,
    prevent_system_sleep,
    set_realtime_priority,
)

__all__ = [
    "ES_CONTINUOUS",
    "ES_SYSTEM_REQUIRED",
    "ES_AWAYMODE_REQUIRED",
    "HIGH_PRIORITY_CLASS",
    "NORMAL_PRIORITY_CLASS",
    "RealTimeArmedSession",
    "prevent_system_sleep",
    "set_realtime_priority",
    "get_process_memory_mb",
    "audit_os_realtime_readiness",
]
