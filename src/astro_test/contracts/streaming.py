"""Data Contracts for High-Throughput Direct Binary Streaming Decoupling (Gap 7).

Governing Specifications:
- ASAM MDF 4.10 / ISO 23274 (Standardized High-Speed DAQ Measurement Format)
- Apache Parquet Columnar Binary Format
- REQ-DATA-001: Contiguous Binary Streaming & Decimation
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Telemetry
"""

from enum import Enum
from pathlib import Path
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class StreamStorageFormat(str, Enum):
    """Storage container formats for high-throughput streaming."""
    MDF4 = "mdf4"
    PARQUET = "parquet"
    RAW_BINARY = "raw_binary"


class DecimationMethod(str, Enum):
    """Method for downsampling high-frequency raw arrays to supervisory telemetry."""
    PEAK_PEAK = "peak_peak"  # Tracks min, max, mean per decimation window (captures shock/spikes)
    MEAN = "mean"            # Simple moving boxcar window mean
    RMS = "rms"              # Root-Mean-Square calculation for vibration & acoustic channels
    SUBSAMPLE = "subsample"  # Periodic point sub-sampling


class StreamSinkConfig(BaseModel):
    """Configuration for high-throughput binary streaming decoupling."""
    run_id: str = Field(..., description="Unique test run UUID")
    output_directory: Path = Field(..., description="Directory where stream containers are written")
    file_name: Optional[str] = Field(default=None, description="Optional custom filename (auto-generated if None)")
    storage_format: StreamStorageFormat = Field(
        default=StreamStorageFormat.MDF4,
        description="Target binary format: MDF4 (.mf4), Parquet (.parquet), or Raw Binary (.bin)",
    )
    high_rate_channels: set[str] = Field(
        default_factory=set,
        description="Set of channel IDs routed to direct binary streaming sink",
    )
    rate_threshold_hz: float = Field(
        default=1000.0,
        gt=0.0,
        description="Channels with sampling rate >= threshold are automatically classified as high-rate",
    )
    decimation_method: DecimationMethod = Field(
        default=DecimationMethod.PEAK_PEAK,
        description="Supervisory decimation algorithm",
    )
    decimation_target_rate_hz: float = Field(
        default=100.0,
        gt=0.0,
        description="Target frequency for supervisory telemetry stream (Hz)",
    )
    buffer_flush_samples: int = Field(
        default=50000,
        ge=100,
        description="Threshold sample count per channel triggering a disk write flush",
    )
    compression: bool = Field(
        default=False,
        description="Whether to enable compression (uncompressed recommended for minimum latency)",
    )
    emit_min_max_envelope_records: bool = Field(
        default=False,
        description="When True, emits both min and max MeasurementRecords per decimation window for twin-point envelope stripcharts",
    )

    model_config = ConfigDict(frozen=True)

    @field_validator("output_directory")
    @classmethod
    def validate_dir(cls, v: Path) -> Path:
        return Path(v).resolve()


class StreamDecimatedRecord(BaseModel):
    """Downsampled supervisory summary record computed from a high-speed window."""
    channel_id: str = Field(..., description="Channel identifier")
    timestamp_ns: int = Field(..., description="Center or start monotonic timestamp of window (ns)")
    mean_value: float = Field(..., description="Arithmetic mean of window values")
    min_value: float = Field(..., description="Minimum value within window (shock/dip capture)")
    max_value: float = Field(..., description="Maximum value within window (peak spike capture)")
    rms_value: float = Field(..., description="Root-Mean-Square value of window")
    window_samples: int = Field(..., gt=0, description="Number of raw samples collapsed into this record")
    unit: str = Field(..., description="Engineering or canonical unit")

    model_config = ConfigDict(frozen=True)


class StreamChannelStats(BaseModel):
    """Statistical summary for an individual streamed channel."""
    channel_id: str = Field(..., description="Channel identifier")
    sample_count: int = Field(..., ge=0, description="Total raw samples recorded")
    first_timestamp_ns: Optional[int] = Field(default=None, description="First sample monotonic timestamp (ns)")
    last_timestamp_ns: Optional[int] = Field(default=None, description="Last sample monotonic timestamp (ns)")
    min_value: float = Field(default=0.0, description="Global minimum value recorded")
    max_value: float = Field(default=0.0, description="Global maximum value recorded")
    mean_value: float = Field(default=0.0, description="Global mean value recorded")
    unit: str = Field(default="", description="Engineering unit")

    model_config = ConfigDict(frozen=True)


class StreamingSessionSummary(BaseModel):
    """Complete audit summary for a finalized direct binary streaming session."""
    session_id: str = Field(..., description="Unique streaming session UUID")
    run_id: str = Field(..., description="Associated test run UUID")
    file_path: Path = Field(..., description="Final absolute path of sealed binary container")
    file_size_bytes: int = Field(..., ge=0, description="Size of file on disk in bytes")
    file_sha256: str = Field(..., description="Cryptographic SHA-256 digest of container")
    storage_format: StreamStorageFormat = Field(..., description="Container format used")
    total_samples: int = Field(..., ge=0, description="Sum of raw samples across all channels")
    channels: list[str] = Field(..., description="List of recorded channel identifiers")
    channel_stats: dict[str, StreamChannelStats] = Field(
        default_factory=dict,
        description="Per-channel audit statistics",
    )
    duration_seconds: float = Field(..., ge=0.0, description="Elapsed acquisition duration (seconds)")
    checksum_verified: bool = Field(default=True, description="Whether SHA-256 was verified post-write")
    integrity_status: str = Field(default="VERIFIED", description="Health status string")
    gate_checks: dict[str, bool] = Field(
        default_factory=dict,
        description="Physical validity gate results (G-STREAM-01 to G-STREAM-04)",
    )

    model_config = ConfigDict(frozen=True)
