"""Unit and integration test suite for Phase 5: Metrology, Calibration & GUM/ISO 17025-Informed Calculations.

Reference Specifications:
- ISO/IEC Guide 98-3:2008 (GUM: Guide to the Expression of Uncertainty in Measurement)
- Informed by ISO/IEC 17025:2017 Section 7.6 (Evaluation of Measurement Uncertainty)
- ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 9.2)
- Requirements: SEN-01, SEN-02, SEN-03, SEN-04, REQ-ENG-001, REQ-DATA-001
"""

from datetime import datetime, timezone
from pathlib import Path
import pytest

from astro_test.contracts.sensor import CalibrationRecordContract
from astro_test.metrology import (
    CalibrationWizardEngine,
    DistributionType,
    GUMUncertaintyEngine,
    SensorCertificateSealer,
    TraceableSensorRecord,
    UncertaintyBudget,
    UncertaintyComponent,
)
from astro_test.services.calibration_service import CalibrationService, CalibrationStatusEnum


def test_sensor_calibration_registry_hardening_and_sha256():
    """Verify cryptographic SHA-256 certificate sealing, validity auditing, and expiration flagging."""
    # 1. Create sealed certificate
    raw_cert_bytes = b"NATIONAL_PHYSICAL_METROLOGY_LAB_CERTIFICATE_SERIAL_99214_PRESSURE_TRANSDUCER"
    contract = SensorCertificateSealer.create_sealed_calibration(
        calibration_id="CAL-KULITE-001",
        sensor_id="PT-CHAMBER-01",
        certificate_id="CERT-NIST-2026-0044",
        issue_date_utc="2026-01-01T00:00:00Z",
        expiry_date_utc="2028-01-01T00:00:00Z",
        polynomial_coefficients=[0.0, 10.0],
        expanded_uncertainty=0.04,
        laboratory_name="National Aerospace Calibration Lab (A2LA Accredited)",
        certificate_content=raw_cert_bytes,
    )

    assert len(contract.certificate_sha256) == 64
    assert contract.coverage_factor_k == 2.0
    assert contract.expanded_uncertainty == 0.04

    # 2. Register with CalibrationService and test audit
    cal_svc = CalibrationService()
    cal_svc.register_calibration(contract)

    # Valid sensor
    audit_valid = cal_svc.audit_sensor("PT-CHAMBER-01", as_of=datetime(2026, 6, 1, tzinfo=timezone.utc))
    assert audit_valid.is_valid is True
    assert audit_valid.status == CalibrationStatusEnum.VALID
    assert audit_valid.certificate_id == "CERT-NIST-2026-0044"

    # Expired sensor
    contract_expired = SensorCertificateSealer.create_sealed_calibration(
        calibration_id="CAL-OLD-002",
        sensor_id="PT-EXPIRED-99",
        certificate_id="CERT-HISTORICAL-2021",
        issue_date_utc="2020-01-01T00:00:00Z",
        expiry_date_utc="2021-01-01T00:00:00Z",
        polynomial_coefficients=[0.0, 10.0],
        expanded_uncertainty=0.08,
        laboratory_name="Legacy Lab",
        certificate_content=b"OLD_CAL_DATA",
    )
    cal_svc.register_calibration(contract_expired)

    audit_expired = cal_svc.audit_sensor("PT-EXPIRED-99", as_of=datetime(2026, 6, 1, tzinfo=timezone.utc))
    assert audit_expired.is_valid is False
    assert audit_expired.status == CalibrationStatusEnum.EXPIRED
    assert "expired" in audit_expired.flag_reason.lower()

    # Missing sensor
    audit_missing = cal_svc.audit_sensor("UNKNOWN-SENSOR-000")
    assert audit_missing.is_valid is False
    assert audit_missing.status == CalibrationStatusEnum.MISSING

    # 3. Fleet Audit
    sensors = [
        TraceableSensorRecord(
            sensor_id="PT-01",
            manufacturer="Kulite",
            model="XT-190",
            serial_number="SN-7712",
            proof_pressure_kpa=15000.0,
            nominal_sensitivity=10.0,
            excitation_volts=10.0,
            certificate_id="CERT-01",
            calibration_date_utc="2026-01-01T00:00:00Z",
            expiry_date_utc="2028-01-01T00:00:00Z",
            certificate_sha256="c" * 64,
        ),
        TraceableSensorRecord(
            sensor_id="PT-02",
            manufacturer="Kulite",
            model="XT-190",
            serial_number="SN-7713",
            proof_pressure_kpa=15000.0,
            nominal_sensitivity=10.0,
            excitation_volts=10.0,
            certificate_id="CERT-02",
            calibration_date_utc="2020-01-01T00:00:00Z",
            expiry_date_utc="2021-01-01T00:00:00Z",  # Expired
            certificate_sha256="d" * 64,
        ),
    ]
    fleet_audit = SensorCertificateSealer.audit_traceable_fleet(sensors, reference_time_utc=datetime(2026, 6, 1, tzinfo=timezone.utc))
    assert fleet_audit["total_sensors"] == 2
    assert fleet_audit["valid_count"] == 1
    assert fleet_audit["expired_count"] == 1
    assert fleet_audit["all_nominal"] is False


def test_two_point_linear_calibration_wizard():
    """Verify in-situ 2-point linear calibration wizard sensitivity and offset calculation."""
    # Test zero point (0.5V = 0.0 bar) and span point (4.5V = 100.0 bar) for 0.5-4.5V pressure transducer
    result = CalibrationWizardEngine.calculate_two_point_linear(
        v_zero=0.5,
        y_zero=0.0,
        v_span=4.5,
        y_span=100.0,
        unit="bar",
    )

    assert result.is_valid is True
    assert result.gain == pytest.approx(25.0, rel=1e-6)  # 100 / (4.5 - 0.5) = 25.0 bar/V
    assert result.offset == pytest.approx(-12.5, rel=1e-6)  # 0.0 - 25.0 * 0.5 = -12.5 bar
    assert result.polynomial_coefficients == [pytest.approx(-12.5), pytest.approx(25.0)]

    # Test error when voltages are identical
    with pytest.raises(ValueError, match="must be distinct"):
        CalibrationWizardEngine.calculate_two_point_linear(1.0, 0.0, 1.0, 100.0)


def test_multi_point_polynomial_calibration_wizard():
    """Verify multi-point least-squares polynomial curve fitting with R^2 >= 0.9999 requirement."""
    # 5-point calibration curve for a cryogenic pressure transducer
    volts = [0.0, 2.5, 5.0, 7.5, 10.0]
    pressures = [0.0, 25.002, 50.005, 75.003, 100.0]

    result = CalibrationWizardEngine.calculate_multi_point_polynomial(
        voltages=volts,
        engineering_values=pressures,
        degree=2,
        r_squared_threshold=0.9999,
    )

    assert result.is_valid is True
    assert result.degree == 2
    assert len(result.coefficients) == 3  # [c0, c1, c2]
    assert result.r_squared >= 0.9999
    assert result.r_squared == pytest.approx(1.0, rel=1e-5)
    assert result.rmse_residual < 0.01
    assert result.points_count == 5
    assert result.full_scale_span == 100.0
    assert result.max_residual_pct_fs <= 0.10
    assert result.rmse_pct_fs <= 0.05
    assert result.rejection_reason is None

    # Test error with insufficient points
    with pytest.raises(ValueError, match="requires at least"):
        CalibrationWizardEngine.calculate_multi_point_polynomial([1.0, 2.0], [10.0, 20.0], degree=2)


def test_multi_point_polynomial_runge_and_residual_rejection():
    """Verify Item 4: Polynomial wizard rejects high boundary residuals / Runge oscillations."""
    # Data with high mid-span / endpoint residual deviation
    volts = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
    pressures = [0.0, 20.0, 42.0, 58.0, 80.0, 100.0]  # Notice non-linear deviation

    # Set strict residual threshold: max residual limit 0.05% FS
    res_strict = CalibrationWizardEngine.calculate_multi_point_polynomial(
        voltages=volts,
        engineering_values=pressures,
        degree=2,
        r_squared_threshold=0.95,  # R^2 passes
        max_residual_pct_threshold=0.05,  # But residual is ~1-2% FS, which should fail!
    )
    assert res_strict.is_valid is False
    assert res_strict.rejection_reason is not None
    assert "Max residual" in res_strict.rejection_reason

    # Test invalid polynomial degree rejection (must be between 1 and 5)
    with pytest.raises(ValueError, match="between 1 and 5"):
        CalibrationWizardEngine.calculate_multi_point_polynomial([0, 1, 2, 3, 4, 5, 6], [0, 1, 2, 3, 4, 5, 6], degree=6)


def test_automated_shunt_calibration_verification_wizard():
    """Verify automated Wheatstone bridge shunt calibration step verification within +/- 0.1% tolerance."""
    # Standard rocket thrust test bench: 350 ohm bridge, GF = 2.0, Rshunt = 100 kOhm across bridge leg
    shunt_res = CalibrationWizardEngine.verify_shunt_calibration(
        nominal_bridge_ohms=350.0,
        gauge_factor=2.0,
        shunt_resistance_ohms=100_000.0,
        bridge_excitation_v=5.0,
        tolerance_pct=0.1,  # +/- 0.1%
    )

    # Theoretical simulated strain: -350 / (2.0 * (350 + 100000)) * 1e6 = -1743.896 microstrain
    assert shunt_res.theoretical_simulated_strain_ue == pytest.approx(-1743.896, rel=1e-4)
    assert shunt_res.measured_simulated_strain_ue == pytest.approx(-1743.896, rel=1e-4)
    assert shunt_res.within_tolerance is True
    assert shunt_res.relative_error_pct <= 0.1
    assert shunt_res.calibration_status == "ACCREDITED_NOMINAL"

    # Test out-of-tolerance failure (e.g. damaged strain gauge with high lead unbalance)
    bad_shunt = CalibrationWizardEngine.verify_shunt_calibration(
        nominal_bridge_ohms=350.0,
        gauge_factor=2.0,
        shunt_resistance_ohms=100_000.0,
        bridge_excitation_v=5.0,
        pre_shunt_voltage_v=0.0,
        shunt_active_voltage_v=-0.005,  # Deliberately skewed step voltage
        tolerance_pct=0.1,
    )
    assert bad_shunt.within_tolerance is False
    assert bad_shunt.relative_error_pct > 0.1
    assert bad_shunt.calibration_status == "OUT_OF_TOLERANCE_REJECTED"


def test_gum_iso17025_combined_uncertainty_budget():
    """Verify ISO/IEC 17025 / GUM combined uncertainty budget calculation and Welch-Satterthwaite."""
    # Rocket combustion chamber pressure: nominal 5,000 kPa (50 bar), 10,000 kPa full scale
    budget = GUMUncertaintyEngine.calculate_pressure_transducer_budget(
        nominal_pressure_kpa=5000.0,
        full_scale_kpa=10000.0,
        non_linearity_pct_fs=0.10,
        hysteresis_pct_fs=0.05,
        thermal_shift_pct_fs=0.15,
        adc_bits=24,
        adc_noise_floor_rms_mv=1.2,
        cal_lab_uncertainty_pct=0.05,
    )

    assert budget.nominal_value == 5000.0
    assert budget.unit == "kPa"
    assert len(budget.components) == 5

    # Combined standard uncertainty u_c
    uc = budget.combined_standard_uncertainty
    assert uc > 0.0
    assert uc < 20.0  # Typically around 10-12 kPa for 100 bar transducer

    # Coverage factor k=2 gives expanded uncertainty U_95
    u95 = budget.expanded_uncertainty
    assert u95 == pytest.approx(2.0 * uc, rel=1e-6)
    assert budget.coverage_factor_k == 2.0

    # Effective degrees of freedom
    nu_eff = budget.effective_degrees_of_freedom
    assert nu_eff > 10.0

    # Relative expanded uncertainty
    rel_pct = budget.relative_expanded_uncertainty_pct
    assert rel_pct < 1.0  # Less than 1% expanded uncertainty at 50% FS

    # ISO 17025 Certificate Table Generation
    table = budget.generate_iso17025_table()
    assert len(table) == 5
    total_variance_pct = sum(row["variance_percentage"] for row in table)
    assert total_variance_pct == pytest.approx(100.0, rel=1e-2)

    # Check divisors match GUM distributions
    for row in table:
        if row["distribution"] == "RECTANGULAR":
            assert row["divisor"] == pytest.approx(1.7321, rel=1e-3)
        elif row["distribution"] == "NORMAL":
            assert row["divisor"] == pytest.approx(1.0, rel=1e-3)


def test_thrust_strain_gauge_uncertainty_budget():
    """Verify axial rocket thrust load cell uncertainty budget."""
    budget = GUMUncertaintyEngine.calculate_thrust_strain_gauge_budget(
        nominal_thrust_kn=35.0,
        full_scale_kn=50.0,
        gauge_factor_tolerance_pct=0.5,
        bridge_non_linearity_pct_fs=0.1,
        shunt_calibration_residual_pct=0.08,
        lead_wire_resistance_error_pct=0.05,
    )

    assert budget.nominal_value == 35.0
    assert budget.unit == "kN"
    assert len(budget.components) == 4

    uc = budget.combined_standard_uncertainty
    u95 = budget.expanded_uncertainty
    assert u95 == pytest.approx(2.0 * uc, rel=1e-6)
    assert u95 > 0.0
    assert u95 < 0.5  # Less than 0.5 kN on a 50 kN load cell (< 1%)

    table = budget.generate_iso17025_table()
    assert len(table) == 4
    total_pct = sum(row["variance_percentage"] for row in table)
    assert total_pct == pytest.approx(100.0, rel=1e-2)
