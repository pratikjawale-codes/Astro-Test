"""Background Worker for Stage 9 Exploratory ML Anomaly Detection."""

import logging
from datetime import datetime, timezone
from PySide6.QtCore import QThread, Signal

from astra_test.analytics.anomaly_detector import (
    IsolationForestDetector,
    ModelEvaluator,
    StatisticalBaselineDetector,
)
from astra_test.contracts.audit import AuditEvent
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.ml import (
    AnomalyScoreRecord,
    MLEvaluationMetrics,
    MLModelConfig,
    MLModelType,
)
from astra_test.contracts.quality_status import QualityStatus

logger = logging.getLogger("astra_test.ui.ml_worker")


class MLEvaluationWorker(QThread):
    """
    Executes telemetry retrieval, feature extraction, model fitting,
    anomaly scoring, and metrics evaluation on a dedicated background thread (NFR-003).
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
        self.operator = operator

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

            # 2. Fetch or resolve baseline training records
            baseline_records: list[MeasurementRecord] = []
            if self.baseline_run_id and self.baseline_run_id != self.evaluation_run_id:
                self.progress.emit(f"Loading baseline records from run {self.baseline_run_id}...", 25)
                baseline_records = self.repository.get_raw_measurements(
                    self.baseline_run_id, self.channel_id
                )
            if not baseline_records:
                # If no separate baseline run is selected, filter clean (non-flagged) samples from evaluation run
                self.progress.emit("Extracting clean baseline samples from evaluation run...", 30)
                baseline_records = [r for r in eval_records if r.quality_status == QualityStatus.GOOD.value]
                if not baseline_records:
                    baseline_records = eval_records[: max(10, len(eval_records) // 3)]

            # 3. Model training / fitting
            self.progress.emit(f"Fitting model ({self.model_config.model_name})...", 50)
            if self.model_config.model_type == MLModelType.ISOLATION_FOREST:
                detector = IsolationForestDetector(self.model_config)
                detector.fit(baseline_records)
            else:
                detector = StatisticalBaselineDetector(self.model_config)
                detector.fit(baseline_records)

            # 4. Inferences on evaluation records
            self.progress.emit("Scoring evaluation time-series samples...", 70)
            predictions = detector.predict(eval_records)

            # 5. Resolve ground truth intervals if not explicitly provided
            gt_intervals = list(self.ground_truth_intervals)
            if not gt_intervals:
                # Infer ground truth intervals from flagged non-good quality status in raw records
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

            # 6. Evaluate detection metrics
            self.progress.emit("Computing held-out precision, recall, and detection delay...", 85)
            # Determine channel nominal sampling rate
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
                            f"F1={metrics.f1_score:.3f}, Precision={metrics.precision:.3f}, "
                            f"Recall={metrics.recall:.3f}"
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
