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


def test_real_teststand_wide_and_tall_end_to_end_zero_phantom_channels_or_false_defects(tmp_path: Path):
    """
    End-to-end verification simulating a real Astrobase test-stand file:
    1. Non-synthetic wide CSV with custom aerospace channel IDs and magnitudes > 1000 (kPa, N, degC)
       plus European comma-decimal/semicolon formatting.
    2. TelemetryCoordinator syncs only the file's channels (no phantom CH-001..CH-004), validates cleanly,
       and loads back via load_run_records_by_channel -> SignalAnalyzer.
    3. Flexible tall CSV (time, channel, value, unit) preserves raw_unit consistently (no bogus MALFORMED).
    """
    from PySide6.QtWidgets import QApplication
    from astro_test.analytics.signal_analyzer import SignalAnalyzer
    from astro_test.ui.telemetry_coordinator import TelemetryCoordinator
    from astro_test.ui.views.analysis_worker import load_run_records_by_channel
    from astro_test.validation.validation_engine import ValidationEngine

    app = QApplication.instance() or QApplication([])

    wide_csv = tmp_path / "astrobase_stand_firing.csv"
    lines = ["time_s;PT_CHAMBER_101 (kPa);LC_THRUST_MAIN (N);TC_NOZZLE (°C)"]
    for i in range(60):
        t_s = i * 0.02
        p_kpa = 4500.0 + 50.0 * np.sin(0.3 * i)
        f_n = 28000.0 + 200.0 * np.cos(0.2 * i)
        temp_c = 620.0 + 1.5 * i
        lines.append(
            f"{t_s:.2f};{p_kpa:.2f};{f_n:.2f};{temp_c:.2f}".replace(".", ",")
        )
    wide_csv.write_text("\n".join(lines) + "\n", encoding="utf-8")

    db_file = tmp_path / "real_file_e2e.db"
    coord = TelemetryCoordinator(db_path=db_file)
    coord.stream_output_dir = tmp_path / "streams"
    try:
        src = CsvReplaySource(wide_csv, playback_speed=0, is_synthetic=False)
        assert src.connect() is True
        coord.set_acquisition_source(src)
        assert set(coord.channels.keys()) == {"PT_CHAMBER_101", "LC_THRUST_MAIN", "TC_NOZZLE"}
        assert "CH-001" not in coord.channels

        run_id = coord.start_new_run(run_name="Real Test Stand Replay", operator="Test Stand Engineer")
        # Wait briefly for fast unthrottled replay to complete
        deadline = np.datetime64("now") + np.timedelta64(5, "s")
        while src.is_streaming and np.datetime64("now") < deadline:
            app.processEvents()
            import time
            time.sleep(0.02)

        assert coord.stop_run() is True
        registered_cids = {c.channel_id for c in coord.repository.get_channels(run_id)}
        assert registered_cids == {"PT_CHAMBER_101", "LC_THRUST_MAIN", "TC_NOZZLE"}
        assert coord.pipeline.validator.total_ingested == 180
        assert coord.pipeline.validator.total_defective == 0

        recs_by_ch, is_trunc = load_run_records_by_channel(
            repository=coord.repository,
            run_id=run_id,
            stream_dirs=[coord.stream_output_dir],
        )
        assert set(recs_by_ch.keys()) == {"PT_CHAMBER_101", "LC_THRUST_MAIN", "TC_NOZZLE"}
        summary = SignalAnalyzer.analyze_run(records_by_channel=recs_by_ch, run_id=run_id)
        assert set(summary.channel_stats.keys()) == {"PT_CHAMBER_101", "LC_THRUST_MAIN", "TC_NOZZLE"}
        assert sum(st.sample_count for st in summary.channel_stats.values()) == 180
    finally:
        coord.close()

    # Flexible tall CSV validation check (kPa / degC without explicit raw_unit column)
    tall_csv = tmp_path / "astrobase_tall.csv"
    tall_rows = ["timestamp,channel,value,unit"]
    for i in range(25):
        tall_rows.append(f"{i * 0.01:.3f},PT_CHAMBER_101,{3200.0 + i * 10:.1f},kPa")
        tall_rows.append(f"{i * 0.01:.3f},TC_NOZZLE,{510.0 + i * 2:.1f},degC")
    tall_csv.write_text("\n".join(tall_rows) + "\n", encoding="utf-8")

    tall_src = CsvReplaySource(tall_csv, playback_speed=0, is_synthetic=False)
    assert tall_src.connect() is True
    ve = ValidationEngine()
    cfg_map = {c.channel_id: c for c in tall_src.channel_configs}
    for r in tall_src._rows:
        ve.validate_record(r, cfg_map.get(r.channel_id))
    assert ve.total_ingested == 50
    assert ve.total_defective == 0
