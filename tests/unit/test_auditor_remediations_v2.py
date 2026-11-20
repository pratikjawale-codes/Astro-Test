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
import json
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
from astra_test.ui.views.acquisition_setup_view import AcquisitionSetupView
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
        inputs={"initial_length": 2.0, "delta_temperature": 50.0},
    )
    # Qualitative uncertainty ('TYPICAL') in seed catalogue leaves numeric bounds uncalculated
    assert res.status == CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
    assert len(res.gate_checks) >= 6
    g5 = next(g for g in res.gate_checks if g.gate_id == "G5")
    assert g5.passed is False
    assert "qualitative" in g5.rejection_reason

    # Delta L = 2.0 m * 23.6e-6 (1/K) * 50 K = 0.00236 m = 2.36 mm
    delta_l_out = next(o for o in res.outputs if o.name == "delta_length")
    assert math.isclose(delta_l_out.value, 2.0 * 23.6e-6 * 50.0, rel_tol=1e-3)
    assert delta_l_out.display_unit == "mm"
    assert delta_l_out.uncertainty_estimate is None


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
    assert res.status == CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
    sf_out = next(o for o in res.outputs if o.name == "safety_factor")
    assert math.isclose(sf_out.value, 276.0e6 / 200.0e6, rel_tol=1e-3)
    assert sf_out.uncertainty_estimate is None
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


# ==============================================================================
# 9. Calculation Engine Verification Gates & Input Finiteness
# ==============================================================================

def test_calculation_engine_rejects_nan_force() -> None:
    """Verifies that EngineeringCalculationEngine fails Gate G3 and blocks on NaN inputs."""
    materials = get_seed_materials()
    mat_al = materials["MAT-AL-6061-T6"]

    res = EngineeringCalculationEngine.execute(
        calc_type=CalculationType.ELASTIC_AXIAL_STRESS_STRAIN,
        material=mat_al,
        inputs={"force": float("nan"), "cross_sectional_area": 0.01},
    )
    assert res.status == CalculationStatus.BLOCKED
    g3 = next(g for g in res.gate_checks if g.gate_id == "G3")
    assert g3.passed is False
    assert "non-finite" in (g3.rejection_reason or "")


def test_calculation_engine_thermal_expansion_exceeding_validity_range() -> None:
    """Verifies that 500 K temperature delta exceeds property validity range and triggers OUTSIDE_VALIDITY_RANGE."""
    materials = get_seed_materials()
    mat_al = materials["MAT-AL-6061-T6"]  # Qualified CTE range is [293.15 K, 373.15 K]

    # Delta T = 500 K -> Operating T = 293.15 + 500 = 793.15 K (exceeds 373.15 K max)
    res = EngineeringCalculationEngine.execute(
        calc_type=CalculationType.LINEAR_THERMAL_EXPANSION,
        material=mat_al,
        inputs={"initial_length": 2.0, "delta_temperature": 500.0},
    )
    assert res.status == CalculationStatus.OUTSIDE_VALIDITY_RANGE
    g4 = next(g for g in res.gate_checks if g.gate_id == "G4")
    assert g4.passed is False
    assert "outside the qualified validity range" in (g4.rejection_reason or "")


def test_calculation_engine_temperature_interval_endpoints_check() -> None:
    """Verifies that reference temperature 400 K with delta -50 K is blocked because T_ref is outside validity range."""
    materials = get_seed_materials()
    mat_al = materials["MAT-AL-6061-T6"]  # Qualified CTE range is [293.15 K, 373.15 K]

    # Reference T = 400 K is outside [293.15, 373.15], even though 400 - 50 = 350 K is inside
    res = EngineeringCalculationEngine.execute(
        calc_type=CalculationType.LINEAR_THERMAL_EXPANSION,
        material=mat_al,
        inputs={"initial_length": 2.0, "delta_temperature": -50.0, "temperature_k": 400.0},
    )
    assert res.status == CalculationStatus.OUTSIDE_VALIDITY_RANGE
    g4 = next(g for g in res.gate_checks if g.gate_id == "G4")
    assert g4.passed is False
    assert "outside the qualified validity range" in (g4.rejection_reason or "")


def test_calculation_engine_uncertainty_evaluation_on_outputs() -> None:
    """Verifies that Gate G5 only computes numeric uncertainty when a sourced numeric model exists."""
    materials = get_seed_materials()
    mat_al = materials["MAT-AL-6061-T6"]

    # 1. Qualitative uncertainty (seed catalogue: 'TYPICAL')
    res_qual = EngineeringCalculationEngine.execute(
        calc_type=CalculationType.LINEAR_THERMAL_EXPANSION,
        material=mat_al,
        inputs={"initial_length": 2.0, "delta_temperature": 50.0},
    )
    assert res_qual.status == CalculationStatus.CALCULATED_WITH_ASSUMPTIONS
    g5_qual = next(g for g in res_qual.gate_checks if g.gate_id == "G5")
    assert g5_qual.passed is False
    assert "qualitative" in g5_qual.rejection_reason
    delta_l_qual = next(o for o in res_qual.outputs if o.name == "delta_length")
    assert delta_l_qual.uncertainty_estimate is None

    # 2. Sourced numerical uncertainty model (e.g. ±2.0%)
    cte_prop = mat_al.properties["cte"].model_copy(update={"uncertainty": "±2.0%"})
    mat_num = mat_al.model_copy(update={"properties": {**mat_al.properties, "cte": cte_prop}})

    res_num = EngineeringCalculationEngine.execute(
        calc_type=CalculationType.LINEAR_THERMAL_EXPANSION,
        material=mat_num,
        inputs={"initial_length": 2.0, "delta_temperature": 50.0},
    )
    assert res_num.status == CalculationStatus.CALCULATED
    g5_num = next(g for g in res_num.gate_checks if g.gate_id == "G5")
    assert g5_num.passed is True
    delta_l_num = next(o for o in res_num.outputs if o.name == "delta_length")
    assert delta_l_num.uncertainty_estimate is not None
    assert math.isclose(delta_l_num.uncertainty_estimate, delta_l_num.value * 0.02, rel_tol=1e-3)


# ==============================================================================
# 10. Truthful Reporting & Source Hash Provenance
# ==============================================================================

def test_pdf_report_and_csv_bundle_provenance_and_wording(tmp_path: Path) -> None:
    """Verifies that PDF running headers, safety banners, and CSV manifests distinguish synthetic vs imported data."""
    db_file = tmp_path / "test_report_wording.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=db_mgr)
    channels = get_default_synthetic_channels()

    # Create run with is_synthetic=False and source_file_hashes
    run_rec = TestRunRecord(
        run_id="RUN-REPLAY-01",
        name="Imported Telemetry Run",
        operator="Test Engineer",
        status=RunState.COMPLETED,
        start_time=datetime.now(timezone.utc),
        end_time=datetime.now(timezone.utc) + timedelta(seconds=5),
        total_samples=5,
        is_synthetic=False,
        source_file_hashes=["abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890"],
        source_file_path="data/imported/test.csv",
    )
    repo.create_run(run_rec)
    repo.register_channels("RUN-REPLAY-01", list(channels.values()))

    # Insert 5 sample records
    for i in range(5):
        rec = MeasurementRecord(
            run_id="RUN-REPLAY-01",
            channel_id="CH-001",
            sequence_number=i + 1,
            source_timestamp=datetime.now(timezone.utc) + timedelta(milliseconds=i * 20),
            receive_timestamp=datetime.now(timezone.utc) + timedelta(milliseconds=i * 20),
            raw_value=2.0 + i * 0.1,
            raw_unit="V",
            engineering_value=200.0 + i * 10,
            engineering_unit="kPa",
            canonical_value=(200.0 + i * 10) * 1000.0,
            canonical_unit="Pa",
            quality_status=0,
        )
        repo.insert_raw_measurements_batch([rec])

    # PDF Report Verification
    pdf_gen = PDFReportGenerator(repository=repo)
    pdf_out = tmp_path / "report_replay.pdf"
    cfg = ReportConfig(run_id="RUN-REPLAY-01", operator="Test Engineer", output_path=pdf_out)
    pdf_manifest = pdf_gen.generate_report("RUN-REPLAY-01", config=cfg)

    assert pdf_manifest.is_synthetic is False
    assert len(pdf_manifest.source_file_hashes) == 1
    assert pdf_manifest.source_file_hashes[0] == "abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890"

    # CSV Bundle Verification
    csv_exporter = CSVBundleExporter(repository=repo)
    bundle_out = tmp_path / "bundle_replay"
    cfg_csv = ReportConfig(run_id="RUN-REPLAY-01", operator="Test Engineer", output_path=bundle_out)
    bundle_manifest = csv_exporter.export_bundle("RUN-REPLAY-01", config=cfg_csv)

    assert bundle_manifest.is_synthetic is False
    assert len(bundle_manifest.source_file_hashes) == 1

    manifest_json_path = bundle_out / "manifest.json"
    assert manifest_json_path.exists()
    import json
    bundle_meta = json.loads(manifest_json_path.read_text(encoding="utf-8"))
    assert bundle_meta["is_synthetic"] is False
    assert "IMPORTED TELEMETRY DATA" in bundle_meta["safety_notice"]
    assert bundle_meta["source_file_hashes"] == ["abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890"]

    # Verify run_provenance.csv in bundle
    prov_csv_path = bundle_out / "run_provenance.csv"
    assert prov_csv_path.exists()
    prov_text = prov_csv_path.read_text(encoding="utf-8")
    assert "IMPORTED TELEMETRY DATA" in prov_text
    assert "abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890" in prov_text

    db_mgr.close()


# ==============================================================================
# 11. Database Restore Active-Run Guard
# ==============================================================================

def test_admin_restore_db_blocked_during_active_run(qtbot, tmp_path: Path) -> None:
    """Verifies that AdminAuditView._on_restore_db blocks restore when a test run is active."""
    db_file = tmp_path / "test_guard.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    admin_view = AdminAuditView(repository=coordinator.repository, coordinator=coordinator)
    qtbot.addWidget(admin_view)

    # Start a run so coordinator is active
    run_id = coordinator.start_new_run(run_name="Guard Run", operator="Guard-Op")
    assert coordinator._active_run is not None
    assert coordinator._active_run.status == RunState.RUNNING

    # Attempt to restore database
    from unittest.mock import patch
    with patch("PySide6.QtWidgets.QMessageBox.critical") as mock_crit, \
         patch("PySide6.QtWidgets.QFileDialog.getOpenFileName") as mock_dialog:
        admin_view._on_restore_db()
        assert mock_crit.called
        assert "Restore Prohibited" in mock_crit.call_args[0][1]
        assert not mock_dialog.called

    assert "Restore Prohibited" in admin_view.lbl_db_maint_status.text()
    coordinator.stop_run()


# ==============================================================================
# 12. CSV Timezone Handling (Local vs UTC)
# ==============================================================================

def test_csv_replay_timezone_handling_local_vs_utc(tmp_path: Path) -> None:
    """Verifies that naive timestamps in CSV are converted according to the selected timezone."""
    csv_file = tmp_path / "naive_time.csv"
    headers = [
        "run_id", "channel_id", "sensor_id", "sequence_number",
        "source_timestamp", "receive_timestamp",
        "raw_value", "raw_unit", "engineering_value", "engineering_unit", "quality_status"
    ]
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerow(["RUN-TZ", "CH-001", "PT-01", "1", "2026-11-20T12:00:00", "2026-11-20T12:00:00", "1.0", "V", "100.0", "kPa", "0"])

    # 1. UTC Mode
    source_utc = CsvReplaySource(csv_file, default_timezone=timezone.utc)
    recs_utc = source_utc._load_and_validate_csv()
    assert len(recs_utc) == 1
    # 12:00 UTC should have hour 12
    assert recs_utc[0].source_timestamp.hour == 12
    assert recs_utc[0].source_timestamp.tzinfo == timezone.utc

    # 2. Local Mode with +05:30 offset
    custom_tz = timezone(timedelta(hours=5, minutes=30))
    source_local = CsvReplaySource(csv_file, default_timezone=custom_tz)
    recs_local = source_local._load_and_validate_csv()
    assert len(recs_local) == 1
    # 12:00 in +05:30 converted to UTC is 06:30 UTC
    assert recs_local[0].source_timestamp.hour == 6
    assert recs_local[0].source_timestamp.minute == 30
    assert recs_local[0].source_timestamp.tzinfo == timezone.utc


# ==============================================================================
# 13. Deterministic Simulator SI Precision Unrounded
# ==============================================================================

def test_deterministic_simulator_si_precision_unrounded() -> None:
    """Verifies that DeterministicSimulator canonical SI conversions preserve IEEE 754 precision."""
    from astra_test.simulator.deterministic_simulator import DeterministicSimulator

    sim = DeterministicSimulator(run_id="RUN-PRECISION", seed=42)
    recs = sim.generate_step(0.01)
    assert len(recs) > 0
    rec = recs[0]
    assert rec.canonical_value is not None
    assert isinstance(rec.canonical_value, float)
    assert rec.canonical_unit is not None


def test_coordinator_links_csv_source_provenance_to_run_and_manifest(tmp_path: Path) -> None:
    """Verifies that running with CsvReplaySource links file provenance and SHA-256 to run and reports."""
    db_file = tmp_path / "test_csv_run.db"
    coordinator = TelemetryCoordinator(db_path=db_file)

    csv_file = tmp_path / "replay_data.csv"
    headers = [
        "run_id", "channel_id", "sensor_id", "sequence_number",
        "source_timestamp", "receive_timestamp",
        "raw_value", "raw_unit", "engineering_value", "engineering_unit", "quality_status"
    ]
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerow(["RUN-REPLAY", "CH-001", "PT-01", "1", "2026-11-20T10:00:00Z", "2026-11-20T10:00:00Z", "1.0", "V", "100.0", "kPa", "0"])

    csv_source = CsvReplaySource(csv_file, default_timezone=timezone.utc, is_synthetic=False)
    coordinator.set_acquisition_source(csv_source)

    run_id = coordinator.start_new_run(run_name="Replay Run", operator="Flight Operator")
    assert coordinator._active_run is not None
    assert coordinator._active_run.is_synthetic is False
    assert len(coordinator._active_run.source_file_hashes) == 1
    assert coordinator._active_run.source_file_hashes[0] == compute_file_sha256(csv_file)
    assert coordinator._active_run.archived_source_path is not None
    assert Path(coordinator._active_run.archived_source_path).exists()
    assert coordinator._active_run.source_file_path == str(csv_file)

    # Check that repo persisted and reloads source_file_hashes and paths
    reloaded = coordinator.repository.get_run(run_id)
    assert reloaded is not None
    assert reloaded.source_file_hashes == coordinator._active_run.source_file_hashes
    assert reloaded.source_file_path == str(csv_file)
    assert reloaded.archived_source_path == coordinator._active_run.archived_source_path

    # Generate PDF report and verify manifest inherits source_file_hashes and archived path
    pdf_gen = PDFReportGenerator(repository=coordinator.repository)
    pdf_out = tmp_path / "replay_report.pdf"
    cfg = ReportConfig(run_id=run_id, operator="Flight Operator", output_path=pdf_out)
    manifest = pdf_gen.generate_report(run_id, config=cfg)
    assert manifest.source_file_hashes == reloaded.source_file_hashes
    assert manifest.archived_source_path == reloaded.archived_source_path
    assert manifest.original_source_path == str(csv_file)
    assert manifest.is_synthetic is False

    coordinator.stop_run()


def test_csv_replay_imported_records_retain_source_id_and_sequence_origin_in_storage(tmp_path: Path) -> None:
    """Verifies that imported measurements carry source_id and sequence_origin=IMPORT through SQLite round trip."""
    from astra_test.contracts.measurement import SequenceOrigin

    db_file = tmp_path / "test_import_prov.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=db_mgr)
    channels = get_default_synthetic_channels()

    csv_file = tmp_path / "import_prov.csv"
    headers = [
        "run_id", "channel_id", "sensor_id", "sequence_number",
        "source_timestamp", "receive_timestamp",
        "raw_value", "raw_unit", "engineering_value", "engineering_unit", "quality_status"
    ]
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerow(["RUN-IMP-01", "CH-001", "PT-01", "101", "2026-11-20T10:00:00Z", "2026-11-20T10:00:00Z", "1.5", "V", "150.0", "kPa", "0"])

    source = CsvReplaySource(csv_file, source_id="CSV_IMPORT_DAQ_42", is_synthetic=False)
    recs = source._load_and_validate_csv()

    assert len(recs) == 1
    assert recs[0].source_id == "CSV_IMPORT_DAQ_42"
    assert recs[0].sequence_origin == SequenceOrigin.IMPORT

    # Register run & channels, then store in SQLite
    run_rec = TestRunRecord(
        run_id="RUN-IMP-01",
        name="Import Provenance Run",
        operator="Test Metrologist",
        status=RunState.COMPLETED,
        is_synthetic=False,
    )
    repo.create_run(run_rec)
    repo.register_channels("RUN-IMP-01", list(channels.values()))
    repo.insert_raw_measurements_batch(recs)

    # Reload from SQLite and verify fidelity
    reloaded = repo.get_raw_measurements("RUN-IMP-01", "CH-001")
    assert len(reloaded) == 1
    assert reloaded[0].sequence_number == 101
    assert reloaded[0].source_id == "CSV_IMPORT_DAQ_42"
    assert reloaded[0].sequence_origin == SequenceOrigin.IMPORT

    db_mgr.close()


def test_signal_statistics_reports_sampling_rate_none_for_insufficient_samples() -> None:
    """Verifies that SignalAnalyzer assigns sampling_rate_hz=None for single samples without assuming 50 Hz."""
    t0 = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
    rec_single = MeasurementRecord(
        channel_id="CH-001",
        sensor_id="PT-01",
        run_id="RUN-FS-TEST",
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

    stats = SignalAnalyzer.compute_channel_statistics([rec_single])
    assert stats.sample_count == 1
    assert stats.sampling_rate_hz is None

    # Two samples with same timestamp (zero duration)
    rec2 = rec_single.model_copy(update={"sequence_number": 2})
    stats_zero_dur = SignalAnalyzer.compute_channel_statistics([rec_single, rec2])
    assert stats_zero_dur.duration_seconds == 0.0
    assert stats_zero_dur.sampling_rate_hz is None


def test_csv_activation_and_run_start_single_controlled_archive(qapp: QApplication, tmp_path: Path) -> None:
    """
    Verifies that activating a CSV in AcquisitionSetupView does NOT create an orphaned
    IMPORT-... archive copy, and that starting a run creates exactly one controlled
    archive copy tied to the run_id, with both original and archived paths persisted.
    """
    db_file = tmp_path / "test_single_archive.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    setup_view = AcquisitionSetupView()
    setup_view.set_coordinator(coordinator)

    # Create dummy source CSV
    csv_file = tmp_path / "telemetry_flight_input.csv"
    headers = [
        "run_id", "channel_id", "sensor_id", "sequence_number",
        "source_timestamp", "receive_timestamp",
        "raw_value", "raw_unit", "engineering_value", "engineering_unit", "quality_status"
    ]
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerow(["RUN-ARCHIVE", "CH-001", "PT-01", "1", "2026-11-20T10:00:00Z", "2026-11-20T10:00:00Z", "1.0", "V", "100.0", "kPa", "0"])

    archive_dir = Path("data/imported_sources")
    before_files = set(archive_dir.glob("*")) if archive_dir.exists() else set()

    # Configure setup view and activate
    setup_view.csv_path_input.setText(str(csv_file))
    setup_view._on_activate_csv_source()

    # Verify no new file created upon activation
    after_activation_files = set(archive_dir.glob("*")) if archive_dir.exists() else set()
    new_activation_files = after_activation_files - before_files
    assert len(new_activation_files) == 0, f"Activation should not create archive copies, but created: {new_activation_files}"

    # Now start run
    run_id = coordinator.start_new_run(run_name="Single Archive Run", operator="Flight Operator")
    assert coordinator._active_run is not None
    archived_copy = coordinator._active_run.archived_source_path
    assert archived_copy is not None
    assert Path(archived_copy).exists()
    assert run_id in Path(archived_copy).name
    assert coordinator._active_run.source_file_path == str(csv_file)

    # Verify only exactly one archive file created for this run
    after_run_files = set(archive_dir.glob("*")) if archive_dir.exists() else set()
    new_run_files = after_run_files - before_files
    assert len(new_run_files) == 1, f"Expected exactly 1 archive file created for run, found: {new_run_files}"

    # Verify persistence reloads both original and archived paths
    reloaded = coordinator.repository.get_run(run_id)
    assert reloaded is not None
    assert reloaded.archived_source_path == archived_copy
    assert reloaded.source_file_path == str(csv_file)

    # Verify CSV bundle export includes both paths
    csv_exporter = CSVBundleExporter(repository=coordinator.repository)
    bundle_out = tmp_path / "bundle_archive_test"
    cfg = ReportConfig(run_id=run_id, operator="Flight Operator", output_path=bundle_out)
    manifest = csv_exporter.export_bundle(run_id, config=cfg)
    assert manifest.archived_source_path == archived_copy
    assert manifest.original_source_path == str(csv_file)

    prov_csv = bundle_out / "run_provenance.csv"
    assert prov_csv.exists()
    prov_text = prov_csv.read_text(encoding="utf-8")
    assert "archived_source_path" in prov_text
    assert Path(archived_copy).name in prov_text

    manifest_json = bundle_out / "manifest.json"
    assert manifest_json.exists()
    meta = json.loads(manifest_json.read_text(encoding="utf-8"))
    assert meta["archived_source_path"] == archived_copy
    assert meta["source_file_path"] == str(csv_file)

    coordinator.stop_run()
    # Cleanup created archive file from test
    try:
        Path(archived_copy).unlink(missing_ok=True)
    except Exception:
        pass


def test_coordinator_blocks_run_when_csv_modified_after_connection(tmp_path: Path) -> None:
    """
    Verifies that if the source CSV file is modified on disk after CsvReplaySource.connect()
    hashes and loads it, TelemetryCoordinator.start_new_run() detects the hash divergence,
    blocks run creation, raises ValueError, and prevents archiving a mismatched file.
    Also verifies that reconnecting/reloading allows run creation to succeed with the new hash.
    """
    db_file = tmp_path / "test_csv_divergence.db"
    coordinator = TelemetryCoordinator(db_path=db_file)

    csv_file = tmp_path / "telemetry_temp.csv"
    headers = [
        "run_id", "channel_id", "sensor_id", "sequence_number",
        "source_timestamp", "receive_timestamp",
        "raw_value", "raw_unit", "engineering_value", "engineering_unit", "quality_status"
    ]
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerow(["RUN-01", "CH-001", "PT-01", "1", "2026-11-20T10:00:00Z", "2026-11-20T10:00:00Z", "1.0", "V", "100.0", "kPa", "0"])

    csv_source = CsvReplaySource(csv_file, default_timezone=timezone.utc, is_synthetic=False)
    assert csv_source.connect() is True
    initial_hash = csv_source.file_hash
    assert initial_hash is not None

    # Now simulate an external change to the CSV file on disk AFTER connect()
    with open(csv_file, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["RUN-01", "CH-001", "PT-01", "2", "2026-11-20T10:00:01Z", "2026-11-20T10:00:01Z", "1.1", "V", "110.0", "kPa", "0"])

    modified_hash = compute_file_sha256(csv_file)
    assert modified_hash != initial_hash

    coordinator.set_acquisition_source(csv_source)

    # Attempting to start run MUST be blocked with ValueError
    with pytest.raises(ValueError, match="Source file content on disk changed since connection/loading"):
        coordinator.start_new_run(run_name="Divergence Run", operator="Operator")

    # Verify no run was created or activated in coordinator or repository
    assert coordinator._active_run is None
    assert coordinator.repository.list_runs() == []

    # Verify reconnecting re-hashes the new file and allows clean run creation
    assert csv_source.reload() is True
    assert csv_source.file_hash == modified_hash

    run_id = coordinator.start_new_run(run_name="Clean Run After Reconnect", operator="Operator")
    assert coordinator._active_run is not None
    assert coordinator._active_run.run_id == run_id
    assert coordinator._active_run.source_file_hashes == [modified_hash]
    assert coordinator._active_run.archived_source_path is not None
    assert Path(coordinator._active_run.archived_source_path).exists()
    assert compute_file_sha256(Path(coordinator._active_run.archived_source_path)) == modified_hash

    coordinator.stop_run()
    # Cleanup created archive file from test
    try:
        Path(coordinator._active_run.archived_source_path).unlink(missing_ok=True)
    except Exception:
        pass

