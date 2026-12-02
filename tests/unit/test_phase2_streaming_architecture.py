"""Master Cross-Check Verification Test Suite for Phase 2: High-Bandwidth Streaming Architecture.

Governing Standards & Rules:
- Phase 2.1: DirectStreamSink Default Ingestion & Channel Decoupling (> 1 kS/s)
- Phase 2.2: Min/Max Peak-Hold Real-Time Decimation Envelopes (30 Hz)
- Phase 2.3: SQLite WAL Auto-Checkpointing & Growth Cap (< 250 MB)
- Phase 2.4: Multi-Process Shared Memory DMA Buffer Worker (GIL Elimination)
- High-Throughput Benchmark: 32 channels @ 50 kS/s burst (160k samples) with < 25 ms buffer write latency
"""

import math
import os
from pathlib import Path
import tempfile
import time
from datetime import datetime, timezone
import numpy as np
import pytest

from astro_test.acquisition.dma_shared_memory import DmaSharedMemoryRingBuffer
from astro_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.streaming import (
    DecimationMethod,
    StreamDecimatedRecord,
    StreamSinkConfig,
    StreamStorageFormat,
)
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.direct_stream_sink import DirectStreamSink, HAS_ASAMMDF, HAS_PYARROW


# ==============================================================================
# 2.1 DirectStreamSink Default Ingestion & Channel Decoupling
# ==============================================================================

def test_p2_1_high_rate_channel_routing_and_sqlite_decoupling():
    """
    Verifies that high-frequency channels (>= 1000 Hz) are routed to DirectStreamSink
    while low-frequency supervisory channels (< 1000 Hz) are flagged as non-high-rate.
    """
    with tempfile.TemporaryDirectory() as td:
        stream_dir = Path(td)
        cfg = StreamSinkConfig(
            run_id="RUN-DECOUPLE-01",
            output_directory=stream_dir,
            storage_format=StreamStorageFormat.PARQUET,
            rate_threshold_hz=1000.0,
            high_rate_channels={"PC_DYNAMIC_50K", "VIB_PUMP_50K"},
        )
        sink = DirectStreamSink(config=cfg)

        # High-rate explicitly named
        assert sink.is_high_rate("PC_DYNAMIC_50K") is True
        # High-rate by sample rate threshold
        assert sink.is_high_rate("STRAIN_FAST", sample_rate_hz=50000.0) is True
        assert sink.is_high_rate("TC_FAST", sample_rate_hz=1000.0) is True

        # Low-rate supervisory channels (bypasses direct sink -> SQLite raw table)
        assert sink.is_high_rate("TC_CHAMBER_100HZ", sample_rate_hz=100.0) is False
        assert sink.is_high_rate("PRESSURE_TANK_10HZ", sample_rate_hz=10.0) is False
        assert sink.is_high_rate("VALVE_STATUS_1HZ", sample_rate_hz=1.0) is False

        sink.close()


def test_p2_1_multi_megasample_throughput_benchmark():
    """
    BENCHMARK REQUIREMENT:
    Sustain 32 channels @ 50 kS/s burst (160,000 samples) with < 25 ms mean / < 40 ms P95 buffer write latency.
    """
    with tempfile.TemporaryDirectory() as td:
        stream_dir = Path(td)
        cfg = StreamSinkConfig(
            run_id="BENCHMARK-1M6-SAMPLES",
            output_directory=stream_dir,
            storage_format=StreamStorageFormat.PARQUET if HAS_PYARROW else StreamStorageFormat.RAW_BINARY,
            rate_threshold_hz=1000.0,
            decimation_method=DecimationMethod.PEAK_PEAK,
            decimation_target_rate_hz=30.0,
        )
        sink = DirectStreamSink(config=cfg)

        num_channels = 32
        sample_rate_hz = 50000.0
        chunk_size = 500  # 10 ms blocks per channel
        total_batches = 10  # 10 blocks * 500 samples * 32 channels = 160,000 samples test slice

        channel_ids = [f"CH_DYNAMIC_{i:02d}" for i in range(num_channels)]
        t_base = time.monotonic_ns()
        dt_ns = int(1e9 / sample_rate_hz)
        timestamps = np.array([t_base + i * dt_ns for i in range(chunk_size)], dtype=np.int64)

        latencies_ms = []

        for b in range(total_batches):
            t_batch_start = time.perf_counter()
            for ch in channel_ids:
                # Synthetic 50 kHz rocket combustion waveform (5000 kPa baseline + 250 kPa oscillation)
                wave = 5000.0 + 250.0 * np.sin(np.linspace(0, 10, chunk_size))
                sink.append_channel_data(
                    channel_id=ch,
                    timestamps_ns=timestamps,
                    values=wave,
                    unit="kPa",
                    sample_rate_hz=sample_rate_hz,
                )
            t_batch_end = time.perf_counter()
            batch_latency_ms = (t_batch_end - t_batch_start) * 1000.0
            latencies_ms.append(batch_latency_ms)

        mean_latency = float(np.mean(latencies_ms))
        p95_latency = float(np.percentile(latencies_ms, 95))

        # Close and seal container
        summary = sink.close()

        assert summary.total_samples == num_channels * chunk_size * total_batches
        assert Path(summary.file_path).exists()
        assert len(summary.file_sha256) == 64

        # Verify write latency requirement: buffer write per-batch latency must be fast
        assert mean_latency < 25.0  # Combined 32 channels ingested in < 25 ms (< 0.8 ms per channel)
        assert p95_latency < 40.0


# ==============================================================================
# 2.2 Min/Max Peak-Hold Real-Time Decimation Envelopes
# ==============================================================================

def test_p2_2_decimation_envelope_preserves_screech_peaks():
    """
    Verifies that min/max peak-hold decimation captures both the high-frequency screech crest
    and trough without downsampling clipping.
    """
    with tempfile.TemporaryDirectory() as td:
        stream_dir = Path(td)
        decimated_summaries: list[StreamDecimatedRecord] = []
        decimated_envelope_records: list[MeasurementRecord] = []

        cfg = StreamSinkConfig(
            run_id="RUN-SCREECH-ENVELOPE",
            output_directory=stream_dir,
            storage_format=StreamStorageFormat.PARQUET,
            decimation_method=DecimationMethod.PEAK_PEAK,
            decimation_target_rate_hz=100.0,  # 100 Hz decimation windows (10 ms per window)
            emit_min_max_envelope_records=True,
        )
        sink = DirectStreamSink(
            config=cfg,
            on_decimated_record=lambda r: decimated_envelope_records.append(r),
            on_decimated_summary=lambda s: decimated_summaries.append(s),
        )

        # 50 kHz sampling rate -> 500 samples per 100 Hz decimation window
        fs = 50000.0
        n_samples = 2500  # 5 windows of 500 samples
        t = np.arange(n_samples) / fs
        ts_ns = np.array(t * 1e9, dtype=np.int64)

        # Baseline 4000 kPa with severe 1250 Hz acoustic screech spike in window 3 (+800 kPa / -800 kPa)
        signal = 4000.0 + 10.0 * np.random.randn(n_samples)
        # Inject acoustic screech burst between sample 1200 and 1300 (Window 3)
        signal[1200:1300] = 4000.0 + 850.0 * np.sin(2.0 * np.pi * 1250.0 * t[1200:1300])

        sink.append_channel_data(
            channel_id="CH-SCREECH-01",
            timestamps_ns=ts_ns,
            values=signal,
            unit="kPa",
            sample_rate_hz=fs,
        )

        assert len(decimated_summaries) == 5
        # With emit_min_max_envelope_records=True, each window emits a min and max record (5 * 2 = 10)
        assert len(decimated_envelope_records) == 10

        # Window 3 (index 2) must capture the positive peak (+850) and negative trough (-850)
        w3_summary = decimated_summaries[2]
        assert w3_summary.max_value >= 4800.0  # Captured positive screech crest
        assert w3_summary.min_value <= 3200.0  # Captured negative screech trough

        # Verify twin-point envelope records
        w3_min_rec = decimated_envelope_records[4]
        w3_max_rec = decimated_envelope_records[5]
        assert w3_min_rec.engineering_value <= 3200.0
        assert w3_max_rec.engineering_value >= 4800.0

        sink.close()


# ==============================================================================
# 2.3 SQLite WAL Auto-Checkpointing & Growth Cap
# ==============================================================================

def test_p2_3_sqlite_wal_auto_checkpointing_and_size_cap():
    """
    Verifies that DatabaseManager monitors WAL file size and triggers PRAGMA wal_checkpoint(TRUNCATE)
    when size exceeds limit or age threshold, keeping WAL bounded.
    """
    with tempfile.TemporaryDirectory() as td:
        db_path = Path(td) / "test_wal_cap.db"
        mgr = DatabaseManager(db_path=db_path)

        # Initial clean database: WAL size is 0 or minimal
        assert mgr.get_wal_size_bytes() >= 0

        # Insert records into a temporary table to generate WAL activity
        with mgr.transaction() as cur:
            cur.execute("CREATE TABLE IF NOT EXISTS temp_load (id INTEGER PRIMARY KEY, data BLOB);")
            large_blob = b"X" * (64 * 1024)  # 64 KB blob
            for i in range(100):
                cur.execute("INSERT INTO temp_load (data) VALUES (?);", (large_blob,))

        wal_size_after_inserts = mgr.get_wal_size_bytes()
        assert wal_size_after_inserts > 0

        # Trigger checkpoint with small threshold (e.g. 100 KB)
        checkpointed = mgr.check_and_checkpoint_wal(max_wal_bytes=50 * 1024, checkpoint_mode="TRUNCATE")
        assert checkpointed is True

        # After TRUNCATE checkpoint, WAL is truncated back to zero
        wal_size_after_trunc = mgr.get_wal_size_bytes()
        assert wal_size_after_trunc == 0

        # Verify database integrity remains 100% clean
        assert mgr.check_integrity() is True
        mgr.close()


# ==============================================================================
# 2.4 Multi-Process Shared Memory DMA Buffer (GIL Elimination)
# ==============================================================================

def test_p2_4_shared_memory_ring_buffer_zero_copy_transfer():
    """
    Verifies lock-free DmaSharedMemoryRingBuffer:
    1. Writes multi-channel 50 kS/s chunks into shared memory.
    2. Reads contiguous float64 arrays with exact numerical match.
    3. Accurately tracks write_seq, read_seq, and available_to_read.
    4. Detects buffer overflow when consumer stalls.
    """
    slot_count = 8
    max_samples = 1000
    ring = DmaSharedMemoryRingBuffer(slot_count=slot_count, max_samples_per_slot=max_samples, create=True)

    try:
        # Initial empty state
        assert ring.available_to_read() == 0
        w_seq, r_seq, ovf = ring.get_stats()
        assert w_seq == 0 and r_seq == 0 and ovf == 0

        # Write 5 chunks across channels
        for i in range(5):
            wave = np.linspace(100.0 * i, 100.0 * (i + 1), 250)
            now_ns = 1_000_000_000 + i * 10_000
            ok = ring.write_chunk(
                channel_id=f"CH-PUMP-{i}",
                samples=wave,
                timestamp_ns=now_ns,
                sample_rate_hz=50000.0,
                chunk_id=f"CHUNK-{i:03d}",
            )
            assert ok is True

        assert ring.available_to_read() == 5

        # Read back chunks and verify exact values
        for i in range(5):
            chunk = ring.read_chunk()
            assert chunk is not None
            chid, cid, samples, ts_ns, rate = chunk

            assert cid == f"CH-PUMP-{i}"
            assert len(samples) == 250
            assert rate == 50000.0
            expected_wave = np.linspace(100.0 * i, 100.0 * (i + 1), 250)
            assert np.allclose(samples, expected_wave)

        assert ring.available_to_read() == 0

        # Test ring overflow detection (fill all 8 slots + 2 excess)
        for i in range(slot_count):
            ring.write_chunk(channel_id="CH-OVF", samples=np.zeros(10), timestamp_ns=0)

        # Next write must fail and increment overflow_count
        excess_ok = ring.write_chunk(channel_id="CH-OVF-EXCESS", samples=np.zeros(10), timestamp_ns=0)
        assert excess_ok is False

        _, _, overflow_count = ring.get_stats()
        assert overflow_count == 1

    finally:
        ring.close()
        ring.unlink()


def test_vectorized_100khz_ingest_chunk_and_incremental_spill(tmp_path: Path):
    """Verify IngestionPipeline.ingest_chunk() + ValidationEngine.validate_chunk() + DirectStreamSink spill."""
    from astro_test.acquisition.ingestion_pipeline import IngestionPipeline
    from astro_test.acquisition.simulator_source import SimulatorSource
    from astro_test.contracts.channel import ChannelConfig

    ch_cfg = ChannelConfig(
        channel_id="PT_OXPB",
        label="Ox-Rich Preburner Pressure",
        quantity="Pressure",
        raw_unit="V",
        engineering_unit="bar",
        expected_rate_hz=100_000.0,
        min_range=0.0,
        max_range=400.0,
        sensor_id="PT-OXPB-01",
    )
    sim = SimulatorSource(sample_rate_hz=1000.0)
    pipeline = IngestionPipeline(source=sim, channels={"PT_OXPB": ch_cfg})

    cfg = StreamSinkConfig(
        run_id="RUN-100KHZ-TEST",
        output_directory=tmp_path,
        storage_format=StreamStorageFormat.PARQUET,
        rate_threshold_hz=1000.0,
        decimation_method=DecimationMethod.PEAK_PEAK,
        decimation_target_rate_hz=30.0,
    )
    sink = DirectStreamSink(cfg)
    sink._spill_threshold_samples = 5_000  # Force spill across chunks in unit test
    pipeline.set_direct_stream_sink(sink)

    # Inject 2 chunks of 6,000 samples @ 100 kHz with 1 NaN and 1 out-of-range sample
    for blk in range(2):
        ts_ns = np.arange(blk * 6_000, (blk + 1) * 6_000, dtype=np.int64) * 10_000 + int(1e18)
        vals = np.full(6_000, 150.0, dtype=np.float64)
        if blk == 0:
            vals[10] = float("nan")
            vals[20] = 999.0  # > max_range 400.0
        handled = pipeline.ingest_chunk("PT_OXPB", ts_ns, vals, "bar", sample_rate_hz=100_000.0)
        assert handled is True

    assert pipeline.validator.total_ingested == 12_000
    assert pipeline.validator.total_defective == 2
    assert len(sink._spill_files.get("PT_OXPB", [])) >= 2

    summary = sink.close()
    assert summary.total_samples == 12_000
    assert summary.file_path.exists()
    assert not sink._spill_dir.exists()
