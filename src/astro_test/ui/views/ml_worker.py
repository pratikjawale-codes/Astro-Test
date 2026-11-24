"""Background Worker for Stage 9 Exploratory ML Anomaly Detection."""

import logging
import math
from datetime import datetime, timezone
from PySide6.QtCore import QThread, Signal

from astro_test.analytics.anomaly_detector import (
    IsolationForestDetector,
    ModelEvaluator,
    StatisticalBaselineDetector,
)
from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.ml import (
    AnomalyScoreRecord,
    MLEvaluationMetrics,
    MLModelConfig,
    MLModelType,
)
from astro_test.contracts.quality_status import QualityStatus

logger = logging.getLogger("astro_test.ui.ml_worker")


class MLEvaluationWorker(QThread):
    """
    Executes telemetry retrieval, feature extraction, model fitting,
    anomaly scoring, and metrics evaluation on a dedicated background thread (NFR-003).
    Enforces REQ-ML-001:
    - Requires distinct, existing baseline run for held-out evaluation.
    - Trains only on finite GOOD samples.
    - Rejects insufficient or contaminated baselines.
    - Never silently falls back to evaluation run samples.
    - Flags proxy evaluations when using quality flags instead of explicit fault ground truth.
    """

    started_evaluation = Signal(str)  # evaluation_run_id
    progress = Signal(str, int)  # status_message, percent
    finished_evaluation = Signal(object, object)  # (MLEvaluationMetrics, list[AnomalyScoreRecord])
    failed_evaluation = Signal(str)  # error_message

    def __init__(
        self,
        repository,
        evaluation_run_id: str,
        baseline_run_id: str | None,
        channel_id: str,
        model_config: MLModelConfig,
        ground_truth_intervals: list[tuple[datetime, datetime]] | None = None,
        allow_self_run: bool = False,
        operator: str = "Lead Analyst",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.repository = repository
        self.evaluation_run_id = evaluation_run_id
        self.baseline_run_id = baseline_run_id
        self.channel_id = channel_id
        self.model_config = model_config
        self.ground_truth_intervals = ground_truth_intervals or []
        self.allow_self_run = allow_self_run
        self.operator = operator
        self.last_metrics: MLEvaluationMetrics | None = None
        self.last_predictions: list[AnomalyScoreRecord] = []

    def run(self) -> None:
        """Executes model training, inference, and evaluation off the GUI thread."""
        try:
            self.started_evaluation.emit(self.evaluation_run_id)
            self.progress.emit(f"Loading measurements for channel {self.channel_id}...", 10)

            # 1. Fetch evaluation records from SQLite
            eval_records: list[MeasurementRecord] = self.repository.get_raw_measurements(
                self.evaluation_run_id, self.channel_id
            )
            if not eval_records:
                raise ValueError(
                    f"No measurement records found for evaluation run '{self.evaluation_run_id}' and channel '{self.channel_id}'."
                )

            # Verify evaluation run existence and synthetic status (REQ-ML-001)
            eval_run = self.repository.get_run(self.evaluation_run_id)
            if not eval_run:
                raise ValueError(f"Evaluation run '{self.evaluation_run_id}' not found in database.")
            if not eval_run.is_synthetic:
                if not self.allow_self_run:
                    raise ValueError(
                        f"REQ-ML-001 Violation: Evaluation run '{self.evaluation_run_id}' is not marked as synthetic. "
                        "Held-out evaluation requires a verified synthetic evaluation run."
                    )

            # 2. Enforce REQ-ML-001 Baseline Validation
            baseline_records: list[MeasurementRecord] = []
            is_held_out = True
            baseline_source = ""
            baseline_samples_used = 0
            baseline_filtered_count = 0

            # Check same-run condition
            if self.baseline_run_id and self.baseline_run_id == self.evaluation_run_id:
                if not self.allow_self_run:
                    raise ValueError(
                        f"REQ-ML-001 Violation: Baseline run cannot be identical to evaluation run ('{self.baseline_run_id}'). "
                        "Held-out evaluation requires a distinct baseline run to prevent data leakage."
                    )

            # Check missing baseline condition
            if not self.baseline_run_id:
                if not self.allow_self_run:
                    raise ValueError(
                        "REQ-ML-001 Violation: A distinct baseline test run is required for held-out evaluation. "
                        "No baseline run was provided."
                    )

            if self.baseline_run_id and self.baseline_run_id != self.evaluation_run_id:
                # 2A. Distinct Baseline Run Path (Held-Out Evaluation)
                base_run = self.repository.get_run(self.baseline_run_id)
                if not base_run:
                    raise ValueError(f"Baseline run '{self.baseline_run_id}' not found in database.")
                if not base_run.is_synthetic:
                    if not self.allow_self_run:
                        raise ValueError(
                            f"REQ-ML-001 Violation: Baseline run '{self.baseline_run_id}' is not marked as synthetic. "
                            "Held-out evaluation requires a verified distinct synthetic baseline run."
                        )

                self.progress.emit(f"Loading baseline records from run {self.baseline_run_id}...", 20)
                raw_base = self.repository.get_raw_measurements(self.baseline_run_id, self.channel_id)
                if not raw_base:
                    raise ValueError(
                        f"Baseline run '{self.baseline_run_id}' has no measurement records for channel '{self.channel_id}'."
                    )

                # Train only on finite GOOD samples
                clean_base = [
                    r for r in raw_base
                    if r.quality_status == QualityStatus.GOOD.value and math.isfinite(r.engineering_value)
                ]
                contaminated_count = len(raw_base) - len(clean_base)

                # Reject contaminated baseline if defect ratio exceeds 5%
                if contaminated_count > 0:
                    contam_ratio = contaminated_count / len(raw_base)
                    if contam_ratio > 0.05:
                        raise ValueError(
                            f"Baseline run '{self.baseline_run_id}' is contaminated ({contaminated_count}/{len(raw_base)} "
                            f"non-GOOD/non-finite samples, {contam_ratio * 100:.1f}%). REQ-ML-001 requires a clean baseline."
                        )

                # Reject insufficient baseline
                min_required = max(20, self.model_config.window_size)
                if len(clean_base) < min_required:
                    raise ValueError(
                        f"Baseline run '{self.baseline_run_id}' has insufficient valid samples "
                        f"(found {len(clean_base)}, required at least {min_required})."
                    )

                baseline_records = clean_base
                is_synthetic_baseline = bool(base_run.is_synthetic)
                is_synthetic_eval = bool(eval_run.is_synthetic)
                if is_synthetic_baseline:
                    baseline_source = f"DISTINCT_SYNTHETIC_RUN: {self.baseline_run_id}"
                else:
                    baseline_source = f"DISTINCT_NON_SYNTHETIC_RUN: {self.baseline_run_id}"

                baseline_samples_used = len(clean_base)
                baseline_filtered_count = contaminated_count
                is_held_out = bool(is_synthetic_baseline and is_synthetic_eval)

            else:
                # 2B. Explicitly Allowed Exploratory Self-Run Path (NO Held-Out Claim)
                self.progress.emit("Extracting clean inlier samples from target run (Exploratory mode)...", 20)
                clean_base = [
                    r for r in eval_records
                    if r.quality_status == QualityStatus.GOOD.value and math.isfinite(r.engineering_value)
                ]
                contaminated_count = len(eval_records) - len(clean_base)
                min_required = max(20, self.model_config.window_size)
                if len(clean_base) < min_required:
                    raise ValueError(
                        f"Target run has insufficient clean inlier samples for exploratory self-run fitting "
                        f"(found {len(clean_base)}, required at least {min_required})."
                    )

                baseline_records = clean_base
                baseline_source = f"EXPLORATORY_SELF_RUN ({self.evaluation_run_id})"
                baseline_samples_used = len(clean_base)
                baseline_filtered_count = contaminated_count
                is_held_out = False  # Excluded from held-out claims!

            # 3. Model training / fitting
            self.progress.emit(f"Fitting model ({self.model_config.model_name})...", 45)
            if self.model_config.model_type == MLModelType.ISOLATION_FOREST:
                detector = IsolationForestDetector(self.model_config)
                detector.fit(baseline_records)
            else:
                detector = StatisticalBaselineDetector(self.model_config)
                detector.fit(baseline_records)

            # 4. Inferences on evaluation records
            self.progress.emit("Scoring evaluation time-series samples...", 65)
            predictions = detector.predict(eval_records)

            # 5. Resolve ground truth intervals & establish provenance
            gt_intervals = list(self.ground_truth_intervals)
            is_proxy = False
            gt_prov = ""

            if gt_intervals:
                # Explicit intervals passed by caller
                is_proxy = False
                gt_prov = "EXPLICIT_FAULT_INJECTION_INTERVALS"
            else:
                # Check for explicit fault annotations stored in SQLite
                annots = self.repository.get_annotations_for_run(self.evaluation_run_id)
                fault_annots = [a for a in annots if "FAULT" in a.annotation_type.upper()]
                if fault_annots:
                    # Build intervals from explicit fault annotations
                    for a in fault_annots:
                        # Extract interval from relative_time_s or timestamp
                        start = a.timestamp
                        end = a.timestamp  # If point fault or parse from note
                        gt_intervals.append((start, end))
                    is_proxy = False
                    gt_prov = "EXPLICIT_FAULT_ANNOTATIONS"
                else:
                    # Fallback check for quality flags in raw records
                    flagged_recs = [r for r in eval_records if r.quality_status != QualityStatus.GOOD.value]
                    if flagged_recs:
                        in_anomaly = False
                        start_ts: datetime | None = None
                        for rec in eval_records:
                            is_fault = (rec.quality_status != QualityStatus.GOOD.value)
                            if is_fault and not in_anomaly:
                                in_anomaly = True
                                start_ts = rec.source_timestamp
                            elif not is_fault and in_anomaly and start_ts is not None:
                                in_anomaly = False
                                gt_intervals.append((start_ts, rec.source_timestamp))
                                start_ts = None
                        if in_anomaly and start_ts is not None:
                            gt_intervals.append((start_ts, eval_records[-1].source_timestamp))

                        # Clearly mark proxy evaluation and PREVENT held-out acceptance!
                        is_proxy = True
                        is_held_out = False  # Preclude held-out acceptance
                        gt_prov = "PROXY_QUALITY_FLAGS (UNVERIFIED PROXY - DOES NOT SATISFY HELD-OUT ACCEPTANCE)"
                    else:
                        is_proxy = False
                        gt_prov = "NO_FAULTS_INJECTED (CLEAN RUN - ZERO GROUND TRUTH FAULTS)"

            # 6. Evaluate detection metrics with provenance
            self.progress.emit("Computing held-out precision, recall, and detection delay...", 85)
            channels = self.repository.get_channels(self.evaluation_run_id)
            matched_ch = next((c for c in channels if c.channel_id == self.channel_id), None)
            rate_hz = matched_ch.expected_rate_hz if matched_ch and matched_ch.expected_rate_hz > 0 else 50.0

            metrics = ModelEvaluator.evaluate(
                predictions=predictions,
                ground_truth_intervals=gt_intervals,
                sample_rate_hz=rate_hz,
                model_name=self.model_config.model_name,
                model_type=self.model_config.model_type,
                baseline_run_id=self.baseline_run_id,
                baseline_source=baseline_source,
                baseline_samples_used=baseline_samples_used,
                baseline_filtered_count=baseline_filtered_count,
                is_held_out=is_held_out,
                is_proxy_evaluation=is_proxy,
                ground_truth_provenance=gt_prov,
                evaluation_run_id=self.evaluation_run_id,
                channel_id=self.channel_id,
                features_used=self.model_config.features,
                hyperparameters={
                    "window_size": self.model_config.window_size,
                    "contamination": self.model_config.contamination,
                    "z_threshold": self.model_config.z_threshold,
                    "n_estimators": self.model_config.n_estimators,
                    "random_state": self.model_config.random_state,
                },
            )

            # 7. Persist evaluation metrics in SQLite
            try:
                self.repository.save_ml_evaluation(metrics)
                self.repository.log_audit(
                    AuditEvent(
                        actor=self.operator,
                        action="EVALUATE_ML_ANOMALY",
                        object_type="ML_EVALUATION",
                        object_id=f"{self.evaluation_run_id}_{self.channel_id}_{self.model_config.model_name}",
                        timestamp=datetime.now(timezone.utc),
                        reason=(
                            f"Evaluated {self.model_config.model_name} on {self.channel_id}: "
                            f"F1={metrics.f1_score:.3f}, HeldOut={metrics.satisfies_held_out_acceptance}, "
                            f"Source={metrics.baseline_source}, GT={metrics.ground_truth_provenance}"
                        ),
                    )
                )
            except Exception as save_err:
                logger.warning("Could not persist ML evaluation metrics to repository: %s", save_err)

            self.last_metrics = metrics
            self.last_predictions = predictions
            self.progress.emit("Evaluation complete.", 100)
            self.finished_evaluation.emit(metrics, predictions)

        except Exception as exc:
            logger.exception("MLEvaluationWorker failed: %s", exc)
            self.failed_evaluation.emit(str(exc))
