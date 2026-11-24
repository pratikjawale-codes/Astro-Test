"""Unit tests for Turbine Flowmeter Metrology Engine & Propellant Mass Integrator.

Verifies:
- Linear and polynomial K-factor calibration curve evaluation (ISO 2715 / ASME MFC-4M).
- Piecewise linear interpolation across calibrated frequency points.
- Instantaneous volumetric flow (L/s, m^3/s) and mass flow rate (kg/s).
- Physical flow regimes (ZERO, STALL_SUBLINEAR, LINEAR_NOMINAL, OVERSPEED_WARNING).
- Validity gates G-FLOW-01 (Non-negative frequency), G-FLOW-02 (Density sanity),
  G-FLOW-03 (Linear range), and G-FLOW-04 (Time monotonicity).
- Digital pulse edge reciprocal frequency counter.
- Trapezoidal total volume and propellant mass flow integration over test burns.
"""

import math
import numpy as np
import pytest

from astro_test.analytics.turbine_flow_engine import TurbineFlowEngine
from astro_test.contracts.turbine_flow import (
    FlowRegime,
    FlowmeterCalibrationPoint,
    InstantaneousFlowResult,
    TurbineFlowReport,
    TurbineFlowmeterConfig,
)


@pytest.fixture
def nominal_rp1_meter() -> TurbineFlowmeterConfig:
    """Standard rocket propellant (RP-1) turbine flowmeter configuration."""
    return TurbineFlowmeterConfig(
        meter_id="FM-RP1-MAIN-01",
        fluid_name="RP-1",
        nominal_k_factor=250.0,  # pulses / Liter
        min_linear_frequency_hz=10.0,
        max_linear_frequency_hz=3500.0,
        zero_cutoff_hz=1.0,
        reference_density_kg_m3=810.0,  # kg / m^3
    )


@pytest.fixture
def calibrated_lox_meter() -> TurbineFlowmeterConfig:
    """Precision cryogenic LOX turbine flowmeter with piecewise calibration points."""
    return TurbineFlowmeterConfig(
        meter_id="FM-LOX-MAIN-01",
        fluid_name="LOX",
        nominal_k_factor=100.0,
        calibration_points=[
            FlowmeterCalibrationPoint(frequency_hz=50.0, k_factor_pulses_per_liter=98.0),
            FlowmeterCalibrationPoint(frequency_hz=100.0, k_factor_pulses_per_liter=99.5),
            FlowmeterCalibrationPoint(frequency_hz=500.0, k_factor_pulses_per_liter=100.2),
            FlowmeterCalibrationPoint(frequency_hz=1500.0, k_factor_pulses_per_liter=100.0),
            FlowmeterCalibrationPoint(frequency_hz=3000.0, k_factor_pulses_per_liter=99.2),
        ],
        min_linear_frequency_hz=20.0,
        max_linear_frequency_hz=3200.0,
        zero_cutoff_hz=2.0,
        reference_density_kg_m3=1141.0,  # kg / m^3 at 90 K
    )


# =============================================================================
# 1. K-Factor Calibration & Evaluation Tests
# =============================================================================

def test_nominal_k_factor_fallback(nominal_rp1_meter: TurbineFlowmeterConfig):
    """Verifies nominal K-factor return when no custom polynomial or points are set."""
    engine = TurbineFlowEngine(nominal_rp1_meter)
    assert engine.get_k_factor(500.0) == 250.0
    assert engine.get_k_factor(0.0) == 250.0


def test_piecewise_linear_k_factor_interpolation(calibrated_lox_meter: TurbineFlowmeterConfig):
    """Verifies piecewise linear interpolation between empirical calibration points."""
    engine = TurbineFlowEngine(calibrated_lox_meter)

    # Exact calibration point match
    assert math.isclose(engine.get_k_factor(100.0), 99.5, rel_tol=1e-6)

    # Midpoint interpolation between 50 Hz (98.0) and 100 Hz (99.5) -> 75 Hz: 98.75
    k_75 = engine.get_k_factor(75.0)
    assert math.isclose(k_75, 98.75, rel_tol=1e-5)

    # Interpolation between 500 Hz (100.2) and 1500 Hz (100.0) -> 1000 Hz: 100.1
    k_1000 = engine.get_k_factor(1000.0)
    assert math.isclose(k_1000, 100.1, rel_tol=1e-5)


def test_polynomial_k_factor_evaluation():
    """Verifies K(f) = a0 + a1*f + a2*f^2 polynomial evaluation."""
    cfg = TurbineFlowmeterConfig(
        meter_id="FM-POLY-01",
        fluid_name="LCH4",
        nominal_k_factor=200.0,
        calibration_polynomial=[200.0, 0.05, -0.00001],
        reference_density_kg_m3=422.0,
    )
    engine = TurbineFlowEngine(cfg)

    # At f = 100 Hz: 200 + 0.05*(100) - 0.00001*(100^2) = 200 + 5.0 - 0.1 = 204.9
    k_100 = engine.get_k_factor(100.0)
    assert math.isclose(k_100, 204.9, rel_tol=1e-6)


# =============================================================================
# 2. Instantaneous Flow & Physical Validity Gate Tests
# =============================================================================

def test_nominal_flowrate_and_mass_flow(nominal_rp1_meter: TurbineFlowmeterConfig):
    """
    Verifies nominal instantaneous flow conversion:
    f = 1250 Hz, K = 250 pulses/L -> Q = 5.0 L/s = 0.005 m^3/s.
    m_dot = 810 kg/m^3 * 0.005 m^3/s = 4.05 kg/s.
    """
    engine = TurbineFlowEngine(nominal_rp1_meter)
    res = engine.calculate_instantaneous_flow(frequency_hz=1250.0, timestamp_s=10.0)

    assert res.is_valid is True
    assert res.regime == FlowRegime.LINEAR_NOMINAL
    assert math.isclose(res.volumetric_flow_lps, 5.0, rel_tol=1e-6)
    assert math.isclose(res.volumetric_flow_m3_s, 0.005, rel_tol=1e-6)
    assert math.isclose(res.mass_flow_rate_kg_s, 4.05, rel_tol=1e-6)

    # Check validity gates
    assert all(g.passed for g in res.gate_checks)


def test_zero_cutoff_and_stall_regime(nominal_rp1_meter: TurbineFlowmeterConfig):
    """Verifies that frequencies below zero_cutoff force flow to 0 and sublinear frequencies are flagged."""
    engine = TurbineFlowEngine(nominal_rp1_meter)

    # 1. Below zero cutoff (f = 0.8 Hz <= 1.0 Hz cutoff)
    res_zero = engine.calculate_instantaneous_flow(frequency_hz=0.8)
    assert res_zero.regime == FlowRegime.ZERO
    assert res_zero.volumetric_flow_lps == 0.0
    assert res_zero.mass_flow_rate_kg_s == 0.0

    # 2. Sublinear stall regime (1.0 Hz < f = 5.0 Hz < 10.0 Hz min linear)
    res_stall = engine.calculate_instantaneous_flow(frequency_hz=5.0)
    assert res_stall.regime == FlowRegime.STALL_SUBLINEAR
    assert res_stall.volumetric_flow_lps > 0.0

    # 3. Overspeed warning regime (f = 4000.0 Hz > 3500.0 Hz max linear)
    res_overspeed = engine.calculate_instantaneous_flow(frequency_hz=4000.0)
    assert res_overspeed.regime == FlowRegime.OVERSPEED_WARNING
    gate_03 = next(g for g in res_overspeed.gate_checks if g.gate_id == "G-FLOW-03")
    assert gate_03.passed is False


def test_negative_frequency_rejection(nominal_rp1_meter: TurbineFlowmeterConfig):
    """Verifies Gate G-FLOW-01 rejects negative frequencies."""
    engine = TurbineFlowEngine(nominal_rp1_meter)
    res = engine.calculate_instantaneous_flow(frequency_hz=-15.0)

    assert res.is_valid is False
    assert res.volumetric_flow_lps == 0.0
    assert res.mass_flow_rate_kg_s == 0.0
    gate_01 = next(g for g in res.gate_checks if g.gate_id == "G-FLOW-01")
    assert gate_01.passed is False


def test_density_sanity_fallback(nominal_rp1_meter: TurbineFlowmeterConfig):
    """Verifies Gate G-FLOW-02 falls back to reference density if input density is invalid."""
    engine = TurbineFlowEngine(nominal_rp1_meter)
    # Pass an unphysical density: -50.0 kg/m^3
    res = engine.calculate_instantaneous_flow(frequency_hz=500.0, fluid_density_kg_m3=-50.0)

    gate_02 = next(g for g in res.gate_checks if g.gate_id == "G-FLOW-02")
    assert gate_02.passed is False
    # Volumetric flow is 500/250 = 2.0 L/s = 0.002 m^3/s
    # Mass flow must fall back to reference density (810 kg/m^3 * 0.002 = 1.62 kg/s)
    assert math.isclose(res.mass_flow_rate_kg_s, 1.62, rel_tol=1e-5)


# =============================================================================
# 3. Pulse Edge Reciprocal Frequency Estimation Tests
# =============================================================================

def test_pulse_edge_frequency_estimation():
    """Verifies reciprocal interval counter from discrete digital pulse transition timestamps."""
    # 1,000 Hz signal -> dt = 0.001 s
    timestamps = [i * 0.001 for i in range(101)]  # 100 intervals
    midpoints, freqs = TurbineFlowEngine.estimate_frequency_from_pulse_edges(timestamps)

    assert len(freqs) == 100
    assert len(midpoints) == 100
    assert np.allclose(freqs, 1000.0, rtol=1e-5)
    assert math.isclose(midpoints[0], 0.0005, rel_tol=1e-5)


def test_pulse_edge_empty_or_non_positive_intervals():
    """Verifies graceful handling of non-monotonic or insufficient pulse edges."""
    mid, freq = TurbineFlowEngine.estimate_frequency_from_pulse_edges([0.1])
    assert len(mid) == 0 and len(freq) == 0

    # Non-monotonic or zero interval
    mid2, freq2 = TurbineFlowEngine.estimate_frequency_from_pulse_edges([0.1, 0.1, 0.1])
    assert len(mid2) == 0 and len(freq2) == 0


# =============================================================================
# 4. Burn Profile Flow Totalization & Numerical Integration Tests
# =============================================================================

def test_flow_series_trapezoidal_integration(calibrated_lox_meter: TurbineFlowmeterConfig):
    """
    Simulates a 10-second liquid rocket engine test stand burn:
    - 0 to 2 s: linear ramp-up from 0 to 1000 Hz (K=100.1 pulses/L)
    - 2 to 8 s: steady state at 1000 Hz (Q = 1000/100.1 = 9.99001 L/s)
    - 8 to 10 s: linear ramp-down from 1000 to 0 Hz
    Theoretical volume:
    Area = (Base1 + Base2)/2 * Height = (6.0 + 10.0)/2 * 9.99001 = 79.92008 Liters.
    Total mass for LOX (rho = 1141 kg/m^3):
    Mass = 79.92008 L * 1.141 kg/L = 91.1888 kg.
    """
    engine = TurbineFlowEngine(calibrated_lox_meter)

    # 1001 points across 10 seconds (dt = 0.01 s)
    t = np.linspace(0.0, 10.0, 1001)
    f = np.zeros_like(t)

    ramp_up = (t >= 0.0) & (t < 2.0)
    steady = (t >= 2.0) & (t <= 8.0)
    ramp_down = (t > 8.0) & (t <= 10.0)

    f[ramp_up] = (t[ramp_up] / 2.0) * 1000.0
    f[steady] = 1000.0
    f[ramp_down] = ((10.0 - t[ramp_down]) / 2.0) * 1000.0

    results, report = engine.integrate_flow_series(timestamps_s=t, frequencies_hz=f)

    assert report.is_valid is True
    assert report.meter_id == "FM-LOX-MAIN-01"
    assert report.sample_count == 1001
    assert math.isclose(report.duration_seconds, 10.0, rel_tol=1e-5)

    # Verify integrated total volume and mass within 0.1% of analytical trapezoid
    expected_vol_liters = 79.92
    assert math.isclose(report.total_volume_liters, expected_vol_liters, rel_tol=1e-3)

    expected_mass_kg = expected_vol_liters * 1.141
    assert math.isclose(report.total_mass_kg, expected_mass_kg, rel_tol=1e-3)

    # Verify peak and mean statistics
    assert math.isclose(report.peak_volumetric_flow_lps, 9.99, rel_tol=1e-2)
    assert report.mean_volumetric_flow_lps > 0.0
    assert report.peak_mass_flow_kg_s > 10.0


def test_non_monotonic_time_series_rejection(nominal_rp1_meter: TurbineFlowmeterConfig):
    """Verifies Gate G-FLOW-04 flags non-monotonic timestamps."""
    engine = TurbineFlowEngine(nominal_rp1_meter)

    t = [0.0, 1.0, 0.5, 3.0]  # Non-monotonic jump backward at index 2
    f = [100.0, 200.0, 300.0, 400.0]

    results, report = engine.integrate_flow_series(timestamps_s=t, frequencies_hz=f)

    assert report.is_valid is False
    gate_04 = next(g for g in report.gate_checks if g.gate_id == "G-FLOW-04")
    assert gate_04.passed is False
