"""Ingestion Pipeline coordinator connecting acquisition sources to validation."""

import logging
import math
import queue
import time
from typing import Any, Callable

from astro_test.acquisition.base_source import BaseAcquisitionSource, SourceStatus
from astro_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astro_test.contracts.hardware import QueueOverflowPolicy
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.unit import CanonicalQuantity, PressureReference
from astro_test.services.unit_service import UnitService
from astro_test.validation.validation_engine import ValidationEngine

logger = logging.getLogger("astro_test.acquisition.pipeline")


class IngestionPipeline:
    """
    Decoupled ingestion pipeline coordinator with backpressure and timing hardening.
    Receives raw measurements from an acquisition source, validates data integrity,
    enforces canonical SI conversion via UnitService, stamps precision timing fields
    (REQ-TIME-001), and enqueues validated records into a thread-safe bounded buffer
    with configurable overflow policies (REQ-ACQ-001).
    """

    def __init__(
        self,
        source: BaseAcquisitionSource,
        channels: dict[str, ChannelConfig] | None = None,
        validation_engine: ValidationEngine | None = None,
        max_queue_size: int = 100000,
        overflow_policy: QueueOverflowPolicy = QueueOverflowPolicy.DROP_OLDEST,
        put_timeout: float = 0.05,
    ) -> None:
        self.source = source
        self.channels = channels or get_default_synthetic_channels()
        self.validator = validation_engine or ValidationEngine()
        self.unit_service = UnitService()
        self._max_queue_size = max_queue_size
        self.queue: queue.Queue[MeasurementRecord] = queue.Queue(maxsize=max_queue_size)
        self.overflow_policy = overflow_policy
        self.put_timeout = put_timeout

        # Observability Metrics (REQ-ACQ-001)
        self.dropped_samples_count = 0
        self.rejected_records_count = 0
        self.total_enqueued = 0
        self.total_dequeued = 0
        self.high_water_mark = 0

        self._external_listener: Callable[[MeasurementRecord], None] | None = None
        self.on_overflow_callback: Callable[[MeasurementRecord, int], None] | None = None
        self._direct_stream_sink: Any | None = None

    @property
    def direct_stream_sink(self) -> Any | None:
        """Current direct stream sink instance if attached."""
        return self._direct_stream_sink

    def set_direct_stream_sink(self, sink: Any) -> None:
        """Attaches a DirectStreamSink for high-rate channel diversion (GAP-07)."""
        self._direct_stream_sink = sink
        if hasattr(sink, "on_decimated_record"):
            sink.on_decimated_record = self._enqueue_validated_record

    @property
    def status(self) -> SourceStatus:
        """Current operational status of the underlying source."""
        return self.source.status

    @property
    def queue_depth(self) -> int:
        """Current number of items waiting in the ingestion queue."""
        return self.queue.qsize()

    @property
    def max_queue_size(self) -> int:
        """Maximum configured capacity of the queue."""
        return self._max_queue_size

    def set_listener(self, listener: Callable[[MeasurementRecord], None]) -> None:
        """Sets an optional real-time callback listener (e.g. for GUI plot updates)."""
        self._external_listener = listener

    def set_overflow_callback(self, callback: Callable[[MeasurementRecord, int], None]) -> None:
        """Sets callback invoked when queue capacity is exceeded and samples are dropped."""
        self.on_overflow_callback = callback

    def start(self) -> bool:
        """Connects the source and begins validated ingestion."""
        if not self.source.connect():
            logger.error("Failed to connect source '%s'", self.source.source_id)
            return False

        raw_cfgs = getattr(self.source, "channel_configs", None)
        if raw_cfgs:
            iter_cfgs = raw_cfgs.values() if isinstance(raw_cfgs, dict) else raw_cfgs
            for ch_cfg in iter_cfgs:
                self.channels.setdefault(ch_cfg.channel_id, ch_cfg)

        if hasattr(self.source, "set_chunk_callback"):
            self.source.set_chunk_callback(self.ingest_chunk)
        if hasattr(self.source, "set_backpressure_check") and self._max_queue_size > 0:
            high_water = int(self._max_queue_size * 0.85)
            self.source.set_backpressure_check(lambda: self.queue.qsize() >= high_water)
        self.source.start_stream(self._on_raw_record_received)
        logger.info("IngestionPipeline started for source '%s'.", self.source.source_id)
        return True

    def ingest_chunk(
        self,
        channel_id: str,
        timestamps_ns: Any,
        values: Any,
        unit: str,
        sample_rate_hz: float | None = None,
    ) -> bool:
        """
        High-rate vectorized chunk ingestion path (10 kHz - 100 kHz+).
        Routes high-rate NumPy chunks directly into DirectStreamSink after vectorized
        validation, bypassing per-sample Pydantic MeasurementRecord overhead.
        Returns True if handled by DirectStreamSink, False to fall back to per-record path.
        """
        if not (self._direct_stream_sink and getattr(self._direct_stream_sink, "is_active", False)):
            return False

        chan_cfg = self.channels.get(channel_id)
        chan_rate = chan_cfg.expected_rate_hz if chan_cfg else None
        src_rate = getattr(self.source, "sample_rate_hz", None)
        eff_rate = max(float(sample_rate_hz or 0.0), float(chan_rate or 0.0), float(src_rate or 0.0)) or None
        if not self._direct_stream_sink.is_high_rate(channel_id, eff_rate):
            return False

        self.validator.validate_chunk(channel_id, values, timestamps_ns, chan_cfg)
        self._direct_stream_sink.append_channel_data(
            channel_id=channel_id,
            timestamps_ns=timestamps_ns,
            values=values,
            unit=unit,
            sample_rate_hz=eff_rate,
        )
        return True

    def stop(self) -> None:
        """Stops the ingestion stream."""
        self.source.stop_stream()
        logger.info(
            "IngestionPipeline stopped. Total validated: %d, dropped: %d, rejected: %d",
            self.validator.total_ingested,
            self.dropped_samples_count,
            self.rejected_records_count,
        )

    def _ensure_canonical_si(
        self, record: MeasurementRecord, chan_cfg: ChannelConfig
    ) -> tuple[float | None, str | None]:
        """Converts engineering value to canonical SI value and unit via UnitService."""
        if not math.isfinite(record.engineering_value):
            return record.engineering_value, chan_cfg.canonical_unit or chan_cfg.engineering_unit

        if not chan_cfg.canonical_quantity:
            return record.engineering_value, chan_cfg.canonical_unit or chan_cfg.engineering_unit

        try:
            pref = (
                PressureReference.GAUGE
                if chan_cfg.canonical_quantity == CanonicalQuantity.PRESSURE
                else None
            )
            conv = self.unit_service.to_canonical(
                value=record.engineering_value,
                from_unit=record.engineering_unit,
                quantity=chan_cfg.canonical_quantity,
                pressure_reference=pref,
            )
            return float(conv.canonical_value), conv.canonical_unit
        except Exception:
            return record.engineering_value, chan_cfg.canonical_unit or chan_cfg.engineering_unit

    def _on_raw_record_received(self, raw_record: MeasurementRecord) -> None:
        """Internal callback invoked by the acquisition worker thread."""
        try:
            if not isinstance(raw_record, MeasurementRecord):
                # Attempt conversion if dictionary was delivered
                if isinstance(raw_record, dict):
                    raw_record = MeasurementRecord(**raw_record)
                else:
                    raise TypeError(f"Expected MeasurementRecord instance, got {type(raw_record).__name__}")

            # Precise timing stamp enforcement (REQ-TIME-001)
            timing_updates = {}
            if raw_record.receive_monotonic_ns is None:
                timing_updates["receive_monotonic_ns"] = time.monotonic_ns()
            if raw_record.source_timestamp_raw is None:
                timing_updates["source_timestamp_raw"] = str(time.perf_counter_ns())
            if timing_updates:
                raw_record = raw_record.model_copy(update=timing_updates)

            chan_cfg = self.channels.get(raw_record.channel_id)
            if chan_cfg and (raw_record.canonical_value is None or raw_record.canonical_unit is None):
                can_val, can_unit = self._ensure_canonical_si(raw_record, chan_cfg)
                raw_record = raw_record.model_copy(update={
                    "canonical_value": can_val,
                    "canonical_unit": can_unit,
                })

            validated_record = self.validator.validate_record(raw_record, chan_cfg)
        except Exception as exc:
            self.rejected_records_count += 1
            logger.error("Ingestion rejected malformed sample: %s", exc)
            return

        # Direct High-Rate Binary Streaming Decoupling (GAP-07)
        if self._direct_stream_sink and getattr(self._direct_stream_sink, "is_active", False):
            chan_rate = chan_cfg.expected_rate_hz if chan_cfg else None
            src_rate = getattr(self.source, "sample_rate_hz", None)
            eff_rate = max(float(chan_rate or 0.0), float(src_rate or 0.0)) or None
            if self._direct_stream_sink.is_high_rate(validated_record.channel_id, eff_rate):
                self._direct_stream_sink.append_record(validated_record, sample_rate_hz=eff_rate)
                return

        self._enqueue_validated_record(validated_record)

    def _enqueue_validated_record(self, validated_record: MeasurementRecord) -> None:
        """Enqueues validated or decimated record with overflow policy enforcement (REQ-ACQ-001)."""
        enqueued = False
        try:
            self.queue.put_nowait(validated_record)
            enqueued = True
        except queue.Full:
            if self.overflow_policy == QueueOverflowPolicy.DROP_OLDEST:
                try:
                    self.queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self.queue.put_nowait(validated_record)
                    enqueued = True
                except queue.Full:
                    pass
                self.dropped_samples_count += 1
            elif self.overflow_policy == QueueOverflowPolicy.DROP_NEWEST:
                self.dropped_samples_count += 1
            elif self.overflow_policy in (QueueOverflowPolicy.BLOCK, QueueOverflowPolicy.BLOCK_IF_SOURCE_SAFE):
                try:
                    self.queue.put(validated_record, block=True, timeout=self.put_timeout)
                    enqueued = True
                except queue.Full:
                    self.dropped_samples_count += 1
            elif self.overflow_policy == QueueOverflowPolicy.RAISE:
                self.dropped_samples_count += 1
                raise queue.Full("Ingestion queue capacity exceeded with RAISE policy")
            elif self.overflow_policy == QueueOverflowPolicy.STOP_CAPTURE:
                self.dropped_samples_count += 1
                self.stop()

            if self.dropped_samples_count == 1 or self.dropped_samples_count % 1000 == 0:
                logger.warning(
                    "Ingestion queue overflow! Policy=%s, dropped_total=%d, channel=%s, seq=%d",
                    self.overflow_policy.value,
                    self.dropped_samples_count,
                    validated_record.channel_id,
                    validated_record.sequence_number,
                )
            if self.on_overflow_callback:
                try:
                    self.on_overflow_callback(validated_record, self.dropped_samples_count)
                except Exception as cb_exc:
                    logger.error("Error in on_overflow_callback: %s", cb_exc)

        if enqueued:
            self.total_enqueued += 1
            q_depth = self.queue.qsize()
            if q_depth > self.high_water_mark:
                self.high_water_mark = q_depth

        if self._external_listener:
            try:
                self._external_listener(validated_record)
            except Exception as exc:
                logger.error("Error in external telemetry listener: %s", exc)

    def get_record(self, timeout: float = 0.1) -> MeasurementRecord | None:
        """Retrieves the next validated record from the queue."""
        try:
            record = self.queue.get(timeout=timeout)
            self.total_dequeued += 1
            return record
        except queue.Empty:
            return None

    def drain_records(self, max_records: int = 500) -> list[MeasurementRecord]:
        """Drains up to max_records from the queue without blocking."""
        records: list[MeasurementRecord] = []
        while len(records) < max_records:
            try:
                records.append(self.queue.get_nowait())
            except queue.Empty:
                break
        self.total_dequeued += len(records)
        return records
