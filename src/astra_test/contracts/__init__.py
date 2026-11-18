"""Pydantic data contracts for ASTRA-TEST."""

from .quality_status import QualityStatus
from .measurement import MeasurementRecord, DerivedMeasurementRecord
from .channel import ChannelConfig, get_default_synthetic_channels
from .fault import FaultConfig, FaultType
from .run import RunState, TestRunRecord
from .event import EventSeverity, EventLifecycleState, EventRecord
from .alarm_rule import AlarmRule, AlarmRuleType, get_default_alarm_rules
from .annotation import RunAnnotation
from .audit import AuditEvent
from .analysis import (
    SignalStatisticsResult,
    SpectralAnalysisResult,
    FFTAnalysisResult,
    CrossChannelCorrelationResult,
    RunAnalysisSummary,
)
from .report import ReportConfig, ReportManifest
from .ml import (
    MANDATORY_ML_DISCLAIMER,
    MLModelType,
    MLModelConfig,
    AnomalyScoreRecord,
    MLEvaluationMetrics,
)

__all__ = [
    "QualityStatus",
    "MeasurementRecord",
    "DerivedMeasurementRecord",
    "ChannelConfig",
    "get_default_synthetic_channels",
    "FaultConfig",
    "FaultType",
    "RunState",
    "TestRunRecord",
    "EventSeverity",
    "EventLifecycleState",
    "EventRecord",
    "AlarmRule",
    "AlarmRuleType",
    "get_default_alarm_rules",
    "RunAnnotation",
    "AuditEvent",
    "SignalStatisticsResult",
    "SpectralAnalysisResult",
    "FFTAnalysisResult",
    "CrossChannelCorrelationResult",
    "RunAnalysisSummary",
    "ReportConfig",
    "ReportManifest",
    "MANDATORY_ML_DISCLAIMER",
    "MLModelType",
    "MLModelConfig",
    "AnomalyScoreRecord",
    "MLEvaluationMetrics",
]
