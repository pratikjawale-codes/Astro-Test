"""Interchange contracts for standardized DAQ archival, columnar analytics, and audit loss reporting.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
Requirements: REQ-IO-001 (ASAM MDF4 and Apache Parquet with Interchange Loss Reports).
"""

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field


class InterchangeFormat(str, Enum):
    """Supported file interchange formats."""
    CSV = "CSV"
    ASAM_MDF4 = "ASAM_MDF4"
    APACHE_PARQUET = "APACHE_PARQUET"
    JSON = "JSON"


class InterchangeOperation(str, Enum):
    """File interchange operation type."""
    IMPORT = "IMPORT"
    EXPORT = "EXPORT"


class InterchangeLossReport(BaseModel):
    """
    Detailed metadata mapping and loss audit report for import/export operations (REQ-IO-001, Master Spec 13.2).
    Every file import and export operation produces this report detailing preserved,
    transformed, omitted, and unsupported fields, along with cryptographic digests.
    """
    model_config = ConfigDict(frozen=True)

    operation: str = Field(default="IMPORT", description="IMPORT or EXPORT")
    file_format: str = Field(default="CSV", description="Format name (CSV, ASAM_MDF4, APACHE_PARQUET, JSON)")
    source_file: str = Field(..., description="Name or path of the input or source file")
    source_file_sha256: str = Field(..., description="Cryptographic SHA-256 digest of original input")
    destination_file: Optional[str] = Field(default=None, description="Path of target/destination file")
    destination_file_sha256: Optional[str] = Field(default=None, description="SHA-256 digest of destination file")
    total_records_processed: int = Field(default=0, ge=0, description="Total sample records extracted or written")
    channels_detected: list[str] = Field(default_factory=list, description="List of channel keys involved")
    fields_preserved: list[str] = Field(default_factory=list, description="Fields cleanly preserved")
    fields_transformed: list[str] = Field(default_factory=list, description="Fields scaled, resampled, or unpivoted")
    fields_omitted: list[str] = Field(default_factory=list, description="Unrecognized or extraneous fields dropped")
    fields_unsupported: list[str] = Field(default_factory=list, description="Requested properties not supported by format")
    validation_warnings: list[str] = Field(default_factory=list, description="Non-fatal warnings encountered during operation")
    is_lossless: bool = Field(default=True, description="True ONLY if zero measurement data or time relationships were lost")
    timestamp_utc: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    metadata_snapshot: Optional[dict[str, Any]] = Field(default=None, description="Arbitrary extra metadata snapshot")

    @classmethod
    def create_lossless(
        cls,
        operation: str,
        file_format: str,
        source_file: str,
        source_file_sha256: str,
        total_records_processed: int,
        channels_detected: list[str],
        fields_preserved: list[str],
        destination_file: Optional[str] = None,
        destination_file_sha256: Optional[str] = None,
        fields_transformed: Optional[list[str]] = None,
        metadata_snapshot: Optional[dict[str, Any]] = None,
    ) -> "InterchangeLossReport":
        """Factory method to construct a verified lossless report."""
        return cls(
            operation=operation,
            file_format=file_format,
            source_file=source_file,
            source_file_sha256=source_file_sha256,
            destination_file=destination_file,
            destination_file_sha256=destination_file_sha256,
            total_records_processed=total_records_processed,
            channels_detected=channels_detected,
            fields_preserved=fields_preserved,
            fields_transformed=fields_transformed or [],
            fields_omitted=[],
            fields_unsupported=[],
            validation_warnings=[],
            is_lossless=True,
            metadata_snapshot=metadata_snapshot,
        )
