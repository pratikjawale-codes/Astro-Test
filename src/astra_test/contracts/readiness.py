"""Data Contracts for Automated Pre-Fire Readiness & Chilldown Advisory Verification (Gap 9).

Governing Specifications:
- NASA-STD-5001 / AIAA S-080 (Rocket Propulsion Test Stand Instrumentation & Readiness)
- NASA SP-194 (Liquid Rocket Engine Combustion & Injector Dynamics)
- ISO 2715 / ASTM E74 (Metrology, Flow & Multi-Component Transducer Calibration)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Advisory Safety Boundary
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ReadinessSubsystem(str, Enum):
    """Subsystems evaluated in the automated pre-fire test stand checklist."""
    CRYO_CHILLDOWN = "CRYO_CHILLDOWN"              # LOX/LH2/LCH4 feedline temperature & thermal slope
    PRESSURES_ACOUSTIC = "PRESSURES_ACOUSTIC"      # Tank pressures & injector acoustic stiffness (dP/Pc >= 15%)
    THRUST_STAND_TARE = "THRUST_STAND_TARE"        # 6x6 load cell tare baseline zeroing & excitation voltage
    METROLOGY_INTEGRITY = "METROLOGY_INTEGRITY"    # Sensor calibration validity, quality flags, frame continuity
    STREAMING_STORAGE = "STREAMING_STORAGE"        # Direct MDF4/Parquet sink status & storage volume capacity
    ACOUSTIC_BASELINE = "ACOUSTIC_BASELINE"        # Dynamic pressure quiescent background noise level
    HARDWARE_SYNC = "HARDWARE_SYNC"                # DAQ chassis online & TSN clock synchronization jitter (< 1 us)
    SAFETY_WATCHDOG = "SAFETY_WATCHDOG"            # Hardware safety watchdog heartbeat acknowledged by external PLC


class CheckStatus(str, Enum):
    """Evaluation status for an individual checklist item."""
    PASS = "PASS"
    FAIL = "FAIL"
    WARN = "WARN"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class ReadinessVerdict(str, Enum):
    """Overall terminal countdown advisory readiness recommendation."""
    GO_FOR_HOTFIRE = "GO_FOR_HOTFIRE"              # All critical checks satisfied; test stand verified nominal
    NO_GO_HOLD = "NO_GO_HOLD"                      # One or more critical checks failed; test hold recommended
    ADVISORY_WARN = "ADVISORY_WARN"                # Critical checks pass, non-critical advisory flags raised


class ReadinessCheckItem(BaseModel):
    """Line-item audit result for a specific physical prerequisite."""
    check_id: str = Field(..., description="Unique check identifier (e.g. CHK-CRYO-LOX-TEMP)")
    subsystem: ReadinessSubsystem = Field(..., description="Target propulsion subsystem")
    name: str = Field(..., description="Human-readable requirement name")
    status: CheckStatus = Field(..., description="Evaluation verdict: PASS, FAIL, WARN")
    is_critical: bool = Field(default=True, description="Whether failure of this check forces a NO-GO HOLD")
    measured_value: str = Field(..., description="Formatted measured value or status string")
    allowable_range: str = Field(..., description="Human-readable nominal bounds or criteria")
    unit: str = Field(default="", description="Physical engineering unit")
    detail: str = Field(..., description="Diagnostic explanation or rationale")

    model_config = ConfigDict(frozen=True)


class ReadinessEvaluationConfig(BaseModel):
    """Configuration criteria and physical thresholds for pre-fire readiness."""
    # 1. Cryogenic Chilldown
    lox_max_temp_k: float = Field(default=90.188, gt=0.0, description="Maximum LOX feedline temperature [K]")
    lch4_max_temp_k: float = Field(default=111.66, gt=0.0, description="Maximum LCH4 feedline temperature [K]")
    lh2_max_temp_k: float = Field(default=20.28, gt=0.0, description="Maximum LH2 feedline temperature [K]")
    chilldown_max_slope_k_s: float = Field(default=0.05, gt=0.0, description="Max absolute thermal slope for steady state [K/s]")

    # 2. Pressures & Acoustic Stiffness
    ox_tank_min_bar: float = Field(default=30.0, ge=0.0, description="Minimum allowable oxidizer tank pressure [bar]")
    ox_tank_max_bar: float = Field(default=75.0, gt=0.0, description="Maximum allowable oxidizer tank pressure [bar]")
    fuel_tank_min_bar: float = Field(default=30.0, ge=0.0, description="Minimum allowable fuel tank pressure [bar]")
    fuel_tank_max_bar: float = Field(default=75.0, gt=0.0, description="Maximum allowable fuel tank pressure [bar]")
    min_injector_stiffness_pct: float = Field(
        default=15.0,
        ge=5.0,
        description="Minimum injector pressure drop margin as percentage of chamber pressure [%]",
    )

    # 3. Thrust Stand
    max_tare_offset_pct: float = Field(default=0.5, gt=0.0, description="Max allowable load cell tare zero offset [% FS]")
    nominal_excitation_v: float = Field(default=10.0, gt=0.0, description="Nominal bridge excitation voltage [V]")
    excitation_tolerance_v: float = Field(default=0.2, gt=0.0, description="Allowable bridge excitation voltage deviation [V]")

    # 4. Storage & DAQ
    min_disk_space_gb: float = Field(default=50.0, gt=0.0, description="Minimum free storage disk capacity [GB]")
    max_prefire_acoustic_psd_db: float = Field(default=-15.0, description="Maximum allowable quiescent acoustic PSD [dB]")
    max_tsn_jitter_us: float = Field(default=1.0, gt=0.0, description="Maximum allowable TSN sync clock jitter [us]")

    model_config = ConfigDict(frozen=True)


class ReadinessEvaluationReport(BaseModel):
    """Complete multi-subsystem pre-fire readiness evaluation audit report."""
    evaluation_id: str = Field(..., description="Unique evaluation snapshot UUID")
    run_id: str = Field(..., description="Associated test run UUID")
    timestamp_utc: datetime = Field(..., description="UTC evaluation timestamp")
    verdict: ReadinessVerdict = Field(..., description="Overall advisory readiness verdict")
    total_checks: int = Field(..., ge=0, description="Total checklist items evaluated")
    passed_checks: int = Field(..., ge=0, description="Total checks passing")
    failed_checks: int = Field(..., ge=0, description="Total checks failing")
    warning_checks: int = Field(..., ge=0, description="Total checks raising advisory warning")
    items: list[ReadinessCheckItem] = Field(default_factory=list, description="Detailed line-item results")
    hold_reasons: list[str] = Field(default_factory=list, description="Explicit failure rationales forcing NO-GO HOLD")
    advisory_notice: str = Field(
        default="ADVISORY METROLOGICAL ASSESSMENT: Software output is strictly advisory; physical terminal countdown authority remains solely with authorized test stand range safety officer (REQ-SAFE-001/002).",
        description="Mandatory advisory safety notice",
    )
    gate_checks: dict[str, bool] = Field(default_factory=dict, description="Physical validity exit gates G-READY-01..04")

    model_config = ConfigDict(frozen=True)
