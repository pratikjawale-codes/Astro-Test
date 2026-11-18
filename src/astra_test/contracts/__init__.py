"""Pydantic data contracts for ASTRA-TEST."""

from .quality_status import QualityStatus
from .measurement import MeasurementRecord, DerivedMeasurementRecord
from .channel import ChannelConfig, get_default_synthetic_channels
from .fault import FaultConfig, FaultType

__all__ = [
    "QualityStatus",
    "MeasurementRecord",
    "DerivedMeasurementRecord",
    "ChannelConfig",
    "get_default_synthetic_channels",
    "FaultConfig",
    "FaultType",
]
