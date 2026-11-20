"""Unit tests for Stage 7 Signal Analysis, Statistics, and Welch Spectral Estimation."""

import math
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
import numpy as np

from astra_test.analytics.signal_analyzer import SignalAnalyzer
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.quality_status import QualityStatus
from astra_test.ui.telemetry_coordinator import TelemetryCoordinator
from astra_test.ui.views.run_analysis_view import RunAnalysisView
from PySide6.QtWidgets import QApplication


def _create_synthetic_record(
    val: float,
    seq: int,
    ts: datetime,
    channel_id: str = "CH-001",
    sensor_id: str = "PT-101",
    unit: str = "kPa",
    run_id: str = "RUN-ANALYSIS-01",
) -> MeasurementRecord:
    return MeasurementRecord(
        run_id=run_id,
        channel_id=channel_id,
        sensor_id=sensor_id,
        sequence_number=seq,
        source_timestamp=ts,
        receive_timestamp=ts,
        raw_value=val / 1000.0,
        raw_unit="V",
        engineering_value=val,
        engineering_unit=unit,
        quality_status=QualityStatus.GOOD,
        calibration_version="1.0.0",
        acquisition_source="SYNTHETIC",
        schema_version="1.0.0",
    )


def test_signal_statistics_against_reference_values():
    """
    CRITICAL ACCEPTANCE TEST (REQ-009):
    Verify that summary statistics match independent reference values:
    Mean, Variance, Std Dev, RMS, Peak-to-Peak, Slope, Median, MAD.
    """
    # Sample vector: [10, 20, 30, 40, 50] uniformly spaced by 0.1s
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    records = [
        _create_synthetic_record(val, i + 1, t0 + timedelta(seconds=i * 0.1))
        for i, val in enumerate(values)
    ]

    stats = SignalAnalyzer.compute_channel_statistics(records)

    assert stats.sample_count == 5
    # fs = (5 - 1) / 0.4s = 10.0 Hz
    assert pytest.approx(stats.sampling_rate_hz, rel=1e-4) == 10.0

    # Mean: (10 + 20 + 30 + 40 + 50)/5 = 30.0
    assert pytest.approx(stats.mean, rel=1e-5) == 30.0

    # Sample variance: sum((x - 30)^2)/4 = (400 + 100 + 0 + 100 + 400)/4 = 250.0
    assert pytest.approx(stats.variance, rel=1e-5) == 250.0

    # Std Dev: sqrt(250) = 15.8113883
    assert pytest.approx(stats.std_dev, rel=1e-5) == math.sqrt(250.0)

    # RMS: sqrt(sum(x^2)/5) = sqrt((100 + 400 + 900 + 1600 + 2500)/5) = sqrt(1100) = 33.1662479
    assert pytest.approx(stats.rms, rel=1e-5) == math.sqrt(1100.0)

    # Min, Max, Peak-to-Peak
    assert stats.min_value == 10.0
    assert stats.max_value == 50.0
    assert stats.peak_to_peak == 40.0

    # Slope: delta_x / delta_t = (50 - 10) / (0.4 - 0.0) = 100.0 kPa/sec
    assert pytest.approx(stats.slope, rel=1e-4) == 100.0

    # Median: 30.0, MAD: median(|x - 30|) = median([20, 10, 0, 10, 20]) = 10.0
    assert stats.median == 30.0
    assert stats.mad == 10.0
    assert stats.engineering_unit == "kPa"
    assert stats.duration_seconds == 0.4


def test_linear_regression_slope_on_known_ramp():
    """Verify linear slope calculation matches exact gradient."""
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    # y = -4.5 * t + 500.0
    records = [
        _create_synthetic_record(500.0 - 4.5 * (i * 0.05), i + 1, t0 + timedelta(seconds=i * 0.05))
        for i in range(100)
    ]
    stats = SignalAnalyzer.compute_channel_statistics(records)
    assert pytest.approx(stats.slope, rel=1e-4) == -4.5


def test_welch_psd_on_pure_sine_wave():
    """
    CRITICAL ACCEPTANCE TEST:
    Verify Welch Power Spectral Density estimates the dominant peak frequency
    accurately on a synthesized sinusoidal signal.
    """
    # 10 Hz sine wave sampled at 100 Hz for 5 seconds (500 samples)
    fs = 100.0
    f0 = 10.0
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    records = []
    for i in range(500):
        t_sec = i / fs
        val = 5000.0 + 200.0 * math.sin(2.0 * math.pi * f0 * t_sec)
        records.append(_create_synthetic_record(val, i + 1, t0 + timedelta(seconds=t_sec)))

    psd_res = SignalAnalyzer.compute_welch_psd(records, nperseg=128)

    assert psd_res.channel_id == "CH-001"
    assert pytest.approx(psd_res.sampling_rate_hz, rel=1e-2) == 100.0
    assert len(psd_res.frequencies) > 0
    assert len(psd_res.psd) == len(psd_res.frequencies)

    # Dominant peak frequency must be within frequency resolution of 10 Hz
    # Delta f = 100 / 128 = 0.78125 Hz
    assert abs(psd_res.peak_frequency_hz - 10.0) <= psd_res.frequency_resolution_hz
    assert psd_res.peak_power > 0.0


def test_cross_channel_correlation():
    """
    CRITICAL ACCEPTANCE TEST:
    Verify Pearson cross-channel correlation coefficient:
    - Identical signals: rho = 1.0
    - Inverted signals: rho = -1.0
    - Orthogonal signals (sine & cosine): rho approx 0.0
    """
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    n = 200
    fs = 50.0

    records_a = []
    records_b_identical = []
    records_c_inverted = []
    records_d_orthogonal = []

    for i in range(n):
        t_sec = i / fs
        ts = t0 + timedelta(seconds=t_sec)
        val_a = math.sin(2.0 * math.pi * 2.0 * t_sec)
        val_d = math.cos(2.0 * math.pi * 2.0 * t_sec)

        records_a.append(_create_synthetic_record(val_a, i + 1, ts, channel_id="CH-001"))
        records_b_identical.append(_create_synthetic_record(val_a * 2.5 + 10.0, i + 1, ts, channel_id="CH-002"))
        records_c_inverted.append(_create_synthetic_record(-val_a * 3.0 + 5.0, i + 1, ts, channel_id="CH-003"))
        records_d_orthogonal.append(_create_synthetic_record(val_d, i + 1, ts, channel_id="CH-004"))

    # 1. Identical signals (linear scaling) -> rho = +1.0
    corr_ab = SignalAnalyzer.compute_cross_correlation(records_a, records_b_identical)
    assert pytest.approx(corr_ab.correlation_coefficient, abs=1e-4) == 1.0
    assert corr_ab.sample_count == n

    # 2. Inverted signals -> rho = -1.0
    corr_ac = SignalAnalyzer.compute_cross_correlation(records_a, records_c_inverted)
    assert pytest.approx(corr_ac.correlation_coefficient, abs=1e-4) == -1.0

    # 3. Orthogonal sine vs cosine -> rho ≈ 0.0
    corr_ad = SignalAnalyzer.compute_cross_correlation(records_a, records_d_orthogonal)
    assert abs(corr_ad.correlation_coefficient) < 0.05


def test_analyze_run_and_exports(tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST:
    Verify full run analysis summary calculation and CSV / JSON exports.
    """
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    ch1 = [_create_synthetic_record(5000.0 + i * 2.0, i + 1, t0 + timedelta(seconds=i * 0.02), "CH-001") for i in range(100)]
    ch2 = [_create_synthetic_record(300.0 + i * 0.5, i + 1, t0 + timedelta(seconds=i * 0.02), "CH-002") for i in range(100)]

    run_records = {"CH-001": ch1, "CH-002": ch2}
    run_id = "RUN-TEST-EXPORT-01"

    summary = SignalAnalyzer.analyze_run(run_records, run_id=run_id)

    assert summary.run_id == run_id
    assert "CH-001" in summary.channel_stats
    assert "CH-002" in summary.channel_stats
    assert "CH-001" in summary.spectral_results
    assert len(summary.correlations) == 1

    # 1. Export CSV
    csv_file = tmp_path / "analysis_summary.csv"
    rows = SignalAnalyzer.export_analysis_to_csv(summary, csv_file)
    assert rows > 0
    assert csv_file.exists()
    content = csv_file.read_text(encoding="utf-8")
    assert "CH-001" in content
    assert "CH-002" in content
    assert "CHANNEL SUMMARY STATISTICS" in content

    # 2. Export JSON
    json_file = tmp_path / "analysis_summary.json"
    SignalAnalyzer.export_analysis_to_json(summary, json_file)
    assert json_file.exists()
    json_content = json_file.read_text(encoding="utf-8")
    assert run_id in json_content
    assert "peak_frequency_hz" in json_content


def test_edge_cases_single_sample_and_flatline():
    """Verify edge cases: single sample, zero variance flatline, and empty input handling."""
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)

    # Empty raises ValueError
    with pytest.raises(ValueError, match="empty measurement records"):
        SignalAnalyzer.compute_channel_statistics([])

    # Single sample
    rec1 = [_create_synthetic_record(5000.0, 1, t0)]
    stats1 = SignalAnalyzer.compute_channel_statistics(rec1)
    assert stats1.sample_count == 1
    assert stats1.mean == 5000.0
    assert stats1.variance == 0.0
    assert stats1.std_dev == 0.0
    assert stats1.rms == 5000.0
    assert stats1.peak_to_peak == 0.0
    assert stats1.slope == 0.0

    # Flatline with 10 identical values
    rec_flat = [_create_synthetic_record(5000.0, i + 1, t0 + timedelta(seconds=i * 0.1)) for i in range(10)]
    stats_flat = SignalAnalyzer.compute_channel_statistics(rec_flat)
    assert stats_flat.variance == 0.0
    assert stats_flat.std_dev == 0.0
    assert stats_flat.peak_to_peak == 0.0
    assert stats_flat.slope == 0.0

    # PSD with fewer than 4 samples raises ValueError
    with pytest.raises(ValueError, match="At least 4 samples required"):
        SignalAnalyzer.compute_welch_psd(rec1)


def test_run_analysis_view_initial_state(qapp: QApplication):
    """Verify RunAnalysisView builds with empty/dash placeholders."""
    view = RunAnalysisView()
    assert view.card_mean.lbl_val.text() == "—"
    assert view.card_std.lbl_val.text() == "—"
    assert view.card_rms.lbl_val.text() == "—"
    assert view.card_pk_to_pk.lbl_val.text() == "—"
    assert view.card_slope.lbl_val.text() == "—"
    assert view.card_rate.lbl_val.text() == "—"
    assert view.table_stats.rowCount() == 0
    assert view.table_corr.rowCount() == 0
    view.close()


def test_run_analysis_view_end_to_end_computation_and_plots(qapp: QApplication, tmp_path: Path):
    """
    CRITICAL ACCEPTANCE TEST (REQ-009):
    Verify that RunAnalysisView:
    1. Loads test runs from SQLite repository.
    2. Computes summary statistics, Welch PSD, and cross-channel correlation.
    3. Populates cards and detailed tables.
    4. Renders time-series waveform curve and spectral PSD curve with peak frequency marker.
    5. Updates display upon switching channels.
    6. Successfully exports CSV and JSON summaries.
    """
    db_file = tmp_path / "ui_analysis_test.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    run_id = coordinator.start_new_run("Test Analysis Hotfire", "Operator Pratik")

    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    fs = 50.0
    n = 200

    # Insert 200 samples for CH-001 (5000 kPa baseline + 10 Hz sine oscillation)
    # Insert 200 samples for CH-002 (300 °C baseline + 5 Hz oscillation)
    records_ch1 = []
    records_ch2 = []
    for i in range(n):
        t_sec = i / fs
        ts = t0 + timedelta(seconds=t_sec)
        val_ch1 = 5000.0 + 150.0 * math.sin(2.0 * math.pi * 10.0 * t_sec)
        val_ch2 = 300.0 + 20.0 * math.sin(2.0 * math.pi * 5.0 * t_sec)
        records_ch1.append(_create_synthetic_record(val_ch1, i + 1, ts, channel_id="CH-001", sensor_id="PT-101", unit="kPa", run_id=run_id))
        records_ch2.append(_create_synthetic_record(val_ch2, i + 1, ts, channel_id="CH-002", sensor_id="TC-101", unit="deg C", run_id=run_id))

    coordinator.repository.insert_raw_measurements_batch(records_ch1)
    coordinator.repository.insert_raw_measurements_batch(records_ch2)

    view = RunAnalysisView()
    view.set_coordinator(coordinator)

    # 1. Verify run selector populated
    assert view.cb_run.count() >= 1
    view.select_run(run_id)

    # 2. Execute analysis (sync mode for deterministic test)
    summary = view.run_analysis(sync=True)
    assert summary is not None
    assert summary.run_id == run_id
    assert "CH-001" in summary.channel_stats
    assert "CH-002" in summary.channel_stats

    # 3. Verify metric cards updated for default CH-001
    assert "5000" in view.card_mean.lbl_val.text()
    assert "kPa" in view.card_mean.lbl_val.text()
    assert "50.0 Hz" in view.card_rate.lbl_val.text()

    # 4. Verify detailed stats table populated
    assert view.table_stats.rowCount() >= 13
    assert "Valid Sample Count" in view.table_stats.item(0, 0).text()
    assert view.table_stats.item(0, 1).text() == "200"

    # 5. Verify plots have rendered curves
    x_ts, y_ts = view.curve_ts.getData()
    assert len(x_ts) == 200
    assert len(y_ts) == 200

    freqs_psd, pwr_psd = view.curve_psd.getData()
    assert len(freqs_psd) > 0
    assert len(pwr_psd) == len(freqs_psd)
    assert "Peak:" in view.lbl_psd_dominant.text()

    # 6. Verify cross-channel correlation table has pair CH-001 <-> CH-002
    assert view.table_corr.rowCount() >= 1
    assert view.table_corr.item(0, 0).text() == "CH-001"
    assert view.table_corr.item(0, 1).text() == "CH-002"

    # 7. Switch channel to CH-002
    view.select_channel("CH-002")
    assert "300" in view.card_mean.lbl_val.text()
    assert "deg C" in view.card_mean.lbl_val.text()

    # 8. Export CSV and JSON
    csv_out = tmp_path / "ui_export.csv"
    json_out = tmp_path / "ui_export.json"
    rows = view.export_csv(csv_out)
    assert rows > 0
    assert csv_out.exists()

    view.export_json(json_out)
    assert json_out.exists()

    # 9. Verify analysis summary was persisted to SQLite analysis_results table
    persisted_summary = coordinator.repository.get_analysis_summary(run_id)
    assert persisted_summary is not None
    assert persisted_summary.run_id == run_id
    assert "CH-001" in persisted_summary.channel_stats
    assert "CH-002" in persisted_summary.channel_stats

    coordinator.stop_run()
    coordinator.close()
    view.close()


def test_fft_amplitude_spectrum_on_known_sine():
    """
    CRITICAL ACCEPTANCE TEST (Gap 1):
    Verify FFT Amplitude Spectrum detects known sinusoidal frequency and amplitude:
    y(t) = A * sin(2*pi*f0*t) + DC
    A = 120.0, f0 = 15.0 Hz, fs = 100.0 Hz, N = 500 samples.
    """
    fs = 100.0
    f0 = 15.0
    a_amp = 120.0
    dc = 400.0
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    records = []
    for i in range(500):
        t_sec = i / fs
        val = dc + a_amp * math.sin(2.0 * math.pi * f0 * t_sec)
        records.append(_create_synthetic_record(val, i + 1, t0 + timedelta(seconds=t_sec)))

    fft_res = SignalAnalyzer.compute_fft_amplitude_spectrum(records, window="boxcar")

    assert fft_res.channel_id == "CH-001"
    assert pytest.approx(fft_res.sampling_rate_hz, rel=1e-2) == 100.0
    # Frequency resolution Delta f = fs / N = 100 / 500 = 0.2 Hz
    assert pytest.approx(fft_res.frequency_resolution_hz, rel=1e-4) == 0.2
    # Dominant peak frequency must match 15.0 Hz within Delta f
    assert abs(fft_res.peak_frequency_hz - f0) <= fft_res.frequency_resolution_hz
    # Peak amplitude must match 120.0 within 2.0%
    assert pytest.approx(fft_res.peak_amplitude, rel=0.02) == a_amp


def test_welch_psd_configurable_parameters():
    """
    CRITICAL ACCEPTANCE TEST (Gap 1):
    Verify Welch PSD accepts configurable window, segment length (nperseg),
    and overlap ratio, correctly updating result metadata.
    """
    fs = 100.0
    f0 = 12.0
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    records = [
        _create_synthetic_record(500.0 + 50.0 * math.sin(2.0 * math.pi * f0 * (i / fs)), i + 1, t0 + timedelta(seconds=i / fs))
        for i in range(400)
    ]

    # 1. Hamming window, nperseg=128, overlap=75%
    psd_1 = SignalAnalyzer.compute_welch_psd(records, nperseg=128, window="hamming", overlap_ratio=0.75)
    assert psd_1.window == "hamming"
    assert psd_1.nperseg == 128
    assert psd_1.noverlap == int(128 * 0.75)
    assert pytest.approx(psd_1.overlap_ratio, rel=1e-4) == 0.75
    assert abs(psd_1.peak_frequency_hz - f0) <= psd_1.frequency_resolution_hz

    # 2. Blackman window, nperseg=64, overlap=25%
    psd_2 = SignalAnalyzer.compute_welch_psd(records, nperseg=64, window="blackman", overlap_ratio=0.25)
    assert psd_2.window == "blackman"
    assert psd_2.nperseg == 64
    assert psd_2.noverlap == int(64 * 0.25)
    assert pytest.approx(psd_2.overlap_ratio, rel=1e-4) == 0.25
    assert abs(psd_2.peak_frequency_hz - f0) <= psd_2.frequency_resolution_hz


def test_timestamp_aligned_cross_correlation_different_sample_rates():
    """
    CRITICAL ACCEPTANCE TEST (Gap 2):
    Verify cross-channel correlation aligns by timestamp using a common regular grid
    when channels have different sampling rates (e.g. 100 Hz vs 50 Hz).
    """
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    duration = 4.0

    # Channel A: 100 Hz (400 samples)
    fs_a = 100.0
    n_a = int(duration * fs_a)
    recs_a = []
    for i in range(n_a):
        t_sec = i / fs_a
        val = math.sin(2.0 * math.pi * 2.0 * t_sec)
        recs_a.append(_create_synthetic_record(val, i + 1, t0 + timedelta(seconds=t_sec), channel_id="CH-001"))

    # Channel B: 50 Hz (200 samples) - synchronized signal with positive linear scaling
    fs_b = 50.0
    n_b = int(duration * fs_b)
    recs_b = []
    for i in range(n_b):
        t_sec = i / fs_b
        val = 2.5 * math.sin(2.0 * math.pi * 2.0 * t_sec) + 15.0
        recs_b.append(_create_synthetic_record(val, i + 1, t0 + timedelta(seconds=t_sec), channel_id="CH-002"))

    # Channel C: 40 Hz (160 samples) - inverted signal
    fs_c = 40.0
    n_c = int(duration * fs_c)
    recs_c = []
    for i in range(n_c):
        t_sec = i / fs_c
        val = -4.0 * math.sin(2.0 * math.pi * 2.0 * t_sec)
        recs_c.append(_create_synthetic_record(val, i + 1, t0 + timedelta(seconds=t_sec), channel_id="CH-003"))

    # Cross-correlation between 100 Hz and 50 Hz channels
    corr_ab = SignalAnalyzer.compute_cross_correlation(recs_a, recs_b)
    assert corr_ab.channel_a == "CH-001"
    assert corr_ab.channel_b == "CH-002"
    assert pytest.approx(corr_ab.correlation_coefficient, abs=0.01) == 1.0

    # Cross-correlation between 100 Hz and 40 Hz inverted channels
    corr_ac = SignalAnalyzer.compute_cross_correlation(recs_a, recs_c)
    assert pytest.approx(corr_ac.correlation_coefficient, abs=0.01) == -1.0


def test_timestamp_cross_correlation_no_overlap_raises():
    """Verify compute_cross_correlation raises ValueError when channels do not overlap in time."""
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    # Channel A: [0.0, 0.9]s
    recs_a = [_create_synthetic_record(10.0, i + 1, t0 + timedelta(seconds=i * 0.1), channel_id="CH-001") for i in range(10)]
    # Channel B: [10.0, 10.9]s (completely disjoint)
    recs_b = [_create_synthetic_record(10.0, i + 1, t0 + timedelta(seconds=10.0 + i * 0.1), channel_id="CH-002") for i in range(10)]

    with pytest.raises(ValueError, match="No temporal overlap"):
        SignalAnalyzer.compute_cross_correlation(recs_a, recs_b)


def test_quality_filtering_excludes_defective_samples():
    """
    CRITICAL ACCEPTANCE TEST (Gap 3):
    Verify that quality-flagged samples (spikes, out-of-range) are excluded from statistics,
    and accounting of total vs valid vs invalid samples is recorded.
    """
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    records = []
    # 80 nominal samples around 100.0
    for i in range(80):
        ts = t0 + timedelta(seconds=i * 0.1)
        records.append(_create_synthetic_record(100.0, i + 1, ts))

    # 10 spike defective samples with value 99999.0
    for i in range(10):
        ts = t0 + timedelta(seconds=(80 + i) * 0.1)
        rec = MeasurementRecord(
            run_id="RUN-QUAL-01",
            channel_id="CH-001",
            sensor_id="PT-101",
            sequence_number=81 + i,
            source_timestamp=ts,
            receive_timestamp=ts,
            raw_value=99.9,
            raw_unit="V",
            engineering_value=99999.0,
            engineering_unit="kPa",
            quality_status=QualityStatus.SPIKE_DETECTED,
            calibration_version="1.0.0",
            acquisition_source="SYNTHETIC",
            schema_version="1.0.0",
        )
        records.append(rec)

    # 10 out-of-range defective samples with value -50000.0
    for i in range(10):
        ts = t0 + timedelta(seconds=(90 + i) * 0.1)
        rec = MeasurementRecord(
            run_id="RUN-QUAL-01",
            channel_id="CH-001",
            sensor_id="PT-101",
            sequence_number=91 + i,
            source_timestamp=ts,
            receive_timestamp=ts,
            raw_value=-50.0,
            raw_unit="V",
            engineering_value=-50000.0,
            engineering_unit="kPa",
            quality_status=QualityStatus.OUT_OF_RANGE,
            calibration_version="1.0.0",
            acquisition_source="SYNTHETIC",
            schema_version="1.0.0",
        )
        records.append(rec)

    # With filter_invalid=True (default)
    stats_filtered = SignalAnalyzer.compute_channel_statistics(records, filter_invalid=True)
    assert stats_filtered.total_records == 100
    assert stats_filtered.sample_count == 80
    assert stats_filtered.invalid_sample_count == 20
    assert stats_filtered.is_truncated is False
    assert pytest.approx(stats_filtered.mean, rel=1e-5) == 100.0
    assert stats_filtered.max_value == 100.0
    assert stats_filtered.min_value == 100.0

    # With filter_invalid=False
    stats_unfiltered = SignalAnalyzer.compute_channel_statistics(records, filter_invalid=False)
    assert stats_unfiltered.total_records == 100
    assert stats_unfiltered.sample_count == 100
    assert stats_unfiltered.invalid_sample_count == 0
    assert stats_unfiltered.mean > 1000.0


def test_fft_and_welch_preserves_frequency_under_dropout_gap():
    """
    CRITICAL ACCEPTANCE TEST (Review Gap 1):
    Verify that when quality filtering removes samples (e.g. a 1.0s dropout gap),
    the uniform grid resampling prevents frequency shifting.
    A 10.0 Hz signal must peak at 10.0 Hz, not shifted to ~7.5 Hz.
    """
    fs = 100.0
    f0 = 10.0
    duration = 4.0
    n_total = int(fs * duration)
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)

    records = []
    for i in range(n_total):
        t_sec = i / fs
        ts = t0 + timedelta(seconds=t_sec)
        val = 500.0 + 80.0 * math.sin(2.0 * math.pi * f0 * t_sec)

        # Flag samples between 1.0s and 2.0s as dropouts (100 samples)
        if 1.0 <= t_sec <= 2.0:
            rec = MeasurementRecord(
                run_id="RUN-GAP-TEST",
                channel_id="CH-001",
                sensor_id="PT-101",
                sequence_number=i + 1,
                source_timestamp=ts,
                receive_timestamp=ts,
                raw_value=val / 100.0,
                raw_unit="V",
                engineering_value=val,
                engineering_unit="kPa",
                quality_status=QualityStatus.STALE_DROPOUT,
                calibration_version="1.0.0",
                acquisition_source="SYNTHETIC",
                schema_version="1.0.0",
            )
        else:
            rec = _create_synthetic_record(val, i + 1, ts)
        records.append(rec)

    # 1. FFT Amplitude Spectrum
    fft_res = SignalAnalyzer.compute_fft_amplitude_spectrum(records, filter_invalid=True)
    # Peak must be strictly within frequency resolution of 10.0 Hz
    assert abs(fft_res.peak_frequency_hz - f0) <= fft_res.frequency_resolution_hz
    # Sampling rate must reflect the true ~100 Hz physical rate, not ~75 Hz
    assert pytest.approx(fft_res.sampling_rate_hz, rel=0.05) == 100.0

    # 2. Welch PSD
    psd_res = SignalAnalyzer.compute_welch_psd(records, nperseg=128, filter_invalid=True)
    assert abs(psd_res.peak_frequency_hz - f0) <= psd_res.frequency_resolution_hz
    assert pytest.approx(psd_res.sampling_rate_hz, rel=0.05) == 100.0


def test_correlation_skips_when_filtering_leaves_insufficient_samples():
    """
    CRITICAL ACCEPTANCE TEST (Review Gap 2):
    Verify that compute_cross_correlation returns None when quality filtering
    leaves fewer than two valid samples, and analyze_run safely skips the pair
    without appending None to the correlations list.
    """
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    # Channel A: 50 nominal valid samples
    recs_a = [_create_synthetic_record(10.0 + i, i + 1, t0 + timedelta(seconds=i * 0.1), channel_id="CH-001") for i in range(50)]

    # Channel B: 50 samples ALL flagged as OUT_OF_RANGE (0 valid samples remain)
    recs_b_all_invalid = [
        MeasurementRecord(
            run_id="RUN-INSUFFICIENT-01",
            channel_id="CH-002",
            sensor_id="PT-102",
            sequence_number=i + 1,
            source_timestamp=t0 + timedelta(seconds=i * 0.1),
            receive_timestamp=t0 + timedelta(seconds=i * 0.1),
            raw_value=-999.0,
            raw_unit="V",
            engineering_value=-999.0,
            engineering_unit="kPa",
            quality_status=QualityStatus.OUT_OF_RANGE,
            calibration_version="1.0.0",
            acquisition_source="SYNTHETIC",
            schema_version="1.0.0",
        )
        for i in range(50)
    ]

    # Direct compute_cross_correlation returns None safely
    corr = SignalAnalyzer.compute_cross_correlation(recs_a, recs_b_all_invalid, filter_invalid=True)
    assert corr is None

    # analyze_run safely skips the pair without crashing or inserting None
    summary = SignalAnalyzer.analyze_run(
        {"CH-001": recs_a, "CH-002": recs_b_all_invalid},
        run_id="RUN-INSUFFICIENT-01",
        filter_invalid=True,
    )
    assert summary is not None
    assert len(summary.correlations) == 0
    assert None not in summary.correlations
    assert "CH-001" in summary.channel_stats

