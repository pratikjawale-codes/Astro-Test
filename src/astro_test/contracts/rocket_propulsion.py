"""Data Contracts for Rocket Propulsion Performance Engine (Gap 1).

Governing Domain: Liquid Rocket Engine Test Stand Telemetry & Metrology.
Formulations conform to NASA SP-8000 series, Sutton & Biblarz Rocket Propulsion Elements.
"""

from enum import Enum
from typing import Annotated, Optional
from pydantic import BaseModel, ConfigDict, Field


class PropellantCombination(str, Enum):
    """Standard aerospace liquid propellant combinations with nominal theoretical reference values."""
    LOX_KEROSENE = "LOX_KEROSENE"       # Semi-cryo (e.g. LOX/RP-1, LOX/Isrosene)
    LOX_METHANE = "LOX_METHANE"         # Methalox (LOX/LCH4)
    LOX_HYDROGEN = "LOX_HYDROGEN"       # Hydrolox (LOX/LH2)
    HYPERGOLIC = "HYPERGOLIC"           # e.g. UDMH/N2O4, MMH/MON-3
    CUSTOM = "CUSTOM"


class PropulsionGateCheck(BaseModel):
    """Individual verification gate check for propulsion equations."""
    gate_id: str = Field(..., description="Gate identifier e.g. G-PROP-01")
    gate_name: str = Field(..., description="Human-readable gate name")
    passed: bool = Field(..., description="True if gate condition was satisfied")
    detail: str = Field(..., description="Evaluation description or rejection reason")

    model_config = ConfigDict(frozen=True)


class RocketPropulsionInput(BaseModel):
    """Raw physical telemetry inputs for instantaneous rocket performance calculations."""
    chamber_pressure_pa: float = Field(..., gt=0.0, description="Static chamber pressure Pc [Pa]")
    throat_area_m2: float = Field(..., gt=0.0, description="Nozzle throat cross-sectional area At [m²]")
    thrust_n: float = Field(..., ge=0.0, description="Axial thrust force Fz [N]")
    m_dot_ox_kg_s: float = Field(..., gt=0.0, description="Oxidizer mass flow rate [kg/s]")
    m_dot_fuel_kg_s: float = Field(..., gt=0.0, description="Fuel mass flow rate [kg/s]")
    p_inj_ox_pa: Optional[float] = Field(None, gt=0.0, description="Oxidizer injector manifold pressure [Pa]")
    p_inj_fuel_pa: Optional[float] = Field(None, gt=0.0, description="Fuel injector manifold pressure [Pa]")
    c_star_theoretical_m_s: Optional[float] = Field(None, gt=0.0, description="Theoretical c* [m/s] from thermochemical equilibrium")
    propellant_combination: PropellantCombination = Field(
        default=PropellantCombination.LOX_KEROSENE,
        description="Propellant combination profile"
    )

    model_config = ConfigDict(frozen=True)


class RocketPropulsionMetrics(BaseModel):
    """Calculated rocket performance metrics with physical validity evaluation."""
    # Core Figures of Merit
    total_mass_flow_kg_s: float = Field(..., description="Total propellant mass flow rate m_dot_total [kg/s]")
    mixture_ratio_of: float = Field(..., description="Oxidizer-to-fuel mass mixture ratio O/F")
    c_star_actual_m_s: float = Field(..., description="Actual characteristic velocity c* [m/s]")
    c_star_efficiency_pct: Optional[float] = Field(None, description="Combustion efficiency eta_c* [%]")
    thrust_coefficient_cf: float = Field(..., description="Dimensionless thrust coefficient C_F")
    specific_impulse_s: float = Field(..., description="Specific impulse Isp [s] (g0 = 9.80665 m/s²)")
    effective_exhaust_velocity_m_s: float = Field(..., description="Effective exhaust velocity c = Isp * g0 [m/s]")

    # Injector Hydraulics & Acoustic Stiffness
    delta_p_ox_pa: Optional[float] = Field(None, description="Oxidizer injector pressure drop [Pa]")
    delta_p_fuel_pa: Optional[float] = Field(None, description="Fuel injector pressure drop [Pa]")
    stiffness_ratio_ox_pct: Optional[float] = Field(None, description="Oxidizer injector stiffness (delta_P_ox / Pc) * 100 [%]")
    stiffness_ratio_fuel_pct: Optional[float] = Field(None, description="Fuel injector stiffness (delta_P_fuel / Pc) * 100 [%]")
    injector_stiffness_safe: Optional[bool] = Field(None, description="True if both stiffness ratios >= 15.0% threshold")

    # Quality and Validation Gates
    gates: list[PropulsionGateCheck] = Field(default_factory=list, description="Verification gate audit results")
    all_gates_passed: bool = Field(..., description="True if all physical validity gates passed")

    model_config = ConfigDict(frozen=True)
