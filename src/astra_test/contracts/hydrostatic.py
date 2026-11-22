"""Data Contracts for Hydrostatic Proof & Burst Testing Engine (Gap 11).

Governing Specifications:
- ASME Boiler and Pressure Vessel Code (BPVC), Section VIII, Division 1 & Division 2
- ISO 11439 / ISO 19881 (Gas Cylinders & High-Pressure Hydrogen/Helium Vessels)
- CGA C-1 (Methods for Pressure Testing Compressed Gas Cylinders)
- ASTM E1003 (Standard Practice for Hydrostatic Leak Testing)
- NASA-STD-5001 / AIAA S-080 (Structural Design & Test Factors of Safety for Space Flight Hardware)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class HydrostaticTestType(str, Enum):
    """Classification of hydrostatic/pneumatic pressure vessel test."""
    PROOF_PRESSURE = "PROOF_PRESSURE"        # Non-destructive proof hold (1.25x - 1.5x MAWP)
    BURST_PRESSURE = "BURST_PRESSURE"        # Destructive ramp to structural failure
    LEAK_CHECK = "LEAK_CHECK"                # Constant-pressure leak rate evaluation
    CYCLIC_FATIGUE = "CYCLIC_FATIGUE"        # Repeated pressure cycling


class HydrostaticTestPhase(str, Enum):
    """Instantaneous operational phase of hydrostatic testing."""
    IDLE = "IDLE"                            # Pre-test atmospheric baseline
    PRESSURIZING = "PRESSURIZING"            # Ramping toward target pressure
    HOLD_DWELL = "HOLD_DWELL"                # Stabilized dwell hold at test pressure
    LEAK_EVALUATION = "LEAK_EVALUATION"      # Measuring pressure decay during dwell
    DEPRESSURIZING = "DEPRESSURIZING"        # Controlled venting back to atmospheric
    BURST_RAMP = "BURST_RAMP"                # Monotonic ramp leading to rupture
    BURST_RUPTURE = "BURST_RUPTURE"          # High-speed rupture event
    COMPLETED = "COMPLETED"                  # Test sequence finished


class HydrostaticTestVerdict(str, Enum):
    """Formal qualification verdict following hydrostatic analysis."""
    PROOF_PASSED = "PROOF_PASSED"                        # Reached proof pressure, satisfied dwell & leak limits
    PROOF_FAILED_LEAK = "PROOF_FAILED_LEAK"              # Excessive pressure drop during dwell
    PROOF_FAILED_OVERPRESSURE = "PROOF_FAILED_OVERPRESSURE" # Pressure exceeded safe envelope
    PROOF_FAILED_PLASTIC_YIELD = "PROOF_FAILED_PLASTIC_YIELD" # Permanent plastic deformation exceeded limit
    BURST_RECORDED_PASSED = "BURST_RECORDED_PASSED"      # Rupture occurred at or above design burst pressure
    BURST_PREMATURE_FAILED = "BURST_PREMATURE_FAILED"    # Rupture occurred below design burst pressure
    IN_PROGRESS = "IN_PROGRESS"                          # Test underway or incomplete


class HydrostaticTestConfig(BaseModel):
    """Configuration and acceptance criteria for a hydrostatic/burst test run."""
    test_id: str = Field(..., description="Unique test run identifier (e.g. HYD-COPV-001)")
    vessel_serial: str = Field(..., description="Pressure vessel serial number or heat lot")
    vessel_type: str = Field(default="COPV", description="Vessel construction (COPV, Metallic, Feedline)")
    test_type: HydrostaticTestType = Field(default=HydrostaticTestType.PROOF_PRESSURE)
    medium: str = Field(default="WATER", description="Pressurization medium (WATER, OIL, GN2, GHE)")
    mawp_bar: float = Field(..., gt=0.0, description="Maximum Allowable Working Pressure [bar]")
    proof_factor: float = Field(default=1.5, gt=1.0, description="Proof factor: P_proof = MAWP * proof_factor")
    target_proof_pressure_bar: float = Field(..., gt=0.0, description="Target proof pressure [bar]")
    required_dwell_time_s: float = Field(default=300.0, ge=10.0, description="Required dwell holding duration [s]")
    max_ramp_rate_bar_s: float = Field(default=5.0, gt=0.0, description="Maximum allowable pressurization rate [bar/s]")
    max_allowable_leak_rate_bar_min: float = Field(default=0.05, ge=0.0, description="Max allowable pressure decay [bar/min]")
    design_burst_pressure_bar: Optional[float] = Field(default=None, gt=0.0, description="Minimum design burst pressure [bar]")
    vessel_internal_volume_liters: float = Field(default=20.0, gt=0.0, description="Internal volume [L]")

    model_config = ConfigDict(frozen=True)

    @field_validator("target_proof_pressure_bar")
    @classmethod
    def validate_target_pressure(cls, v: float, info) -> float:
        mawp = info.data.get("mawp_bar")
        if mawp is not None and v < mawp:
            raise ValueError(f"Target proof pressure ({v} bar) must be greater than or equal to MAWP ({mawp} bar).")
        return v


class ProofDwellMetrics(BaseModel):
    """Metrics derived during the holding dwell and leak evaluation phase."""
    target_pressure_bar: float = Field(..., gt=0.0, description="Target proof pressure [bar]")
    dwell_start_pressure_bar: float = Field(..., gt=0.0, description="Pressure at dwell inception [bar]")
    dwell_end_pressure_bar: float = Field(..., gt=0.0, description="Pressure at dwell termination [bar]")
    mean_dwell_pressure_bar: float = Field(..., gt=0.0, description="Mean pressure maintained during dwell [bar]")
    dwell_duration_s: float = Field(..., ge=0.0, description="Actual dwell duration maintained [s]")
    pressure_decay_bar: float = Field(..., description="Total pressure drop across dwell: P_start - P_end [bar]")
    leak_rate_bar_min: float = Field(..., description="Normalized leak decay rate [bar/min]")
    is_leak_acceptable: bool = Field(..., description="True if leak rate is within allowed envelope")
    holding_dwell_met: bool = Field(..., description="True if actual dwell duration >= required dwell")

    model_config = ConfigDict(frozen=True)


class PlasticDeformationMetrics(BaseModel):
    """Analysis of volumetric expansion and plastic yielding onset."""
    elastic_slope_bar_per_liter: float = Field(..., gt=0.0, description="Linear elastic slope dP/dV [bar/L]")
    yield_onset_detected: bool = Field(..., description="True if dP/dV non-linearity indicates plastic yielding")
    yield_pressure_bar: Optional[float] = Field(default=None, description="Pressure where plastic deformation initiated [bar]")
    total_expansion_liters: float = Field(..., ge=0.0, description="Total fluid volume injected at max pressure [L]")
    permanent_expansion_liters: float = Field(..., ge=0.0, description="Residual fluid volume retained after depressurization [L]")
    permanent_expansion_pct: float = Field(..., ge=0.0, description="Permanent volumetric expansion percentage [%]")
    is_yield_acceptable: bool = Field(..., description="True if permanent expansion <= 10% (CGA C-1)")

    model_config = ConfigDict(frozen=True)


class BurstRuptureMetrics(BaseModel):
    """Destructive burst rupture transients, peak pressure latching, and energy release."""
    peak_burst_pressure_bar: float = Field(..., gt=0.0, description="Maximum pressure latched immediately prior to rupture [bar]")
    burst_ratio_to_mawp: float = Field(..., gt=0.0, description="Actual burst factor: P_burst / MAWP")
    burst_ratio_to_design: Optional[float] = Field(default=None, description="Ratio of actual burst to design burst requirement")
    time_to_burst_s: float = Field(..., gt=0.0, description="Elapsed time from pressurization onset to rupture [s]")
    rupture_depressurization_rate_bar_s: float = Field(..., description="Instantaneous pressure collapse rate [bar/s]")
    stored_energy_joules: float = Field(..., ge=0.0, description="Calculated hydrostatic/pneumatic stored energy [J]")
    tnt_equivalent_grams: float = Field(..., ge=0.0, description="TNT mass equivalent of stored energy [g]")
    is_burst_compliant: bool = Field(..., description="True if burst pressure >= minimum design burst pressure")

    model_config = ConfigDict(frozen=True)


class HydrostaticGateCheck(BaseModel):
    """Physical validity exit gate check for hydrostatic test verification."""
    gate_id: str = Field(..., description="Gate ID e.g. G-HYD-01")
    passed: bool = Field(..., description="True if check passed")
    criterion: str = Field(..., description="Engineering standard or physical criterion")
    actual_value: float = Field(..., description="Empirical measured value")
    allowed_range: str = Field(..., description="Valid standard specification envelope")

    model_config = ConfigDict(frozen=True)


class HydrostaticInspectionReport(BaseModel):
    """Complete traceable hydrostatic / burst test inspection report."""
    report_id: str = Field(..., description="Unique report certificate UUID")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    config: HydrostaticTestConfig
    verdict: HydrostaticTestVerdict
    max_ramp_rate_recorded_bar_s: float = Field(..., ge=0.0, description="Peak pressurization rate recorded [bar/s]")
    dwell_metrics: Optional[ProofDwellMetrics] = Field(default=None)
    plastic_metrics: Optional[PlasticDeformationMetrics] = Field(default=None)
    burst_metrics: Optional[BurstRuptureMetrics] = Field(default=None)
    gate_checks: dict[str, bool] = Field(..., description="Pass/fail audit dictionary for G-HYD-01 to G-HYD-05")
    pdf_path: Optional[str] = Field(default=None, description="Path to generated inspection certificate PDF")

    model_config = ConfigDict(frozen=True)
