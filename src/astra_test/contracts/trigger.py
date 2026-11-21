"""Deterministic Trigger Engine data contracts for ASTRA-TEST.

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 8.2).
Requirement: REQ-TRIG-001 (Deterministic Pre/Post Trigger Capture Boundaries).
"""

import hashlib
import json
from datetime import datetime
from enum import Enum
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

from astra_test.contracts.measurement import MeasurementRecord


class TriggerType(str, Enum):
    """Supported deterministic trigger conditions."""
    EDGE_RISING = "EDGE_RISING"
    EDGE_FALLING = "EDGE_FALLING"
    WINDOW_ENTER = "WINDOW_ENTER"
    WINDOW_EXIT = "WINDOW_EXIT"
    SLOPE = "SLOPE"
    PULSE_WIDTH = "PULSE_WIDTH"
    DELTA = "DELTA"


class TriggerState(str, Enum):
    """Lifecycle states of an active trigger detector."""
    ARMED = "ARMED"
    TRIGGERED = "TRIGGERED"
    CAPTURING = "CAPTURING"
    COMPLETED = "COMPLETED"
    RESET = "RESET"


class TriggerRearmMode(str, Enum):
    """Trigger rearm behaviors."""
    SINGLE = "SINGLE"
    AUTO_REARM = "AUTO_REARM"


class TriggerConfig(BaseModel):
    """
    Configuration descriptor for a deterministic trigger rule.
    """
    model_config = ConfigDict(frozen=True)

    trigger_id: str = Field(..., description="Unique trigger identifier (e.g. 'TRIG-PRESS-IGN')")
    name: str = Field(..., description="Descriptive trigger label")
    source_channel_id: str = Field(..., description="Channel evaluated for trigger criteria")
    trigger_type: TriggerType = Field(..., description="Trigger criteria mode")
    threshold_primary: float = Field(..., description="Primary trigger threshold level")
    threshold_secondary: float | None = Field(
        default=None,
        description="Secondary threshold level (e.g. window lower limit or pulse max width)"
    )
    pre_trigger_samples: int = Field(
        default=50,
        ge=0,
        description="Count of historical samples captured prior to trigger instant"
    )
    post_trigger_samples: int = Field(
        default=50,
        ge=0,
        description="Count of subsequent samples captured after trigger instant"
    )
    rearm_mode: TriggerRearmMode = Field(
        default=TriggerRearmMode.SINGLE,
        description="SINGLE capture or continuous AUTO_REARM"
    )
    hysteresis: float = Field(
        default=0.0,
        ge=0.0,
        description="Noise rejection hysteresis band around threshold"
    )
    min_pulse_duration_s: float | None = Field(
        default=None,
        ge=0.0,
        description="Minimum duration in seconds for PULSE_WIDTH triggers"
    )
    max_pulse_duration_s: float | None = Field(
        default=None,
        ge=0.0,
        description="Maximum duration in seconds for PULSE_WIDTH triggers"
    )
    enabled: bool = Field(default=True, description="Active evaluation flag")


class TriggerCaptureRecord(BaseModel):
    """
    Completed pre/post trigger event capture containing exact boundary samples
    and cryptographic SHA-256 integrity hash.
    """
    model_config = ConfigDict(frozen=True)

    capture_id: str = Field(..., description="Unique capture record UUID")
    run_id: str = Field(..., description="Owning test run identifier")
    trigger_id: str = Field(..., description="Governing TriggerConfig identifier")
    trigger_type: TriggerType = Field(..., description="Condition that activated the trigger")
    triggered_channel_id: str = Field(..., description="Channel that caused the trigger event")
    trigger_timestamp_utc: datetime = Field(..., description="Precise UTC timestamp of trigger sample")
    trigger_sequence_number: int = Field(..., ge=0, description="Sequence counter at trigger instant")
    trigger_value: float = Field(..., description="Engineering value at trigger instant")
    pre_trigger_count: int = Field(..., ge=0, description="Actual pre-trigger samples included")
    post_trigger_count: int = Field(..., ge=0, description="Actual post-trigger samples included")
    total_samples: int = Field(..., ge=0, description="Total samples in capture buffer")
    samples: list[MeasurementRecord] = Field(
        default_factory=list,
        description="Ordered sequence of pre-trigger, trigger, and post-trigger samples"
    )
    capture_sha256: str = Field(default="", description="Cryptographic SHA-256 digest of sample sequence")

    def compute_hash(self) -> str:
        """Computes SHA-256 hash across capture metadata and sample values."""
        sample_hashes = [
            f"{s.channel_id}:{s.sequence_number}:{s.engineering_value:.6f}:{s.source_timestamp.isoformat()}"
            for s in self.samples
        ]
        payload = f"{self.capture_id}:{self.run_id}:{self.trigger_id}:{self.trigger_sequence_number}:" + "|".join(sample_hashes)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def with_computed_hash(self) -> "TriggerCaptureRecord":
        """Returns a copy with capture_sha256 populated."""
        digest = self.compute_hash()
        return self.model_copy(update={"capture_sha256": digest})
