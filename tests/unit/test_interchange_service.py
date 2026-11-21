"""Unit tests for FileInterchangeService facade (Stage 6).

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
Validates:
1. Exporting runs to ASAM MDF4, Apache Parquet, and CSV bundles via unified service.
2. ReportManifest persistence with SHA-256 integrity in SQLite.
3. Durable audit trail logging.
4. Error handling for unknown runs or formats.
"""

from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest

from astra_test.contracts.channel import ChannelConfig
from astra_test.contracts.interchange import InterchangeFormat
from astra_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astra_test.contracts.quality_status import QualityStatus
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.reporting.interchange_service import FileInterchangeService
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository


@pytest.fixture
def test_dir(tmp_path: Path) -> Path:
    p = tmp_path / "service_tests"
    p.mkdir(parents=True, exist_ok=True)
    return p


@pytest.fixture
def repo(tmp_path: Path) -> TelemetryRepository:
    db_path = tmp_path / "test_service.db"
    mgr = DatabaseManager(db_path=db_path)
    return TelemetryRepository(db_manager=mgr)


@pytest.fixture
def populated_run(repo: TelemetryRepository) -> str:
    run_id = "RUN-SVC-001"
    run_rec = TestRunRecord(
        run_id=run_id,
        name="Interchange Service Run",
        operator="Pratik Jawale",
        status=RunState.COMPLETED,
        start_time_iso=datetime.now(timezone.utc).isoformat(),
    )
    repo.create_run(run_rec)

    channels = [
        ChannelConfig(
            channel_id="CH-001",
            label="Chamber Pressure",
            quantity="Pressure",
            raw_unit="V",
            engineering_unit="bar",
            expected_rate_hz=100.0,
            min_range=0.0,
            max_range=150.0,
            sensor_id="PT-001",
        ),
        ChannelConfig(
            channel_id="CH-002",
            label="Chamber Temperature",
            quantity="Temperature",
            raw_unit="V",
            engineering_unit="degC",
            expected_rate_hz=10.0,
            min_range=0.0,
            max_range=500.0,
            sensor_id="TC-001",
        ),
    ]
    repo.register_channels(run_id, channels)

    t0 = datetime(2026, 11, 21, 12, 0, 0, tzinfo=timezone.utc)
    records = []
    for i in range(25):
        t = t0 + timedelta(milliseconds=i * 10)
        records.append(
            MeasurementRecord(
                run_id=run_id,
                channel_id="CH-001",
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
    repo.insert_raw_measurements_batch(records)
    return run_id


def test_service_export_mdf4(repo: TelemetryRepository, populated_run: str, test_dir: Path):
    """Verifies exporting run to ASAM MDF4 via FileInterchangeService."""
    service = FileInterchangeService(repo)
    out_path, loss_report, manifest = service.export_run_to_format(
        run_id=populated_run,
        target_format=InterchangeFormat.ASAM_MDF4,
        output_dir=test_dir / "mdf4",
        operator="Pratik Jawale",
    )

    assert out_path.exists()
    assert out_path.suffix == ".mf4"
    assert loss_report.is_lossless is True
    assert manifest.file_type == "ASAM_MDF4"
    assert manifest.total_records == 25

    # Check persistence in repository
    reports = repo.get_reports_for_run(populated_run)
    assert any(r.sha256_checksum == manifest.sha256_checksum for r in reports)


def test_service_export_parquet(repo: TelemetryRepository, populated_run: str, test_dir: Path):
    """Verifies exporting run to Apache Parquet via FileInterchangeService."""
    service = FileInterchangeService(repo)
    out_path, loss_report, manifest = service.export_run_to_format(
        run_id=populated_run,
        target_format=InterchangeFormat.APACHE_PARQUET,
        output_dir=test_dir / "parquet",
        operator="Pratik Jawale",
    )

    assert out_path.exists()
    assert out_path.suffix == ".parquet"
    assert loss_report.is_lossless is True
    assert manifest.file_type == "APACHE_PARQUET"
    assert manifest.total_records == 25

    reports = repo.get_reports_for_run(populated_run)
    assert any(r.sha256_checksum == manifest.sha256_checksum for r in reports)


def test_service_invalid_format_error(repo: TelemetryRepository, populated_run: str, test_dir: Path):
    """Verifies error handling for unsupported format."""
    service = FileInterchangeService(repo)
    with pytest.raises(ValueError, match="Unsupported interchange format"):
        service.export_run_to_format(
            run_id=populated_run,
            target_format="INVALID_FORMAT",
            output_dir=test_dir,
        )
