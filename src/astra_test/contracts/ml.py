"""Data contracts for Exploratory Machine Learning Anomaly Detection.

Per REQ-ML-001, REQ-ML-002:
- Statistical baseline and unsupervised Isolation Forest anomaly detection.
- Held-out evaluation against ground-truth synthetic fault injections.
- Strict labeling and disclaimers: 'ADVISORY EXPLORATORY DETECTION ONLY'.
- Explicit prohibition against failure probability or safety-critical claims.
"""

from datetime import datetime, timezone
from enum import Enum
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
    contamination: float = Field(default=0.05, gt=0.0, le=0.5, description="Expected outlier fraction for Isolation Forest")
    z_threshold: float = Field(default=3.0, gt=0.0, description="Standard deviations cutoff for statistical detector")
    n_estimators: int = Field(default=100, ge=10, le=500, description="Number of isolation trees")
    random_state: int = Field(default=42, description="Deterministic seed for reproducibility")
    use_canonical_si: bool = Field(default=False, description="Whether to extract and evaluate on canonical SI values")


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
    detection_delay_seconds: float | None = None  # Delay from fault onset to first detection
    features_used: list[str] = Field(default_factory=list)
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    disclaimer: str = MANDATORY_ML_DISCLAIMER
    schema_version: str = "1.5.0"
