"""Contracts and schemas for turbine flowmeter metrology and mass flow totalization.

Governing Standards & References:
- ISO 2715: Liquid hydrocarbons — Volumetric measurement by turbine meter systems.
- ISO 5167 & ASME MFC-4M: Measurement of fluid flow in closed conduits using turbine flowmeters.
- NASA SP-8000 Series / Space Shuttle Main Engine (SSME) flowmeter calibration standards.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from pydantic import BaseModel, Field

from astro_test.contracts.calculation import CalculationGateCheck


class FlowRegime(str, Enum):
    """Operational regime of the turbine flowmeter."""
    ZERO = "ZERO"
    STALL_SUBLINEAR = "STALL_SUBLINEAR"
    LINEAR_NOMINAL = "LINEAR_NOMINAL"
    OVERSPEED_WARNING = "OVERSPEED_WARNING"


class FlowmeterCalibrationPoint(BaseModel):
    """Single empirical calibration point linking output frequency to K-factor."""
    frequency_hz: float = Field(..., ge=0.0, description="Calibrated output frequency in Hz")
    k_factor_pulses_per_liter: float = Field(..., gt=0.0, description="Meter factor K in pulses per liter")


class TurbineFlowmeterConfig(BaseModel):
    """Configuration and calibration profile for an axial or helical turbine flowmeter."""
    meter_id: str = Field(..., description="Unique flowmeter identifier, e.g. FM-LOX-FEED-01")
    fluid_name: str = Field(default="RP-1", description="Working fluid name, e.g. LOX, RP-1, LCH4, Water")
    nominal_k_factor: float = Field(..., gt=0.0, description="Nominal meter factor in pulses/liter")
    calibration_points: list[FlowmeterCalibrationPoint] = Field(
        default_factory=list,
        description="Piecewise calibration points sorted by ascending frequency"
    )
    calibration_polynomial: list[float] | None = Field(
        default=None,
        description="Polynomial coefficients [a0, a1, a2, ...] where K(f) = a0 + a1*f + a2*f^2 + ..."
    )
    min_linear_frequency_hz: float = Field(default=10.0, ge=0.0, description="Lower linear threshold cutoff")
    max_linear_frequency_hz: float = Field(default=3500.0, gt=0.0, description="Upper linear frequency limit")
    zero_cutoff_hz: float = Field(default=1.0, ge=0.0, description="Frequency below which flow is forced to 0.0")
    reference_density_kg_m3: float = Field(default=810.0, gt=0.0, description="Reference fluid density in kg/m^3")


class InstantaneousFlowResult(BaseModel):
    """Calculated instantaneous flowrate point."""
    timestamp_s: float
    frequency_hz: float
    k_factor: float
    volumetric_flow_lps: float = Field(..., description="Volumetric flow rate in liters per second (L/s)")
    volumetric_flow_m3_s: float = Field(..., description="Volumetric flow rate in cubic meters per second (m^3/s)")
    mass_flow_rate_kg_s: float = Field(..., description="Mass flow rate in kg/s")
    regime: FlowRegime
    gate_checks: list[CalculationGateCheck] = Field(default_factory=list)
    is_valid: bool = True


class TurbineFlowReport(BaseModel):
    """Comprehensive test burn flow totalization and metrology report."""
    meter_id: str
    fluid_name: str
    sample_count: int
    duration_seconds: float
    total_volume_liters: float = Field(..., description="Trapezoidal integrated total volume in Liters")
    total_mass_kg: float = Field(..., description="Trapezoidal integrated total propellant mass in kg")
    peak_volumetric_flow_lps: float
    mean_volumetric_flow_lps: float
    peak_mass_flow_kg_s: float
    mean_mass_flow_kg_s: float
    overspeed_samples: int = 0
    stall_samples: int = 0
    gate_checks: list[CalculationGateCheck] = Field(default_factory=list)
    is_valid: bool = True
    generated_at_utc: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
