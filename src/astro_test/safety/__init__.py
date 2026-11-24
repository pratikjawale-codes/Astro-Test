"""Safety watchdog, external PLC heartbeat, and physical E-stop interlock subsystem.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 7).
Requirement: REQ-SAFE-001 (Passive Supervisory Only, Zero Actuator Authority, PLC Heartbeat & E-Stop).
"""

from astro_test.safety.plc_heartbeat import (
    HeartbeatHealthFlags,
    PlcHeartbeatEmitter,
    PlcHeartbeatPacket,
    SafetyPlcWatchdog,
)
from astro_test.safety.estop_interlock import (
    EmergencyStopMonitor,
    EStopDigitalSource,
    EStopState,
    MockEStopRelaySource,
    NegativeControlEnforcer,
)
from astro_test.safety.redline_monitor import RedlineSafetyValidator

__all__ = [
    "HeartbeatHealthFlags",
    "PlcHeartbeatPacket",
    "PlcHeartbeatEmitter",
    "SafetyPlcWatchdog",
    "EStopState",
    "EStopDigitalSource",
    "MockEStopRelaySource",
    "EmergencyStopMonitor",
    "NegativeControlEnforcer",
    "RedlineSafetyValidator",
]
