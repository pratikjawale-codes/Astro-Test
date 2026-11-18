"""Measurement data contracts for ASTRA-TEST."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class MeasurementRecord(BaseModel):
    """
    Immutable raw telemetry sample record.
    Adheres strictly to Blueprint Section 05 & 22 minimum fields:
    run_id, channel_id, sensor_id, sequence_number, source_timestamp,
    receive_timestamp, raw_value, raw_unit, engineering_value,
    engineering_unit, quality_status, calibration_version,
    acquisition_source, schema_version.
    """
    model_config = ConfigDict(frozen=True)

    run_id: str = Field(..., description="Unique test run identifier")
    channel_id: str = Field(..., description="Channel ID (e.g. 'CH-001')")
    sensor_id: str = Field(..., description="Sensor ID (e.g. 'PT-SYNTH-01')")
    sequence_number: int = Field(..., ge=0, description="Strictly monotonic sample sequence number")
    source_timestamp: datetime = Field(..., description="Sample generation timestamp (UTC)")
    receive_timestamp: datetime = Field(..., description="Ingestion timestamp at software boundary (UTC)")
    raw_value: float = Field(..., description="Raw digitized sample (e.g. Volts or ADC counts)")
    raw_unit: str = Field(..., description="Unit of raw measurement (e.g. 'V')")
    engineering_value: float = Field(..., description="Value converted to physical engineering units")
    engineering_unit: str = Field(..., description="Physical unit (e.g. 'kPa', '°C', 'm/s²', 'L/min')")
    quality_status: int = Field(default=0, description="Bitmask of data quality flags (0 = GOOD)")
    calibration_version: str = Field(default="CAL-SYNTH-V1.0", description="Calibration curve version tag")
    acquisition_source: str = Field(default="SIMULATOR_DETERMINISTIC", description="Source adapter name")
    schema_version: str = Field(default="1.0.0", description="Schema specification version")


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
