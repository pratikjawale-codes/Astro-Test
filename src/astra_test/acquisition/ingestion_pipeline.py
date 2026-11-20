"""Ingestion Pipeline coordinator connecting acquisition sources to validation."""

import logging
import math
import queue
from typing import Callable

from astra_test.acquisition.base_source import BaseAcquisitionSource, SourceStatus
from astra_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.unit import CanonicalQuantity, PressureReference
from astra_test.services.unit_service import UnitService
from astra_test.validation.validation_engine import ValidationEngine

logger = logging.getLogger("astra_test.acquisition.pipeline")


class IngestionPipeline:
    """
    Decoupled ingestion pipeline coordinator.
    Receives raw measurements from an acquisition source, validates data integrity,
    enforces canonical SI conversion via UnitService, and enqueues validated records
    into a thread-safe ring buffer.
    """

    def __init__(
        self,
        source: BaseAcquisitionSource,
        channels: dict[str, ChannelConfig] | None = None,
        validation_engine: ValidationEngine | None = None,
        max_queue_size: int = 10000,
    ) -> None:
        self.source = source
        self.channels = channels or get_default_synthetic_channels()
        self.validator = validation_engine or ValidationEngine()
        self.unit_service = UnitService()
        self.queue: queue.Queue[MeasurementRecord] = queue.Queue(maxsize=max_queue_size)
        self.dropped_samples_count = 0
        self.rejected_records_count = 0
        self._external_listener: Callable[[MeasurementRecord], None] | None = None

    @property
    def status(self) -> SourceStatus:
        """Current operational status of the underlying source."""
        return self.source.status

    def set_listener(self, listener: Callable[[MeasurementRecord], None]) -> None:
        """Sets an optional real-time callback listener (e.g. for GUI plot updates)."""
        self._external_listener = listener

    def start(self) -> bool:
        """Connects the source and begins validated ingestion."""
        if not self.source.connect():
            logger.error("Failed to connect source '%s'", self.source.source_id)
            return False

        self.source.start_stream(self._on_raw_record_received)
        logger.info("IngestionPipeline started for source '%s'.", self.source.source_id)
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
            return round(conv.canonical_value, 6), conv.canonical_unit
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

        try:
            self.queue.put_nowait(validated_record)
        except queue.Full:
            self.dropped_samples_count += 1
            logger.warning("Ingestion queue full! Dropped sample for channel %s, seq %d",
                           raw_record.channel_id, raw_record.sequence_number)

        if self._external_listener:
            try:
                self._external_listener(validated_record)
            except Exception as exc:
                logger.error("Error in external telemetry listener: %s", exc)

    def get_record(self, timeout: float = 0.1) -> MeasurementRecord | None:
        """Retrieves the next validated record from the queue."""
        try:
            return self.queue.get(timeout=timeout)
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
        return records
