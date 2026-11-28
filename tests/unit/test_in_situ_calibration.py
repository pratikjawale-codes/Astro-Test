"""Comprehensive unit tests for Automated In-Situ Metrology & Sensor Recalibration Assistant.

Governing Standards:
- ISO/IEC 17025:2017 Section 7.6
- Master Specification v2.0, Section 9.2
- SEN-01, SEN-02, SEN-03, SEN-04, REQ-VAL-002, REQ-ENG-001
"""

from datetime import datetime, timezone
import json
from pathlib import Path
import pytest
import numpy as np

from astro_test.metrology.in_situ_calibration import (
    CalibrationAuditLedger,
    CalibrationAuditRecord,
    CalibrationType,
    InSituCalibrationEngine,
    ZeroTareResult,
)
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository


def test_zero_tare_linear_offset_correction():
    """Verify zero-tare calculates exact offset delta to yield physical zero at measured voltage."""
    # Transducer: nominal 0-10V -> 0-1000 kPa (y = 0.0 + 100.0 * V)
    # Transducer has preload / atmospheric shift: at zero physical pressure, V = 0.0150 V (15 mV drift)
    # y_current(0.0150) = 1.50 kPa.
    v_zero = 0.0150
    initial_coeffs = [0.0, 100.0]

    res = InSituCalibrationEngine.zero_tare(
        sensor_id="PT-CHAMBER-01",
        measured_voltage_v=v_zero,
        current_coefficients=initial_coeffs,
        target_zero_val=0.0,
        full_scale_span=1000.0,
        drift_warning_threshold_pct=5.0,
    )

    assert isinstance(res, ZeroTareResult)
    assert res.sensor_id == "PT-CHAMBER-01"
    assert res.measured_zero_voltage_v == 0.0150
    assert res.delta_offset == pytest.approx(-1.50, abs=1e-9)
    assert res.new_coefficients == [-1.50, 100.0]

    # Verify that evaluating new polynomial at v_zero gives exactly 0.0 kPa
    y_new_at_vzero = res.new_coefficients[0] + res.new_coefficients[1] * v_zero
    assert y_new_at_vzero == pytest.approx(0.0, abs=1e-12)

    # Drift is 1.5 kPa / 1000 kPa = 0.15% FS (< 5.0% FS)
    assert res.drift_pct_fs == pytest.approx(0.15, abs=1e-3)
    assert res.is_warning is False
    assert res.status == "NOMINAL"
    assert res.warning_message is None


def test_zero_tare_polynomial_degree_2_and_drift_warning():
    """Verify zero-tare on quadratic transfer function and drift warning on excessive drift."""
    # Quadratic sensor: y = 2.0 + 50.0 * V + 0.5 * V^2 (e.g. cryogenic thermocouple)
    initial_coeffs = [2.0, 50.0, 0.5]
    # Severe zero shift: V_zero = 1.20 V (indicating major mounting stress or leak)
    v_zero = 1.20
    # y_raw(1.20) = 2.0 + 50.0 * 1.20 + 0.5 * 1.44 = 2.0 + 60.0 + 0.72 = 62.72
    # target = 0.0 -> delta = -62.72
    # new c0 = 2.0 - 62.72 = -60.72
    res = InSituCalibrationEngine.zero_tare(
        sensor_id="TC-INJECTOR-99",
        measured_voltage_v=v_zero,
        current_coefficients=initial_coeffs,
        target_zero_val=0.0,
        full_scale_span=500.0,
        drift_warning_threshold_pct=5.0,  # 5% of 500 = 25.0
    )

    assert res.delta_offset == pytest.approx(-62.72, abs=1e-6)
    assert res.new_coefficients[0] == pytest.approx(-60.72, abs=1e-6)
    assert res.new_coefficients[1] == 50.0
    assert res.new_coefficients[2] == 0.5

    # At v_zero, y_new must evaluate to target zero
    y_eval = sum(c * (v_zero ** i) for i, c in enumerate(res.new_coefficients))
    assert y_eval == pytest.approx(0.0, abs=1e-12)

    # Drift is 62.72 / 500.0 = 12.544% FS, which exceeds 5.0% threshold
    assert res.drift_pct_fs == pytest.approx(12.544, abs=1e-2)
    assert res.is_warning is True
    assert res.status == "WARNING_EXCESSIVE_DRIFT"
    assert "exceeds allowable threshold" in res.warning_message


def test_multi_point_polynomial_curve_fit():
    """Verify multi-point polynomial curve generator meets configured goodness-of-fit gates."""
    # 5-point calibration bench data: 0 to 5 V -> 0 to 1000 kPa
    volts = [0.000, 1.250, 2.500, 3.750, 5.000]
    pressures = [0.00, 250.00, 500.00, 750.00, 1000.00]

    res = InSituCalibrationEngine.multi_point_polynomial(
        voltages=volts,
        engineering_values=pressures,
        degree=2,
    )

    assert res.is_valid is True
    assert res.r_squared >= 0.9999
    assert res.rmse_pct_fs <= 0.05
    assert res.max_residual_pct_fs <= 0.10
    assert res.points_count == 5
    assert len(res.coefficients) == 3


def test_audit_ledger_persistence_sha256_and_filtering(tmp_path: Path):
    """Verify cryptographic audit trail persistence, SHA-256 seal, and retrieval."""
    ledger_file = tmp_path / "test_audit_trail.jsonl"
    ledger = CalibrationAuditLedger(ledger_path=ledger_file)

    rec1 = CalibrationAuditRecord(
        audit_id="audit-uuid-001",
        timestamp_utc="2026-11-25T01:00:00Z",
        operator_id="METROLOGY_LEAD_01",
        sensor_id="PT-SYNTH-01",
        channel_id="CH-001",
        calibration_type=CalibrationType.ZERO_TARE.value,
        previous_coefficients=[0.0, 1000.0],
        new_coefficients=[-2.5, 1000.0],
        zero_offset_shift=-2.5,
        raw_voltage_sample=0.0025,
        target_engineering_value=0.0,
        r_squared=1.0,
        rmse_pct_fs=0.25,
        max_residual_pct_fs=0.25,
        iso_17025_compliant=True,
        certificate_id="CAL-ZERO-20261125-001",
        notes="Pre-test zero-tare verified.",
    )

    sha = ledger.append_record(rec1)
    assert len(sha) == 64
    assert rec1.sha256_hash == sha

    # Read back
    records = ledger.get_records()
    assert len(records) == 1
    assert records[0].sensor_id == "PT-SYNTH-01"
    assert records[0].zero_offset_shift == -2.5
    assert records[0].sha256_hash == sha

    # Add second record
    rec2 = CalibrationAuditRecord(
        audit_id="audit-uuid-002",
        timestamp_utc="2026-11-25T01:05:00Z",
        operator_id="METROLOGY_LEAD_01",
        sensor_id="TC-SYNTH-02",
        channel_id="CH-002",
        calibration_type=CalibrationType.MULTI_POINT_POLYNOMIAL.value,
        previous_coefficients=[-200.0, 50.0],
        new_coefficients=[-200.5, 50.1, 0.02],
        zero_offset_shift=-0.5,
        raw_voltage_sample=None,
        target_engineering_value=None,
        r_squared=0.999998,
        rmse_pct_fs=0.015,
        max_residual_pct_fs=0.022,
        iso_17025_compliant=True,
        certificate_id="CAL-POLY-20261125-002",
        notes="3-point thermocouple polynomial fit.",
    )
    ledger.append_record(rec2)

    all_recs = ledger.get_records()
    assert len(all_recs) == 2

    # Filtering by sensor
    pt_recs = ledger.get_records(sensor_id="PT-SYNTH-01")
    assert len(pt_recs) == 1
    assert pt_recs[0].sensor_id == "PT-SYNTH-01"

    # Export JSON
    json_export = tmp_path / "export_audit.json"
    ledger.export_audit_json(json_export)
    assert json_export.exists()
    with open(json_export, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert len(data["records"]) == 2

    # Calibration Record Markdown Generation (Illustrative)
    cert_md = ledger.generate_iso_17025_certificate_markdown(rec2)
    assert "IN-SITU CALIBRATION RECORD (ILLUSTRATIVE" in cert_md
    assert rec2.certificate_id in cert_md
    assert "0.999998" in cert_md
    assert rec2.sha256_hash in cert_md


def test_repository_calibration_commit_integration(tmp_path: Path):
    """Verify InSituCalibrationEngine.commit_recalibration updates SQLite schema and sensor certificates."""
    db_path = tmp_path / "test_metrology.db"
    db_mgr = DatabaseManager(db_path=db_path)
    repo = TelemetryRepository(db_manager=db_mgr)
    repo.seed_synthetic_sensor_calibrations()

    ledger_path = tmp_path / "audit.jsonl"
    ledger = CalibrationAuditLedger(ledger_path)

    audit_rec = CalibrationAuditRecord(
        audit_id="audit-uuid-repo-01",
        timestamp_utc="2026-11-25T01:10:00Z",
        operator_id="METROLOGY_LEAD_01",
        sensor_id="PT-SYNTH-01",
        channel_id=None,
        calibration_type=CalibrationType.ZERO_TARE.value,
        previous_coefficients=[0.0, 1000.0],
        new_coefficients=[-3.25, 1000.0],
        zero_offset_shift=-3.25,
        raw_voltage_sample=0.00325,
        target_engineering_value=0.0,
        r_squared=1.0,
        rmse_pct_fs=0.325,
        max_residual_pct_fs=0.325,
        iso_17025_compliant=True,
        certificate_id="CAL-ZERO-20261125-XYZ99",
        notes="Automated test zero tare commit.",
    )

    sha = InSituCalibrationEngine.commit_recalibration(
        audit_record=audit_rec,
        ledger=ledger,
        repository=repo,
    )

    assert len(sha) == 64

    # Verify SQLite database has updated calibration record
    cals = repo.get_calibration_records(sensor_id="PT-SYNTH-01")
    assert len(cals) >= 1
    newest = cals[-1]
    assert newest["calibration_id"] == "CAL-ZERO-20261125-XYZ99"
    poly_stored = json.loads(newest["polynomial_coefficients_json"])
    assert poly_stored["coefficients"] == [-3.25, 1000.0]

    # Verify sensor table calibration reference was updated
    sensors = repo.get_sensors()
    pt_sensor = next(s for s in sensors if s["sensor_id"] == "PT-SYNTH-01")
    assert pt_sensor["calibration_reference"] == "CAL-ZERO-20261125-XYZ99"


def test_sensor_recalibration_dialog_headless(qapp, tmp_path: Path):
    """Verify SensorRecalibrationDialog launches and operates headlessly without errors."""
    from astro_test.ui.dialogs.sensor_recalibration_dialog import SensorRecalibrationDialog

    db_path = tmp_path / "test_dialog.db"
    db_mgr = DatabaseManager(db_path=db_path)
    repo = TelemetryRepository(db_manager=db_mgr)
    repo.seed_synthetic_sensor_calibrations()

    dlg = SensorRecalibrationDialog(repository=repo)
    assert dlg.combo_sensor.count() >= 4
    assert dlg.tabs.count() == 4

    # Test Tab 1: Zero-tare calculation
    dlg.tabs.setCurrentIndex(0)
    dlg.spin_measured_v.setValue(0.0200)
    dlg._calculate_zero_tare_preview()
    assert dlg._last_zero_tare_result is not None
    assert dlg._last_zero_tare_result.measured_zero_voltage_v == 0.0200

    # Test Tab 2: 5-Point polynomial fit
    dlg.tabs.setCurrentIndex(1)
    dlg._load_5pt_preset()
    assert hasattr(dlg, "_last_poly_result")
    assert dlg._last_poly_result.r_squared >= 0.9999

    # Test Tab 3: Shunt verification
    dlg.tabs.setCurrentIndex(2)
    dlg._verify_shunt()
    assert hasattr(dlg, "_last_shunt_res")
    assert dlg._last_shunt_res.within_tolerance is True

    # Test Tab 4: Audit trail
    dlg.tabs.setCurrentIndex(3)
    dlg._refresh_audit_table()

    dlg.close()
