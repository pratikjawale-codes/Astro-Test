"""Exploratory Machine Learning Anomaly Detection Engine.

Implements REQ-ML-001, REQ-ML-002:
- Statistical baseline detector (rolling Z-score).
- Unsupervised Isolation Forest detector using scikit-learn.
- Time-series feature engineering (rolling mean, std, RMS, slope, peak-to-peak).
- Held-out evaluation against ground-truth synthetic fault injection intervals.
- Metrics: Precision, Recall, F1-Score, False Alarm Rate, Detection Delay, and Missed Fault Events.
- Mandatory labeling: 'ADVISORY EXPLORATORY DETECTION ONLY'.
"""

import logging
from datetime import datetime
from typing import Any
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import RobustScaler

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.ml import (
    MANDATORY_ML_DISCLAIMER,
    AnomalyScoreRecord,
    MLEvaluationMetrics,
    MLModelConfig,
    MLModelType,
)

logger = logging.getLogger("astro_test.analytics.ml")


class FeatureExtractor:
    """
    Computes time-series sliding window features for exploratory anomaly detection.
    Features: value, rolling_mean, rolling_std, rolling_rms, rolling_slope, rolling_pk_to_pk.
    """

    @staticmethod
    def extract_features(
        records: list[MeasurementRecord],
        config: MLModelConfig,
    ) -> tuple[np.ndarray, list[str]]:
        """
        Extracts feature matrix X from measurement records.
        Returns:
            (X, feature_names) where X has shape (len(records), len(config.features)).
        """
        if not records:
            return np.empty((0, len(config.features))), config.features

        use_si = getattr(config, "use_canonical_si", False)
        values = np.array(
            [
                (r.canonical_value if use_si and getattr(r, "canonical_value", None) is not None else r.engineering_value)
                for r in records
            ],
            dtype=np.float64,
        )
        timestamps_s = np.array(
            [(r.source_timestamp - records[0].source_timestamp).total_seconds() for r in records],
            dtype=np.float64,
        )
        n = len(values)
        w = max(3, min(config.window_size, n))

        # 1. Rolling statistics calculation (Fully Vectorized O(n) via pandas and numpy)
        feature_dict: dict[str, np.ndarray] = {}

        if "value" in config.features:
            feature_dict["value"] = values

        needs_rolling = any(
            f in config.features
            for f in ("rolling_mean", "rolling_std", "rolling_rms", "rolling_pk_to_pk")
        )
        if needs_rolling:
            series = pd.Series(values)
            roll = series.rolling(window=w, min_periods=1)

            if "rolling_mean" in config.features:
                feature_dict["rolling_mean"] = roll.mean().to_numpy(dtype=np.float64)

            if "rolling_std" in config.features:
                feature_dict["rolling_std"] = (
                    series.rolling(window=w, min_periods=2)
                    .std(ddof=1)
                    .fillna(0.0)
                    .to_numpy(dtype=np.float64)
                )

            if "rolling_rms" in config.features:
                sq_series = pd.Series(values**2)
                feature_dict["rolling_rms"] = np.sqrt(
                    sq_series.rolling(window=w, min_periods=1)
                    .mean()
                    .to_numpy(dtype=np.float64)
                )

            if "rolling_pk_to_pk" in config.features:
                feature_dict["rolling_pk_to_pk"] = (
                    roll.max() - roll.min()
                ).to_numpy(dtype=np.float64)

        if "rolling_slope" in config.features:
            idx = np.arange(n)
            start_idx = np.maximum(0, idx - w + 1)
            valid = (idx - start_idx) >= 1
            dt = timestamps_s - timestamps_s[start_idx]
            dv = values - values[start_idx]
            slopes = np.zeros(n, dtype=np.float64)
            mask = valid & (dt > 1e-9)
            slopes[mask] = dv[mask] / dt[mask]
            feature_dict["rolling_slope"] = slopes

        # Assemble requested feature columns
        cols = []
        for feat in config.features:
            if feat in feature_dict:
                cols.append(feature_dict[feat])
            else:
                cols.append(values)  # Fallback to value if unrecognized

        X = np.column_stack(cols)
        # Ensure finite values
        X = np.nan_to_num(X, nan=0.0, posinf=0.0, neginf=0.0)
        return X, config.features


class StatisticalBaselineDetector:
    """
    Level 2 Baseline Anomaly Detector: Rolling Z-Score & Baseline Statistics.
    Evaluates deviation from baseline mean and variance.
    """

    def __init__(self, config: MLModelConfig | None = None) -> None:
        self.config = config or MLModelConfig(
            model_type=MLModelType.STATISTICAL_ZSCORE,
            model_name="StatisticalZScoreBaseline",
        )
        self.baseline_mean: float | None = None
        self.baseline_std: float | None = None

    def fit(self, baseline_records: list[MeasurementRecord]) -> None:
        """Computes baseline reference statistics on clean normal run measurements."""
        if not baseline_records:
            raise ValueError("Cannot fit StatisticalBaselineDetector on empty baseline records.")
        use_si = getattr(self.config, "use_canonical_si", False)
        vals = [
            (r.canonical_value if use_si and getattr(r, "canonical_value", None) is not None else r.engineering_value)
            for r in baseline_records
        ]
        self.baseline_mean = float(np.mean(vals))
        self.baseline_std = float(np.std(vals, ddof=1)) if len(vals) > 1 else 1.0
        if self.baseline_std < 1e-6:
            self.baseline_std = 1.0  # Prevent division by near-zero

    def predict(
        self,
        evaluation_records: list[MeasurementRecord],
        operational_state_mask: np.ndarray | list[bool] | None = None,
    ) -> list[AnomalyScoreRecord]:
        """Calculates point anomaly scores and flags deviations exceeding threshold."""
        if not evaluation_records:
            return []

        use_si = getattr(self.config, "use_canonical_si", False)
        vals = np.array(
            [
                (r.canonical_value if use_si and getattr(r, "canonical_value", None) is not None else r.engineering_value)
                for r in evaluation_records
            ],
            dtype=np.float64,
        )
        n = len(vals)
        w = max(3, min(self.config.window_size, n))

        # Use fitted baseline if available, otherwise sliding window (vectorized)
        use_fixed = self.baseline_mean is not None and self.baseline_std is not None
        if use_fixed:
            mu = self.baseline_mean
            sigma = self.baseline_std if self.baseline_std >= 1e-6 else 1.0
            z_scores = np.abs(vals - mu) / sigma
        else:
            s = pd.Series(vals)
            mu = s.rolling(window=w, min_periods=1).mean().to_numpy(dtype=np.float64)
            sigma = s.rolling(window=w, min_periods=2).std(ddof=1).fillna(1.0).to_numpy(dtype=np.float64)
            sigma = np.where(sigma < 1e-6, 1.0, sigma)
            z_scores = np.abs(vals - mu) / sigma

        norm_scores = np.minimum(1.0, z_scores / (2.0 * self.config.z_threshold))
        is_anomalies = z_scores >= self.config.z_threshold

        if operational_state_mask is not None:
            op_mask = np.asarray(operational_state_mask, dtype=bool)
            if len(op_mask) == n:
                is_anomalies = is_anomalies & op_mask
                norm_scores = np.where(op_mask, norm_scores, np.minimum(norm_scores, 0.05))

        results: list[AnomalyScoreRecord] = []
        for i, rec in enumerate(evaluation_records):
            results.append(
                AnomalyScoreRecord(
                    run_id=rec.run_id,
                    channel_id=rec.channel_id,
                    sequence_number=rec.sequence_number,
                    timestamp=rec.source_timestamp,
                    raw_score=float(z_scores[i]),
                    normalized_score=float(norm_scores[i]),
                    is_anomaly=bool(is_anomalies[i]),
                    model_name=self.config.model_name,
                    model_version=self.config.model_version,
                )
            )

        return results


class IsolationForestDetector:
    """
    Level 4 Unsupervised Machine Learning Detector using scikit-learn Isolation Forest.
    Strictly trained on normal baseline runs and evaluated on held-out fault runs.
    """

    def __init__(self, config: MLModelConfig | None = None) -> None:
        self.config = config or MLModelConfig(
            model_type=MLModelType.ISOLATION_FOREST,
            model_name="IsolationForest",
        )
        self.model: IsolationForest | None = None
        self.scaler: RobustScaler | None = None
        self.feature_names: list[str] = []

    def fit(self, baseline_records: list[MeasurementRecord]) -> None:
        """Trains Isolation Forest on clean baseline telemetry with zero test leakage."""
        if not baseline_records:
            raise ValueError("Cannot fit IsolationForestDetector on empty baseline records.")

        X_train, self.feature_names = FeatureExtractor.extract_features(baseline_records, self.config)
        if len(X_train) < 5:
            raise ValueError(f"Insufficient baseline samples ({len(X_train)}) to fit Isolation Forest.")

        if getattr(self.config, "use_robust_scaling", False):
            self.scaler = RobustScaler()
            X_train = self.scaler.fit_transform(X_train)
        else:
            self.scaler = None

        self.model = IsolationForest(
            n_estimators=self.config.n_estimators,
            contamination=self.config.contamination,
            random_state=self.config.random_state,
            n_jobs=1,
        )
        self.model.fit(X_train)

    def predict(
        self,
        evaluation_records: list[MeasurementRecord],
        operational_state_mask: np.ndarray | list[bool] | None = None,
    ) -> list[AnomalyScoreRecord]:
        """Inferences on evaluation run and outputs anomaly scores and detection flags."""
        if not evaluation_records:
            return []
        if self.model is None:
            raise RuntimeError("IsolationForestDetector must be fitted on baseline records before calling predict().")

        X_eval, _ = FeatureExtractor.extract_features(evaluation_records, self.config)
        if self.scaler is not None:
            X_eval = self.scaler.transform(X_eval)

        # scikit-learn: decision_function < 0 is anomaly, > 0 is inlier
        raw_decisions = self.model.decision_function(X_eval)
        preds = self.model.predict(X_eval)  # -1 = anomaly, 1 = normal

        norm_scores = 1.0 / (1.0 + np.exp(10.0 * raw_decisions))
        is_anomalies = (preds == -1)

        if operational_state_mask is not None:
            op_mask = np.asarray(operational_state_mask, dtype=bool)
            if len(op_mask) == len(evaluation_records):
                is_anomalies = is_anomalies & op_mask
                norm_scores = np.where(op_mask, norm_scores, np.minimum(norm_scores, 0.05))

        results: list[AnomalyScoreRecord] = []
        for i, rec in enumerate(evaluation_records):
            results.append(
                AnomalyScoreRecord(
                    run_id=rec.run_id,
                    channel_id=rec.channel_id,
                    sequence_number=rec.sequence_number,
                    timestamp=rec.source_timestamp,
                    raw_score=float(raw_decisions[i]),
                    normalized_score=float(norm_scores[i]),
                    is_anomaly=bool(is_anomalies[i]),
                    model_name=self.config.model_name,
                    model_version=self.config.model_version,
                )
            )

        return results


class ModelEvaluator:
    """
    Evaluates detector predictions against ground-truth synthetic fault intervals.
    Calculates precision, recall, F1, false alarm rates, and detection delays.
    """

    @staticmethod
    def evaluate(
        predictions: list[AnomalyScoreRecord],
        ground_truth_intervals: list[tuple[datetime, datetime]],
        sample_rate_hz: float = 50.0,
        model_name: str = "IsolationForest",
        model_type: MLModelType = MLModelType.ISOLATION_FOREST,
        baseline_run_id: str | None = None,
        baseline_source: str = "DISTINCT_SYNTHETIC_RUN",
        baseline_samples_used: int = 0,
        baseline_filtered_count: int = 0,
        is_held_out: bool = True,
        is_proxy_evaluation: bool = False,
        ground_truth_provenance: str = "EXPLICIT_FAULT_INJECTIONS",
        evaluation_run_id: str = "",
        channel_id: str = "",
        features_used: list[str] | None = None,
        hyperparameters: dict[str, Any] | None = None,
    ) -> MLEvaluationMetrics:
        """
        Computes formal evaluation metrics against ground-truth fault intervals.
        """
        total = len(predictions)
        if total == 0:
            return MLEvaluationMetrics(
                model_name=model_name,
                model_type=model_type,
                baseline_run_id=baseline_run_id,
                baseline_source=baseline_source,
                baseline_samples_used=baseline_samples_used,
                baseline_filtered_count=baseline_filtered_count,
                is_held_out=is_held_out,
                is_proxy_evaluation=is_proxy_evaluation,
                satisfies_held_out_acceptance=False,
                ground_truth_provenance=ground_truth_provenance,
                evaluation_run_id=evaluation_run_id,
                channel_id=channel_id,
                total_samples=0,
                ground_truth_count=0,
                predicted_count=0,
                true_positives=0,
                false_positives=0,
                false_negatives=0,
                true_negatives=0,
                precision=0.0,
                recall=0.0,
                f1_score=0.0,
                false_alarm_rate_per_1000=0.0,
                false_alarm_rate_per_hour=0.0,
                fault_events_total=len(ground_truth_intervals),
                fault_events_detected=0,
                fault_events_missed=len(ground_truth_intervals),
            )

        # 1. Determine ground truth label for each sample
        gt_flags: list[bool] = []
        for p in predictions:
            in_fault = any(start <= p.timestamp <= end for start, end in ground_truth_intervals)
            gt_flags.append(in_fault)

        # 2. Confusion matrix counts
        tp = sum(1 for p, gt in zip(predictions, gt_flags) if p.is_anomaly and gt)
        fp = sum(1 for p, gt in zip(predictions, gt_flags) if p.is_anomaly and not gt)
        fn = sum(1 for p, gt in zip(predictions, gt_flags) if not p.is_anomaly and gt)
        tn = sum(1 for p, gt in zip(predictions, gt_flags) if not p.is_anomaly and not gt)

        gt_count = sum(1 for gt in gt_flags if gt)
        pred_count = sum(1 for p in predictions if p.is_anomaly)

        # REQ-ML-001 Held-Out Acceptance Gate:
        # Requires a distinct clean baseline (is_held_out), no proxy quality-flag mapping (not is_proxy_evaluation),
        # AND non-empty explicit fault-injected ground truth (gt_count > 0). Clean runs with zero faults cannot satisfy the gate.
        has_explicit_faults = bool(len(ground_truth_intervals) > 0 and gt_count > 0)
        satisfies_acceptance = bool(is_held_out and not is_proxy_evaluation and has_explicit_faults)

        # 3. Precision, Recall, and F1
        if (tp + fp) > 0:
            precision = float(tp / (tp + fp))
        else:
            precision = 1.0 if gt_count == 0 else 0.0

        if (tp + fn) > 0:
            recall = float(tp / (tp + fn))
        else:
            recall = 1.0 if pred_count == 0 else 0.0

        if (precision + recall) > 0.0:
            f1 = float(2.0 * (precision * recall) / (precision + recall))
        else:
            f1 = 0.0

        # 4. False Alarm Rate
        normal_samples = tn + fp
        if normal_samples > 0:
            far_per_1000 = float((fp / normal_samples) * 1000.0)
            nominal_rate = max(1.0, sample_rate_hz)
            duration_normal_hours = normal_samples / (nominal_rate * 3600.0)
            far_per_hour = float(fp / duration_normal_hours) if duration_normal_hours > 0 else 0.0
        else:
            far_per_1000 = 0.0
            far_per_hour = 0.0

        # 5. Detection Delay & Fault Event Coverage (averages only caught intervals; report missed count)
        delays: list[float] = []
        for start, end in ground_truth_intervals:
            first_detection_ts = None
            for p in predictions:
                if p.timestamp >= start and p.timestamp <= end and p.is_anomaly:
                    first_detection_ts = p.timestamp
                    break
            if first_detection_ts is not None:
                delay_sec = max(0.0, (first_detection_ts - start).total_seconds())
                delays.append(delay_sec)

        mean_delay = float(np.mean(delays)) if delays else None
        events_total = len(ground_truth_intervals)
        events_detected = len(delays)
        events_missed = max(0, events_total - events_detected)

        return MLEvaluationMetrics(
            model_name=model_name,
            model_type=model_type,
            baseline_run_id=baseline_run_id,
            baseline_source=baseline_source,
            baseline_samples_used=baseline_samples_used,
            baseline_filtered_count=baseline_filtered_count,
            is_held_out=is_held_out,
            is_proxy_evaluation=is_proxy_evaluation,
            satisfies_held_out_acceptance=satisfies_acceptance,
            ground_truth_provenance=ground_truth_provenance,
            evaluation_run_id=evaluation_run_id,
            channel_id=channel_id,
            total_samples=total,
            ground_truth_count=gt_count,
            predicted_count=pred_count,
            true_positives=tp,
            false_positives=fp,
            false_negatives=fn,
            true_negatives=tn,
            precision=precision,
            recall=recall,
            f1_score=f1,
            false_alarm_rate_per_1000=far_per_1000,
            false_alarm_rate_per_hour=far_per_hour,
            detection_delay_seconds=mean_delay,
            fault_events_total=events_total,
            fault_events_detected=events_detected,
            fault_events_missed=events_missed,
            features_used=features_used or [],
            hyperparameters=hyperparameters or {},
            disclaimer=MANDATORY_ML_DISCLAIMER,
        )


class PhysicsInformedFFSCAnomalyEngine:
    """
    Live Multi-Channel Physics-Informed Anomaly Engine for FFSC Rocket Propulsion.

    Detects cross-sensor physical decoupling and combustion instability onset
    that single-channel static redlines miss:
      1. Chamber Pressure vs. Propellant Mass Flow residual (injector/c* loss)
      2. Axial Thrust vs. Chamber Pressure residual (nozzle/thrust decoupling)
      3. Ox-Rich vs. Fuel-Rich Preburner pressure balance residual
      4. Dynamic AC oscillation RMS energy (chugging / buzzing / screech onset)

    ADVISORY EXPLORATORY DETECTION ONLY — zero actuator/abort authority.
    """

    def __init__(self, z_threshold: float = 4.0, ac_window: int = 16) -> None:
        self.z_threshold = float(z_threshold)
        self.ac_window = max(4, int(ac_window))
        self.is_fitted = False
        self._pc_coef: np.ndarray | None = None
        self._pc_intercept: float = 0.0
        self._thrust_coef: np.ndarray | None = None
        self._thrust_intercept: float = 0.0
        self._pb_coef: np.ndarray | None = None
        self._pb_intercept: float = 0.0
        self._res_scales: dict[str, tuple[float, float]] = {}  # key -> (median, mad_scale)
        self._ac_history: list[float] = []

    @staticmethod
    def _fit_ridge(X: np.ndarray, y: np.ndarray, alpha: float = 1e-3) -> tuple[np.ndarray, float]:
        from sklearn.linear_model import Ridge

        model = Ridge(alpha=alpha)
        model.fit(X, y)
        return np.asarray(model.coef_, dtype=np.float64), float(model.intercept_)

    @staticmethod
    def _robust_stats(arr: np.ndarray) -> tuple[float, float]:
        med = float(np.median(arr))
        mad = float(np.median(np.abs(arr - med))) * 1.4826
        std = float(np.std(arr))
        scale = max(mad, std * 0.5, 1e-3)
        return med, scale

    def fit(self, nominal: dict[str, np.ndarray]) -> None:
        """Fits cross-channel FFSC physics models on nominal baseline telemetry."""
        pc = np.asarray(nominal["pc_bar"], dtype=np.float64)
        ox = np.asarray(nominal["mdot_ox_kg_s"], dtype=np.float64)
        fuel = np.asarray(nominal["mdot_fuel_kg_s"], dtype=np.float64)
        thrust = np.asarray(nominal["thrust_kn"], dtype=np.float64)
        oxpb = np.asarray(nominal["oxpb_bar"], dtype=np.float64)
        fpb = np.asarray(nominal["fpb_bar"], dtype=np.float64)

        X_flow = np.column_stack([ox, fuel])
        self._pc_coef, self._pc_intercept = self._fit_ridge(X_flow, pc)
        pc_res = pc - (X_flow @ self._pc_coef + self._pc_intercept)

        X_pc = pc.reshape(-1, 1)
        self._thrust_coef, self._thrust_intercept = self._fit_ridge(X_pc, thrust)
        thrust_res = thrust - (X_pc @ self._thrust_coef + self._thrust_intercept)

        X_fpb = fpb.reshape(-1, 1)
        self._pb_coef, self._pb_intercept = self._fit_ridge(X_fpb, oxpb)
        pb_res = oxpb - (X_fpb @ self._pb_coef + self._pb_intercept)

        pc_diff = np.diff(pc, prepend=pc[0])
        ac_rms = pd.Series(pc_diff).rolling(window=min(3, self.ac_window), min_periods=2).std(ddof=0).fillna(0.0).to_numpy()

        self._res_scales = {
            "pc_flow_residual": self._robust_stats(pc_res),
            "thrust_pc_residual": self._robust_stats(thrust_res),
            "preburner_balance_residual": self._robust_stats(pb_res),
            "combustion_ac_rms": self._robust_stats(ac_rms),
        }
        self._ac_history.clear()
        self.is_fitted = True

    def score_batch(self, signals: dict[str, np.ndarray]) -> dict[str, Any]:
        """Vectorized scoring of multi-channel FFSC arrays with fault-mechanism attribution."""
        if not self.is_fitted:
            raise RuntimeError("PhysicsInformedFFSCAnomalyEngine must be fitted before scoring.")

        pc = np.asarray(signals["pc_bar"], dtype=np.float64)
        ox = np.asarray(signals["mdot_ox_kg_s"], dtype=np.float64)
        fuel = np.asarray(signals["mdot_fuel_kg_s"], dtype=np.float64)
        thrust = np.asarray(signals["thrust_kn"], dtype=np.float64)
        oxpb = np.asarray(signals["oxpb_bar"], dtype=np.float64)
        fpb = np.asarray(signals["fpb_bar"], dtype=np.float64)

        X_flow = np.column_stack([ox, fuel])
        pc_res = pc - (X_flow @ self._pc_coef + self._pc_intercept)
        thrust_res = thrust - (pc.reshape(-1, 1) @ self._thrust_coef + self._thrust_intercept)
        pb_res = oxpb - (fpb.reshape(-1, 1) @ self._pb_coef + self._pb_intercept)
        pc_diff = np.diff(pc, prepend=pc[0])
        ac_rms = pd.Series(pc_diff).rolling(window=min(3, self.ac_window), min_periods=2).std(ddof=0).fillna(0.0).to_numpy()

        raw_map = {
            "pc_flow_residual": pc_res,
            "thrust_pc_residual": thrust_res,
            "preburner_balance_residual": pb_res,
            "combustion_ac_rms": ac_rms,
        }
        z_cols = []
        names = list(raw_map.keys())
        for name in names:
            med, scale = self._res_scales[name]
            z_cols.append(np.abs(raw_map[name] - med) / scale)

        z_mat = np.column_stack(z_cols)
        max_z = np.max(z_mat, axis=1)
        dom_idx = np.argmax(z_mat, axis=1)
        is_anom = max_z > self.z_threshold
        mechanisms = [names[i] if is_anom[k] else "NOMINAL" for k, i in enumerate(dom_idx)]
        return {
            "is_anomaly": is_anom,
            "max_z_score": max_z,
            "dominant_mechanism": mechanisms,
            "disclaimer": MANDATORY_ML_DISCLAIMER,
        }

    def score_sample(self, sample: dict[str, float]) -> dict[str, Any]:
        """Low-latency (<0.1 ms) live streaming inference for a single multi-channel snapshot."""
        if not self.is_fitted:
            return {"is_anomaly": False, "max_z_score": 0.0, "mechanism": "UNFITTED", "disclaimer": MANDATORY_ML_DISCLAIMER}

        pc = float(sample["pc_bar"])
        ox = float(sample["mdot_ox_kg_s"])
        fuel = float(sample["mdot_fuel_kg_s"])
        thrust = float(sample["thrust_kn"])
        oxpb = float(sample["oxpb_bar"])
        fpb = float(sample["fpb_bar"])

        self._ac_history.append(pc)
        if len(self._ac_history) > min(3, self.ac_window) + 1:
            self._ac_history.pop(0)
        ac_rms = float(np.std(np.diff(self._ac_history))) if len(self._ac_history) >= 3 else 0.0

        residuals = {
            "pc_flow_residual": pc - (ox * float(self._pc_coef[0]) + fuel * float(self._pc_coef[1]) + self._pc_intercept),
            "thrust_pc_residual": thrust - (pc * float(self._thrust_coef[0]) + self._thrust_intercept),
            "preburner_balance_residual": oxpb - (fpb * float(self._pb_coef[0]) + self._pb_intercept),
            "combustion_ac_rms": ac_rms,
        }
        best_name = "NOMINAL"
        best_z = 0.0
        for name, val in residuals.items():
            med, scale = self._res_scales[name]
            z = abs(val - med) / scale
            if z > best_z:
                best_z = z
                best_name = name
        is_anom = best_z > self.z_threshold
        return {
            "is_anomaly": is_anom,
            "max_z_score": best_z,
            "mechanism": best_name if is_anom else "NOMINAL",
            "disclaimer": MANDATORY_ML_DISCLAIMER,
        }

    @staticmethod
    def evaluate_detection(predicted: np.ndarray, truth: np.ndarray) -> tuple[float, float, float]:
        """Computes (precision, recall, f1) against boolean ground-truth fault mask."""
        pred_b = np.asarray(predicted, dtype=bool)
        true_b = np.asarray(truth, dtype=bool)
        tp = int(np.count_nonzero(pred_b & true_b))
        fp = int(np.count_nonzero(pred_b & ~true_b))
        fn = int(np.count_nonzero(~pred_b & true_b))
        precision = tp / max(1, tp + fp)
        recall = tp / max(1, tp + fn)
        f1 = (2.0 * precision * recall) / max(1e-9, precision + recall)
        return precision, recall, f1
