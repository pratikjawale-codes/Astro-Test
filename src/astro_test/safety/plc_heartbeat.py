"""External Safety PLC Watchdog Heartbeat Packet Stream and Monitor.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 7.1).
Requirement: REQ-SAFE-001 (AstroBase Passive Supervisory Watchdog Heartbeat, Timeout < 200ms).
"""

from enum import IntFlag
import logging
import socket
import struct
import threading
import time
from typing import Callable
import zlib

logger = logging.getLogger("astro_test.safety.plc_heartbeat")

# Packet Protocol Definition: 60-byte Deterministic Binary Frame
# Format: !8sIQI32sI (Big-Endian network byte order)
# 8s: Magic Header (b'ASTRO_HB')
# I:  Sequence Number (uint32)
# Q:  Timestamp UTC Microseconds (uint64)
# I:  Operational Health Bitmask (uint32)
# 32s: Active Run ID (ASCII padded with null bytes)
# I:  CRC32 Checksum (uint32 over first 56 bytes)
HB_MAGIC = b"ASTRO_HB"
HB_FORMAT = "!8sIQI32sI"
HB_PACKET_SIZE = struct.calcsize(HB_FORMAT)  # Exactly 60 bytes


class HeartbeatHealthFlags(IntFlag):
    """Bitmask indicating AstroBase operational subsystems health."""

    NONE = 0
    PIPELINE_RUNNING = 1 << 0
    STORAGE_HEALTHY = 1 << 1
    WATCHDOG_ALIVE = 1 << 2
    NO_BUFFER_OVERFLOW = 1 << 3
    NO_CRITICAL_ALARM = 1 << 4
    ESTOP_OK = 1 << 5
    ALL_HEALTHY = (1 << 6) - 1


class PlcHeartbeatPacket:
    """Fixed-size deterministic binary heartbeat packet emitted to Safety PLC."""

    def __init__(
        self,
        sequence: int,
        timestamp_us: int,
        health_flags: int,
        run_id: str = "IDLE",
    ) -> None:
        self.sequence = sequence
        self.timestamp_us = timestamp_us
        self.health_flags = health_flags
        self.run_id = run_id

    def pack(self) -> bytes:
        """Packs packet fields into a 60-byte frame with CRC32."""
        run_bytes = self.run_id.encode("ascii", errors="replace")[:32].ljust(32, b"\x00")
        payload = struct.pack("!8sIQI32s", HB_MAGIC, self.sequence, self.timestamp_us, self.health_flags, run_bytes)
        crc = zlib.crc32(payload) & 0xFFFFFFFF
        return struct.pack(HB_FORMAT, HB_MAGIC, self.sequence, self.timestamp_us, self.health_flags, run_bytes, crc)

    @classmethod
    def unpack(cls, data: bytes) -> "PlcHeartbeatPacket":
        """Unpacks 60-byte frame and validates magic header and CRC32."""
        if len(data) != HB_PACKET_SIZE:
            raise ValueError(f"Invalid packet size: expected {HB_PACKET_SIZE} bytes, got {len(data)}")

        magic, seq, ts_us, flags, run_bytes, received_crc = struct.unpack(HB_FORMAT, data)
        if magic != HB_MAGIC:
            raise ValueError(f"Invalid magic header: {magic!r}")

        calculated_crc = zlib.crc32(data[:-4]) & 0xFFFFFFFF
        if received_crc != calculated_crc:
            raise ValueError(f"CRC32 mismatch: calculated 0x{calculated_crc:08X}, received 0x{received_crc:08X}")

        run_id = run_bytes.decode("ascii", errors="replace").rstrip("\x00")
        return cls(sequence=seq, timestamp_us=ts_us, health_flags=flags, run_id=run_id)


class PlcHeartbeatEmitter:
    """
    Dedicated high-frequency UDP emitter continuously streaming heartbeat packets
    from AstroBase to the Safety PLC at 10–20 Hz (default 20 Hz = 50ms interval).
    If AstroBase crashes or stalls, emission ceases, triggering the PLC's hardware watchdog.
    """

    def __init__(
        self,
        target_host: str = "127.0.0.1",
        target_port: int = 5005,
        rate_hz: float = 20.0,
    ) -> None:
        self.target_host = target_host
        self.target_port = target_port
        self.rate_hz = rate_hz
        self.interval_s = 1.0 / rate_hz

        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._sequence = 0
        self._active_run_id = "IDLE"
        self._health_provider: Callable[[], int] | None = None

        self._total_emitted = 0
        self._lock = threading.Lock()

    def set_active_run_id(self, run_id: str) -> None:
        with self._lock:
            self._active_run_id = run_id

    def set_health_provider(self, provider: Callable[[], int]) -> None:
        self._health_provider = provider

    @property
    def total_emitted(self) -> int:
        return self._total_emitted

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Starts background heartbeat emission thread."""
        with self._lock:
            if self.is_running:
                return

            self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="PlcHeartbeatEmitter", daemon=True)
            self._thread.start()
            logger.info("PlcHeartbeatEmitter started -> %s:%d at %.1f Hz", self.target_host, self.target_port, self.rate_hz)

    def stop(self, timeout: float = 1.0) -> None:
        """Stops background heartbeat emission thread."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        if self._socket:
            try:
                self._socket.close()
            except OSError as exc:
                logger.warning("Error closing PLC heartbeat emitter socket: %s", exc, exc_info=True)
            self._socket = None
        logger.info("PlcHeartbeatEmitter stopped. Total packets emitted: %d", self._total_emitted)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            t0 = time.perf_counter()

            with self._lock:
                self._sequence += 1
                seq = self._sequence
                run_id = self._active_run_id

            flags = self._health_provider() if self._health_provider else int(HeartbeatHealthFlags.ALL_HEALTHY)
            ts_us = int(time.time() * 1_000_000)

            pkt = PlcHeartbeatPacket(sequence=seq, timestamp_us=ts_us, health_flags=flags, run_id=run_id)
            data = pkt.pack()

            if self._socket:
                try:
                    self._socket.sendto(data, (self.target_host, self.target_port))
                    self._total_emitted += 1
                except OSError as exc:
                    logger.warning("Heartbeat UDP send error: %s", exc)

            spent = time.perf_counter() - t0
            sleep_time = self.interval_s - spent
            if sleep_time > 0:
                time.sleep(sleep_time)


class SafetyPlcWatchdog:
    """
    Simulates or monitors the physical Safety PLC watchdog logic.
    Monitors heartbeat arrival intervals. If packet arrival exceeds `timeout_ms` (default 200ms),
    it autonomously trips the hardware abort signal to vent propellants and protect the stand.
    """

    def __init__(
        self,
        bind_host: str = "127.0.0.1",
        bind_port: int = 5005,
        timeout_ms: float = 200.0,
        on_abort_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.bind_host = bind_host
        self.bind_port = bind_port
        self.timeout_s = timeout_ms / 1000.0
        self.on_abort_callback = on_abort_callback

        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

        self._last_packet_time = 0.0
        self._last_sequence = 0
        self._packets_received = 0
        self._crc_errors = 0
        self._abort_tripped = False
        self._abort_reason = ""
        self._lock = threading.Lock()

    @property
    def packets_received(self) -> int:
        return self._packets_received

    @property
    def abort_tripped(self) -> bool:
        return self._abort_tripped

    @property
    def abort_reason(self) -> str:
        return self._abort_reason

    def start(self) -> None:
        """Starts background watchdog listening and timeout monitoring thread."""
        with self._lock:
            self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._socket.settimeout(0.05)  # 50ms socket poll timeout
            self._socket.bind((self.bind_host, self.bind_port))
            self._stop_event.clear()
            self._abort_tripped = False
            self._last_packet_time = time.perf_counter()
            self._thread = threading.Thread(target=self._monitor_loop, name="SafetyPlcWatchdog", daemon=True)
            self._thread.start()
            logger.info("SafetyPlcWatchdog listening on %s:%d (timeout=%.1f ms)", self.bind_host, self.bind_port, self.timeout_s * 1000.0)

    def stop(self, timeout: float = 1.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        if self._socket:
            try:
                self._socket.close()
            except OSError as exc:
                logger.warning("Error closing PLC heartbeat emitter socket: %s", exc, exc_info=True)
            self._socket = None

    def _monitor_loop(self) -> None:
        while not self._stop_event.is_set():
            # 1. Check for incoming packets
            try:
                data, _ = self._socket.recvfrom(128)
                pkt = PlcHeartbeatPacket.unpack(data)
                now = time.perf_counter()
                with self._lock:
                    self._last_packet_time = now
                    self._last_sequence = pkt.sequence
                    self._packets_received += 1
            except socket.timeout:
                pass
            except (OSError, ValueError, struct.error) as exc:
                with self._lock:
                    self._crc_errors += 1
                logger.warning("PLC watchdog packet parse error: %s", exc)

            # 2. Check watchdog expiration timeout
            now = time.perf_counter()
            with self._lock:
                if not self._abort_tripped and self._packets_received > 0:
                    gap = now - self._last_packet_time
                    if gap > self.timeout_s:
                        self._abort_tripped = True
                        self._abort_reason = (
                            f"PLC WATCHDOG TIMEOUT: No heartbeat packet received for {gap * 1000.0:.1f}ms "
                            f"(limit: {self.timeout_s * 1000.0:.1f}ms). Autonomous fail-safe abort triggered."
                        )
                        logger.critical(self._abort_reason)
                        if self.on_abort_callback:
                            try:
                                self.on_abort_callback(self._abort_reason)
                            except Exception as exc:
                                logger.error("Error in PLC abort callback: %s", exc, exc_info=True)
