"""Data contracts for Stage 8 Technical Reporting and Export Engine."""

from datetime import datetime
from pathlib import Path
from pydantic import BaseModel, ConfigDict, Field


class ReportConfig(BaseModel):
    """
    Configuration options for generating engineering test reports and export bundles.
    Conforms to REQ-REP-001 and REQ-REP-002.
    """
    model_config = ConfigDict(frozen=True)

    run_id: str = Field(..., description="Target test run identifier")
    operator: str = Field(default="Test Operator", description="Operator / author generating the report")
    title: str = Field(default="ASTRA-TEST Telemetry & Advisory Monitoring Report", description="Document title")
    include_plots: bool = Field(default=True, description="Whether to render and embed static signal trend plots")
    include_events: bool = Field(default=True, description="Whether to include alarm and event lifecycle history")
    include_stats: bool = Field(default=True, description="Whether to include comprehensive signal statistics")
    include_rules: bool = Field(default=True, description="Whether to include active alarm rule configuration snapshot")
    output_path: Path | None = Field(default=None, description="Custom target destination path")
    generation_timestamp: datetime | None = Field(
        default=None,
        description="Optional fixed generation timestamp for deterministic report re-compilation and verification",
    )


class ReportManifest(BaseModel):
    """
    Provenance and audit manifest for a generated report or export bundle.
    Conforms to NFR-004 (Reproducibility & Traceability) and NFR-005 (Auditability).
    """
    model_config = ConfigDict(frozen=True)

    run_id: str = Field(..., description="Associated test run identifier")
    file_path: str = Field(..., description="Absolute path of the generated artifact")
    file_type: str = Field(..., description="Artifact category: 'PDF_REPORT' or 'CSV_BUNDLE'")
    file_size_bytes: int = Field(..., ge=0, description="Size of generated file in bytes")
    sha256_checksum: str = Field(..., description="Cryptographic SHA-256 hash of the generated file")
    generated_timestamp: datetime = Field(..., description="Generation timestamp in UTC")
    operator: str = Field(..., description="Operator name recorded at generation time")
    software_version: str = Field(default="0.1.0", description="ASTRA-TEST software version")
    total_records: int = Field(default=0, ge=0, description="Total measurement records covered")
    is_synthetic: bool = Field(default=True, description="Confirms data source is synthetic benchmark")
