"""Deterministic 4-channel synthetic sensor telemetry simulator."""

from datetime import datetime, timezone, timedelta
from typing import Iterator

from astra_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astra_test.contracts.fault import FaultConfig
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.simulator.channel_generators import (
    BaseChannelGenerator,
    FlowGenerator,
    PressureGenerator,
    TemperatureGenerator,
    VibrationGenerator,
)
from astra_test.simulator.fault_injector import FaultInjector


class DeterministicSimulator:
    """
    Master 4-channel deterministic synthetic sensor simulator.
    Guarantees bit-for-bit repeatability when initialized with the same random seed.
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
        self.start_time = start_time or datetime.now(timezone.utc)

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

    def generate_step(self, t: float) -> list[MeasurementRecord]:
        """
        Generates a sample for all enabled channels at simulation time t (seconds since start).
        Returns a list of valid MeasurementRecord objects.
        """
        records: list[MeasurementRecord] = []
        base_source_ts = self.start_time + timedelta(seconds=t)
        base_receive_ts = datetime.now(timezone.utc)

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
                quality_status=quality,
                calibration_version=chan_cfg.calibration_version,
                acquisition_source=chan_cfg.source_adapter,
                schema_version="1.0.0",
            )
            records.append(record)

        return records

    def generate_sequence(self, duration_s: float, sample_rate_hz: float = 10.0) -> list[MeasurementRecord]:
        """
        Generates a complete batch sequence of measurements over duration_s.
        """
        dt = 1.0 / sample_rate_hz
        total_steps = int(duration_s * sample_rate_hz)
        all_records: list[MeasurementRecord] = []

        for step in range(total_steps):
            t = step * dt
            step_records = self.generate_step(t)
            all_records.extend(step_records)

        return all_records

    def stream(self, duration_s: float, sample_rate_hz: float = 10.0) -> Iterator[list[MeasurementRecord]]:
        """Yields measurement batches at each time step."""
        dt = 1.0 / sample_rate_hz
        total_steps = int(duration_s * sample_rate_hz)

        for step in range(total_steps):
            t = step * dt
            yield self.generate_step(t)
