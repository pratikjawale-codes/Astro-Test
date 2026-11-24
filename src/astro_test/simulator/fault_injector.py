"""Deterministic fault injection engine for synthetic sensor data."""

from datetime import datetime, timedelta
import numpy as np
from astro_test.contracts.fault import FaultConfig, FaultType
from astro_test.contracts.quality_status import QualityStatus


class FaultInjector:
    """
    Applies deterministic fault scenarios to synthetic telemetry samples.
    """

    def __init__(self, faults: list[FaultConfig] | None = None, seed: int = 42) -> None:
        self.faults = faults or []
        self.rng = np.random.default_rng(seed)
        self._flatline_values: dict[str, tuple[float, float]] = {}
        self._delayed_buffer: list[dict] = []

    def get_active_faults(self, channel_id: str, t: float) -> list[FaultConfig]:
        """Returns all faults currently active for the specified channel at time t."""
        return [
            f for f in self.faults
            if f.is_active_at(t) and (channel_id in f.target_channels or "ALL" in f.target_channels)
        ]

    def process_sample(
        self,
        channel_id: str,
        t: float,
        seq: int,
        source_ts: datetime,
        receive_ts: datetime,
        eng_val: float,
        raw_val: float,
    ) -> tuple[int, datetime, datetime, float, float, int, bool]:
        """
        Applies active faults to the sample.
        Returns:
            (seq, source_ts, receive_ts, eng_val, raw_val, quality_status, should_emit)
        """
        active_faults = self.get_active_faults(channel_id, t)
        quality = QualityStatus.GOOD
        should_emit = True

        for fault in active_faults:
            params = fault.parameters

            if fault.fault_type == FaultType.SPIKE:
                magnitude = params.get("magnitude", 2500.0)
                eng_val += magnitude
                raw_val += magnitude / 100.0
                quality |= QualityStatus.SPIKE_DETECTED

            elif fault.fault_type == FaultType.DRIFT:
                slope = params.get("slope", 50.0)  # units per second
                elapsed = t - fault.start_time_s
                drift = slope * elapsed
                eng_val += drift
                raw_val += drift / 100.0
                quality |= QualityStatus.DRIFT_DETECTED

            elif fault.fault_type == FaultType.FLATLINE:
                if channel_id not in self._flatline_values:
                    self._flatline_values[channel_id] = (eng_val, raw_val)
                eng_val, raw_val = self._flatline_values[channel_id]
                quality |= QualityStatus.FLATLINE

            elif fault.fault_type == FaultType.DROPOUT:
                dropout_val = params.get("dropout_value", 0.0)
                eng_val = dropout_val
                raw_val = dropout_val
                quality |= QualityStatus.STALE_DROPOUT

            elif fault.fault_type == FaultType.NOISE_INCREASE:
                extra_noise_std = params.get("noise_std", 150.0)
                noise = float(self.rng.normal(0.0, extra_noise_std))
                eng_val += noise
                raw_val += noise / 100.0

            elif fault.fault_type == FaultType.MISSING_SAMPLES:
                # Omit sample from emission to simulate dropped packet
                should_emit = False
                quality |= QualityStatus.MISSING_SEQ

            elif fault.fault_type == FaultType.DELAYED_SAMPLES:
                delay_sec = params.get("delay_seconds", 0.5)
                # True delayed transmission: hold sample back in buffer and release at t + delay_sec
                delayed_rx = receive_ts + timedelta(seconds=delay_sec)
                self._delayed_buffer.append({
                    "channel_id": channel_id,
                    "release_time_s": t + delay_sec,
                    "seq": seq,
                    "source_ts": source_ts,
                    "receive_ts": delayed_rx,
                    "eng_val": eng_val,
                    "raw_val": raw_val,
                    "quality": int(quality),
                })
                should_emit = False

            elif fault.fault_type == FaultType.OUT_OF_ORDER:
                # Invert sequence number and source timestamp
                seq = max(0, seq - 1)
                source_ts = source_ts - timedelta(milliseconds=20)
                quality |= QualityStatus.OUT_OF_ORDER

            elif fault.fault_type == FaultType.TIME_SKEW:
                skew_sec = params.get("skew_seconds", 5.0)
                source_ts = source_ts + timedelta(seconds=skew_sec)
                quality |= QualityStatus.TIME_SKEW_FUTURE

        # Clean up flatline cache when fault is no longer active
        if FaultType.FLATLINE not in [f.fault_type for f in active_faults] and channel_id in self._flatline_values:
            del self._flatline_values[channel_id]

        return seq, source_ts, receive_ts, eng_val, raw_val, int(quality), should_emit

    def pop_ready_delayed_samples(self, current_t: float) -> list[dict]:
        """
        Pops and returns all delayed samples whose release time has arrived (release_time_s <= current_t).
        Simulates arrival of delayed packet / burst delivery.
        """
        ready: list[dict] = []
        remaining: list[dict] = []
        for item in self._delayed_buffer:
            if item["release_time_s"] <= current_t:
                ready.append(item)
            else:
                remaining.append(item)
        self._delayed_buffer = remaining
        return ready

    @property
    def pending_delayed_count(self) -> int:
        """Returns the number of delayed samples currently buffered awaiting release."""
        return len(self._delayed_buffer)

    def has_pending_delayed(self) -> bool:
        """Checks if any delayed samples remain buffered."""
        return len(self._delayed_buffer) > 0

    def drain_all_delayed_samples(self) -> list[dict]:
        """
        Drains and returns all remaining delayed samples in the buffer regardless of release time.
        Used at sequence termination or shutdown to prevent silent loss of buffered records.
        """
        drained = list(self._delayed_buffer)
        self._delayed_buffer.clear()
        return drained
