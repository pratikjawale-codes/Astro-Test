"""Unit tests for ASAM MDF4 File Interoperability (REQ-IO-001).

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
Validates:
1. ASAM MDF4 export with exact timestamps, channel names, and units.
2. Loss report generation with cryptographic SHA-256 file digest.
3. MDF4 file preview without full memory ingestion.
4. Lossless round-trip import fidelity (values match within numerical tolerance 1e-9).
5. Dynamic channel auto-registration in SQLite to prevent FK rejection (GAP-02).
6. TelemetryRepository run export and durable audit log recording.
7. Error bounds (empty records, non-existent files).
"""

from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
import numpy as np

from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.run import RunState, TestRunRecord
from astro_test.interchange.mdf4_interchange import (
    Mdf4ExportConfig,
    Mdf4ExportResult,
    Mdf4ImportPreview,
    Mdf4Interchange,
)
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository


@pytest.fixture
def mdf_dir(tmp_path: Path) -> Path:
    p = tmp_path / "mdf4_tests"
    p.mkdir(parents=True, exist_ok=True)
    return p


@pytest.fixture
def clean_repo(tmp_path: Path) -> TelemetryRepository:
    db_path = tmp_path / "test_mdf4.db"
    mgr = DatabaseManager(db_path=db_path)
    return TelemetryRepository(db_manager=mgr)


@pytest.fixture
def sample_channels() -> list[ChannelConfig]:
    return [
        ChannelConfig(
            channel_id="CH_PRES_01",
            label="Chamber Pressure PT-101",
            quantity="Pressure",
            raw_unit="V",
            engineering_unit="bar",
            expected_rate_hz=100.0,
            min_range=0.0,
            max_range=150.0,
            sensor_id="PT-101",
        ),
        ChannelConfig(
            channel_id="CH_TEMP_01",
            label="Injector Head Temp TC-201",
            quantity="Temperature",
            raw_unit="V",
            engineering_unit="degC",
            expected_rate_hz=10.0,
            min_range=-50.0,
            max_range=800.0,
            sensor_id="TC-201",
        ),
    ]


@pytest.fixture
def sample_records() -> list[MeasurementRecord]:
    t0 = datetime(2026, 11, 21, 12, 0, 0, tzinfo=timezone.utc)
    records = []
    # 50 samples for CH_PRES_01 (100 Hz -> 10 ms interval)
    for i in range(50):
        t = t0 + timedelta(milliseconds=i * 10)
        records.append(
            MeasurementRecord(
                run_id="RUN-MDF4-001",
                channel_id="CH_PRES_01",
                sequence_number=i,
                source_timestamp=t,
                receive_timestamp=t,
                raw_value=50.0 + (i * 0.2),
                raw_unit="bar",
                engineering_value=50.0 + (i * 0.2),
                engineering_unit="bar",
                quality_status=QualityStatus.GOOD,
                sequence_origin=SequenceOrigin.ADAPTER,
                acquisition_source="SIMULATOR",
            )
        )
    # 5 samples for CH_TEMP_01 (10 Hz -> 100 ms interval)
    for i in range(5):
        t = t0 + timedelta(milliseconds=i * 100)
        records.append(
            MeasurementRecord(
                run_id="RUN-MDF4-001",
                channel_id="CH_TEMP_01",
                sequence_number=i,
                source_timestamp=t,
                receive_timestamp=t,
                raw_value=320.5 + (i * 1.5),
                raw_unit="degC",
                engineering_value=320.5 + (i * 1.5),
                engineering_unit="degC",
                quality_status=QualityStatus.GOOD,
                sequence_origin=SequenceOrigin.ADAPTER,
                acquisition_source="SIMULATOR",
            )
        )
    return records


def test_mdf4_export_basic(mdf_dir: Path, sample_records: list[MeasurementRecord], sample_channels: list[ChannelConfig]):
    """Verifies basic export to ASAM MDF4 and Loss Report metadata."""
    out_file = mdf_dir / "test_export.mf4"
    result = Mdf4Interchange.export_records(
        records=sample_records,
        channels=sample_channels,
        output_path=out_file,
        run_id="RUN-MDF4-001",
    )

    assert result.file_path.exists()
    assert result.file_size_bytes > 0
    assert len(result.file_sha256) == 64
    assert result.records_exported == 55
    assert set(result.channels_exported) == {"CH_PRES_01", "CH_TEMP_01"}

    # Loss Report Verification
    rpt = result.loss_report
    assert rpt.is_lossless is True
    assert rpt.operation == "EXPORT"
    assert rpt.file_format == "ASAM_MDF4"
    assert set(rpt.channels_detected) == {"CH_PRES_01", "CH_TEMP_01"}
    assert "channel_id" in rpt.fields_preserved
    assert "engineering_value" in rpt.fields_preserved
    assert len(rpt.fields_omitted) == 0
    assert len(rpt.fields_unsupported) == 0


def test_mdf4_preview(mdf_dir: Path, sample_records: list[MeasurementRecord], sample_channels: list[ChannelConfig]):
    """Verifies MDF4 file preview without full ingestion."""
    out_file = mdf_dir / "test_preview.mf4"
    Mdf4Interchange.export_records(sample_records, sample_channels, out_file)

    preview = Mdf4Interchange.preview_file(out_file)
    assert preview.channel_count == 2
    assert set(preview.channel_names) == {"CH_PRES_01", "CH_TEMP_01"}
    assert preview.channel_sample_counts["CH_PRES_01"] == 50
    assert preview.channel_sample_counts["CH_TEMP_01"] == 5
    assert preview.channel_units["CH_PRES_01"] == "bar"
    assert preview.channel_units["CH_TEMP_01"] == "degC"
    assert preview.duration_seconds > 0.4


def test_mdf4_import_roundtrip_fidelity(mdf_dir: Path, sample_records: list[MeasurementRecord], sample_channels: list[ChannelConfig]):
    """Verifies round-trip fidelity: values imported from MDF4 match original records within numerical tolerance."""
    out_file = mdf_dir / "test_roundtrip.mf4"
    Mdf4Interchange.export_records(sample_records, sample_channels, out_file)

    imported_records, detected_channels, loss_report = Mdf4Interchange.import_file(
        file_path=out_file,
        run_id="RUN-MDF4-ROUNDTRIP",
    )

    assert len(imported_records) == 55
    assert loss_report.is_lossless is True

    # Check numerical tolerance for values
    orig_pres = [r for r in sample_records if r.channel_id == "CH_PRES_01"]
    imp_pres = [r for r in imported_records if r.channel_id == "CH_PRES_01"]
    imp_pres.sort(key=lambda r: r.sequence_number)

    assert len(imp_pres) == 50
    for orig, imp in zip(orig_pres, imp_pres):
        assert np.isclose(orig.engineering_value, imp.engineering_value, atol=1e-9)
        assert imp.engineering_unit == "bar"
        assert imp.sequence_origin == SequenceOrigin.IMPORT


def test_mdf4_auto_register_channels_in_sqlite(mdf_dir: Path, clean_repo: TelemetryRepository, sample_records: list[MeasurementRecord], sample_channels: list[ChannelConfig]):
    """Verifies dynamic channel auto-registration in SQLite during MDF4 import (solves GAP-02 for MDF4)."""
    out_file = mdf_dir / "test_autoreg.mf4"
    Mdf4Interchange.export_records(sample_records, sample_channels, out_file)

    # Repository starts with zero channels for this run
    assert len(clean_repo.get_channels("RUN-AUTOREG-001")) == 0

    # Create dummy run in repo to satisfy run foreign key
    run_rec = TestRunRecord(
        run_id="RUN-AUTOREG-001",
        name="MDF4 Import Run",
        operator="Test Operator",
        status=RunState.CONFIGURED,
        start_time_iso=datetime.now(timezone.utc).isoformat(),
    )
    clean_repo.create_run(run_rec)

    # Ingest MDF4 with auto_register_channels=True
    imported_records, detected_channels, loss_report = Mdf4Interchange.import_file(
        file_path=out_file,
        repo=clean_repo,
        run_id="RUN-AUTOREG-001",
        auto_register_channels=True,
    )

    # Both channels must now exist in SQLite
    repo_channels = {c.channel_id for c in clean_repo.get_channels("RUN-AUTOREG-001")}
    assert "CH_PRES_01" in repo_channels
    assert "CH_TEMP_01" in repo_channels

    # Writing measurements to SQLite must succeed without Foreign Key failure
    clean_repo.insert_raw_measurements_batch(imported_records)
    assert clean_repo.get_sample_count("RUN-AUTOREG-001") == 55


def test_mdf4_export_run_from_repository(mdf_dir: Path, clean_repo: TelemetryRepository, sample_records: list[MeasurementRecord], sample_channels: list[ChannelConfig]):
    """Verifies full repository export and audit log generation."""
    run_rec = TestRunRecord(
        run_id="RUN-MDF4-AUDIT",
        name="MDF4 Audit Test Run",
        operator="Test Operator",
        status=RunState.COMPLETED,
        start_time_iso=datetime.now(timezone.utc).isoformat(),
    )
    clean_repo.create_run(run_rec)
    clean_repo.register_channels("RUN-MDF4-AUDIT", sample_channels)
    audit_records = [r.model_copy(update={"run_id": "RUN-MDF4-AUDIT"}) for r in sample_records]
    clean_repo.insert_raw_measurements_batch(audit_records)

    out_file = mdf_dir / "test_audit_export.mf4"
    result = Mdf4Interchange.export_run(
        run_id="RUN-MDF4-AUDIT",
        repo=clean_repo,
        output_path=out_file,
    )

    assert result.file_path.exists()
    assert result.records_exported == 55

    # Verify audit event is logged in SQLite
    audits = clean_repo.get_audit_logs_for_run("RUN-MDF4-AUDIT")
    assert any("Exported run 'RUN-MDF4-AUDIT' to ASAM MDF4" in a.action for a in audits)


def test_mdf4_error_bounds(mdf_dir: Path):
    """Verifies error handling for empty datasets and invalid paths."""
    with pytest.raises(ValueError, match="Cannot export empty measurement record list"):
        Mdf4Interchange.export_records(records=[], channels=[], output_path=mdf_dir / "empty.mf4")

    with pytest.raises(FileNotFoundError):
        Mdf4Interchange.preview_file(mdf_dir / "nonexistent.mf4")

    with pytest.raises(FileNotFoundError):
        Mdf4Interchange.import_file(mdf_dir / "nonexistent.mf4")

    corrupt_mf4 = mdf_dir / "corrupt.mf4"
    corrupt_mf4.write_bytes(b"NOT_AN_MDF4_FILE_AT_ALL")
    with pytest.raises(ValueError, match="Invalid or corrupted ASAM MDF4"):
        Mdf4Interchange.preview_file(corrupt_mf4)
    with pytest.raises(ValueError, match="Invalid or corrupted ASAM MDF4"):
        Mdf4Interchange.import_file(corrupt_mf4)


def test_mdf4_import_local_timezone_ist_normalized_to_utc(mdf_dir: Path):
    """Verify MDF4 files recorded with non-UTC local timezones (e.g. IST +05:30) import cleanly in UTC."""
    import asammdf
    import numpy as np

    ist_tz = timezone(timedelta(hours=5, minutes=30), name="IST")
    ist_start = datetime(2026, 12, 1, 14, 30, 0, tzinfo=ist_tz)
    expected_utc_start = ist_start.astimezone(timezone.utc)

    mdf_path = mdf_dir / "ist_local_time.mf4"
    mdf = asammdf.MDF(version="4.10")
    mdf.header.start_time = ist_start
    sig = asammdf.Signal(
        samples=np.array([101.3, 102.5, 103.8], dtype=np.float64),
        timestamps=np.array([0.0, 0.1, 0.2], dtype=np.float64),
        name="PT_CHAMBER",
        unit="bar",
    )
    mdf.append(sig)
    mdf.save(mdf_path, overwrite=True)
    mdf.close()

    preview = Mdf4Interchange.preview_file(mdf_path)
    assert preview.channel_count == 1

    records, channels, loss_report = Mdf4Interchange.import_file(mdf_path)
    assert len(records) == 3
    assert len(channels) == 1
    assert records[0].source_timestamp == expected_utc_start
    assert records[0].source_timestamp.utcoffset() == timedelta(0)
    assert loss_report.metadata_snapshot.get("timezone_converted_from") is not None
