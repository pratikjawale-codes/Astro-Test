# ASTRA-TEST — Data Contracts Specification

**Document ID:** DC-ASTRA-001  
**Version:** 1.0.0-DRAFT  
**Status:** DRAFT FOR APPROVAL (Stage 0 Deliverable)  
**Date:** 18 November 2026  
**Author:** Lead Software & Systems Engineer (Coding Agent)  
**Governance Authority:** Blueprint Section 05, 11, 22; Python-First Addendum Section 1, 7

---

## 1. Overview
This document specifies the exact schemas, field types, validation rules, and immutability invariants for all data entities within **ASTRA-TEST**. All models will be implemented in Python using **Pydantic (v2)** or standard **dataclasses** with explicit type annotations and runtime validation.

---

## 2. Telemetry Measurement Contracts

### 2.1 MeasurementRecord (Raw Ingested Sample)
Every incoming sensor sample must produce an immutable `MeasurementRecord`. Once written, raw records are **never modified or overwritten**.

```python
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field

class MeasurementRecord(BaseModel):
    """
    Immutable raw telemetry sample record.
    Matches Blueprint Section 05 & 22 minimum contract.
    """
    run_id: str = Field(..., description="Unique test run identifier (UUID or formatted string)")
    channel_id: str = Field(..., description="Unique channel identifier, e.g., 'CH-001'")
    sensor_id: str = Field(..., description="Physical or synthetic sensor identifier, e.g., 'PT-01-SN482'")
    sequence_number: int = Field(..., ge=0, description="Strictly monotonic sample sequence counter")
    source_timestamp: datetime = Field(..., description="Timestamp at sample generation / DAQ ADC clock (UTC)")
    receive_timestamp: datetime = Field(..., description="Timestamp when ingested by the application boundary (UTC)")
    raw_value: float = Field(..., description="Raw digitized value directly from ADC or generator (e.g. Volts, Counts, raw synthetic)")
    raw_unit: str = Field(..., description="Unit of the raw signal, e.g. 'V', 'counts', 'mA'")
    engineering_value: float = Field(..., description="Calibrated / converted value in physical engineering units")
    engineering_unit: str = Field(..., description="Standard engineering unit, e.g. 'kPa', 'bar', '°C', 'm/s²'")
    quality_status: int = Field(default=0, description="Bitmask of quality inspection flags (0 = GOOD)")
    calibration_version: str = Field(..., description="Version tag of calibration curve used for conversion")
    acquisition_source: str = Field(..., description="Source driver/adapter name, e.g., 'SIMULATOR_DETERMINISTIC', 'CSV_REPLAY'")
    schema_version: str = Field(default="1.0.0", description="Data contract schema version")

    class Config:
        frozen = True  # Enforce runtime immutability
```

### 2.2 DerivedMeasurementRecord (Processed / Filtered Data)
Any software transformation (filtering, moving average, detrending) creates a separate derived record:

```python
class DerivedMeasurementRecord(BaseModel):
    """
    Derived or digitally filtered measurement record.
    Raw records are never overwritten.
    """
    derived_id: Optional[int] = Field(default=None, description="Database auto-increment primary key")
    run_id: str = Field(..., description="Associated run ID")
    channel_id: str = Field(..., description="Channel ID")
    sequence_number: int = Field(..., description="Corresponds to source raw sequence number")
    timestamp: datetime = Field(..., description="Timestamp of the sample (UTC)")
    derived_value: float = Field(..., description="Filtered or computed value")
    derived_unit: str = Field(..., description="Unit of derived value")
    transform_id: str = Field(..., description="Transform identifier, e.g. 'BUTTERWORTH_LOWPASS_10HZ'")
    processing_version: str = Field(..., description="Software/algorithm version producing this value")
```

---

## 3. Data Quality Status Bitmask (QualityStatus)

Telemetry samples carry an integer bitmask (`quality_status`) documenting data integrity:

| Bit | Hex Value | Name | Description | Policy / Impact |
| :---: | :---: | :--- | :--- | :--- |
| **0** | `0x0000` | `GOOD` | Sample is nominal, finite, valid timestamps, sequential. | Plotted and analyzed normally. |
| **1** | `0x0001` | `OUT_OF_RANGE` | Value exceeds documented sensor physical range limits. | Flagged; excluded from clean statistical baselines. |
| **2** | `0x0002` | `NON_FINITE` | Value is NaN, +Inf, or -Inf. | Flagged; rejected by numerical transforms. |
| **3** | `0x0004` | `DUPLICATE_SEQ` | Sequence number already received for this channel. | Flagged; stored for audit; excluded from FFT/PSD. |
| **4** | `0x0008` | `OUT_OF_ORDER` | Sequence number or timestamp arrived earlier than prior sample. | Flagged; preserved raw; recorded in quality metrics. |
| **5** | `0x0010` | `MISSING_SEQ` | Gap detected between consecutive sequence numbers. | Flagged on subsequent sample; counts missing data. |
| **6** | `0x0020` | `TIME_SKEW_FUTURE` | Source timestamp is in the future relative to receive clock ($>\Delta t_{\text{tol}}$). | Flagged as clock skew anomaly. |
| **7** | `0x0040` | `STALE_DROPOUT` | No sample arrived within timeout window ($T_{\text{timeout}}$). | Marked STALE; UI indicates channel offline. |
| **8** | `0x0080` | `FLATLINE` | Value is completely unchanging over sliding window $N$. | Flagged as possible stuck sensor or ADC lockup. |
| **9** | `0x0100` | `MALFORMED` | Payload corrupted or failed schema conversion. | Stored in error log; rejected from time-series stream. |

---

## 4. Channel Configuration Contract (ChannelConfig)

Each sensor channel is governed by an explicit configuration snapshot:

```python
class ChannelConfig(BaseModel):
    """
    Static and operational metadata for a single data channel.
    """
    channel_id: str = Field(..., pattern=r"^CH-\d{3}$", description="e.g. 'CH-001'")
    label: str = Field(..., description="Human-readable channel name, e.g. 'Chamber Pressure'")
    quantity: str = Field(..., description="Physical quantity: Pressure, Temperature, Vibration, Flow")
    raw_unit: str = Field(..., description="e.g. 'V'")
    engineering_unit: str = Field(..., description="e.g. 'kPa'")
    expected_sample_rate_hz: float = Field(..., gt=0.0, description="Configured sampling frequency")
    min_range: float = Field(..., description="Minimum valid engineering limit")
    max_range: float = Field(..., description="Maximum valid engineering limit")
    sensor_id: str = Field(..., description="Linked sensor ID")
    source_adapter: str = Field(..., description="e.g. 'SIMULATOR_DETERMINISTIC'")
    calibration_version: str = Field(default="CAL-V1.0", description="Active calibration record version")
    enabled: bool = Field(default=True, description="Whether channel is acquired during run")
    is_synthetic: bool = Field(default=True, description="Must remain True for this prototype")
```

### Initial Illustrative Synthetic Channels (Blueprint Section 05)
1. **CH-001**: `Chamber Pressure (Synthetic)` | Quantity: `Pressure` | Raw: `V` | Eng: `kPa` | Range: `0.0` to `10000.0 kPa` | Rate: `100.0 Hz`
2. **CH-002**: `Feedline Temperature (Synthetic)` | Quantity: `Temperature` | Raw: `V` | Eng: `°C` | Range: `-200.0` to `+300.0 °C` | Rate: `10.0 Hz`
3. **CH-003**: `Turbopump Vibration (Synthetic)` | Quantity: `Vibration` | Raw: `V` | Eng: `m/s²` | Range: `-500.0` to `+500.0 m/s²` | Rate: `500.0 Hz`
4. **CH-004**: `Propellant Flow (Synthetic)` | Quantity: `Flow` | Raw: `V` | Eng: `L/min` | Range: `0.0` to `500.0 L/min` | Rate: `50.0 Hz`

*Note: All channels are illustrative synthetic placeholders and do not represent internal Astrobase specifications.*

---

## 5. Test Run Lifecycle Contract (TestRunRecord)

### 5.1 State Machine
```mermaid
stateDiagram-v2
    [*] --> CONFIGURED: Create Run
    CONFIGURED --> RUNNING: Start Recording
    RUNNING --> PAUSED: Pause Acquisition
    PAUSED --> RUNNING: Resume Acquisition
    RUNNING --> STOPPING: Stop Request
    PAUSED --> STOPPING: Stop Request
    STOPPING --> COMPLETED: Normal Run Termination
    STOPPING --> ABORTED: Abnormal Abort
    COMPLETED --> [*]
    ABORTED --> [*]
```

### 5.2 TestRunRecord Schema
```python
from enum import Enum

class RunState(str, Enum):
    CONFIGURED = "CONFIGURED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    STOPPING = "STOPPING"
    COMPLETED = "COMPLETED"
    ABORTED = "ABORTED"

class TestRunRecord(BaseModel):
    """
    Master metadata record for an individual test run execution.
    """
    run_id: str = Field(..., description="Unique run identifier (e.g. 'RUN-20261118-001')")
    name: str = Field(..., description="Descriptive run name")
    operator: str = Field(..., description="Name or ID of test operator")
    test_plan_version: str = Field(..., description="Test plan identifier/version")
    software_version: str = Field(..., description="Git commit hash / release version of ASTRA-TEST")
    start_time: Optional[datetime] = Field(default=None, description="UTC start of acquisition")
    end_time: Optional[datetime] = Field(default=None, description="UTC closure of run")
    status: RunState = Field(default=RunState.CONFIGURED, description="Current run lifecycle state")
    config_snapshot_json: str = Field(..., description="Serialized JSON snapshot of all active channel configs and rules")
    total_samples_acquired: int = Field(default=0, ge=0)
    total_missing_samples: int = Field(default=0, ge=0)
    total_duplicate_samples: int = Field(default=0, ge=0)
    total_events_triggered: int = Field(default=0, ge=0)
    notes: Optional[str] = Field(default=None, description="General post-test operator remarks")
    is_synthetic: bool = Field(default=True, description="Strictly True for prototype")
```

---

## 6. Advisory Alarm & Event Contract (EventRecord)

### 6.1 Event Lifecycle State Machine
```mermaid
stateDiagram-v2
    [*] --> ACTIVE: Condition persists > T_persist
    ACTIVE --> ACKNOWLEDGED: Operator acknowledges (adds operator_id + timestamp)
    ACTIVE --> CLEARED: Value returns past threshold - hysteresis
    ACKNOWLEDGED --> CLEARED: Value returns past threshold - hysteresis
    CLEARED --> REVIEWED: Post-run engineering review & annotation
    REVIEWED --> [*]
```

### 6.2 EventRecord Schema
```python
class EventSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"

class EventLifecycleState(str, Enum):
    ACTIVE = "ACTIVE"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    CLEARED = "CLEARED"
    REVIEWED = "REVIEWED"

class EventRecord(BaseModel):
    """
    Advisory monitoring event record.
    SAFETY NOTE: Alarms are advisory only and possess no hardware actuation or abort authority.
    """
    event_id: str = Field(..., description="Unique event identifier (e.g. 'EVT-000492')")
    run_id: str = Field(..., description="Associated run ID")
    channel_id: Optional[str] = Field(default=None, description="Associated channel ID (None for system events)")
    rule_id: str = Field(..., description="ID of triggering alarm rule")
    rule_version: str = Field(..., description="Version of the evaluated alarm rule")
    event_type: str = Field(..., description="THRESHOLD_HIGH, THRESHOLD_LOW, ROC_HIGH, DROPOUT, FLATLINE")
    severity: EventSeverity = Field(..., description="INFO, WARNING, or CRITICAL")
    detected_timestamp: datetime = Field(..., description="Timestamp when persistence criterion met (UTC)")
    cleared_timestamp: Optional[datetime] = Field(default=None, description="Timestamp when condition normalized (UTC)")
    observed_value: float = Field(..., description="Sensor value at time of trigger")
    configured_limit: float = Field(..., description="Threshold that was violated")
    lifecycle_status: EventLifecycleState = Field(default=EventLifecycleState.ACTIVE)
    acknowledgement_actor: Optional[str] = Field(default=None, description="Operator who acknowledged event")
    acknowledgement_timestamp: Optional[datetime] = Field(default=None, description="Timestamp of acknowledgement (UTC)")
    review_note: Optional[str] = Field(default=None, description="Post-test engineering evaluation notes")
    schema_version: str = Field(default="1.0.0")
```

---

## 7. Audit & Annotation Contracts

### 7.1 RunAnnotation
```python
class RunAnnotation(BaseModel):
    annotation_id: Optional[int] = Field(default=None)
    run_id: str = Field(...)
    timestamp: datetime = Field(..., description="Timestamp of annotation (UTC)")
    relative_time_s: float = Field(..., description="Seconds since run start")
    author: str = Field(..., description="Operator or engineer ID")
    annotation_type: str = Field(..., description="PHASE_MARKER, OPERATOR_NOTE, QUALITY_FLAG")
    note: str = Field(...)
```

### 7.2 AuditEvent
```python
class AuditEvent(BaseModel):
    audit_id: Optional[int] = Field(default=None)
    actor: str = Field(..., description="User ID, process, or system component")
    action: str = Field(..., description="CONFIG_EDIT, ALARM_ACK, RUN_START, RUN_STOP, REPORT_GEN")
    object_type: str = Field(..., description="CHANNEL, RUN, RULE, REPORT, SYSTEM")
    object_id: str = Field(..., description="ID of affected entity")
    timestamp: datetime = Field(..., description="UTC timestamp of the action")
    before_state: Optional[str] = Field(default=None, description="JSON state prior to change")
    after_state: Optional[str] = Field(default=None, description="JSON state after change")
    reason: Optional[str] = Field(default=None, description="Justification supplied by actor")
```
