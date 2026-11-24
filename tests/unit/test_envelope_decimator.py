"""Unit tests for Aerospace High-Frequency Min-Max Envelope Decimator (Task 3).

Verifies:
1. decimate_arrays preserves sharp 1-sample water hammer / ignition spikes with 100% peak fidelity.
2. Demonstrates failure of naive 1-in-N subsampling vs success of Min-Max Envelope Decimation.
3. Strict time monotonicity is preserved (time never folds backward).
4. decimate_records tags output records with QualityFlag.FILTERED.
5. decimate_csv_file compresses multi-thousand row files while retaining peak extremes.
"""

from datetime import datetime, timezone, timedelta
from pathlib import Path
import numpy as np
import pytest

from astro_test.analytics.envelope_decimator import (
    DecimationResult,
    MinMaxEnvelopeDecimator,
)
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityFlag, QualityStatus


def test_min_max_envelope_peak_preservation():
    """Verify that a 1-sample transient spike (e.g. 200 bar water hammer) is 100% captured."""
    # Generate 50,000 samples of 100 Hz nominal combustion at 75 bar
    n_points = 50_000
    t = np.linspace(0.0, 5.0, n_points)
    # Base signal: 75 bar +/- 2 bar noise
    np.random.seed(42)
    y = 75.0 + 2.0 * np.sin(2 * np.pi * 50 * t) + np.random.normal(0, 0.5, n_points)

    # Inject a 1-sample extreme water hammer spike at sample 23,456
    spike_idx = 23_456
    y[spike_idx] = 198.5  # 198.5 bar transient shock spike
    spike_min_idx = 12_345
    y[spike_min_idx] = 12.3  # 12.3 bar cavitation collapse trough

    # 1. Test Naive 1-in-N subsampling (downsample factor 50 -> 1,000 points)
    step = 50
    t_naive = t[::step]
    y_naive = y[::step]
    # Naive sampling misses the spike because 23,456 is not divisible by 50!
    assert 23_456 % 50 != 0
    assert np.max(y_naive) < 100.0  # Naive failed to capture the 198.5 bar spike!

    # 2. Test Min-Max Envelope Decimation (target: 1,000 points)
    t_dec, y_dec, summary = MinMaxEnvelopeDecimator.decimate_arrays(t, y, target_points=1_000)

    # Point count bounded to budget
    assert len(t_dec) <= 1_000
    assert len(y_dec) <= 1_000

    # 100% Peak Preservation
    assert np.max(y_dec) == pytest.approx(198.5, abs=1e-3)
    assert np.min(y_dec) == pytest.approx(12.3, abs=1e-3)
    assert summary.decimated_peak_max == pytest.approx(198.5, abs=1e-3)
    assert summary.peak_max_preserved_pct == 100.0
    assert summary.decimated_peak_min == pytest.approx(12.3, abs=1e-3)
    assert summary.compression_ratio == pytest.approx(50.0, abs=1.0)

    # Strict Time Monotonicity
    time_diffs = np.diff(t_dec)
    assert np.all(time_diffs >= 0.0)


def test_decimate_records_filtered_flag():
    """Verify decimate_records reduces records and attaches QualityFlag.FILTERED."""
    now = datetime.now(timezone.utc)
    records: list[MeasurementRecord] = []

    # Create 500 records for CH-001 with a peak
    for i in range(500):
        t_stamp = now + timedelta(milliseconds=i * 2)
        val = 75.0 + (50.0 if i == 250 else 0.0)
        rec = MeasurementRecord(
            run_id="RUN-DEC-01",
            channel_id="PT_CHAMBER_101",
            sequence_number=i + 1,
            source_timestamp=t_stamp,
            receive_timestamp=t_stamp,
            raw_value=val,
            engineering_value=val,
            canonical_value=val,
            engineering_unit="bar",
            quality_status=QualityStatus.GOOD,
        )
        records.append(rec)

    # Decimate to 50 points
    decimated = MinMaxEnvelopeDecimator.decimate_records(records, target_points_per_channel=50)

    assert len(decimated) <= 50
    assert all(r.channel_id == "PT_CHAMBER_101" for r in decimated)
    assert all(QualityFlag.FILTERED in r.quality_flags for r in decimated)

    # Verify peak (125 bar) was preserved
    max_val = max(r.canonical_value for r in decimated)
    assert max_val == pytest.approx(125.0, abs=1e-3)


def test_decimate_csv_file_streaming(tmp_path):
    """Verify decimate_csv_file compresses multi-thousand row CSVs with peak retention."""
    in_file = tmp_path / "high_rate_hotfire.csv"
    out_file = tmp_path / "decimated_hotfire.csv"

    # Write 5,000 rows
    lines = ["Time,PT_CHAMBER_101,THRUST_AXIAL"]
    for i in range(5000):
        t_val = i * 0.001
        p_val = 75.0 + (100.0 if i == 2345 else 0.0)  # spike at i = 2345
        f_val = 5200.0
        lines.append(f"{t_val:.4f},{p_val:.2f},{f_val:.1f}")

    in_file.write_text("\n".join(lines), encoding="utf-8")

    # Decimate to 500 rows
    summary = MinMaxEnvelopeDecimator.decimate_csv_file(in_file, out_file, target_rows=500)

    assert out_file.exists()
    out_lines = out_file.read_text(encoding="utf-8").splitlines()
    assert len(out_lines) - 1 <= 500  # minus header
    assert summary.decimated_count <= 500
    assert summary.decimated_peak_max == pytest.approx(175.0, abs=1e-1)
    assert summary.peak_max_preserved_pct == 100.0
