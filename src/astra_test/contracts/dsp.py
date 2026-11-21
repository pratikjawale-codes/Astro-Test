"""Data contracts for Digital Signal Processing (DSP) recipes and engineering validation.

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 10 & 11).
Requirements: REQ-DSP-001 (Deterministic DSP transforms with golden vector validation, filter delay, and recipe lineage).
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field


class FilterType(str, Enum):
    """Supported digital filter families."""
    BUTTERWORTH_IIR = "BUTTERWORTH_IIR"
    BESSEL_IIR = "BESSEL_IIR"
    CHEBYSHEV1_IIR = "CHEBYSHEV1_IIR"
    FIR_WINDOW = "FIR_WINDOW"
    MOVING_AVERAGE = "MOVING_AVERAGE"
    SAVITZKY_GOLAY = "SAVITZKY_GOLAY"


class FilterPassType(str, Enum):
    """Filter frequency pass bands."""
    LOWPASS = "LOWPASS"
    HIGHPASS = "HIGHPASS"
    BANDPASS = "BANDPASS"
    BANDSTOP = "BANDSTOP"


class PhaseMode(str, Enum):
    """Filter phase delay behavior."""
    CAUSAL = "CAUSAL"          # Real-time causal filter (exhibits physical group delay)
    ZERO_PHASE = "ZERO_PHASE"  # Forward-backward non-causal filter (zero phase distortion)


class FilterRecipeConfig(BaseModel):
    """Configuration specification for digital filter transform node."""
    model_config = ConfigDict(frozen=True)

    filter_type: FilterType = Field(default=FilterType.BUTTERWORTH_IIR)
    pass_type: FilterPassType = Field(default=FilterPassType.LOWPASS)
    cutoff_hz: float = Field(..., gt=0.0, description="Cutoff frequency in Hz (or lower cutoff for bandpass)")
    cutoff_high_hz: Optional[float] = Field(default=None, gt=0.0, description="Upper cutoff frequency for bandpass/bandstop")
    order: int = Field(default=4, ge=1, le=12, description="Filter order")
    phase_mode: PhaseMode = Field(default=PhaseMode.ZERO_PHASE, description="Causal or zero-phase filtering")
    sampling_rate_hz: float = Field(..., gt=0.0, description="Nominal sampling rate in Hz")
    rp_db: float = Field(default=1.0, gt=0.0, description="Max ripple in passband for Chebyshev filter (dB)")


class IntegrationMethod(str, Enum):
    """Numerical integration algorithms."""
    TRAPEZOIDAL = "TRAPEZOIDAL"
    CUMULATIVE_TRAPEZOID = "CUMULATIVE_TRAPEZOID"
    SIMPSON = "SIMPSON"


class BaselineRemovalMethod(str, Enum):
    """Baseline / drift compensation applied prior to or following integration."""
    NONE = "NONE"
    MEAN_DETREND = "MEAN_DETREND"
    LINEAR_DETREND = "LINEAR_DETREND"
    HIGHPASS_FILTER = "HIGHPASS_FILTER"


class IntegrationRecipeConfig(BaseModel):
    """Configuration specification for numerical integration transform node."""
    model_config = ConfigDict(frozen=True)

    method: IntegrationMethod = Field(default=IntegrationMethod.CUMULATIVE_TRAPEZOID)
    baseline_removal: BaselineRemovalMethod = Field(default=BaselineRemovalMethod.MEAN_DETREND)
    initial_condition: float = Field(default=0.0, description="Constant of integration C")
    input_unit: str = Field(..., description="Engineering unit of input rate (e.g. 'm/s2', 'V', 'bar/s')")
    output_unit: str = Field(..., description="Engineering unit of accumulated result (e.g. 'm/s', 'V*s', 'bar')")


class DifferentiationMethod(str, Enum):
    """Numerical differentiation algorithms."""
    CENTRAL_DIFFERENCE = "CENTRAL_DIFFERENCE"
    FORWARD_DIFFERENCE = "FORWARD_DIFFERENCE"
    SAVITZKY_GOLAY_SMOOTHED = "SAVITZKY_GOLAY_SMOOTHED"


class DifferentiationRecipeConfig(BaseModel):
    """Configuration specification for numerical differentiation transform node."""
    model_config = ConfigDict(frozen=True)

    method: DifferentiationMethod = Field(default=DifferentiationMethod.CENTRAL_DIFFERENCE)
    sg_window_length: int = Field(default=5, ge=3, description="Window length for Savitzky-Golay smoothed derivative")
    sg_polyorder: int = Field(default=2, ge=1, description="Polynomial order for Savitzky-Golay derivative")
    input_unit: str = Field(..., description="Engineering unit of input (e.g. 'm', 'bar')")
    output_unit: str = Field(..., description="Engineering unit of rate derivative (e.g. 'm/s', 'bar/s')")


class DSPRecipeNodeContract(BaseModel):
    """
    Immutable representation of an executed DSP transform recipe node (Master Spec 10.1).
    Preserves input channel IDs, parameter snapshots, units, filter delay, and cryptographic lineage.
    """
    model_config = ConfigDict(frozen=True)

    recipe_id: str = Field(..., description="Unique recipe UUID")
    algorithm_name: str = Field(..., description="Algorithm identifier (e.g. 'BUTTERWORTH_IIR', 'CUMULATIVE_TRAPEZOID')")
    algorithm_version: str = Field(default="1.0.0", description="Algorithm version tag")
    input_channel_id: str = Field(..., description="Source channel identifier")
    output_channel_id: str = Field(..., description="Derived destination channel identifier")
    parameters: dict[str, Any] = Field(default_factory=dict, description="Frozen transform parameter snapshot")
    input_unit: str = Field(..., description="Source engineering unit")
    output_unit: str = Field(..., description="Result engineering unit")
    filter_delay_samples: float = Field(default=0.0, description="Estimated filter delay in samples")
    filter_delay_seconds: float = Field(default=0.0, description="Estimated filter delay in seconds")
    phase_mode: PhaseMode = Field(default=PhaseMode.ZERO_PHASE, description="Phase response classification")
    software_version: str = Field(default="0.1.0", description="ASTRA-TEST build version")
    execution_timestamp_utc: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    input_sha256: str = Field(..., description="Cryptographic SHA-256 digest of input sample values")
    output_sha256: str = Field(..., description="Cryptographic SHA-256 digest of output sample values")
    sample_count: int = Field(..., ge=0, description="Total sample count processed")
