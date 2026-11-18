"""Fault injection configuration data contracts."""

from enum import Enum
from pydantic import BaseModel, ConfigDict, Field


class FaultType(str, Enum):
    """Supported deterministic fault types for testing and validation."""
    SPIKE = "SPIKE"
    DRIFT = "DRIFT"
    FLATLINE = "FLATLINE"
    DROPOUT = "DROPOUT"
    NOISE_INCREASE = "NOISE_INCREASE"
    MISSING_SAMPLES = "MISSING_SAMPLES"
    DELAYED_SAMPLES = "DELAYED_SAMPLES"
    OUT_OF_ORDER = "OUT_OF_ORDER"
    TIME_SKEW = "TIME_SKEW"


class FaultConfig(BaseModel):
    """
    Deterministic fault injection scenario parameters.
    """
    model_config = ConfigDict(frozen=True)

    fault_id: str = Field(..., description="Unique fault scenario ID")
    fault_type: FaultType = Field(..., description="Category of fault to inject")
    target_channels: list[str] = Field(..., description="Channel IDs affected, e.g. ['CH-001']")
    start_time_s: float = Field(..., ge=0.0, description="Simulation time offset (seconds) when fault activates")
    duration_s: float = Field(..., gt=0.0, description="Active duration of the fault in seconds")
    parameters: dict[str, float] = Field(default_factory=dict, description="Fault-specific tuning values")
    description: str = Field(default="", description="Operator notes on the fault scenario")

    def is_active_at(self, current_time_s: float) -> bool:
        """Returns True if current simulation time falls within [start_time_s, start_time_s + duration_s)."""
        return self.start_time_s <= current_time_s < (self.start_time_s + self.duration_s)
