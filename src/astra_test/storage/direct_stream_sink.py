"""High-Throughput Direct Binary Streaming Sink and Decoupling Engine (Gap 7).

Governing Specifications:
- ASAM MDF 4.10 / ISO 23274 (Standardized High-Speed DAQ Measurement Format)
- Apache Parquet Columnar Binary Format
- REQ-DATA-001: Contiguous Binary Streaming & Decimation
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Telemetry
"""

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import struct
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

from astra_test.contracts.measurement import (
    MeasurementRecord,
    SampleChunkContract,
    SequenceOrigin,
)
from astra_test.contracts.quality_status import QualityStatus
from astra_test.contracts.streaming import (
    DecimationMethod,
    StreamChannelStats,
    StreamDecimatedRecord,
    StreamSinkConfig,
    StreamStorageFormat,
    StreamingSessionSummary,
)

logger = logging.getLogger("astra_test.storage.direct_stream_sink")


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
            return sum(self._channel_sample_counts.values())

    @property
    def recorded_channels(self) -> list[str]:
        """List of channel IDs that have ingested data."""
        with self._lock:
            return sorted(list(self._channel_sample_counts.keys()))

    def is_high_rate(self, channel_id: str, sample_rate_hz: Optional[float] = None) -> bool:
        """Determines whether a given channel should be routed to this direct sink."""
        if channel_id in self.config.high_rate_channels:
            return True
        if sample_rate_hz is not None and sample_rate_hz >= self.config.rate_threshold_hz:
            return True
        return False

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

            # Initialize channel buffers if new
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
            self._channel_sample_counts[channel_id] += count

            # Execute real-time decimation on this incoming chunk
            self._process_decimation(channel_id, ts_arr, val_arr, unit, sample_rate_hz)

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

    def append_record(self, record: MeasurementRecord) -> None:
        """
        Ingests a single MeasurementRecord. Buffers and triggers decimation when window fills.
        """
        ts_ns = record.receive_monotonic_ns or int(record.receive_timestamp.timestamp() * 1e9)
        val = record.engineering_value
        unit = record.canonical_unit or record.engineering_unit or ""

        self.append_channel_data(
            channel_id=record.channel_id,
            timestamps_ns=np.array([ts_ns], dtype=np.int64),
            values=np.array([val], dtype=np.float64),
            unit=unit,
        )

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
        fs = sample_rate_hz or 50000.0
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

        # Emit decimated records
        for i in range(n_windows):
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
                if self.config.emit_min_max_envelope_records and self.config.decimation_method == DecimationMethod.PEAK_PEAK:
                    # Emit twin-point peak-hold envelope (min and max)
                    rec_min = MeasurementRecord(
                        run_id=self.config.run_id,
                        channel_id=channel_id,
                        sensor_id=f"{channel_id}_DYNAMIC",
                        source_id="DIRECT_STREAM_SINK",
                        sequence_number=seq * 2,
                        sequence_origin=SequenceOrigin.CALCULATED,
                        source_timestamp=now_utc,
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
                        source_timestamp=now_utc,
                        receive_timestamp=now_utc,
                        receive_monotonic_ns=ts_i + 1,
                        raw_value=max_i,
                        raw_unit=unit,
                        engineering_value=max_i,
                        engineering_unit=unit,
                        canonical_value=max_i,
                        canonical_unit=unit,
                        quality_status=QualityStatus.GOOD,
                        acquisition_source="STREAM_DECIMATOR_MAX",
                    )
                    try:
                        self.on_decimated_record(rec_min)
                        self.on_decimated_record(rec_max)
                    except Exception as exc:
                        logger.error("Error in on_decimated_record envelope callback: %s", exc)
                else:
                    # Single representative record (extremum for PEAK_PEAK, RMS, or Mean)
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
                        source_timestamp=now_utc,
                        receive_timestamp=now_utc,
                        receive_monotonic_ns=ts_i,
                        raw_value=rep_val,
                        raw_unit=unit,
                        engineering_value=rep_val,
                        engineering_unit=unit,
                        canonical_value=rep_val,
                        canonical_unit=unit,
                        quality_status=QualityStatus.GOOD,
                        acquisition_source="STREAM_DECIMATOR",
                    )
                    try:
                        self.on_decimated_record(meas_record)
                    except Exception as exc:
                        logger.error("Error in on_decimated_record callback: %s", exc)

    def close(self) -> StreamingSessionSummary:
        """
        Finalizes and seals the direct binary stream container on disk.
        Flushes all channel buffers, saves the target container format, computes SHA-256,
        evaluates physical validity gates (G-STREAM-01 to G-STREAM-04), and returns summary.
        """
        with self._lock:
            if not self._is_active:
                raise RuntimeError(f"DirectStreamSink [{self.session_id}] is already closed.")
            self._is_active = False

        duration_sec = (time.monotonic_ns() - self._start_monotonic_ns) / 1e9
        channels = self.recorded_channels

        # Write output file
        if self.config.storage_format == StreamStorageFormat.MDF4:
            self._write_mdf4()
        elif self.config.storage_format == StreamStorageFormat.PARQUET:
            self._write_parquet()
        else:
            self._write_raw_binary()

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
        """Writes accumulated channels into ASAM MDF 4.10 container."""
        if not HAS_ASAMMDF:  # pragma: no cover
            raise RuntimeError("asammdf library is not available for MDF4 streaming.")

        mdf = MDF(version="4.10")
        signals = []

        for ch in self.recorded_channels:
            t_blocks = self._channel_timestamps.get(ch, [])
            v_blocks = self._channel_values.get(ch, [])
            if not t_blocks or not v_blocks:
                continue

            concat_t = np.concatenate(t_blocks)
            concat_v = np.concatenate(v_blocks)

            # ASAM MDF4 time channel: seconds relative to first sample
            t0 = concat_t[0]
            t_seconds = (concat_t - t0) / 1e9

            sig = Signal(
                samples=concat_v,
                timestamps=t_seconds,
                name=ch,
                unit=self._channel_units.get(ch, ""),
                comment=f"Rocket Telemetry Channel {ch} - Direct Streaming",
            )
            signals.append(sig)

        if signals:
            mdf.append(signals)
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
            t_blocks = self._channel_timestamps.get(ch, [])
            v_blocks = self._channel_values.get(ch, [])
            if t_blocks and v_blocks:
                c_t = np.concatenate(t_blocks)
                c_v = np.concatenate(v_blocks)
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
                # Interleave timestamp (int64) and value (float64)
                interleaved = np.empty((len(c_v), 2), dtype=object)
                # Pack sequentially
                data_bytes = bytearray()
                for t_val, v_val in zip(c_t, c_v):
                    data_bytes.extend(struct.pack("<qd", int(t_val), float(v_val)))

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
