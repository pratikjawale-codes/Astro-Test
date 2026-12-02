"""Unit tests for CSV & Channel Integrity.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
Validates:
1. Format detection for Tall vs Wide CSV formats.
2. Semicolon, tab, pipe, and comma delimiter detection.
3. Wide-format CSV matrix unpivoting into normalized MeasurementRecord streams (GAP-01).
4. Header disambiguation for duplicate or blank headers.
5. Missing, NaN, and non-finite value flagging with QualityFlag.
6. Monotonicity checks and time regression flagging.
7. Interchange Loss Report generation and lossless assertions.
8. Dynamic auto-registration of unknown channels and sensors in SQLite to prevent FK failures (GAP-02).
9. Seamless integration with CsvReplaySource streaming wide-format data.
"""

from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest

from astro_test.acquisition.csv_replay_source import CsvReplaySource
from astro_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityFlag
from astro_test.interchange.csv_importer import (
    CsvFormatProfile,
    CsvImportPreview,
    CsvImporter,
    InterchangeLossReport,
)
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository


@pytest.fixture
def temp_csv_dir(tmp_path: Path) -> Path:
    csv_dir = tmp_path / "csv_fixtures"
    csv_dir.mkdir(parents=True, exist_ok=True)
    return csv_dir


@pytest.fixture
def wide_csv_comma(temp_csv_dir: Path) -> Path:
    p = temp_csv_dir / "test_wide_comma.csv"
    p.write_text(
        "Time (s),Chamber Pressure [bar],Injector Temp [degC],Vibration [g]\n"
        "0.000,50.1,280.2,0.12\n"
        "0.010,50.4,280.5,0.15\n"
        "0.020,50.8,281.0,0.14\n"
        "0.030,51.2,281.4,0.18\n",
        encoding="utf-8",
    )
    return p


@pytest.fixture
def wide_csv_semicolon(temp_csv_dir: Path) -> Path:
    p = temp_csv_dir / "test_wide_semicolon.csv"
    p.write_text(
        "timestamp;PT_101;TC_201;THRUST_LBF\n"
        "2026-11-21T12:00:00.000Z;45.2;150.0;12500.0\n"
        "2026-11-21T12:00:00.010Z;45.5;150.2;12510.0\n"
        "2026-11-21T12:00:00.020Z;45.8;150.3;12520.0\n",
        encoding="utf-8",
    )
    return p


@pytest.fixture
def wide_csv_with_anomalies(temp_csv_dir: Path) -> Path:
    p = temp_csv_dir / "test_wide_anomalies.csv"
    p.write_text(
        "time,temp,temp,,pressure\n"
        "0.0,20.0,21.0,5.0,100.0\n"
        "0.1,NaN,,5.1,100.2\n"
        "0.05,20.5,21.5,5.2,100.5\n",  # Notice non-monotonic time 0.05 < 0.1
        encoding="utf-8",
    )
    return p


@pytest.fixture
def tall_csv(temp_csv_dir: Path) -> Path:
    p = temp_csv_dir / "test_tall.csv"
    p.write_text(
        "run_id,channel_id,sensor_id,sequence_number,source_timestamp,receive_timestamp,raw_value,raw_unit,engineering_value,engineering_unit,quality_status\n"
        "RUN-01,CH-001,PT-01,0,2026-11-21T12:00:00Z,2026-11-21T12:00:00.001Z,5.0,V,50.0,bar,0\n"
        "RUN-01,CH-001,PT-01,1,2026-11-21T12:00:00.010Z,2026-11-21T12:00:00.011Z,5.1,V,51.0,bar,0\n",
        encoding="utf-8",
    )
    return p


# ============================================================================
# 1. Format Detection Tests
# ============================================================================

def test_detect_format_tall_csv(tall_csv: Path):
    """Verify detection of normalized tall-format CSV."""
    profile = CsvImporter.detect_format(tall_csv)
    assert profile.is_wide is False
    assert profile.delimiter == ","
    assert profile.encoding == "utf-8"


def test_detect_format_wide_csv_comma(wide_csv_comma: Path):
    """Verify detection of wide matrix CSV with unit headers."""
    profile = CsvImporter.detect_format(wide_csv_comma)
    assert profile.is_wide is True
    assert profile.delimiter == ","
    assert profile.timestamp_column in ("Time", "Time_(s)")
    assert len(profile.channel_columns) == 3
    assert "bar" in profile.channel_units.values()
    assert "°C" in profile.channel_units.values()
    assert profile.estimated_sample_rate_hz == 100.0


def test_detect_format_wide_csv_semicolon(wide_csv_semicolon: Path):
    """Verify detection of European-style semicolon CSV."""
    profile = CsvImporter.detect_format(wide_csv_semicolon)
    assert profile.is_wide is True
    assert profile.delimiter == ";"
    assert profile.timestamp_column == "timestamp"
    assert "PT_101" in profile.channel_columns
    assert "TC_201" in profile.channel_columns
    assert "THRUST_LBF" in profile.channel_columns


# ============================================================================
# 2. Preview and Header Disambiguation Tests
# ============================================================================

def test_preview_wide_csv(wide_csv_comma: Path):
    """Verify operator import preview generation."""
    preview = CsvImporter.preview(wide_csv_comma, max_rows=3)
    assert preview.is_valid is True
    assert preview.total_rows_estimated == 4
    assert len(preview.preview_rows) == 3
    assert len(preview.detected_channels) == 3
    assert preview.file_size_bytes > 0
    assert len(preview.file_sha256) == 64


def test_duplicate_and_blank_header_disambiguation(wide_csv_with_anomalies: Path):
    """Verify duplicate headers ('temp', 'temp') and blank header (',,') are disambiguated cleanly."""
    profile = CsvImporter.detect_format(wide_csv_with_anomalies)
    assert profile.is_wide is True
    assert profile.timestamp_column == "time"

    # Must contain temp, temp_2, unnamed_col_4, pressure
    cols = profile.channel_columns
    assert "temp" in cols
    assert "temp_2" in cols
    assert "unnamed_col_4" in cols
    assert "pressure" in cols


# ============================================================================
# 3. Wide CSV Unpivoting & Quality Flagging Tests (GAP-01)
# ============================================================================

def test_unpivot_wide_csv_matrix(wide_csv_comma: Path):
    """Verify unpivoting 4 matrix rows with 3 channels yields 12 normalized records."""
    records, channel_configs, loss_report = CsvImporter.unpivot_wide_csv(
        wide_csv_comma, run_id="RUN-WIDE-TEST-001"
    )

    # 4 rows * 3 channels = 12 records
    assert len(records) == 12
    assert len(channel_configs) == 3

    # Check channel IDs
    ch_ids = {c.channel_id for c in channel_configs}
    assert "Chamber_Pressure" in ch_ids
    assert "Injector_Temp" in ch_ids
    assert "Vibration" in ch_ids

    # Check sequence counters per channel
    ch_p_records = [r for r in records if r.channel_id == "Chamber_Pressure"]
    assert len(ch_p_records) == 4
    assert [r.sequence_number for r in ch_p_records] == [0, 1, 2, 3]
    assert ch_p_records[0].engineering_value == 50.1
    assert ch_p_records[3].engineering_value == 51.2

    # Check Interchange Loss Report
    assert loss_report.is_lossless is True
    assert loss_report.total_records_processed == 12
    assert len(loss_report.source_file_sha256) == 64


def test_missing_and_non_monotonic_flags(wide_csv_with_anomalies: Path):
    """Verify NaN/blank cells get MISSING flag, and backward time steps get OUT_OF_ORDER."""
    records, _, loss_report = CsvImporter.unpivot_wide_csv(wide_csv_with_anomalies)

    # Find the NaN record
    missing_records = [r for r in records if QualityFlag.MISSING_SAMPLE in r.quality_flags]
    assert len(missing_records) >= 1

    # Find the out-of-order records (row 3 time 0.05 < row 2 time 0.1)
    ooo_records = [r for r in records if QualityFlag.OUT_OF_ORDER in r.quality_flags]
    assert len(ooo_records) >= 1

    assert loss_report.is_lossless is False
    assert len(loss_report.validation_warnings) > 0


# ============================================================================
# 4. Dynamic Channel Auto-Registration in SQLite (GAP-02)
# ============================================================================

def test_dynamic_channel_auto_registration(tmp_path: Path):
    """
    CRITICAL INTEGRITY TEST (GAP-02):
    Verify that inserting measurement records with completely un-registered
    run ID and external channel names succeeds without foreign key violation.
    """
    db_file = tmp_path / "dynamic_channels_test.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=db_mgr)

    unregistered_run_id = "RUN-EXTERNAL-IMPORT-999"
    now = datetime.now(timezone.utc)

    # Create records with brand new channels not yet in 'channels' or 'sensors' table
    external_records = [
        MeasurementRecord(
            run_id=unregistered_run_id,
            channel_id="NOZZLE_THROAT_PRESSURE",
            sensor_id="PT-NOZZLE-01",
            sequence_number=0,
            source_timestamp=now,
            receive_timestamp=now,
            raw_value=12.4,
            raw_unit="V",
            engineering_value=124.0,
            engineering_unit="bar",
            quality_status=0,
            calibration_version="1.0.0",
            acquisition_source="CSV_WIDE_IMPORT",
            sequence_origin=SequenceOrigin.IMPORT,
        ),
        MeasurementRecord(
            run_id=unregistered_run_id,
            channel_id="TURBOPUMP_SPEED_RPM",
            sensor_id="TAC-TP-01",
            sequence_number=0,
            source_timestamp=now,
            receive_timestamp=now,
            raw_value=35000.0,
            raw_unit="rpm",
            engineering_value=35000.0,
            engineering_unit="rpm",
            quality_status=0,
            calibration_version="1.0.0",
            acquisition_source="CSV_WIDE_IMPORT",
            sequence_origin=SequenceOrigin.IMPORT,
        ),
    ]

    # This MUST succeed without sqlite3.IntegrityError: FOREIGN KEY constraint failed
    inserted_count = repo.insert_raw_measurements_batch(external_records)
    assert inserted_count == 2

    # Verify that run, sensors, and channels were automatically created
    run = repo.get_run(unregistered_run_id)
    assert run is not None
    assert run.run_id == unregistered_run_id

    channels = repo.get_channels(unregistered_run_id)
    assert len(channels) == 2
    chan_ids = {c.channel_id for c in channels}
    assert "NOZZLE_THROAT_PRESSURE" in chan_ids
    assert "TURBOPUMP_SPEED_RPM" in chan_ids

    # Query back records
    pts = repo.get_raw_measurements(unregistered_run_id, "NOZZLE_THROAT_PRESSURE")
    assert len(pts) == 1
    assert pts[0].engineering_value == 124.0
    assert pts[0].engineering_unit == "bar"

    db_mgr.close()


# ============================================================================
# 5. CsvReplaySource Streaming with Wide CSVs (GAP-01 + GAP-02 E2E)
# ============================================================================

def test_csv_replay_source_wide_streaming(wide_csv_comma: Path):
    """
    Verify that CsvReplaySource natively connects to wide CSV files,
    unpivots records, exposes channel configs, and streams them cleanly.
    """
    source = CsvReplaySource(csv_path=wide_csv_comma, playback_speed=100.0)
    connected = source.connect()
    assert connected is True
    assert source.row_count == 12  # 4 rows * 3 channels
    assert len(source.channel_configs) == 3
    assert source.format_profile is not None
    assert source.format_profile.is_wide is True

    emitted: list[MeasurementRecord] = []
    source.start_stream(callback=emitted.append)

    import time
    time.sleep(0.1)
    source.stop_stream()
    source.disconnect()

    assert len(emitted) == 12
    assert {r.channel_id for r in emitted} == {"Chamber_Pressure", "Injector_Temp", "Vibration"}


# ============================================================================
# 6. Silent File Failure Prevention Regression Tests (Task 2)
# ============================================================================

def test_decimal_comma_files_parse_values_not_zeros(temp_csv_dir: Path):
    """Verify decimal-comma CSVs (semicolon and quoted-comma) parse true floats instead of zeros."""
    semi_comma = temp_csv_dir / "eu_semi.csv"
    semi_comma.write_text(
        "Time;PT_101;TC_101\n"
        "0,00;50,25;280,5\n"
        "0,01;51,75;281,0\n",
        encoding="utf-8",
    )
    prof = CsvImporter.detect_format(semi_comma)
    assert prof.delimiter == ";"
    assert prof.decimal_separator == ","
    assert prof.estimated_sample_rate_hz == pytest.approx(100.0)

    preview = CsvImporter.preview(semi_comma, profile=prof)
    assert preview.is_valid is True

    records, _, loss = CsvImporter.unpivot_wide_csv(semi_comma, profile=prof)
    assert loss.is_lossless is True
    assert [r.engineering_value for r in records] == pytest.approx([50.25, 280.5, 51.75, 281.0])

    quoted_comma = temp_csv_dir / "eu_quoted.csv"
    quoted_comma.write_text(
        '"Time","PT_101","TC_101"\n'
        '"0,00","42,1","19,8"\n'
        '"0,02","43,6","20,4"\n',
        encoding="utf-8",
    )
    prof_q = CsvImporter.detect_format(quoted_comma)
    assert prof_q.delimiter == ","
    assert prof_q.decimal_separator == ","
    recs_q, _, loss_q = CsvImporter.unpivot_wide_csv(quoted_comma, profile=prof_q)
    assert loss_q.is_lossless is True
    assert [r.engineering_value for r in recs_q] == pytest.approx([42.1, 19.8, 43.6, 20.4])


def test_unparseable_or_decimal_mismatch_rejected_not_silent_valid(temp_csv_dir: Path):
    """Verify files that would fail numeric parsing / split decimal commas are rejected instead of passing."""
    bad_split = temp_csv_dir / "unquoted_decimal_comma.csv"
    bad_split.write_text(
        "Time,PT_101\n"
        "0,00,50,25\n"
        "0,01,51,75\n",
        encoding="utf-8",
    )
    assert CsvImporter.preview(bad_split).is_valid is False
    info = CsvReplaySource.inspect_csv(bad_split)
    assert info["valid"] is False
    assert info["error"]

    forced_wrong_decimal = temp_csv_dir / "eu_semi_garbage.csv"
    forced_wrong_decimal.write_text(
        "Time;PT_101\n"
        "0.0;bad_val\n"
        "0.1;still_bad\n",
        encoding="utf-8",
    )
    assert CsvImporter.preview(forced_wrong_decimal).is_valid is False
    assert CsvReplaySource.inspect_csv(forced_wrong_decimal)["valid"] is False
    assert CsvReplaySource(forced_wrong_decimal).connect() is False


def test_epoch_millisecond_timestamps_no_crash(temp_csv_dir: Path):
    """Verify Unix epoch-ms and relative-ms timestamps convert cleanly without timedelta overflow."""
    epoch_ms = temp_csv_dir / "epoch_ms.csv"
    epoch_ms.write_text(
        "timestamp,PT_101,TC_101\n"
        "1700000000000,45.2,300.0\n"
        "1700000000010,45.6,300.5\n"
        "1700000000020,46.0,301.0\n",
        encoding="utf-8",
    )
    prof = CsvImporter.detect_format(epoch_ms)
    assert prof.time_is_epoch is True
    assert prof.time_scale_to_seconds == pytest.approx(1e-3)
    assert prof.estimated_sample_rate_hz == pytest.approx(100.0)

    records, _, loss = CsvImporter.unpivot_wide_csv(epoch_ms, profile=prof)
    assert loss.is_lossless is True
    assert records[0].source_timestamp == datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc)
    dt = (records[-1].source_timestamp - records[0].source_timestamp).total_seconds()
    assert dt == pytest.approx(0.02, abs=1e-6)


def test_general_long_format_csv_ingestion(temp_csv_dir: Path):
    """Verify flexible long-format CSVs (timestamp, channel, value, unit) load accurately."""
    long_csv = temp_csv_dir / "long_daq.csv"
    long_csv.write_text(
        "timestamp;channel;value;unit\n"
        "1700000000000;PT_CHAMBER;45,2;bar\n"
        "1700000000000;TC_NOZZLE;310,5;degC\n"
        "1700000000010;PT_CHAMBER;45,8;bar\n"
        "1700000000010;TC_NOZZLE;311,0;degC\n",
        encoding="utf-8",
    )
    prof = CsvImporter.detect_format(long_csv)
    assert prof.is_wide is False
    assert prof.delimiter == ";"
    assert prof.decimal_separator == ","
    assert prof.estimated_sample_rate_hz == pytest.approx(100.0)

    info = CsvReplaySource.inspect_csv(long_csv)
    assert info["valid"] is True
    assert info["is_wide"] is False
    assert info["channels"] == ["PT_CHAMBER", "TC_NOZZLE"]

    src = CsvReplaySource(long_csv)
    assert src.connect() is True
    assert len(src.channel_configs) == 2
    assert src.row_count == 4

    emitted: list[MeasurementRecord] = []
    src.start_stream(callback=emitted.append)
    import time
    time.sleep(0.1)
    src.stop_stream()
    src.disconnect()
    assert [(r.channel_id, r.engineering_value, r.engineering_unit) for r in emitted] == [
        ("PT_CHAMBER", 45.2, "bar"),
        ("TC_NOZZLE", 310.5, "degC"),
        ("PT_CHAMBER", 45.8, "bar"),
        ("TC_NOZZLE", 311.0, "degC"),
    ]


def test_missing_time_column_preserves_all_sensors(temp_csv_dir: Path):
    """Verify CSVs without a timestamp column keep column 0 and use synthetic timestamps."""
    timeless = temp_csv_dir / "timeless_generic.csv"
    timeless.write_text(
        "LoadCell_Main,Strain_Gauge_1,Voltage_Rail\n"
        "120.5,450.2,24.1\n"
        "125.0,455.8,24.0\n"
        "118.2,448.0,24.1\n",
        encoding="utf-8",
    )
    prof = CsvImporter.detect_format(timeless)
    assert prof.is_synthetic_timestamp is True
    assert prof.timestamp_column == "SYNTHETIC_TIME"
    assert prof.channel_columns == ["LoadCell_Main", "Strain_Gauge_1", "Voltage_Rail"]

    records, configs, _ = CsvImporter.unpivot_wide_csv(timeless, profile=prof)
    assert len(configs) == 3
    assert len(records) == 9
    assert [r.engineering_value for r in records if r.channel_id == "LoadCell_Main"] == pytest.approx([120.5, 125.0, 118.2])


def test_bad_binary_html_all_nan_and_late_corrupt_files_rejected(temp_csv_dir: Path):
    """Verify binary blobs, HTML pages, all-NaN files, and corruption past row 100 are rejected with clear errors."""
    # 1. Binary blob disguised as .csv
    bin_csv = temp_csv_dir / "fake_excel.csv"
    bin_csv.write_bytes(b"PK\x03\x04\x14\x00\x00\x00binary_payload_here")
    with pytest.raises(ValueError, match="binary or compressed"):
        CsvImporter.detect_format(bin_csv)
    info_bin = CsvReplaySource.inspect_csv(bin_csv)
    assert info_bin["valid"] is False
    assert "binary" in info_bin["error"].lower()
    src_bin = CsvReplaySource(bin_csv)
    assert src_bin.connect() is False
    assert src_bin.last_error and "binary" in src_bin.last_error.lower()

    # 2. HTML page disguised as .csv
    html_csv = temp_csv_dir / "error_page.csv"
    html_csv.write_text("<!DOCTYPE html><html><body>404 Not Found</body></html>", encoding="utf-8")
    with pytest.raises(ValueError, match="HTML/XML"):
        CsvImporter.detect_format(html_csv)
    assert CsvReplaySource.inspect_csv(html_csv)["valid"] is False

    # 3. All-NaN / all-empty data CSV
    all_nan_csv = temp_csv_dir / "all_nan.csv"
    all_nan_csv.write_text("time_s,PT_101,TC_101\n0.0,NaN,\n0.1,NULL,NA\n", encoding="utf-8")
    prev_nan = CsvImporter.preview(all_nan_csv)
    assert prev_nan.is_valid is False
    assert any("No valid finite numeric samples" in w for w in prev_nan.validation_warnings)

    # 4. Corruption after row 100 (previously skipped by 100-row cap)
    late_bad = temp_csv_dir / "late_corrupt.csv"
    lines = ["time_s,PT_101"] + [f"{i * 0.01:.2f},{100.0 + i:.1f}" for i in range(120)]
    lines.append("1.20,corrupt_text")
    late_bad.write_text("\n".join(lines) + "\n", encoding="utf-8")
    prev_late = CsvImporter.preview(late_bad)
    assert prev_late.is_valid is False
    assert any("Row 121" in w and "invalid number" in w for w in prev_late.validation_warnings)


def test_wide_csv_lazy_dataset_parity_and_low_memory(temp_csv_dir: Path):
    """Verify WideCsvLazyDataset matches unpivot_wide_csv() output while freeing memory cleanly."""
    from astro_test.interchange.csv_importer import WideCsvLazyDataset

    wide_csv = temp_csv_dir / "wide_lazy.csv"
    wide_csv.write_text(
        "time_s,PT_101,TC_101\n"
        "0.0,10.5,300.0\n"
        "0.1,,NaN\n"
        "0.2,12.0,305.5\n",
        encoding="utf-8",
    )
    anchor = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
    eager_recs, eager_cfgs, eager_rep = CsvImporter.unpivot_wide_csv(wide_csv, start_time=anchor)
    lazy_ds, lazy_cfgs, lazy_rep = CsvImporter.unpivot_wide_csv_lazy(wide_csv, start_time=anchor)

    assert isinstance(lazy_ds, WideCsvLazyDataset)
    assert len(lazy_ds) == len(eager_recs) == 6
    assert lazy_cfgs == eager_cfgs
    assert lazy_rep.total_records_processed == eager_rep.total_records_processed == 6
    assert lazy_ds.all_cells_non_finite_or_missing is False
    assert lazy_ds.unique_timestamp_count == 3

    for idx in range(len(eager_recs)):
        assert lazy_ds[idx].channel_id == eager_recs[idx].channel_id
        assert lazy_ds[idx].engineering_value == eager_recs[idx].engineering_value
        assert lazy_ds[idx].quality_status == eager_recs[idx].quality_status
        assert lazy_ds[idx].quality_flags == eager_recs[idx].quality_flags
        assert lazy_ds[idx].source_timestamp == eager_recs[idx].source_timestamp

    assert lazy_ds[-1].channel_id == eager_recs[-1].channel_id
    assert len(lazy_ds[1:4]) == 3

    src = CsvReplaySource(wide_csv, is_synthetic=False)
    assert src.connect() is True
    assert isinstance(src._rows, WideCsvLazyDataset)
    assert len(src._rows) == 6
    src.disconnect()
    assert len(src._rows) == 0


def test_duplicate_timestamps_emit_warnings_across_preview_import_and_replay(temp_csv_dir: Path):
    """Verify duplicate timestamps are warned (never silently accepted) in wide and tall CSVs."""
    # 1. Wide CSV with duplicate timestamp (0.1 vs 0.10)
    wide_dup = temp_csv_dir / "wide_dup_ts.csv"
    wide_dup.write_text(
        "time_s,PT_101,TC_101\n"
        "0.0,10.0,300.0\n"
        "0.1,11.0,301.0\n"
        "0.10,12.0,302.0\n"
        "0.2,13.0,303.0\n",
        encoding="utf-8",
    )
    prev_wide = CsvImporter.preview(wide_dup)
    assert prev_wide.is_valid is True
    assert any(
        "Duplicate timestamp warning: 1 duplicate timestamp(s) detected (first at row 3)." in w
        for w in prev_wide.validation_warnings
    )

    _, _, loss_wide = CsvImporter.unpivot_wide_csv_lazy(wide_dup)
    assert any(
        "Duplicate timestamp warning: 1 duplicate timestamp(s) detected (first at row 3)." in w
        for w in loss_wide.validation_warnings
    )

    inspect_wide = CsvReplaySource.inspect_csv(wide_dup)
    assert inspect_wide["valid"] is True
    assert any(
        "Duplicate timestamp warning: 1 duplicate timestamp(s) detected (first at row 3)." in w
        for w in inspect_wide["validation_warnings"]
    )

    # 2. Strict-tall CSV: different channels sharing a timestamp should NOT warn; same channel SHOULD warn
    tall_ok = temp_csv_dir / "tall_shared_ts_ok.csv"
    tall_ok.write_text(
        "run_id,channel_id,sensor_id,source_timestamp,receive_timestamp,sequence_number,raw_value,raw_unit,engineering_value,engineering_unit,quality_status\n"
        "RUN1,PT_101,S1,2026-12-01T00:00:00Z,2026-12-01T00:00:00.001Z,1,10.0,bar,10.0,bar,0\n"
        "RUN1,TC_101,S2,2026-12-01T00:00:00Z,2026-12-01T00:00:00.001Z,2,300.0,K,300.0,K,0\n",
        encoding="utf-8",
    )
    inspect_tall_ok = CsvReplaySource.inspect_csv(tall_ok)
    assert inspect_tall_ok["valid"] is True
    assert inspect_tall_ok["validation_warnings"] == []

    tall_dup = temp_csv_dir / "tall_dup_ts.csv"
    tall_dup.write_text(
        "run_id,channel_id,sensor_id,source_timestamp,receive_timestamp,sequence_number,raw_value,raw_unit,engineering_value,engineering_unit,quality_status\n"
        "RUN1,PT_101,S1,2026-12-01T00:00:00Z,2026-12-01T00:00:00.001Z,1,10.0,bar,10.0,bar,0\n"
        "RUN1,PT_101,S1,2026-12-01T00:00:00Z,2026-12-01T00:00:00.001Z,2,10.5,bar,10.5,bar,0\n",
        encoding="utf-8",
    )
    inspect_tall_dup = CsvReplaySource.inspect_csv(tall_dup)
    assert inspect_tall_dup["valid"] is True
    assert any(
        "Duplicate timestamp warning: 1 duplicate timestamp(s) detected (first at row 2)." in w
        for w in inspect_tall_dup["validation_warnings"]
    )


def test_relative_time_csv_surfaces_today_clock_anchor_notice_on_screen(temp_csv_dir: Path):
    """Verify relative-time CSVs explicitly inform the user that start time is anchored to today's UTC clock."""
    import os
    from PySide6.QtWidgets import QApplication
    from astro_test.ui.views.acquisition_setup_view import AcquisitionSetupView

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assert app is not None

    rel_csv = temp_csv_dir / "waterloo_relative.csv"
    rel_csv.write_text(
        "time,P_CC,Thrust\n"
        "0,101.3,0.0\n"
        "0.05,150.2,1200.5\n"
        "0.1,210.4,2730.0\n",
        encoding="utf-8",
    )

    prev = CsvImporter.preview(rel_csv)
    assert prev.is_valid is True
    assert any(
        "Relative timestamps detected" in w and "anchored to today's current UTC clock" in w
        for w in prev.validation_warnings
    )

    info = CsvReplaySource.inspect_csv(rel_csv)
    assert info["valid"] is True
    assert info["is_relative_time"] is True
    assert any(
        "Relative timestamps detected" in w and "anchored to today's current UTC clock" in w
        for w in info["validation_warnings"]
    )

    view = AcquisitionSetupView()
    view.csv_path_input.setText(str(rel_csv))
    view._on_inspect_csv()
    assert "Anchored to Today's UTC Clock" in view.lbl_tz.text()
    assert "anchored to today's current UTC clock" in view.lbl_csv_warnings.text()


def test_smooth_file_switching_resets_state_and_skips_duplicate_inspect(temp_csv_dir: Path, monkeypatch):
    """Verify File A -> stop -> File B disconnects prior source, resets plots/anchors, and avoids double inspect."""
    import os
    from PySide6.QtWidgets import QApplication
    from astro_test.ui.telemetry_coordinator import TelemetryCoordinator
    from astro_test.ui.views.acquisition_setup_view import AcquisitionSetupView
    from astro_test.ui.views.live_monitoring_view import LiveMonitoringView

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QApplication.instance() or QApplication([])

    csv_a = temp_csv_dir / "file_a.csv"
    csv_a.write_text("time_s,PT_A [bar]\n0.0,10.0\n0.1,11.0\n", encoding="utf-8")
    csv_b = temp_csv_dir / "file_b.csv"
    csv_b.write_text("time_s,PT_B [bar]\n0.0,20.0\n0.1,21.0\n", encoding="utf-8")

    coord = TelemetryCoordinator(db_path=temp_csv_dir / "switch_test.db")
    try:
        live = LiveMonitoringView()
        coord.source_changed.connect(live.reset_for_new_source)

        view = AcquisitionSetupView()
        view.set_coordinator(coord)

        # Inspect + Activate File A (inspect_csv should only be called once, not twice!)
        inspect_calls = []
        orig_inspect = CsvReplaySource.inspect_csv

        def _tracked_inspect(*args, **kwargs):
            inspect_calls.append(args[0])
            return orig_inspect(*args, **kwargs)

        monkeypatch.setattr(CsvReplaySource, "inspect_csv", _tracked_inspect)

        view.csv_path_input.setText(str(csv_a))
        view._on_inspect_csv()
        view._on_activate_csv_source()
        assert len(inspect_calls) == 1
        src_a = coord.source
        live.add_sample("PT_A", 0.0, 10.0, 1.0)
        assert len(live.plot_widgets["PT_A"]._val_buffer) == 1

        # Start and stop run on File A, then switch to File B
        coord.start_new_run(run_name="File A Run", operator="Engineer")
        assert coord.stop_run() is True

        view.csv_path_input.setText(str(csv_b))
        view._on_activate_csv_source()

        assert coord.source is not src_a
        assert len(src_a._rows) == 0  # Prior source disconnected & freed
        assert coord._stream_timeline_anchor is None
        assert len(live.plot_widgets["PT_A"]._val_buffer) == 0
    finally:
        coord.close()


def test_csv_importer_uses_aerospace_glossary_labels(temp_csv_dir: Path):
    """Verify CsvImporter preview & configs use clean aerospace glossary labels (not raw .title())."""
    csv_f = temp_csv_dir / "waterloo_labels.csv"
    csv_f.write_text("Time,P_CC,OxyMass,P_Tank,Thrust\n0.0,101.3,1.2,102.0,500.0\n0.05,145.1,1.3,102.7,800.0\n", encoding="utf-8")

    prev = CsvImporter.preview(csv_f)
    prev_labels = {d["channel_id"]: d["label"] for d in prev.detected_channels}
    assert prev_labels["P_CC"] == "Main Chamber Pressure"
    assert prev_labels["OxyMass"] == "Oxidizer Mass"
    assert prev_labels["P_Tank"] == "Tank Pressure"
    assert prev_labels["Thrust"] == "Thrust"

    _, cfgs, _ = CsvImporter.unpivot_wide_csv_lazy(csv_f)
    cfg_labels = {c.channel_id: c.label for c in cfgs}
    assert cfg_labels["P_CC"] == "Main Chamber Pressure"
    assert cfg_labels["OxyMass"] == "Oxidizer Mass"
    assert cfg_labels["P_Tank"] == "Tank Pressure"
    assert cfg_labels["Thrust"] == "Thrust"


def test_cycle_indexed_multi_unit_csv_emits_advisory_notice(temp_csv_dir: Path):
    """Verify cycle_index + unit_number datasets surface a clear playback/layout advisory."""
    cmapss_like = temp_csv_dir / "cmapss_like.csv"
    cmapss_like.write_text(
        "unit_number,cycle_index,T2_fan_inlet_temp_degR,P2_fan_inlet_press_psia\n"
        "1,1,518.67,14.62\n"
        "1,2,518.70,14.63\n"
        "2,1,518.65,14.61\n",
        encoding="utf-8",
    )
    prev = CsvImporter.preview(cmapss_like)
    assert prev.is_valid is True
    assert any(
        "Cycle-indexed multi-unit dataset detected" in w and "All Channels Grid (Scrollable)" in w
        for w in prev.validation_warnings
    )
