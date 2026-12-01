"""Unit tests for CSV Importer preamble detection, delimiter sniffing, ragged rows, and capacity.

Governing Specification: Master Spec Section 13.1 & 13.2.
Tests Five Data-Loss Scenarios:
1. Files up to 500 MB and 1,000,000 rows
2. Sensor dropouts & Bad cells (NaN, NULL, ERR) with Sample-and-Hold
3. Physical Aliasing Loss / Nyquist acoustic limits (< 100 Hz, < 1000 Hz)
4. Blank rows, delimiter skew, and ragged rows
5. Preamble comments and metadata headers
"""

import tempfile
from pathlib import Path
import pytest

from astro_test.contracts.quality_status import QualityFlag
from astro_test.interchange.csv_importer import (
    CsvImporter,
    MAX_CSV_FILE_SIZE_BYTES,
    MAX_CSV_ROW_COUNT,
)


def test_capacity_constants():
    """Verify capacity upgraded to at least 500 MB and 1,000,000 rows."""
    assert MAX_CSV_FILE_SIZE_BYTES >= 500 * 1024 * 1024
    assert MAX_CSV_ROW_COUNT >= 1_000_000


def test_preamble_and_metadata_skipping(tmp_path: Path):
    """Scenario 5: Embedded metadata preambles and comment lines before headers."""
    csv_content = (
        "# AstroBase Static Test Stand DAQ Log\n"
        "# Facility: Stand Alpha, Test Article: EVEREST Engine\n"
        "# Operator: Lead Test Engineer\n"
        "Test Date: 2026-11-23\n"
        "Time,PT_CHAMBER_101 [bar],TC_LOX_FEEDLINE [degC]\n"
        "0.0,1.013,293.15\n"
        "# Mid-test annotation: igniter fired\n"
        "0.05,25.4,120.0\n"
        "0.10,50.8,95.5\n"
    )
    test_file = tmp_path / "preamble_test.csv"
    test_file.write_text(csv_content, encoding="utf-8")

    profile = CsvImporter.detect_format(test_file)
    assert profile.header_row_index == 4
    assert len(profile.preamble_lines) >= 3
    assert "PT_CHAMBER_101" in profile.channel_columns
    assert "TC_LOX_FEEDLINE" in profile.channel_columns

    preview = CsvImporter.preview(test_file, profile)
    assert preview.is_valid is True
    assert preview.total_rows_estimated == 3  # Excludes header and mid-test annotation

    records, configs, loss_report = CsvImporter.unpivot_wide_csv(test_file, profile)
    assert len(records) == 6  # 3 rows * 2 channels
    assert len(configs) == 2


def test_ragged_rows_and_delimiters(tmp_path: Path):
    """Scenario 4: Semicolon-delimited file with ragged rows and blank lines."""
    csv_content = (
        "Time;CH_PRESSURE;CH_TEMP;CH_THRUST\n"
        "0.00;1.0;300;100\n"
        "\n"
        "0.01;1.2;301\n"  # Ragged: missing 4th column
        "0.02;1.5;302;120\n"
        "\n"
    )
    test_file = tmp_path / "ragged_test.csv"
    test_file.write_text(csv_content, encoding="utf-8")

    profile = CsvImporter.detect_format(test_file)
    assert profile.delimiter == ";"
    assert len(profile.channel_columns) == 3

    records, configs, loss_report = CsvImporter.unpivot_wide_csv(test_file, profile)
    assert len(records) == 9  # 3 rows * 3 channels


def test_sensor_dropouts_sample_and_hold(tmp_path: Path):
    """Scenario 2: Sensor dropouts (NaN, NULL, ERR) forward-filled with QualityFlags."""
    csv_content = (
        "Time,PT_101,TC_101\n"
        "0.0,10.0,300.0\n"
        "0.1,NaN,305.0\n"     # Missing PT_101 -> sample and hold 10.0
        "0.2,NULL,ERR\n"     # Missing PT_101 (hold 10.0), invalid TC_101 (hold 305.0)
        "0.3,12.5,310.0\n"
    )
    test_file = tmp_path / "dropouts_test.csv"
    test_file.write_text(csv_content, encoding="utf-8")

    profile = CsvImporter.detect_format(test_file)
    records, configs, loss_report = CsvImporter.unpivot_wide_csv(
        test_file, profile, fill_strategy="sample_and_hold"
    )

    pt_records = [r for r in records if r.channel_id == "PT_101"]
    tc_records = [r for r in records if r.channel_id == "TC_101"]

    # Row 1: PT_101 was NaN -> held at 10.0 with NON_FINITE flag
    assert pt_records[1].engineering_value == 10.0
    assert QualityFlag.NON_FINITE in pt_records[1].quality_flags

    # Row 2: PT_101 was NULL -> held at 10.0 with MISSING_SAMPLE flag
    assert pt_records[2].engineering_value == 10.0
    assert QualityFlag.MISSING_SAMPLE in pt_records[2].quality_flags

    # Row 2: TC_101 was ERR -> held at 305.0 with NON_FINITE flag
    assert tc_records[2].engineering_value == 305.0
    assert QualityFlag.NON_FINITE in tc_records[2].quality_flags


def test_nyquist_acoustic_advisories(tmp_path: Path):
    """Scenario 3: Nyquist bandwidth calculation and combustion acoustic alerts."""
    # Low sample rate: 50 Hz -> Nyquist = 25 Hz < 100 Hz (Chug risk)
    csv_low = (
        "Time,P_Chamber\n"
        "0.00,1.0\n"
        "0.02,1.1\n"
        "0.04,1.2\n"
        "0.06,1.3\n"
    )
    file_low = tmp_path / "low_rate.csv"
    file_low.write_text(csv_low)
    prof_low = CsvImporter.detect_format(file_low)
    assert prof_low.estimated_sample_rate_hz == 50.0
    assert prof_low.nyquist_warning is not None
    assert "Chug" in prof_low.nyquist_warning

    # Medium sample rate: 500 Hz -> Nyquist = 250 Hz (< 1000 Hz Screech risk)
    csv_med = "\n".join(["Time,P_Chamber"] + [f"{i*0.002:.4f},{1.0 + i*0.01}" for i in range(10)])
    file_med = tmp_path / "med_rate.csv"
    file_med.write_text(csv_med)
    prof_med = CsvImporter.detect_format(file_med)
    assert prof_med.estimated_sample_rate_hz == 500.0
    assert prof_med.nyquist_warning is not None
    assert "Screech" in prof_med.nyquist_warning


def test_daq_timestamp_variations_and_smart_units(tmp_path):
    """Verify detection of various DAQ time column names (ElapsedTime, RelTime, Scan_Index),
    extraction of explicit header units, and 'unit unknown' when headers omit units."""
    csv_content = (
        "ElapsedTime,PT_CHAMBER_101 [bar],TC_LOX_FEEDLINE (degC),THRUST_AXIAL,VIB_PUMP_X [g],AUX_CHANNEL\n"
        "0.0,75.4,-165.0,2730.0,12.5,28.0\n"
        "0.01,75.5,-164.8,2740.0,12.6,28.1\n"
    )
    file_path = tmp_path / "generic_daq_export.csv"
    file_path.write_text(csv_content)

    profile = CsvImporter.detect_format(file_path)
    assert profile.timestamp_column == "ElapsedTime"
    assert profile.channel_units["PT_CHAMBER_101"] == "bar"
    assert profile.channel_units["TC_LOX_FEEDLINE"] == "°C"
    assert profile.channel_units["THRUST_AXIAL"] == "unit unknown"
    assert profile.channel_units["VIB_PUMP_X"] == "g"
    assert profile.channel_units["AUX_CHANNEL"] == "unit unknown"


def test_synthetic_clock_reconstruction_when_timeless(tmp_path):
    """Verify that when a CSV contains only sensor channels without a time column,
    the importer automatically reconstructs a synthetic clock without losing any channel."""
    csv_content = (
        "PT_CHAMBER_101,PT_LOX_MANIFOLD,THRUST_AXIAL\n"
        "75.4,85.2,5200.0\n"
        "75.5,85.3,5210.0\n"
        "75.6,85.4,5220.0\n"
    )
    file_path = tmp_path / "timeless_rocket_test.csv"
    file_path.write_text(csv_content)

    # 1. Format Detection
    profile = CsvImporter.detect_format(file_path)
    assert profile.is_synthetic_timestamp is True
    assert profile.timestamp_column == "SYNTHETIC_TIME"
    assert len(profile.channel_columns) == 3
    assert "PT_CHAMBER_101" in profile.channel_columns
    assert "PT_LOX_MANIFOLD" in profile.channel_columns
    assert "THRUST_AXIAL" in profile.channel_columns

    # 2. Ingestion & Unpivoting
    records, configs, loss_report = CsvImporter.unpivot_wide_csv(file_path, profile=profile, run_id="RUN-TIMELESS-01")
    assert len(records) == 9  # 3 rows * 3 channels = 9 records
    assert any(QualityFlag.SYNTHETIC_ORIGIN in r.quality_flags for r in records)

    # Check that timestamps step at 100 Hz (0.01s)
    ch_pc_records = [r for r in records if r.channel_id == "PT_CHAMBER_101"]
    assert len(ch_pc_records) == 3
    dt = (ch_pc_records[1].source_timestamp - ch_pc_records[0].source_timestamp).total_seconds()
    assert dt == pytest.approx(0.01, abs=1e-4)
