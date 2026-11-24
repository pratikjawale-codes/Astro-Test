"""Data contracts for Technical Reporting and Export Engine.

Defines:
- Report template types (Executive and Detailed Engineering)
- Report configuration options
- Full reproducibility report manifests with SHA-256 integrity
"""

import uuid
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ReportTemplateType(str, Enum):
    """The two selectable report templates."""
    EXECUTIVE = "EXECUTIVE"
    DETAILED_ENGINEERING = "DETAILED_ENGINEERING"


class ReportConfig(BaseModel):
    """
    Configuration options for generating engineering test reports and export bundles.
    Conforms to REQ-REP-001/002.
    """
    model_config = ConfigDict(frozen=True)

    run_id: str = Field(..., description="Target test run identifier")
    template_type: ReportTemplateType = Field(
        default=ReportTemplateType.DETAILED_ENGINEERING,
        description="Selectable report template: EXECUTIVE or DETAILED_ENGINEERING"
    )
    operator: str = Field(default="Test Operator", description="Operator / author generating the report")
    title: str = Field(default="ASTRO-TEST Telemetry & Advisory Monitoring Report", description="Document title")
    include_plots: bool = Field(default=True, description="Whether to render and embed static signal trend plots")
    include_events: bool = Field(default=True, description="Whether to include alarm and event lifecycle history")
    include_stats: bool = Field(default=True, description="Whether to include comprehensive signal statistics")
    include_rules: bool = Field(default=True, description="Whether to include active alarm rule configuration snapshot")
    include_materials: bool = Field(default=True, description="Whether to include material provenance and caveats")
    include_calculations: bool = Field(default=True, description="Whether to include engineering calculations and readiness status")
    use_canonical_si: bool = Field(default=False, description="Whether to format report in canonical SI units (Pa, K, m/s²)")
    output_path: Path | None = Field(default=None, description="Custom target destination path")
    generation_timestamp: datetime | None = Field(
        default=None,
        description="Optional fixed generation timestamp for deterministic report re-compilation and verification",
    )


class ReportManifest(BaseModel):
    """
    Comprehensive provenance and audit manifest for a generated report or export bundle.
    Provides full content-level reproducibility metadata.
    """
    model_config = ConfigDict(frozen=True)

    report_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Globally unique report UUID"
    )
    run_id: str = Field(..., description="Primary test run identifier")
    run_ids: list[str] = Field(
        default_factory=list,
        description="All referenced test run IDs (e.g. for comparisons)"
    )
    template_type: ReportTemplateType = Field(
        default=ReportTemplateType.DETAILED_ENGINEERING,
        description="Template used: EXECUTIVE or DETAILED_ENGINEERING"
    )
    template_version: str = Field(default="1.0.0", description="Template specification version")
    file_path: str = Field(..., description="Absolute path of the generated artifact")
    file_type: str = Field(..., description="Artifact category: 'PDF_REPORT' or 'CSV_BUNDLE'")
    file_size_bytes: int = Field(..., ge=0, description="Size of generated file in bytes")
    sha256_checksum: str = Field(..., description="Cryptographic SHA-256 hash of the generated file")
    generated_timestamp: datetime = Field(..., description="Generation timestamp in UTC")
    operator: str = Field(..., description="Operator name recorded at generation time")
    software_version: str = Field(default="0.1.0", description="ASTRO-TEST software version")
    schema_version: str = Field(default="2.0.0", description="Storage and contract schema version")
    dependency_lock_hash: str | None = Field(default=None, description="Hash of active dependency manifest")

    # Counts & Telemetry Coverage
    total_records: int = Field(default=0, ge=0, description="Total measurement records covered")
    raw_row_count: int = Field(default=0, ge=0, description="Total raw sample rows processed")
    derived_row_count: int = Field(default=0, ge=0, description="Total derived sample rows generated")
    channels: list[str] = Field(default_factory=list, description="List of channel IDs included")

    # Traceability & Lineage Linkages
    source_file_hashes: list[str] = Field(default_factory=list, description="Hashes of imported or replayed source files")
    source_file_path: str | None = Field(default=None, description="Path to primary imported or replayed source file")
    archived_source_path: str | None = Field(default=None, description="Path to byte-for-byte controlled archival copy")
    original_source_path: str | None = Field(default=None, description="Path to original source file before archival")
    processing_analysis_ids: list[str] = Field(default_factory=list, description="Analysis result IDs referenced")
    formula_ids_versions: list[str] = Field(default_factory=list, description="Formula IDs and versions used in report")
    material_property_ids: list[str] = Field(default_factory=list, description="Material property record IDs cited")
    model_manifest_ids: list[str] = Field(default_factory=list, description="ML model manifest IDs if ML included")
    event_rule_versions: list[str] = Field(default_factory=list, description="Active event/alarm rule versions")
    warnings: list[str] = Field(default_factory=list, description="All data gaps, quality warnings, or unverified caveats")
    reviewer_annotation: str | None = Field(default=None, description="Optional sign-off annotation or comment")
    digital_signature_hex: str | None = Field(default=None, description="Ed25519 digital signature hex (Phase 7.4)")
    digital_signature_public_key: str | None = Field(default=None, description="Ed25519 public key hex of signer")
    digital_signature_signer: str | None = Field(default=None, description="Signer identity and authorization tier")
    reproducibility_mode: str = Field(
        default="CONTENT_LEVEL",
        description="CONTENT_LEVEL: tables and plots match within tolerance; BYTE_LEVEL: exact byte match"
    )
    is_synthetic: bool = Field(default=True, description="Confirms data source is synthetic benchmark")

    @model_validator(mode="before")
    @classmethod
    def _reconcile_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Auto-populate run_ids from run_id if empty
            if "run_id" in data and not data.get("run_ids"):
                data["run_ids"] = [data["run_id"]]
            # Auto-populate raw_row_count from total_records if not set
            if "total_records" in data and not data.get("raw_row_count"):
                data["raw_row_count"] = data["total_records"]
            elif "raw_row_count" in data and not data.get("total_records"):
                data["total_records"] = data["raw_row_count"]
        return data
