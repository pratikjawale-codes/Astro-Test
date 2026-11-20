"""Comprehensive unit tests verifying Stage 10 auditor review remediations (Part 2).

Verifies:
1. Ingestion Queue Drops & Incomplete Run Status Abort
2. Canonical SI Unrounded Float Precision Preservation
3. Engineering Calculation Engine & G0-G6 Gates (Fatigue hard-blocked)
4. Sensor Registry SQLite Persistence & Mock Metrology Disclosures
5. CSV Preflight Row-by-Row Validation & Controlled Source Archival
6. Source Lineage & Accurate `is_synthetic` Tracking in Reports
7. SQLite Online Backup, Restore, and Integrity Verification
8. Strict Signal Analyzer Sampling Rate Validation (No 50 Hz Silent Fallback)
"""

import csv
import math
import queue
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication

from astra_test.acquisition.csv_replay_source import (
    CsvReplaySource,
    archive_source_file,
    compute_file_sha256,
)
from astra_test.acquisition.ingestion_pipeline import IngestionPipeline
from astra_test.acquisition.simulator_source import SimulatorSource
from astra_test.analytics.signal_analyzer import SignalAnalyzer
from astra_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astra_test.contracts.calculation import CalculationStatus, CalculationType
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.contracts.unit import CanonicalQuantity
from astra_test.materials.calculation_engine import EngineeringCalculationEngine
from astra_test.materials.seed_catalogue import get_seed_materials
from astra_test.reporting.pdf_generator import PDFReportGenerator, ReportConfig
from astra_test.reporting.csv_exporter import CSVBundleExporter
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository
from astra_test.ui.telemetry_coordinator import TelemetryCoordinator
from astra_test.ui.views.admin_view import AdminAuditView
from astra_test.ui.views.sensor_registry_view import SensorRegistryView
from astra_test.validation.validation_engine import ValidationEngine


# ==============================================================================
# 1. Ingestion Queue Drops & Incomplete Run Status Abort
# ==============================================================================

def test_ingestion_queue_drop_aborts_run(tmp_path: Path) -> None:
    """Verifies that dropped samples from queue saturation result in ABORTED run and accurate counts."""
    db_file = tmp_path / "test_drop.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    repo = coordinator.repository

    run_id = coordinator.start_new_run(run_name="Drop Run", operator="Eng-Drop")

    # Artificially simulate 5 dropped samples
    coordinator.pipeline.dropped_samples_count = 5
    coordinator.pipeline.validator.total_ingested = 100
    coordinator.pipeline.validator.total_missing_sequences = 2

    # Stop run - should detect incomplete capture and abort
    ok = coordinator.stop_run(flush_timeout=1.0)
    assert ok is False
    assert coordinator._active_run.status == RunState.ABORTED

    # Verify run summary in SQLite
    run = repo.get_run(run_id)
    assert run is not None
    assert run.status == RunState.ABORTED
    # Total stored samples should exclude dropped samples: 100 - 5 = 95
    assert run.total_samples == 95
    # Total missing sequences should include dropped count: 2 + 5 = 7
    assert run.total_missing == 7

    coordinator.close()


# ==============================================================================
# 2. Canonical SI Unrounded Float Precision Preservation
# ==============================================================================

def test_canonical_si_preserves_full_float_precision() -> None:
    """Verifies that tiny physical values (e.g. volumetric flow in m³/s) are not truncated to 6 decimals."""
    channels = get_default_synthetic_channels()
    source = SimulatorSource()
    pipeline = IngestionPipeline(source=source, channels=channels)

    # 1.0 L/min is 1.0 / 60,000 = 1.6666666666666667e-05 m³/s
    rec = MeasurementRecord(
        channel_id="CH-004",
        run_id="RUN-SI-PREC",
        sequence_number=1,
        source_timestamp=datetime.now(timezone.utc),
        receive_timestamp=datetime.now(timezone.utc),
        raw_value=1.0,
        raw_unit="V",
        engineering_value=1.0,
        engineering_unit="L/min",
        quality_status=0,
    )
    ch_cfg = channels["CH-004"]
    can_val, can_unit = pipeline._ensure_canonical_si(rec, ch_cfg)

    assert can_unit == "m³/s"
    assert can_val is not None
    # If rounded to 6 decimals, 1.6667e-5 would round to 0.000017 (losing precision)
    expected_exact = 1.0 / 60000.0
    assert math.isclose(can_val, expected_exact, rel_tol=1e-12)
    assert can_val != 0.000017


# ==============================================================================
# 3. Engineering Calculation Engine & G0-G6 Gates
# ==============================================================================

def test_calculation_engine_linear_expansion() -> None:
    """Verifies Linear Thermal Expansion calculation with G0-G6 verification gates."""
    materials = get_seed_materials()
    mat_al = materials["MAT-AL-6061-T6"]

    res = EngineeringCalculationEngine.execute(
        calc_type=CalculationType.LINEAR_THERMAL_EXPANSION,
        material=mat_al,
        inputs={"initial_length": 2.0, "delta_temperature": 100.0},
    )
    assert res.status == CalculationStatus.CALCULATED
    assert len(res.gate_checks) >= 6
    assert all(g.passed for g in res.gate_checks)

    # Delta L = 2.0 m * 23.6e-6 (1/K) * 100 K = 0.00472 m = 4.72 mm
    delta_l_out = next(o for o in res.outputs if o.name == "delta_length")
    assert math.isclose(delta_l_out.value, 2.0 * 23.6e-6 * 100.0, rel_tol=1e-3)
    assert delta_l_out.display_unit == "mm"


def test_calculation_engine_safety_factor() -> None:
    """Verifies Safety Factor calculation and warning triggers."""
    materials = get_seed_materials()
    mat_al = materials["MAT-AL-6061-T6"]  # Yield strength = 276 MPa

    # Applied stress 200 MPa -> SF = 276 / 200 = 1.38 (< 1.5 aerospace margin)
    res = EngineeringCalculationEngine.execute(
        calc_type=CalculationType.SAFETY_FACTOR,
        material=mat_al,
        inputs={"applied_stress": 200.0e6},
    )
    assert res.status == CalculationStatus.CALCULATED
    sf_out = next(o for o in res.outputs if o.name == "safety_factor")
    assert math.isclose(sf_out.value, 276.0e6 / 200.0e6, rel_tol=1e-3)
    assert any("ADVISORY WARNING" in w for w in res.warnings)


def test_calculation_engine_fatigue_hard_blocked() -> None:
    """Verifies that Fatigue Assessment is hard-blocked with honest disclosure."""
    materials = get_seed_materials()
    mat_al = materials["MAT-AL-6061-T6"]

    res = EngineeringCalculationEngine.execute(
        calc_type=CalculationType.FATIGUE_ASSESSMENT,
        material=mat_al,
        inputs={"stress_amplitude": 1e8, "mean_stress": 5e7},
    )
    assert res.status == CalculationStatus.BLOCKED
    assert len(res.outputs) == 0
    # Gate G1 must fail
    g1 = next(g for g in res.gate_checks if g.gate_id == "G1")
    assert g1.passed is False
    assert "S-N" in g1.rejection_reason


def test_calculation_engine_astrobase_public_statement_blocked() -> None:
    """Verifies that qualitative public PR statements fail Gate G2 (Domain Check)."""
    materials = get_seed_materials()
    mat_pub = materials["ASTRO-CHAMBER-COPPER"]

    res = EngineeringCalculationEngine.execute(
        calc_type=CalculationType.MASS_FROM_DENSITY_VOLUME,
        material=mat_pub,
        inputs={"volume": 0.01},
    )
    assert res.status == CalculationStatus.BLOCKED
    g2 = next(g for g in res.gate_checks if g.gate_id == "G2")
    assert g2.passed is False
    assert "Astrobase Public Evidence" in g2.rejection_reason


# ==============================================================================
# 4. Sensor Registry SQLite Persistence & Mock Metrology Disclosures
# ==============================================================================

def test_sensor_registry_sqlite_persistence_and_view(qapp: QApplication, tmp_path: Path) -> None:
    """Verifies SensorRegistryView loads SQLite sensors with honest mock fixture labels."""
    db_file = tmp_path / "test_sensors.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=db_mgr)

    # Seed and query sensors
    repo.seed_synthetic_sensor_calibrations()
    sensors = repo.get_sensors()
    assert len(sensors) == 4
    cals = repo.get_calibration_records()
    assert len(cals) == 4

    view = SensorRegistryView(repository=repo)
    assert view.table.rowCount() == 4
    for r in range(view.table.rowCount()):
        status_text = view.table.item(r, 8).text()
        assert "SYNTHETIC_MOCK" in status_text

    view.close()
    db_mgr.close()


# ==============================================================================
# 5. CSV Preflight Row-by-Row Validation & Controlled Source Archival
# ==============================================================================

def test_csv_preflight_catches_malformed_rows(tmp_path: Path) -> None:
    """Verifies that inspect_csv validates data rows and catches malformed numbers or timestamps."""
    csv_file = tmp_path / "telemetry_malformed.csv"
    headers = [
        "run_id", "channel_id", "sensor_id", "sequence_number", "source_timestamp",
        "receive_timestamp", "raw_value", "raw_unit", "engineering_value",
        "engineering_unit", "quality_status"
    ]
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        # Row 1: Valid
        writer.writerow(["RUN-01", "CH-001", "PT-01", "1", "2026-11-20T10:00:00Z", "2026-11-20T10:00:00Z", "1.0", "V", "100.0", "kPa", "0"])
        # Row 2: Malformed timestamp
        writer.writerow(["RUN-01", "CH-001", "PT-01", "2", "INVALID_DATE_FORMAT", "2026-11-20T10:00:01Z", "1.1", "V", "110.0", "kPa", "0"])
        # Row 3: Malformed numeric value
        writer.writerow(["RUN-01", "CH-001", "PT-01", "3", "2026-11-20T10:00:02Z", "2026-11-20T10:00:02Z", "NOT_A_FLOAT", "V", "120.0", "kPa", "0"])

    info = CsvReplaySource.inspect_csv(csv_file)
    assert info["valid"] is False
    assert len(info["malformed_rows"]) == 2
    assert "malformed row(s)" in info["error"]
    assert info["malformed_rows"][0]["row_index"] == 2
    assert info["malformed_rows"][1]["row_index"] == 3


def test_archive_source_file_preserves_bit_exact_copy(tmp_path: Path) -> None:
    """Verifies that archive_source_file creates a byte-for-byte verified copy of the source CSV."""
    src_csv = tmp_path / "original_telemetry.csv"
    src_csv.write_text("header1,header2\nval1,val2\n", encoding="utf-8")
    original_hash = compute_file_sha256(src_csv)

    dest_dir = tmp_path / "imported_sources"
    archived = archive_source_file(src_csv, run_id="RUN-ARCHIVE-01", archive_dir=dest_dir)

    assert archived.exists()
    assert compute_file_sha256(archived) == original_hash
    assert "RUN-ARCHIVE-01" in archived.name


# ==============================================================================
# 6. Source Lineage & Accurate `is_synthetic` Tracking in Reports
# ==============================================================================

def test_source_lineage_accurate_is_synthetic_in_reports(tmp_path: Path) -> None:
    """Verifies that non-synthetic runs correctly preserve is_synthetic=False in PDF and CSV manifests."""
    db_file = tmp_path / "test_lineage.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=db_mgr)
    channels = get_default_synthetic_channels()

    # Create run with is_synthetic=False
    run_rec = TestRunRecord(
        run_id="RUN-PHYSICAL-01",
        name="Physical Bench Test",
        operator="Lead Metrologist",
        status=RunState.COMPLETED,
        start_time=datetime.now(timezone.utc),
        end_time=datetime.now(timezone.utc) + timedelta(seconds=10),
        total_samples=10,
        is_synthetic=False,
    )
    repo.create_run(run_rec)
    repo.register_channels("RUN-PHYSICAL-01", list(channels.values()))

    # Insert sample records
    for i in range(10):
        rec = MeasurementRecord(
            run_id="RUN-PHYSICAL-01",
            channel_id="CH-001",
            sequence_number=i + 1,
            source_timestamp=datetime.now(timezone.utc) + timedelta(milliseconds=i * 10),
            receive_timestamp=datetime.now(timezone.utc) + timedelta(milliseconds=i * 10),
            raw_value=1.0 + i * 0.01,
            raw_unit="V",
            engineering_value=100.0 + i,
            engineering_unit="kPa",
            canonical_value=(100.0 + i) * 1000.0,
            canonical_unit="Pa",
            quality_status=0,
        )
        repo.insert_raw_measurements_batch([rec])

    # Generate PDF Report
    pdf_gen = PDFReportGenerator(repository=repo)
    pdf_out = tmp_path / "report_physical.pdf"
    cfg = ReportConfig(run_id="RUN-PHYSICAL-01", operator="Lead Metrologist", output_path=pdf_out)
    pdf_manifest = pdf_gen.generate_report("RUN-PHYSICAL-01", config=cfg)
    assert pdf_manifest.is_synthetic is False

    # Export CSV Bundle
    csv_exporter = CSVBundleExporter(repository=repo)
    bundle_out = tmp_path / "bundle_physical.zip"
    cfg_csv = ReportConfig(run_id="RUN-PHYSICAL-01", operator="Lead Metrologist", output_path=bundle_out)
    bundle_manifest = csv_exporter.export_bundle("RUN-PHYSICAL-01", config=cfg_csv)
    assert bundle_manifest.is_synthetic is False

    db_mgr.close()


# ==============================================================================
# 7. SQLite Online Backup, Restore, and Integrity Verification
# ==============================================================================

def test_database_backup_and_restore_workflow(tmp_path: Path) -> None:
    """Verifies that DatabaseManager and TelemetryRepository create verified backups and restore cleanly."""
    db_file = tmp_path / "live_active.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=db_mgr)

    # Create run and audit logs
    run = TestRunRecord(
        run_id="RUN-BACKUP-TEST",
        name="Pre-Backup Test",
        operator="Admin",
        status=RunState.COMPLETED,
        start_time=datetime.now(timezone.utc),
    )
    repo.create_run(run)

    # Perform online backup
    backup_file = tmp_path / "backups" / "telemetry_backup.db"
    saved_backup = repo.backup_database(backup_file, actor="Admin")
    assert saved_backup.exists()

    # Verify backup integrity
    verify_mgr = DatabaseManager(db_path=saved_backup)
    assert verify_mgr.check_integrity() is True
    verify_repo = TelemetryRepository(db_manager=verify_mgr)
    restored_run = verify_repo.get_run("RUN-BACKUP-TEST")
    assert restored_run is not None
    assert restored_run.name == "Pre-Backup Test"
    verify_mgr.close()

    # Modify active database
    repo.create_run(TestRunRecord(
        run_id="RUN-POST-BACKUP",
        name="Post-Backup Run",
        operator="Admin",
        status=RunState.COMPLETED,
    ))
    assert repo.get_run("RUN-POST-BACKUP") is not None

    # Restore active database from backup
    success = repo.restore_database(saved_backup, actor="Admin")
    assert success is True
    assert repo.db.check_integrity() is True

    # Post-restore check: RUN-POST-BACKUP should be gone, RUN-BACKUP-TEST should be present
    assert repo.get_run("RUN-POST-BACKUP") is None
    assert repo.get_run("RUN-BACKUP-TEST") is not None

    db_mgr.close()


# ==============================================================================
# 8. Strict Signal Analyzer Sampling Rate Validation (No 50 Hz Silent Fallback)
# ==============================================================================

def test_signal_analyzer_rejects_zero_duration_or_single_sample() -> None:
    """Verifies that SignalAnalyzer raises ValueError instead of silently assuming 50 Hz."""
    t0 = datetime.now(timezone.utc)
    rec1 = MeasurementRecord(
        channel_id="CH-001",
        run_id="RUN-SINGLE",
        sequence_number=1,
        source_timestamp=t0,
        receive_timestamp=t0,
        raw_value=1.0,
        raw_unit="V",
        engineering_value=100.0,
        engineering_unit="kPa",
        canonical_value=100000.0,
        canonical_unit="Pa",
        quality_status=0,
    )

    # Single sample
    with pytest.raises(ValueError, match="Cannot determine physical sampling rate"):
        SignalAnalyzer._prepare_uniform_signal([rec1])

    # Two samples with identical timestamps (zero duration)
    rec2 = rec1.model_copy(update={"sequence_number": 2})
    with pytest.raises(ValueError, match="Cannot determine physical sampling rate"):
        SignalAnalyzer._prepare_uniform_signal([rec1, rec2])
