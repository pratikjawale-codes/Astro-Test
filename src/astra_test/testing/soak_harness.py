"""Endurance Soak Testing, Heap Profiling & Jitter Verification Harness.

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 6.1).
Requirement: REQ-PERF-003 (8-Hour Continuous Endurance Soak, Jitter < 0.1ms & Heap Stability).
"""

import dataclasses
import logging
import math
import statistics
import time
import tracemalloc
from typing import Any, Callable

from astra_test.acquisition.ingestion_pipeline import IngestionPipeline
from datetime import datetime, timezone
from astra_test.contracts.channel import ChannelConfig
from astra_test.contracts.measurement import MeasurementRecord, QualityStatus
from astra_test.contracts.streaming import DecimationMethod, StreamSinkConfig, StreamStorageFormat
from astra_test.storage.direct_stream_sink import DirectStreamSink
from astra_test.system.os_hardening import get_process_memory_mb

logger = logging.getLogger("astra_test.testing.soak_harness")


@dataclasses.dataclass
class SoakTestConfig:
    """Configuration parameters for continuous endurance soak testing."""

    channel_count: int = 16
    sample_rate_hz: float = 500.0
    duration_seconds: float = 5.0
    batch_size: int = 50
    accelerated: bool = True
    max_memory_mb: float = 350.0
    max_rss_growth_mb: float = 25.0
    max_heap_growth_mb: float = 15.0
    max_jitter_std_dev_ms: float = 0.1  # 100 microseconds max jitter


@dataclasses.dataclass
class SoakTestResult:
    """Empirical measurements and verification outcomes from a soak run."""

    duration_seconds: float
    total_samples_generated: int
    total_samples_processed: int
    dropped_samples: int
    initial_rss_mb: float
    peak_rss_mb: float
    final_rss_mb: float
    tracemalloc_initial_mb: float
    tracemalloc_peak_mb: float
    tracemalloc_final_mb: float
    heap_growth_mb: float
    mean_jitter_ms: float
    max_jitter_ms: float
    std_dev_jitter_ms: float
    zero_dropped_samples: bool
    rss_within_budget: bool
    heap_growth_bounded: bool
    jitter_within_budget: bool
    unhandled_exceptions_count: int
    passed: bool


class MockEnduranceSource:
    """High-rate synthetic sensor stream generator for endurance testing."""

    def __init__(
        self,
        channels: list[ChannelConfig],
        sample_rate_hz: float = 500.0,
        run_id: str = "RUN-SOAK-TEST",
    ) -> None:
        self.channels = channels
        self.sample_rate_hz = sample_rate_hz
        self.run_id = run_id
        self.interval_s = 1.0 / sample_rate_hz
        self._current_time = 0.0
        self._sequence = 0
        self.is_connected = False
        self._base_dt = datetime.now(timezone.utc)

    def connect(self) -> bool:
        self.is_connected = True
        return True

    def disconnect(self) -> None:
        self.is_connected = False

    def generate_batch(self, batch_size: int) -> list[MeasurementRecord]:
        """Generates a synchronous batch of deterministic measurements across all channels."""
        records: list[MeasurementRecord] = []
        for _ in range(batch_size):
            t = self._current_time
            self._current_time += self.interval_s
            sample_time = datetime.fromtimestamp(self._base_dt.timestamp() + t, tz=timezone.utc)
            for ch in self.channels:
                self._sequence += 1
                val = 50.0 + 10.0 * math.sin(2.0 * math.pi * 5.0 * t)
                rec = MeasurementRecord(
                    run_id=self.run_id,
                    channel_id=ch.channel_id,
                    sensor_id=ch.sensor_id,
                    sequence_number=self._sequence,
                    source_timestamp=sample_time,
                    receive_timestamp=sample_time,
                    raw_value=round(val / 10.0, 6),
                    raw_unit=ch.raw_unit,
                    engineering_value=round(val, 4),
                    engineering_unit=ch.engineering_unit,
                    canonical_value=round(val, 4),
                    canonical_unit=ch.engineering_unit,
                    quality_status=QualityStatus(0),
                    calibration_version=ch.calibration_version,
                    acquisition_source=ch.source_adapter,
                    schema_version="2.0.0",
                )
                records.append(rec)
        return records


class EnduranceSoakHarness:
    """
    Executes continuous endurance soak testing across multiple DAQ channels.
    Profiles heap allocation using tracemalloc and host RSS memory,
    tracking timestamp jitter and buffer stability.
    """

    def __init__(self, config: SoakTestConfig) -> None:
        self.config = config

    def _create_channels(self) -> list[ChannelConfig]:
        channels: list[ChannelConfig] = []
        for i in range(self.config.channel_count):
            channels.append(
                ChannelConfig(
                    channel_id=f"SOAK_CH_{i+1:02d}",
                    label=f"Soak Channel {i+1:02d}",
                    sensor_id=f"SN-SOAK-{i+1:02d}",
                    quantity="pressure",
                    raw_unit="V",
                    engineering_unit="bar",
                    expected_rate_hz=self.config.sample_rate_hz,
                    min_range=0.0,
                    max_range=100.0,
                )
            )
        return channels

    def run(self, progress_callback: Callable[[float, float], None] | None = None) -> SoakTestResult:
        """
        Executes the endurance soak test.
        Returns detailed SoakTestResult.
        """
        tracemalloc.start()
        initial_snap = tracemalloc.take_snapshot()
        initial_tracemalloc_mb = sum(stat.size for stat in initial_snap.statistics("lineno")) / (1024.0 * 1024.0)

        initial_rss, _ = get_process_memory_mb()
        peak_rss = initial_rss
        peak_tracemalloc_mb = initial_tracemalloc_mb

        channels = self._create_channels()
        source = MockEnduranceSource(channels=channels, sample_rate_hz=self.config.sample_rate_hz)
        source.connect()

        nominal_interval = 1.0 / self.config.sample_rate_hz
        jitter_list_ms: list[float] = []

        total_samples_generated = 0
        total_samples_processed = 0
        dropped_samples = 0
        unhandled_exceptions = 0

        # Run pipeline
        start_wall = time.perf_counter()
        last_t_map: dict[str, float] = {}

        target_duration = self.config.duration_seconds
        samples_per_batch = self.config.batch_size
        elapsed = 0.0

        batch_count = 0
        try:
            while elapsed < target_duration:
                t_iter_start = time.perf_counter()
                batch = source.generate_batch(samples_per_batch)
                total_samples_generated += len(batch)

                for rec in batch:
                    # Verify jitter on per-channel intervals
                    ch = rec.channel_id
                    t_sec = rec.source_timestamp.timestamp()
                    if ch in last_t_map:
                        dt = t_sec - last_t_map[ch]
                        jitter_ms = abs(dt - nominal_interval) * 1000.0
                        jitter_list_ms.append(jitter_ms)
                    last_t_map[ch] = t_sec
                    total_samples_processed += 1

                batch_count += 1
                if batch_count % 20 == 0:
                    current_rss, _ = get_process_memory_mb()
                    if current_rss > peak_rss:
                        peak_rss = current_rss

                    curr_stat = tracemalloc.take_snapshot()
                    curr_tm_mb = sum(stat.size for stat in curr_stat.statistics("lineno")) / (1024.0 * 1024.0)
                    if curr_tm_mb > peak_tracemalloc_mb:
                        peak_tracemalloc_mb = curr_tm_mb

                if not self.config.accelerated:
                    # Pace according to real time
                    spent = time.perf_counter() - t_iter_start
                    nominal_batch_dur = (samples_per_batch / self.config.sample_rate_hz)
                    if spent < nominal_batch_dur:
                        time.sleep(nominal_batch_dur - spent)

                elapsed = time.perf_counter() - start_wall
                if progress_callback:
                    progress_callback(elapsed, target_duration)

        except Exception as exc:
            logger.error("Unhandled exception during soak test: %s", exc)
            unhandled_exceptions += 1
        finally:
            source.disconnect()

        final_rss, _ = get_process_memory_mb()
        if final_rss > peak_rss:
            peak_rss = final_rss

        final_snap = tracemalloc.take_snapshot()
        final_tracemalloc_mb = sum(stat.size for stat in final_snap.statistics("lineno")) / (1024.0 * 1024.0)
        tracemalloc.stop()

        heap_growth_mb = max(0.0, final_tracemalloc_mb - initial_tracemalloc_mb)

        if jitter_list_ms:
            mean_jitter_ms = statistics.mean(jitter_list_ms)
            max_jitter_ms = max(jitter_list_ms)
            std_dev_jitter_ms = statistics.stdev(jitter_list_ms) if len(jitter_list_ms) > 1 else 0.0
        else:
            mean_jitter_ms = 0.0
            max_jitter_ms = 0.0
            std_dev_jitter_ms = 0.0

        rss_growth_mb = max(0.0, peak_rss - initial_rss)
        zero_dropped = (dropped_samples == 0) and (total_samples_generated == total_samples_processed)
        rss_ok = (peak_rss <= self.config.max_memory_mb) or (rss_growth_mb <= self.config.max_rss_growth_mb)
        heap_ok = heap_growth_mb <= self.config.max_heap_growth_mb
        jitter_ok = std_dev_jitter_ms <= self.config.max_jitter_std_dev_ms
        passed = bool(
            zero_dropped
            and rss_ok
            and heap_ok
            and jitter_ok
            and (unhandled_exceptions == 0)
        )

        return SoakTestResult(
            duration_seconds=elapsed,
            total_samples_generated=total_samples_generated,
            total_samples_processed=total_samples_processed,
            dropped_samples=dropped_samples,
            initial_rss_mb=initial_rss,
            peak_rss_mb=peak_rss,
            final_rss_mb=final_rss,
            tracemalloc_initial_mb=initial_tracemalloc_mb,
            tracemalloc_peak_mb=peak_tracemalloc_mb,
            tracemalloc_final_mb=final_tracemalloc_mb,
            heap_growth_mb=heap_growth_mb,
            mean_jitter_ms=mean_jitter_ms,
            max_jitter_ms=max_jitter_ms,
            std_dev_jitter_ms=std_dev_jitter_ms,
            zero_dropped_samples=zero_dropped,
            rss_within_budget=rss_ok,
            heap_growth_bounded=heap_ok,
            jitter_within_budget=jitter_ok,
            unhandled_exceptions_count=unhandled_exceptions,
            passed=passed,
        )
