"""Telemetry Ingestion Validation Engine."""

import logging
import math
import time
from collections import deque
from datetime import datetime
import numpy as np

from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.validation.validation_policy import ValidationPolicy

logger = logging.getLogger(__name__)


class ValidationEngine:
    """
    Ingestion validation engine checking data integrity, sequence continuity,
    timestamp freshness, sensor limits, and flatlines.
    Preserves raw measurement immutability.
    """

    def __init__(self, policy: ValidationPolicy | None = None) -> None:
        self.policy = policy or ValidationPolicy()
        self._last_seq: dict[str, int] = {}
        self._last_source_ts: dict[str, datetime] = {}
        self._last_receive_time: dict[str, float] = {}
        self._value_history: dict[str, deque[float]] = {}

        self.total_ingested = 0
        self.total_valid = 0
        self.total_defective = 0
        self.total_missing_sequences = 0
        self.total_duplicate_sequences = 0
        self.duplicate_timestamp_count = 0
        self.channel_sample_counts: dict[str, int] = {}
        self.channel_defect_counts: dict[str, int] = {}

    def reset(self) -> None:
        """Resets all internal validation tracking states and counters."""
        self._last_seq.clear()
        self._last_source_ts.clear()
        self._last_receive_time.clear()
        self._value_history.clear()
        self.total_ingested = 0
        self.total_valid = 0
        self.total_defective = 0
        self.total_missing_sequences = 0
        self.total_duplicate_sequences = 0
        self.duplicate_timestamp_count = 0
        self.channel_sample_counts.clear()
        self.channel_defect_counts.clear()

    @staticmethod
    def _normalize_unit_symbol(unit: str) -> str:
        """Normalizes notation variants (e.g. 'm/s2' vs 'm/s²', 'degC' vs '°C') for comparison."""
        normalized = unit.strip()
        for src, dst in (
            ("²", "2"),
            ("³", "3"),
            ("⁻¹", "-1"),
            ("⁻²", "-2"),
            ("µ", "u"),
            ("μ", "u"),
            ("°C", "degC"),
            ("°F", "degF"),
        ):
            normalized = normalized.replace(src, dst)
        return normalized.lower()

    def validate_record(
        self,
        record: MeasurementRecord,
        channel_config: ChannelConfig | None = None,
    ) -> MeasurementRecord:
        """
        Validates an incoming record against data contracts and policy rules.
        Returns a new MeasurementRecord with updated quality_status flags.
        Raw values, units, and timestamps are strictly preserved.
        """
        self.total_ingested += 1
        cid = record.channel_id
        self.channel_sample_counts[cid] = self.channel_sample_counts.get(cid, 0) + 1

        # Preserve any pre-existing quality flags
        flags = QualityStatus(record.quality_status)

        # 1. Non-finite check (NaN, +Inf, -Inf)
        if not math.isfinite(record.raw_value) or not math.isfinite(record.engineering_value):
            flags |= QualityStatus.NON_FINITE

        # 2. Channel physical range check (if channel_config provided)
        if channel_config and math.isfinite(record.engineering_value):
            if (record.engineering_value < channel_config.min_range or
                    record.engineering_value > channel_config.max_range):
                flags |= QualityStatus.OUT_OF_RANGE

        # 3. Unit consistency check (recognizes ASCII vs Unicode notation equivalents)
        if channel_config and self.policy.enforce_unit_consistency:
            if (
                self._normalize_unit_symbol(record.raw_unit) != self._normalize_unit_symbol(channel_config.raw_unit)
                or self._normalize_unit_symbol(record.engineering_unit) != self._normalize_unit_symbol(channel_config.engineering_unit)
            ):
                flags |= QualityStatus.MALFORMED

        # 4. Sequence Continuity & Monotonicity
        current_seq = record.sequence_number
        if cid in self._last_seq and self.policy.enforce_monotonic_sequence:
            last_seq = self._last_seq[cid]
            if current_seq == last_seq:
                flags |= QualityStatus.DUPLICATE_SEQ
                self.total_duplicate_sequences += 1
            elif current_seq < last_seq:
                flags |= QualityStatus.OUT_OF_ORDER
            elif current_seq > last_seq + 1:
                flags |= QualityStatus.MISSING_SEQ
                self.total_missing_sequences += (current_seq - last_seq - 1)
        self._last_seq[cid] = current_seq

        # 5. Timestamp Skew, Latency & Order Checks
        current_ts = record.source_timestamp
        receive_ts = record.receive_timestamp

        # Time skew into future relative to receive clock
        time_diff = (current_ts - receive_ts).total_seconds()
        if time_diff > self.policy.max_future_skew_seconds:
            flags |= QualityStatus.TIME_SKEW_FUTURE

        # Transmission latency exceeding allowable window (stale / delayed transmission)
        latency = (receive_ts - current_ts).total_seconds()
        if latency > self.policy.max_latency_seconds:
            flags |= QualityStatus.STALE_DROPOUT

        # Out-of-order / duplicate timestamp arrival
        if cid in self._last_source_ts:
            last_ts = self._last_source_ts[cid]
            if current_ts < last_ts:
                flags |= QualityStatus.OUT_OF_ORDER
            elif current_ts == last_ts:
                self.duplicate_timestamp_count += 1
                logger.warning(
                    "Duplicate timestamp detected on channel '%s' at %s (count=%d).",
                    cid,
                    current_ts.isoformat(),
                    self.duplicate_timestamp_count,
                )
        self._last_source_ts[cid] = current_ts
        self._last_receive_time[cid] = time.time()

        # 6. Flatline Detection (rolling window variance check)
        if cid not in self._value_history:
            self._value_history[cid] = deque(maxlen=self.policy.flatline_window_size)
        history = self._value_history[cid]
        history.append(record.engineering_value)

        if len(history) == self.policy.flatline_window_size:
            var = float(np.var(list(history)))
            if var < self.policy.flatline_variance_threshold:
                flags |= QualityStatus.FLATLINE

        # Aggregate metrics
        if flags.is_good():
            self.total_valid += 1
        else:
            self.total_defective += 1
            self.channel_defect_counts[cid] = self.channel_defect_counts.get(cid, 0) + 1

        # Return validated record (raw values strictly unchanged, flags synchronized)
        updated_flags = flags.to_quality_flags()
        if int(flags) == record.quality_status and record.quality_flags == updated_flags:
            return record

        return record.model_copy(update={
            "quality_status": int(flags),
            "quality_flags": updated_flags,
        })

    def check_stale_channels(self, current_time: float | None = None) -> list[str]:
        """
        Identifies channels that have not received data within stale_timeout_seconds.
        """
        now = current_time if current_time is not None else time.time()
        stale_channels: list[str] = []

        for cid, last_rx in self._last_receive_time.items():
            if (now - last_rx) > self.policy.stale_timeout_seconds:
                stale_channels.append(cid)

        return stale_channels
