"""Data Contracts for Rocket Combustion Instability & Acoustic Peak Tracker (Gap 2).

Governing Specifications:
- NASA SP-194 / NASA SP-8000 Series (Combustion Instability in Liquid Rocket Motors)
- Sutton & Biblarz, 'Rocket Propulsion Elements', Chapter 8
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Advisory Anomaly Detection
"""

from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class InstabilityRegime(str, Enum):
    """Acoustic combustion instability frequency regimes."""
    STABLE = "STABLE"               # Peak-to-peak fluctuation < threshold (nominal)
    CHUGGING = "CHUGGING"           # Low frequency (10 - 150 Hz) feedline/chamber coupling
    BUZZING = "BUZZING"             # Intermediate frequency (150 - 1000 Hz) manifold dynamics
    SCREECH = "SCREECH"             # High frequency (1000 - 25000+ Hz) acoustic cavity modes (1T, 2T, 1L)
    MULTI_BAND = "MULTI_BAND"       # Energy elevated across multiple bands


class InstabilitySeverity(str, Enum):
    """Severity classification based on peak-to-peak fluctuation relative to steady Pc."""
    NOMINAL = "NOMINAL"             # delta_P_pk_pk / Pc < 3.0%
    ELEVATED = "ELEVATED"           # 3.0% <= delta_P_pk_pk / Pc < 5.0%
    WARNING = "WARNING"             # 5.0% <= delta_P_pk_pk / Pc < 10.0% (standard warning boundary)
    CRITICAL = "CRITICAL"           # delta_P_pk_pk / Pc >= 10.0% (severe destructive acoustic resonance)


class InstabilityGateCheck(BaseModel):
    """Gate verification check for combustion instability evaluation."""
    gate_id: str = Field(..., description="Gate identifier e.g. G-INSTAB-01")
    gate_name: str = Field(..., description="Human-readable gate name")
    passed: bool = Field(..., description="True if gate condition was satisfied")
    detail: str = Field(..., description="Evaluation description or rejection reason")

    model_config = ConfigDict(frozen=True)


class InstabilityBandMetrics(BaseModel):
    """Spectral energy and peak characteristics for an individual frequency band."""
    band_name: str = Field(..., description="Band name e.g. 'CHUG', 'BUZZ', 'SCREECH'")
    freq_min_hz: float = Field(..., ge=0.0, description="Lower band edge [Hz]")
    freq_max_hz: float = Field(..., gt=0.0, description="Upper band edge [Hz]")
    rms_pressure_pa: float = Field(..., ge=0.0, description="RMS dynamic pressure in band [Pa]")
    peak_frequency_hz: Optional[float] = Field(None, description="Dominant peak frequency in band [Hz]")
    peak_amplitude_pa: Optional[float] = Field(None, description="Peak spectral amplitude in band [Pa]")

    model_config = ConfigDict(frozen=True)


class CombustionInstabilityConfig(BaseModel):
    """Configuration thresholds for combustion instability detection."""
    warning_threshold_pct: float = Field(
        default=5.0,
        gt=0.0,
        le=50.0,
        description="Peak-to-peak warning threshold as percentage of steady-state Pc [%]"
    )
    critical_threshold_pct: float = Field(
        default=10.0,
        gt=0.0,
        le=100.0,
        description="Peak-to-peak critical alarm threshold as percentage of steady-state Pc [%]"
    )
    chug_band_hz: tuple[float, float] = Field(
        default=(10.0, 150.0),
        description="Frequency boundaries for chugging band [Hz]"
    )
    buzz_band_hz: tuple[float, float] = Field(
        default=(150.0, 1000.0),
        description="Frequency boundaries for buzzing band [Hz]"
    )
    screech_band_min_hz: float = Field(
        default=1000.0,
        ge=500.0,
        description="Lower frequency boundary for screech / acoustic cavity modes [Hz]"
    )
    window_length_s: float = Field(
        default=0.10,
        gt=0.001,
        le=2.0,
        description="Analysis time window length [s]"
    )

    model_config = ConfigDict(frozen=True)


class CombustionInstabilityReport(BaseModel):
    """Comprehensive instantaneous or windowed combustion instability evaluation report."""
    channel_id: str = Field(..., description="Dynamic pressure sensor channel ID")
    sampling_rate_hz: float = Field(..., description="Acquisition sampling frequency [Hz]")
    steady_pc_pa: float = Field(..., description="Steady-state combustion chamber pressure [Pa]")
    
    # Time-Domain Fluctuation Metrics
    delta_p_pk_pk_pa: float = Field(..., ge=0.0, description="Peak-to-peak dynamic pressure fluctuation [Pa]")
    fluctuation_ratio_pct: float = Field(..., ge=0.0, description="delta_P_pk_pk / steady_Pc * 100 [%]")
    overall_rms_pa: float = Field(..., ge=0.0, description="Broadband dynamic RMS pressure [Pa]")

    # Spectral & Regime Identification
    dominant_frequency_hz: Optional[float] = Field(None, description="Dominant resonant peak frequency across all bands [Hz]")
    dominant_amplitude_pa: Optional[float] = Field(None, description="Amplitude of dominant peak [Pa]")
    primary_regime: InstabilityRegime = Field(..., description="Identified primary combustion instability regime")
    severity: InstabilitySeverity = Field(..., description="Instability severity tier")
    warning_active: bool = Field(..., description="True if fluctuation exceeds configured warning threshold (e.g. 5% Pc)")

    # Band-Specific Decompositions
    bands: list[InstabilityBandMetrics] = Field(default_factory=list, description="Chug, Buzz, and Screech band metrics")

    # Quality and Validation Gates
    gates: list[InstabilityGateCheck] = Field(default_factory=list, description="Verification gate audit results")
    all_gates_passed: bool = Field(..., description="True if all validity gates passed")

    model_config = ConfigDict(frozen=True)
