"""Measurement data contracts for ASTRA-TEST.

Defines:
- Canonical MeasurementRecord typed contract
- Sequence provenance and clock metadata
- Raw and engineering payloads with SI mapping
- Quality flag and status mappings
- DerivedMeasurementRecord for processed data
"""

import math
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from astra_test.contracts.quality_status import QualityClassification, QualityFlag, QualityStatus


class SequenceOrigin(str, Enum):
    """Sequence provenance source."""
    DEVICE = "DEVICE"
    ADAPTER = "ADAPTER"
    IMPORT = "IMPORT"
    CALCULATED = "CALCULATED"
    NONE = "NONE"


def _generate_deterministic_measurement_id(run_id: str, channel_id: str, sequence_number: int) -> str:
    """Generates a stable, reproducible UUIDv5 when an explicit measurement_id is not supplied."""
    key = f"{run_id}:{channel_id}:{sequence_number}"
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, key))


class MeasurementRecord(BaseModel):
    """
    Canonical immutable raw telemetry sample record.
    Maintains 100% backward compatibility with standard test fixtures and pipelines.
    """
    model_config = ConfigDict(frozen=True)

    # Identifiers
    schema_version: str = Field(default="2.0.0", description="Contract revision tag")
    measurement_id: str = Field(
        default="",
        description="Globally unique record identity (UUID). Deterministically generated if omitted."
    )
    run_id: str = Field(..., description="Unique owning test run identifier")
    channel_id: str = Field(..., description="Logical channel identifier (e.g. 'CH-001')")
    sensor_id: str | None = Field(default=None, description="Physical/synthetic transducer identity")
    source_id: str | None = Field(default=None, description="Simulator/import/manual/device source ID")

    # Sequence & Provenance
    sequence_number: int = Field(..., ge=0, description="Monotonic non-negative sequence counter")
    sequence_origin: SequenceOrigin = Field(
        default=SequenceOrigin.ADAPTER,
        description="Origin of sequence number"
    )

    # Timestamps & Clock
    source_timestamp: datetime = Field(
        ...,
        description="Normalized source UTC timestamp (sample generation time)"
    )
    receive_timestamp: datetime = Field(
        ...,
        description="Wall-clock receipt UTC timestamp at ingestion boundary"
    )
    source_timestamp_raw: str | float | None = Field(
        default=None,
        description="Unmodified source timestamp string or hardware counter"
    )
    receive_monotonic_ns: int | None = Field(
        default=None,
        description="Monotonic elapsed clock nanoseconds in host context"
    )
    clock_id: str | None = Field(default=None, description="Device/host clock identifier")

    # Raw Payload
    raw_value: float = Field(..., description="Unmodified acquired raw numeric sample")
    raw_unit: str = Field(default="V", description="Unit reported by transducer/source")
    raw_payload_hash: str | None = Field(default=None, description="SHA-256 of raw frame where applicable")

    # Converted Engineering Payload
    engineering_value: float = Field(..., description="Converted engineering value in canonical SI or configured unit")
    engineering_unit: str = Field(..., description="Engineering unit expression")
    canonical_value: float | None = Field(default=None, description="Value converted to canonical SI unit")
    canonical_unit: str | None = Field(default=None, description="Canonical SI unit identifier (e.g. 'Pa', 'K')")
    transform_chain_id: str | None = Field(default=None, description="Calibration/scaling lineage ID")

    # Quality & Calibration
    quality_status: int | QualityStatus | QualityClassification = Field(
        default=QualityStatus.GOOD,
        description="Quality status bitmask or QualityClassification enum"
    )
    quality_flags: list[QualityFlag] = Field(
        default_factory=list,
        description="List of active QualityFlag enumerated codes"
    )
    calibration_version: str = Field(
        default="CAL-SYNTH-V1.0",
        description="Applied calibration reference tag"
    )

    # Metadata & Ingest
    acquisition_source: str = Field(
        default="SIMULATOR_DETERMINISTIC",
        description="Acquisition adapter source identifier"
    )
    adapter_version: str | None = Field(default="1.0.0", description="Adapter software version")
    firmware_version: str | None = Field(default=None, description="Device firmware version if known")
    batch_id: str | None = Field(default=None, description="Storage write batch identifier")
    ingest_timestamp_utc: datetime | None = Field(
        default=None,
        description="Persistence pipeline receipt timestamp"
    )

    @model_validator(mode="before")
    @classmethod
    def _reconcile_legacy_and_v2_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Deterministic measurement_id generation if absent or empty
            if not data.get("measurement_id"):
                r_id = data.get("run_id", "")
                c_id = data.get("channel_id", "")
                seq = data.get("sequence_number", 0)
                data["measurement_id"] = _generate_deterministic_measurement_id(r_id, c_id, seq)

            # Accept source_timestamp_utc if passed instead of source_timestamp
            if "source_timestamp_utc" in data and "source_timestamp" not in data:
                data["source_timestamp"] = data["source_timestamp_utc"]
            # Accept receive_timestamp_utc if passed instead of receive_timestamp
            if "receive_timestamp_utc" in data and "receive_timestamp" not in data:
                data["receive_timestamp"] = data["receive_timestamp_utc"]
            # Accept calibration_id if passed instead of calibration_version
            if "calibration_id" in data and "calibration_version" not in data:
                data["calibration_version"] = data["calibration_id"]
            # Populate quality_flags from integer bitmask if quality_flags is empty
            if "quality_status" in data and not data.get("quality_flags"):
                qs = data["quality_status"]
                if isinstance(qs, int):
                    try:
                        flag_enum = QualityStatus(qs)
                        data["quality_flags"] = flag_enum.to_quality_flags()
                    except Exception:
                        data["quality_flags"] = []
                elif isinstance(qs, str):
                    try:
                        data["quality_flags"] = [QualityFlag(qs)]
                    except ValueError:
                        data["quality_flags"] = []

            # Coerce string flags to QualityFlag enum instances
            if "quality_flags" in data and isinstance(data["quality_flags"], list):
                coerced_flags = []
                for f in data["quality_flags"]:
                    if isinstance(f, QualityFlag):
                        coerced_flags.append(f)
                    elif isinstance(f, str):
                        try:
                            coerced_flags.append(QualityFlag(f))
                        except ValueError:
                            pass
                data["quality_flags"] = coerced_flags
        return data

    @field_validator("source_timestamp", "receive_timestamp", "ingest_timestamp_utc", mode="after")
    @classmethod
    def _validate_utc_timezone(cls, v: datetime | None) -> datetime | None:
        if v is None:
            return v
        if v.tzinfo is None:
            raise ValueError("Timestamp must be a timezone-aware UTC datetime (got naive datetime without tzinfo)")
        offset = v.utcoffset()
        if offset is None or offset.total_seconds() != 0:
            raise ValueError(f"Timestamp must be in UTC timezone (offset=0), got offset {offset}")
        return v

    @model_validator(mode="after")
    def _validate_finite_values_and_quality(self) -> "MeasurementRecord":
        raw_finite = math.isfinite(self.raw_value)
        eng_finite = math.isfinite(self.engineering_value)

        if not raw_finite or not eng_finite:
            has_non_finite_flag = QualityFlag.NON_FINITE in self.quality_flags
            has_non_finite_status = False
            if isinstance(self.quality_status, int):
                has_non_finite_status = bool(self.quality_status & QualityStatus.NON_FINITE)
            elif isinstance(self.quality_status, QualityClassification):
                has_non_finite_status = (self.quality_status == QualityClassification.INVALID)

            if not (has_non_finite_flag or has_non_finite_status):
                raise ValueError(
                    f"Non-finite measurement value (raw={self.raw_value}, eng={self.engineering_value}) "
                    f"is strictly rejected unless accompanied by QualityFlag.NON_FINITE or QualityStatus.NON_FINITE."
                )
        return self

    @property
    def source_timestamp_utc(self) -> datetime:
        """UTC alias for source_timestamp."""
        return self.source_timestamp

    @property
    def receive_timestamp_utc(self) -> datetime:
        """UTC alias for receive_timestamp."""
        return self.receive_timestamp

    @property
    def calibration_id(self) -> str:
        """Alias for calibration_version."""
        return self.calibration_version


class DerivedMeasurementRecord(BaseModel):
    """
    Separately stored processed/filtered measurement record.
    Raw records are never overwritten.
    """
    model_config = ConfigDict(frozen=True)

    run_id: str = Field(..., description="Associated run ID")
    channel_id: str = Field(..., description="Channel ID")
    sequence_number: int = Field(..., description="Source raw sequence number")
    timestamp: datetime = Field(..., description="Timestamp of the sample (UTC)")
    derived_value: float = Field(..., description="Filtered or calculated value")
    derived_unit: str = Field(..., description="Physical engineering unit")
    transform_id: str = Field(..., description="Identifier of algorithm/filter applied")
    processing_version: str = Field(default="1.0.0", description="Version of processing code")
    parent_measurement_id: str | None = Field(default=None, description="UUID of source raw measurement")
    uncertainty_estimate: float | None = Field(default=None, description="Propagated numerical uncertainty if known")


class TimebaseDescriptor(BaseModel):
    """
    Timebase contract per REQ-TIME-001 and DATA_CONTRACTS.md Section 2.2.
    Governs clock source, nominal rate, synchronization, and epoch.
    """
    model_config = ConfigDict(frozen=True)

    timebase_id: str = Field(..., description="Unique timebase identifier, e.g., 'TB-CDAQ9189-CHAS1'")
    source_device_id: str = Field(default="CHASSIS-01", description="Device providing the sample clock")
    clock_source: str = Field(default="INTERNAL", description="INTERNAL, BACKPLANE, TSN_IEEE802_1AS, PFI0")
    nominal_rate_hz: float = Field(..., gt=0.0, description="Nominal sampling rate in Hertz")
    is_uniform: bool = Field(default=True, description="True if fixed interval; False for event/asynchronous")
    epoch_utc: str | None = Field(default=None, description="ISO-8601 UTC anchor timestamp where known")
    drift_ppm: float | None = Field(default=None, description="Estimated clock drift in parts-per-million")
    sync_status: str = Field(default="FREE_RUNNING", description="FREE_RUNNING, TSN_LOCKED, GPS_LOCKED, UNKNOWN")

    @model_validator(mode="before")
    @classmethod
    def _reconcile_timebase_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "epoch_anchor_utc" in data and "epoch_utc" not in data:
                data["epoch_utc"] = data["epoch_anchor_utc"]
            if "is_synchronized" in data and "sync_status" not in data:
                data["sync_status"] = "TSN_LOCKED" if data["is_synchronized"] else "FREE_RUNNING"
            if "source_device_id" not in data:
                data["source_device_id"] = data.get("timebase_id", "CHASSIS-01")
            if "clock_source" not in data:
                domain = data.get("domain", "")
                data["clock_source"] = "TSN_IEEE802_1AS" if "802" in str(domain) or "TSN" in str(domain) else "INTERNAL"
        return data

    @property
    def is_synchronized(self) -> bool:
        """True if clock is actively locked to a master standard."""
        return self.sync_status in ("TSN_LOCKED", "GPS_LOCKED", "LOCKED")

    @property
    def domain(self) -> str:
        """Clock domain description."""
        if "TSN" in self.clock_source or "802" in self.clock_source or self.sync_status == "TSN_LOCKED":
            return "IEEE-802.1AS-PTP"
        return "LOCAL_INTERNAL"


class SampleChunkContract(BaseModel):
    """
    Homogeneous chunk contract for high-speed acquisition and streaming (REQ-DATA-001).
    Transfers and stores contiguous memory chunks with cryptographic verification.
    """
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    schema_version: int = Field(default=2, description="Chunk contract version")
    chunk_id: str = Field(..., description="Unique chunk UUID")
    run_id: str = Field(..., description="Test run UUID")
    source_id: str = Field(..., description="Acquisition device/adapter identifier")
    channel_id: str = Field(..., description="Stable channel identifier")
    timebase_id: str = Field(..., description="Timebase identifier governing this chunk")
    first_sequence: int = Field(..., ge=0, description="Sequence counter of first sample in chunk")
    sample_count: int = Field(..., gt=0, description="Number of samples contained in this chunk")
    dtype: str = Field(..., description="NumPy dtype string, e.g. '<f8', '<f4', '<i4'")
    values: Any = Field(..., description="Contiguous numeric array or memoryview")
    timestamps_ns: Any | None = Field(default=None, description="Contiguous uint64 array of sample timestamps (or None if uniform)")
    quality_flags: Any | None = Field(default=None, description="Contiguous uint32 array of bitmask flags")
    canonical_unit: str = Field(..., description="UCUM-compliant canonical SI unit (e.g. 'Pa', 'K', 'V')")
    payload_sha256: str = Field(..., description="Hex SHA-256 digest of raw binary array")
    acquisition_metadata_ref: str | None = Field(default=None, description="Reference to run/device snapshot")

