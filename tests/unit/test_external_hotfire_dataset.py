"""Unit test verifying integrity and format compliance of synthetic hot-fire example CSV datasets.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
"""

from pathlib import Path
import pytest
import numpy as np
import pandas as pd

from astro_test.acquisition.csv_replay_source import CsvReplaySource
from astro_test.interchange.csv_importer import CsvImporter

EXTERNAL_CSV_1 = Path("data/imported_sources/external_hotfire_telemetry_sample.csv")
EXTERNAL_CSV_2 = Path("sample_data/external/synthetic_hotfire_example.csv")

@pytest.mark.parametrize("csv_path", [EXTERNAL_CSV_1, EXTERNAL_CSV_2])
def test_external_hotfire_dataset_integrity(csv_path: Path):
    """Verify file integrity, format profile, and channel parsing."""
    if not csv_path.exists() and csv_path == EXTERNAL_CSV_1 and EXTERNAL_CSV_2.exists():
        import shutil
        EXTERNAL_CSV_1.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(EXTERNAL_CSV_2, EXTERNAL_CSV_1)

    assert csv_path.exists(), f"File does not exist: {csv_path}"
    file_size = csv_path.stat().st_size
    assert 10_000 < file_size < 100 * 1024 * 1024, "File size out of safety boundaries"

    # Format detection
    profile = CsvImporter.detect_format(csv_path)
    assert profile.is_wide is True
    assert profile.delimiter == ","
    assert profile.timestamp_column == "timestamp"
    assert len(profile.channel_columns) == 4

    # Preview validation
    preview = CsvImporter.preview(csv_path, profile=profile, max_rows=5)
    assert preview.is_valid is True
    assert preview.total_rows_estimated > 2000
    non_nyquist_warnings = [w for w in preview.validation_warnings if "Acoustic Aliasing" not in w]
    assert len(non_nyquist_warnings) == 0

    # Unpivoting validation
    records, configs, loss_report = CsvImporter.unpivot_wide_csv(csv_path, profile=profile)
    assert loss_report.is_lossless is True
    assert len(records) == preview.total_rows_estimated * 4
    assert len(configs) == 4

    # Physical telemetry sanity checks
    df = pd.read_csv(csv_path)
    col_pc = [c for c in df.columns if "Chamber_Pressure" in c or "CH-001" in c][0]
    col_temp = [c for c in df.columns if "Feedline_Temp" in c or "CH-002" in c][0]
    col_vib = [c for c in df.columns if "Vibration" in c or "CH-003" in c][0]
    col_thrust = [c for c in df.columns if "Thrust" in c or "CH-004" in c][0]

    pc_vals = df[col_pc].to_numpy()
    temp_vals = df[col_temp].to_numpy()
    vib_vals = df[col_vib].to_numpy()
    thrust_vals = df[col_thrust].to_numpy()

    # Chamber pressure
    assert 90.0 < np.min(pc_vals) < 110.0  # Atmospheric pre-fire
    assert 4000.0 < np.max(pc_vals) < 4300.0  # Hotfire peak

    # Cryogenic temperature
    assert -185.0 < np.min(temp_vals) < -170.0  # LOX chilldown plateau
    assert np.max(temp_vals) > 20.0  # Ambient / soakback

    # Structural vibration
    assert 4.0 < np.max(np.abs(vib_vals)) < 6.5  # Ignition / cutoff shock
    assert np.std(vib_vals) > 0.5  # Broadband turbulence

    # Axial thrust
    assert -0.1 < np.min(thrust_vals) < 0.1  # Zero tare
    assert 27.0 < np.max(thrust_vals) < 32.0  # Hotfire thrust
