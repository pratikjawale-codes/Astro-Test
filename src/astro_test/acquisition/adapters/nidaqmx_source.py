"""Acquisition source wrapper integrating NIDaqmxAdapter into IngestionPipeline.

Governing Specifications:
- Master Specification v2.0, Section 8.1
- REQ-SAFE-001 (Strict Read-Only Boundary)
- REQ-ACQ-001 (Thread-Isolated Live Acquisition Pipeline)

Provides:
- NIDaqmxSource: Bridges NIDaqmxAdapter hardware chunks into canonical MeasurementRecords.
"""

import logging
import math
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from astro_test.acquisition.base_source import BaseAcquisitionSource, SourceStatus
from astro_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.channel import ChannelConfig
from astro_test.acquisition.adapters.nidaqmx_adapter import NIDaqmxAdapter
from astro_test.acquisition.adapters.nidaqmx_backend import MockDaqmxBackend
from astro_test.contracts.hardware import InputConfiguration

logger = logging.getLogger("astro_test.acquisition.nidaqmx_source")


class NIDaqmxSource(BaseAcquisitionSource):
    """
    Acquisition source bridging NIDaqmxAdapter into ASTRO-TEST's IngestionPipeline.
    Executes continuous chunk reading on a dedicated background acquisition thread.
    """

    def __init__(
        self,
        adapter: NIDaqmxAdapter | None = None,
        device_id: str = "cDAQ9189-Chassis",
        sample_rate_hz: float = 1000.0,
        samples_per_chunk: int = 50,
        source_id: str = "NIDAQMX_SOURCE_01",
        source_name: str = "National Instruments cDAQ & C Series Source",
        clock_sync_service: Any | None = None,
        sample_clock_source: str = "OnboardClock",
        reference_clock_source: str | None = None,
        reference_clock_rate_hz: float | None = None,
    ) -> None:
        super().__init__(source_id=source_id, source_name=source_name)
        self.adapter = adapter if adapter is not None else NIDaqmxAdapter()
        self.device_id = device_id
        self.sample_rate_hz = sample_rate_hz
        self.samples_per_chunk = samples_per_chunk
        self.clock_sync_service = clock_sync_service
        self.sample_clock_source = sample_clock_source
        self.reference_clock_source = reference_clock_source
        self.reference_clock_rate_hz = reference_clock_rate_hz

        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._callback: Callable[[MeasurementRecord], None] | None = None
        self._chunk_callback: Callable[..., bool] | None = None
        self._sequence_counters: dict[str, int] = {}
        self.channel_configs: dict[str, ChannelConfig] = {}
        self.override_run_id: str | None = None

    def set_chunk_callback(self, callback: Callable[..., bool] | None) -> None:
        """Registers an optional vectorized chunk callback for high-rate (>= 1 kHz) channels."""
        self._chunk_callback = callback

    def connect(self) -> bool:
        """Connects adapter to target chassis and configures channels."""
        try:
            self._status = SourceStatus.CONNECTING
            self.adapter.connect(self.device_id)

            # Apply default 5-module channel configuration with hardware clock routing
            input_cfg = InputConfiguration(
                sample_rate_hz=self.sample_rate_hz,
                samples_per_channel=self.samples_per_chunk,
                clock_source=self.sample_clock_source,
                reference_clock_source=self.reference_clock_source,
                reference_clock_rate_hz=self.reference_clock_rate_hz,
            )
            self.adapter.configure_input_channels(input_cfg)

            # Build channel_configs dictionary for IngestionPipeline & TelemetryCoordinator
            self.channel_configs.clear()
            for ch_cfg in self.adapter._channels:
                returns_raw = self.adapter.backend.channel_returns_raw_electrical(ch_cfg)
                if not returns_raw:
                    raw_u = ch_cfg.engineering_unit
                elif ch_cfg.module_model.value in ("NI 9216", "NI 9217"):
                    raw_u = "Ohm"
                else:
                    raw_u = "V"
                self.channel_configs[ch_cfg.channel_id] = ChannelConfig(
                    channel_id=ch_cfg.channel_id,
                    sensor_id=ch_cfg.sensor_id,
                    label=ch_cfg.signal_label,
                    quantity=ch_cfg.canonical_quantity,
                    engineering_unit=ch_cfg.engineering_unit,
                    raw_unit=raw_u,
                    min_range=-100000.0,
                    max_range=100000.0,
                    expected_rate_hz=self.sample_rate_hz,
                    is_enabled=True,
                )

            self._status = SourceStatus.CONNECTED
            logger.info("NIDaqmxSource connected successfully to %s (%d channels)", self.adapter._connected_device_id or self.device_id, len(self.channel_configs))
            return True
        except Exception as exc:
            self._status = SourceStatus.ERROR
            logger.error("Failed to connect NIDaqmxSource: %s", exc)
            return False

    def disconnect(self) -> None:
        """Stops streaming and disconnects adapter."""
        self.stop_stream()
        self.adapter.disconnect()
        self._status = SourceStatus.DISCONNECTED
        logger.info("NIDaqmxSource disconnected.")

    def start_stream(self, callback: Callable[[MeasurementRecord], None]) -> None:
        """Starts background reader thread streaming records to callback."""
        if self._status != SourceStatus.CONNECTED:
            if not self.connect():
                raise RuntimeError("Cannot start stream: Failed to connect NIDaqmxSource.")

        self._callback = callback
        self._stop_event.clear()
        self._sequence_counters.clear()
        self._samples_emitted = 0
        self.adapter.start_acquisition()
        self._status = SourceStatus.STREAMING

        self._thread = threading.Thread(
            target=self._worker_loop,
            name="AstroNIDaqmxWorker",
            daemon=True,
        )
        self._thread.start()
        logger.info("NIDaqmxSource streaming thread started at %.1f Hz", self.sample_rate_hz)

    def stop_stream(self) -> None:
        """Signals reader thread to stop and halts adapter acquisition."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
            self._thread = None

        if self.adapter.is_acquiring:
            self.adapter.stop_acquisition()

        self._status = SourceStatus.CONNECTED
        logger.info("NIDaqmxSource streaming stopped. Total emitted: %d", self._samples_emitted)

    def _worker_loop(self) -> None:
        """Background thread worker reading blocks from adapter and emitting MeasurementRecords."""
        active_run_id = self.override_run_id or "RUN-LIVE-NIDAQMX"
        stream_start_utc = (
            self.clock_sync_service.synchronized_now_utc()
            if self.clock_sync_service is not None
            else datetime.now(timezone.utc)
        )
        stream_start_mono_ns = time.monotonic_ns()
        wall_start = time.perf_counter()
        fs = max(1.0, float(self.sample_rate_hz))
        is_mock = isinstance(getattr(self.adapter, "backend", None), MockDaqmxBackend)
        consecutive_errors = 0
        hw_ts_checked = False
        hw_anchor_raw: str | None = None
        dev_label = getattr(self.adapter, "_connected_device_id", None) or self.device_id
        if self.reference_clock_source:
            active_clock_id = f"NI-REFCLK:{dev_label}:{self.reference_clock_source}"
            seq_origin = SequenceOrigin.DEVICE
        elif self.clock_sync_service is not None:
            active_clock_id = self.clock_sync_service.active_clock_id
            seq_origin = SequenceOrigin.ADAPTER
        else:
            active_clock_id = f"NI-HOST:{dev_label}"
            seq_origin = SequenceOrigin.ADAPTER

        while not self._stop_event.is_set():
            try:
                # Read multi-channel block
                block_data = self.adapter.read_multi_channel_records(timeout_s=0.5)
                consecutive_errors = 0
                if not block_data:
                    if self._stop_event.wait(timeout=0.005):
                        break
                    continue

                if not hw_ts_checked:
                    hw_ts_checked = True
                    hw_ts = (
                        self.adapter.get_first_sample_timestamp()
                        if hasattr(self.adapter, "get_first_sample_timestamp")
                        else None
                    )
                    if hw_ts is not None:
                        stream_start_utc = hw_ts
                        hw_anchor_raw = hw_ts.isoformat()
                        active_clock_id = f"NI-HW-802.1AS:{dev_label}"
                        seq_origin = SequenceOrigin.DEVICE

                now_utc = (
                    self.clock_sync_service.synchronized_now_utc()
                    if self.clock_sync_service is not None
                    else datetime.now(timezone.utc)
                )
                max_seq = 0

                # Process samples channel by channel with monotonic per-sample timestamps
                import numpy as _np
                for ch_cfg, eng_vals, t_recv in block_data:
                    cid = ch_cfg.channel_id
                    sid = ch_cfg.sensor_id
                    unit = ch_cfg.engineering_unit
                    cfg_entry = self.channel_configs.get(cid)
                    raw_unit = cfg_entry.raw_unit if cfg_entry else ("V" if "degC" not in unit and "strain" not in unit else unit)

                    n_pts = len(eng_vals)
                    if self._chunk_callback is not None and n_pts > 0:
                        seq_start = self._sequence_counters.get(cid, 0)
                        vals_arr = _np.asarray(eng_vals, dtype=_np.float64)
                        ts_ns_arr = stream_start_mono_ns + _np.round(
                            (seq_start + _np.arange(n_pts, dtype=_np.float64)) / fs * 1_000_000_000.0
                        ).astype(_np.int64)
                        if self._chunk_callback(cid, ts_ns_arr, vals_arr, unit, fs):
                            self._sequence_counters[cid] = seq_start + n_pts
                            self._samples_emitted += n_pts
                            if seq_start + n_pts > max_seq:
                                max_seq = seq_start + n_pts
                            continue

                    for val in eng_vals:
                        if self._stop_event.is_set():
                            break
                        seq = self._sequence_counters.get(cid, 0)
                        self._sequence_counters[cid] = seq + 1
                        if seq + 1 > max_seq:
                            max_seq = seq + 1

                        offset_sec = seq / fs
                        sample_utc = stream_start_utc + timedelta(seconds=offset_sec)
                        sample_mono_ns = stream_start_mono_ns + int(round(offset_sec * 1_000_000_000.0))

                        val_float = float(val)
                        is_fin = math.isfinite(val_float)
                        q_stat = QualityStatus.GOOD if is_fin else (QualityStatus.NON_FINITE | QualityStatus.OUT_OF_RANGE)

                        rec = MeasurementRecord(
                            run_id=active_run_id,
                            channel_id=cid,
                            sensor_id=sid,
                            source_id=self.source_id,
                            sequence_number=seq,
                            sequence_origin=seq_origin,
                            source_timestamp=sample_utc,
                            receive_timestamp=now_utc,
                            source_timestamp_raw=hw_anchor_raw,
                            receive_monotonic_ns=sample_mono_ns,
                            clock_id=active_clock_id,
                            raw_value=val_float,
                            raw_unit=raw_unit,
                            engineering_value=val_float,
                            engineering_unit=unit,
                            quality_status=q_stat,
                            calibration_version="CAL-HARDWARE-V1",
                            acquisition_source="NI-DAQMX",
                        )

                        if self._callback:
                            self._callback(rec)

                        self._samples_emitted += 1

                if is_mock and max_seq > 0 and not self._stop_event.is_set():
                    target_elapsed = max_seq / fs
                    actual_elapsed = time.perf_counter() - wall_start
                    wait_sec = target_elapsed - actual_elapsed
                    if wait_sec >= 0.002:
                        self._stop_event.wait(timeout=wait_sec)

            except Exception as exc:
                consecutive_errors += 1
                if not self._stop_event.is_set():
                    logger.warning("Error in NIDaqmxSource acquisition loop (%d): %s", consecutive_errors, exc)
                if consecutive_errors >= 10:
                    self._status = SourceStatus.ERROR
                    logger.error("Stopping NIDaqmxSource loop after %d consecutive acquisition errors.", consecutive_errors)
                    break
                if self._stop_event.wait(timeout=0.01):
                    break
