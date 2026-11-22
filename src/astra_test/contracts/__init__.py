"""Pydantic data contracts for ASTRA-TEST.

Defines core data models, unit specifications, measurement envelopes,
sensor configurations, channel bindings, and calculation contracts.
"""

from .unit import (
    CANONICAL_SI_UNITS,
    CanonicalQuantity,
    DisplayUnitPreference,
    PressureReference,
    TemperatureSemantic,
    UnitConversionResult,
)
from .quality_status import (
    QualityClassification,
    QualityFlag,
    QualityStatus,
)
from .measurement import (
    DerivedMeasurementRecord,
    MeasurementRecord,
    SampleChunkContract,
    SequenceOrigin,
    TimebaseDescriptor,
)
from .sensor import (
    BridgeTopology,
    CalibrationRecord,
    CalibrationRecordContract,
    DigitalCounterSensorProfile,
    FlowSensorProfile,
    PressureSensorProfile,
    RTDSensorProfile,
    SensorConfig,
    SensorContract,
    SensorProfileType,
    StrainSensorProfile,
    TemperatureSensorProfile,
    ThermocoupleSensorProfile,
    ThermocoupleType,
    VibrationMode,
    VibrationSensorProfile,
    VoltageCurrentSensorProfile,
)
from .channel import (
    ChannelConfig,
    ChannelDefinitionContract,
    RunChannelSnapshot,
    get_default_synthetic_channels,
)
from .material import (
    EvidenceDomain,
    MaterialCurveRecord,
    MaterialFamily,
    MaterialPropertyRecord,
    MaterialPropertyType,
    MaterialRecord,
    ProvenanceQuality,
    StatisticType,
)
from .calculation import (
    CalculationGateCheck,
    CalculationInputParam,
    CalculationOutputParam,
    CalculationResult,
    CalculationStatus,
    CalculationType,
)
from .hardware import (
    AcquisitionState,
    AdapterDiagnostics,
    AppliedConfiguration,
    ConnectionInfo,
    DeviceCapabilities,
    DeviceDescriptor,
    HardwareTransport,
    InputConfiguration,
    InstrumentProtocol,
    QueueOverflowPolicy,
)
from .nidaqmx import (
    BridgeConfiguration,
    CSeriesModuleModel,
    ChassisModel,
    IEPECoupling,
    NIDaqmxChannelConfig,
    NIDaqmxDeviceConfig,
    NIDaqmxIEPEConfig,
    NIDaqmxRTDConfig,
    NIDaqmxStrainConfig,
    NIDaqmxThermocoupleConfig,
    NIDaqmxVoltageConfig,
    RTDWiringConfig,
    VoltageTerminalConfig,
)
from .fault import FaultConfig, FaultType
from .run import (
    RecoveryJournalContract,
    RunManifestContract,
    RunState,
    TestRunRecord,
)
from .trigger import (
    TriggerCaptureRecord,
    TriggerConfig,
    TriggerRearmMode,
    TriggerState,
    TriggerType,
)
from .interchange import (
    InterchangeFormat,
    InterchangeOperation,
    InterchangeLossReport,
)
from .dsp import (
    BaselineRemovalMethod,
    DifferentiationMethod,
    DifferentiationRecipeConfig,
    DSPRecipeNodeContract,
    FilterPassType,
    FilterRecipeConfig,
    FilterType,
    IntegrationMethod,
    IntegrationRecipeConfig,
    PhaseMode,
)
from .workspace import (
    WidgetCatalogType,
    WidgetConfig,
    WidgetPosition,
    WorkspaceConfig,
    get_default_workspaces,
)
from .event import EventLifecycleState, EventRecord, EventSeverity
from .alarm_rule import AlarmRule, AlarmRuleType, get_default_alarm_rules
from .annotation import RunAnnotation
from .audit import AuditEvent
from .analysis import (
    CrossChannelCorrelationResult,
    FFTAnalysisResult,
    RunAnalysisSummary,
    SignalStatisticsResult,
    SpectralAnalysisResult,
)
from .report import ReportConfig, ReportManifest, ReportTemplateType
from .rocket_propulsion import (
    PropellantCombination,
    PropulsionGateCheck,
    RocketPropulsionInput,
    RocketPropulsionMetrics,
)
from .combustion_instability import (
    CombustionInstabilityConfig,
    CombustionInstabilityReport,
    InstabilityBandMetrics,
    InstabilityGateCheck,
    InstabilityRegime,
    InstabilitySeverity,
)
from .thrust_stand import (
    DecoupledThrustVector,
    ThrustGateCheck,
    ThrustStandCalibrationMatrix,
    ThrustStandCapacity,
    ThrustStandTare,
)
from .cryogenic import (
    CallendarVanDusenConfig,
    ChilldownPhase,
    ChilldownStatus,
    CryoGateCheck,
    CryogenicFluid,
    RTDModelType,
    RTDTemperatureResult,
)
from .turbine_flow import (
    FlowRegime,
    FlowmeterCalibrationPoint,
    InstantaneousFlowResult,
    TurbineFlowReport,
    TurbineFlowmeterConfig,
)
from .workflow import (
    ReviewStatusEnum,
    RunReviewRecord,
    WorkflowSequence,
    WorkflowStep,
    WorkflowStepStatus,
    WorkflowStepType,
)
from .ml import (
    MANDATORY_ML_DISCLAIMER,
    AnomalyScoreRecord,
    DataLineageRecord,
    MLEvaluationMetrics,
    MLModelConfig,
    MLModelType,
    ModelCard,
    ModelValidationReport,
    PrognosticsBlockedError,
    PrognosticsGateStatus,
    RULStatusRecord,
)

__all__ = [
    # Units
    "CanonicalQuantity",
    "CANONICAL_SI_UNITS",
    "PressureReference",
    "TemperatureSemantic",
    "UnitConversionResult",
    "DisplayUnitPreference",
    # Quality
    "QualityStatus",
    "QualityClassification",
    "QualityFlag",
    # Telemetry
    "MeasurementRecord",
    "DerivedMeasurementRecord",
    "SampleChunkContract",
    "SequenceOrigin",
    "TimebaseDescriptor",
    # Sensor Profiles
    "SensorConfig",
    "SensorContract",
    "CalibrationRecord",
    "CalibrationRecordContract",
    "SensorProfileType",
    "BridgeTopology",
    "VibrationMode",
    "ThermocoupleType",
    "PressureSensorProfile",
    "TemperatureSensorProfile",
    "RTDSensorProfile",
    "ThermocoupleSensorProfile",
    "VibrationSensorProfile",
    "FlowSensorProfile",
    "StrainSensorProfile",
    "VoltageCurrentSensorProfile",
    "DigitalCounterSensorProfile",
    # Channels
    "ChannelConfig",
    "ChannelDefinitionContract",
    "RunChannelSnapshot",
    "get_default_synthetic_channels",
    # Materials
    "EvidenceDomain",
    "MaterialFamily",
    "StatisticType",
    "ProvenanceQuality",
    "MaterialPropertyType",
    "MaterialPropertyRecord",
    "MaterialCurveRecord",
    "MaterialRecord",
    # Calculations
    "CalculationType",
    "CalculationStatus",
    "CalculationGateCheck",
    "CalculationInputParam",
    "CalculationOutputParam",
    "CalculationResult",
    # Hardware & National Instruments DAQmx (Stage 9)
    "AcquisitionState",
    "QueueOverflowPolicy",
    "HardwareTransport",
    "InstrumentProtocol",
    "DeviceDescriptor",
    "AdapterDiagnostics",
    "ConnectionInfo",
    "DeviceCapabilities",
    "InputConfiguration",
    "AppliedConfiguration",
    "ChassisModel",
    "CSeriesModuleModel",
    "VoltageTerminalConfig",
    "BridgeConfiguration",
    "RTDWiringConfig",
    "IEPECoupling",
    "NIDaqmxVoltageConfig",
    "NIDaqmxThermocoupleConfig",
    "NIDaqmxStrainConfig",
    "NIDaqmxRTDConfig",
    "NIDaqmxIEPEConfig",
    "NIDaqmxChannelConfig",
    "NIDaqmxDeviceConfig",
    # Triggers (Stage 5 Deterministic Trigger Engine)
    "TriggerType",
    "TriggerState",
    "TriggerRearmMode",
    "TriggerConfig",
    "TriggerCaptureRecord",
    # File Interoperability (Stage 6)
    "InterchangeFormat",
    "InterchangeOperation",
    "InterchangeLossReport",
    # DSP & Engineering Recipes (Stage 7)
    "FilterType",
    "FilterPassType",
    "PhaseMode",
    "FilterRecipeConfig",
    "IntegrationMethod",
    "BaselineRemovalMethod",
    "IntegrationRecipeConfig",
    "DifferentiationMethod",
    "DifferentiationRecipeConfig",
    "DSPRecipeNodeContract",
    # Workspaces & Widget Catalog (Stage 8)
    "WidgetCatalogType",
    "WidgetPosition",
    "WidgetConfig",
    "WorkspaceConfig",
    "get_default_workspaces",
    # Legacy Core
    "FaultConfig",
    "FaultType",
    "RunState",
    "TestRunRecord",
    "RunManifestContract",
    "RecoveryJournalContract",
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
    "ReportTemplateType",
    # Workflow & Review (Stage 11)
    "WorkflowStepType",
    "WorkflowStepStatus",
    "ReviewStatusEnum",
    "WorkflowStep",
    "WorkflowSequence",
    "RunReviewRecord",
    # Advisory ML & Historian (Stage 9 & Stage 12)
    "MANDATORY_ML_DISCLAIMER",
    "MLModelType",
    "MLModelConfig",
    "AnomalyScoreRecord",
    "MLEvaluationMetrics",
    "DataLineageRecord",
    "ModelCard",
    "ModelValidationReport",
    "PrognosticsGateStatus",
    "PrognosticsBlockedError",
    "RULStatusRecord",
    # Rocket Propulsion (Gap 1)
    "PropellantCombination",
    "PropulsionGateCheck",
    "RocketPropulsionInput",
    "RocketPropulsionMetrics",
    # Combustion Instability (Gap 2)
    "CombustionInstabilityConfig",
    "CombustionInstabilityReport",
    "InstabilityBandMetrics",
    "InstabilityGateCheck",
    "InstabilityRegime",
    "InstabilitySeverity",
    # Multi-Axis Thrust Stand (Gap 3)
    "ThrustStandCapacity",
    "ThrustStandCalibrationMatrix",
    "ThrustStandTare",
    "ThrustGateCheck",
    "DecoupledThrustVector",
    # Cryogenic Metrology (Gap 4)
    "RTDModelType",
    "CryogenicFluid",
    "ChilldownPhase",
    "CallendarVanDusenConfig",
    "CryoGateCheck",
    "RTDTemperatureResult",
    "ChilldownStatus",
    # Turbine Flowmeter Metrology (Gap 5)
    "FlowRegime",
    "FlowmeterCalibrationPoint",
    "TurbineFlowmeterConfig",
    "InstantaneousFlowResult",
    "TurbineFlowReport",
]
