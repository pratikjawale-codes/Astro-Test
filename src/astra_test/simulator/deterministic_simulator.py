"""Deterministic 4-channel synthetic sensor telemetry simulator."""

import logging
import math
from datetime import datetime, timezone, timedelta
from typing import Iterator

from astra_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astra_test.contracts.fault import FaultConfig
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.unit import CanonicalQuantity, PressureReference
from astra_test.services.unit_service import UnitService
from astra_test.simulator.channel_generators import (
    BaseChannelGenerator,
    FlowGenerator,
    PressureGenerator,
    TemperatureGenerator,
    VibrationGenerator,
)
from astra_test.simulator.fault_injector import FaultInjector

logger = logging.getLogger("astra_test.simulator.deterministic")

DEFAULT_SIM_START_TIME: datetime = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


class DeterministicSimulator:
    """
    Master 4-channel deterministic synthetic sensor simulator.
    Guarantees bit-for-bit repeatability when initialized with the same random seed.
    Integrates UnitService for canonical SI unit conversion.
    """

    def __init__(
        self,
        run_id: str = "SIM-RUN-001",
        channels: dict[str, ChannelConfig] | None = None,
        faults: list[FaultConfig] | None = None,
        seed: int = 42,
        start_time: datetime | None = None,
    ) -> None:
        self.run_id = run_id
        self.seed = seed
        self.channels = channels or get_default_synthetic_channels()
        self.fault_injector = FaultInjector(faults or [], seed=seed)
        self.start_time = start_time if start_time is not None else DEFAULT_SIM_START_TIME
        self.unit_service = UnitService()

        self._generators: dict[str, BaseChannelGenerator] = {}
        self._sequence_counters: dict[str, int] = {}
        self._init_generators()

    def _init_generators(self) -> None:
        """Instantiates deterministic channel generators with fixed sub-seeds."""
        gen_factories = {
            "CH-001": lambda s: PressureGenerator(channel_id="CH-001", seed=s),
            "CH-002": lambda s: TemperatureGenerator(channel_id="CH-002", seed=s),
            "CH-003": lambda s: VibrationGenerator(channel_id="CH-003", seed=s),
            "CH-004": lambda s: FlowGenerator(channel_id="CH-004", seed=s),
        }

        for idx, (chan_id, _) in enumerate(self.channels.items()):
            factory = gen_factories.get(chan_id, lambda s: PressureGenerator(channel_id=chan_id, seed=s))
            self._generators[chan_id] = factory(self.seed + (idx + 1) * 100)
            self._sequence_counters[chan_id] = 0

    def reset(self) -> None:
        """Resets the simulator sequence counters and random number generators."""
        self._init_generators()
        self.fault_injector = FaultInjector(self.fault_injector.faults, seed=self.seed)

    def _convert_to_canonical(
        self, chan_cfg: ChannelConfig, eng_val: float
    ) -> tuple[float | None, str | None]:
        """Converts engineering value to canonical SI value and unit via UnitService."""
        if not math.isfinite(eng_val):
            return eng_val, chan_cfg.canonical_unit or chan_cfg.engineering_unit

        if not chan_cfg.canonical_quantity:
            return eng_val, chan_cfg.canonical_unit or chan_cfg.engineering_unit

        try:
            pref = (
                PressureReference.GAUGE
                if chan_cfg.canonical_quantity == CanonicalQuantity.PRESSURE
                else None
            )
            conv = self.unit_service.to_canonical(
                value=eng_val,
                from_unit=chan_cfg.engineering_unit,
                quantity=chan_cfg.canonical_quantity,
                pressure_reference=pref,
            )
            return round(conv.canonical_value, 6), conv.canonical_unit
        except Exception as exc:
            logger.warning("Canonical SI conversion failed for %s: %s", chan_cfg.channel_id, exc)
            return eng_val, chan_cfg.canonical_unit or chan_cfg.engineering_unit

    def generate_step(self, t: float) -> list[MeasurementRecord]:
        """
        Generates a sample for all enabled channels at simulation time t (seconds since start).
        Returns a list of valid MeasurementRecord objects with canonical SI conversion.
        """
        records: list[MeasurementRecord] = []
        base_source_ts = self.start_time + timedelta(seconds=t)
        base_receive_ts = self.start_time + timedelta(seconds=t)

        for chan_id, chan_cfg in self.channels.items():
            if not chan_cfg.enabled:
                continue

            generator = self._generators.get(chan_id)
            if not generator:
                continue

            # Generate nominal physics
            eng_val, raw_val = generator.generate_nominal(t)
            seq = self._sequence_counters[chan_id]
            self._sequence_counters[chan_id] += 1

            # Apply deterministic fault injection
            (
                out_seq,
                out_source_ts,
                out_receive_ts,
                out_eng,
                out_raw,
                quality,
                should_emit,
            ) = self.fault_injector.process_sample(
                channel_id=chan_id,
                t=t,
                seq=seq,
                source_ts=base_source_ts,
                receive_ts=base_receive_ts,
                eng_val=eng_val,
                raw_val=raw_val,
            )

            if not should_emit:
                continue

            can_val, can_unit = self._convert_to_canonical(chan_cfg, out_eng)

            record = MeasurementRecord(
                run_id=self.run_id,
                channel_id=chan_id,
                sensor_id=chan_cfg.sensor_id,
                sequence_number=out_seq,
                source_timestamp=out_source_ts,
                receive_timestamp=out_receive_ts,
                raw_value=round(out_raw, 6),
                raw_unit=chan_cfg.raw_unit,
                engineering_value=round(out_eng, 4),
                engineering_unit=chan_cfg.engineering_unit,
                canonical_value=can_val,
                canonical_unit=can_unit,
                quality_status=quality,
                calibration_version=chan_cfg.calibration_version,
                acquisition_source=chan_cfg.source_adapter,
                schema_version="2.0.0",
            )
            records.append(record)

        # Check for any delayed samples whose release time has arrived (delayed packet burst)
        ready_delayed = self.fault_injector.pop_ready_delayed_samples(t)
        for item in ready_delayed:
            delayed_record = self._make_delayed_record(item)
            if delayed_record:
                records.append(delayed_record)

        return records

    def _make_delayed_record(self, item: dict) -> MeasurementRecord | None:
        """Constructs a MeasurementRecord from a buffered delayed sample dict."""
        chan_id = item["channel_id"]
        chan_cfg = self.channels.get(chan_id)
        if not chan_cfg:
            return None
        can_val, can_unit = self._convert_to_canonical(chan_cfg, item["eng_val"])
        return MeasurementRecord(
            run_id=self.run_id,
            channel_id=chan_id,
            sensor_id=chan_cfg.sensor_id,
            sequence_number=item["seq"],
            source_timestamp=item["source_ts"],
            receive_timestamp=item["receive_ts"],
            raw_value=round(item["raw_val"], 6),
            raw_unit=chan_cfg.raw_unit,
            engineering_value=round(item["eng_val"], 4),
            engineering_unit=chan_cfg.engineering_unit,
            canonical_value=can_val,
            canonical_unit=can_unit,
            quality_status=item["quality"],
            calibration_version=chan_cfg.calibration_version,
            acquisition_source=chan_cfg.source_adapter,
            schema_version="2.0.0",
        )

    @property
    def pending_delayed_count(self) -> int:
        """Returns the number of delayed samples currently buffered awaiting release."""
        return self.fault_injector.pending_delayed_count

    @property
    def has_pending_delayed(self) -> bool:
        """Indicates whether delayed samples remain buffered."""
        return self.fault_injector.has_pending_delayed()

    def drain_delayed_samples(self) -> list[MeasurementRecord]:
        """
        Drains all remaining delayed samples from the fault injector buffer and constructs
        MeasurementRecord objects for each, ensuring no buffered samples are silently lost.
        """
        drained_raw = self.fault_injector.drain_all_delayed_samples()
        records: list[MeasurementRecord] = []
        for item in drained_raw:
            delayed_rec = self._make_delayed_record(item)
            if delayed_rec:
                records.append(delayed_rec)
        return records

    def generate_sequence(
        self,
        duration_s: float,
        sample_rate_hz: float = 10.0,
        drain_pending: bool = True,
    ) -> list[MeasurementRecord]:
        """
        Generates a complete batch sequence of measurements over duration_s.

        If drain_pending is True (default), any delayed samples still buffered at the
        end of duration_s are automatically drained and appended to prevent silent data loss.
        If False, pending samples remain in the buffer and can be inspected via pending_delayed_count
        or retrieved using drain_delayed_samples().
        """
        dt = 1.0 / sample_rate_hz
        total_steps = int(duration_s * sample_rate_hz)
        all_records: list[MeasurementRecord] = []

        for step in range(total_steps):
            t = step * dt
            step_records = self.generate_step(t)
            all_records.extend(step_records)

        if drain_pending and self.has_pending_delayed:
            all_records.extend(self.drain_delayed_samples())

        return all_records

    def stream(self, duration_s: float, sample_rate_hz: float = 10.0) -> Iterator[list[MeasurementRecord]]:
        """Yields measurement batches at each time step."""
        dt = 1.0 / sample_rate_hz
        total_steps = int(duration_s * sample_rate_hz)

        for step in range(total_steps):
            t = step * dt
            yield self.generate_step(t)
