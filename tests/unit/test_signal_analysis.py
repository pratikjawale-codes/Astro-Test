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
    Verify full run analysis dossier calculation and CSV / JSON exports.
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
    6. Successfully exports CSV and JSON dossiers.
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

    # 2. Execute analysis
    summary = view.run_analysis()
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
    assert view.table_stats.item(0, 0).text() == "Sample Count (N)"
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

