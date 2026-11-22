"""Data Contracts for Passive Valve Response Signature & Timing Metrology (Gap 12).

Governing Specifications:
- ISA-75.01 / ISA-RP75.23 (Flow Equations & Considerations for Evaluating Control Valve Cavitation and Response)
- ASME OM-2017 / ASME QME-1 (Qualification of Active Mechanical Equipment used in Nuclear and Aerospace Facilities)
- ISO 5599 / NFPA T3.5.28 (Fluid Power Solenoid Valve Dynamic Response Testing)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ValveActuationDirection(str, Enum):
    """Direction of valve actuation transient."""
    OPENING = "OPENING"                      # Transition from closed to open seat
    CLOSING = "CLOSING"                      # Transition from open to closed seat


class ValveType(str, Enum):
    """Classification of test stand valve."""
    DIRECT_SOLENOID = "DIRECT_SOLENOID"      # Direct-acting electromagnetic solenoid valve
    PILOT_SOLENOID = "PILOT_SOLENOID"        # Solenoid-piloted pneumatic/hydraulic valve
    PNEUMATIC_BALL = "PNEUMATIC_BALL"        # Quarter-turn pneumatic ball/butterfly valve
    HYDRAULIC_SERVO = "HYDRAULIC_SERVO"      # Electro-hydraulic proportional servo valve


class ValveHealthStatus(str, Enum):
    """Health classification based on timing drift and mechanical resistance."""
    HEALTHY_NOMINAL = "HEALTHY_NOMINAL"      # Response time within nominal envelope (drift <= 5%)
    ADVISORY_DRIFT = "ADVISORY_DRIFT"        # Response time drift detected (5% < drift <= 15%)
    WARNING_DEGRADED = "WARNING_DEGRADED"    # Response time significantly degraded (> 15% drift)
    CRITICAL_SEIZED = "CRITICAL_SEIZED"      # Mechanical motion failed / no seat arrival


class ValveMetrologyConfig(BaseModel):
    """Configuration and baseline specification for a monitored valve."""
    valve_id: str = Field(..., description="Unique valve tag (e.g. V-MOV-01, V-PILOT-OX)")
    valve_type: ValveType = Field(default=ValveType.DIRECT_SOLENOID)
    direction: ValveActuationDirection = Field(default=ValveActuationDirection.OPENING)
    nominal_voltage_v: float = Field(default=24.0, gt=0.0, description="Nominal command trigger voltage [V]")
    nominal_response_time_ms: float = Field(..., gt=0.0, description="Factory nominal stroke time [ms]")
    max_allowable_time_ms: float = Field(..., gt=0.0, description="Maximum allowable stroke time before warning [ms]")
    min_allowable_time_ms: float = Field(default=1.0, gt=0.0, description="Minimum allowable stroke time [ms]")
    rated_stroke_mm: Optional[float] = Field(default=None, gt=0.0, description="Rated mechanical stroke distance [mm]")
    max_allowable_bounce_pct: float = Field(default=10.0, ge=0.0, description="Max allowable seat bounce [% of stroke]")

    model_config = ConfigDict(frozen=True)


class CurrentCuspFeatures(BaseModel):
    """Electromagnetic back-EMF inflection cusp features extracted from solenoid current."""
    has_cusp: bool = Field(..., description="True if distinct back-EMF motion cusp was detected")
    t_cusp_start_s: Optional[float] = Field(default=None, description="Timestamp where armature starts accelerating [s]")
    t_cusp_end_s: Optional[float] = Field(default=None, description="Timestamp where armature impacts seat/stop [s]")
    i_cusp_start_a: Optional[float] = Field(default=None, description="Current at start of mechanical movement [A]")
    i_cusp_end_a: Optional[float] = Field(default=None, description="Current at mechanical seat impact [A]")
    cusp_depth_a: Optional[float] = Field(default=None, description="Back-EMF current depression depth [A]")
    holding_current_a: float = Field(..., ge=0.0, description="Asymptotic holding current reached [A]")

    model_config = ConfigDict(frozen=True)


class ValveTimingMetrics(BaseModel):
    """Precise dynamic timing milestones of valve transition."""
    t_cmd_s: float = Field(..., ge=0.0, description="Timestamp of 50% command voltage step [s]")
    t_motion_start_s: float = Field(..., ge=0.0, description="Timestamp where stem motion starts [s]")
    t_motion_end_s: float = Field(..., ge=0.0, description="Timestamp where stem reaches end seat [s]")
    dead_time_ms: float = Field(..., ge=0.0, description="Command delay before mechanical motion (t_start - t_cmd) [ms]")
    travel_time_ms: float = Field(..., ge=0.0, description="Stem travel duration (t_end - t_start) [ms]")
    total_response_time_ms: float = Field(..., ge=0.0, description="Total response time (t_end - t_cmd) [ms]")
    peak_velocity_m_s: Optional[float] = Field(default=None, description="Peak stroke travel velocity [m/s]")

    model_config = ConfigDict(frozen=True)


class SeatBounceMetrics(BaseModel):
    """Mechanical seat impact bounce and rebound dynamics."""
    bounce_detected: bool = Field(..., description="True if stem/seat rebound was observed")
    bounce_count: int = Field(default=0, ge=0, description="Number of distinct rebound oscillation peaks")
    peak_bounce_pct: float = Field(default=0.0, ge=0.0, description="Maximum rebound amplitude as % of full stroke")
    bounce_settling_time_ms: float = Field(default=0.0, ge=0.0, description="Time until stem settles within 2% seat band [ms]")
    is_bounce_acceptable: bool = Field(default=True, description="True if bounce amplitude is within allowed envelope")

    model_config = ConfigDict(frozen=True)


class ValveDiagnosticReport(BaseModel):
    """Complete traceable valve signature diagnostic report."""
    report_id: str = Field(..., description="Unique report identifier")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    config: ValveMetrologyConfig
    timing: ValveTimingMetrics
    cusp_features: Optional[CurrentCuspFeatures] = Field(default=None)
    bounce: SeatBounceMetrics
    health: ValveHealthStatus
    timing_drift_pct: float = Field(..., description="Percentage drift from factory nominal response time [%]")
    gate_checks: dict[str, bool] = Field(..., description="Pass/fail audit for G-VALVE-01 to G-VALVE-05")
    pdf_path: Optional[str] = Field(default=None, description="Path to generated diagnostic signature sheet PDF")

    model_config = ConfigDict(frozen=True)
