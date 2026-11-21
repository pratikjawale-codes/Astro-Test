"""Abstract base interface and read-only adapter protocols for telemetry acquisition sources.

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 8.1).
Strict Read-Only Boundary (REQ-SAFE-001):
Hardware interaction must remain strictly read-only.
Never implement actuator control, valve control, relay control, ignition control,
motor or equipment control, physical test sequencing, or automatic shutdown/abort.
"""

from abc import ABC, abstractmethod
from enum import Enum
from typing import Any, Callable, Protocol, runtime_checkable

from astra_test.contracts.measurement import MeasurementRecord


class SourceStatus(str, Enum):
    """Lifecycle status of an acquisition source adapter."""
    DISCONNECTED = "DISCONNECTED"
    CONNECTING = "CONNECTING"
    CONNECTED = "CONNECTED"
    STREAMING = "STREAMING"
    PAUSED = "PAUSED"
    ERROR = "ERROR"
    COMPLETED = "COMPLETED"


class BaseAcquisitionSource(ABC):
    """
    Abstract acquisition adapter boundary.
    Isolates all device drivers, simulators, and file replays behind a unified API.
    """

    def __init__(self, source_id: str, source_name: str) -> None:
        self.source_id = source_id
        self.source_name = source_name
        self._status = SourceStatus.DISCONNECTED
        self._samples_emitted = 0

    @property
    def status(self) -> SourceStatus:
        """Current operational status of the source."""
        return self._status

    @property
    def is_streaming(self) -> bool:
        """Returns True if the source is actively emitting samples."""
        return self._status == SourceStatus.STREAMING

    @property
    def samples_emitted(self) -> int:
        """Total count of samples emitted during the current session."""
        return self._samples_emitted

    @abstractmethod
    def connect(self) -> bool:
        """Initializes connection to the source. Returns True if successful."""
        pass

    @abstractmethod
    def disconnect(self) -> None:
        """Gracefully disconnects and releases underlying resources."""
        pass

    @abstractmethod
    def start_stream(self, callback: Callable[[MeasurementRecord], None]) -> None:
        """
        Starts streaming telemetry records, delivering each record to callback.
        """
        pass

    @abstractmethod
    def stop_stream(self) -> None:
        """Stops active streaming without necessarily closing the connection."""
        pass


@runtime_checkable
class AcquisitionAdapter(Protocol):
    """
    Read-only hardware/device adapter protocol per Master Specification Section 8.1.
    Strictly read-only; no actuator, valve, relay, ignition, or control methods.
    """

    def enumerate_devices(self) -> list[Any]:
        """Discover connected devices matching adapter profile."""
        ...

    def connect(self, device_id: str) -> Any:
        """Establish a read-only session with the specified device."""
        ...

    def read_capabilities(self) -> Any:
        """Query hardware capabilities, supported rates, and input channels."""
        ...

    def configure_input_channels(self, config: Any) -> Any:
        """Configure read-only input measurement channels and sample clock."""
        ...

    def start_acquisition(self) -> None:
        """Start reading input samples into acquisition queues."""
        ...

    def read_chunk(self, timeout_s: float) -> Any:
        """Read a contiguous chunk of acquired input samples."""
        ...

    def stop_acquisition(self) -> None:
        """Cease active reading without closing the connection session."""
        ...

    def disconnect(self) -> None:
        """Release hardware handles and disconnect."""
        ...

    def diagnostics(self) -> Any:
        """Query hardware health, buffer overrun counters, and clock sync status."""
        ...
