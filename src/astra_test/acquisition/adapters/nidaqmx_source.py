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
from datetime import datetime, timezone
from typing import Callable

from astra_test.acquisition.base_source import BaseAcquisitionSource, SourceStatus
from astra_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astra_test.contracts.quality_status import QualityStatus
from astra_test.contracts.channel import ChannelConfig
from astra_test.acquisition.adapters.nidaqmx_adapter import NIDaqmxAdapter
from astra_test.contracts.hardware import InputConfiguration

logger = logging.getLogger("astra_test.acquisition.nidaqmx_source")


class NIDaqmxSource(BaseAcquisitionSource):
    """
    Acquisition source bridging NIDaqmxAdapter into ASTRA-TEST's IngestionPipeline.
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
    ) -> None:
        super().__init__(source_id=source_id, source_name=source_name)
        self.adapter = adapter if adapter is not None else NIDaqmxAdapter()
        self.device_id = device_id
        self.sample_rate_hz = sample_rate_hz
        self.samples_per_chunk = samples_per_chunk

        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._callback: Callable[[MeasurementRecord], None] | None = None
        self._sequence_counters: dict[str, int] = {}
        self.channel_configs: dict[str, ChannelConfig] = {}
        self.override_run_id: str | None = None

    def connect(self) -> bool:
        """Connects adapter to target chassis and configures channels."""
        try:
            self._status = SourceStatus.CONNECTING
            conn_info = self.adapter.connect(self.device_id)

            # Apply default 5-module channel configuration
            input_cfg = InputConfiguration(
                sample_rate_hz=self.sample_rate_hz,
                samples_per_channel=self.samples_per_chunk,
            )
            applied = self.adapter.configure_input_channels(input_cfg)

            # Build channel_configs dictionary for IngestionPipeline & TelemetryCoordinator
            self.channel_configs.clear()
            for ch_cfg in self.adapter._channels:
                self.channel_configs[ch_cfg.channel_id] = ChannelConfig(
                    channel_id=ch_cfg.channel_id,
                    sensor_id=ch_cfg.sensor_id,
                    label=ch_cfg.signal_label,
                    quantity=ch_cfg.canonical_quantity,
                    engineering_unit=ch_cfg.engineering_unit,
                    raw_unit="V" if ch_cfg.module_model.value != "NI 9216" else "Ohm",
                    min_range=-100000.0,
                    max_range=100000.0,
                    expected_rate_hz=self.sample_rate_hz,
                    is_enabled=True,
                )

            self._status = SourceStatus.CONNECTED
            logger.info("NIDaqmxSource connected successfully to %s (%d channels)", self.device_id, len(self.channel_configs))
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
        self.adapter.start_acquisition()
        self._status = SourceStatus.STREAMING

        self._thread = threading.Thread(
            target=self._worker_loop,
            name="AstraNIDaqmxWorker",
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

        while not self._stop_event.is_set():
            try:
                # Read multi-channel block
                block_data = self.adapter.read_multi_channel_records(timeout_s=0.5)
                if not block_data:
                    time.sleep(0.005)
                    continue

                now_utc = datetime.now(timezone.utc)

                # Process samples row by row
                for ch_cfg, eng_vals, t_recv in block_data:
                    cid = ch_cfg.channel_id
                    sid = ch_cfg.sensor_id
                    unit = ch_cfg.engineering_unit

                    for val in eng_vals:
                        seq = self._sequence_counters.get(cid, 0)
                        self._sequence_counters[cid] = seq + 1

                        val_float = float(val)
                        is_fin = math.isfinite(val_float)
                        q_stat = QualityStatus.GOOD if is_fin else (QualityStatus.NON_FINITE | QualityStatus.OUT_OF_RANGE)

                        rec = MeasurementRecord(
                            run_id=active_run_id,
                            channel_id=cid,
                            sensor_id=sid,
                            source_id=self.source_id,
                            sequence_number=seq,
                            sequence_origin=SequenceOrigin.ADAPTER,
                            source_timestamp=now_utc,
                            receive_timestamp=now_utc,
                            raw_value=val_float,
                            raw_unit="V" if "degC" not in unit and "strain" not in unit else unit,
                            engineering_value=val_float,
                            engineering_unit=unit,
                            quality_status=q_stat,
                            calibration_version="CAL-HARDWARE-V1",
                            acquisition_source="NI-DAQMX",
                        )

                        if self._callback:
                            self._callback(rec)

                        self._samples_emitted += 1

            except Exception as exc:
                if not self._stop_event.is_set():
                    logger.warning("Error in NIDaqmxSource acquisition loop: %s", exc)
                time.sleep(0.01)
