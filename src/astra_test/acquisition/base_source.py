"""Abstract base interface for telemetry acquisition sources."""

from abc import ABC, abstractmethod
from enum import Enum
from typing import Callable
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
