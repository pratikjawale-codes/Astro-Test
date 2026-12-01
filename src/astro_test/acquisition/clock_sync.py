"""Multi-protocol clock synchronisation engines & service for ASTRO-TEST.

Supports the four industry DAQ timing standards plus honest unsynchronized host fallback:
- HOST_LOCAL: Unsynchronized local PC clock (FREE_RUNNING)
- NTP: RFC 5905 / SNTP 48-byte UDP exchange (plus optional Windows w32tm fallback)
- PTP_V2: IEEE 1588-2008 / IEEE 802.1AS gPTP / NI-DAQmx TSN hardware timestamps
- GPS_NMEA_PPS: NMEA-0183 ($GPZDA/$GNRMC/$GPGGA) + optional 1PPS edge alignment
- IRIG_B: 100-bit IEEE 1344 / IRIG-B BCD timecode frame encoder & decoder + PFI hardware routing
"""

from __future__ import annotations

import logging
import socket
import struct
import subprocess
import time
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Callable, Sequence

from pydantic import BaseModel, ConfigDict, Field

from astro_test.contracts.measurement import TimebaseDescriptor

logger = logging.getLogger("astro_test.acquisition.clock_sync")

_NTP_EPOCH_DELTA_S = 2208988800  # Seconds between 1900-01-01 (NTP epoch) and 1970-01-01 (Unix epoch)
_NS_PER_SEC = 1_000_000_000
_TWO_POW_32 = float(1 << 32)
_IRIG_POSITION_INDICES = frozenset({0, 9, 19, 29, 39, 49, 59, 69, 79, 89, 99})


class ClockSyncProtocol(str, Enum):
    """Supported clock synchronisation standards."""

    HOST_LOCAL = "HOST_LOCAL"
    NTP = "NTP"
    PTP_V2 = "PTP_V2"
    GPS_NMEA_PPS = "GPS_NMEA_PPS"
    IRIG_B = "IRIG_B"


class ClockSyncStatus(str, Enum):
    """Synchronisation health states."""

    LOCKED = "LOCKED"
    SYNCHRONIZED = "SYNCHRONIZED"
    HOLDOVER = "HOLDOVER"
    FREE_RUNNING = "FREE_RUNNING"
    DEGRADED = "DEGRADED"
    FAULT = "FAULT"
    UNAVAILABLE = "UNAVAILABLE"


class ClockSyncSnapshot(BaseModel):
    """Immutable clock synchronisation telemetry & provenance snapshot."""

    model_config = ConfigDict(frozen=True)

    protocol: ClockSyncProtocol = Field(default=ClockSyncProtocol.HOST_LOCAL)
    clock_id: str = Field(default="HOST:LOCAL")
    status: ClockSyncStatus = Field(default=ClockSyncStatus.FREE_RUNNING)
    is_synchronized: bool = Field(default=False)
    is_hardware_synced: bool = Field(default=False)
    offset_ns: float = Field(default=0.0, description="Clock correction (reference - host) in ns")
    mean_delay_ns: float = Field(default=0.0, description="Mean path or network delay in ns")
    jitter_ns: float = Field(default=0.0, description="Measured timing jitter std dev in ns")
    drift_ppm: float = Field(default=0.0, description="Estimated frequency skew in ppm")
    stratum_or_quality: str = Field(default="LOCAL_UNSYNC")
    reference_source: str = Field(default="Local PC System Clock")
    measured_at_utc: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    detail: str = Field(default="Unsynchronized local host system clock")

    def to_timebase_descriptor(
        self,
        nominal_rate_hz: float = 1000.0,
        source_device_id: str = "HOST-PC",
    ) -> TimebaseDescriptor:
        """Converts snapshot into canonical TimebaseDescriptor."""
        clk_map = {
            ClockSyncProtocol.HOST_LOCAL: "INTERNAL",
            ClockSyncProtocol.NTP: "NTP_RFC5905",
            ClockSyncProtocol.PTP_V2: "TSN_IEEE802_1AS",
            ClockSyncProtocol.GPS_NMEA_PPS: "GPS_NMEA_PPS",
            ClockSyncProtocol.IRIG_B: "IRIG_B",
        }
        if self.protocol == ClockSyncProtocol.GPS_NMEA_PPS and self.is_synchronized:
            sync_st = "GPS_LOCKED"
        elif self.protocol == ClockSyncProtocol.PTP_V2 and self.is_synchronized:
            sync_st = "TSN_LOCKED"
        elif self.is_synchronized:
            sync_st = "LOCKED"
        else:
            sync_st = "FREE_RUNNING"

        return TimebaseDescriptor(
            timebase_id=f"TB-{self.clock_id.replace(':', '-')}",
            source_device_id=source_device_id,
            clock_source=clk_map.get(self.protocol, "INTERNAL"),
            nominal_rate_hz=max(1.0, float(nominal_rate_hz)),
            epoch_utc=self.measured_at_utc,
            drift_ppm=self.drift_ppm,
            sync_status=sync_st,
        )


# ==============================================================================
# NTP (RFC 5905 / SNTPv4) Client
# ==============================================================================


def datetime_to_ntp_timestamp(dt: datetime) -> tuple[int, int]:
    """Converts a timezone-aware UTC datetime to (seconds_since_1900, fraction_2pow32)."""
    utc_dt = dt.astimezone(timezone.utc)
    unix_sec_float = utc_dt.timestamp()
    ntp_sec_float = unix_sec_float + _NTP_EPOCH_DELTA_S
    sec = int(ntp_sec_float)
    frac = int(round((ntp_sec_float - sec) * _TWO_POW_32)) & 0xFFFFFFFF
    return sec, frac


def ntp_timestamp_to_ns(sec: int, frac: int) -> int:
    """Converts NTP (seconds_since_1900, fraction_2pow32) to Unix epoch nanoseconds."""
    unix_sec = int(sec) - _NTP_EPOCH_DELTA_S
    frac_ns = int(round((float(frac) / _TWO_POW_32) * _NS_PER_SEC))
    return unix_sec * _NS_PER_SEC + frac_ns


def build_ntp_request_packet(t1_utc: datetime | None = None) -> tuple[bytes, int]:
    """Builds a 48-byte NTPv4 Client (LI=0, VN=4, Mode=3) packet and returns (bytes, t1_unix_ns)."""
    now = t1_utc or datetime.now(timezone.utc)
    t1_sec, t1_frac = datetime_to_ntp_timestamp(now)
    t1_ns = ntp_timestamp_to_ns(t1_sec, t1_frac)
    pkt = bytearray(48)
    pkt[0] = (0 << 6) | (4 << 3) | 3  # LI=0, VN=4, Mode=3 (Client)
    struct.pack_into("!II", pkt, 40, t1_sec, t1_frac)  # Transmit Timestamp
    return bytes(pkt), t1_ns


def parse_ntp_response_packet(payload: bytes, t1_unix_ns: int, t4_unix_ns: int) -> dict[str, Any]:
    """Parses a 48-byte NTP server response and computes RFC 5905 offset & round-trip delay."""
    if len(payload) < 48:
        raise ValueError(f"Invalid NTP packet length: expected >= 48 bytes, got {len(payload)}")

    first_byte = payload[0]
    leap_indicator = (first_byte >> 6) & 0x03
    version = (first_byte >> 3) & 0x07
    mode = first_byte & 0x07
    stratum = payload[1]
    precision_exp = struct.unpack_from("!b", payload, 3)[0]
    ref_id_raw = payload[12:16]

    if leap_indicator == 3 or stratum == 0 or stratum >= 16:
        ref_tag = ref_id_raw.decode("ascii", errors="replace").strip("\x00")
        raise ValueError(f"NTP server unsynchronized or Kiss-o'-Death (LI={leap_indicator}, stratum={stratum}, ref={ref_tag!r})")

    t2_sec, t2_frac, t3_sec, t3_frac = struct.unpack_from("!IIII", payload, 32)
    t2_ns = ntp_timestamp_to_ns(t2_sec, t2_frac)
    t3_ns = ntp_timestamp_to_ns(t3_sec, t3_frac)

    # RFC 5905: offset = ((t2 - t1) + (t3 - t4)) / 2, delay = (t4 - t1) - (t3 - t2)
    offset_ns = ((t2_ns - t1_unix_ns) + (t3_ns - t4_unix_ns)) / 2.0
    delay_ns = max(0.0, float((t4_unix_ns - t1_unix_ns) - (t3_ns - t2_ns)))
    precision_ns = (2.0 ** precision_exp) * _NS_PER_SEC if -32 <= precision_exp <= 0 else 1_000_000.0

    return {
        "version": version,
        "mode": mode,
        "stratum": stratum,
        "leap_indicator": leap_indicator,
        "offset_ns": offset_ns,
        "delay_ns": delay_ns,
        "precision_ns": precision_ns,
        "reference_id": ref_id_raw.decode("ascii", errors="replace").strip("\x00"),
    }


class NtpSyncClient:
    """RFC 5905 / SNTPv4 client measuring offset and delay over UDP port 123."""

    def __init__(self, server: str = "pool.ntp.org", port: int = 123, timeout_s: float = 1.5) -> None:
        self.server = server.strip() or "pool.ntp.org"
        self.port = int(port)
        self.timeout_s = float(timeout_s)

    def measure(self, samples: int = 3) -> ClockSyncSnapshot:
        """Executes UDP NTP exchanges and selects the minimum-delay sample per RFC 5905 filter."""
        sample_count = max(1, int(samples))
        measurements: list[dict[str, Any]] = []
        last_err: Exception | None = None

        for _ in range(sample_count):
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.settimeout(self.timeout_s)
                t1_dt = datetime.now(timezone.utc)
                req_pkt, t1_ns = build_ntp_request_packet(t1_dt)
                mono_start = time.monotonic_ns()
                sock.sendto(req_pkt, (self.server, self.port))
                resp_pkt, _ = sock.recvfrom(1024)
                mono_end = time.monotonic_ns()
                t4_ns = t1_ns + (mono_end - mono_start)
                parsed = parse_ntp_response_packet(resp_pkt, t1_unix_ns=t1_ns, t4_unix_ns=t4_ns)
                measurements.append(parsed)
            except Exception as exc:
                last_err = exc
            finally:
                sock.close()

        if not measurements:
            return ClockSyncSnapshot(
                protocol=ClockSyncProtocol.NTP,
                clock_id=f"NTP:{self.server}",
                status=ClockSyncStatus.UNAVAILABLE,
                is_synchronized=False,
                is_hardware_synced=False,
                stratum_or_quality="UNREACHABLE",
                reference_source=f"{self.server}:{self.port}",
                detail=f"NTP query to {self.server}:{self.port} failed: {last_err}",
            )

        best = min(measurements, key=lambda m: m["delay_ns"])
        offsets = [m["offset_ns"] for m in measurements]
        mean_offset = sum(offsets) / len(offsets)
        jitter = (sum((o - mean_offset) ** 2 for o in offsets) / len(offsets)) ** 0.5 if len(offsets) > 1 else 0.0
        abs_off_ms = abs(best["offset_ns"]) / 1e6
        status = ClockSyncStatus.LOCKED if abs_off_ms <= 50.0 else ClockSyncStatus.SYNCHRONIZED

        return ClockSyncSnapshot(
            protocol=ClockSyncProtocol.NTP,
            clock_id=f"NTP:{self.server}",
            status=status,
            is_synchronized=True,
            is_hardware_synced=False,
            offset_ns=best["offset_ns"],
            mean_delay_ns=best["delay_ns"],
            jitter_ns=jitter,
            drift_ppm=0.0,
            stratum_or_quality=f"Stratum {best['stratum']}",
            reference_source=f"{self.server}:{self.port}",
            detail=(
                f"NTP Stratum {best['stratum']} sync verified with {self.server}: "
                f"offset={best['offset_ns'] / 1e6:+.3f} ms, RTT={best['delay_ns'] / 1e6:.3f} ms"
            ),
        )


def query_windows_w32tm_status() -> dict[str, str] | None:
    """Best-effort OS diagnostic read from Windows w32tm service (read-only)."""
    try:
        proc = subprocess.run(
            ["w32tm", "/query", "/status"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None
        info: dict[str, str] = {}
        for line in proc.stdout.splitlines():
            if ":" in line:
                k, _, v = line.partition(":")
                info[k.strip()] = v.strip()
        return info or None
    except Exception:
        return None


# ==============================================================================
# GPS (NMEA-0183 + Optional 1PPS) Decoder
# ==============================================================================


def verify_nmea_checksum(sentence: str) -> bool:
    """Validates standard NMEA-0183 `$...*CS` XOR checksum."""
    s = sentence.strip()
    if not s.startswith("$") or "*" not in s:
        return False
    body, _, cs_hex = s[1:].partition("*")
    if len(cs_hex) < 2:
        return False
    try:
        expected = int(cs_hex[:2], 16)
    except ValueError:
        return False
    xor_val = 0
    for ch in body:
        xor_val ^= ord(ch)
    return xor_val == expected


def format_nmea_sentence(body: str) -> str:
    """Formats `$<body>*CS` with compliant NMEA-0183 XOR checksum."""
    clean = body.lstrip("$")
    xor_val = 0
    for ch in clean:
        xor_val ^= ord(ch)
    return f"${clean}*{xor_val:02X}"


def _parse_nmea_hhmmss(time_field: str) -> tuple[int, int, int, int]:
    if len(time_field) < 6:
        raise ValueError(f"Invalid NMEA UTC time field: {time_field!r}")
    hh = int(time_field[0:2])
    mm = int(time_field[2:4])
    ss = int(time_field[4:6])
    us = 0
    if "." in time_field:
        frac_str = time_field.split(".", 1)[1][:6].ljust(6, "0")
        us = int(frac_str)
    return hh, mm, ss, us


class GpsNmeaPpsDecoder:
    """Decodes NMEA-0183 UTC timing sentences ($GPZDA/$GPRMC/$GPGGA) and optional 1PPS edge residual."""

    def __init__(self, endpoint: str = "NMEA-STREAM", pps_terminal: str | None = None) -> None:
        self.endpoint = endpoint.strip() or "NMEA-STREAM"
        self.pps_terminal = pps_terminal.strip() if pps_terminal else None

    @staticmethod
    def parse_sentences(sentences: Sequence[str]) -> dict[str, Any]:
        """Parses validated NMEA-0183 sentences into UTC timestamp and fix quality."""
        utc_dt: datetime | None = None
        rmc_valid: bool | None = None
        fix_quality: int = 0
        satellites: int = 0
        hdop: float | None = None
        valid_frames = 0

        for raw in sentences:
            line = raw.strip()
            if not line or not verify_nmea_checksum(line):
                continue
            valid_frames += 1
            body = line[1:].split("*", 1)[0]
            fields = body.split(",")
            talker_msg = fields[0].upper()

            if talker_msg.endswith("ZDA") and len(fields) >= 5:
                try:
                    hh, mm, ss, us = _parse_nmea_hhmmss(fields[1])
                    day = int(fields[2])
                    month = int(fields[3])
                    year = int(fields[4])
                    utc_dt = datetime(year, month, day, hh, mm, ss, us, tzinfo=timezone.utc)
                except Exception:
                    pass
            elif talker_msg.endswith("RMC") and len(fields) >= 10:
                status_flag = fields[2].upper()
                rmc_valid = status_flag == "A"
                if rmc_valid and utc_dt is None and fields[1] and len(fields[9]) == 6:
                    try:
                        hh, mm, ss, us = _parse_nmea_hhmmss(fields[1])
                        dd = int(fields[9][0:2])
                        mo = int(fields[9][2:4])
                        yy = 2000 + int(fields[9][4:6])
                        utc_dt = datetime(yy, mo, dd, hh, mm, ss, us, tzinfo=timezone.utc)
                    except Exception:
                        pass
            elif talker_msg.endswith("GGA") and len(fields) >= 9:
                try:
                    fix_quality = int(fields[6] or 0)
                    satellites = int(fields[7] or 0) if fields[7] else 0
                    hdop = float(fields[8]) if fields[8] else None
                except Exception:
                    pass

        is_fix_ok = (utc_dt is not None) and ((rmc_valid is True) or (fix_quality > 0) or (rmc_valid is None))
        return {
            "valid_frames": valid_frames,
            "utc_dt": utc_dt,
            "is_fix_valid": is_fix_ok,
            "fix_quality": fix_quality,
            "satellites": satellites,
            "hdop": hdop,
        }

    def evaluate_sentences(
        self,
        sentences: Sequence[str],
        host_capture_utc: datetime | None = None,
        pps_residual_ns: float | None = None,
        pps_jitter_ns: float | None = None,
    ) -> ClockSyncSnapshot:
        """Evaluates parsed NMEA timing against host clock (+ measured 1PPS edge residual if available)."""
        parsed = self.parse_sentences(sentences)
        if parsed["valid_frames"] == 0:
            return ClockSyncSnapshot(
                protocol=ClockSyncProtocol.GPS_NMEA_PPS,
                clock_id=f"GPS:{self.endpoint}",
                status=ClockSyncStatus.UNAVAILABLE,
                is_synchronized=False,
                is_hardware_synced=False,
                stratum_or_quality="NO_VALID_NMEA",
                reference_source=self.endpoint,
                detail="No valid checksum-verified NMEA-0183 timing sentences received.",
            )

        if not parsed["is_fix_valid"] or parsed["utc_dt"] is None:
            return ClockSyncSnapshot(
                protocol=ClockSyncProtocol.GPS_NMEA_PPS,
                clock_id=f"GPS:{self.endpoint}",
                status=ClockSyncStatus.HOLDOVER,
                is_synchronized=False,
                is_hardware_synced=False,
                stratum_or_quality=f"NO_FIX (sats={parsed['satellites']})",
                reference_source=self.endpoint,
                detail="NMEA stream active but GNSS fix is void/unacquired (Status='V', Fix=0).",
            )

        host_dt = (host_capture_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        gps_dt: datetime = parsed["utc_dt"]
        coarse_offset_ns = (gps_dt - host_dt).total_seconds() * _NS_PER_SEC
        has_measured_pps = pps_residual_ns is not None
        eff_offset_ns = float(pps_residual_ns) if has_measured_pps else coarse_offset_ns
        is_pps_locked = has_measured_pps and abs(eff_offset_ns) < 50_000_000.0
        measured_jitter_ns = float(pps_jitter_ns) if pps_jitter_ns is not None else 0.0
        clk_id = f"GPS:{self.endpoint}+{self.pps_terminal}" if self.pps_terminal else f"GPS:{self.endpoint}"

        if is_pps_locked:
            pps_desc = f" aligned to measured 1PPS on {self.pps_terminal}" if self.pps_terminal else " aligned to measured 1PPS"
            stratum_suffix = " + 1PPS"
        elif self.pps_terminal and not has_measured_pps:
            pps_desc = f" (1PPS terminal '{self.pps_terminal}' configured; no 1PPS residual measured — NMEA coarse sync only)"
            stratum_suffix = ", NMEA-only; 1PPS unmeasured"
        elif has_measured_pps:
            pps_desc = f" (1PPS residual {eff_offset_ns:+.1f} ns exceeds lock tolerance)"
            stratum_suffix = ", 1PPS out-of-lock"
        else:
            pps_desc = ""
            stratum_suffix = ""

        return ClockSyncSnapshot(
            protocol=ClockSyncProtocol.GPS_NMEA_PPS,
            clock_id=clk_id,
            status=ClockSyncStatus.LOCKED if is_pps_locked else ClockSyncStatus.SYNCHRONIZED,
            is_synchronized=True,
            is_hardware_synced=is_pps_locked,
            offset_ns=eff_offset_ns,
            mean_delay_ns=0.0,
            jitter_ns=measured_jitter_ns,
            drift_ppm=0.0,
            stratum_or_quality=f"Fix={parsed['fix_quality'] or 1} ({parsed['satellites']} sats{stratum_suffix})",
            reference_source=self.pps_terminal or self.endpoint,
            detail=f"GNSS NMEA UTC {gps_dt.isoformat()} verified ({parsed['satellites']} sats){pps_desc}.",
        )

    def probe_tcp_endpoint(self, host: str, port: int, timeout_s: float = 1.5) -> ClockSyncSnapshot:
        """Connects to a gpsd/TCP NMEA-0183 feed, collects sentences, and evaluates UTC lock."""
        lines: list[str] = []
        capture_utc = datetime.now(timezone.utc)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(min(0.25, max(0.05, float(timeout_s))))
            sock.connect((host, int(port)))
            chunks: list[bytes] = []
            watch_sent = False
            deadline = time.monotonic() + float(timeout_s)
            while time.monotonic() < deadline:
                try:
                    data = sock.recv(4096)
                    if not data:
                        break
                    chunks.append(data)
                    capture_utc = datetime.now(timezone.utc)
                    joined = b"".join(chunks).decode("ascii", errors="ignore")
                    lines = [ln for ln in joined.splitlines() if ln.strip().startswith("$") and "*" in ln]
                    if len(lines) >= 2 and joined.endswith(("\n", "\r")):
                        break
                except TimeoutError:
                    if not watch_sent and not chunks:
                        watch_sent = True
                        try:
                            sock.sendall(b'?WATCH={"enable":true,"nmea":true}\n')
                        except OSError:
                            break
                        sock.settimeout(max(0.1, deadline - time.monotonic()))
                        continue
                    break
                except ConnectionResetError:
                    # Remote may close immediately after flushing NMEA burst (Windows WSAECONNRESET)
                    break

            if not lines and chunks:
                joined = b"".join(chunks).decode("ascii", errors="ignore")
                lines = [ln for ln in joined.splitlines() if ln.strip().startswith("$")]
        except Exception as exc:
            return ClockSyncSnapshot(
                protocol=ClockSyncProtocol.GPS_NMEA_PPS,
                clock_id=f"GPS:{host}:{port}",
                status=ClockSyncStatus.UNAVAILABLE,
                is_synchronized=False,
                is_hardware_synced=False,
                stratum_or_quality="UNREACHABLE",
                reference_source=f"{host}:{port}",
                detail=f"Unable to read NMEA stream from {host}:{port}: {exc}",
            )
        finally:
            sock.close()
        return self.evaluate_sentences(lines, host_capture_utc=capture_utc)


# ==============================================================================
# IRIG-B (IEEE 1344) 100-bit Frame Encoder & Decoder
# ==============================================================================


def _encode_bcd_field(value: int, bit_weights: Sequence[tuple[int, int]], bits: list[int]) -> None:
    remaining = int(value)
    for idx, weight in sorted(bit_weights, key=lambda pair: pair[1], reverse=True):
        if remaining >= weight:
            bits[idx] = 1
            remaining -= weight


def _decode_bcd_field(bits: Sequence[int], bit_weights: Sequence[tuple[int, int]]) -> int:
    return sum(weight for idx, weight in bit_weights if bits[idx])


def encode_irig_b_frame(dt: datetime, time_quality: int = 0) -> list[int]:
    """Encodes a 100-bit IEEE 1344 IRIG-B 1-second BCD + Time Quality timecode frame."""
    utc_dt = dt.astimezone(timezone.utc)
    bits = [0] * 100
    for idx in _IRIG_POSITION_INDICES:
        bits[idx] = 1  # Position reference marker (0.8 * Ts pulse width)

    doy = utc_dt.timetuple().tm_yday
    yy = utc_dt.year % 100
    sbs = utc_dt.hour * 3600 + utc_dt.minute * 60 + utc_dt.second

    # Seconds (bits 1..4 = units, bits 6..8 = tens)
    _encode_bcd_field(utc_dt.second % 10, [(1, 1), (2, 2), (3, 4), (4, 8)], bits)
    _encode_bcd_field(utc_dt.second // 10, [(6, 1), (7, 2), (8, 4)], bits)
    # Minutes (bits 10..13 = units, bits 15..17 = tens)
    _encode_bcd_field(utc_dt.minute % 10, [(10, 1), (11, 2), (12, 4), (13, 8)], bits)
    _encode_bcd_field(utc_dt.minute // 10, [(15, 1), (16, 2), (17, 4)], bits)
    # Hours (bits 20..23 = units, bits 25..26 = tens)
    _encode_bcd_field(utc_dt.hour % 10, [(20, 1), (21, 2), (22, 4), (23, 8)], bits)
    _encode_bcd_field(utc_dt.hour // 10, [(25, 1), (26, 2)], bits)
    # Day of Year (bits 30..33 = units, 35..38 = tens, 40..41 = hundreds)
    _encode_bcd_field(doy % 10, [(30, 1), (31, 2), (32, 4), (33, 8)], bits)
    _encode_bcd_field((doy // 10) % 10, [(35, 1), (36, 2), (37, 4), (38, 8)], bits)
    _encode_bcd_field(doy // 100, [(40, 1), (41, 2)], bits)
    # IEEE 1344 Year (bits 50..53 = units, 55..58 = tens)
    _encode_bcd_field(yy % 10, [(50, 1), (51, 2), (52, 4), (53, 8)], bits)
    _encode_bcd_field(yy // 10, [(55, 1), (56, 2), (57, 4), (58, 8)], bits)
    # IEEE 1344 Time Quality nibble (bits 71..74, 0=locked <100 ns, 15=unlocked/fault)
    tq = max(0, min(15, int(time_quality)))
    for shift in range(4):
        bits[71 + shift] = (tq >> shift) & 1
    # Straight Binary Seconds (17 bits across indices 80..88 and 90..97)
    sbs_indices = [80, 81, 82, 83, 84, 85, 86, 87, 88, 90, 91, 92, 93, 94, 95, 96, 97]
    for shift, idx in enumerate(sbs_indices):
        bits[idx] = (sbs >> shift) & 1

    return bits


class IrigBDecoder:
    """Decodes 100-bit IEEE 1344 IRIG-B frames and evaluates hardware terminal alignment."""

    _TQ_ACCURACY_NS = {
        0: 100.0,
        1: 1_000.0,
        2: 10_000.0,
        3: 100_000.0,
        4: 1_000_000.0,
        5: 10_000_000.0,
    }

    def __init__(self, terminal: str = "PFI0") -> None:
        self.terminal = terminal.strip() or "PFI0"

    @staticmethod
    def decode_frame(bits: Sequence[int], reference_year: int | None = None) -> dict[str, Any]:
        """Validates markers & decodes UTC timestamp + IEEE 1344 Time Quality from 100 bits."""
        if len(bits) != 100:
            raise ValueError(f"IRIG-B frame must have exactly 100 bits, got {len(bits)}")
        norm_bits = [1 if int(b) else 0 for b in bits]
        missing_markers = [i for i in sorted(_IRIG_POSITION_INDICES) if norm_bits[i] != 1]
        if missing_markers:
            raise ValueError(f"Invalid IRIG-B frame markers missing at bit indices: {missing_markers}")

        sec = _decode_bcd_field(norm_bits, [(1, 1), (2, 2), (3, 4), (4, 8), (6, 10), (7, 20), (8, 40)])
        minute = _decode_bcd_field(norm_bits, [(10, 1), (11, 2), (12, 4), (13, 8), (15, 10), (16, 20), (17, 40)])
        hour = _decode_bcd_field(norm_bits, [(20, 1), (21, 2), (22, 4), (23, 8), (25, 10), (26, 20)])
        doy = _decode_bcd_field(
            norm_bits,
            [(30, 1), (31, 2), (32, 4), (33, 8), (35, 10), (36, 20), (37, 40), (38, 80), (40, 100), (41, 200)],
        )
        yy = _decode_bcd_field(
            norm_bits,
            [(50, 1), (51, 2), (52, 4), (53, 8), (55, 10), (56, 20), (57, 40), (58, 80)],
        )
        tq = sum((norm_bits[71 + shift] << shift) for shift in range(4))

        if not (0 <= sec <= 59 and 0 <= minute <= 59 and 0 <= hour <= 23 and 1 <= doy <= 366):
            raise ValueError(f"Decoded invalid IRIG-B time fields: doy={doy} {hour:02d}:{minute:02d}:{sec:02d}")

        base_century = ((reference_year or datetime.now(timezone.utc).year) // 100) * 100
        full_year = base_century + yy
        utc_dt = datetime(full_year, 1, 1, hour, minute, sec, tzinfo=timezone.utc) + timedelta(days=doy - 1)

        return {
            "utc_dt": utc_dt,
            "day_of_year": doy,
            "year": full_year,
            "time_quality": tq,
        }

    def evaluate_frame(
        self,
        bits: Sequence[int],
        host_capture_utc: datetime | None = None,
    ) -> ClockSyncSnapshot:
        """Evaluates decoded IRIG-B frame against host time & reports IEEE 1344 lock status."""
        try:
            decoded = self.decode_frame(bits)
        except Exception as exc:
            return ClockSyncSnapshot(
                protocol=ClockSyncProtocol.IRIG_B,
                clock_id=f"IRIG-B:{self.terminal}",
                status=ClockSyncStatus.FAULT,
                is_synchronized=False,
                is_hardware_synced=False,
                stratum_or_quality="FRAME_ERROR",
                reference_source=self.terminal,
                detail=f"IRIG-B decode error: {exc}",
            )

        tq = decoded["time_quality"]
        host_dt = (host_capture_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        offset_ns = (decoded["utc_dt"] - host_dt).total_seconds() * _NS_PER_SEC
        is_locked = tq <= 4
        status = ClockSyncStatus.LOCKED if tq <= 2 else (ClockSyncStatus.HOLDOVER if tq < 15 else ClockSyncStatus.FAULT)
        est_jitter = self._TQ_ACCURACY_NS.get(tq, 50_000_000.0)

        return ClockSyncSnapshot(
            protocol=ClockSyncProtocol.IRIG_B,
            clock_id=f"IRIG-B:{self.terminal}",
            status=status,
            is_synchronized=is_locked,
            is_hardware_synced=is_locked,
            offset_ns=offset_ns,
            mean_delay_ns=0.0,
            jitter_ns=est_jitter,
            drift_ppm=0.0,
            stratum_or_quality=f"IEEE-1344 TQ={tq}",
            reference_source=self.terminal,
            detail=(
                f"IRIG-B frame decoded on {self.terminal}: {decoded['utc_dt'].isoformat()}, "
                f"TimeQuality={tq}, offset={offset_ns / 1e6:+.3f} ms"
            ),
        )


# ==============================================================================
# Central Clock Synchronisation Service
# ==============================================================================


class ClockSyncService:
    """
    Governs active timebase synchronisation across acquisition sources and run provenance.
    Computes offset-corrected UTC timestamps and provides honest lock diagnostics.
    """

    def __init__(self) -> None:
        self.protocol: ClockSyncProtocol = ClockSyncProtocol.HOST_LOCAL
        self.ntp_server: str = "pool.ntp.org"
        self.ntp_port: int = 123
        self.ptp_domain: int = 0
        self.gps_endpoint: str = "127.0.0.1:2947"
        self.gps_pps_terminal: str | None = None
        self.irig_terminal: str = "PFI0"
        self.ni_sample_clock_source: str = "OnboardClock"
        self.ni_reference_clock_source: str | None = None
        self.ni_reference_clock_rate_hz: float | None = 10_000_000.0

        self._anchor_mono_ns: int = time.monotonic_ns()
        self._anchor_utc: datetime = datetime.now(timezone.utc)
        self._snapshot: ClockSyncSnapshot = self._build_host_local_snapshot()
        self._listeners: list[Callable[[ClockSyncSnapshot], None]] = []

    @property
    def snapshot(self) -> ClockSyncSnapshot:
        return self._snapshot

    @property
    def active_clock_id(self) -> str:
        return self._snapshot.clock_id

    def add_listener(self, cb: Callable[[ClockSyncSnapshot], None]) -> None:
        if cb not in self._listeners:
            self._listeners.append(cb)

    def _publish(self, snap: ClockSyncSnapshot) -> ClockSyncSnapshot:
        self._snapshot = snap
        self._anchor_mono_ns = time.monotonic_ns()
        self._anchor_utc = datetime.now(timezone.utc) + timedelta(microseconds=snap.offset_ns / 1000.0)
        for cb in list(self._listeners):
            try:
                cb(snap)
            except Exception as exc:
                logger.debug("ClockSyncService listener error: %s", exc)
        return snap

    @staticmethod
    def _build_host_local_snapshot(reason: str | None = None) -> ClockSyncSnapshot:
        return ClockSyncSnapshot(
            protocol=ClockSyncProtocol.HOST_LOCAL,
            clock_id="HOST:LOCAL_SYSTEM",
            status=ClockSyncStatus.FREE_RUNNING,
            is_synchronized=False,
            is_hardware_synced=False,
            offset_ns=0.0,
            mean_delay_ns=0.0,
            jitter_ns=0.0,
            drift_ppm=0.0,
            stratum_or_quality="LOCAL_UNSYNC",
            reference_source="Host OS Wall Clock",
            detail=reason or "Using local PC wall clock (no external IRIG/GPS/NTP/PTPv2 sync configured).",
        )

    def synchronized_now_utc(self) -> datetime:
        """Returns current UTC corrected using the active clock discipline offset."""
        delta_ns = time.monotonic_ns() - self._anchor_mono_ns
        scale = 1.0 + (self._snapshot.drift_ppm * 1e-6)
        corrected_delta_us = (delta_ns * scale) / 1000.0
        return self._anchor_utc + timedelta(microseconds=corrected_delta_us)

    def map_monotonic_ns_to_utc(self, mono_ns: int) -> datetime:
        """Converts a monotonic sample timestamp into the active synchronized UTC timeline."""
        delta_ns = int(mono_ns) - self._anchor_mono_ns
        scale = 1.0 + (self._snapshot.drift_ppm * 1e-6)
        return self._anchor_utc + timedelta(microseconds=(delta_ns * scale) / 1000.0)

    def apply_ntp_sync(self, server: str | None = None, port: int = 123, samples: int = 3) -> ClockSyncSnapshot:
        self.protocol = ClockSyncProtocol.NTP
        if server:
            self.ntp_server = server.strip()
        self.ntp_port = int(port)
        client = NtpSyncClient(server=self.ntp_server, port=self.ntp_port)
        return self._publish(client.measure(samples=samples))

    def apply_gps_sentences(
        self,
        sentences: Sequence[str],
        endpoint: str = "NMEA-STREAM",
        pps_terminal: str | None = None,
        pps_residual_ns: float | None = None,
        pps_jitter_ns: float | None = None,
    ) -> ClockSyncSnapshot:
        self.protocol = ClockSyncProtocol.GPS_NMEA_PPS
        self.gps_endpoint = endpoint
        self.gps_pps_terminal = pps_terminal
        decoder = GpsNmeaPpsDecoder(endpoint=endpoint, pps_terminal=pps_terminal)
        return self._publish(
            decoder.evaluate_sentences(sentences, pps_residual_ns=pps_residual_ns, pps_jitter_ns=pps_jitter_ns)
        )

    def apply_irig_b_frame(self, bits: Sequence[int], terminal: str = "PFI0") -> ClockSyncSnapshot:
        self.protocol = ClockSyncProtocol.IRIG_B
        self.irig_terminal = terminal
        decoder = IrigBDecoder(terminal=terminal)
        return self._publish(decoder.evaluate_frame(bits))

    def apply_ptp_hardware_sync(self, adapter: Any | None = None, domain: int = 0) -> ClockSyncSnapshot:
        """Probes attached DAQ adapter (NI-DAQmx TSN / IEEE 1588) or OS PTP state honestly."""
        self.protocol = ClockSyncProtocol.PTP_V2
        self.ptp_domain = int(domain)

        if adapter is not None and hasattr(adapter, "get_tsn_sync_report"):
            try:
                tsn_rep = adapter.get_tsn_sync_report()
                diag = adapter.diagnostics() if hasattr(adapter, "diagnostics") else None
                is_hil_mock = bool(diag is not None and not getattr(diag, "eligible_for_physical_acquisition", False))
                hw_caps: dict[str, Any] = {}
                if hasattr(adapter, "backend") and hasattr(adapter.backend, "probe_device_clock_capabilities"):
                    dev_id = getattr(adapter, "_connected_device_id", None) or getattr(tsn_rep, "chassis_id", "")
                    hw_caps = adapter.backend.probe_device_clock_capabilities(dev_id) or {}

                # On physical hardware without hardware timestamp engines & without external ref clock, report honestly
                if (
                    not is_hil_mock
                    and hw_caps.get("probed") is True
                    and int(hw_caps.get("num_timestamp_engines", 0)) == 0
                    and not self.ni_reference_clock_source
                ):
                    return self._publish(
                        ClockSyncSnapshot(
                            protocol=ClockSyncProtocol.PTP_V2,
                            clock_id=f"HOST:{tsn_rep.chassis_id}",
                            status=ClockSyncStatus.FREE_RUNNING,
                            is_synchronized=False,
                            is_hardware_synced=False,
                            offset_ns=0.0,
                            mean_delay_ns=0.0,
                            jitter_ns=0.0,
                            drift_ppm=0.0,
                            stratum_or_quality="NO_HW_TS_ENGINE",
                            reference_source=tsn_rep.chassis_id,
                            detail=(
                                f"Device '{tsn_rep.chassis_id}' reports 0 IEEE 802.1AS hardware timestamp engines; "
                                "falling back to host-paced UTC unless a hardware Reference Clock is configured."
                            ),
                        )
                    )

                sync_state_val = tsn_rep.sync_state.value
                status = {
                    "LOCKED": ClockSyncStatus.LOCKED,
                    "HOLDOVER": ClockSyncStatus.HOLDOVER,
                    "FAULT": ClockSyncStatus.FAULT,
                }.get(sync_state_val, ClockSyncStatus.FREE_RUNNING)
                label_suffix = " (HIL Mock)" if is_hil_mock else " (Hardware)"
                return self._publish(
                    ClockSyncSnapshot(
                        protocol=ClockSyncProtocol.PTP_V2,
                        clock_id=f"PTPv2:{tsn_rep.chassis_id}",
                        status=status,
                        is_synchronized=bool(tsn_rep.is_synchronized),
                        is_hardware_synced=bool(tsn_rep.is_synchronized and not is_hil_mock),
                        offset_ns=float(tsn_rep.offset_from_master_ns),
                        mean_delay_ns=float(tsn_rep.mean_path_delay_ns),
                        jitter_ns=float(tsn_rep.sync_jitter_ns),
                        drift_ppm=float(tsn_rep.clock_skew_ppm),
                        stratum_or_quality=f"GM {tsn_rep.grandmaster_id}{label_suffix}",
                        reference_source=f"{tsn_rep.chassis_id} (Domain {self.ptp_domain})",
                        detail=(
                            f"IEEE 802.1AS / PTPv2 {sync_state_val}{label_suffix}: "
                            f"offset={tsn_rep.offset_from_master_ns:+.1f} ns, "
                            f"delay={tsn_rep.mean_path_delay_ns:.1f} ns"
                        ),
                    )
                )
            except Exception as exc:
                logger.warning("Failed to query PTP/TSN adapter state: %s", exc)

        # No NI TSN chassis connected -> inspect OS w32tm PTP/NTP status if available, else UNAVAILABLE
        w32 = query_windows_w32tm_status()
        if w32 and "PTP" in str(w32.get("Source", "")).upper():
            return self._publish(
                ClockSyncSnapshot(
                    protocol=ClockSyncProtocol.PTP_V2,
                    clock_id="PTPv2:OS_NIC",
                    status=ClockSyncStatus.SYNCHRONIZED,
                    is_synchronized=True,
                    is_hardware_synced=False,
                    stratum_or_quality=w32.get("Stratum", "PTP"),
                    reference_source=w32.get("Source", "Windows Time PTP"),
                    detail=f"OS PTP time source active: {w32.get('Source', 'PTP')}",
                )
            )

        return self._publish(
            ClockSyncSnapshot(
                protocol=ClockSyncProtocol.PTP_V2,
                clock_id="PTPv2:UNATTACHED",
                status=ClockSyncStatus.UNAVAILABLE,
                is_synchronized=False,
                is_hardware_synced=False,
                stratum_or_quality="NO_GM_DETECTED",
                reference_source=f"Domain {self.ptp_domain}",
                detail="No NI TSN chassis or PTPv2 Grandmaster reachable on local host.",
            )
        )

    def probe_active_sync(self, protocol: ClockSyncProtocol | None = None, adapter: Any | None = None) -> ClockSyncSnapshot:
        """Probes or refreshes the chosen clock synchronisation protocol."""
        target = protocol or self.protocol
        self.protocol = target

        if target == ClockSyncProtocol.HOST_LOCAL:
            return self._publish(self._build_host_local_snapshot())
        if target == ClockSyncProtocol.NTP:
            return self.apply_ntp_sync(server=self.ntp_server, port=self.ntp_port)
        if target == ClockSyncProtocol.PTP_V2:
            return self.apply_ptp_hardware_sync(adapter=adapter, domain=self.ptp_domain)
        if target == ClockSyncProtocol.GPS_NMEA_PPS:
            if ":" in self.gps_endpoint:
                host, _, port_str = self.gps_endpoint.rpartition(":")
                if host and port_str.isdigit():
                    return self._publish(
                        GpsNmeaPpsDecoder(self.gps_endpoint, self.gps_pps_terminal).probe_tcp_endpoint(host, int(port_str))
                    )
            return self._publish(
                ClockSyncSnapshot(
                    protocol=ClockSyncProtocol.GPS_NMEA_PPS,
                    clock_id=f"GPS:{self.gps_endpoint}",
                    status=ClockSyncStatus.UNAVAILABLE,
                    is_synchronized=False,
                    is_hardware_synced=False,
                    stratum_or_quality="AWAITING_NMEA",
                    reference_source=self.gps_endpoint,
                    detail="Configure a host:port NMEA TCP stream or feed NMEA sentences from receiver.",
                )
            )
        if target == ClockSyncProtocol.IRIG_B:
            return self._publish(
                ClockSyncSnapshot(
                    protocol=ClockSyncProtocol.IRIG_B,
                    clock_id=f"IRIG-B:{self.irig_terminal}",
                    status=ClockSyncStatus.UNAVAILABLE,
                    is_synchronized=False,
                    is_hardware_synced=False,
                    stratum_or_quality="AWAITING_FRAME",
                    reference_source=self.irig_terminal,
                    detail=(
                        f"IRIG-B terminal '{self.irig_terminal}' configured; waiting for decoded 100-bit IEEE 1344 frame."
                    ),
                )
            )
        return self._publish(self._build_host_local_snapshot())
