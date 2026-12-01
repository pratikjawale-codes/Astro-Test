"""Automated Verification Suite for High-Throughput Direct Binary Streaming Decoupling (Gap 7).

Governing Specifications:
- ASAM MDF 4.10 / ISO 23274 (Standardized High-Speed DAQ Measurement Format)
- Apache Parquet Columnar Binary Format
- REQ-DATA-001: Contiguous Binary Streaming & Decimation
- REQ-SAFE-001 / REQ-SAFE-002: Strict Read-Only Metrology & Telemetry
- Physical Validity Gates: G-STREAM-01 to G-STREAM-04
"""

import math
from pathlib import Path
import tempfile
import time
from datetime import datetime, timezone

import numpy as np
import pytest
from asammdf import MDF
import pyarrow.parquet as pq

from astro_test.acquisition.chunk_buffer import SampleChunkAccumulator
from astro_test.acquisition.ingestion_pipeline import IngestionPipeline
from astro_test.acquisition.simulator_source import SimulatorSource
from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.hardware import QueueOverflowPolicy
from astro_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.streaming import (
    DecimationMethod,
    StreamDecimatedRecord,
    StreamSinkConfig,
    StreamStorageFormat,
    StreamingSessionSummary,
)
from astro_test.contracts.unit import CanonicalQuantity
from astro_test.storage.direct_stream_sink import DirectStreamSink


@pytest.fixture
def temp_stream_dir():
    with tempfile.TemporaryDirectory() as td:
        yield Path(td)


def make_meas(channel_id: str, seq: int, val: float, unit: str = "bar", ts_ns: int | None = None) -> MeasurementRecord:
    now_utc = datetime.now(timezone.utc)
    return MeasurementRecord(
        run_id="RUN-STREAM-TEST",
        channel_id=channel_id,
        sensor_id=f"SENSOR_{channel_id}",
        source_id="TEST_SOURCE",
        sequence_number=seq,
        sequence_origin=SequenceOrigin.ADAPTER,
        source_timestamp=now_utc,
        receive_timestamp=now_utc,
        receive_monotonic_ns=ts_ns or time.monotonic_ns(),
        raw_value=float(val),
        raw_unit=unit,
        engineering_value=float(val),
        engineering_unit=unit,
        canonical_value=float(val),
        canonical_unit=unit,
        quality_status=QualityStatus.GOOD,
        acquisition_source="STREAM_TEST",
    )


# -----------------------------------------------------------------------------
# 1. Configuration & Validation Tests
# -----------------------------------------------------------------------------
def test_stream_sink_config_validation(temp_stream_dir: Path):
    """Verifies StreamSinkConfig model constraints and defaults."""
    cfg = StreamSinkConfig(
        run_id="HOTFIRE-RUN-001",
        output_directory=temp_stream_dir,
        storage_format=StreamStorageFormat.MDF4,
        high_rate_channels={"PC_DYNAMIC", "ACCEL_Z"},
        rate_threshold_hz=2000.0,
    )
    assert cfg.run_id == "HOTFIRE-RUN-001"
    assert cfg.storage_format == StreamStorageFormat.MDF4
    assert "PC_DYNAMIC" in cfg.high_rate_channels
    assert cfg.rate_threshold_hz == 2000.0
    assert cfg.decimation_method == DecimationMethod.PEAK_PEAK
    assert cfg.decimation_target_rate_hz == 100.0


# -----------------------------------------------------------------------------
# 2. ASAM MDF4 Direct Streaming Tests
# -----------------------------------------------------------------------------
def test_direct_mdf4_streaming_multi_channel(temp_stream_dir: Path):
    """
    Simulates high-speed rocket hot-fire acquisition across 4 channels at 50 kS/s.
    Verifies lossless write, ASAM MDF 4.10 compliance, and re-reading fidelity.
    """
    cfg = StreamSinkConfig(
        run_id="RUN-HOTFIRE-50K",
        output_directory=temp_stream_dir,
        storage_format=StreamStorageFormat.MDF4,
        file_name="hotfire_dynamics.mf4",
        high_rate_channels={"PC_DYNAMIC", "INJ_OX_DYN", "ACCEL_AXIAL", "ACOUSTIC_MIC"},
    )
    sink = DirectStreamSink(config=cfg)
    assert sink.is_active

    fs = 50000.0
    duration_s = 1.0
    n_samples = int(fs * duration_s)  # 50,000 samples per channel
    base_ts = 1_000_000_000_000  # 1000s in ns
    dt_ns = int(1e9 / fs)

    t_ns = base_ts + np.arange(n_samples, dtype=np.int64) * dt_ns
    t_sec = np.arange(n_samples) / fs

    # Channel 1: Chamber dynamic pressure (sine 250 Hz acoustic wave)
    pc_vals = 45.0 + 3.5 * np.sin(2 * np.pi * 250.0 * t_sec)
    # Channel 2: Injector oxidizer dynamic pressure (sine 180 Hz)
    inj_vals = 55.0 + 2.0 * np.sin(2 * np.pi * 180.0 * t_sec)
    # Channel 3: Axial vibration (random Gaussian + 1200 Hz buzz)
    accel_vals = 1.2 * np.sin(2 * np.pi * 1200.0 * t_sec) + 0.1 * np.random.randn(n_samples)
    # Channel 4: Acoustic microphone (4 kHz screech tone)
    mic_vals = 0.5 * np.sin(2 * np.pi * 4000.0 * t_sec)

    # Ingest in 5 chunk blocks of 10,000 samples
    chunk_size = 10000
    for i in range(0, n_samples, chunk_size):
        idx_end = i + chunk_size
        sink.append_channel_data("PC_DYNAMIC", t_ns[i:idx_end], pc_vals[i:idx_end], unit="bar", sample_rate_hz=fs)
        sink.append_channel_data("INJ_OX_DYN", t_ns[i:idx_end], inj_vals[i:idx_end], unit="bar", sample_rate_hz=fs)
        sink.append_channel_data("ACCEL_AXIAL", t_ns[i:idx_end], accel_vals[i:idx_end], unit="g", sample_rate_hz=fs)
        sink.append_channel_data("ACOUSTIC_MIC", t_ns[i:idx_end], mic_vals[i:idx_end], unit="Pa", sample_rate_hz=fs)

    assert sink.total_samples == 4 * n_samples  # 200,000 samples
    assert len(sink.recorded_channels) == 4

    # Close and seal container
    summary: StreamingSessionSummary = sink.close()
    assert not sink.is_active
    assert summary.file_path.exists()
    assert summary.file_size_bytes > 0
    assert summary.total_samples == 200000
    assert summary.storage_format == StreamStorageFormat.MDF4
    assert summary.integrity_status == "VERIFIED"
    assert all(summary.gate_checks.values())

    # Re-read with standard asammdf reader
    reader = MDF(summary.file_path)
    try:
        assert "PC_DYNAMIC" in reader.channels_db
        assert "INJ_OX_DYN" in reader.channels_db
        assert "ACCEL_AXIAL" in reader.channels_db
        assert "ACOUSTIC_MIC" in reader.channels_db

        sig_pc = reader.get("PC_DYNAMIC")
        assert len(sig_pc.samples) == n_samples
        assert np.isclose(np.mean(sig_pc.samples), 45.0, atol=0.2)
        assert np.isclose(np.max(sig_pc.samples), 48.5, atol=0.1)
        assert np.isclose(np.min(sig_pc.samples), 41.5, atol=0.1)

        sig_accel = reader.get("ACCEL_AXIAL")
        assert len(sig_accel.samples) == n_samples
        assert sig_accel.unit == "g"
    finally:
        reader.close()


# -----------------------------------------------------------------------------
# 3. Peak-to-Peak Decimation Engine Accuracy Tests
# -----------------------------------------------------------------------------
def test_peak_to_peak_decimation_captures_transient_spike(temp_stream_dir: Path):
    """
    Verifies that real-time decimation correctly preserves transient peak spikes
    and shocks that would be missed by naive subsampling.
    """
    decimated_summaries: list[StreamDecimatedRecord] = []
    decimated_records: list[MeasurementRecord] = []

    cfg = StreamSinkConfig(
        run_id="RUN-SPIKE-TEST",
        output_directory=temp_stream_dir,
        storage_format=StreamStorageFormat.MDF4,
        decimation_method=DecimationMethod.PEAK_PEAK,
        decimation_target_rate_hz=100.0,  # 100 Hz output
    )
    sink = DirectStreamSink(
        config=cfg,
        on_decimated_record=lambda r: decimated_records.append(r),
        on_decimated_summary=lambda s: decimated_summaries.append(s),
    )

    fs = 50000.0  # Window size = 500 samples
    n_samples = 2500  # exactly 5 windows
    t_ns = np.arange(n_samples, dtype=np.int64) * int(1e9 / fs)
    vals = np.ones(n_samples) * 10.0  # steady 10 bar

    # Insert a narrow 1-sample transient shock spike of 95.0 bar at sample index 1234 (inside window 2: 1000..1500)
    vals[1234] = 95.0

    sink.append_channel_data("PC_DYNAMIC", t_ns, vals, unit="bar", sample_rate_hz=fs)
    sink.close()

    assert len(decimated_summaries) == 5
    assert len(decimated_records) == 5

    # Window index 2 (covering samples 1000..1499) must capture the 95.0 bar spike!
    spike_window = decimated_summaries[2]
    assert spike_window.max_value == 95.0
    assert spike_window.min_value == 10.0
    assert spike_window.window_samples == 500
    # Mean of window: (499*10 + 95)/500 = 5085/500 = 10.17 bar
    assert np.isclose(spike_window.mean_value, 10.17, atol=0.01)

    # For PEAK_PEAK, the supervisory record carries the max spike
    spike_rec = decimated_records[2]
    assert spike_rec.engineering_value == 95.0


def test_rms_decimation_method(temp_stream_dir: Path):
    """
    Verifies that DecimationMethod.RMS computes correct Root-Mean-Square
    for periodic AC signals (A * sin(wt) -> RMS = A / sqrt(2)).
    """
    decimated_records: list[MeasurementRecord] = []

    cfg = StreamSinkConfig(
        run_id="RUN-RMS-TEST",
        output_directory=temp_stream_dir,
        storage_format=StreamStorageFormat.MDF4,
        decimation_method=DecimationMethod.RMS,
        decimation_target_rate_hz=100.0,
    )
    sink = DirectStreamSink(
        config=cfg,
        on_decimated_record=lambda r: decimated_records.append(r),
    )

    fs = 50000.0
    amplitude = 10.0
    t_sec = np.arange(5000) / fs  # 10 windows of 500 samples
    t_ns = np.arange(5000, dtype=np.int64) * int(1e9 / fs)
    # Sine frequency = 1000 Hz (integer periods per 500 sample window: 10 cycles/window)
    vibe = amplitude * np.sin(2 * np.pi * 1000.0 * t_sec)

    sink.append_channel_data("ACCEL_Z", t_ns, vibe, unit="g", sample_rate_hz=fs)
    sink.close()

    assert len(decimated_records) == 10
    expected_rms = amplitude / np.sqrt(2.0)  # ~7.07106 g
    for r in decimated_records:
        assert np.isclose(r.engineering_value, expected_rms, rtol=0.01)


# -----------------------------------------------------------------------------
# 4. Throughput & Validity Gates Benchmark (G-STREAM-02)
# -----------------------------------------------------------------------------
def test_throughput_performance_gate_stream_02(temp_stream_dir: Path):
    """
    Evaluates G-STREAM-02: sustained write throughput >= 50,000 samples/sec/ch
    without process stall or buffer memory blowup.
    """
    cfg = StreamSinkConfig(
        run_id="RUN-BENCH-THROUGHPUT",
        output_directory=temp_stream_dir,
        storage_format=StreamStorageFormat.MDF4,
    )
    sink = DirectStreamSink(config=cfg)

    n_samples = 100000  # 100k samples per channel
    t_ns = np.arange(n_samples, dtype=np.int64) * 20000  # 50 kHz raster
    vals_1 = np.sin(t_ns * 1e-6)
    vals_2 = np.cos(t_ns * 1e-6)

    t_start = time.perf_counter()
    sink.append_channel_data("CHAN_DYNAMIC_A", t_ns, vals_1, unit="bar", sample_rate_hz=50000.0)
    sink.append_channel_data("CHAN_DYNAMIC_B", t_ns, vals_2, unit="bar", sample_rate_hz=50000.0)
    summary = sink.close()
    t_elapsed = time.perf_counter() - t_start

    assert summary.total_samples == 200000
    assert summary.gate_checks["G-STREAM-01"] is True
    assert summary.gate_checks["G-STREAM-02"] is True
    assert summary.gate_checks["G-STREAM-03"] is True
    assert summary.gate_checks["G-STREAM-04"] is True

    # 200k samples written and sealed in well under 1 second (< 500 ms)
    samples_per_sec = summary.total_samples / t_elapsed
    assert samples_per_sec >= 100000.0  # > 100k samples/sec throughput


# -----------------------------------------------------------------------------
# 5. SampleChunkContract Integration
# -----------------------------------------------------------------------------
def test_sample_chunk_contract_streaming(temp_stream_dir: Path):
    """
    Tests direct streaming via SampleChunkContract objects from SampleChunkAccumulator.
    """
    cfg = StreamSinkConfig(
        run_id="RUN-CHUNK-TEST",
        output_directory=temp_stream_dir,
        storage_format=StreamStorageFormat.MDF4,
    )
    sink = DirectStreamSink(config=cfg)

    accumulator = SampleChunkAccumulator(run_id="RUN-CHUNK-TEST", chunk_size=200)

    # Accumulate 600 samples -> 3 chunks
    for i in range(600):
        rec = make_meas("PC_STREAM", i, 30.0 + 0.1 * i, ts_ns=1_000_000_000 + i * 20000)
        chunk = accumulator.add_sample(rec)
        if chunk:
            sink.append_sample_chunk(chunk)

    assert accumulator.total_chunks_produced == 3
    assert sink.total_samples == 600

    summary = sink.close()
    assert summary.total_samples == 600
    assert summary.file_path.exists()


# -----------------------------------------------------------------------------
# 6. Alternative Formats: Parquet and Raw Binary
# -----------------------------------------------------------------------------
def test_parquet_and_raw_binary_streaming(temp_stream_dir: Path):
    """Verifies direct streaming in Parquet and Raw Binary modes."""
    # Parquet mode
    cfg_pq = StreamSinkConfig(
        run_id="RUN-PARQUET-TEST",
        output_directory=temp_stream_dir,
        storage_format=StreamStorageFormat.PARQUET,
    )
    sink_pq = DirectStreamSink(config=cfg_pq)
    t_ns = np.arange(1000, dtype=np.int64) * 20000
    sink_pq.append_channel_data("DYN_P", t_ns, np.sin(t_ns), unit="bar")
    sum_pq = sink_pq.close()
    assert sum_pq.file_path.suffix == ".parquet"
    table = pq.read_table(sum_pq.file_path)
    assert "DYN_P" in table.column_names
    assert len(table) == 1000

    # Raw Binary mode
    cfg_bin = StreamSinkConfig(
        run_id="RUN-BIN-TEST",
        output_directory=temp_stream_dir,
        storage_format=StreamStorageFormat.RAW_BINARY,
    )
    sink_bin = DirectStreamSink(config=cfg_bin)
    expected_vals = np.cos(t_ns)
    sink_bin.append_channel_data("DYN_P", t_ns, expected_vals, unit="bar")
    sum_bin = sink_bin.close()
    assert sum_bin.file_path.suffix == ".bin"
    meta_path = sum_bin.file_path.with_suffix(".meta.json")
    assert meta_path.exists()

    # Verify exact little-endian interleaved (<i8 timestamp_ns, <f8 value) byte layout
    import json
    import struct

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["format"] == "RAW_BINARY_DOUBLES_LITTLE_ENDIAN"
    ch_meta = meta["channels"]["DYN_P"]
    assert ch_meta["offset_bytes"] == 0
    assert ch_meta["sample_count"] == 1000
    assert ch_meta["length_bytes"] == 1000 * 16

    raw_bytes = sum_bin.file_path.read_bytes()
    assert len(raw_bytes) == 1000 * 16
    first_t, first_v = struct.unpack_from("<qd", raw_bytes, 0)
    last_t, last_v = struct.unpack_from("<qd", raw_bytes, 999 * 16)
    assert first_t == int(t_ns[0]) and first_v == pytest.approx(float(expected_vals[0]))
    assert last_t == int(t_ns[-1]) and last_v == pytest.approx(float(expected_vals[-1]))


# -----------------------------------------------------------------------------
# 7. IngestionPipeline Decoupling Integration
# -----------------------------------------------------------------------------
def test_ingestion_pipeline_decoupling(temp_stream_dir: Path):
    """
    Demonstrates pipeline decoupling:
    High-rate channels (> 1 kS/s) bypass the bounded queue into DirectStreamSink,
    preventing queue overflow while decimated records safely feed the supervisory queue.
    """
    sim_source = SimulatorSource(sample_rate_hz=100.0)
    pipeline = IngestionPipeline(
        source=sim_source,
        max_queue_size=50,  # small bounded queue that would easily overflow without decoupling
        overflow_policy=QueueOverflowPolicy.DROP_OLDEST,
    )

    cfg = StreamSinkConfig(
        run_id="RUN-DECOUPLING-01",
        output_directory=temp_stream_dir,
        storage_format=StreamStorageFormat.MDF4,
        high_rate_channels={"HIGH_RATE_ACOUSTIC"},
        decimation_target_rate_hz=100.0,
    )
    sink = DirectStreamSink(config=cfg)
    pipeline.set_direct_stream_sink(sink)
    assert pipeline.direct_stream_sink is sink

    # Channel configurations
    pipeline.channels["HIGH_RATE_ACOUSTIC"] = ChannelConfig(
        channel_id="HIGH_RATE_ACOUSTIC",
        sensor_id="SN-ACOUSTIC",
        label="High Rate Acoustic Waveform",
        quantity=CanonicalQuantity.PRESSURE,
        engineering_unit="bar",
        raw_unit="V",
        min_range=0.0,
        max_range=200.0,
        expected_rate_hz=50000.0,
    )
    pipeline.channels["SLOW_TEMP"] = ChannelConfig(
        channel_id="SLOW_TEMP",
        sensor_id="SN-TEMP",
        label="Cryo Tank Wall Temperature",
        quantity=CanonicalQuantity.TEMPERATURE,
        engineering_unit="K",
        raw_unit="Ohm",
        min_range=0.0,
        max_range=500.0,
        expected_rate_hz=10.0,
    )

    # Ingest 2,500 samples of HIGH_RATE_ACOUSTIC (would overflow 50-sample queue 50 times over!)
    for i in range(2500):
        rec_high = make_meas("HIGH_RATE_ACOUSTIC", i, 20.0 + 5.0 * math.sin(i * 0.1), ts_ns=1_000_000_000 + i * 20000)
        pipeline._on_raw_record_received(rec_high)

    # Also ingest 5 samples of SLOW_TEMP
    for i in range(5):
        rec_slow = make_meas("SLOW_TEMP", i, 90.5 + 0.1 * i, unit="K", ts_ns=1_000_000_000 + i * 100_000_000)
        pipeline._on_raw_record_received(rec_slow)

    # ZERO dropped samples because high rate was diverted to DirectStreamSink!
    assert pipeline.dropped_samples_count == 0

    # The queue only contains the 5 slow samples + ~5 decimated supervisory samples
    assert pipeline.queue_depth <= 20

    # Close sink
    summary = sink.close()
    assert summary.total_samples == 2500
    assert summary.channel_stats["HIGH_RATE_ACOUSTIC"].sample_count == 2500


# -----------------------------------------------------------------------------
# 8. Strict Safety Boundary Verification (REQ-SAFE-001 / REQ-SAFE-002)
# -----------------------------------------------------------------------------
def test_safety_boundary_compliance(temp_stream_dir: Path):
    """
    Verifies REQ-SAFE-001 & REQ-SAFE-002: DirectStreamSink is strictly read-only
    and contains zero commanding, actuating, or relay triggers.
    """
    cfg = StreamSinkConfig(
        run_id="SAFE-TEST-01",
        output_directory=temp_stream_dir,
    )
    sink = DirectStreamSink(config=cfg)

    prohibited_keywords = ["actuate", "command", "valve", "relay", "motor", "abort", "write_output"]
    sink_attrs = [attr.lower() for attr in dir(sink)]

    for keyword in prohibited_keywords:
        assert not any(keyword in attr for attr in sink_attrs), f"Prohibited actuation term '{keyword}' in sink!"

    sink.close()


# -----------------------------------------------------------------------------
# 9. High-Rate Capture, Non-Collapsed MDF4 & Full-Resolution Analysis (Task 1)
# -----------------------------------------------------------------------------
def test_scalar_mdf4_no_timestamp_collapse_and_load_roundtrip(temp_stream_dir: Path):
    """
    Verifies that scalar append_record() preserves 100% of samples even when host
    receive_monotonic_ns ticks are coarse, flushes short-run remainders for SQLite,
    and round-trips full-resolution waveforms across MDF4, Parquet, and Raw Binary.
    """
    from datetime import timedelta

    for fmt in (StreamStorageFormat.MDF4, StreamStorageFormat.PARQUET, StreamStorageFormat.RAW_BINARY):
        decimated: list[MeasurementRecord] = []
        cfg = StreamSinkConfig(
            run_id=f"RUN-RT-{fmt.value}",
            output_directory=temp_stream_dir,
            storage_format=fmt,
            rate_threshold_hz=1000.0,
            decimation_target_rate_hz=30.0,
        )
        sink = DirectStreamSink(config=cfg, on_decimated_record=decimated.append)

        base_src = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
        rx_now = datetime(2026, 6, 1, 12, 5, 0, tzinfo=timezone.utc)
        fs = 1000.0
        n_short = 25  # < 1000/30 = 33 samples (short 1 kHz run)

        for i in range(n_short):
            rec = MeasurementRecord(
                run_id=cfg.run_id,
                channel_id="CH-SHORT",
                sensor_id="SEN-SHORT",
                source_id="TEST",
                sequence_number=i,
                sequence_origin=SequenceOrigin.IMPORT,
                source_timestamp=base_src + timedelta(seconds=i / fs),
                receive_timestamp=rx_now,
                receive_monotonic_ns=123456789,  # Deliberately coarse/frozen OS tick
                raw_value=10.0 + 0.5 * i,
                raw_unit="bar",
                engineering_value=10.0 + 0.5 * i,
                engineering_unit="bar",
                canonical_value=10.0 + 0.5 * i,
                canonical_unit="bar",
                quality_status=QualityStatus.GOOD,
                acquisition_source="TEST",
            )
            sink.append_record(rec, sample_rate_hz=fs)

        summary = sink.close()
        assert summary.total_samples == n_short
        assert summary.gate_checks["G-STREAM-01"] is True
        assert len(decimated) == 1  # Remainder flushed cleanly on close()

        loaded = DirectStreamSink.load_channel_records(summary.file_path, cfg.run_id, "CH-SHORT")
        assert len(loaded) == n_short
        assert loaded[0].engineering_value == pytest.approx(10.0)
        assert loaded[-1].engineering_value == pytest.approx(10.0 + 0.5 * (n_short - 1))


def test_nidaqmx_1khz_coordinator_capture_and_analysis(temp_stream_dir: Path, qapp):
    """
    Verifies 1 kHz NIDaqmxSource records 100% of samples to the direct stream file,
    persists >0 supervisory decimated records to SQLite, and loads full samples for analysis.
    """
    import json
    from astro_test.acquisition.adapters.nidaqmx_source import NIDaqmxSource
    from astro_test.analytics.signal_analyzer import SignalAnalyzer
    from astro_test.ui.telemetry_coordinator import TelemetryCoordinator
    from astro_test.ui.views.analysis_worker import load_run_records_by_channel

    coord = TelemetryCoordinator(db_path=temp_stream_dir / "nidaq_1k.db")
    coord.stream_output_dir = temp_stream_dir / "streams"
    try:
        daq_src = NIDaqmxSource(sample_rate_hz=1000.0, samples_per_chunk=50)
        coord.set_acquisition_source(daq_src)
        run_id = coord.start_new_run("Test 1kHz NIDaqmx", is_synthetic=False)
        time.sleep(0.25)
        assert coord.stop_run() is True
        assert coord.pipeline.dropped_samples_count == 0

        snap = json.loads(coord.repository.get_run(run_id).config_snapshot_json)
        emitted = daq_src.samples_emitted
        assert emitted > 0
        assert snap["stream_total_samples"] == emitted

        db_rows = sum(len(coord.repository.get_raw_measurements(run_id, cid)) for cid in coord.channels)
        assert db_rows > 0

        recs_by_ch, is_truncated = load_run_records_by_channel(coord.repository, run_id)
        assert not is_truncated
        assert sum(len(v) for v in recs_by_ch.values()) == emitted

        summary = SignalAnalyzer.analyze_run(recs_by_ch, run_id)
        for ch_stats in summary.channel_stats.values():
            assert ch_stats.sample_count >= 50
            assert ch_stats.sampling_rate_hz == pytest.approx(1000.0, rel=0.05)
    finally:
        coord.close()


def test_screech_5khz_csv_full_capture_and_analysis(temp_stream_dir: Path, qapp):
    """
    Verifies the 5 kHz 5-channel screech CSV (25,000 rows x 5 = 125,000 samples)
    captures all 125,000 samples losslessly without MDF4 timestamp collapse and
    exposes all 25,000 valid samples per channel to SignalAnalyzer.
    """
    screech_csv = Path("sample_data/external/high_frequency_acoustic_screech_teststand.csv")
    if not screech_csv.exists():
        pytest.skip("5 kHz acoustic screech dataset not present.")

    import json
    from astro_test.acquisition.base_source import SourceStatus
    from astro_test.acquisition.csv_replay_source import CsvReplaySource
    from astro_test.analytics.signal_analyzer import SignalAnalyzer
    from astro_test.ui.telemetry_coordinator import TelemetryCoordinator
    from astro_test.ui.views.analysis_worker import load_run_records_by_channel

    coord = TelemetryCoordinator(db_path=temp_stream_dir / "screech_5k.db")
    coord.stream_output_dir = temp_stream_dir / "streams"
    try:
        csv_src = CsvReplaySource(screech_csv, playback_speed=0.0)
        coord.set_acquisition_source(csv_src)  # Deliberately before connect()
        run_id = coord.start_new_run("Test 5kHz Screech", is_synthetic=False)

        deadline = time.perf_counter() + 30.0
        while csv_src.status != SourceStatus.COMPLETED and time.perf_counter() < deadline:
            time.sleep(0.01)

        assert csv_src.status == SourceStatus.COMPLETED
        assert coord.stop_run() is True
        assert coord.pipeline.dropped_samples_count == 0
        assert csv_src.samples_emitted == 125000

        snap = json.loads(coord.repository.get_run(run_id).config_snapshot_json)
        assert snap["stream_total_samples"] == 125000

        reader = MDF(snap["stream_file_path"])
        try:
            for ch in snap["stream_channels"]:
                assert len(reader.get(ch).samples) == 25000
        finally:
            reader.close()

        recs_by_ch, is_truncated = load_run_records_by_channel(coord.repository, run_id)
        assert not is_truncated
        assert len(recs_by_ch) == 5
        for ch_recs in recs_by_ch.values():
            assert len(ch_recs) == 25000

        summary = SignalAnalyzer.analyze_run(recs_by_ch, run_id)
        for ch_stats in summary.channel_stats.values():
            assert ch_stats.sample_count == 25000
            assert ch_stats.sampling_rate_hz == pytest.approx(5000.0, rel=0.02)
    finally:
        coord.close()
