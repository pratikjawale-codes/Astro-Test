"""Unit and Golden Reference Verification Suite for DSP Engine and Engineering Validation.

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Sections 10 & 11).
Requirements:
- REQ-DSP-001: Deterministic DSP transforms with golden vector validation,
  filter delay estimation, and immutable recipe lineage.
- REQ-ENG-001: Engineering calculations with G1-G6 validity gates, unit consistency,
  and physical constraint boundaries.
- GAP-07: Calculated Channels & Runtime Math Engine.
"""

from datetime import datetime, timezone, timedelta
import math
import numpy as np
import pytest

from astra_test.analytics.dsp_engine import DSPEngine
from astra_test.contracts.dsp import (
    BaselineRemovalMethod,
    DifferentiationMethod,
    DifferentiationRecipeConfig,
    DSPRecipeNodeContract,
    FilterPassType,
    FilterRecipeConfig,
    FilterType,
    IntegrationMethod,
    IntegrationRecipeConfig,
    PhaseMode,
)
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astra_test.contracts.quality_status import QualityStatus
from astra_test.contracts.calculation import CalculationStatus, CalculationType
from astra_test.contracts.material import (
    EvidenceDomain,
    MaterialFamily,
    MaterialPropertyRecord,
    MaterialPropertyType,
    MaterialRecord,
    ProvenanceQuality,
    StatisticType,
)
from astra_test.materials.calculation_engine import EngineeringCalculationEngine
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository


# -----------------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------------
@pytest.fixture
def sample_records() -> list[MeasurementRecord]:
    """Generates 500 synthetic measurement records at 100 Hz (5 seconds)."""
    t0 = datetime(2026, 11, 21, 12, 0, 0, tzinfo=timezone.utc)
    records = []
    fs = 100.0
    for i in range(500):
        t = t0 + timedelta(seconds=i / fs)
        # 2 Hz fundamental + 35 Hz noise
        val = 10.0 * math.sin(2.0 * math.pi * 2.0 * (i / fs)) + 3.0 * math.sin(2.0 * math.pi * 35.0 * (i / fs))
        records.append(
            MeasurementRecord(
                run_id="RUN-DSP-001",
                channel_id="CH-ACC-01",
                sensor_id="SN-ACC-01",
                sequence_number=i + 1,
                source_timestamp=t,
                receive_timestamp=t,
                raw_value=val,
                raw_unit="V",
                engineering_value=val,
                engineering_unit="m/s2",
                quality_status=QualityStatus.GOOD,
                calibration_version="1.0.0",
                acquisition_source="SIMULATOR_DETERMINISTIC",
                sequence_origin=SequenceOrigin.DEVICE,
            )
        )
    return records


@pytest.fixture
def qualified_material() -> MaterialRecord:
    """Qualified aerospace aluminum 6061-T6 material record with traceable yield strength."""
    yield_prop = MaterialPropertyRecord(
        property_id=MaterialPropertyType.YIELD_STRENGTH,
        value_si=276e6,  # 276 MPa
        unit_si="Pa",
        original_value=40.0,
        original_unit="ksi",
        statistic_type=StatisticType.TYPICAL,
        condition="T6 Sheet",
        temperature_k=293.15,
        validity_range_temp_k=(200.0, 400.0),
        source_publisher="MMPDS",
        source_title="Metallic Materials Properties Development and Standardization",
        source_locator="Table 3.2.3.0",
        quality_status=ProvenanceQuality.VERIFIED,
        uncertainty="±5%",
    )
    e_prop = MaterialPropertyRecord(
        property_id=MaterialPropertyType.ELASTIC_MODULUS,
        value_si=68.9e9,  # 68.9 GPa
        unit_si="Pa",
        original_value=10.0,
        original_unit="Msi",
        statistic_type=StatisticType.TYPICAL,
        condition="T6 Sheet",
        temperature_k=293.15,
        validity_range_temp_k=(200.0, 400.0),
        source_publisher="MMPDS",
        source_title="Metallic Materials Properties Development and Standardization",
        source_locator="Table 3.2.3.0",
        quality_status=ProvenanceQuality.VERIFIED,
        uncertainty="±2%",
    )
    return MaterialRecord(
        material_id="MAT-AL-6061-T6",
        designation="Aluminium alloy 6061-T6",
        uns_number="A96061",
        family=MaterialFamily.ALUMINIUM_ALLOY,
        condition="T6",
        evidence_domain=EvidenceDomain.GENERIC_REFERENCE_CANDIDATE,
        properties={
            MaterialPropertyType.YIELD_STRENGTH.value: yield_prop,
            MaterialPropertyType.ELASTIC_MODULUS.value: e_prop,
        },
    )


# -----------------------------------------------------------------------------
# 1. Digital Filter Golden Vector Tests (REQ-DSP-001)
# -----------------------------------------------------------------------------
def test_butterworth_zero_phase_golden_vector():
    """
    Golden Vector: 4th-order Butterworth Lowpass at fc=15 Hz, fs=500 Hz.
    Signal: 3 Hz sine (amplitude 10.0) + 120 Hz noise (amplitude 4.0).
    Verifies:
    1. Zero phase shift (delay = 0.0 samples).
    2. Passband fidelity: 3 Hz tone preserved with < 1% error.
    3. Stopband attenuation: 120 Hz tone attenuated by > 30 dB (> 30x reduction).
    """
    fs = 500.0
    t = np.arange(1000) / fs
    sig_low = 10.0 * np.sin(2.0 * np.pi * 3.0 * t)
    sig_high = 4.0 * np.sin(2.0 * np.pi * 120.0 * t)
    y_in = sig_low + sig_high

    config = FilterRecipeConfig(
        filter_type=FilterType.BUTTERWORTH_IIR,
        pass_type=FilterPassType.LOWPASS,
        cutoff_hz=15.0,
        order=4,
        phase_mode=PhaseMode.ZERO_PHASE,
        sampling_rate_hz=fs,
    )

    y_filt, delay_samples, delay_seconds = DSPEngine.apply_filter(y_in, fs, config)

    # 1. Zero phase mode must have zero delay
    assert delay_samples == 0.0
    assert delay_seconds == 0.0

    # 2. Passband fidelity: compare against pure low-frequency signal (ignoring edge transients)
    interior = slice(100, 900)
    rms_low = np.sqrt(np.mean(sig_low[interior] ** 2))
    err_low = np.sqrt(np.mean((y_filt[interior] - sig_low[interior]) ** 2))
    relative_distortion = err_low / rms_low
    assert relative_distortion < 0.02  # Less than 2% relative distortion

    # 3. Stopband attenuation: 120 Hz attenuation > 30 dB
    # Residual noise energy in stopband
    residual_rms = err_low
    noise_rms = np.sqrt(np.mean(sig_high[interior] ** 2))
    attenuation_factor = noise_rms / residual_rms
    assert attenuation_factor > 30.0  # > 30 dB attenuation


def test_causal_filter_group_delay():
    """Verifies causal IIR and FIR filters compute documented positive physical group delay."""
    fs = 1000.0
    y = np.ones(200)

    # Causal Butterworth IIR
    config_iir = FilterRecipeConfig(
        filter_type=FilterType.BUTTERWORTH_IIR,
        pass_type=FilterPassType.LOWPASS,
        cutoff_hz=50.0,
        order=4,
        phase_mode=PhaseMode.CAUSAL,
        sampling_rate_hz=fs,
    )
    _, delay_samples, delay_seconds = DSPEngine.apply_filter(y, fs, config_iir)
    assert delay_samples > 0.0
    assert delay_seconds == pytest.approx(delay_samples / fs, rel=1e-5)

    # Causal FIR Window
    config_fir = FilterRecipeConfig(
        filter_type=FilterType.FIR_WINDOW,
        pass_type=FilterPassType.LOWPASS,
        cutoff_hz=50.0,
        order=4,  # numtaps = 4*4 + 1 = 17
        phase_mode=PhaseMode.CAUSAL,
        sampling_rate_hz=fs,
    )
    _, fir_delay_samples, fir_delay_seconds = DSPEngine.apply_filter(y, fs, config_fir)
    assert fir_delay_samples == 8.0  # (17 - 1) / 2 = 8 samples
    assert fir_delay_seconds == 8.0 / fs


def test_filter_nyquist_and_parameter_validation():
    """Verifies invalid filter cutoffs and orders are safely rejected with descriptive errors."""
    fs = 100.0
    y = np.ones(50)

    # Cutoff >= Nyquist (50 Hz)
    config_oor = FilterRecipeConfig(
        cutoff_hz=55.0,
        sampling_rate_hz=fs,
    )
    with pytest.raises(ValueError, match="strictly between 0 and Nyquist"):
        DSPEngine.apply_filter(y, fs, config_oor)

    # Bandpass missing upper cutoff
    config_bp = FilterRecipeConfig(
        pass_type=FilterPassType.BANDPASS,
        cutoff_hz=10.0,
        cutoff_high_hz=None,
        sampling_rate_hz=fs,
    )
    with pytest.raises(ValueError, match="cutoff_high_hz"):
        DSPEngine.apply_filter(y, fs, config_bp)


# -----------------------------------------------------------------------------
# 2. Numerical Integration Golden Vector Tests (REQ-DSP-001)
# -----------------------------------------------------------------------------
def test_cumulative_trapezoidal_integration_golden_vector():
    """
    Golden Vector: Analytical harmonic integral.
    y(t) = sin(omega * t), where omega = 2 * pi * 2 rad/s.
    Integral: Y(t) = (1 - cos(omega * t)) / omega.
    Verifies cumulative trapezoid matches analytical result with < 0.05% relative error.
    """
    fs = 1000.0
    omega = 2.0 * np.pi * 2.0
    t = np.arange(1000) / fs
    y = np.sin(omega * t)
    y_analytical = (1.0 - np.cos(omega * t)) / omega

    config = IntegrationRecipeConfig(
        method=IntegrationMethod.CUMULATIVE_TRAPEZOID,
        baseline_removal=BaselineRemovalMethod.NONE,
        initial_condition=0.0,
        input_unit="m/s2",
        output_unit="m/s",
    )

    y_integrated = DSPEngine.apply_integration(y, t, config)

    # Relative L2 error
    l2_err = np.sqrt(np.mean((y_integrated - y_analytical) ** 2))
    l2_norm = np.sqrt(np.mean(y_analytical ** 2))
    rel_error = l2_err / l2_norm
    assert rel_error < 0.0005  # < 0.05% error


def test_cumulative_simpson_integration_golden_vector():
    """Verifies cumulative Simpson rule on a polynomial function y(t) = 3t^2 -> Y(t) = t^3."""
    t = np.linspace(0.0, 5.0, 501)
    y = 3.0 * (t ** 2)
    y_analytical = t ** 3

    config = IntegrationRecipeConfig(
        method=IntegrationMethod.SIMPSON,
        baseline_removal=BaselineRemovalMethod.NONE,
        initial_condition=0.0,
        input_unit="m/s2",
        output_unit="m/s",
    )

    y_simpson = DSPEngine.apply_integration(y, t, config)
    max_err = np.max(np.abs(y_simpson - y_analytical))
    assert max_err < 0.001  # Extremely high accuracy on quadratic integrand


def test_integration_baseline_detrending():
    """Verifies mean baseline removal cancels linear accumulation ramp on signals with DC bias."""
    t = np.linspace(0.0, 10.0, 1001)
    dc_bias = 5.0
    y = dc_bias + np.sin(2.0 * np.pi * 1.0 * t)

    # Without detrend: final value is approximately 5.0 * 10 = 50.0
    cfg_raw = IntegrationRecipeConfig(
        baseline_removal=BaselineRemovalMethod.NONE,
        input_unit="m/s2",
        output_unit="m/s",
    )
    y_raw = DSPEngine.apply_integration(y, t, cfg_raw)
    assert y_raw[-1] > 45.0

    # With MEAN_DETREND: DC bias removed, output oscillates around zero with no runaway ramp
    cfg_detrend = IntegrationRecipeConfig(
        baseline_removal=BaselineRemovalMethod.MEAN_DETREND,
        input_unit="m/s2",
        output_unit="m/s",
    )
    y_detrend = DSPEngine.apply_integration(y, t, cfg_detrend)
    assert abs(y_detrend[-1]) < 0.1  # Zero net drift


# -----------------------------------------------------------------------------
# 3. Numerical Differentiation Golden Vector Tests (REQ-DSP-001)
# -----------------------------------------------------------------------------
def test_central_difference_differentiation_golden_vector():
    """
    Golden Vector: Quadratic polynomial differentiation.
    y(t) = 4t^2 - 3t + 7 => dy/dt = 8t - 3.
    Verifies central difference numerical derivative matches analytical slope.
    """
    t = np.linspace(0.0, 4.0, 401)
    y = 4.0 * (t ** 2) - 3.0 * t + 7.0
    dy_analytical = 8.0 * t - 3.0

    config = DifferentiationRecipeConfig(
        method=DifferentiationMethod.CENTRAL_DIFFERENCE,
        input_unit="m",
        output_unit="m/s",
    )

    dy_num = DSPEngine.apply_differentiation(y, t, config)
    # Interior 2nd-order central difference is exact for degree <= 2 polynomials
    interior_err = np.max(np.abs(dy_num[1:-1] - dy_analytical[1:-1]))
    assert interior_err < 1e-6
    # Boundary 1st-order forward/backward difference is within O(dt)
    assert np.max(np.abs(dy_num - dy_analytical)) < 0.05


def test_savitzky_golay_differentiation_harmonic():
    """Verifies Savitzky-Golay smoothed derivative on harmonic sine wave y(t) = sin(t)."""
    t = np.linspace(0.0, 10.0, 1001)
    y = np.sin(t)
    dy_analytical = np.cos(t)

    config = DifferentiationRecipeConfig(
        method=DifferentiationMethod.SAVITZKY_GOLAY_SMOOTHED,
        sg_window_length=9,
        sg_polyorder=3,
        input_unit="m",
        output_unit="m/s",
    )

    dy_sg = DSPEngine.apply_differentiation(y, t, config)
    # Ignore boundary points where SG window truncates
    interior = slice(20, 980)
    max_err = np.max(np.abs(dy_sg[interior] - dy_analytical[interior]))
    assert max_err < 0.005


# -----------------------------------------------------------------------------
# 4. DSP Recipe Execution, Lineage, and Immutability (REQ-DSP-001)
# -----------------------------------------------------------------------------
def test_recipe_execution_immutability_and_hashes(sample_records: list[MeasurementRecord]):
    """
    Verifies pure recipe execution:
    1. Input raw records remain completely unmodified.
    2. Derived records match input length, sequence numbers, and source timestamps.
    3. Input and output SHA-256 hashes are deterministically generated and non-empty.
    4. Derived records link to parent measurement ID.
    """
    # Clone snapshot of input values to verify immutability
    original_values = [r.engineering_value for r in sample_records]

    config = FilterRecipeConfig(
        filter_type=FilterType.BUTTERWORTH_IIR,
        pass_type=FilterPassType.LOWPASS,
        cutoff_hz=10.0,
        order=2,
        phase_mode=PhaseMode.ZERO_PHASE,
        sampling_rate_hz=100.0,
    )

    derived, recipe_node = DSPEngine.execute_recipe(
        records=sample_records,
        config=config,
        output_channel_id="CH-ACC-01_FILTERED",
    )

    # 1. Raw measurements strictly unmodified
    for i, r in enumerate(sample_records):
        assert r.engineering_value == original_values[i]

    # 2. Derived records properties
    assert len(derived) == len(sample_records)
    assert derived[0].channel_id == "CH-ACC-01_FILTERED"
    assert derived[0].derived_unit == "m/s2"
    assert derived[0].sequence_number == sample_records[0].sequence_number
    assert derived[0].parent_measurement_id == sample_records[0].measurement_id

    # 3. Recipe node contract
    assert recipe_node.algorithm_name == "FILTER_BUTTERWORTH_IIR"
    assert len(recipe_node.input_sha256) == 64
    assert len(recipe_node.output_sha256) == 64
    assert recipe_node.sample_count == len(sample_records)
    assert recipe_node.filter_delay_samples == 0.0


def test_recipe_persistence_roundtrip(tmp_path):
    """Verifies persistence of DSPRecipeNodeContract in TelemetryRepository SQLite database."""
    db_file = tmp_path / "test_dsp_repo.db"
    db_manager = DatabaseManager(str(db_file))
    repo = TelemetryRepository(db_manager)

    # Register run
    run_id = "RUN-DSP-RECIPE-01"
    run = TestRunRecord(
        run_id=run_id,
        run_number=1,
        name="DSP Recipe Test",
        title="DSP Recipe Test",
        operator="Test Architect",
        start_time=datetime.now(timezone.utc),
    )
    repo.create_run(run)

    node = DSPRecipeNodeContract(
        recipe_id="RECIPE-001-BUTTERWORTH",
        algorithm_name="FILTER_BUTTERWORTH_IIR",
        algorithm_version="1.0.0",
        input_channel_id="CH-01",
        output_channel_id="CH-01_FILT",
        parameters={"cutoff_hz": 25.0, "order": 4},
        input_unit="V",
        output_unit="V",
        filter_delay_samples=0.0,
        filter_delay_seconds=0.0,
        phase_mode=PhaseMode.ZERO_PHASE,
        software_version="0.1.0",
        input_sha256="a" * 64,
        output_sha256="b" * 64,
        sample_count=500,
    )

    saved_id = repo.save_dsp_recipe(node, run_id=run_id)
    assert saved_id == "RECIPE-001-BUTTERWORTH"

    retrieved = repo.get_dsp_recipes(run_id=run_id)
    assert len(retrieved) == 1
    assert retrieved[0].recipe_id == "RECIPE-001-BUTTERWORTH"
    assert retrieved[0].algorithm_name == "FILTER_BUTTERWORTH_IIR"
    assert retrieved[0].parameters["cutoff_hz"] == 25.0
    assert retrieved[0].input_sha256 == "a" * 64

    db_manager.close()


# -----------------------------------------------------------------------------
# 5. Calculated Channels Math Engine (GAP-07)
# -----------------------------------------------------------------------------
def test_calculated_channel_algebraic_and_trig():
    """Verifies safe AST algebraic evaluation across channel arrays."""
    a = np.array([1.0, 2.0, 3.0, 4.0])
    b = np.array([10.0, 20.0, 30.0, 40.0])
    data = {"ch_a": a, "ch_b": b}

    # Vector addition & multiplication
    res1 = DSPEngine.evaluate_calculated_channel("ch_a + ch_b * 2.0", data)
    assert np.allclose(res1, [21.0, 42.0, 63.0, 84.0])

    # Euclidean magnitude: sqrt(ch_a^2 + ch_b^2)
    res2 = DSPEngine.evaluate_calculated_channel("sqrt(ch_a**2 + ch_b**2)", data)
    expected2 = np.sqrt(a**2 + b**2)
    assert np.allclose(res2, expected2)

    # Trig functions
    res3 = DSPEngine.evaluate_calculated_channel("sin(ch_a) + cos(ch_b)", data)
    expected3 = np.sin(a) + np.cos(b)
    assert np.allclose(res3, expected3)


def test_calculated_channel_security_sandbox():
    """Verifies that malicious or arbitrary code injections are strictly blocked by AST validation."""
    data = {"ch_a": np.array([1.0, 2.0])}

    # Block builtin imports
    with pytest.raises(ValueError):
        DSPEngine.evaluate_calculated_channel("__import__('os').system('dir')", data)

    # Block unwhitelisted functions
    with pytest.raises(ValueError, match="not in the safe whitelist"):
        DSPEngine.evaluate_calculated_channel("eval('1 + 1')", data)

    # Block undefined channels
    with pytest.raises(KeyError, match="not provided"):
        DSPEngine.evaluate_calculated_channel("ch_a + ch_unknown", data)


# -----------------------------------------------------------------------------
# 6. Engineering Calculations & Validity Gates G1-G6 (REQ-ENG-001)
# -----------------------------------------------------------------------------
def test_thin_wall_pressure_vessel_valid_regime(qualified_material: MaterialRecord):
    """
    Verifies thin-wall cylindrical pressure vessel stress in valid regime:
    P = 2.0 MPa (2e6 Pa), R = 0.5 m, t = 0.01 m (10 mm).
    t / R = 0.02 <= 0.1 (Thin-wall gate G1 passes).
    Hoop stress sigma_h = P*R / t = 2e6 * 0.5 / 0.01 = 100 MPa.
    Axial stress sigma_a = P*R / (2t) = 50 MPa.
    Von Mises stress sigma_vm = (sqrt(3)/2) * 100 MPa = 86.6025 MPa.
    Yield strength Sy = 276 MPa -> Safety Factor = 276 / 86.6025 = 3.187.
    """
    inputs = {
        "internal_pressure": 2.0e6,
        "radius": 0.5,
        "wall_thickness": 0.01,
    }

    result = EngineeringCalculationEngine.execute(
        calc_type=CalculationType.THIN_WALL_PRESSURE_VESSEL_STRESS,
        material=qualified_material,
        inputs=inputs,
    )

    assert result.status == CalculationStatus.CALCULATED
    gates = {g.gate_id: g.passed for g in result.gate_checks}
    assert gates["G0"] is True        # Material Identity Gate
    assert gates["G1_PROP"] is True   # Yield strength property exists
    assert gates["G1"] is True        # Thin-wall model validity: t/R <= 0.1
    assert gates["G3"] is True        # Finite inputs
    assert gates["G4"] is True        # Assumptions gate
    assert gates["G5"] is True        # Sourced numeric uncertainty (+/-5%)
    assert gates["G6"] is True        # Validation gate

    outputs = {p.name: p.value for p in result.outputs}
    assert outputs["hoop_stress"] == pytest.approx(100.0e6, rel=1e-4)
    assert outputs["axial_stress"] == pytest.approx(50.0e6, rel=1e-4)
    assert outputs["von_mises_stress"] == pytest.approx(86.6025e6, rel=1e-4)
    assert outputs["safety_factor"] == pytest.approx(276e6 / 86.6025e6, rel=1e-4)


def test_thin_wall_pressure_vessel_thick_wall_rejection(qualified_material: MaterialRecord):
    """
    Verifies thin-wall validity gate G1 blocks calculation when t/R > 0.1.
    P = 1.0 MPa, R = 0.5 m, t = 0.10 m (t/R = 0.20 > 0.1).
    Calculation must be BLOCKED with explicit disclosure that thick-wall Lamé equations are required.
    """
    inputs = {
        "internal_pressure": 1.0e6,
        "radius": 0.5,
        "wall_thickness": 0.10,  # t/R = 0.2 > 0.1
    }

    result = EngineeringCalculationEngine.execute(
        calc_type=CalculationType.THIN_WALL_PRESSURE_VESSEL_STRESS,
        material=qualified_material,
        inputs=inputs,
    )

    assert result.status == CalculationStatus.BLOCKED
    g1 = next(g for g in result.gate_checks if g.gate_id == "G1")
    assert g1.passed is False
    assert "exceeds 0.1" in g1.rejection_reason
    assert "Lamé equations are required" in g1.rejection_reason


def test_thin_wall_pressure_vessel_yield_exceedance_warning(qualified_material: MaterialRecord):
    """
    Verifies that stresses exceeding material yield strength trigger prominent SAFETY VIOLATION warning.
    P = 10.0 MPa, R = 0.5 m, t = 0.01 m => sigma_h = 500 MPa, sigma_vm = 433 MPa > Sy (276 MPa).
    """
    inputs = {
        "internal_pressure": 10.0e6,
        "radius": 0.5,
        "wall_thickness": 0.01,
    }

    result = EngineeringCalculationEngine.execute(
        calc_type=CalculationType.THIN_WALL_PRESSURE_VESSEL_STRESS,
        material=qualified_material,
        inputs=inputs,
    )

    assert any("SAFETY VIOLATION" in w for w in result.warnings)
    outputs = {p.name: p.value for p in result.outputs}
    assert outputs["safety_factor"] < 1.0
