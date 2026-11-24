"""Validation policy configuration for ASTRO-TEST telemetry ingestion."""

from pydantic import BaseModel, Field


class ValidationPolicy(BaseModel):
    """
    Thresholds and settings governing ingestion telemetry validation checks.
    """
    max_future_skew_seconds: float = Field(
        default=1.0,
        description="Allowable tolerance for source clock ahead of receive clock",
    )
    max_latency_seconds: float = Field(
        default=5.0,
        description="Maximum allowable transmission latency before flagging stale",
    )
    stale_timeout_seconds: float = Field(
        default=2.0,
        description="Duration without telemetry before channel is marked offline/stale",
    )
    flatline_window_size: int = Field(
        default=10,
        ge=3,
        description="Number of consecutive samples evaluated for zero-variance flatline",
    )
    flatline_variance_threshold: float = Field(
        default=1e-6,
        description="Variance threshold below which signal is considered flatlined",
    )
    enforce_unit_consistency: bool = Field(
        default=True,
        description="Whether to reject or flag payloads with mismatched units",
    )
    enforce_monotonic_sequence: bool = Field(
        default=True,
        description="Whether to flag non-monotonic sequence numbers",
    )
