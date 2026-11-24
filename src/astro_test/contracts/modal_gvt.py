"""Data Contracts for Ground Vibration Testing (GVT) & Structural Modal Damping Metrology (Gap 13).

Governing Specifications:
- MIL-STD-810H (Environmental Engineering Considerations and Laboratory Tests - Method 514 Vibration)
- NASA-HDBK-7005 (Dynamic Environmental Criteria)
- ISO 18431 / ISO 7626 (Mechanical Vibration & Shock - Experimental Determination of Mechanical Mobility)
- Bendat & Piersol, 'Random Data: Analysis and Measurement Procedures', 4th Ed.
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class FRFEstimatorType(str, Enum):
    """Frequency Response Function (FRF) estimator algorithm."""
    H1 = "H1"  # Optimal when noise is predominantly on output sensor: S_fx / S_ff
    H2 = "H2"  # Optimal when noise is predominantly on input force sensor: S_xx / S_xf


class ModalDampingMethod(str, Enum):
    """Method used to extract structural damping ratio."""
    HALF_POWER_BANDWIDTH = "HALF_POWER_BANDWIDTH"  # -3 dB bandwidth method: zeta = (f2 - f1) / (2 * f0)
    PHASE_SLOPE = "PHASE_SLOPE"                    # Phase derivative at resonance: d(phi)/df
    CIRCLE_FIT = "CIRCLE_FIT"                      # Nyquist circle fit on imaginary plane


class StructuralModalPole(BaseModel):
    """Identified structural resonant mode (eigenfrequency, damping, quality factor)."""
    mode_index: int = Field(..., ge=1, description="Modal order index (1, 2, 3...)")
    natural_frequency_hz: float = Field(..., gt=0.0, description="Resonant eigenfrequency f_0 [Hz]")
    damping_ratio_zeta: float = Field(..., ge=0.0, le=0.50, description="Modal damping ratio zeta = Delta_f / (2*f_0)")
    damping_percentage: float = Field(..., ge=0.0, le=50.0, description="Damping percentage zeta * 100 [%]")
    quality_factor_q: float = Field(..., gt=0.0, description="Amplification quality factor Q = 1 / (2*zeta)")
    peak_inertance_g_per_n: float = Field(..., gt=0.0, description="FRF peak magnitude at resonance [g/N]")
    coherence_at_resonance: float = Field(..., ge=0.0, le=1.0, description="Coherence value gamma^2(f_0)")
    f1_lower_hz: float = Field(..., gt=0.0, description="Lower -3 dB half-power cutoff frequency [Hz]")
    f2_upper_hz: float = Field(..., gt=0.0, description="Upper -3 dB half-power cutoff frequency [Hz]")

    model_config = ConfigDict(frozen=True)


class GVTMetrologyConfig(BaseModel):
    """Configuration for experimental modal analysis and ground vibration testing."""
    test_article_id: str = Field(..., description="Unique structure/article tag (e.g. STAGE-1-INTERTANK, THRUST-FRAME)")
    structure_type: str = Field(default="Thrust Stand Frame", description="Structural type/assembly")
    channel_force: str = Field(default="CH-FORCE-01", description="Input excitation force channel ID")
    channel_response: str = Field(default="CH-ACCEL-01", description="Output acceleration response channel ID")
    min_freq_hz: float = Field(default=2.0, ge=0.1, description="Lower analysis frequency bound [Hz]")
    max_freq_hz: float = Field(default=1000.0, gt=1.0, description="Upper analysis frequency bound [Hz]")
    fft_window_size: int = Field(default=2048, ge=256, description="FFT block size for Welch periodogram")
    overlap_pct: float = Field(default=50.0, ge=0.0, le=90.0, description="Welch segment overlap percentage [%]")
    min_coherence_threshold: float = Field(default=0.85, ge=0.1, le=1.0, description="Minimum valid coherence threshold")
    estimator: FRFEstimatorType = Field(default=FRFEstimatorType.H1)
    damping_method: ModalDampingMethod = Field(default=ModalDampingMethod.HALF_POWER_BANDWIDTH)

    model_config = ConfigDict(frozen=True)


class FRFSpectrumData(BaseModel):
    """Frequency Response Function complex spectra and coherence arrays."""
    frequencies_hz: list[float] = Field(..., description="Frequency vector [Hz]")
    magnitude_db: list[float] = Field(..., description="FRF magnitude in decibels: 20*log10(|H|)")
    phase_deg: list[float] = Field(..., description="FRF phase in degrees [-180, +180]")
    coherence: list[float] = Field(..., description="Coherence function gamma^2(f) [0.0, 1.0]")
    auto_spectrum_ff: list[float] = Field(..., description="Input force auto-spectral density S_ff")
    auto_spectrum_xx: list[float] = Field(..., description="Output acceleration auto-spectral density S_xx")

    model_config = ConfigDict(frozen=True)


class GVTInspectionReport(BaseModel):
    """Complete traceable Ground Vibration & Modal Damping inspection report."""
    report_id: str = Field(..., description="Unique report certificate UUID")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    config: GVTMetrologyConfig
    modal_poles: list[StructuralModalPole] = Field(..., description="Extracted structural resonant modes")
    dominant_frequency_hz: float = Field(..., gt=0.0, description="Fundamental resonant frequency [Hz]")
    mean_coherence_at_poles: float = Field(..., ge=0.0, le=1.0, description="Average coherence across all modal poles")
    gate_checks: dict[str, bool] = Field(..., description="Pass/fail audit for G-GVT-01 to G-GVT-05")
    pdf_path: Optional[str] = Field(default=None, description="Path to generated inspection certificate PDF")

    model_config = ConfigDict(frozen=True)
