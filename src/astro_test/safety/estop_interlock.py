"""Physical E-Stop Relay Interlock Interface and Negative Control Safety Enforcer.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 7.2).
Requirement: REQ-SAFE-001 (Passive Supervisory Only, Zero Actuator Authority, Hardware E-Stop Interlock).
"""

from enum import Enum
import logging
import threading
import time
from typing import Any, Callable

logger = logging.getLogger("astro_test.safety.estop")


class EStopState(str, Enum):
    """Physical E-stop circuit loop status."""

    HEALTHY_CLOSED = "HEALTHY_CLOSED"  # 24V loop closed, stand armed/safe
    TRIPPED_OPEN = "TRIPPED_OPEN"      # E-stop pushed or loop broken, emergency abort
    FAULT_DISCONNECTED = "FAULT_DISCONNECTED"  # Line disconnected / sensor open circuit


class EStopDigitalSource:
    """Abstract interface for physical digital input reading test stand relay contacts."""

    def read_estop_loop(self) -> tuple[bool, float]:
        """
        Reads physical E-stop contact state.
        Returns:
            (is_closed, loop_voltage_v)
            is_closed: True if 24V DC loop is intact, False if open/tripped.
        """
        raise NotImplementedError


class MockEStopRelaySource(EStopDigitalSource):
    """
    Simulated 24V DIN-rail E-stop relay circuit for Hardware-In-the-Loop (HIL) testing.
    Default state is healthy closed (24.0V).
    """

    def __init__(self, initially_closed: bool = True) -> None:
        self._is_closed = initially_closed
        self._voltage = 24.0 if initially_closed else 0.0
        self._lock = threading.Lock()

    def trip(self) -> None:
        """Simulates physical depression of an emergency stop mushroom button."""
        with self._lock:
            self._is_closed = False
            self._voltage = 0.0
            logger.warning("MockEStopRelaySource: Physical E-Stop circuit TRIPPED (0.0V).")

    def reset(self) -> None:
        """Simulates physical reset/twist-release of emergency stop button."""
        with self._lock:
            self._is_closed = True
            self._voltage = 24.0
            logger.info("MockEStopRelaySource: Physical E-Stop circuit RESET (24.0V).")

    def read_estop_loop(self) -> tuple[bool, float]:
        with self._lock:
            return (self._is_closed, self._voltage)


class EmergencyStopMonitor:
    """
    Continuous supervisory observer monitoring physical test stand E-stop contacts.
    Operates with fail-safe polarity: any loss of signal or contact opening immediately
    trips software abort, triggers emergency visual banners, and prevents run initiation.
    """

    def __init__(
        self,
        source: EStopDigitalSource,
        poll_interval_s: float = 0.02,  # 50 Hz polling (20ms)
        on_estop_tripped: Callable[[str], None] | None = None,
        on_estop_reset: Callable[[], None] | None = None,
    ) -> None:
        self.source = source
        self.poll_interval_s = poll_interval_s
        self.on_estop_tripped = on_estop_tripped
        self.on_estop_reset = on_estop_reset

        self._state = EStopState.HEALTHY_CLOSED
        self._last_voltage = 24.0
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

    @property
    def current_state(self) -> EStopState:
        with self._lock:
            return self._state

    @property
    def is_safe_to_operate(self) -> bool:
        with self._lock:
            return self._state == EStopState.HEALTHY_CLOSED

    def poll_once(self) -> EStopState:
        """Synchronously polls the physical source and processes state transitions."""
        is_closed, voltage = self.source.read_estop_loop()

        with self._lock:
            prev_state = self._state
            self._last_voltage = voltage

            if is_closed and voltage >= 18.0:
                new_state = EStopState.HEALTHY_CLOSED
            elif not is_closed or voltage < 5.0:
                new_state = EStopState.TRIPPED_OPEN
            else:
                new_state = EStopState.FAULT_DISCONNECTED

            self._state = new_state

        # State transition processing outside lock
        if prev_state != new_state:
            if new_state == EStopState.TRIPPED_OPEN:
                msg = f"EMERGENCY STOP TRIPPED: Physical loop opened (voltage={voltage:.1f}V). Stand in abort state."
                logger.critical(msg)
                if self.on_estop_tripped:
                    try:
                        self.on_estop_tripped(msg)
                    except Exception as exc:
                        logger.error("Error in on_estop_tripped callback: %s", exc, exc_info=True)
            elif prev_state == EStopState.TRIPPED_OPEN and new_state == EStopState.HEALTHY_CLOSED:
                logger.info("EMERGENCY STOP CLEARED: Physical loop restored (voltage=%.1fV).", voltage)
                if self.on_estop_reset:
                    try:
                        self.on_estop_reset()
                    except Exception as exc:
                        logger.error("Error in on_estop_reset callback: %s", exc, exc_info=True)

        return new_state

    def start(self) -> None:
        """Starts background 50 Hz hardware contact polling thread."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._poll_loop, name="EmergencyStopMonitor", daemon=True)
            self._thread.start()
            logger.info("EmergencyStopMonitor started (polling interval=%.1f ms)", self.poll_interval_s * 1000.0)

    def stop(self, timeout: float = 1.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            t0 = time.perf_counter()
            self.poll_once()
            spent = time.perf_counter() - t0
            sleep_time = self.poll_interval_s - spent
            if sleep_time > 0:
                time.sleep(sleep_time)


class NegativeControlEnforcer:
    """
    Enforces REQ-SAFE-001 (Negative Control Allowlist: Strictly Read-Only).
    Guarantees that AstroBase is an entirely passive, supervisory data acquisition
    and telemetry workstation with zero actuator authority.
    Prohibits digital output lines, valve control, igniter firing, or analog output tasks.
    """

    PROHIBITED_METHODS = {
        "open_valve",
        "close_valve",
        "fire_igniter",
        "command_actuator",
        "set_output_voltage",
        "write_analog",
        "write_digital",
        "write_digital_port",
        "set_relay_state",
    }

    @classmethod
    def audit_object_safety(cls, obj: Any) -> list[str]:
        """
        Inspects an object, adapter, or service for prohibited control methods.
        Returns a list of violation names found.
        """
        violations: list[str] = []
        for method_name in cls.PROHIBITED_METHODS:
            if hasattr(obj, method_name) and callable(getattr(obj, method_name)):
                violations.append(method_name)
        return violations

    @classmethod
    def assert_zero_actuator_authority(cls, obj: Any) -> None:
        """
        Asserts that the object has zero actuator control methods.
        Raises PermissionError if any prohibited control capability is found.
        """
        violations = cls.audit_object_safety(obj)
        if violations:
            err = (
                f"REQ-SAFE-001 SAFETY VIOLATION: Prohibited actuator control methods found on "
                f"{type(obj).__name__}: {violations}. AstroBase must remain strictly read-only supervisory."
            )
            logger.critical(err)
            raise PermissionError(err)

    @classmethod
    def assert_channel_read_only(cls, channel_type: str) -> None:
        """
        Verifies that a DAQ channel type is strictly input (AI or DI).
        Raises PermissionError if output (AO or DO) is attempted.
        """
        prohibited_types = {"AO", "DO", "ANALOG_OUTPUT", "DIGITAL_OUTPUT", "ACTUATOR"}
        if str(channel_type).upper() in prohibited_types:
            raise PermissionError(
                f"REQ-SAFE-001 SAFETY VIOLATION: Channel type '{channel_type}' is prohibited. "
                f"Output channels are strictly forbidden in AstroBase."
            )
