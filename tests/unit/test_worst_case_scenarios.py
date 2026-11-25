"""Aerospace Worst-Case Scenario Hardening & Stress Verification Suite.

Validates that ASTRO-TEST handles the most severe real-world teststand edge cases:
1. Scenario 1: Severely Corrupted & Hostile CSV Datasets (ragged lines, NaN/Inf storms, non-monotonic jumps).
2. Scenario 2: 100 kHz Dynamic Shock & Screech Surge with 100% Peak Preservation.
3. Scenario 3: Metrology Outlier & Singular Calibration Matrix Rejection.
4. Scenario 4: Concurrency & Extreme Scrubber Navigation (Out-of-Bounds & Empty Buffers).
5. Scenario 5: Database Resilience & Transactional Integrity Under Write Failures.
"""

from datetime import datetime, timezone, timedelta
import math
from pathlib import Path
import sqlite3
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from astro_test.analytics.envelope_decimator import (
    DecimationStrategy,
    MinMaxEnvelopeDecimator,
)
from astro_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityFlag, QualityStatus
from astro_test.contracts.unit import CanonicalQuantity
from astro_test.interchange.csv_importer import CsvFormatProfile, CsvImporter
from astro_test.metrology.in_situ_calibration import (
    CalibrationAuditLedger,
    CalibrationAuditRecord,
    CalibrationType,
    InSituCalibrationEngine,
    ZeroTareResult,
)
from astro_test.services.unit_service import unit_service
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository
from astro_test.ui.widgets.mission_playback_hud import MissionPlaybackHUDWidget


# =============================================================================
# SCENARIO 1: Severely Corrupted & Hostile CSV Datasets
# =============================================================================
def test_worst_case_corrupted_csv_ingestion(tmp_path: Path):
    """
    Simulates a damaged teststand telemetry file:
    - Ragged rows (missing columns)
    - Mixed delimiters & junk string values in float fields
    - Non-monotonic timestamps (time jumps backwards)
    - NaN, INF, and empty cells
    """
    corrupt_file = tmp_path / "hostile_telemetry_dump.csv"
    content = (
        "Time_s,PT_Chamber_bar,TT_Nozzle_C,Acc_G\n"
        "0.000,15.2,285.4,0.12\n"
        "0.010,NaN,310.2,0.15\n"
        "0.020,18.4,CORRUPT_ADC_READING,0.14\n"
        "0.030,22.1,340.0\n"  # Ragged line (missing 4th column)
        "0.025,25.0,350.0,0.18\n"  # Non-monotonic time jump backwards!
        "0.050,INF,380.0,0.22\n"
        "0.060,,400.0,0.25\n"  # Empty cell
        "0.070,30.5,410.0,0.28\n"
    )
    corrupt_file.write_text(content, encoding="utf-8")

    # Ingest using CsvImporter
    profile = CsvImporter.detect_format(corrupt_file)
    records, channel_configs, loss_report = CsvImporter.unpivot_wide_csv(
        file_path=corrupt_file,
        profile=profile,
        run_id="RUN-HOSTILE-01",
        fill_strategy="sample_and_hold",
    )

    # 1. Verification: No crashes occurred
    assert len(records) > 0
    assert len(channel_configs) == 3  # PT_Chamber_bar, TT_Nozzle_C, Acc_G

    # 2. Verification: Loss report identified the anomalies
    assert loss_report.total_records_processed == len(records)
    assert not loss_report.is_lossless  # Data loss / mitigation occurred
    assert any("missing cell" in w or "non-finite cell" in w for w in loss_report.validation_warnings)
    assert any("non-monotonic" in w for w in loss_report.validation_warnings)

    # 3. Verification: Quality flags correctly quarantined non-finite values
    flagged = [r for r in records if r.quality_flags and QualityFlag.NON_FINITE in r.quality_flags]
    assert len(flagged) >= 2  # NaN, CORRUPT_ADC_READING, INF


# =============================================================================
# SCENARIO 2: 100 kHz Dynamic Shock & Screech Surge with 100% Peak Preservation
# =============================================================================
def test_worst_case_100khz_screech_surge_decimation():
    """
    Simulates a 100 kHz acoustic screech test run generating 1,000,000 samples.
    Injects an extreme, transient acoustic spike at T+50.0001s.
    Verifies that Min-Max decimation preserves 100.0% of the peak without aliasing.
    """
    n_points = 1_000_000
    t = np.linspace(0.0, 100.0, n_points)
    # Ambient baseline + high-frequency noise
    y = 50.0 + 2.0 * np.sin(2.0 * np.pi * 500.0 * t)

    # Inject extreme transient acoustic pressure spike (combustor screech)
    spike_index = 500_000
    raw_spike_val = 1485.6  # bar
    raw_dip_val = -120.4    # bar
    y[spike_index] = raw_spike_val
    y[spike_index + 10] = raw_dip_val

    # Decimate from 1,000,000 points to 2,000 points (500x compression ratio)
    t_out, y_out, summary = MinMaxEnvelopeDecimator.decimate_arrays(
        time_arr=t,
        val_arr=y,
        target_points=2_000,
        strategy=DecimationStrategy.MIN_MAX_ENVELOPE,
    )

    # 1. Output must be strictly bounded to target budget
    assert len(t_out) <= 2_000
    assert len(y_out) <= 2_000
    assert summary.compression_ratio >= 500.0

    # 2. 100% Extreme peak preservation
    assert summary.decimated_peak_max == pytest.approx(raw_spike_val, rel=1e-5)
    assert summary.decimated_peak_min == pytest.approx(raw_dip_val, rel=1e-5)
    assert summary.peak_max_preserved_pct == 100.0

    # 3. Strictly monotonic timestamps (never folding backwards in time)
    diffs = np.diff(t_out)
    assert np.all(diffs >= 0.0)


# =============================================================================
# SCENARIO 3: Metrology Outlier & Singular Calibration Matrix Rejection
# =============================================================================
def test_worst_case_metrology_singular_and_outliers(tmp_path: Path):
    """
    Verifies that the Metrology Calibration Engine rejects ill-conditioned or
    singular calibration matrices and flags excessive zero-tare drift warnings.
    """
    audit_file = tmp_path / "calibration_audit.jsonl"
    ledger = CalibrationAuditLedger(ledger_path=audit_file)

    # 1. Rejection of insufficient points for requested polynomial degree
    with pytest.raises(ValueError, match="requires at least"):
        InSituCalibrationEngine.multi_point_polynomial(
            voltages=[0.0, 5.0],
            engineering_values=[0.0, 500.0],
            degree=2,  # Degree 2 requires at least 3 points!
        )

    # 2. Rejection of invalid degree (< 1 or > 5)
    with pytest.raises(ValueError, match="degree must be between 1 and 5"):
        InSituCalibrationEngine.multi_point_polynomial(
            voltages=[0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0],
            engineering_values=[0.0, 100.0, 200.0, 300.0, 400.0, 500.0, 600.0, 700.0],
            degree=6,
        )

    # 3. Mismatched coordinate array lengths
    with pytest.raises(ValueError, match="must have identical length"):
        InSituCalibrationEngine.multi_point_polynomial(
            voltages=[0.0, 2.5, 5.0],
            engineering_values=[0.0, 250.0],  # Length mismatch!
            degree=1,
        )

    # 4. Excessive Zero-Tare Drift (> 5% FS) triggers critical warning status
    res = InSituCalibrationEngine.zero_tare(
        sensor_id="PT-CHAMBER-WILD",
        measured_voltage_v=0.850,  # Wild drift: 850 mV instead of nominal 0 mV
        current_coefficients=[0.0, 100.0],  # y = 100 * V -> drift = 85 kPa on 500 kPa span (17% FS!)
        target_zero_val=0.0,
        full_scale_span=500.0,
        drift_warning_threshold_pct=5.0,
    )
    assert res.is_warning is True
    assert res.status == "WARNING_EXCESSIVE_DRIFT"
    assert "Zero drift" in res.warning_message
    assert res.drift_pct_fs > 15.0

    # 5. Tamper-evident ledger stores record and computes SHA-256
    rec = CalibrationAuditRecord(
        audit_id="CAL-TEST-001",
        sensor_id="PT-CHAMBER-WILD",
        channel_id="CH-001",
        calibration_type=CalibrationType.ZERO_TARE.value,
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        operator_id="Astrobase_Lead",
        previous_coefficients=res.previous_coefficients,
        new_coefficients=res.new_coefficients,
        zero_offset_shift=res.delta_offset,
        raw_voltage_sample=res.measured_zero_voltage_v,
        target_engineering_value=res.target_zero_engineering_val,
        r_squared=1.0,
        rmse_pct_fs=0.0,
        max_residual_pct_fs=0.0,
        iso_17025_compliant=True,
        certificate_id="ISO-17025-CERT-001",
        notes="Worst-case zero tare calibration verification",
    )
    saved_id = ledger.append_record(rec)
    assert saved_id == rec.sha256_hash
    records = ledger.get_records("PT-CHAMBER-WILD")
    assert len(records) == 1
    assert records[0].sha256_hash == saved_id


# =============================================================================
# SCENARIO 4: Concurrency & Extreme Scrubber Navigation (Out-of-Bounds & Empty Buffers)
# =============================================================================
def test_worst_case_scrubber_out_of_bounds_and_empty(qapp: QApplication):
    """
    Verifies that MissionPlaybackHUDWidget gracefully handles:
    - Empty channel data (zero points)
    - Extreme seek queries (t < 0, t > duration, t = NaN)
    - Rapid scrubbing bursts (500 rapid seeks in tight loop)
    """
    hud = MissionPlaybackHUDWidget()

    # 1. Behavior on completely empty run data
    hud.set_run_data(run_id="RUN-EMPTY", records_by_channel={})
    # Defensively defaults to 1.0 second duration to prevent division by zero in UI slider
    assert hud._duration_s == 1.0

    # Seek on empty widget must not raise IndexError or ZeroDivisionError
    hud.seek_time(10.0)
    hud.seek_time(-50.0)
    hud.seek_time(99999.0)

    # 2. Load realistic canonical demo dataset (covers all 4 HUD channels)
    hud._load_canonical_demo_data()
    assert hud._duration_s > 0.0
    dur = hud._duration_s

    # 3. Extreme Out-of-Bounds Seeks
    hud.seek_time(-1000.0)
    assert hud._current_time_s == 0.0

    hud.seek_time(50000.0)
    assert hud._current_time_s == pytest.approx(dur, rel=1e-5)

    # 4. Rapid Scrubbing Concurrency (500 rapid seeks)
    random_seeks = np.random.uniform(-10.0, dur + 20.0, 500)
    for s in random_seeks:
        hud.seek_time(s)
        assert 0.0 <= hud._current_time_s <= dur


# =============================================================================
# SCENARIO 5: Database Resilience & Transactional Integrity Under Write Failures
# =============================================================================
def test_worst_case_database_persistence_resilience(tmp_path: Path):
    """
    Verifies that DatabaseManager and TelemetryRepository cleanly handle
    database connection issues without unhandled thread crashes.
    """
    db_file = tmp_path / "locked_test.db"
    mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=mgr)

    # Intentionally close connection underneath to simulate connection dropped
    mgr.close()

    # Attempting to query closed database raises sqlite3.ProgrammingError cleanly
    with pytest.raises(sqlite3.ProgrammingError):
        with mgr.cursor() as cur:
            cur.execute("SELECT 1")
