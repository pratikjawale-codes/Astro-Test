"""Master integration and cross-check test suite for Phase 6: Specialized Propulsion & Structural Testing Engines.

Governing Specifications:
- NASA SP-8000 / NASA SP-194 (Rocket Propulsion & Combustion Instability)
- AIAA S-080 / ASTM E74 (6-DOF Thrust Stands & Hydrostatic Proof/Burst)
- IEC 60751 / ASTM E1137 (Cryogenics & Callendar-Van Dusen)
- ISA-75.01 / ASME OM-2017 (Valve Dynamics & Motional Back-EMF)
- MIL-STD-810H / NASA-HDBK-7005 (GVT & Structural Modal Damping)
- Requirements: GAP-01 through GAP-13
"""

import math
import numpy as np
import pytest

from astro_test.analytics.combustion_instability import CombustionInstabilityEngine
from astro_test.analytics.cryogenic_engine import CryogenicEngine
from astro_test.analytics.hydrostatic_engine import HydrostaticDiagnosticEngine
from astro_test.analytics.modal_gvt_engine import ModalGVTDiagnosticEngine
from astro_test.analytics.rocket_propulsion import RocketPropulsionEngine
from astro_test.analytics.thrust_stand_decoupler import ThrustStandDecoupler
from astro_test.analytics.valve_engine import ValveDiagnosticEngine
from astro_test.contracts.combustion_instability import (
    CombustionInstabilityConfig,
    InstabilityRegime,
)
from astro_test.contracts.cryogenic import (
    ChilldownPhase,
    CryogenicFluid,
    RTDModelType,
)
from astro_test.contracts.hydrostatic import (
    HydrostaticTestConfig,
    HydrostaticTestType,
    HydrostaticTestVerdict,
)
from astro_test.contracts.modal_gvt import (
    FRFEstimatorType,
    GVTMetrologyConfig,
)
from astro_test.contracts.rocket_propulsion import (
    PropellantCombination,
    RocketPropulsionInput,
)
from astro_test.contracts.thrust_stand import (
    ThrustStandCalibrationMatrix,
    ThrustStandCapacity,
)
from astro_test.contracts.valve import (
    ValveActuationDirection,
    ValveHealthStatus,
    ValveMetrologyConfig,
    ValveType,
)


def test_propulsion_performance_cstar_and_stiffness():
    """Verify GAP-01: c*, combustion efficiency, CF, Isp, and 15% injector stiffness gate."""
    # Hot-fire input for LOX/RP-1 rocket engine:
    # Pc = 6.0 MPa, At = 0.010 m^2, Fz = 90,000 N
    # m_ox = 25.0 kg/s, m_fuel = 10.0 kg/s -> Total: 35.0 kg/s, O/F = 2.50
    # P_inj_ox = 7.2 MPa -> Delta P_ox = 1.2 MPa (20.0% Pc >= 15%)
    # P_inj_fuel = 7.5 MPa -> Delta P_fuel = 1.5 MPa (25.0% Pc >= 15%)
    inp = RocketPropulsionInput(
        chamber_pressure_pa=6.0e6,
        throat_area_m2=0.010,
        thrust_n=90000.0,
        m_dot_ox_kg_s=25.0,
        m_dot_fuel_kg_s=10.0,
        p_inj_ox_pa=7.2e6,
        p_inj_fuel_pa=7.5e6,
        propellant_combination=PropellantCombination.LOX_KEROSENE,
    )

    metrics = RocketPropulsionEngine.evaluate(inp)

    # Mass flow & O/F
    assert metrics.total_mass_flow_kg_s == pytest.approx(35.0, rel=1e-5)
    assert metrics.mixture_ratio_of == pytest.approx(2.5, rel=1e-5)

    # Actual characteristic velocity c* = (Pc * At) / m_dot = (6e6 * 0.010) / 35.0 = 1714.2857 m/s
    expected_c_star = 6.0e6 * 0.010 / 35.0
    assert metrics.c_star_actual_m_s == pytest.approx(expected_c_star, rel=1e-4)

    # Theoretical c* for LOX/Kerosene is 1780.0 m/s
    # Efficiency = (1714.2857 / 1780.0) * 100 = 96.308%
    assert metrics.c_star_efficiency_pct == pytest.approx((expected_c_star / 1780.0) * 100.0, rel=1e-4)

    # Thrust coefficient CF = Fz / (Pc * At) = 90000 / (6e6 * 0.010) = 1.50
    assert metrics.thrust_coefficient_cf == pytest.approx(1.50, rel=1e-4)

    # Specific impulse Isp = Fz / (m_dot_total * g0) = 90000 / (35.0 * 9.80665) = 262.211 s
    assert metrics.specific_impulse_s == pytest.approx(90000.0 / (35.0 * 9.80665), rel=1e-4)

    # Injector acoustic stiffness: Delta P / Pc >= 15.0%
    assert metrics.stiffness_ratio_ox_pct == pytest.approx(20.0, rel=1e-3)
    assert metrics.stiffness_ratio_fuel_pct == pytest.approx(25.0, rel=1e-3)
    assert metrics.injector_stiffness_safe is True

    # Physical validity gates
    assert metrics.all_gates_passed is True


def test_combustion_instability_chug_buzz_screech_bands():
    """Verify GAP-02: Spectral energy decomposition into Chug, Buzz, and Screech bands."""
    fs = 20_000.0  # 20 kHz sampling rate
    n_pts = 4096
    t = np.arange(n_pts) / fs

    # Synthetic signal: 100 Hz chug (50 kPa) + 400 Hz buzz (25 kPa) + 2500 Hz screech (100 kPa)
    chug_sig = 50_000.0 * np.sin(2.0 * np.pi * 100.0 * t)
    buzz_sig = 25_000.0 * np.sin(2.0 * np.pi * 400.0 * t)
    screech_sig = 100_000.0 * np.sin(2.0 * np.pi * 2500.0 * t)
    p_prime = chug_sig + buzz_sig + screech_sig

    steady_pc = 6.0e6  # 6.0 MPa
    report = CombustionInstabilityEngine.evaluate_window(
        p_prime_pa=p_prime,
        sampling_rate_hz=fs,
        steady_pc_pa=steady_pc,
    )

    assert report.all_gates_passed is True
    assert report.delta_p_pk_pk_pa > 200_000.0

    # Screech must be identified as dominant resonant frequency
    assert report.dominant_frequency_hz == pytest.approx(2500.0, abs=15.0)

    # Verify decomposition across defined bands
    bands_by_name = {b.band_name: b for b in report.bands}
    assert "CHUG" in bands_by_name
    assert "BUZZ" in bands_by_name
    assert "SCREECH" in bands_by_name

    assert bands_by_name["CHUG"].peak_frequency_hz == pytest.approx(100.0, abs=10.0)
    assert bands_by_name["BUZZ"].peak_frequency_hz == pytest.approx(400.0, abs=15.0)
    assert bands_by_name["SCREECH"].peak_frequency_hz == pytest.approx(2500.0, abs=15.0)


def test_thrust_stand_6dof_decoupling_matrix_inversion():
    """Verify GAP-03: Multi-axis 6x6 decoupling matrix inversion and gimbal vector calculation."""
    # Ideal diagonal sensitivity matrix: N per mV/V for forces, N*m per mV/V for moments
    diag_matrix = np.diag([1000.0, 1000.0, 10000.0, 50.0, 50.0, 50.0]).tolist()
    capacity = ThrustStandCapacity(
        fx_max_n=10000.0,
        fy_max_n=10000.0,
        fz_max_n=100000.0,
        mx_max_nm=1000.0,
        my_max_nm=1000.0,
        mz_max_nm=1000.0,
    )
    cal_matrix = ThrustStandCalibrationMatrix(
        calibration_id="CAL-STAND-6DOF-TEST",
        stand_id="STAND-01",
        load_cell_serial="LC-6AXIS-TEST",
        certificate_id="CERT-NIST-376",
        matrix=diag_matrix,
        nominal_excitation_v=10.0,
        sensitivity_unit="N_per_mV_V",
        capacity=capacity,
    )

    # Raw load cell bridge inputs in Volts (V_exc = 10.0 V):
    # CH3 (Fz): 0.100 V -> S_3 = (0.100 / 10.0) * 1000 = 10.0 mV/V -> Fz = 10000.0 * 10.0 = 100,000 N
    # CH1 (Fx): 0.001 V -> S_1 = (0.001 / 10.0) * 1000 = 0.10 mV/V -> Fx = 1000.0 * 0.10 = 100.0 N
    raw_v = [0.001, 0.0, 0.100, 0.0, 0.0, 0.0]

    decoupled = ThrustStandDecoupler.decouple_instantaneous(
        voltages=raw_v,
        calibration=cal_matrix,
        excitation_v=10.0,
    )

    assert decoupled.all_gates_passed is True
    assert decoupled.fx_lateral_n == pytest.approx(100.0, rel=1e-4)
    assert decoupled.fy_lateral_n == pytest.approx(0.0, abs=1e-6)
    assert decoupled.fz_axial_thrust_n == pytest.approx(100000.0, rel=1e-4)

    # Resultant side force
    assert decoupled.f_side_resultant_n == pytest.approx(100.0, rel=1e-4)

    # Thrust misalignment angle: arctan(F_side / Fz) = arctan(100.0 / 100000.0)
    expected_misalignment_deg = math.degrees(math.atan2(100.0, 100000.0))
    assert decoupled.thrust_misalignment_deg == pytest.approx(expected_misalignment_deg, rel=1e-3)


def test_hydrostatic_proof_and_burst_capture():
    """Verify GAP-04 & GAP-11: Proof dwell leak hold (< 0.05 bar/min) and high-speed burst rupture."""
    # 1. Proof Test verification
    fs = 10.0
    n_samples = 4000
    t = np.arange(n_samples) / fs
    p = np.zeros(n_samples)
    v = np.zeros(n_samples)

    # Ramp up: 0 to 60s -> 5 bar/s to 300 bar
    ramp_mask = (t >= 0.0) & (t < 60.0)
    p[ramp_mask] = 5.0 * t[ramp_mask]
    v[ramp_mask] = 0.0035 * p[ramp_mask]

    # Holding dwell: 60 to 360s (300s duration) with 0.10 bar drop (0.02 bar/min < 0.05 bar/min)
    dwell_mask = (t >= 60.0) & (t < 360.0)
    t_dw = t[dwell_mask] - 60.0
    p[dwell_mask] = 300.0 - (0.10 * (t_dw / 300.0))
    v[dwell_mask] = 0.0035 * p[dwell_mask]

    # Depressurization: 360 to 400s
    vent_mask = t >= 360.0
    decay = np.maximum(0.0, 1.0 - (t[vent_mask] - 360.0) / 40.0)
    p[vent_mask] = 299.9 * decay
    v[vent_mask] = (0.0035 * 300.0 * decay) + 0.02 * (1.0 - decay)

    proof_cfg = HydrostaticTestConfig(
        test_id="HYD-TEST-NOMINAL-01",
        vessel_serial="SN-TEST-COPV-01",
        vessel_type="Type IV Composite",
        test_type=HydrostaticTestType.PROOF_PRESSURE,
        medium="WATER",
        mawp_bar=200.0,
        proof_factor=1.5,
        target_proof_pressure_bar=300.0,
        required_dwell_time_s=300.0,
        max_ramp_rate_bar_s=6.0,
        max_allowable_leak_rate_bar_min=0.05,
        vessel_internal_volume_liters=20.0,
    )

    proof_report = HydrostaticDiagnosticEngine.analyze_proof_test(
        time_s=t,
        pressure_bar=p,
        config=proof_cfg,
        volume_injected_liters=v,
    )

    assert proof_report.verdict == HydrostaticTestVerdict.PROOF_PASSED
    assert proof_report.dwell_metrics is not None
    assert proof_report.dwell_metrics.holding_dwell_met is True
    assert proof_report.dwell_metrics.is_leak_acceptable is True
    assert proof_report.dwell_metrics.leak_rate_bar_min <= 0.05

    # 2. Burst Test verification
    fs_burst = 20.0
    n_burst = 2000
    t_b = np.arange(n_burst) / fs_burst
    p_b = np.zeros(n_burst)

    # Monotonic ramp to 642.5 bar at t = 80s (3.21x MAWP) then sudden drop
    b_ramp = t_b <= 80.0
    p_b[b_ramp] = (642.5 / 80.0) * t_b[b_ramp]
    p_b[t_b > 80.0] = 0.0

    burst_cfg = HydrostaticTestConfig(
        test_id="HYD-BURST-01",
        vessel_serial="SN-BURST-COPV-02",
        vessel_type="Type IV Composite",
        test_type=HydrostaticTestType.BURST_PRESSURE,
        medium="WATER",
        mawp_bar=200.0,
        proof_factor=1.5,
        target_proof_pressure_bar=300.0,
        design_burst_pressure_bar=600.0,
        vessel_internal_volume_liters=20.0,
    )

    burst_report = HydrostaticDiagnosticEngine.analyze_burst_test(
        time_s=t_b,
        pressure_bar=p_b,
        config=burst_cfg,
    )

    assert burst_report.verdict == HydrostaticTestVerdict.BURST_RECORDED_PASSED
    assert burst_report.burst_metrics is not None
    assert burst_report.burst_metrics.peak_burst_pressure_bar == pytest.approx(642.5, rel=1e-2)
    assert burst_report.burst_metrics.burst_ratio_to_mawp == pytest.approx(642.5 / 200.0, rel=1e-2)
    assert burst_report.burst_metrics.is_burst_compliant is True


def test_cryogenic_chilldown_two_phase_and_subcooling():
    """Verify GAP-05: Callendar-Van Dusen solution and LOX thermal chilldown subcooling margin."""
    # 1. IEC 60751 Callendar-Van Dusen PT100 at Liquid Nitrogen (LN2, 77.36 K = -195.79 °C)
    t_ln2_c = -195.79
    r_ln2 = CryogenicEngine.temperature_to_resistance(t_ln2_c, rtd_type=RTDModelType.PT100)
    assert r_ln2 < 100.0

    # Inverse solve: Resistance -> Temperature via Newton-Raphson
    res_t = CryogenicEngine.resistance_to_temperature(r_ln2, rtd_type=RTDModelType.PT100)
    assert res_t.temp_celsius == pytest.approx(t_ln2_c, abs=1e-3)
    assert res_t.temp_kelvin == pytest.approx(77.36, abs=1e-2)
    assert res_t.iterations_used >= 1
    assert res_t.residual_ohms < 1e-5
    assert res_t.all_gates_passed is True

    # 2. Feedline chilldown progression: WARM -> CHILLING -> STEADY_LIQUID
    times = np.linspace(0.0, 25.0, 250)
    t_profile = np.zeros_like(times)
    for i, t in enumerate(times):
        if t < 5.0:
            t_profile[i] = 295.0
        elif t < 15.0:
            t_profile[i] = 295.0 - ((t - 5.0) / 10.0) * (295.0 - 90.2)
        else:
            t_profile[i] = 90.2 + 0.05 * math.sin(t)

    # Chilldown completed phase at steady liquid
    stat_steady = CryogenicEngine.evaluate_chilldown(
        timestamps_s=times,
        temperatures_k=t_profile,
        fluid=CryogenicFluid.LOX,
        allowed_band_k=5.0,
        required_hold_s=5.0,
    )
    assert stat_steady.phase == ChilldownPhase.STEADY_LIQUID
    assert stat_steady.chilldown_complete is True
    assert stat_steady.current_temp_k == pytest.approx(90.2, abs=0.2)


def test_valve_back_emf_cusp_and_transit_timing():
    """Verify GAP-06 & GAP-12: Solenoid current motional back-EMF inflection cusp and timing milestones."""
    fs = 10000.0  # 10 kHz
    n_samples = 1000
    t = np.arange(n_samples) / fs

    t_cmd = 0.020
    t_start = 0.026
    t_end = 0.045

    v_cmd = np.where(t >= t_cmd, 24.0, 0.0)
    i_sol = np.zeros(n_samples)

    for i, ti in enumerate(t):
        if ti < t_cmd:
            i_sol[i] = 0.0
        elif ti < t_start:
            dt = ti - t_cmd
            i_sol[i] = 0.65 * (1.0 - np.exp(-dt / 0.003))
        elif ti < t_end:
            frac = (ti - t_start) / (t_end - t_start)
            i_sol[i] = 0.65 - 0.17 * frac
        else:
            dt_s = ti - t_end
            i_sol[i] = 0.48 + 0.72 * (1.0 - np.exp(-dt_s / 0.010))

    config = ValveMetrologyConfig(
        valve_id="V-MOV-01",
        valve_type=ValveType.DIRECT_SOLENOID,
        direction=ValveActuationDirection.OPENING,
        nominal_voltage_v=24.0,
        nominal_response_time_ms=25.0,
        max_allowable_time_ms=35.0,
    )

    report = ValveDiagnosticEngine.analyze_valve_transient(
        time_s=t,
        command_voltage_v=v_cmd,
        solenoid_current_a=i_sol,
        config=config,
    )

    assert report.health == ValveHealthStatus.HEALTHY_NOMINAL
    assert np.isclose(report.timing.t_cmd_s, 0.020, atol=1e-3)
    assert report.timing.dead_time_ms == pytest.approx(6.0, abs=1.5)
    assert report.timing.travel_time_ms == pytest.approx(19.0, abs=1.5)
    assert report.timing.total_response_time_ms == pytest.approx(25.0, abs=1.5)
    assert report.cusp_features.has_cusp is True


def test_modal_gvt_frf_and_damping_extraction():
    """Verify GAP-07 & GAP-13: Frequency Response Function (FRF H1), natural resonance, and modal damping."""
    fs = 1000.0  # 1 kHz sampling rate
    duration_s = 4.0
    n_samples = int(fs * duration_s)
    t = np.arange(n_samples) / fs

    f_0 = 50.0
    zeta_true = 0.020  # 2.0% damping
    omega_n = 2.0 * np.pi * f_0
    omega_d = omega_n * np.sqrt(1.0 - zeta_true**2)

    # Synthetic modal hammer impulse force at t = 0.2s
    force = np.zeros(n_samples)
    force[200:204] = 400.0
    force += 0.01 * np.random.randn(n_samples)

    # Theoretical damped acceleration response: e^(-zeta*omega_n*t) * sin(omega_d*t)
    accel = np.zeros(n_samples)
    resp_mask = t >= t[200]
    t_rel = t[resp_mask] - t[200]
    accel[resp_mask] = 0.005 * 400.0 * np.exp(-zeta_true * omega_n * t_rel) * np.sin(omega_d * t_rel)
    accel += 0.005 * np.random.randn(n_samples)

    config = GVTMetrologyConfig(
        test_article_id="SDOF-BENCHMARK-01",
        structure_type="SDOF Resonator",
        min_freq_hz=10.0,
        max_freq_hz=100.0,
        fft_window_size=2048,
        overlap_pct=50.0,
        min_coherence_threshold=0.80,
    )

    report = ModalGVTDiagnosticEngine.analyze_gvt_transient(
        time_s=t,
        force_n=force,
        accel_response_g=accel,
        config=config,
    )

    assert len(report.modal_poles) >= 1
    dominant_pole = report.modal_poles[0]
    assert dominant_pole.natural_frequency_hz == pytest.approx(50.0, abs=2.0)
    assert dominant_pole.damping_percentage == pytest.approx(2.0, abs=1.0)
    assert dominant_pole.coherence_at_resonance >= 0.80
    assert report.dominant_frequency_hz == pytest.approx(50.0, abs=2.0)
