"""Unit tests for Stage 3: CSV & Channel Integrity (GAP-01 and GAP-02).

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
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

from astra_test.acquisition.csv_replay_source import CsvReplaySource
from astra_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astra_test.contracts.quality_status import QualityFlag
from astra_test.interchange.csv_importer import (
    CsvFormatProfile,
    CsvImportPreview,
    CsvImporter,
    InterchangeLossReport,
)
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository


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
    """Verify detection of European/DewesoftX style semicolon CSV."""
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
