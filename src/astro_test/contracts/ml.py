"""Data contracts for Exploratory Machine Learning Anomaly Detection & Historian Lineage.

Per REQ-ML-001, REQ-ML-002, and Master Specification v2.0 Section 15:
- Statistical baseline and unsupervised Isolation Forest anomaly detection.
- Held-out evaluation against ground-truth synthetic fault injections.
- Strict labeling and disclaimers: 'ADVISORY EXPLORATORY DETECTION ONLY'.
- Explicit prohibition against failure probability or safety-critical claims.
- Model Cards conforming to NIST/Mitchell principles for transparent AI provenance.
- End-to-end Data Lineage tracking with zero run-level leakage verification.
- Model Validation Reports with operating-point trade-offs and class imbalance reporting.
- Strict Prognostics/RUL Block enforcement pending verified historical degradation datasets.
"""

from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any
from pydantic import BaseModel, Field

MANDATORY_ML_DISCLAIMER: str = (
    "ADVISORY EXPLORATORY DETECTION ONLY. Machine learning anomaly scores are "
    "experimental decision-support indicators and do not represent probability of "
    "physical component failure, structural damage, or safety shutdown authority. "
    "All decisions remain subject to deterministic rules and qualified human engineering review."
)


class MLModelType(str, Enum):
    """Supported exploratory anomaly detection model architectures."""
    ISOLATION_FOREST = "ISOLATION_FOREST"
    STATISTICAL_ZSCORE = "STATISTICAL_ZSCORE"


class PrognosticsGateStatus(str, Enum):
    """Prognostics gating status per Section 15."""
    BLOCKED = "BLOCKED"
    INSUFFICIENT_HISTORICAL_DATA = "INSUFFICIENT_HISTORICAL_DATA"


class PrognosticsBlockedError(RuntimeError):
    """Raised when an unauthorized attempt is made to invoke RUL or degradation forecasting."""
    def __init__(
        self,
        message: str = (
            "RUL and degradation prognostic models are strictly BLOCKED per Master Specification Section 15: "
            "Insufficient verified historical failure/degradation data."
        ),
    ) -> None:
        super().__init__(message)


class RULStatusRecord(BaseModel):
    """Formal audit record documenting the blocked status of RUL/prognostic models."""
    status: PrognosticsGateStatus = PrognosticsGateStatus.BLOCKED
    requested_model: str = "RemainingUsefulLife"
    blocked_reason: str = (
        "RUL and degradation prognostic models are strictly BLOCKED pending sufficient verified "
        "historical failure/degradation data per Master Specification Section 15."
    )
    specification_reference: str = "ASTRO-MASTER-PY-DAQ-002 Section 15"
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    disclaimer: str = MANDATORY_ML_DISCLAIMER


class MLModelConfig(BaseModel):
    """Configuration parameters for training and evaluating an anomaly detection model."""
    model_type: MLModelType = MLModelType.ISOLATION_FOREST
    model_name: str = "IsolationForest"
    model_version: str = "1.0.0"
    features: list[str] = Field(
        default_factory=lambda: [
            "value",
            "rolling_mean",
            "rolling_std",
            "rolling_rms",
            "rolling_slope",
            "rolling_pk_to_pk",
        ]
    )
    window_size: int = Field(default=20, ge=3, le=500, description="Rolling feature window in samples")
    contamination: float = Field(
        default=0.005,
        gt=0.0,
        le=0.5,
        description="Expected outlier fraction for Isolation Forest (lower reduces clean-run false alarms at the cost of lower recall)",
    )
    z_threshold: float = Field(default=3.0, gt=0.0, description="Standard deviations cutoff for statistical detector")
    n_estimators: int = Field(default=100, ge=10, le=500, description="Number of isolation trees")
    random_state: int = Field(default=42, description="Deterministic seed for reproducibility")
    use_canonical_si: bool = Field(default=False, description="Whether to extract and evaluate on canonical SI values")
    use_robust_scaling: bool = Field(default=False, description="Whether to scale features with RobustScaler prior to model fitting")


class AnomalyScoreRecord(BaseModel):
    """Point anomaly score and detection prediction for a single telemetry sample."""
    run_id: str
    channel_id: str
    sequence_number: int
    timestamp: datetime
    raw_score: float
    normalized_score: float  # [0.0, 1.0] where 1.0 indicates highest anomaly confidence
    is_anomaly: bool
    model_name: str
    model_version: str = "1.0.0"
    disclaimer: str = MANDATORY_ML_DISCLAIMER


class MLEvaluationMetrics(BaseModel):
    """Rigorous evaluation metrics comparing model predictions against ground truth."""
    model_name: str
    model_type: MLModelType
    model_version: str = "1.0.0"
    baseline_run_id: str | None = None  # None if zero-training statistical detector
    baseline_source: str = "DISTINCT_SYNTHETIC_RUN"  # DISTINCT_SYNTHETIC_RUN, EXPLORATORY_SELF_RUN, etc.
    baseline_samples_used: int = 0
    baseline_filtered_count: int = 0  # Number of non-GOOD / non-finite samples excluded
    is_held_out: bool = True  # Strictly False if trained on evaluation run or using unverified proxy
    is_proxy_evaluation: bool = False  # True if quality status flags used as proxy ground truth
    satisfies_held_out_acceptance: bool = True  # True only if distinct clean baseline AND explicit fault truth
    ground_truth_provenance: str = "EXPLICIT_FAULT_INJECTIONS"  # EXPLICIT_FAULT_INJECTIONS, PROXY_QUALITY_FLAGS, etc.
    evaluation_run_id: str
    channel_id: str
    evaluated_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    total_samples: int
    ground_truth_count: int
    predicted_count: int
    true_positives: int
    false_positives: int
    false_negatives: int
    true_negatives: int
    precision: float
    recall: float
    f1_score: float
    false_alarm_rate_per_1000: float  # False alarms per 1,000 samples
    false_alarm_rate_per_hour: float  # Extrapolated false alarms per stream hour
    detection_delay_seconds: float | None = None  # Mean delay across detected fault intervals only
    fault_events_total: int = 0
    fault_events_detected: int = 0
    fault_events_missed: int = 0
    features_used: list[str] = Field(default_factory=list)
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    disclaimer: str = MANDATORY_ML_DISCLAIMER
    schema_version: str = "1.5.0"


class DataLineageRecord(BaseModel):
    """Cryptographic provenance record tracking raw telemetry sources, filters, and train/test splits."""
    lineage_id: str
    dataset_id: str
    model_name: str
    model_version: str = "1.0.0"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source_run_ids: list[str] = Field(default_factory=list)
    channel_ids: list[str] = Field(default_factory=list)
    sensor_ids: list[str] = Field(default_factory=list)
    calibration_versions: list[str] = Field(default_factory=list)
    total_samples: int = 0
    filtered_samples: int = 0  # Excluded non-GOOD or non-finite records
    time_range_start: datetime | None = None
    time_range_end: datetime | None = None
    input_raw_sha256: str = ""
    split_strategy: str = "RUN_LEVEL_INDEPENDENT_SPLIT"
    train_run_ids: list[str] = Field(default_factory=list)
    test_run_ids: list[str] = Field(default_factory=list)
    has_sample_overlap: bool = False  # Strictly False: verified zero run-level leakage
    disclaimer: str = MANDATORY_ML_DISCLAIMER
    sha256_checksum: str = ""

    def compute_checksum(self) -> str:
        """Computes deterministic SHA-256 digest over lineage metadata."""
        dump_data = self.model_dump(mode="json", exclude={"sha256_checksum"})
        serialized = json.dumps(dump_data, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class ModelCard(BaseModel):
    """Standardized machine-readable Model Card conforming to NIST/Mitchell principles for transparent AI."""
    card_id: str
    model_name: str
    model_version: str = "1.0.0"
    model_type: MLModelType
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    author: str = "ASTRO-TEST Advisory Analytics Group"
    license: str = "Proprietary / ASTRO-TEST Non-Controlling Advisory"
    intended_use: str = (
        "Exploratory decision support and anomaly detection for rocket propulsion test stand sensor telemetry. "
        "Strictly non-controlling advisory monitoring."
    )
    out_of_scope_uses: list[str] = Field(
        default_factory=lambda: [
            "Autonomous hardware actuation or valve commanding",
            "Automatic safety shutdown or emergency abort authority",
            "Certified regulatory pass/fail gate decisions",
            "Physical component remaining useful life (RUL) estimation",
        ]
    )
    factors_and_limitations: list[str] = Field(
        default_factory=lambda: [
            "Evaluated on synthetic injected faults only; not validated on physical hot-fire failure telemetry",
            "Contamination trade-off: lowering contamination (default 0.005) cuts clean-run false alarms at the cost of lower recall on subtle faults",
            "Unsupervised detection is sensitive to uncalibrated sensor drift and thermal transients",
            "Requires continuous finite QualityStatus.GOOD samples during baseline fitting",
            "Does NOT estimate physical failure probability or structural damage progression",
            "Sampling frequency dependent sliding-window statistics",
        ]
    )
    feature_pipeline: list[str] = Field(
        default_factory=lambda: [
            "value",
            "rolling_mean",
            "rolling_std",
            "rolling_rms",
            "rolling_slope",
            "rolling_pk_to_pk",
        ]
    )
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    training_lineage_id: str | None = None
    training_runs: list[str] = Field(default_factory=list)
    training_sample_count: int = 0
    evaluation_metrics: MLEvaluationMetrics | None = None
    disclaimer: str = MANDATORY_ML_DISCLAIMER
    sha256_checksum: str = ""

    def compute_checksum(self) -> str:
        """Computes deterministic SHA-256 digest over model card metadata."""
        dump_data = self.model_dump(mode="json", exclude={"sha256_checksum"})
        serialized = json.dumps(dump_data, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class ModelValidationReport(BaseModel):
    """Structured validation report documenting held-out evaluation, operating-point trade-offs, and class imbalance."""
    report_id: str
    model_name: str
    model_version: str = "1.0.0"
    model_card_id: str
    lineage_id: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    evaluated_run_ids: list[str] = Field(default_factory=list)
    evaluated_channels: list[str] = Field(default_factory=list)
    split_verification: str = "CONFIRMED_ZERO_RUN_LEAKAGE"
    ground_truth_provenance: str = "EXPLICIT_FAULT_INJECTIONS"
    total_samples_evaluated: int = 0
    metrics: MLEvaluationMetrics
    operating_points: list[dict[str, Any]] = Field(default_factory=list)
    class_imbalance: dict[str, Any] = Field(default_factory=dict)
    validation_verdict: str = "ADVISORY_VALIDATED"
    limitations_notes: str = (
        "Advisory decision support only. Held-out validation performed strictly across disjoint test runs "
        "with verified zero sample overlap. RUL and prognostics are blocked per Section 15."
    )
    disclaimer: str = MANDATORY_ML_DISCLAIMER
    sha256_checksum: str = ""

    def compute_checksum(self) -> str:
        """Computes deterministic SHA-256 digest over validation report metadata."""
        dump_data = self.model_dump(mode="json", exclude={"sha256_checksum"})
        serialized = json.dumps(dump_data, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

