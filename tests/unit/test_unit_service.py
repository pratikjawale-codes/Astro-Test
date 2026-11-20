"""Verification tests for UnitService and canonical SI enforcement.

Verifies:
- Unit dimensions and scaling
- Temperature offsets vs delta T intervals
- Canonical SI conversions and validations
"""

import math
import pytest

from astra_test.contracts.unit import (
    CanonicalQuantity,
    PressureReference,
    TemperatureSemantic,
)
from astra_test.services.unit_service import (
    DimensionalityError,
    InvalidUnitError,
    NonFiniteValueError,
    SemanticUnitError,
    UnitService,
)


@pytest.fixture
def u_service() -> UnitService:
    return UnitService()


# ==============================================================================
# T-UNIT-001: Dimensional Integrity & Basic SI Conversions
# ==============================================================================

def test_pressure_conversion_to_canonical_si(u_service: UnitService):
    """Verifies kPa, bar, psi convert accurately to Pa with reference kind preserved."""
    # 100 kPa -> 100,000 Pa
    res = u_service.to_canonical(
        100.0,
        "kPa",
        CanonicalQuantity.PRESSURE,
        pressure_reference=PressureReference.ABSOLUTE,
    )
    assert math.isclose(res.canonical_value, 100000.0, rel_tol=1e-6)
    assert res.canonical_unit == "Pa"
    assert res.pressure_reference == PressureReference.ABSOLUTE

    # 1 bar -> 100,000 Pa
    res_bar = u_service.to_canonical(
        1.0,
        "bar",
        CanonicalQuantity.PRESSURE,
        pressure_reference=PressureReference.GAUGE,
    )
    assert math.isclose(res_bar.canonical_value, 100000.0, rel_tol=1e-5)
    assert res_bar.pressure_reference == PressureReference.GAUGE

    # 14.6959 psi -> ~101325 Pa
    res_psi = u_service.to_canonical(
        14.695948775,
        "psi",
        CanonicalQuantity.PRESSURE,
        pressure_reference=PressureReference.ABSOLUTE,
    )
    assert math.isclose(res_psi.canonical_value, 101325.0, abs_tol=1.0)


def test_pressure_requires_reference_kind(u_service: UnitService):
    """Enforces that pressure conversion fails if pressure_reference is omitted."""
    with pytest.raises(SemanticUnitError, match="must explicitly specify PressureReference"):
        u_service.to_canonical(100.0, "kPa", CanonicalQuantity.PRESSURE, pressure_reference=None)


def test_flow_conversion_to_canonical_si(u_service: UnitService):
    """Verifies volumetric flow rate converts accurately from L/min to m³/s."""
    # 60 L/min == 1 L/s == 0.001 m³/s
    res = u_service.to_canonical(60.0, "L/min", CanonicalQuantity.VOLUMETRIC_FLOW)
    assert math.isclose(res.canonical_value, 0.001, rel_tol=1e-6)
    assert res.canonical_unit == "m³/s"

    # Convert back to display unit
    display_val = u_service.from_canonical(0.001, "L/min", CanonicalQuantity.VOLUMETRIC_FLOW)
    assert math.isclose(display_val, 60.0, rel_tol=1e-6)


def test_acceleration_and_g_conversion(u_service: UnitService):
    """Verifies standard gravity conversion."""
    # 1 g == 9.80665 m/s²
    res = u_service.to_canonical(1.0, "g", CanonicalQuantity.ACCELERATION)
    assert math.isclose(res.canonical_value, 9.80665, rel_tol=1e-5)

    display_g = u_service.from_canonical(9.80665, "g", CanonicalQuantity.ACCELERATION)
    assert math.isclose(display_g, 1.0, rel_tol=1e-5)


# ==============================================================================
# T-UNIT-002: Temperature Offsets vs Temperature Intervals (Delta T)
# ==============================================================================

def test_absolute_temperature_conversion(u_service: UnitService):
    """Verifies offset temperature scales (°C, °F) convert to thermodynamic temperature (K)."""
    # 0 °C == 273.15 K
    res_c0 = u_service.to_canonical(0.0, "°C", CanonicalQuantity.TEMPERATURE)
    assert math.isclose(res_c0.canonical_value, 273.15, abs_tol=1e-4)

    # 100 °C == 373.15 K
    res_c100 = u_service.to_canonical(100.0, "°C", CanonicalQuantity.TEMPERATURE)
    assert math.isclose(res_c100.canonical_value, 373.15, abs_tol=1e-4)

    # 32 °F == 273.15 K
    res_f32 = u_service.to_canonical(32.0, "°F", CanonicalQuantity.TEMPERATURE)
    assert math.isclose(res_f32.canonical_value, 273.15, abs_tol=1e-4)

    # Convert from canonical K back to display °C
    deg_c = u_service.from_canonical(273.15, "°C", CanonicalQuantity.TEMPERATURE)
    assert math.isclose(deg_c, 0.0, abs_tol=1e-4)


def test_temperature_difference_interval_conversion(u_service: UnitService):
    """
    CRITICAL METROLOGY TEST (T-UNIT-002):
    A temperature difference (Delta T) of 10 °C is 10 K, NOT 283.15 K!
    A temperature difference of 18 °F is 10 K (or 10 delta °C).
    """
    # 10 Delta °C -> 10 K
    res_delta_c = u_service.to_canonical(
        10.0,
        "Δ°C",
        CanonicalQuantity.TEMPERATURE_DIFFERENCE,
        temperature_semantic=TemperatureSemantic.INTERVAL,
    )
    assert math.isclose(res_delta_c.canonical_value, 10.0, abs_tol=1e-6)
    assert res_delta_c.canonical_unit == "K"
    assert res_delta_c.temperature_semantic == TemperatureSemantic.INTERVAL

    # 18 Delta °F -> 10 K
    res_delta_f = u_service.to_canonical(
        18.0,
        "°F",
        CanonicalQuantity.TEMPERATURE_DIFFERENCE,
        temperature_semantic=TemperatureSemantic.INTERVAL,
    )
    assert math.isclose(res_delta_f.canonical_value, 10.0, abs_tol=1e-6)

    # Convert 10 K interval to Delta °F -> 18 Delta °F
    disp_delta_f = u_service.from_canonical(
        10.0,
        "°F",
        CanonicalQuantity.TEMPERATURE_DIFFERENCE,
        temperature_semantic=TemperatureSemantic.INTERVAL,
    )
    assert math.isclose(disp_delta_f, 18.0, abs_tol=1e-6)


# ==============================================================================
# Error Handling & Rejection Gates
# ==============================================================================

def test_dimension_incompatibility_rejection(u_service: UnitService):
    """Incompatible dimensions must raise DimensionalityError."""
    # Attempting to convert Pressure (kPa) to Temperature (K)
    with pytest.raises(DimensionalityError):
        u_service.to_canonical(100.0, "kPa", CanonicalQuantity.TEMPERATURE)

    # Attempting to convert Length (m) to Mass (kg)
    with pytest.raises(DimensionalityError):
        u_service.to_canonical(1.5, "m", CanonicalQuantity.MASS)


def test_non_finite_rejection(u_service: UnitService):
    """NaN and Infinity must be strictly rejected from engineering conversion."""
    with pytest.raises(NonFiniteValueError):
        u_service.to_canonical(float("nan"), "kPa", CanonicalQuantity.PRESSURE, pressure_reference="ABSOLUTE")

    with pytest.raises(NonFiniteValueError):
        u_service.to_canonical(float("inf"), "K", CanonicalQuantity.TEMPERATURE)

    with pytest.raises(NonFiniteValueError):
        u_service.to_canonical(float("-inf"), "m/s²", CanonicalQuantity.ACCELERATION)


def test_invalid_unit_string_rejection(u_service: UnitService):
    """Unrecognized unit strings must raise InvalidUnitError."""
    with pytest.raises(InvalidUnitError):
        u_service.to_canonical(50.0, "fabricated_rocket_units", CanonicalQuantity.PRESSURE, pressure_reference="ABSOLUTE")
