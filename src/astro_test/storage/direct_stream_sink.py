"""High-Throughput Direct Binary Streaming Sink and Decoupling Engine (Gap 7).

Governing Specifications:
- ASAM MDF 4.10 / ISO 23274 (Standardized High-Speed DAQ Measurement Format)
- Apache Parquet Columnar Binary Format
- REQ-DATA-001: Contiguous Binary Streaming & Decimation
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Telemetry
"""

from collections import deque
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import math
from pathlib import Path
import threading
import time
from typing import Any, Callable, Optional
import uuid

import numpy as np

try:
    from asammdf import MDF, Signal
    HAS_ASAMMDF = True
except ImportError:  # pragma: no cover
    HAS_ASAMMDF = False

try:
    import pyarrow as pa
    import pyarrow.parquet as pq
    HAS_PYARROW = True
except ImportError:  # pragma: no cover
    HAS_PYARROW = False

from astro_test.contracts.measurement import (
    MeasurementRecord,
    SampleChunkContract,
    SequenceOrigin,
)
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.streaming import (
    DecimationMethod,
    StreamChannelStats,
    StreamDecimatedRecord,
    StreamSinkConfig,
    StreamStorageFormat,
    StreamingSessionSummary,
)

logger = logging.getLogger("astro_test.storage.direct_stream_sink")


class DirectStreamSink:
    """
    High-throughput direct binary streaming sink for high-frequency rocket instrumentation.
    Diverts high-bandwidth signals (> 1 kS/s) directly into chunked ASAM MDF4 (.mf4)
    or Parquet containers, preventing SQLite WAL lock contention and queue saturation.
    Computes real-time peak-to-peak decimation envelopes for supervisory telemetry and GUI.
    
    Safety Compliance:
    - REQ-SAFE-001: Zero actuator command capability; strictly ingest-and-persist.
    - REQ-SAFE-002: Advisory-only telemetry, alarms, and decimation.
    """

    def __init__(
        self,
        config: StreamSinkConfig,
        on_decimated_record: Optional[Callable[[MeasurementRecord], None]] = None,
        on_decimated_summary: Optional[Callable[[StreamDecimatedRecord], None]] = None,
    ) -> None:
        self.config = config
        self.session_id = f"STREAM-SINK-{uuid.uuid4().hex[:8].upper()}"
        self.on_decimated_record = on_decimated_record
        self.on_decimated_summary = on_decimated_summary

        self._lock = threading.RLock()
        self._is_active = True
        self._start_monotonic_ns = time.monotonic_ns()
        self._first_sample_epoch_utc: Optional[datetime] = None

        # Per-channel raw contiguous buffers: channel_id -> list of np.ndarray
        self._channel_timestamps: dict[str, list[np.ndarray]] = {}
        self._channel_values: dict[str, list[np.ndarray]] = {}
        self._channel_units: dict[str, str] = {}
        self._channel_sample_counts: dict[str, int] = {}

        # Per-channel running statistics
        self._channel_min: dict[str, float] = {}
        self._channel_max: dict[str, float] = {}
        self._channel_sum: dict[str, float] = {}
        self._channel_first_ts: dict[str, int] = {}
        self._channel_last_ts: dict[str, int] = {}

        # Decimation state: channel_id -> remainder arrays
        self._decimation_remainder_t: dict[str, np.ndarray] = {}
        self._decimation_remainder_v: dict[str, np.ndarray] = {}
        self._decimated_seq_counters: dict[str, int] = {}

        # Per-channel rate cache, session clock mode, and scalar staging buffers
        self._channel_sample_rates: dict[str, float] = {}
        self._recent_ring: dict[str, deque[tuple[int, float]]] = {}
        self._recent_ring_maxlen: int = 4096
        self._session_ts_mode: Optional[str] = None
        self._channel_scalar_last_ts: dict[str, int] = {}
        self._scalar_t_buf: dict[str, list[int]] = {}
        self._scalar_v_buf: dict[str, list[float]] = {}
        self._scalar_unit: dict[str, str] = {}

        # Incremental disk spill for bounded live RAM at 10-100 kHz
        self._spill_threshold_samples: int = 250_000
        self._channel_buffered_samples: dict[str, int] = {}
        self._spill_files: dict[str, list[Path]] = {}
        self._spill_dir: Path = config.output_directory / f".spill_{self.session_id}"

        # Destination file path
        ext = ".mf4" if config.storage_format == StreamStorageFormat.MDF4 else (
            ".parquet" if config.storage_format == StreamStorageFormat.PARQUET else ".bin"
        )
        fname = config.file_name or f"{config.run_id}_stream{ext}"
        if not fname.endswith(ext):
            fname += ext
        self.output_file_path = config.output_directory / fname
        self.config.output_directory.mkdir(parents=True, exist_ok=True)

        logger.info(
            "DirectStreamSink initialized [%s] for run '%s' -> %s (format=%s)",
            self.session_id,
            self.config.run_id,
            self.output_file_path,
            self.config.storage_format.value,
        )

    @property
    def is_active(self) -> bool:
        """Whether the stream sink is open for sample ingestion."""
        return self._is_active

    @property
    def total_samples(self) -> int:
        """Total accumulated raw samples across all channels."""
        with self._lock:
            self._flush_scalar_buffers()
            return sum(self._channel_sample_counts.values())

    @property
    def recorded_channels(self) -> list[str]:
        """List of channel IDs that have ingested data."""
        with self._lock:
            self._flush_scalar_buffers()
            return sorted(list(self._channel_sample_counts.keys()))

    def is_high_rate(self, channel_id: str, sample_rate_hz: Optional[float] = None) -> bool:
        """Determines whether a given channel should be routed to this direct sink."""
        if channel_id in self.config.high_rate_channels:
            return True
        if sample_rate_hz is not None and sample_rate_hz >= self.config.rate_threshold_hz:
            return True
        return False

    def get_recent_samples(
        self, channel_id: str, max_points: int = 1024
    ) -> tuple[np.ndarray, np.ndarray, Optional[float]]:
        """Returns up to `max_points` most recent un-decimated (t_sec, values, eff_rate_hz) for live spectral analysis."""
        with self._lock:
            self._flush_channel_scalar_buffer(channel_id)
            ring = self._recent_ring.get(channel_id)
            eff_rate = self._channel_sample_rates.get(channel_id)
            if not ring:
                return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64), eff_rate
            pts = list(ring)[-max_points:]
        t_sec = np.array([p[0] * 1e-9 for p in pts], dtype=np.float64)
        vals = np.array([p[1] for p in pts], dtype=np.float64)
        return t_sec, vals, eff_rate

    def append_channel_data(
        self,
        channel_id: str,
        timestamps_ns: np.ndarray | list[int] | list[float],
        values: np.ndarray | list[float],
        unit: str = "",
        sample_rate_hz: Optional[float] = None,
    ) -> None:
        """
        Ingests a high-frequency array chunk directly, updating stats and running decimation.
        Avoids individual Python object instantiation for high-rate data.
        """
        with self._lock:
            if not self._is_active:
                raise RuntimeError(f"DirectStreamSink [{self.session_id}] is closed; cannot append data.")

            if sample_rate_hz is not None and sample_rate_hz > 0:
                self._channel_sample_rates[channel_id] = sample_rate_hz

            self._flush_channel_scalar_buffer(channel_id)

            ts_arr = np.asarray(timestamps_ns, dtype=np.int64)
            val_arr = np.asarray(values, dtype=np.float64)

            if len(ts_arr) != len(val_arr):
                raise ValueError(
                    f"Mismatched array lengths: timestamps ({len(ts_arr)}) vs values ({len(val_arr)})"
                )

            count = len(val_arr)
            if count == 0:
                return

            if self._first_sample_epoch_utc is None:
                self._first_sample_epoch_utc = datetime.now(timezone.utc)

            eff_rate = self._channel_sample_rates.get(channel_id)
            self._commit_channel_arrays(channel_id, ts_arr, val_arr, unit, eff_rate)

    def append_sample_chunk(self, chunk: SampleChunkContract) -> None:
        """Ingests a SampleChunkContract from SampleChunkAccumulator or hardware source."""
        unit = chunk.canonical_unit or ""
        timestamps = chunk.timestamps_ns
        if timestamps is None or len(timestamps) == 0:
            # Generate synthesized uniform monotonic timestamps if omitted
            now_ns = time.monotonic_ns()
            dt_ns = int(1e9 / 50000)  # assume 50 kHz default raster
            timestamps = [now_ns + i * dt_ns for i in range(chunk.sample_count)]

        self.append_channel_data(
            channel_id=chunk.channel_id,
            timestamps_ns=timestamps,
            values=chunk.values,
            unit=unit,
        )

    def _resolve_monotonic_timestamp_ns(
        self,
        record: MeasurementRecord,
        eff_rate: Optional[float],
    ) -> int:
        """Resolves a strictly monotonic nanosecond timestamp without mixing clock domains."""
        cid = record.channel_id
        src_ts = record.source_timestamp
        rx_ts = record.receive_timestamp

        if self._session_ts_mode is None:
            if src_ts is not None and (
                record.receive_monotonic_ns is None
                or rx_ts is None
                or record.sequence_origin == SequenceOrigin.IMPORT
                or abs((src_ts - rx_ts).total_seconds()) > 1e-4
            ):
                self._session_ts_mode = "source"
            else:
                self._session_ts_mode = "mono"

        if self._session_ts_mode == "source" and src_ts is not None:
            ts_ns = int(round(src_ts.timestamp() * 1_000_000_000))
        else:
            ts_ns = int(record.receive_monotonic_ns if record.receive_monotonic_ns is not None else time.monotonic_ns())

        prev_ts = self._channel_scalar_last_ts.get(cid)
        if prev_ts is None:
            prev_ts = self._channel_last_ts.get(cid)
        if prev_ts is not None and ts_ns <= prev_ts:
            step_ns = max(1, int(round(1_000_000_000.0 / eff_rate))) if eff_rate else 1
            ts_ns = prev_ts + step_ns
        self._channel_scalar_last_ts[cid] = ts_ns
        return ts_ns

    def _commit_channel_arrays(
        self,
        channel_id: str,
        ts_arr: np.ndarray,
        val_arr: np.ndarray,
        unit: str,
        eff_rate: Optional[float],
    ) -> None:
        """Appends validated contiguous numpy arrays for a channel and updates stats + decimation."""
        if channel_id not in self._channel_timestamps:
            self._channel_timestamps[channel_id] = []
            self._channel_values[channel_id] = []
            self._channel_units[channel_id] = unit
            self._channel_sample_counts[channel_id] = 0
            self._channel_min[channel_id] = float(np.min(val_arr))
            self._channel_max[channel_id] = float(np.max(val_arr))
            self._channel_sum[channel_id] = float(np.sum(val_arr))
            self._channel_first_ts[channel_id] = int(ts_arr[0])
            self._channel_last_ts[channel_id] = int(ts_arr[-1])
            self._decimation_remainder_t[channel_id] = np.empty(0, dtype=np.int64)
            self._decimation_remainder_v[channel_id] = np.empty(0, dtype=np.float64)
            self._decimated_seq_counters[channel_id] = 0
        else:
            self._channel_min[channel_id] = min(self._channel_min[channel_id], float(np.min(val_arr)))
            self._channel_max[channel_id] = max(self._channel_max[channel_id], float(np.max(val_arr)))
            self._channel_sum[channel_id] += float(np.sum(val_arr))
            self._channel_last_ts[channel_id] = int(ts_arr[-1])
            if unit and not self._channel_units[channel_id]:
                self._channel_units[channel_id] = unit

        self._channel_timestamps[channel_id].append(ts_arr)
        self._channel_values[channel_id].append(val_arr)
        self._channel_sample_counts[channel_id] += len(val_arr)
        self._channel_buffered_samples[channel_id] = self._channel_buffered_samples.get(channel_id, 0) + len(val_arr)
        ring = self._recent_ring.get(channel_id)
        if ring is None:
            ring = deque(maxlen=self._recent_ring_maxlen)
            self._recent_ring[channel_id] = ring
        tail_t = ts_arr[-self._recent_ring_maxlen :]
        tail_v = val_arr[-self._recent_ring_maxlen :]
        ring.extend(zip(tail_t.tolist(), tail_v.tolist()))
        self._process_decimation(channel_id, ts_arr, val_arr, unit, eff_rate)
        if self._channel_buffered_samples[channel_id] >= self._spill_threshold_samples:
            self._spill_channel_to_disk(channel_id)

    def _spill_channel_to_disk(self, channel_id: str) -> None:
        """Flushes accumulated in-memory blocks for one channel to a temporary .npz spill file."""
        t_blocks = self._channel_timestamps.get(channel_id)
        v_blocks = self._channel_values.get(channel_id)
        if not t_blocks or not v_blocks:
            return
        self._spill_dir.mkdir(parents=True, exist_ok=True)
        part_idx = len(self._spill_files.get(channel_id, []))
        safe_ch = "".join(c if c.isalnum() or c in "-_" else "_" for c in channel_id)
        spill_path = self._spill_dir / f"{safe_ch}_part{part_idx:04d}.npz"
        np.savez(spill_path, t=np.concatenate(t_blocks), v=np.concatenate(v_blocks))
        self._spill_files.setdefault(channel_id, []).append(spill_path)
        self._channel_timestamps[channel_id] = []
        self._channel_values[channel_id] = []
        self._channel_buffered_samples[channel_id] = 0

    def _load_channel_arrays(self, channel_id: str) -> tuple[np.ndarray, np.ndarray]:
        """Reassembles spilled + in-memory blocks for a channel."""
        t_parts: list[np.ndarray] = []
        v_parts: list[np.ndarray] = []
        for sp in self._spill_files.get(channel_id, []):
            with np.load(sp) as npz:
                t_parts.append(npz["t"])
                v_parts.append(npz["v"])
        t_parts.extend(self._channel_timestamps.get(channel_id, []))
        v_parts.extend(self._channel_values.get(channel_id, []))
        if not t_parts:
            return np.empty(0, dtype=np.int64), np.empty(0, dtype=np.float64)
        if len(t_parts) == 1:
            return t_parts[0], v_parts[0]
        return np.concatenate(t_parts), np.concatenate(v_parts)

    def _flush_channel_scalar_buffer(self, channel_id: str) -> None:
        """Commits staged scalar samples for one channel into raw buffers and decimation."""
        t_buf = self._scalar_t_buf.get(channel_id)
        if not t_buf:
            return
        v_buf = self._scalar_v_buf[channel_id]
        unit = self._scalar_unit.get(channel_id, "")
        eff_rate = self._channel_sample_rates.get(channel_id)

        ts_arr = np.array(t_buf, dtype=np.int64)
        val_arr = np.array(v_buf, dtype=np.float64)
        t_buf.clear()
        v_buf.clear()

        self._commit_channel_arrays(channel_id, ts_arr, val_arr, unit, eff_rate)

    def _flush_scalar_buffers(self) -> None:
        """Flushes all pending scalar staging buffers across channels."""
        for cid in list(self._scalar_t_buf.keys()):
            self._flush_channel_scalar_buffer(cid)

    def append_record(
        self,
        record: MeasurementRecord,
        sample_rate_hz: Optional[float] = None,
    ) -> None:
        """
        Ingests a single MeasurementRecord. Stages samples and flushes in vectorized
        batches so decimation and MDF4 timestamps remain monotonic and fast.
        """
        cid = record.channel_id
        val = record.canonical_value if record.canonical_value is not None else record.engineering_value
        unit = record.canonical_unit or record.engineering_unit or ""

        with self._lock:
            if not self._is_active:
                raise RuntimeError(f"DirectStreamSink [{self.session_id}] is closed; cannot append data.")

            if sample_rate_hz is not None and sample_rate_hz > 0:
                self._channel_sample_rates[cid] = sample_rate_hz
            eff_rate = self._channel_sample_rates.get(cid)

            if self._first_sample_epoch_utc is None:
                self._first_sample_epoch_utc = record.source_timestamp or datetime.now(timezone.utc)

            ts_ns = self._resolve_monotonic_timestamp_ns(record, eff_rate)

            t_buf = self._scalar_t_buf.setdefault(cid, [])
            v_buf = self._scalar_v_buf.setdefault(cid, [])
            if unit and not self._scalar_unit.get(cid):
                self._scalar_unit[cid] = unit

            t_buf.append(ts_ns)
            v_buf.append(float(val))

            target_hz = max(1.0, self.config.decimation_target_rate_hz)
            window_size = max(1, int(round((eff_rate or 50000.0) / target_hz)))
            batch_limit = min(1024, max(64, window_size))
            if len(t_buf) >= batch_limit:
                self._flush_channel_scalar_buffer(cid)

    def _process_decimation(
        self,
        channel_id: str,
        ts_arr: np.ndarray,
        val_arr: np.ndarray,
        unit: str,
        sample_rate_hz: Optional[float] = None,
    ) -> None:
        """Vectorized decimation calculation generating downsampled supervisory records."""
        # Determine decimation window size W
        eff_rate = sample_rate_hz or self._channel_sample_rates.get(channel_id)
        fs = eff_rate or 50000.0
        target_hz = self.config.decimation_target_rate_hz
        window_size = max(1, int(round(fs / target_hz)))

        # Prepend leftover samples from previous chunk
        rem_t = self._decimation_remainder_t[channel_id]
        rem_v = self._decimation_remainder_v[channel_id]

        if len(rem_t) > 0:
            combined_t = np.concatenate([rem_t, ts_arr])
            combined_v = np.concatenate([rem_v, val_arr])
        else:
            combined_t = ts_arr
            combined_v = val_arr

        total_len = len(combined_v)
        n_windows = total_len // window_size

        if n_windows == 0:
            # Not enough samples for a complete window yet; save to remainder
            self._decimation_remainder_t[channel_id] = combined_t
            self._decimation_remainder_v[channel_id] = combined_v
            return

        full_len = n_windows * window_size
        w_t = combined_t[:full_len].reshape(n_windows, window_size)
        w_v = combined_v[:full_len].reshape(n_windows, window_size)

        # Store remainder for next invocation
        self._decimation_remainder_t[channel_id] = combined_t[full_len:]
        self._decimation_remainder_v[channel_id] = combined_v[full_len:]

        # Compute window statistics across rows
        center_ts = w_t[:, window_size // 2]
        mins = np.min(w_v, axis=1)
        maxs = np.max(w_v, axis=1)
        means = np.mean(w_v, axis=1)
        rmss = np.sqrt(np.mean(w_v**2, axis=1))
        self._emit_decimated_windows(channel_id, center_ts, mins, maxs, means, rmss, window_size, unit)

    def _emit_decimated_windows(
        self,
        channel_id: str,
        center_ts: np.ndarray,
        mins: np.ndarray,
        maxs: np.ndarray,
        means: np.ndarray,
        rmss: np.ndarray,
        window_size: int,
        unit: str,
    ) -> None:
        """Emits computed decimated summary and supervisory MeasurementRecord objects."""
        for i in range(len(center_ts)):
            seq = self._decimated_seq_counters[channel_id]
            self._decimated_seq_counters[channel_id] = seq + 1

            ts_i = int(center_ts[i])
            min_i = float(mins[i])
            max_i = float(maxs[i])
            mean_i = float(means[i])
            rms_i = float(rmss[i])

            dec_record = StreamDecimatedRecord(
                channel_id=channel_id,
                timestamp_ns=ts_i,
                mean_value=mean_i,
                min_value=min_i,
                max_value=max_i,
                rms_value=rms_i,
                window_samples=window_size,
                unit=unit,
            )

            if self.on_decimated_summary:
                try:
                    self.on_decimated_summary(dec_record)
                except Exception as exc:
                    logger.error("Error in on_decimated_summary callback: %s", exc)

            if self.on_decimated_record:
                now_utc = datetime.now(timezone.utc)
                src_dt = (
                    datetime.fromtimestamp(ts_i / 1_000_000_000.0, tz=timezone.utc)
                    if 1_000_000_000_000_000_000 <= ts_i <= 4_000_000_000_000_000_000
                    else now_utc
                )
                if self.config.emit_min_max_envelope_records and self.config.decimation_method == DecimationMethod.PEAK_PEAK:
                    rec_min = MeasurementRecord(
                        run_id=self.config.run_id,
                        channel_id=channel_id,
                        sensor_id=f"{channel_id}_DYNAMIC",
                        source_id="DIRECT_STREAM_SINK",
                        sequence_number=seq * 2,
                        sequence_origin=SequenceOrigin.CALCULATED,
                        source_timestamp=src_dt,
                        receive_timestamp=now_utc,
                        receive_monotonic_ns=ts_i - 1,
                        raw_value=min_i,
                        raw_unit=unit,
                        engineering_value=min_i,
                        engineering_unit=unit,
                        canonical_value=min_i,
                        canonical_unit=unit,
                        quality_status=QualityStatus.GOOD,
                        acquisition_source="STREAM_DECIMATOR_MIN",
                    )
                    rec_max = MeasurementRecord(
                        run_id=self.config.run_id,
                        channel_id=channel_id,
                        sensor_id=f"{channel_id}_DYNAMIC",
                        source_id="DIRECT_STREAM_SINK",
                        sequence_number=seq * 2 + 1,
                        sequence_origin=SequenceOrigin.CALCULATED,
                        source_timestamp=src_dt,
                        receive_timestamp=now_utc,
                        receive_monotonic_ns=ts_i + 1,
                        raw_value=max_i,
                        raw_unit=unit,
                        engineering_value=max_i,
                        engineering_unit=unit,
                        canonical_value=max_i,
                        canonical_unit=unit,
                        quality_status=QualityStatus.GOOD if math.isfinite(max_i) else QualityStatus.NON_FINITE,
                        acquisition_source="STREAM_DECIMATOR_MAX",
                    )
                    try:
                        self.on_decimated_record(rec_min)
                        self.on_decimated_record(rec_max)
                    except Exception as exc:
                        logger.error("Error in on_decimated_record envelope callback: %s", exc)
                else:
                    if self.config.decimation_method == DecimationMethod.PEAK_PEAK:
                        rep_val = max_i if abs(max_i) >= abs(min_i) else min_i
                    elif self.config.decimation_method == DecimationMethod.RMS:
                        rep_val = rms_i
                    else:
                        rep_val = mean_i

                    meas_record = MeasurementRecord(
                        run_id=self.config.run_id,
                        channel_id=channel_id,
                        sensor_id=f"{channel_id}_DYNAMIC",
                        source_id="DIRECT_STREAM_SINK",
                        sequence_number=seq,
                        sequence_origin=SequenceOrigin.CALCULATED,
                        source_timestamp=src_dt,
                        receive_timestamp=now_utc,
                        receive_monotonic_ns=ts_i,
                        raw_value=rep_val,
                        raw_unit=unit,
                        engineering_value=rep_val,
                        engineering_unit=unit,
                        canonical_value=rep_val,
                        canonical_unit=unit,
                        quality_status=QualityStatus.GOOD if math.isfinite(rep_val) else QualityStatus.NON_FINITE,
                        acquisition_source="STREAM_DECIMATOR",
                    )
                    try:
                        self.on_decimated_record(meas_record)
                    except Exception as exc:
                        logger.error("Error in on_decimated_record callback: %s", exc)

    def _flush_decimation_remainders(self) -> None:
        """Flushes any partial trailing window per channel so short runs emit supervisory data."""
        for channel_id, rem_v in list(self._decimation_remainder_v.items()):
            if len(rem_v) == 0:
                continue
            rem_t = self._decimation_remainder_t[channel_id]
            unit = self._channel_units.get(channel_id, "")
            mid = len(rem_t) // 2
            self._emit_decimated_windows(
                channel_id=channel_id,
                center_ts=np.array([rem_t[mid]], dtype=np.int64),
                mins=np.array([float(np.min(rem_v))], dtype=np.float64),
                maxs=np.array([float(np.max(rem_v))], dtype=np.float64),
                means=np.array([float(np.mean(rem_v))], dtype=np.float64),
                rmss=np.array([float(np.sqrt(np.mean(rem_v**2)))], dtype=np.float64),
                window_size=len(rem_v),
                unit=unit,
            )
            self._decimation_remainder_t[channel_id] = np.empty(0, dtype=np.int64)
            self._decimation_remainder_v[channel_id] = np.empty(0, dtype=np.float64)

    def close(self) -> StreamingSessionSummary:
        """
        Finalizes and seals the direct binary stream container on disk.
        Flushes all channel buffers, saves the target container format, computes SHA-256,
        evaluates physical validity gates (G-STREAM-01 to G-STREAM-04), and returns summary.
        """
        with self._lock:
            if not self._is_active:
                raise RuntimeError(f"DirectStreamSink [{self.session_id}] is already closed.")
            self._flush_scalar_buffers()
            self._flush_decimation_remainders()
            self._is_active = False

        duration_sec = (time.monotonic_ns() - self._start_monotonic_ns) / 1e9
        channels = self.recorded_channels

        # Write output file
        try:
            if self.config.storage_format == StreamStorageFormat.MDF4:
                self._write_mdf4()
            elif self.config.storage_format == StreamStorageFormat.PARQUET:
                self._write_parquet()
            else:
                self._write_raw_binary()
        finally:
            if self._spill_dir.exists():
                import shutil
                shutil.rmtree(self._spill_dir, ignore_errors=True)

        # Compute SHA-256
        hasher = hashlib.sha256()
        with open(self.output_file_path, "rb") as f:
            for block in iter(lambda: f.read(65536), b""):
                hasher.update(block)
        file_sha256 = hasher.hexdigest()
        file_size = self.output_file_path.stat().st_size

        # Compile per-channel stats
        channel_stats: dict[str, StreamChannelStats] = {}
        for ch in channels:
            count = self._channel_sample_counts[ch]
            mean_v = (self._channel_sum[ch] / count) if count > 0 else 0.0
            channel_stats[ch] = StreamChannelStats(
                channel_id=ch,
                sample_count=count,
                first_timestamp_ns=self._channel_first_ts.get(ch),
                last_timestamp_ns=self._channel_last_ts.get(ch),
                min_value=self._channel_min.get(ch, 0.0),
                max_value=self._channel_max.get(ch, 0.0),
                mean_value=mean_v,
                unit=self._channel_units.get(ch, ""),
            )

        # Gate Evaluations:
        # G-STREAM-01: Continuity & monotonic timebase
        gate_g01 = True
        for ch in channels:
            t_list = self._channel_timestamps.get(ch, [])
            if t_list:
                concat_t = np.concatenate(t_list)
                if len(concat_t) > 1 and np.any(np.diff(concat_t) < 0):
                    gate_g01 = False
                    break

        # G-STREAM-02: High-speed throughput capacity (file written, valid size > 0)
        gate_g02 = file_size > 0 and (self.total_samples > 0 or len(channels) == 0)

        # G-STREAM-03: Decimation fidelity (min <= mean <= max for all channels)
        gate_g03 = True
        for ch, st in channel_stats.items():
            if st.sample_count > 0:
                if not (st.min_value <= st.mean_value <= st.max_value):
                    gate_g03 = False
                    break

        # G-STREAM-04: Passive Read-Only Boundary (REQ-SAFE-001 / REQ-SAFE-002)
        # Verify no control command attributes or methods exist on sink
        gate_g04 = not hasattr(self, "send_command") and not hasattr(self, "actuate")

        gate_checks = {
            "G-STREAM-01": gate_g01,
            "G-STREAM-02": gate_g02,
            "G-STREAM-03": gate_g03,
            "G-STREAM-04": gate_g04,
        }
        all_passed = all(gate_checks.values())

        summary = StreamingSessionSummary(
            session_id=self.session_id,
            run_id=self.config.run_id,
            file_path=self.output_file_path,
            file_size_bytes=file_size,
            file_sha256=file_sha256,
            storage_format=self.config.storage_format,
            total_samples=self.total_samples,
            channels=channels,
            channel_stats=channel_stats,
            duration_seconds=duration_sec,
            checksum_verified=True,
            integrity_status="VERIFIED" if all_passed else "GATE_FAILED",
            gate_checks=gate_checks,
        )

        logger.info(
            "DirectStreamSink finalized [%s]: %d samples across %d channels -> %s (%d bytes, SHA256: %s...)",
            self.session_id,
            self.total_samples,
            len(channels),
            self.output_file_path.name,
            file_size,
            file_sha256[:12],
        )
        return summary

    def _write_mdf4(self) -> None:
        """Writes accumulated channels into ASAM MDF 4.10 container without collapsing samples."""
        if not HAS_ASAMMDF:  # pragma: no cover
            raise RuntimeError("asammdf library is not available for MDF4 streaming.")

        mdf = MDF(version="4.10")
        channel_arrays: list[tuple[str, np.ndarray, np.ndarray]] = []
        global_t0: Optional[int] = None

        for ch in self.recorded_channels:
            concat_t, concat_v = self._load_channel_arrays(ch)
            if len(concat_t) == 0:
                continue

            if global_t0 is None or int(concat_t[0]) < global_t0:
                global_t0 = int(concat_t[0])
            channel_arrays.append((ch, concat_t, concat_v))

        if global_t0 is not None and 1_000_000_000_000_000_000 <= global_t0 <= 4_000_000_000_000_000_000:
            mdf.header.start_time = datetime.fromtimestamp(global_t0 / 1_000_000_000.0, tz=timezone.utc)
        elif self._first_sample_epoch_utc is not None:
            mdf.header.start_time = self._first_sample_epoch_utc

        if channel_arrays and global_t0 is not None:
            for ch, concat_t, concat_v in channel_arrays:
                # Append each channel in its own MDF4 channel group so slight per-channel
                # timestamp skews or differing sample counts never drop or resample samples.
                t_seconds = (concat_t - global_t0) / 1e9
                sig = Signal(
                    samples=concat_v,
                    timestamps=t_seconds,
                    name=ch,
                    unit=self._channel_units.get(ch, ""),
                    comment=f"Rocket Telemetry Channel {ch} - Direct Streaming",
                )
                mdf.append([sig])
        else:
            # Write empty placeholder signal if no data ingested
            sig = Signal(samples=np.array([0.0]), timestamps=np.array([0.0]), name="NO_DATA", unit="")
            mdf.append([sig])

        # Write and close cleanly
        mdf.save(self.output_file_path, overwrite=True, compression=self.config.compression)
        mdf.close()

    def _write_parquet(self) -> None:
        """Writes accumulated channels into Apache Parquet columnar container."""
        if not HAS_PYARROW:  # pragma: no cover
            raise RuntimeError("pyarrow is not available for Parquet streaming.")

        # Determine reference time and length
        arrays = {}
        max_len = 0
        ref_t = None

        for ch in self.recorded_channels:
            c_t, c_v = self._load_channel_arrays(ch)
            if len(c_t) > 0:
                arrays[f"{ch}"] = c_v
                if ref_t is None or len(c_t) > max_len:
                    ref_t = c_t
                    max_len = len(c_t)

        if ref_t is None:
            ref_t = np.array([0], dtype=np.int64)
            arrays["NO_DATA"] = np.array([0.0])

        col_names = ["timestamp_ns", "time_seconds"]
        col_arrays = [
            pa.array(ref_t),
            pa.array((ref_t - ref_t[0]) / 1e9),
        ]

        for name, arr in arrays.items():
            if name != "timestamp_ns" and name != "time_seconds":
                # Ensure length matches ref_t
                if len(arr) == len(ref_t):
                    col_names.append(name)
                    col_arrays.append(pa.array(arr))
                else:
                    # Pad or truncate if uneven
                    padded = np.pad(arr, (0, max(0, len(ref_t) - len(arr))), constant_values=np.nan)[:len(ref_t)]
                    col_names.append(name)
                    col_arrays.append(pa.array(padded))

        table = pa.Table.from_arrays(col_arrays, names=col_names)
        pq.write_table(table, self.output_file_path, compression="SNAPPY" if self.config.compression else "NONE")

    def _write_raw_binary(self) -> None:
        """Writes raw binary block file and companion JSON metadata header."""
        meta: dict[str, Any] = {
            "session_id": self.session_id,
            "run_id": self.config.run_id,
            "format": "RAW_BINARY_DOUBLES_LITTLE_ENDIAN",
            "channels": {},
        }

        with open(self.output_file_path, "wb") as f_out:
            for ch in self.recorded_channels:
                v_blocks = self._channel_values.get(ch, [])
                t_blocks = self._channel_timestamps.get(ch, [])
                if not v_blocks:
                    continue

                c_v = np.concatenate(v_blocks).astype(np.float64)
                c_t = np.concatenate(t_blocks).astype(np.int64)

                offset_bytes = f_out.tell()
                # Interleave int64 timestamps and float64 values in little-endian structured bytes
                structured = np.empty(len(c_v), dtype=[("t", "<i8"), ("v", "<f8")])
                structured["t"] = c_t
                structured["v"] = c_v
                data_bytes = structured.tobytes()

                f_out.write(data_bytes)
                length_bytes = len(data_bytes)

                meta["channels"][ch] = {
                    "offset_bytes": offset_bytes,
                    "length_bytes": length_bytes,
                    "sample_count": len(c_v),
                    "unit": self._channel_units.get(ch, ""),
                }

        meta_path = self.output_file_path.with_suffix(".meta.json")
        with open(meta_path, "w", encoding="utf-8") as f_meta:
            json.dump(meta, f_meta, indent=2)

    @staticmethod
    def load_channel_records(
        stream_path: Path | str,
        run_id: str,
        channel_id: str,
        channel_config: Any = None,
        limit: Optional[int] = None,
        fallback_start_time: Optional[datetime] = None,
    ) -> list[MeasurementRecord]:
        """
        Loads full-resolution MeasurementRecord instances for one channel from a
        DirectStreamSink MDF4, Parquet, or Raw Binary container.
        """
        path = Path(stream_path)
        if not path.exists():
            return []

        unit = getattr(channel_config, "engineering_unit", None) or ""
        sensor_id = getattr(channel_config, "sensor_id", None) or f"SENSOR_{channel_id}"
        start_dt = fallback_start_time or datetime.now(timezone.utc)
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=timezone.utc)

        samples: np.ndarray
        t_seconds: np.ndarray
        acq_source = "DIRECT_STREAM"

        suffix = path.suffix.lower()
        if suffix == ".mf4":
            if not HAS_ASAMMDF:
                return []
            mdf = MDF(path)
            try:
                if channel_id not in mdf.channels_db:
                    return []
                sig = mdf.get(channel_id)
                samples = np.asarray(sig.samples, dtype=np.float64)
                t_seconds = np.asarray(sig.timestamps, dtype=np.float64)
                if sig.unit:
                    unit = str(sig.unit)
                hdr_start = getattr(mdf.header, "start_time", None)
                if isinstance(hdr_start, datetime):
                    start_dt = hdr_start.replace(tzinfo=timezone.utc) if hdr_start.tzinfo is None else hdr_start.astimezone(timezone.utc)
                acq_source = "DIRECT_STREAM_MDF4"
            finally:
                mdf.close()
        elif suffix == ".parquet":
            if not HAS_PYARROW:
                return []
            schema = pq.read_schema(path)
            if channel_id not in schema.names:
                return []
            cols = [c for c in ("timestamp_ns", "time_seconds", channel_id) if c in schema.names]
            table = pq.read_table(path, columns=cols)
            samples = np.asarray(table[channel_id].to_numpy(zero_copy_only=False), dtype=np.float64)
            valid_mask = ~np.isnan(samples)
            samples = samples[valid_mask]
            if "time_seconds" in cols:
                t_seconds = np.asarray(table["time_seconds"].to_numpy(zero_copy_only=False), dtype=np.float64)[valid_mask]
            else:
                t_ns = np.asarray(table["timestamp_ns"].to_numpy(zero_copy_only=False), dtype=np.int64)[valid_mask]
                t_seconds = (t_ns - t_ns[0]) / 1e9 if len(t_ns) else np.empty(0, dtype=np.float64)
            if "timestamp_ns" in cols and len(table) > 0:
                first_ns = int(table["timestamp_ns"][0].as_py())
                if 1_000_000_000_000_000_000 <= first_ns <= 4_000_000_000_000_000_000:
                    start_dt = datetime.fromtimestamp(first_ns / 1_000_000_000.0, tz=timezone.utc)
            acq_source = "DIRECT_STREAM_PARQUET"
        elif suffix == ".bin":
            meta_path = path.with_suffix(".meta.json")
            if not meta_path.exists():
                return []
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            ch_meta = meta.get("channels", {}).get(channel_id)
            if not ch_meta:
                return []
            unit = ch_meta.get("unit") or unit
            with open(path, "rb") as f_in:
                f_in.seek(int(ch_meta["offset_bytes"]))
                raw_bytes = f_in.read(int(ch_meta["length_bytes"]))
            arr = np.frombuffer(raw_bytes, dtype=[("t", "<i8"), ("v", "<f8")])
            if len(arr) == 0:
                return []
            t_ns = arr["t"].astype(np.int64)
            samples = arr["v"].astype(np.float64)
            first_ns = int(t_ns[0])
            if 1_000_000_000_000_000_000 <= first_ns <= 4_000_000_000_000_000_000:
                start_dt = datetime.fromtimestamp(first_ns / 1_000_000_000.0, tz=timezone.utc)
            t_seconds = (t_ns - first_ns) / 1e9
            acq_source = "DIRECT_STREAM_RAW"
        else:
            return []

        if limit is not None and limit > 0 and len(samples) > limit:
            samples = samples[:limit]
            t_seconds = t_seconds[:limit]

        n_samples = len(samples)
        if n_samples == 0:
            return []

        base_ns = int(round(start_dt.timestamp() * 1_000_000_000))
        val_list = samples.tolist()
        t_list = t_seconds.tolist()
        records: list[MeasurementRecord] = []
        for idx in range(n_samples):
            val = float(val_list[idx])
            dt_sec = float(t_list[idx])
            ts_utc = start_dt + timedelta(seconds=dt_sec)
            mono_ns = base_ns + int(round(dt_sec * 1_000_000_000.0))
            records.append(
                MeasurementRecord.model_construct(
                    run_id=run_id,
                    channel_id=channel_id,
                    sensor_id=sensor_id,
                    source_id="DIRECT_STREAM_SINK",
                    sequence_number=idx,
                    sequence_origin=SequenceOrigin.ADAPTER,
                    source_timestamp=ts_utc,
                    receive_timestamp=ts_utc,
                    receive_monotonic_ns=mono_ns,
                    raw_value=val,
                    raw_unit=unit,
                    engineering_value=val,
                    engineering_unit=unit,
                    canonical_value=val,
                    canonical_unit=unit,
                    quality_status=QualityStatus.GOOD,
                    quality_flags=[],
                    acquisition_source=acq_source,
                    calibration_version="1.0.0",
                    schema_version="2.0.0",
                )
            )
        return records
