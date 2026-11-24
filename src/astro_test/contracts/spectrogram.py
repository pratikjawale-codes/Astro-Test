"""Data Contracts for Real-Time Acoustic & Vibration Spectral Waterfall Display (Gap 8).

Governing Specifications:
- NASA SP-194 / NASA SP-8000 Series (Combustion Instability in Liquid Rocket Motors)
- ISO 18431 / ISO 13373 (Vibration Condition Monitoring & Diagnostics)
- REQ-UI-001: Decoupled UI Rendering, 30 Hz Real-Time Plotting
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class SpectrogramWindowType(str, Enum):
    """Supported windowing functions for short-time Fourier transform (STFT)."""
    HANN = "hann"
    HAMMING = "hamming"
    BLACKMAN = "blackman"
    FLATTOP = "flattop"


class SpectrogramColorMap(str, Enum):
    """Perceptually uniform colormaps for spectral intensity (dB) mapping."""
    INFERNO = "inferno"
    VIRIDIS = "viridis"
    MAGMA = "magma"
    PLASMA = "plasma"
    JET = "jet"


class SpectrogramConfig(BaseModel):
    """Configuration specification for the real-time spectrogram waterfall engine."""
    channel_id: str = Field(default="PC_DYNAMIC", description="Primary dynamic pressure/vibration channel")
    sample_rate_hz: float = Field(default=50000.0, gt=0.0, description="Acquisition sampling rate [Hz]")
    nfft: int = Field(default=1024, ge=64, description="FFT length (power of 2 recommended)")
    noverlap: int = Field(default=512, ge=0, description="Window overlap in samples")
    window_type: SpectrogramWindowType = Field(default=SpectrogramWindowType.HANN, description="Window function")
    history_seconds: float = Field(default=10.0, gt=0.5, le=120.0, description="Waterfall rolling time duration [s]")
    freq_min_hz: float = Field(default=0.0, ge=0.0, description="Minimum display frequency [Hz]")
    freq_max_hz: float = Field(default=25000.0, gt=0.0, description="Maximum display frequency [Hz]")
    colormap: SpectrogramColorMap = Field(default=SpectrogramColorMap.INFERNO, description="Color map for PSD dB")
    db_min: float = Field(default=-80.0, description="Minimum dB scale boundary for colormap")
    db_max: float = Field(default=20.0, description="Maximum dB scale boundary for colormap")
    instability_overlay_enabled: bool = Field(default=True, description="Whether to show Chug/Buzz/Screech band guides")

    model_config = ConfigDict(frozen=True)

    @field_validator("nfft")
    @classmethod
    def validate_nfft_power_of_two(cls, v: int) -> int:
        if v < 64 or (v & (v - 1)) != 0:
            raise ValueError(f"nfft must be a power of 2 >= 64, got {v}")
        return v

    @field_validator("noverlap")
    @classmethod
    def validate_noverlap(cls, v: int, info) -> int:
        nfft = info.data.get("nfft", 1024)
        if v >= nfft:
            raise ValueError(f"noverlap ({v}) must be strictly less than nfft ({nfft})")
        return v

    @field_validator("freq_max_hz")
    @classmethod
    def validate_freq_bounds(cls, v: float, info) -> float:
        f_min = info.data.get("freq_min_hz", 0.0)
        fs = info.data.get("sample_rate_hz", 50000.0)
        if v <= f_min:
            raise ValueError(f"freq_max_hz ({v}) must be strictly greater than freq_min_hz ({f_min})")
        if v > fs / 2.0 + 1e-3:
            raise ValueError(f"freq_max_hz ({v}) cannot exceed Nyquist limit (fs/2 = {fs/2.0})")
        return v


class SpectrogramSlice(BaseModel):
    """Calculated single-time-slice spectral density with peak extraction."""
    timestamp_ns: int = Field(..., description="Slice timestamp in monotonic nanoseconds")
    time_offset_s: float = Field(..., description="Time offset relative to start [s]")
    frequencies_hz: list[float] = Field(..., description="Frequency vector [Hz]")
    psd_db: list[float] = Field(..., description="Power spectral density values in dB")
    peak_frequency_hz: float = Field(..., ge=0.0, description="Dominant peak frequency [Hz]")
    peak_psd_db: float = Field(..., description="Peak spectral power [dB]")
    dominant_regime: str = Field(default="STABLE", description="Acoustic instability regime")

    model_config = ConfigDict(frozen=True)


class SpectrogramGateCheck(BaseModel):
    """Physical validity exit gate check for the spectrogram engine."""
    gate_id: str = Field(..., description="Gate ID e.g. G-SPEC-01")
    passed: bool = Field(..., description="Whether gate passed")
    detail: str = Field(..., description="Details of gate evaluation")

    model_config = ConfigDict(frozen=True)
