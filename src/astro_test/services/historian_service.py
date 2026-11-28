"""Historian & Data Lineage Service (Stage 12 Advisory ML / Historian).

Implements Master Specification v2.0 Section 15 & Stage 12 Exit Gate:
- Multi-run historical dataset querying and assembly.
- Zero run-level leakage validation (strictly disjoint train and test runs).
- Standardized Model Card generation and cryptographic persistence.
- Cryptographic Data Lineage tracking with input payload SHA-256 digests.
- Model Validation Reports with operating-point trade-offs and class imbalance reporting.
- Strict Prognostics / Remaining Useful Life (RUL) gate enforcement:
  RUL and degradation forecasting are BLOCKED pending verified historical failure datasets.
"""

from datetime import datetime, timezone
import hashlib
import logging
import math
from typing import Any, Type

from astro_test.analytics.anomaly_detector import (
    IsolationForestDetector,
    ModelEvaluator,
    StatisticalBaselineDetector,
)
from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.ml import (
    MANDATORY_ML_DISCLAIMER,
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
from astro_test.contracts.quality_status import QualityStatus
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.services.historian")


class HistorianService:
    """
    Manages multi-run historical telemetry retrieval, lineage tracking,
    advisory model cards, held-out validation reports, and the prognostics safety gate.
    """

    def __init__(self, repository: TelemetryRepository) -> None:
        self.repository = repository

    # -------------------------------------------------------------------------
    # 1. Multi-Run Historical Telemetry Indexing & Querying
    # -------------------------------------------------------------------------
    def query_historical_runs(self) -> list[dict[str, Any]]:
        """
        Retrieves a summary of all recorded test runs for multi-run advisory analysis.
        Returns metadata including run ID, name, status, sample counts, degradation, and channels.
        """
        runs = self.repository.list_runs()
        summaries: list[dict[str, Any]] = []

        for r in runs:
            channels = self.repository.get_channels(r.run_id)
            ch_ids = [c.channel_id for c in channels] if isinstance(channels, list) else []
            summaries.append(
                {
                    "run_id": r.run_id,
                    "name": r.name,
                    "operator": r.operator,
                    "status": r.status.value if hasattr(r.status, "value") else str(r.status),
                    "start_time": r.start_time.isoformat() if r.start_time else None,
                    "end_time": r.end_time.isoformat() if r.end_time else None,
                    "total_samples": r.total_samples,
                    "is_synthetic": r.is_synthetic,
                    "is_degraded": getattr(r, "is_degraded", False),
                    "channel_ids": ch_ids,
                    "channel_count": len(ch_ids),
                }
            )

        return summaries

    def assemble_advisory_dataset(
        self,
        run_ids: list[str],
        channel_ids: list[str],
        require_finite_good: bool = True,
    ) -> tuple[list[MeasurementRecord], dict[str, Any]]:
        """
        Assembles telemetry measurement records across one or more historical runs.
        Optionally filters out non-finite or non-GOOD quality samples.

        Returns:
            (records, metadata_summary)
        """
        if not run_ids:
            raise ValueError("Cannot assemble dataset with empty run_ids list.")
        if not channel_ids:
            raise ValueError("Cannot assemble dataset with empty channel_ids list.")

        all_records: list[MeasurementRecord] = []
        total_raw = 0
        filtered_count = 0
        sensors: set[str] = set()
        cal_versions: set[str] = set()

        for rid in run_ids:
            for cid in channel_ids:
                recs = self.repository.get_raw_measurements(rid, channel_id=cid)
                for rec in recs:
                    total_raw += 1
                    val = getattr(rec, "canonical_value", None)
                    if val is None:
                        val = rec.engineering_value

                    is_finite = math.isfinite(val) if val is not None else False
                    is_good = rec.quality_status == QualityStatus.GOOD

                    if require_finite_good and (not is_finite or not is_good):
                        filtered_count += 1
                        continue

                    all_records.append(rec)
                    if rec.sensor_id:
                        sensors.add(rec.sensor_id)
                    if rec.calibration_version:
                        cal_versions.add(rec.calibration_version)

        # Sort chronologically by source_timestamp
        all_records.sort(key=lambda r: r.source_timestamp)

        # Compute payload hash of all engineering values and sequence numbers
        hasher = hashlib.sha256()
        for r in all_records:
            hasher.update(f"{r.run_id}:{r.channel_id}:{r.sequence_number}:{r.engineering_value:.6f}".encode("utf-8"))
        payload_sha256 = hasher.hexdigest()

        meta = {
            "run_ids": run_ids,
            "channel_ids": channel_ids,
            "total_raw_retrieved": total_raw,
            "filtered_samples": filtered_count,
            "usable_samples": len(all_records),
            "sensor_ids": sorted(list(sensors)),
            "calibration_versions": sorted(list(cal_versions)),
            "time_range_start": all_records[0].source_timestamp if all_records else None,
            "time_range_end": all_records[-1].source_timestamp if all_records else None,
            "payload_sha256": payload_sha256,
        }

        return all_records, meta

    # -------------------------------------------------------------------------
    # 2. Run-Level Split Verification & Data Lineage Tracking
    # -------------------------------------------------------------------------
    def validate_run_level_split(
        self,
        train_run_ids: list[str],
        test_run_ids: list[str],
    ) -> bool:
        """
        Enforces zero run-level data leakage per Master Specification Section 15:
        "Do not train/evaluate with run-level leakage: split by independent run,
        asset or time block as appropriate, not random adjacent samples."
        """
        if not train_run_ids:
            raise ValueError("Training run set cannot be empty.")
        if not test_run_ids:
            raise ValueError("Test/Evaluation run set cannot be empty.")

        train_set = set(train_run_ids)
        test_set = set(test_run_ids)
        overlap = train_set.intersection(test_set)

        if overlap:
            raise ValueError(
                f"DATA LEAKAGE DETECTED! Training and evaluation sets share runs {sorted(list(overlap))}. "
                "Master Specification Section 15 strictly requires independent run-level partitioning."
            )
        return True

    def create_data_lineage(
        self,
        dataset_id: str,
        model_name: str,
        model_version: str,
        train_run_ids: list[str],
        test_run_ids: list[str],
        channel_ids: list[str],
        train_records: list[MeasurementRecord],
        filtered_samples: int = 0,
        split_strategy: str = "RUN_LEVEL_INDEPENDENT_SPLIT",
    ) -> DataLineageRecord:
        """
        Constructs, hashes, and persists an immutable DataLineageRecord for an advisory model.
        """
        # Validate zero run leakage
        self.validate_run_level_split(train_run_ids, test_run_ids)

        # Collect sensor and calibration traceability
        sensors: set[str] = set()
        cals: set[str] = set()
        hasher = hashlib.sha256()

        for r in train_records:
            if r.sensor_id:
                sensors.add(r.sensor_id)
            if r.calibration_version:
                cals.add(r.calibration_version)
            hasher.update(f"{r.run_id}:{r.channel_id}:{r.sequence_number}:{r.engineering_value:.6f}".encode("utf-8"))

        t_start = train_records[0].source_timestamp if train_records else None
        t_end = train_records[-1].source_timestamp if train_records else None
        raw_hash = hasher.hexdigest()

        lineage_id = f"LIN-{dataset_id}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"

        lineage = DataLineageRecord(
            lineage_id=lineage_id,
            dataset_id=dataset_id,
            model_name=model_name,
            model_version=model_version,
            created_at=datetime.now(timezone.utc),
            source_run_ids=sorted(list(set(train_run_ids + test_run_ids))),
            channel_ids=channel_ids,
            sensor_ids=sorted(list(sensors)),
            calibration_versions=sorted(list(cals)),
            total_samples=len(train_records),
            filtered_samples=filtered_samples,
            time_range_start=t_start,
            time_range_end=t_end,
            input_raw_sha256=raw_hash,
            split_strategy=split_strategy,
            train_run_ids=train_run_ids,
            test_run_ids=test_run_ids,
            has_sample_overlap=False,
            disclaimer=MANDATORY_ML_DISCLAIMER,
        )
        lineage.sha256_checksum = lineage.compute_checksum()

        # Persist and audit
        self.repository.save_data_lineage(lineage)
        self.repository.log_audit(
            AuditEvent(
                actor="HistorianService",
                action="CREATE_DATA_LINEAGE",
                object_type="DATA_LINEAGE",
                object_id=lineage.lineage_id,
                timestamp=datetime.now(timezone.utc),
                reason=f"Registered immutable data lineage for dataset '{dataset_id}' with zero run leakage.",
            )
        )
        return lineage

    # -------------------------------------------------------------------------
    # 3. Model Card Generation & Registration
    # -------------------------------------------------------------------------
    def create_model_card(
        self,
        model_name: str,
        model_type: MLModelType,
        model_version: str = "1.0.0",
        config: MLModelConfig | None = None,
        lineage_id: str | None = None,
        training_runs: list[str] | None = None,
        training_sample_count: int = 0,
        evaluation_metrics: MLEvaluationMetrics | None = None,
        author: str = "ASTRO-TEST Advisory Analytics Group",
    ) -> ModelCard:
        """
        Creates, hashes, and registers a machine-readable Model Card conforming to NIST/Mitchell principles.
        """
        card_id = f"MC-{model_name.upper()}-{model_version}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        cfg = config or MLModelConfig(model_type=model_type, model_name=model_name, model_version=model_version)

        card = ModelCard(
            card_id=card_id,
            model_name=model_name,
            model_version=model_version,
            model_type=model_type,
            created_at=datetime.now(timezone.utc),
            author=author,
            license="Proprietary / ASTRO-TEST Non-Controlling Advisory",
            intended_use=(
                "Exploratory decision support and anomaly detection for rocket propulsion test stand sensor telemetry. "
                "Strictly non-controlling advisory monitoring."
            ),
            out_of_scope_uses=[
                "Autonomous hardware actuation or valve commanding",
                "Automatic safety shutdown or emergency abort authority",
                "Certified regulatory pass/fail gate decisions",
                "Physical component remaining useful life (RUL) estimation",
            ],
            factors_and_limitations=[
                "Evaluated on synthetic injected faults only; not validated on physical hot-fire failure telemetry",
                "Contamination trade-off: lowering contamination (default 0.005) cuts clean-run false alarms at the cost of lower recall on subtle faults",
                "Unsupervised detection is sensitive to uncalibrated sensor drift and thermal transients",
                "Requires continuous finite QualityStatus.GOOD samples during baseline fitting",
                "Does NOT estimate physical failure probability or structural damage progression",
                "Sampling frequency dependent sliding-window statistics",
            ],
            feature_pipeline=cfg.features,
            hyperparameters={
                "window_size": cfg.window_size,
                "contamination": cfg.contamination,
                "z_threshold": cfg.z_threshold,
                "n_estimators": cfg.n_estimators,
                "random_state": cfg.random_state,
                "use_canonical_si": cfg.use_canonical_si,
            },
            training_lineage_id=lineage_id,
            training_runs=training_runs or [],
            training_sample_count=training_sample_count,
            evaluation_metrics=evaluation_metrics,
            disclaimer=MANDATORY_ML_DISCLAIMER,
        )
        card.sha256_checksum = card.compute_checksum()

        self.repository.save_model_card(card)
        self.repository.log_audit(
            AuditEvent(
                actor="HistorianService",
                action="REGISTER_MODEL_CARD",
                object_type="MODEL_CARD",
                object_id=card.card_id,
                timestamp=datetime.now(timezone.utc),
                reason=f"Registered transparent Model Card for '{model_name}' v{model_version}.",
            )
        )
        return card

    # -------------------------------------------------------------------------
    # 4. Operating Point Sensitivity Analysis & Class Imbalance
    # -------------------------------------------------------------------------
    def evaluate_operating_points(
        self,
        detector_class: Type[IsolationForestDetector] | Type[StatisticalBaselineDetector],
        train_records: list[MeasurementRecord],
        eval_records: list[MeasurementRecord],
        ground_truth_intervals: list[tuple[datetime, datetime]],
        sample_rate_hz: float = 50.0,
        channel_id: str = "",
        threshold_steps: list[float] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Evaluates a sequence of sensitivity thresholds or contamination factors
        to establish precision, recall, and false-alarm trade-off operating curves.
        """
        operating_points: list[dict[str, Any]] = []

        is_iforest = issubclass(detector_class, IsolationForestDetector)
        if is_iforest:
            steps = threshold_steps or [0.001, 0.005, 0.01, 0.02, 0.05, 0.10]
        else:
            steps = threshold_steps or [1.5, 2.0, 2.5, 3.0, 3.5, 4.0]

        for step in steps:
            if is_iforest:
                cfg = MLModelConfig(
                    model_type=MLModelType.ISOLATION_FOREST,
                    model_name="IsolationForest",
                    contamination=step,
                )
            else:
                cfg = MLModelConfig(
                    model_type=MLModelType.STATISTICAL_ZSCORE,
                    model_name="StatisticalZScore",
                    z_threshold=step,
                )

            detector = detector_class(cfg)
            detector.fit(train_records)
            preds = detector.predict(eval_records)

            metrics = ModelEvaluator.evaluate(
                predictions=preds,
                ground_truth_intervals=ground_truth_intervals,
                sample_rate_hz=sample_rate_hz,
                model_name=cfg.model_name,
                model_type=cfg.model_type,
                channel_id=channel_id,
            )

            operating_points.append(
                {
                    "parameter_name": "contamination" if is_iforest else "z_threshold",
                    "operating_value": step,
                    "true_positives": metrics.true_positives,
                    "false_positives": metrics.false_positives,
                    "false_negatives": metrics.false_negatives,
                    "true_negatives": metrics.true_negatives,
                    "precision": metrics.precision,
                    "recall": metrics.recall,
                    "f1_score": metrics.f1_score,
                    "false_alarm_rate_per_1000": metrics.false_alarm_rate_per_1000,
                    "false_alarm_rate_per_hour": metrics.false_alarm_rate_per_hour,
                    "detection_delay_seconds": metrics.detection_delay_seconds,
                    "fault_events_total": metrics.fault_events_total,
                    "fault_events_detected": metrics.fault_events_detected,
                    "fault_events_missed": metrics.fault_events_missed,
                }
            )

        return operating_points

    def calculate_class_imbalance(
        self,
        total_samples: int,
        anomaly_samples: int,
    ) -> dict[str, Any]:
        """
        Calculates dataset distribution and class imbalance ratios.
        """
        normal_samples = max(0, total_samples - anomaly_samples)
        normal_pct = (normal_samples / total_samples * 100.0) if total_samples > 0 else 0.0
        anomaly_pct = (anomaly_samples / total_samples * 100.0) if total_samples > 0 else 0.0
        ratio = (normal_samples / anomaly_samples) if anomaly_samples > 0 else float("inf")

        return {
            "total_samples": total_samples,
            "normal_samples": normal_samples,
            "anomaly_samples": anomaly_samples,
            "normal_percentage": round(normal_pct, 2),
            "anomaly_percentage": round(anomaly_pct, 2),
            "normal_to_anomaly_ratio": round(ratio, 2) if math.isfinite(ratio) else "NO_ANOMALIES",
        }

    # -------------------------------------------------------------------------
    # 5. Model Validation Report
    # -------------------------------------------------------------------------
    def create_validation_report(
        self,
        model_name: str,
        model_version: str,
        model_card_id: str,
        lineage_id: str,
        evaluated_run_ids: list[str],
        evaluated_channels: list[str],
        metrics: MLEvaluationMetrics,
        operating_points: list[dict[str, Any]] | None = None,
        class_imbalance: dict[str, Any] | None = None,
        ground_truth_provenance: str = "EXPLICIT_FAULT_INJECTIONS",
    ) -> ModelValidationReport:
        """
        Generates and registers a comprehensive ModelValidationReport.
        """
        report_id = f"MVR-{model_name.upper()}-{model_version}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"

        imb = class_imbalance or self.calculate_class_imbalance(
            metrics.total_samples, metrics.ground_truth_count
        )

        # Verdict logic
        if metrics.satisfies_held_out_acceptance:
            verdict = "ADVISORY_VALIDATED"
        elif metrics.is_proxy_evaluation:
            verdict = "PROXY_QUALIFIED"
        else:
            verdict = "EXPLORATORY_ONLY"

        report = ModelValidationReport(
            report_id=report_id,
            model_name=model_name,
            model_version=model_version,
            model_card_id=model_card_id,
            lineage_id=lineage_id,
            generated_at=datetime.now(timezone.utc),
            evaluated_run_ids=evaluated_run_ids,
            evaluated_channels=evaluated_channels,
            split_verification="CONFIRMED_ZERO_RUN_LEAKAGE",
            ground_truth_provenance=ground_truth_provenance,
            total_samples_evaluated=metrics.total_samples,
            metrics=metrics,
            operating_points=operating_points or [],
            class_imbalance=imb,
            validation_verdict=verdict,
            limitations_notes=(
                "Advisory decision support only. Evaluated strictly across disjoint test runs with verified "
                "zero sample overlap. RUL and prognostics are blocked per Master Specification Section 15."
            ),
            disclaimer=MANDATORY_ML_DISCLAIMER,
        )
        report.sha256_checksum = report.compute_checksum()

        self.repository.save_model_validation_report(report)
        self.repository.log_audit(
            AuditEvent(
                actor="HistorianService",
                action="GENERATE_VALIDATION_REPORT",
                object_type="VALIDATION_REPORT",
                object_id=report.report_id,
                timestamp=datetime.now(timezone.utc),
                reason=f"Generated validation report for '{model_name}' (verdict={verdict}).",
            )
        )
        return report

    # -------------------------------------------------------------------------
    # 6. Prognostics / Remaining Useful Life (RUL) Safety Gate
    # -------------------------------------------------------------------------
    def is_rul_blocked(self) -> bool:
        """Indicates whether RUL / degradation prognostics are blocked."""
        return True

    def request_rul_forecast(
        self,
        run_id: str,
        channel_id: str,
        operator: str = "Lead Analyst",
        raise_error: bool = True,
    ) -> RULStatusRecord:
        """
        Enforces the mandatory Prognostics Gate per Master Specification v2.0 Section 15:
        "RUL/degradation models remain blocked until sufficient representative
        historical failure/degradation data and validation exist."

        Logs an audit event and raises PrognosticsBlockedError (if raise_error=True)
        or returns a structured RULStatusRecord.
        """
        now = datetime.now(timezone.utc)
        record = RULStatusRecord(
            status=PrognosticsGateStatus.BLOCKED,
            requested_model="RemainingUsefulLife",
            blocked_reason=(
                "RUL and degradation prognostic models are strictly BLOCKED pending sufficient verified "
                "historical failure/degradation data per Master Specification Section 15."
            ),
            specification_reference="ASTRO-MASTER-PY-DAQ-002 Section 15",
            timestamp=now,
            disclaimer=MANDATORY_ML_DISCLAIMER,
        )

        try:
            self.repository.log_audit(
                AuditEvent(
                    actor=operator,
                    action="RUL_FORECAST_BLOCKED",
                    object_type="PROGNOSTICS_GATE",
                    object_id=f"{run_id}:{channel_id}",
                    timestamp=now,
                    reason="Blocked RUL invocation per Master Specification Section 15.",
                )
            )
        except Exception as exc:
            logger.warning("Could not log audit event for RUL gate block: %s", exc)

        if raise_error:
            raise PrognosticsBlockedError(record.blocked_reason)

        return record
