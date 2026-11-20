"""Unit contracts and canonical SI definitions for ASTRA-TEST.

Defines:
- Canonical SI unit storage standards
- PressureReference kinds (Absolute, Gauge, Differential)
- TemperatureSemantic kinds (Absolute vs Interval)
- UnitConversionResult and DisplayUnitPreference
"""

from enum import Enum
from typing import ClassVar
from pydantic import BaseModel, ConfigDict, Field


class PressureReference(str, Enum):
    """Pressure reference kinds."""
    ABSOLUTE = "ABSOLUTE"
    GAUGE = "GAUGE"
    DIFFERENTIAL = "DIFFERENTIAL"


class TemperatureSemantic(str, Enum):
    """Semantic distinction for temperature measurements."""
    ABSOLUTE = "ABSOLUTE"
    INTERVAL = "INTERVAL"  # Temperature difference (Delta T)


class CanonicalQuantity(str, Enum):
    """Canonical physical engineering quantities."""
    LENGTH = "length"
    AREA = "area"
    VOLUME = "volume"
    MASS = "mass"
    TIME = "time"
    TEMPERATURE = "temperature"
    TEMPERATURE_DIFFERENCE = "temperature_difference"
    PRESSURE = "pressure"
    FORCE = "force"
    STRESS = "stress"
    ENERGY = "energy"
    POWER = "power"
    MASS_FLOW = "mass_flow"
    VOLUMETRIC_FLOW = "volumetric_flow"
    VOLTAGE = "voltage"
    CURRENT = "current"
    FREQUENCY = "frequency"
    ACCELERATION = "acceleration"
    STRAIN = "strain"
    ANGLE = "angle"


# Canonical SI storage units mapping: Quantity -> SI Unit Code
CANONICAL_SI_UNITS: dict[CanonicalQuantity, str] = {
    CanonicalQuantity.LENGTH: "m",
    CanonicalQuantity.AREA: "m²",
    CanonicalQuantity.VOLUME: "m³",
    CanonicalQuantity.MASS: "kg",
    CanonicalQuantity.TIME: "s",
    CanonicalQuantity.TEMPERATURE: "K",
    CanonicalQuantity.TEMPERATURE_DIFFERENCE: "K",
    CanonicalQuantity.PRESSURE: "Pa",
    CanonicalQuantity.FORCE: "N",
    CanonicalQuantity.STRESS: "Pa",
    CanonicalQuantity.ENERGY: "J",
    CanonicalQuantity.POWER: "W",
    CanonicalQuantity.MASS_FLOW: "kg/s",
    CanonicalQuantity.VOLUMETRIC_FLOW: "m³/s",
    CanonicalQuantity.VOLTAGE: "V",
    CanonicalQuantity.CURRENT: "A",
    CanonicalQuantity.FREQUENCY: "Hz",
    CanonicalQuantity.ACCELERATION: "m/s²",
    CanonicalQuantity.STRAIN: "dimensionless",
    CanonicalQuantity.ANGLE: "rad",
}


class UnitConversionResult(BaseModel):
    """Result of a dimensional conversion operation."""
    model_config = ConfigDict(frozen=True)

    original_value: float = Field(..., description="Original input numeric value")
    original_unit: str = Field(..., description="Original unit expression")
    canonical_value: float = Field(..., description="Value converted to canonical SI unit")
    canonical_unit: str = Field(..., description="Canonical SI unit identifier")
    quantity: CanonicalQuantity = Field(..., description="Physical engineering quantity")
    pressure_reference: PressureReference | None = Field(default=None, description="Required for pressure measurements")
    temperature_semantic: TemperatureSemantic | None = Field(default=None, description="Required for temperature measurements")


class DisplayUnitPreference(BaseModel):
    """User display unit preferences per dimension (presentation-only)."""
    model_config = ConfigDict(frozen=True)

    pressure_unit: str = Field(default="kPa", description="Display unit for pressure (e.g. 'kPa', 'bar', 'psi')")
    temperature_unit: str = Field(default="°C", description="Display unit for temperature (e.g. '°C', 'K', '°F')")
    flow_unit: str = Field(default="L/min", description="Display unit for flow rate (e.g. 'L/min', 'kg/s')")
    acceleration_unit: str = Field(default="m/s²", description="Display unit for acceleration (e.g. 'm/s²', 'g')")
    length_unit: str = Field(default="mm", description="Display unit for length (e.g. 'mm', 'm', 'in')")
    stress_unit: str = Field(default="MPa", description="Display unit for stress/modulus (e.g. 'MPa', 'GPa')")
