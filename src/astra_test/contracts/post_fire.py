"""Data Contracts for Automated Post-Fire Hot-Run Performance & Cutoff Diagnostics (Gap 10).

Governing Specifications:
- CPIA / AIAA SP-016 / NASA SP-8000 (Rocket Performance Analysis & Data Reduction)
- Sutton & Biblarz, 'Rocket Propulsion Elements', 9th Ed., Chapters 2, 3, 8 & 9
- ISO 21018 / MIL-STD-1576 (Transient Fluid Dynamics & Water Hammer Safety)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class BurnPhase(str, Enum):
    """Inflection phases of a rocket engine hot-fire test firing."""
    PRE_IGNITION = "PRE_IGNITION"              # Standby before chamber pressure onset
    IGNITION_TRANSIENT = "IGNITION_TRANSIENT"  # Pressure and thrust ramp (0% -> 90%)
    STEADY_PLATEAU = "STEADY_PLATEAU"          # Mainstage burn (>= 90% rated thrust)
    SHUTDOWN_DECAY = "SHUTDOWN_DECAY"          # Main valve closure and manifold venting (90% -> 10%)
    POST_FIRE = "POST_FIRE"                    # Quiescent post-cutoff chilldown and purge


class TransientTimingMetrics(BaseModel):
    """Accurate timing milestones and inflection points during hot-fire execution."""
    t_ignition_s: float = Field(..., ge=0.0, description="Onset of chamber pressure ramp [s]")
    t_10pct_thrust_s: float = Field(..., ge=0.0, description="Timestamp where thrust reaches 10% plateau [s]")
    t_90pct_thrust_s: float = Field(..., ge=0.0, description="Timestamp where thrust reaches 90% plateau [s]")
    t_rise_ms: float = Field(..., ge=0.0, description="10% to 90% thrust rise time [ms]")
    t_cutoff_s: float = Field(..., ge=0.0, description="Timestamp of main valve cutoff command [s]")
    t_10pct_decay_s: float = Field(..., ge=0.0, description="Timestamp where thrust decays to 10% [s]")
    t_decay_ms: float = Field(..., ge=0.0, description="90% to 10% shutdown tail-off decay time [ms]")
    t_burn_s: float = Field(..., gt=0.0, description="Steady-state plateau burn duration (t_cutoff - t_90) [s]")
    t_action_s: float = Field(..., gt=0.0, description="Total action time (t_10_decay - t_10_rise) [s]")

    model_config = ConfigDict(frozen=True)


class PerformanceIntegralMetrics(BaseModel):
    """Integrated trajectory performance figures of merit across the entire hot-fire."""
    total_impulse_ns: float = Field(..., gt=0.0, description="Total impulse integrated over action time [N*s]")
    mean_thrust_n: float = Field(..., gt=0.0, description="Average axial thrust over action time [N]")
    peak_thrust_n: float = Field(..., gt=0.0, description="Maximum axial thrust recorded during burn [N]")
    mean_chamber_pressure_bar: float = Field(..., gt=0.0, description="Average chamber pressure during steady plateau [bar]")
    peak_chamber_pressure_bar: float = Field(..., gt=0.0, description="Peak chamber pressure during ignition or burn [bar]")
    total_propellant_mass_kg: float = Field(..., gt=0.0, description="Total propellant mass consumed [kg]")
    total_ox_mass_kg: float = Field(..., gt=0.0, description="Total oxidizer mass consumed [kg]")
    total_fuel_mass_kg: float = Field(..., gt=0.0, description="Total fuel mass consumed [kg]")
    mean_mixture_ratio_of: float = Field(..., gt=0.0, description="Time-averaged O/F mixture ratio")
    delivered_isp_s: float = Field(..., gt=0.0, description="Delivered specific impulse: I_tot / (m_prop * g0) [s]")
    mean_c_star_m_s: float = Field(..., gt=0.0, description="Characteristic exhaust velocity c* [m/s]")
    c_star_efficiency_pct: float = Field(..., gt=0.0, description="Characteristic velocity efficiency eta_c* [%]")
    mean_cf: float = Field(..., gt=0.0, description="Delivered thrust coefficient C_F")
    mean_side_force_n: float = Field(default=0.0, ge=0.0, description="Average lateral force magnitude sqrt(Fx^2 + Fy^2) [N]")
    mean_misalignment_deg: float = Field(default=0.0, ge=0.0, description="Average thrust vector misalignment angle [deg]")

    model_config = ConfigDict(frozen=True)


class CutoffTransientMetrics(BaseModel):
    """Hydraulic water hammer surge and tail-off dynamics upon main propellant valve closure."""
    peak_water_hammer_bar: float = Field(..., gt=0.0, description="Peak water hammer pressure recorded on injector [bar]")
    steady_injector_pressure_bar: float = Field(..., gt=0.0, description="Pre-cutoff steady injector manifold pressure [bar]")
    water_hammer_surge_bar: float = Field(..., description="Acoustic pressure surge: P_max - P_steady [bar]")
    water_hammer_ratio: float = Field(..., gt=0.0, description="Peak surge ratio: P_max / P_steady")
    cutoff_impulse_ns: float = Field(..., ge=0.0, description="Residual tail-off impulse delivered after cutoff [N*s]")
    proof_pressure_margin_pct: float = Field(..., description="Margin of safety against feedline proof pressure [%]")

    model_config = ConfigDict(frozen=True)


class PostFireGateCheck(BaseModel):
    """Physical validity exit gate check for post-fire diagnostic evaluation."""
    gate_id: str = Field(..., description="Gate ID e.g. G-POST-01")
    passed: bool = Field(..., description="Whether gate passed")
    detail: str = Field(..., description="Details of gate evaluation")

    model_config = ConfigDict(frozen=True)


class PostFireHotRunReport(BaseModel):
    """Complete, publication-ready post-fire engineering diagnostic audit report."""
    report_id: str = Field(..., description="Unique report identifier")
    run_id: str = Field(..., description="Associated test run UUID")
    engine_id: str = Field(default="PROP-ENGINE-01", description="Rocket engine or thruster serial number")
    test_stand_id: str = Field(default="STAND-HOTFIRE-01", description="Test stand facility identifier")
    timestamp_utc: datetime = Field(..., description="UTC timestamp of report generation")
    timing: TransientTimingMetrics = Field(..., description="Transient timing milestones")
    performance: PerformanceIntegralMetrics = Field(..., description="Integrated performance metrics")
    cutoff_transients: CutoffTransientMetrics = Field(..., description="Cutoff water hammer hydraulic metrics")
    gate_checks: dict[str, bool] = Field(default_factory=dict, description="Physical validity gates G-POST-01 to G-POST-04")
    key_findings: list[str] = Field(default_factory=list, description="Diagnostic engineering takeaways")
    advisory_disclaimer: str = Field(
        default="ADVISORY PERFORMANCE REDUCTION: Performance figures are derived through certified numerical integration algorithms (REQ-SAFE-001/002).",
        description="Mandatory advisory metrological disclaimer",
    )

    model_config = ConfigDict(frozen=True)
