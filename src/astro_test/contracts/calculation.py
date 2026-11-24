"""Engineering calculation contracts, readiness gates and validation models.

Defines:
- Calculation input/output contracts
- Numerical verification gates (G0-G6)
- Engineering calculation catalogue
- Status, warning, and blocking policies
"""

from enum import Enum
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

from astro_test.contracts.material import MaterialPropertyType


class CalculationType(str, Enum):
    """The 11 preliminary engineering calculation modules."""
    MASS_FROM_DENSITY_VOLUME = "mass_from_density_volume"
    LINEAR_THERMAL_EXPANSION = "linear_thermal_expansion"
    VOLUMETRIC_THERMAL_EXPANSION = "volumetric_thermal_expansion"
    STEADY_CONDUCTION_1D = "steady_conduction_1d"
    THERMAL_ENERGY = "thermal_energy"
    ELASTIC_AXIAL_STRESS_STRAIN = "elastic_axial_stress_strain"
    IDEAL_CONSTRAINED_THERMAL_STRESS = "ideal_constrained_thermal_stress"
    THERMAL_RESISTANCE = "thermal_resistance"
    SAFETY_FACTOR = "safety_factor"
    FATIGUE_ASSESSMENT = "fatigue_assessment"
    THIN_WALL_PRESSURE_VESSEL_STRESS = "thin_wall_pressure_vessel_stress"


class CalculationStatus(str, Enum):
    """Readiness and execution statuses for engineering calculations."""
    READY = "READY"
    CALCULATED = "CALCULATED"
    CALCULATED_WITH_ASSUMPTIONS = "CALCULATED_WITH_ASSUMPTIONS"
    BLOCKED = "BLOCKED"
    WARNING = "WARNING"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    OUTSIDE_VALIDITY_RANGE = "OUTSIDE_VALIDITY_RANGE"
    REFERENCE_ONLY = "REFERENCE_ONLY"
    CONFLICT_REVIEW_REQUIRED = "CONFLICT_REVIEW_REQUIRED"


class CalculationGateCheck(BaseModel):
    """Verification gate status (G0-G6)."""
    gate_id: str = Field(..., description="G0 (Identity), G1 (Property), G2 (Domain), G3 (Inputs), G4 (Assumptions), G5 (Uncertainty), G6 (Validation)")
    gate_name: str = Field(..., description="Name of verification gate check")
    passed: bool = Field(..., description="True if gate criteria met")
    rejection_reason: str | None = Field(default=None, description="Disclosed blocking reason if failed")


class CalculationInputParam(BaseModel):
    """Named input parameter with unit and value."""
    model_config = ConfigDict(frozen=True)

    name: str = Field(..., description="Parameter name (e.g. 'initial_length', 'temperature_change')")
    value: float = Field(..., description="Numerical magnitude")
    unit: str = Field(..., description="Physical unit expression")
    canonical_value: float = Field(..., description="Value converted to canonical SI")
    canonical_unit: str = Field(..., description="Canonical SI unit code")


class CalculationOutputParam(BaseModel):
    """Named output result with unit and value."""
    model_config = ConfigDict(frozen=True)

    name: str = Field(..., description="Output variable name (e.g. 'delta_length', 'stress')")
    value: float = Field(..., description="Result in canonical SI unit")
    unit: str = Field(..., description="Canonical SI unit code")
    display_value: float | None = Field(default=None, description="Result in user display unit")
    display_unit: str | None = Field(default=None, description="User display unit code")
    uncertainty_estimate: float | None = Field(default=None, description="Numerical uncertainty if evaluated")


class CalculationResult(BaseModel):
    """
    Complete calculation execution result and provenance manifest.
    """
    model_config = ConfigDict(frozen=True)

    calculation_id: CalculationType = Field(..., description="Formula identifier")
    formula_version: str = Field(default="1.0.0", description="Semantic version of formula contract")
    status: CalculationStatus = Field(..., description="CALCULATED, BLOCKED, etc.")
    material_id_used: str | None = Field(default=None, description="Material record ID if material-dependent")
    property_ids_used: list[str] = Field(default_factory=list, description="Exact property record IDs consumed")
    gate_checks: list[CalculationGateCheck] = Field(default_factory=list, description="Status of all G0-G6 gates")
    inputs: list[CalculationInputParam] = Field(default_factory=list, description="Snapshot of input parameters")
    outputs: list[CalculationOutputParam] = Field(default_factory=list, description="Output results (empty if BLOCKED)")
    assumptions: list[str] = Field(default_factory=list, description="Visible boundary and physical idealizations")
    warnings: list[str] = Field(default_factory=list, description="Actionable engineering caveats")
    disclaimer: str = Field(
        default="PRELIMINARY ENGINEERING ESTIMATE ONLY — NOT CERTIFIED FOR FLIGHT HARDWARE, SAFETY INTERLOCK, OR DESIGN SIGN-OFF",
        description="Mandatory legal and safety disclaimer"
    )
