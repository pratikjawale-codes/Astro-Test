"""Data contracts for Stage 7 Signal Analysis, Spectral Estimation, and Diagnostics."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class SignalStatisticsResult(BaseModel):
    """
    Summary statistics for a single telemetry channel across an acquired test run.
    Conforms to REQ-009 and Section 09 of the ASTRA-TEST Blueprint.
    """
    model_config = ConfigDict(frozen=True)

    channel_id: str = Field(..., description="Channel identifier (e.g. CH-001)")
    sensor_id: str = Field(..., description="Sensor identifier (e.g. PT-101)")
    sample_count: int = Field(..., ge=0, description="Total number of valid samples analyzed")
    sampling_rate_hz: float = Field(..., ge=0.0, description="Observed average sampling frequency fs = 1/dt")
    
    mean: float = Field(..., description="Arithmetic mean x_bar = sum(x)/N")
    variance: float = Field(..., ge=0.0, description="Sample variance s^2 = sum(x - x_bar)^2 / (N-1)")
    std_dev: float = Field(..., ge=0.0, description="Standard deviation s = sqrt(s^2)")
    rms: float = Field(..., ge=0.0, description="Root Mean Square x_rms = sqrt(sum(x^2)/N)")
    min_value: float = Field(..., description="Minimum recorded value")
    max_value: float = Field(..., description="Maximum recorded value")
    peak_to_peak: float = Field(..., ge=0.0, description="Peak-to-peak swing max(x) - min(x)")
    slope: float = Field(..., description="Linear regression slope dx/dt in units/sec")
    median: float = Field(..., description="Median value (robust 50th percentile)")
    mad: float = Field(..., ge=0.0, description="Median Absolute Deviation median(|x - median(x)|)")
    
    engineering_unit: str = Field(..., description="Physical engineering unit (e.g. kPa, deg C)")
    start_timestamp: datetime = Field(..., description="Timestamp of first sample in window")
    end_timestamp: datetime = Field(..., description="Timestamp of last sample in window")
    duration_seconds: float = Field(..., ge=0.0, description="Total window duration in seconds")


class SpectralAnalysisResult(BaseModel):
    """
    Welch Power Spectral Density (PSD) estimate for a single channel.
    Documents sampling parameters, window function, and dominant frequency.
    """
    model_config = ConfigDict(frozen=True)

    channel_id: str = Field(..., description="Channel identifier")
    frequencies: list[float] = Field(..., description="Frequency bins in Hz")
    psd: list[float] = Field(..., description="Power spectral density values in unit^2 / Hz")
    peak_frequency_hz: float = Field(..., ge=0.0, description="Dominant frequency component in Hz")
    peak_power: float = Field(..., ge=0.0, description="Peak spectral density power")
    sampling_rate_hz: float = Field(..., ge=0.0, description="Effective sample rate used for PSD")
    window: str = Field(default="hann", description="Window function (e.g. 'hann', 'hamming')")
    nperseg: int = Field(default=256, description="Segment length for Welch periodograms")
    noverlap: int = Field(default=128, description="Overlap length between segments")
    frequency_resolution_hz: float = Field(..., ge=0.0, description="Delta f = fs / nperseg")
    engineering_unit: str = Field(..., description="Physical engineering unit")


class CrossChannelCorrelationResult(BaseModel):
    """
    Pairwise Pearson correlation coefficient between two synchronized telemetry channels.
    """
    model_config = ConfigDict(frozen=True)

    channel_a: str = Field(..., description="First channel identifier")
    channel_b: str = Field(..., description="Second channel identifier")
    correlation_coefficient: float = Field(..., ge=-1.0, le=1.0, description="Pearson rho in [-1.0, 1.0]")
    sample_count: int = Field(..., ge=0, description="Number of time-aligned sample pairs analyzed")


class RunAnalysisSummary(BaseModel):
    """
    Complete analysis dossier for an entire test run across all monitored channels.
    """
    model_config = ConfigDict(frozen=True)

    run_id: str = Field(..., description="Test run identifier")
    channel_stats: dict[str, SignalStatisticsResult] = Field(
        default_factory=dict,
        description="Per-channel summary statistics",
    )
    spectral_results: dict[str, SpectralAnalysisResult] = Field(
        default_factory=dict,
        description="Per-channel Welch PSD results",
    )
    correlations: list[CrossChannelCorrelationResult] = Field(
        default_factory=list,
        description="Pairwise cross-channel correlation results",
    )
    software_version: str = Field(default="0.1.0", description="ASTRA-TEST software version")
    analyzed_timestamp: datetime = Field(..., description="Timestamp when analysis was conducted")
