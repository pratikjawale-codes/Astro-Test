"""Comprehensive Unit & Integration Tests for Technical Reporting & Export Engine (Stage 8).

Verifies:
- REQ-REP-001: Publication-ready PDF engineering test reports with ReportLab (fidelity, provenance, tables, static plots).
- REQ-REP-002: Standardized CSV bundles with 100% row and column schema fidelity against SQLite records.
- NFR-003: Non-blocking asynchronous execution via ReportWorker on dedicated QThread.
- NFR-004: Reproducibility, traceability, and cryptographic SHA-256 manifests.
- NFR-005: Auditability via immutable SQLite audit_log persistence.
"""

import csv
import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from astra_test.contracts.annotation import RunAnnotation
from astra_test.contracts.audit import AuditEvent
from astra_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astra_test.contracts.event import EventLifecycleState, EventRecord, EventSeverity
from astra_test.contracts.measurement import DerivedMeasurementRecord, MeasurementRecord
from astra_test.contracts.report import ReportConfig, ReportManifest
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.reporting.csv_exporter import CSVBundleExporter
from astra_test.reporting.pdf_generator import PDFReportGenerator
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository
from astra_test.ui.views.report_worker import ReportWorker
from astra_test.ui.views.reports_view import ReportsView


@pytest.fixture
def repo(tmp_path: Path) -> TelemetryRepository:
    """Fixture providing an isolated disk-backed repository."""
    db_file = tmp_path / "telemetry_test.db"
    mgr = DatabaseManager(db_path=db_file)
    return TelemetryRepository(db_manager=mgr)


@pytest.fixture
def populated_run(repo: TelemetryRepository) -> str:
    """Populates a complete test run with channels, measurements, derived records, and events."""
    run_id = "RUN-REP-STAGE8-001"
    now = datetime(2026, 11, 18, 14, 0, 0, tzinfo=timezone.utc)

    # 1. Test Run Master
    run = TestRunRecord(
        run_id=run_id,
        name="Stage 8 Acceptance Test Run",
        operator="Pratik Jawale",
        test_plan_version="TP-REP-001",
        software_version="0.1.0",
        status=RunState.COMPLETED,
        start_time=now,
        end_time=datetime(2026, 11, 18, 14, 1, 0, tzinfo=timezone.utc),
        config_snapshot_json="{}",
        total_samples=200,
        total_missing=2,
        total_duplicates=1,
        total_events=1,
        notes="Synthetic validation run for Stage 8 reporting engine",
        is_synthetic=True,
    )
    repo.create_run(run)

    # 2. Channels
    channels = list(get_default_synthetic_channels().values())
    repo.register_channels(run_id, channels)

    # 3. Raw Measurements (50 samples per channel = 200 total)
    raw_records: list[MeasurementRecord] = []
    for ch in channels:
        for seq in range(1, 51):
            t_sample = now + timedelta(milliseconds=seq * 20)
            val = 4500.0 + (seq % 10) * 12.5
            raw_records.append(
                MeasurementRecord(
                    run_id=run_id,
                    channel_id=ch.channel_id,
                    sensor_id=ch.sensor_id,
                    sequence_number=seq,
                    source_timestamp=t_sample,
                    receive_timestamp=t_sample,
                    raw_value=val / 1000.0,
                    raw_unit=ch.raw_unit,
                    engineering_value=val,
                    engineering_unit=ch.engineering_unit,
                    quality_status=0 if seq % 15 != 0 else 1,  # Inject occasional quality defect
                    calibration_version=ch.calibration_version,
                    acquisition_source=ch.source_adapter,
                    schema_version="1.1.0",
                )
            )
    repo.insert_raw_measurements_batch(raw_records)

    # 4. Derived Measurements
    derived_records = [
        DerivedMeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sequence_number=1,
            timestamp=now,
            derived_value=4500.0,
            derived_unit="kPa",
            transform_id="BUTTERWORTH_10HZ_LOWPASS",
            processing_version="1.0.0",
        ),
        DerivedMeasurementRecord(
            run_id=run_id,
            channel_id="CH-001",
            sequence_number=2,
            timestamp=now,
            derived_value=4512.0,
            derived_unit="kPa",
            transform_id="BUTTERWORTH_10HZ_LOWPASS",
            processing_version="1.0.0",
        ),
    ]
    repo.insert_derived_measurements_batch(derived_records)

    # 5. Advisory Alarm Event
    repo.register_alarm_rule(
        rule_id="RULE-PRES-HIGH-01",
        rule_version="1.0",
        channel_id="CH-001",
        rule_type="THRESHOLD_HIGH",
        severity="WARNING",
        threshold_value=4600.0,
    )
    event = EventRecord(
        event_id=f"{run_id}_EVT_001",
        run_id=run_id,
        channel_id="CH-001",
        rule_id="RULE-PRES-HIGH-01",
        rule_version="1.0",
        event_type="THRESHOLD_HIGH",
        severity=EventSeverity.WARNING,
        detected_timestamp=now,
        cleared_timestamp=datetime(2026, 11, 18, 14, 0, 5, tzinfo=timezone.utc),
        observed_value=4612.5,
        configured_limit=4600.0,
        lifecycle_status=EventLifecycleState.REVIEWED,
        acknowledgement_actor="Operator Jawale",
        acknowledgement_timestamp=datetime(2026, 11, 18, 14, 0, 2, tzinfo=timezone.utc),
        review_actor="Lead Analyst",
        review_timestamp=datetime(2026, 11, 18, 14, 2, 0, tzinfo=timezone.utc),
        review_note="Transient synthetic pressure surge verified within acceptable safety margins.",
    )
    repo.insert_event(event)

    return run_id


def test_pdf_report_generation(repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """Verify publication-ready PDF report generation (REQ-REP-001, NFR-004, NFR-005)."""
    out_pdf = tmp_path / "test_report.pdf"
    config = ReportConfig(
        run_id=populated_run,
        operator="Pratik Jawale",
        title="ASTRA-TEST Stage 8 Verification Report",
        include_plots=True,
        include_events=True,
        include_stats=True,
        output_path=out_pdf,
    )

    generator = PDFReportGenerator(repo)
    manifest = generator.generate_report(populated_run, config)

    # 1. Output file exists and valid PDF header
    assert out_pdf.exists()
    assert out_pdf.is_file()
    assert out_pdf.stat().st_size > 5000  # Multi-page report with embedded images
    pdf_bytes = out_pdf.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")

    # 2. Manifest contract assertions
    assert manifest.run_id == populated_run
    assert manifest.file_type == "PDF_REPORT"
    assert manifest.file_size_bytes == len(pdf_bytes)
    assert len(manifest.sha256_checksum) == 64
    assert manifest.total_records == 200
    assert manifest.operator == "Pratik Jawale"
    assert manifest.is_synthetic is True

    # 3. Database persistence & audit log
    persisted_reports = repo.get_reports_for_run(populated_run)
    assert len(persisted_reports) == 1
    assert persisted_reports[0].sha256_checksum == manifest.sha256_checksum

    audit_entries = repo.get_audit_logs(limit=10)
    report_audits = [a for a in audit_entries if a.action == "GENERATE_REPORT_PDF"]
    assert len(report_audits) == 1
    assert report_audits[0].actor == "Pratik Jawale"
    assert report_audits[0].object_id == manifest.sha256_checksum


def test_pdf_report_empty_run(repo: TelemetryRepository, tmp_path: Path):
    """Verify graceful PDF generation on a test run with 0 measurements."""
    run_id = "RUN-EMPTY-001"
    run = TestRunRecord(
        run_id=run_id,
        name="Empty Run Test",
        operator="Tester",
        test_plan_version="1.0",
        software_version="0.1.0",
        config_snapshot_json="{}",
    )
    repo.create_run(run)

    out_pdf = tmp_path / "empty_report.pdf"
    config = ReportConfig(
        run_id=run_id,
        operator="Tester",
        output_path=out_pdf,
    )

    generator = PDFReportGenerator(repo)
    manifest = generator.generate_report(run_id, config)

    assert out_pdf.exists()
    assert manifest.total_records == 0
    assert out_pdf.read_bytes().startswith(b"%PDF-")


def test_pdf_report_optional_sections(repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """Verify PDF report generation with toggled optional sections (no plots, no events, no stats)."""
    out_pdf = tmp_path / "lean_report.pdf"
    config = ReportConfig(
        run_id=populated_run,
        include_plots=False,
        include_events=False,
        include_stats=False,
        output_path=out_pdf,
    )

    generator = PDFReportGenerator(repo)
    manifest = generator.generate_report(populated_run, config)

    assert out_pdf.exists()
    assert manifest.file_size_bytes > 2000
    assert out_pdf.read_bytes().startswith(b"%PDF-")


def test_csv_bundle_export_zip(repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """Verify standardized CSV bundle zip export with 100% schema fidelity (REQ-REP-002)."""
    out_zip = tmp_path / "bundle_export.zip"
    config = ReportConfig(
        run_id=populated_run,
        operator="Pratik Jawale",
        output_path=out_zip,
    )

    exporter = CSVBundleExporter(repo)
    manifest = exporter.export_bundle(populated_run, config)

    # 1. Zip file exists and is valid
    assert out_zip.exists()
    assert zipfile.is_zipfile(out_zip)
    assert manifest.file_type == "CSV_BUNDLE"
    assert manifest.total_records == 200

    # 2. Inspect contents of the bundle
    with zipfile.ZipFile(out_zip, "r") as zf:
        file_list = zf.namelist()
        expected_files = [
            "run_provenance.csv",
            "channels.csv",
            "measurements_raw.csv",
            "measurements_derived.csv",
            "events.csv",
            "signal_statistics.csv",
            "audit_log.csv",
            "manifest.json",
        ]
        for ef in expected_files:
            assert ef in file_list, f"Missing expected bundle artifact: {ef}"

        # 3. Verify measurements_raw.csv 100% schema fidelity
        raw_csv_lines = zf.read("measurements_raw.csv").decode("utf-8").splitlines()
        reader = csv.reader(raw_csv_lines)
        header = next(reader)
        expected_raw_header = [
            "run_id",
            "channel_id",
            "sensor_id",
            "sequence_number",
            "source_timestamp",
            "receive_timestamp",
            "raw_value",
            "raw_unit",
            "engineering_value",
            "engineering_unit",
            "quality_status",
            "calibration_version",
            "acquisition_source",
            "schema_version",
        ]
        assert header == expected_raw_header

        rows = list(reader)
        assert len(rows) == 200  # Exactly 200 raw measurement records
        # Verify row content
        assert rows[0][0] == populated_run
        assert rows[0][1] == "CH-001"
        assert rows[0][3] == "1"  # sequence number

        # 4. Verify measurements_derived.csv 100% schema fidelity
        derived_lines = zf.read("measurements_derived.csv").decode("utf-8").splitlines()
        der_reader = csv.reader(derived_lines)
        der_header = next(der_reader)
        expected_der_header = [
            "run_id",
            "channel_id",
            "sequence_number",
            "timestamp",
            "derived_value",
            "derived_unit",
            "transform_id",
            "processing_version",
        ]
        assert der_header == expected_der_header
        der_rows = list(der_reader)
        assert len(der_rows) == 2

        # 5. Verify events.csv 100% schema fidelity
        events_lines = zf.read("events.csv").decode("utf-8").splitlines()
        evt_reader = csv.reader(events_lines)
        evt_header = next(evt_reader)
        expected_evt_header = [
            "event_id",
            "run_id",
            "channel_id",
            "rule_id",
            "rule_version",
            "event_type",
            "severity",
            "detected_timestamp",
            "cleared_timestamp",
            "observed_value",
            "configured_limit",
            "lifecycle_status",
            "acknowledgement_actor",
            "acknowledgement_timestamp",
            "review_actor",
            "review_timestamp",
            "review_note",
            "schema_version",
        ]
        assert evt_header == expected_evt_header
        evt_rows = list(evt_reader)
        assert len(evt_rows) == 1
        assert evt_rows[0][0] == f"{populated_run}_EVT_001"
        assert evt_rows[0][11] == "REVIEWED"
        assert evt_rows[0][14] == "Lead Analyst"

        # 6. Verify manifest.json
        manifest_json_str = zf.read("manifest.json").decode("utf-8")
        manifest_dict = json.loads(manifest_json_str)
        assert manifest_dict["run_id"] == populated_run
        assert manifest_dict["is_synthetic"] is True
        assert "measurements_raw" in manifest_dict["record_counts"]
        assert manifest_dict["record_counts"]["measurements_raw"] == 200
        assert "measurements_raw.csv" in manifest_dict["bundle_files"]

    # 7. Check audit log and DB persistence
    audit_entries = repo.get_audit_logs(limit=10)
    csv_audits = [a for a in audit_entries if a.action == "EXPORT_CSV_BUNDLE"]
    assert len(csv_audits) == 1
    assert csv_audits[0].object_id == manifest.sha256_checksum

    persisted_reports = repo.get_reports_for_run(populated_run)
    assert any(r.file_type == "CSV_BUNDLE" for r in persisted_reports)


def test_csv_directory_export(repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """Verify exporting CSV bundle directly into an uncompressed directory."""
    out_dir = tmp_path / "bundle_directory"
    config = ReportConfig(
        run_id=populated_run,
        output_path=out_dir,
    )

    exporter = CSVBundleExporter(repo)
    manifest = exporter.export_bundle(populated_run, config)

    assert out_dir.exists()
    assert out_dir.is_dir()
    assert (out_dir / "measurements_raw.csv").exists()
    assert (out_dir / "manifest.json").exists()
    assert manifest.total_records == 200


def test_report_worker_asynchronous_execution(qapp: QApplication, repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """Verify asynchronous execution on QThread with progress signaling (NFR-003)."""
    out_pdf = tmp_path / "async_report.pdf"
    config = ReportConfig(
        run_id=populated_run,
        operator="Pratik Jawale",
        output_path=out_pdf,
    )

    worker = ReportWorker(repository=repo, config=config, task_type="PDF")

    progress_events: list[tuple[int, str]] = []
    generated_manifests: list[ReportManifest] = []
    errors: list[str] = []

    worker.progress_updated.connect(lambda p, m: progress_events.append((p, m)))
    worker.report_generated.connect(lambda m: generated_manifests.append(m))
    worker.error_occurred.connect(lambda e: errors.append(e))

    worker.start()
    assert worker.wait(10000)  # Wait up to 10 seconds for completion
    QCoreApplication.processEvents()

    assert len(errors) == 0
    assert len(generated_manifests) == 1
    assert generated_manifests[0].file_type == "PDF_REPORT"
    assert len(progress_events) >= 3
    assert out_pdf.exists()


def test_reports_view_ui_integration(qapp: QApplication, repo: TelemetryRepository, populated_run: str):
    """Verify ReportsView component creation, population, and coordinator binding."""
    class DummyCoordinator:
        def __init__(self, repository: TelemetryRepository):
            self.repository = repository

    coord = DummyCoordinator(repo)
    view = ReportsView()
    view._suppress_dialogs_for_test = True
    view.set_coordinator(coord)

    # 1. Run selector populated
    assert view.cb_run.count() >= 1
    assert populated_run in view.cb_run.itemData(0)

    # 2. Controls and defaults
    assert view.txt_operator.text() != ""
    assert view.chk_plots.isChecked() is True
    assert view.chk_events.isChecked() is True
    assert view.chk_stats.isChecked() is True
    assert view.btn_generate_pdf.isEnabled() is True
    assert view.btn_export_csv.isEnabled() is True

    # 3. History table initialized
    assert view.tbl_history.columnCount() == 6

    view.close()


def test_invalid_run_handling(repo: TelemetryRepository, tmp_path: Path):
    """Verify that attempting to report or export a non-existent run raises ValueError."""
    config = ReportConfig(run_id="NON_EXISTENT_RUN")
    pdf_gen = PDFReportGenerator(repo)
    with pytest.raises(ValueError, match="not found"):
        pdf_gen.generate_report("NON_EXISTENT_RUN", config)

    csv_exp = CSVBundleExporter(repo)
    with pytest.raises(ValueError, match="not found"):
        csv_exp.export_bundle("NON_EXISTENT_RUN", config)


def test_report_worker_error_handling(qapp: QApplication, repo: TelemetryRepository):
    """Verify worker surfaces exceptions through error_occurred signal without crashing."""
    config = ReportConfig(run_id="INVALID_RUN_ID")
    worker = ReportWorker(repository=repo, config=config, task_type="INVALID_TYPE")

    errors: list[str] = []
    worker.error_occurred.connect(lambda e: errors.append(e))

    worker.start()
    assert worker.wait(5000)
    QCoreApplication.processEvents()

    assert len(errors) == 1
    assert "Unsupported report task type" in errors[0]


def test_reports_view_ui_export_flow(qapp: QApplication, repo: TelemetryRepository, populated_run: str, tmp_path: Path):
    """Verify ReportsView triggers worker, updates UI state, and populates history table."""
    class DummyCoordinator:
        def __init__(self, repository: TelemetryRepository):
            self.repository = repository

    coord = DummyCoordinator(repo)
    view = ReportsView()
    view._suppress_dialogs_for_test = True
    view.set_coordinator(coord)

    # Set custom destination so we write to tmp_path
    target_pdf = tmp_path / "ui_flow_report.pdf"
    view.txt_custom_path.setText(str(target_pdf))

    # Click generate PDF
    view.btn_generate_pdf.click()
    assert view._worker is not None
    assert view.btn_generate_pdf.isEnabled() is False

    # Wait for completion
    assert view._worker.wait(10000)
    QCoreApplication.processEvents()

    assert view.btn_generate_pdf.isEnabled() is True
    assert target_pdf.exists()
    assert view.tbl_history.rowCount() >= 1

    view.close()

