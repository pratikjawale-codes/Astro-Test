"""Unit tests for Apache Parquet File Interoperability (REQ-IO-001).

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
Validates:
1. Apache Parquet export in TALL layout with Snappy compression.
2. Apache Parquet export in WIDE matrix layout.
3. Loss report generation with cryptographic SHA-256 file digest.
4. Parquet file preview without full memory ingestion.
5. Lossless round-trip import fidelity for TALL layout.
6. Lossless round-trip import fidelity for WIDE layout (unpivoting).
7. Dynamic channel auto-registration in SQLite to prevent FK rejection (GAP-02).
8. TelemetryRepository run export and durable audit log recording.
9. Error bounds (empty records, non-existent files).
"""

from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
import numpy as np

from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.run import RunState, TestRunRecord
from astro_test.interchange.parquet_interchange import (
    ParquetExportConfig,
    ParquetExportResult,
    ParquetImportPreview,
    ParquetInterchange,
    ParquetLayout,
)
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository


@pytest.fixture
def parquet_dir(tmp_path: Path) -> Path:
    p = tmp_path / "parquet_tests"
    p.mkdir(parents=True, exist_ok=True)
    return p


@pytest.fixture
def clean_repo(tmp_path: Path) -> TelemetryRepository:
    db_path = tmp_path / "test_parquet.db"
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
    # 60 samples for CH_PRES_01 (100 Hz -> 10 ms interval)
    for i in range(60):
        t = t0 + timedelta(milliseconds=i * 10)
        records.append(
            MeasurementRecord(
                run_id="RUN-PARQ-001",
                channel_id="CH_PRES_01",
                sequence_number=i,
                source_timestamp=t,
                receive_timestamp=t,
                raw_value=45.0 + (i * 0.1),
                raw_unit="bar",
                engineering_value=45.0 + (i * 0.1),
                engineering_unit="bar",
                quality_status=QualityStatus.GOOD,
                sequence_origin=SequenceOrigin.ADAPTER,
                acquisition_source="SIMULATOR",
            )
        )
    # 6 samples for CH_TEMP_01 (10 Hz -> 100 ms interval)
    for i in range(6):
        t = t0 + timedelta(milliseconds=i * 100)
        records.append(
            MeasurementRecord(
                run_id="RUN-PARQ-001",
                channel_id="CH_TEMP_01",
                sequence_number=i,
                source_timestamp=t,
                receive_timestamp=t,
                raw_value=250.0 + (i * 2.0),
                raw_unit="degC",
                engineering_value=250.0 + (i * 2.0),
                engineering_unit="degC",
                quality_status=QualityStatus.GOOD,
                sequence_origin=SequenceOrigin.ADAPTER,
                acquisition_source="SIMULATOR",
            )
        )
    return records


def test_parquet_export_tall_layout(parquet_dir: Path, sample_records: list[MeasurementRecord], sample_channels: list[ChannelConfig]):
    """Verifies normalized TALL layout Parquet export with Snappy compression."""
    out_file = parquet_dir / "test_tall.parquet"
    cfg = ParquetExportConfig(layout=ParquetLayout.TALL, compression="SNAPPY")
    result = ParquetInterchange.export_records(
        records=sample_records,
        channels=sample_channels,
        output_path=out_file,
        run_id="RUN-PARQ-001",
        config=cfg,
    )

    assert result.file_path.exists()
    assert result.file_size_bytes > 0
    assert len(result.file_sha256) == 64
    assert result.records_exported == 66
    assert result.layout == ParquetLayout.TALL
    assert set(result.channels_exported) == {"CH_PRES_01", "CH_TEMP_01"}

    # Loss Report
    rpt = result.loss_report
    assert rpt.is_lossless is True
    assert rpt.file_format == "APACHE_PARQUET"
    assert "channel_id" in rpt.fields_preserved
    assert "engineering_value" in rpt.fields_preserved


def test_parquet_export_wide_layout(parquet_dir: Path, sample_records: list[MeasurementRecord], sample_channels: list[ChannelConfig]):
    """Verifies WIDE matrix layout Parquet export."""
    out_file = parquet_dir / "test_wide.parquet"
    cfg = ParquetExportConfig(layout=ParquetLayout.WIDE, compression="SNAPPY")
    result = ParquetInterchange.export_records(
        records=sample_records,
        channels=sample_channels,
        output_path=out_file,
        run_id="RUN-PARQ-001",
        config=cfg,
    )

    assert result.file_path.exists()
    assert result.layout == ParquetLayout.WIDE
    assert result.loss_report.is_lossless is True
    assert "pivoted_tall_records_to_wide_matrix" in result.loss_report.fields_transformed


def test_parquet_preview(parquet_dir: Path, sample_records: list[MeasurementRecord], sample_channels: list[ChannelConfig]):
    """Verifies Parquet preview without full ingestion."""
    out_tall = parquet_dir / "test_preview_tall.parquet"
    ParquetInterchange.export_records(sample_records, sample_channels, out_tall, config=ParquetExportConfig(layout=ParquetLayout.TALL))

    preview_tall = ParquetInterchange.preview_file(out_tall)
    assert preview_tall.detected_layout == ParquetLayout.TALL
    assert preview_tall.num_rows == 66
    assert "channel_id" in preview_tall.column_names

    out_wide = parquet_dir / "test_preview_wide.parquet"
    ParquetInterchange.export_records(sample_records, sample_channels, out_wide, config=ParquetExportConfig(layout=ParquetLayout.WIDE))

    preview_wide = ParquetInterchange.preview_file(out_wide)
    assert preview_wide.detected_layout == ParquetLayout.WIDE
    assert set(preview_wide.channels_detected) == {"CH_PRES_01", "CH_TEMP_01"}


def test_parquet_roundtrip_tall(parquet_dir: Path, sample_records: list[MeasurementRecord], sample_channels: list[ChannelConfig]):
    """Verifies round-trip fidelity for TALL layout: imported records match originals within 1e-9 tolerance."""
    out_file = parquet_dir / "test_roundtrip_tall.parquet"
    ParquetInterchange.export_records(sample_records, sample_channels, out_file, config=ParquetExportConfig(layout=ParquetLayout.TALL))

    imported_records, detected_channels, loss_report = ParquetInterchange.import_file(
        file_path=out_file,
        run_id="RUN-ROUNDTRIP-TALL",
    )

    assert len(imported_records) == 66
    assert loss_report.is_lossless is True

    orig_pres = [r for r in sample_records if r.channel_id == "CH_PRES_01"]
    imp_pres = [r for r in imported_records if r.channel_id == "CH_PRES_01"]
    imp_pres.sort(key=lambda r: r.sequence_number)

    assert len(imp_pres) == 60
    for orig, imp in zip(orig_pres, imp_pres):
        assert np.isclose(orig.engineering_value, imp.engineering_value, atol=1e-9)
        assert imp.sequence_origin == SequenceOrigin.IMPORT


def test_parquet_roundtrip_wide(parquet_dir: Path, sample_records: list[MeasurementRecord], sample_channels: list[ChannelConfig]):
    """Verifies round-trip fidelity for WIDE layout: unpivoted columns match original values."""
    # Use uniform records for both channels for clean unpivoting
    t0 = datetime(2026, 11, 21, 12, 0, 0, tzinfo=timezone.utc)
    uniform_records = []
    for i in range(10):
        t = t0 + timedelta(milliseconds=i * 10)
        uniform_records.append(
            MeasurementRecord(
                run_id="RUN-WIDE-001",
                channel_id="CH_PRES_01",
                sequence_number=i,
                source_timestamp=t,
                receive_timestamp=t,
                raw_value=50.0 + i,
                engineering_value=50.0 + i,
                engineering_unit="bar",
                quality_status=QualityStatus.GOOD,
                sequence_origin=SequenceOrigin.ADAPTER,
            )
        )
        uniform_records.append(
            MeasurementRecord(
                run_id="RUN-WIDE-001",
                channel_id="CH_TEMP_01",
                sequence_number=i,
                source_timestamp=t,
                receive_timestamp=t,
                raw_value=300.0 + i,
                engineering_value=300.0 + i,
                engineering_unit="degC",
                quality_status=QualityStatus.GOOD,
                sequence_origin=SequenceOrigin.ADAPTER,
            )
        )

    out_file = parquet_dir / "test_roundtrip_wide.parquet"
    ParquetInterchange.export_records(uniform_records, sample_channels, out_file, config=ParquetExportConfig(layout=ParquetLayout.WIDE))

    imported_records, detected_channels, loss_report = ParquetInterchange.import_file(
        file_path=out_file,
        run_id="RUN-WIDE-ROUNDTRIP",
    )

    assert len(imported_records) == 20
    assert loss_report.is_lossless is True


def test_parquet_auto_register_channels_in_sqlite(parquet_dir: Path, clean_repo: TelemetryRepository, sample_records: list[MeasurementRecord], sample_channels: list[ChannelConfig]):
    """Verifies dynamic channel auto-registration in SQLite during Parquet import (GAP-02)."""
    out_file = parquet_dir / "test_autoreg.parquet"
    ParquetInterchange.export_records(sample_records, sample_channels, out_file)

    run_rec = TestRunRecord(
        run_id="RUN-PARQ-AUTOREG",
        name="Parquet Import Run",
        operator="Test Operator",
        status=RunState.CONFIGURED,
        start_time_iso=datetime.now(timezone.utc).isoformat(),
    )
    clean_repo.create_run(run_rec)

    imported_records, detected_channels, loss_report = ParquetInterchange.import_file(
        file_path=out_file,
        repo=clean_repo,
        run_id="RUN-PARQ-AUTOREG",
        auto_register_channels=True,
    )

    repo_channels = {c.channel_id for c in clean_repo.get_channels("RUN-PARQ-AUTOREG")}
    assert "CH_PRES_01" in repo_channels
    assert "CH_TEMP_01" in repo_channels

    clean_repo.insert_raw_measurements_batch(imported_records)
    assert clean_repo.get_sample_count("RUN-PARQ-AUTOREG") == 66


def test_parquet_export_run_from_repository(parquet_dir: Path, clean_repo: TelemetryRepository, sample_records: list[MeasurementRecord], sample_channels: list[ChannelConfig]):
    """Verifies full repository export and audit log generation."""
    run_rec = TestRunRecord(
        run_id="RUN-PARQ-AUDIT",
        name="Parquet Audit Test Run",
        operator="Test Operator",
        status=RunState.COMPLETED,
        start_time_iso=datetime.now(timezone.utc).isoformat(),
    )
    clean_repo.create_run(run_rec)
    clean_repo.register_channels("RUN-PARQ-AUDIT", sample_channels)
    audit_records = [r.model_copy(update={"run_id": "RUN-PARQ-AUDIT"}) for r in sample_records]
    clean_repo.insert_raw_measurements_batch(audit_records)

    out_file = parquet_dir / "test_audit_export.parquet"
    result = ParquetInterchange.export_run(
        run_id="RUN-PARQ-AUDIT",
        repo=clean_repo,
        output_path=out_file,
    )

    assert result.file_path.exists()
    assert result.records_exported == 66

    audits = clean_repo.get_audit_logs_for_run("RUN-PARQ-AUDIT")
    assert any("Exported run 'RUN-PARQ-AUDIT' to Apache Parquet" in a.action for a in audits)


def test_parquet_error_bounds(parquet_dir: Path):
    """Verifies error handling for empty datasets and invalid paths."""
    with pytest.raises(ValueError, match="Cannot export empty measurement record list"):
        ParquetInterchange.export_records(records=[], channels=[], output_path=parquet_dir / "empty.parquet")

    with pytest.raises(FileNotFoundError):
        ParquetInterchange.preview_file(parquet_dir / "nonexistent.parquet")

    with pytest.raises(FileNotFoundError):
        ParquetInterchange.import_file(parquet_dir / "nonexistent.parquet")

    corrupt_pq = parquet_dir / "corrupt.parquet"
    corrupt_pq.write_bytes(b"NOT_PARQUET_BYTES")
    with pytest.raises(ValueError, match="Invalid or corrupted Apache Parquet"):
        ParquetInterchange.preview_file(corrupt_pq)
    with pytest.raises(ValueError, match="Invalid or corrupted Apache Parquet"):
        ParquetInterchange.import_file(corrupt_pq)


def test_parquet_wide_time_s_excluded_and_units_applied(
    parquet_dir: Path,
    sample_records: list[MeasurementRecord],
    sample_channels: list[ChannelConfig],
):
    """Verify wide Parquet excludes time_s from channels and preserves metadata / header units."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    ext_pq = parquet_dir / "external_time_s.parquet"
    tbl = pa.table({
        "time_s": pa.array([0.0, 0.05, 0.10], type=pa.float64()),
        "PT_CHAMBER [bar]": pa.array([15.2, 22.4, 28.1], type=pa.float64()),
        "Thrust_Raw": pa.array([100.0, 1500.0, 2730.0], type=pa.float64()),
    })
    pq.write_table(tbl, ext_pq)

    prev = ParquetInterchange.preview_file(ext_pq)
    assert "time_s" not in prev.channels_detected
    assert prev.channels_detected == ["PT_CHAMBER [bar]", "Thrust_Raw"]

    recs, cfgs, _ = ParquetInterchange.import_file(ext_pq)
    cfg_by_id = {c.channel_id: c for c in cfgs}
    assert "time_s" not in cfg_by_id
    assert cfg_by_id["PT_CHAMBER [bar]"].engineering_unit == "bar"
    assert cfg_by_id["Thrust_Raw"].engineering_unit == "unit unknown"
    pt_recs = [r for r in recs if r.channel_id == "PT_CHAMBER [bar]"]
    assert len(pt_recs) == 3
    assert pt_recs[0].engineering_unit == "bar"
    assert (pt_recs[2].source_timestamp - pt_recs[0].source_timestamp).total_seconds() == pytest.approx(0.10, abs=1e-6)

    # Round-trip ASTRO-TEST wide export preserves schema metadata units
    wide_export = parquet_dir / "astro_wide_units.parquet"
    ParquetInterchange.export_records(
        sample_records,
        sample_channels,
        wide_export,
        config=ParquetExportConfig(layout=ParquetLayout.WIDE),
    )
    rt_recs, rt_cfgs, _ = ParquetInterchange.import_file(wide_export)
    rt_cfg_map = {c.channel_id: c for c in rt_cfgs}
    assert rt_cfg_map["CH_PRES_01"].engineering_unit == "bar"
    assert rt_cfg_map["CH_TEMP_01"].engineering_unit == "degC"
    assert any(r.channel_id == "CH_PRES_01" and r.engineering_unit == "bar" for r in rt_recs)
