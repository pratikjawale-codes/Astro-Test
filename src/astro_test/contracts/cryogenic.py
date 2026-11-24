"""Data Contracts for Cryogenic Metrology & Callendar-Van Dusen Engine (Gap 4).

Governing Specifications:
- IEC 60751: Industrial Platinum Resistance Thermometers and Platinum Temperature Sensors
- ASTM E1137 / E1137M: Standard Specification for Industrial Platinum Resistance Thermometers
- NIST ITS-90: International Temperature Scale of 1990
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Operational Readiness Monitoring
"""

from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class RTDModelType(str, Enum):
    """Standard Platinum RTD sensor types."""
    PT100 = "PT100"       # Nominal R0 = 100.00 Ohms at 0°C
    PT1000 = "PT1000"     # Nominal R0 = 1000.00 Ohms at 0°C
    CUSTOM = "CUSTOM"


class CryogenicFluid(str, Enum):
    """Aerospace cryogenic propellants and test fluids with nominal atmospheric boiling points."""
    LOX = "LOX"           # Liquid Oxygen: ~90.19 K (-182.96°C)
    LCH4 = "LCH4"         # Liquid Methane: ~111.66 K (-161.49°C)
    LN2 = "LN2"           # Liquid Nitrogen: ~77.36 K (-195.79°C)
    LH2 = "LH2"           # Liquid Hydrogen: ~20.28 K (-252.87°C)
    CUSTOM = "CUSTOM"


class ChilldownPhase(str, Enum):
    """Feedline cryogenic chilldown thermal states."""
    WARM = "WARM"                     # Above chilldown threshold
    CHILLING = "CHILLING"             # Rapid cooling transient (two-phase boiling, high dT/dt)
    STEADY_LIQUID = "STEADY_LIQUID"   # Stable liquid propellant confirmed (|dT/dt| <= threshold for hold duration)
    SUPERCOOLED = "SUPERCOOLED"       # Significantly below nominal boiling point


class CallendarVanDusenConfig(BaseModel):
    """
    Callendar-Van Dusen polynomial coefficients (IEC 60751 standard curve).
    R(T) = R0 * (1 + A*T + B*T^2 + C*(T - 100)*T^3) for T < 0°C.
    """
    r0_ohms: float = Field(default=100.0, gt=0.0, description="Nominal ice point resistance R0 at 0°C [Ohms]")
    a_coef: float = Field(default=3.9083e-3, description="CVD coefficient A [°C^-1]")
    b_coef: float = Field(default=-5.7750e-7, description="CVD coefficient B [°C^-2]")
    c_coef: float = Field(default=-4.1830e-12, description="CVD cryogenic coefficient C [°C^-4] (active for T < 0°C)")

    model_config = ConfigDict(frozen=True)


class CryoGateCheck(BaseModel):
    """Gate verification check for cryogenic metrology evaluation."""
    gate_id: str = Field(..., description="Gate identifier e.g. G-CRYO-01")
    gate_name: str = Field(..., description="Human-readable gate name")
    passed: bool = Field(..., description="True if gate condition was satisfied")
    detail: str = Field(..., description="Evaluation description or rejection reason")

    model_config = ConfigDict(frozen=True)


class RTDTemperatureResult(BaseModel):
    """Resolved RTD measurement with Callendar-Van Dusen cryogenic conversion."""
    resistance_ohms: float = Field(..., description="Measured RTD resistance [Ohms]")
    temp_celsius: float = Field(..., description="Calculated temperature in degrees Celsius [°C]")
    temp_kelvin: float = Field(..., description="Calculated thermodynamic temperature [K]")
    iterations_used: int = Field(default=0, ge=0, description="Newton-Raphson iterations required for CVD inversion")
    residual_ohms: float = Field(default=0.0, description="Final root-finding resistance residual |R_eval - R_meas|")
    gates: list[CryoGateCheck] = Field(default_factory=list, description="Metrological validity gate checks")
    all_gates_passed: bool = Field(..., description="True if all validity gates passed")

    model_config = ConfigDict(frozen=True)


class ChilldownStatus(BaseModel):
    """Evaluation status of propellant line or chamber cooling jacket chilldown."""
    fluid: CryogenicFluid = Field(..., description="Target cryogenic propellant or test fluid")
    target_boiling_temp_k: float = Field(..., gt=0.0, description="Nominal liquid target temperature [K]")
    current_temp_k: float = Field(..., gt=0.0, description="Instantaneous measured line temperature [K]")
    rate_of_change_k_s: float = Field(..., description="Current cooling rate dT/dt [K/s]")
    phase: ChilldownPhase = Field(..., description="Identified chilldown phase")
    hold_duration_achieved_s: float = Field(default=0.0, ge=0.0, description="Sustained steady-state hold duration [s]")
    required_hold_s: float = Field(default=5.0, gt=0.0, description="Required sustained steady duration [s]")
    chilldown_complete: bool = Field(..., description="True if steady liquid phase is confirmed and ready for test sequence")

    model_config = ConfigDict(frozen=True)
