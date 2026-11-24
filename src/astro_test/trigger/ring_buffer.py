"""Thread-safe Bounded Circular Ring Buffer for Pre-Trigger Telemetry Capture.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 8.2).
Requirement: REQ-TRIG-001 (Deterministic Pre-Trigger Bounded Circular Ring Buffer).
"""

import collections
import logging
import threading
from typing import Sequence

from astro_test.contracts.measurement import MeasurementRecord

logger = logging.getLogger("astro_test.trigger.ring_buffer")


class CircularRingBuffer:
    """
    Fixed-capacity circular ring buffer for pre-trigger sample retention.
    Maintains strict FIFO chronological ordering with O(1) appends and evictions.
    Prevents memory exhaustion by bounding historical sample depth.
    """

    def __init__(self, capacity: int = 100) -> None:
        if capacity < 1:
            raise ValueError(f"Ring buffer capacity must be >= 1, got {capacity}")
        self._capacity = capacity
        self._deque: collections.deque[MeasurementRecord] = collections.deque(maxlen=capacity)
        self._lock = threading.Lock()

    @property
    def capacity(self) -> int:
        """Maximum number of samples retained before oldest are evicted."""
        return self._capacity

    @property
    def size(self) -> int:
        """Current number of samples residing in buffer."""
        with self._lock:
            return len(self._deque)

    @property
    def is_full(self) -> bool:
        """True if the buffer has reached maximum capacity."""
        with self._lock:
            return len(self._deque) >= self._capacity

    def append(self, record: MeasurementRecord) -> None:
        """Appends a sample; automatically drops oldest sample if full."""
        with self._lock:
            self._deque.append(record)

    def snapshot(self) -> list[MeasurementRecord]:
        """
        Returns an ordered list of samples currently in the buffer (oldest to newest).
        Thread-safe snapshot decoupled from concurrent worker appends.
        """
        with self._lock:
            return list(self._deque)

    def clear(self) -> None:
        """Clears all buffered samples."""
        with self._lock:
            self._deque.clear()


class ChannelRingBufferMap:
    """
    Multi-channel circular ring buffer manager.
    Maintains independent circular ring buffers per telemetry channel.
    """

    def __init__(self, default_capacity: int = 100) -> None:
        self.default_capacity = default_capacity
        self._buffers: dict[str, CircularRingBuffer] = {}
        self._lock = threading.Lock()

    def get_or_create(self, channel_id: str, capacity: int | None = None) -> CircularRingBuffer:
        """Retrieves or creates a CircularRingBuffer for a specific channel."""
        with self._lock:
            if channel_id not in self._buffers:
                cap = capacity or self.default_capacity
                self._buffers[channel_id] = CircularRingBuffer(capacity=cap)
            return self._buffers[channel_id]

    def append(self, record: MeasurementRecord) -> None:
        """Appends a sample to its appropriate channel ring buffer."""
        buf = self.get_or_create(record.channel_id)
        buf.append(record)

    def snapshot_channel(self, channel_id: str) -> list[MeasurementRecord]:
        """Takes a snapshot of samples for a single channel."""
        with self._lock:
            buf = self._buffers.get(channel_id)
            return buf.snapshot() if buf else []

    def snapshot_all(self) -> dict[str, list[MeasurementRecord]]:
        """Takes snapshots across all managed channel buffers."""
        with self._lock:
            return {cid: buf.snapshot() for cid, buf in self._buffers.items()}

    def clear_all(self) -> None:
        """Clears all channel ring buffers."""
        with self._lock:
            for buf in self._buffers.values():
                buf.clear()
