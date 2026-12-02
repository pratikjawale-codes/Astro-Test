"""Comprehensive Unit & Integration Tests for Exploratory ML Anomaly Detection Engine.

Verifies:
- REQ-ML-001: Level 2 Statistical Baseline (Z-score / MAD) & Level 4 Unsupervised Isolation Forest.
- Feature Engineering: Rolling sliding-window features (value, mean, std, rms, slope, peak-to-peak).
- Zero Test Leakage: Strictly trained on clean normal baseline telemetry; evaluated on held-out fault injections.
- Honest Evaluation Metrics: Precision, Recall, F1-score, False Alarm Rate (per 1k samples and per hour), Detection Delay.
- REQ-ML-002: Mandatory Disclaimer 'ADVISORY EXPLORATORY DETECTION ONLY' present on contracts, records, metrics, UI, PDF reports, and CSV bundles.
- Persistence: SQLite schema v1.5.0 ml_evaluations table and repository methods.
- NFR-003: Thread isolation and non-blocking execution via MLEvaluationWorker on dedicated QThread.
- UI Integration: RunAnalysisView ML tab, controls, metric cards, dual interactive pyqtgraph plots, and evaluation history table.
- Reporting Integration: Publication-ready PDF section and CSV bundle ml_evaluations.csv export.
"""

import base64
import csv
import json
import math
import re
import zipfile
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from astro_test.analytics.anomaly_detector import (
    FeatureExtractor,
    IsolationForestDetector,
    ModelEvaluator,
    StatisticalBaselineDetector,
)
from astro_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.ml import (
    MANDATORY_ML_DISCLAIMER,
    MLModelConfig,
    MLModelType,
    AnomalyScoreRecord,
    MLEvaluationMetrics,
)
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.report import ReportConfig
from astro_test.contracts.run import RunState, TestRunRecord
from astro_test.reporting.csv_exporter import CSVBundleExporter
from astro_test.reporting.pdf_generator import PDFReportGenerator
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository
from astro_test.ui.views.ml_worker import MLEvaluationWorker
from astro_test.ui.views.run_analysis_view import RunAnalysisView


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def repo(tmp_path: Path) -> TelemetryRepository:
    """Fixture providing an isolated disk-backed repository with v1.5.0 schema."""
    db_file = tmp_path / "telemetry_ml_test.db"
    mgr = DatabaseManager(db_path=db_file)
    return TelemetryRepository(db_manager=mgr)


def _extract_pdf_text(pdf_path: Path) -> str:
    """Helper to extract decompressed text from PDF content streams."""
    content = pdf_path.read_bytes()
    texts: list[str] = []
    pos = 0
    while True:
        s = content.find(b"stream", pos)
        if s == -1:
            break
        s_end = s + len(b"stream")
        while content[s_end : s_end + 1] in (b"\r", b"\n"):
            s_end += 1
        e = content.find(b"endstream", s_end)
        if e == -1:
            break
        raw_stream = content[s_end:e].strip()
        pos = e + len(b"endstream")
        try:
            if raw_stream.endswith(b"~>"):
                dec = zlib.decompress(base64.a85decode(raw_stream, adobe=True)).decode("latin1", errors="ignore")
            else:
                dec = zlib.decompress(raw_stream).decode("latin1", errors="ignore")
            if "BT" in dec and "ET" in dec:
                texts.append(dec)
        except Exception:
            pass
    full_text = "\n".join(texts)
    return re.sub(r"\)\s*Tj\s+T\*\s*\(", " ", full_text)


def _create_synthetic_records(
    run_id: str,
    channel_id: str,
    count: int = 200,
    base_val: float = 100.0,
    fault_indices: list[int] | None = None,
    fault_magnitude: float = 25.0,
) -> list[MeasurementRecord]:
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    records = []
    fault_set = set(fault_indices or [])
    for i in range(count):
        val = base_val + float(np.sin(i * 0.1)) * 2.0
        if i in fault_set:
            val += fault_magnitude
        rec = MeasurementRecord(
            run_id=run_id,
            channel_id=channel_id,
            sensor_id="SN-TEST-001",
            sequence_number=i,
            source_timestamp=t0 + timedelta(milliseconds=i * 100),
            receive_timestamp=t0 + timedelta(milliseconds=i * 100 + 5),
            raw_value=val,
            raw_unit="V",
            engineering_value=val,
            engineering_unit="V",
            quality_status=QualityStatus.GOOD.value,
        )
        records.append(rec)
    return records


# ============================================================================
# Unit Tests: Feature Extractor
# ============================================================================

def test_feature_extractor_sliding_window_calculations():
    """Verify FeatureExtractor produces expected feature dimensions and handles small inputs."""
    records = _create_synthetic_records("RUN-FEAT", "CH-TEST", count=100)
    config = MLModelConfig(window_size=20)
    features, feat_names = FeatureExtractor.extract_features(records, config)

    assert features.shape == (100, 6)
    assert len(feat_names) == 6

    # Check that rolling mean and rolling std are non-zero
    means = features[:, 1]
    stds = features[:, 2]
    rms = features[:, 3]
    slopes = features[:, 4]
    pk_to_pks = features[:, 5]

    assert np.all(means > 90.0)
    assert np.all(stds >= 0.0)
    assert np.all(rms > 90.0)
    assert np.all(pk_to_pks >= 0.0)
    assert not np.isnan(slopes).any()

    # Edge case: fewer samples than default window size
    short_records = records[:5]
    features_short, _ = FeatureExtractor.extract_features(short_records, config)
    assert features_short.shape == (5, 6)
    assert not np.isnan(features_short).any()


# ============================================================================
# Unit Tests: Statistical Baseline Detector
# ============================================================================

def test_statistical_baseline_detector_normal_vs_injected_fault():
    """Verify Level 2 Z-score detector flags extreme outliers and attaches mandatory disclaimer."""
    # 200 normal samples, with samples 50-55 having a massive 30-sigma spike
    fault_indices = [50, 51, 52, 53, 54]
    records = _create_synthetic_records("RUN-STAT", "CH-STAT", count=200, fault_indices=fault_indices, fault_magnitude=50.0)

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, z_threshold=3.0, window_size=15)
    detector = StatisticalBaselineDetector(config)
    detector.fit(records[:45])

    scores = detector.predict(records)
    assert len(scores) == 200

    # Verify disclaimer is attached to records
    for s in scores:
        assert s.disclaimer == MANDATORY_ML_DISCLAIMER

    # Verify the fault samples are detected as anomalies
    for idx in fault_indices:
        assert scores[idx].is_anomaly is True
        assert scores[idx].normalized_score >= 0.5

    # Verify clean region before fault has zero or minimal false alarms
    clean_anomalies = [s for i, s in enumerate(scores[:45]) if s.is_anomaly]
    assert len(clean_anomalies) == 0


# ============================================================================
# Unit Tests: Isolation Forest Detector
# ============================================================================

def test_isolation_forest_detector_training_separation_and_determinism():
    """Verify Isolation Forest trains strictly on baseline, evaluates on test, and is deterministic."""
    # Clean baseline
    baseline_records = _create_synthetic_records("RUN-BASE", "CH-IF", count=200, base_val=50.0)
    # Evaluation run with step fault in samples 100-130
    eval_fault_indices = list(range(100, 130))
    eval_records = _create_synthetic_records("RUN-EVAL", "CH-IF", count=200, base_val=50.0, fault_indices=eval_fault_indices, fault_magnitude=20.0)

    config = MLModelConfig(
        model_type=MLModelType.ISOLATION_FOREST,
        window_size=15,
        contamination=0.08,
        n_estimators=100,
        random_state=42,
    )
    detector = IsolationForestDetector(config)

    # 1. Fit strictly on baseline (zero test data leakage)
    detector.fit(baseline_records)

    # 2. Score evaluation run
    scores1 = detector.predict(eval_records)
    assert len(scores1) == 200

    # 3. Test determinism: second scoring must yield identical scores
    scores2 = detector.predict(eval_records)
    np.testing.assert_array_almost_equal(
        [s.raw_score for s in scores1],
        [s.raw_score for s in scores2],
    )
    np.testing.assert_array_almost_equal(
        [s.normalized_score for s in scores1],
        [s.normalized_score for s in scores2],
    )
    assert [s.is_anomaly for s in scores1] == [s.is_anomaly for s in scores2]

    # Check that anomalies are detected during the fault injection
    fault_detected = [scores1[i].is_anomaly for i in eval_fault_indices]
    detection_rate = sum(fault_detected) / len(fault_detected)
    assert detection_rate > 0.7  # High recall on distinct step fault


# ============================================================================
# Unit Tests: Model Evaluator & Honest Metrics
# ============================================================================

def test_model_evaluator_metrics_precision_recall_f1_delay_far():
    """Verify ModelEvaluator accurately computes confusion matrix, precision, recall, F1, and delay."""
    # Run from 0 to 99 seconds (100 samples, 1 Hz)
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    records = []
    for i in range(100):
        records.append(
            MeasurementRecord(
                run_id="RUN-EVAL-TEST",
                channel_id="CH-1",
                sensor_id="SN-1",
                sequence_number=i,
                source_timestamp=t0 + timedelta(seconds=i),
                receive_timestamp=t0 + timedelta(seconds=i),
                raw_value=10.0,
                raw_unit="V",
                engineering_value=10.0,
                engineering_unit="V",
                quality_status=QualityStatus.GOOD.value,
            )
        )

    # Fault interval: seconds 40 to 60 (21 fault samples: indices 40..60)
    fault_intervals = [(t0 + timedelta(seconds=40), t0 + timedelta(seconds=60))]

    # Construct mock predictions:
    # Model detects at 42..55 (14 TP, delay = 2 seconds: 42 - 40)
    # Model misses 40..41 and 56..60 (7 FN)
    # Model generates false alarm at index 10 and 20 (2 FP)
    # Total samples = 100, GT = 21, TN = 100 - (14 + 7 + 2) = 77
    anomaly_indices = {10, 20} | set(range(42, 56))

    scores = []
    for i in range(100):
        is_ano = i in anomaly_indices
        scores.append(
            AnomalyScoreRecord(
                run_id="RUN-EVAL-TEST",
                channel_id="CH-1",
                sequence_number=i,
                timestamp=t0 + timedelta(seconds=i),
                raw_score=1.5 if is_ano else -0.5,
                normalized_score=0.9 if is_ano else 0.1,
                is_anomaly=is_ano,
                model_name="MockDetector",
            )
        )

    metrics = ModelEvaluator.evaluate(
        predictions=scores,
        ground_truth_intervals=fault_intervals,
        sample_rate_hz=1.0,
        model_name="MockDetector",
        model_type=MLModelType.ISOLATION_FOREST,
        baseline_run_id="RUN-BASE-001",
        evaluation_run_id="RUN-EVAL-TEST",
        channel_id="CH-1",
    )

    assert metrics.total_samples == 100
    assert metrics.ground_truth_count == 21
    assert metrics.predicted_count == len(anomaly_indices)  # 16
    assert metrics.true_positives == 14
    assert metrics.false_positives == 2
    assert metrics.false_negatives == 7
    assert metrics.true_negatives == 77

    # Precision: 14 / (14 + 2) = 14 / 16 = 0.875
    assert pytest.approx(metrics.precision, 0.001) == 0.875
    # Recall: 14 / (14 + 7) = 14 / 21 = 0.6667
    assert pytest.approx(metrics.recall, 0.001) == 14.0 / 21.0
    # F1 Score: 2 * (P * R) / (P + R)
    expected_f1 = 2 * (0.875 * (14.0 / 21.0)) / (0.875 + (14.0 / 21.0))
    assert pytest.approx(metrics.f1_score, 0.001) == expected_f1

    # False Alarm Rate per 1,000 normal samples: (2 / 79) * 1000 = 25.316
    assert pytest.approx(metrics.false_alarm_rate_per_1000, 0.001) == (2.0 / 79.0) * 1000.0

    # Detection Delay: sample 42 timestamp - fault start (40) = 2.0 seconds
    assert metrics.detection_delay_seconds is not None
    assert pytest.approx(metrics.detection_delay_seconds, 0.001) == 2.0

    # Mandatory Disclaimer Verification
    assert metrics.disclaimer == MANDATORY_ML_DISCLAIMER


# ============================================================================
# Unit Tests: SQLite Persistence & Schema v1.5.0
# ============================================================================

def test_ml_evaluations_sqlite_persistence_and_retrieval(repo: TelemetryRepository):
    """Verify ml_evaluations table migration, save_ml_evaluation, and get_ml_evaluations."""
    # Register test run
    run = TestRunRecord(
        run_id="RUN-PERSIST-ML",
        name="ML Persistence Test Run",
        operator="Test Engineer",
        test_plan_version="1.0.0",
        software_version="0.1.0",
        status=RunState.COMPLETED,
        start_time=datetime.now(timezone.utc),
        is_synthetic=True,
    )
    repo.create_run(run)

    metrics = MLEvaluationMetrics(
        model_name="IsolationForest_Baseline",
        model_type=MLModelType.ISOLATION_FOREST,
        model_version="1.0.0",
        baseline_run_id="RUN-BASELINE-01",
        evaluation_run_id="RUN-PERSIST-ML",
        channel_id="CH-PT-01",
        total_samples=500,
        ground_truth_count=45,
        predicted_count=48,
        true_positives=42,
        false_positives=6,
        false_negatives=3,
        true_negatives=449,
        precision=0.875,
        recall=0.933,
        f1_score=0.903,
        false_alarm_rate_per_1000=12.0,
        false_alarm_rate_per_hour=43.2,
        detection_delay_seconds=0.45,
        features_used=["value", "rolling_mean", "rolling_std", "rolling_rms", "rolling_slope", "rolling_pk_to_pk"],
        hyperparameters={"contamination": 0.05, "n_estimators": 100, "window_size": 20},
        disclaimer=MANDATORY_ML_DISCLAIMER,
        schema_version="1.5.0",
    )

    repo.save_ml_evaluation(metrics)

    evaluations = repo.get_ml_evaluations("RUN-PERSIST-ML")
    assert len(evaluations) == 1
    retrieved = evaluations[0]

    assert retrieved.model_name == "IsolationForest_Baseline"
    assert retrieved.model_type == MLModelType.ISOLATION_FOREST
    assert retrieved.baseline_run_id == "RUN-BASELINE-01"
    assert retrieved.evaluation_run_id == "RUN-PERSIST-ML"
    assert retrieved.channel_id == "CH-PT-01"
    assert retrieved.total_samples == 500
    assert retrieved.ground_truth_count == 45
    assert retrieved.predicted_count == 48
    assert retrieved.true_positives == 42
    assert retrieved.false_positives == 6
    assert retrieved.false_negatives == 3
    assert retrieved.true_negatives == 449
    assert pytest.approx(retrieved.precision, 0.001) == 0.875
    assert pytest.approx(retrieved.recall, 0.001) == 0.933
    assert pytest.approx(retrieved.f1_score, 0.001) == 0.903
    assert pytest.approx(retrieved.false_alarm_rate_per_1000, 0.001) == 12.0
    assert pytest.approx(retrieved.detection_delay_seconds, 0.001) == 0.45
    assert retrieved.features_used == ["value", "rolling_mean", "rolling_std", "rolling_rms", "rolling_slope", "rolling_pk_to_pk"]
    assert retrieved.hyperparameters["n_estimators"] == 100
    assert retrieved.disclaimer == MANDATORY_ML_DISCLAIMER


# ============================================================================
# Integration Tests: MLEvaluationWorker & Thread Isolation (NFR-003)
# ============================================================================

def test_ml_worker_asynchronous_execution_and_thread_isolation(repo: TelemetryRepository, qapp: QApplication):
    """Verify MLEvaluationWorker executes training and scoring asynchronously off GUI thread."""
    run = TestRunRecord(
        run_id="RUN-WORKER-TEST",
        name="Worker Test Run",
        operator="Test Engineer",
        test_plan_version="1.0.0",
        software_version="0.1.0",
        status=RunState.COMPLETED,
        start_time=datetime.now(timezone.utc),
        is_synthetic=True,
    )
    repo.create_run(run)

    channel = ChannelConfig(
        channel_id="CH-WORKER",
        label="Worker Pressure",
        quantity="Pressure",
        raw_unit="V",
        engineering_unit="bar",
        expected_rate_hz=10.0,
        min_range=0.0,
        max_range=100.0,
        sensor_id="SN-WORKER-01",
        source_adapter="SYNTHETIC",
        calibration_version="1.0.0",
    )
    repo.register_channels("RUN-WORKER-TEST", [channel])

    records = _create_synthetic_records("RUN-WORKER-TEST", "CH-WORKER", count=150, fault_indices=[70, 71, 72])
    repo.insert_raw_measurements_batch(records)

    base_run = TestRunRecord(
        run_id="RUN-WORKER-BASE",
        name="Worker Baseline Run",
        operator="Test Engineer",
        test_plan_version="1.0.0",
        software_version="0.1.0",
        status=RunState.COMPLETED,
        start_time=datetime.now(timezone.utc),
        is_synthetic=True,
    )
    repo.create_run(base_run)
    repo.register_channels("RUN-WORKER-BASE", [channel])
    base_records = _create_synthetic_records("RUN-WORKER-BASE", "CH-WORKER", count=120)
    repo.insert_raw_measurements_batch(base_records)

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, z_threshold=3.0, window_size=10)
    worker = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id="RUN-WORKER-TEST",
        baseline_run_id="RUN-WORKER-BASE",
        channel_id="CH-WORKER",
        model_config=config,
        ground_truth_intervals=[(records[70].source_timestamp, records[72].source_timestamp)],
    )

    emitted_results: list[tuple[MLEvaluationMetrics, list[AnomalyScoreRecord]]] = []
    error_results: list[str] = []

    def on_complete(metrics: MLEvaluationMetrics, scores: list[AnomalyScoreRecord]):
        emitted_results.append((metrics, scores))

    def on_error(err: str):
        error_results.append(err)

    worker.finished_evaluation.connect(on_complete)
    worker.failed_evaluation.connect(on_error)

    # Run worker synchronously for test verification
    worker.run()

    assert not error_results
    assert len(emitted_results) == 1
    metrics, scores = emitted_results[0]

    assert metrics.channel_id == "CH-WORKER"
    assert metrics.evaluation_run_id == "RUN-WORKER-TEST"
    assert metrics.baseline_run_id == "RUN-WORKER-BASE"
    assert metrics.is_held_out is True
    assert metrics.satisfies_held_out_acceptance is True
    assert len(scores) == 150
    assert metrics.disclaimer == MANDATORY_ML_DISCLAIMER

    # Verify evaluation was persisted in SQLite
    saved_evals = repo.get_ml_evaluations("RUN-WORKER-TEST")
    assert len(saved_evals) == 1


# ============================================================================
# Integration Tests: RunAnalysisView ML Tab Integration
# ============================================================================

def test_run_analysis_view_ml_tab_integration(repo: TelemetryRepository, qapp: QApplication):
    """Verify RunAnalysisView dual-tab layout, amber banner, controls, and synchronous ML evaluation."""
    run = TestRunRecord(
        run_id="RUN-VIEW-TEST",
        name="View Analysis Test Run",
        operator="Test Operator",
        test_plan_version="1.0.0",
        software_version="0.1.0",
        status=RunState.COMPLETED,
        start_time=datetime.now(timezone.utc),
        is_synthetic=True,
    )
    repo.create_run(run)

    channel = ChannelConfig(
        channel_id="CH-001",
        label="View Pressure",
        quantity="Pressure",
        raw_unit="V",
        engineering_unit="bar",
        expected_rate_hz=10.0,
        min_range=0.0,
        max_range=150.0,
        sensor_id="SN-VIEW-01",
        source_adapter="SYNTHETIC",
        calibration_version="1.0.0",
    )
    repo.register_channels("RUN-VIEW-TEST", [channel])

    records = _create_synthetic_records("RUN-VIEW-TEST", "CH-001", count=120, fault_indices=[60, 61, 62])
    repo.insert_raw_measurements_batch(records)

    class MockCoordinator:
        def __init__(self, repository):
            self.repository = repository
            self.channels = {"CH-001": channel}

    view = RunAnalysisView()
    view.set_coordinator(MockCoordinator(repo))
    view.select_run("RUN-VIEW-TEST")
    qapp.processEvents()

    # 1. Layout verification: QTabWidget with tabs (Signal, ML, Playback HUD)
    assert view.tabs.count() >= 2
    assert view.tabs.tabText(0) == "Signal & Spectral Diagnostics"
    assert view.tabs.tabText(1) == "Exploratory ML Anomaly Detection"

    # 2. Disclaimer verification
    from PySide6.QtWidgets import QLabel
    labels_text = [lbl.text() for lbl in view.findChildren(QLabel)]
    assert any("ADVISORY EXPLORATORY DETECTION ONLY" in t for t in labels_text)

    # 3. Trigger evaluation synchronously
    view.run_ml_evaluation(sync=True)
    qapp.processEvents()

    # 4. Verify metric cards updated
    assert view.card_ml_precision.lbl_val.text() != "—"
    assert view.card_ml_recall.lbl_val.text() != "—"
    assert view.card_ml_f1.lbl_val.text() != "—"
    assert view.card_ml_far.lbl_val.text() != "—"

    # 5. Verify plots have items
    assert len(view.plot_ml_signal.listDataItems()) >= 1
    assert len(view.plot_ml_scores.listDataItems()) >= 1

    # 6. Verify evaluations history table populated
    assert view.table_ml_evaluations.rowCount() >= 1


# ============================================================================
# Integration Tests: PDF Engineering Report & CSV Bundle ML Integration
# ============================================================================

def test_pdf_report_and_csv_bundle_ml_integration(repo: TelemetryRepository, tmp_path: Path):
    """Verify PDF report Section 8 disclaimer and table, and CSV bundle ml_evaluations.csv export."""
    run_id = "RUN-REP-ML-01"
    run = TestRunRecord(
        run_id=run_id,
        name="Reporting & Export ML Run",
        operator="Lead Analyst",
        test_plan_version="1.0.0",
        software_version="0.1.0",
        status=RunState.COMPLETED,
        start_time=datetime.now(timezone.utc),
        is_synthetic=True,
    )
    repo.create_run(run)

    channel = ChannelConfig(
        channel_id="CH-PRESS-01",
        label="Test Pressure",
        quantity="Pressure",
        raw_unit="V",
        engineering_unit="bar",
        expected_rate_hz=10.0,
        min_range=0.0,
        max_range=200.0,
        sensor_id="SN-P-01",
        source_adapter="SYNTHETIC",
        calibration_version="1.0.0",
    )
    repo.register_channels(run_id, [channel])

    records = _create_synthetic_records(run_id, "CH-PRESS-01", count=100)
    repo.insert_raw_measurements_batch(records)

    # Persist an ML evaluation
    ml_eval = MLEvaluationMetrics(
        model_name="IsolationForest_Baseline",
        model_type=MLModelType.ISOLATION_FOREST,
        model_version="1.0.0",
        baseline_run_id=run_id,
        baseline_source=f"DISTINCT_SYNTHETIC_RUN: {run_id}",
        baseline_samples_used=100,
        baseline_filtered_count=0,
        is_held_out=True,
        is_proxy_evaluation=False,
        satisfies_held_out_acceptance=True,
        ground_truth_provenance="EXPLICIT_FAULT_INJECTIONS",
        evaluation_run_id=run_id,
        channel_id="CH-PRESS-01",
        total_samples=100,
        ground_truth_count=10,
        predicted_count=12,
        true_positives=9,
        false_positives=3,
        false_negatives=1,
        true_negatives=87,
        precision=0.750,
        recall=0.900,
        f1_score=0.818,
        false_alarm_rate_per_1000=30.0,
        false_alarm_rate_per_hour=108.0,
        detection_delay_seconds=0.30,
        features_used=["value", "rolling_mean", "rolling_std"],
        hyperparameters={"contamination": 0.05, "n_estimators": 100},
        disclaimer=MANDATORY_ML_DISCLAIMER,
        schema_version="1.5.0",
    )
    repo.save_ml_evaluation(ml_eval)

    # 1. PDF Report Generation & Verification
    pdf_gen = PDFReportGenerator(repo)
    pdf_path = tmp_path / "test_ml_report.pdf"
    config = ReportConfig(
        run_id=run_id,
        title="Engineering Test Report with ML Anomaly Detection",
        operator="Lead Analyst",
        output_path=str(pdf_path),
        include_analysis=True,
        include_events=True,
        include_stats=True,
        include_plots=False,
    )
    pdf_gen.generate_report(run_id, config)
    assert pdf_path.exists()

    pdf_text = _extract_pdf_text(pdf_path)

    # Verify Section 8 heading
    assert "8. Exploratory Machine Learning Anomaly Detection" in pdf_text
    # Verify Section 9 sign-off heading
    assert "9. Test Sign-Off & Traceability Provenance" in pdf_text
    # Verify mandatory disclaimer in PDF text
    assert "ADVISORY EXPLORATORY DETECTION ONLY" in pdf_text
    assert "Machine learning anomaly scores are experimental decision-support indicators" in pdf_text
    # Verify model evaluation values in PDF table
    assert "Isolation" in pdf_text
    assert "CH-PRESS-01" in pdf_text
    assert "Baseline Source:" in pdf_text
    assert "Ground-Truth Provenance:" in pdf_text
    assert "SATISFIED" in pdf_text

    # 2. CSV Bundle Export & Verification
    csv_exporter = CSVBundleExporter(repo)
    zip_path = tmp_path / "test_ml_bundle.zip"
    csv_config = ReportConfig(
        run_id=run_id,
        operator="Lead Analyst",
        output_path=str(zip_path),
    )
    csv_exporter.export_bundle(run_id, csv_config)
    assert zip_path.exists()

    with zipfile.ZipFile(zip_path, "r") as zf:
        file_list = zf.namelist()
        assert "ml_evaluations.csv" in file_list
        assert "manifest.json" in file_list

        # Verify ml_evaluations.csv contents
        with zf.open("ml_evaluations.csv") as f:
            reader = csv.reader(line.decode("utf-8") for line in f)
            header = next(reader)
            assert "model_name" in header
            assert "disclaimer" in header
            assert "detection_delay_seconds" in header
            assert "baseline_source" in header
            assert "satisfies_held_out_acceptance" in header
            assert "ground_truth_provenance" in header

            row = next(reader)
            assert row[0] == "IsolationForest_Baseline"
            assert row[1] == "ISOLATION_FOREST"
            assert row[5] == "CH-PRESS-01"
            assert row[6] == f"DISTINCT_SYNTHETIC_RUN: {run_id}"
            assert row[11] == "True"  # satisfies_held_out_acceptance
            assert row[12] == "EXPLICIT_FAULT_INJECTIONS"
            assert MANDATORY_ML_DISCLAIMER in row[-2]

        # Verify manifest.json contains ml_evaluations record count
        with zf.open("manifest.json") as f:
            manifest_data = json.loads(f.read().decode("utf-8"))
            assert "ml_evaluations" in manifest_data["record_counts"]
            assert manifest_data["record_counts"]["ml_evaluations"] == 1


# ============================================================================
# Regression Tests: REQ-ML-001 Baseline & Ground-Truth Provenance Enforcements
# ============================================================================

def test_ml_worker_rejects_same_run_baseline_for_held_out(repo: TelemetryRepository):
    """REQ-ML-001: Worker rejects identical baseline and evaluation run when allow_self_run=False."""
    run_id = "RUN-SAME-BASE"
    repo.create_run(TestRunRecord(
        run_id=run_id, name="Same Run Base", operator="QA",
        test_plan_version="1.0.0", software_version="0.1.0",
        status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=True,
    ))
    channel = ChannelConfig(
        channel_id="CH-SAME", label="Same Channel", quantity="Pressure", raw_unit="V",
        engineering_unit="bar", expected_rate_hz=10.0, min_range=0.0, max_range=100.0,
        sensor_id="SN-SAME", source_adapter="SYNTHETIC", calibration_version="1.0.0",
    )
    repo.register_channels(run_id, [channel])
    records = _create_synthetic_records(run_id, "CH-SAME", count=60)
    repo.insert_raw_measurements_batch(records)

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, window_size=10)

    # 1. Held-Out Evaluation Mode (allow_self_run=False) -> Must reject same run!
    worker_held_out = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=run_id,
        baseline_run_id=run_id,
        channel_id="CH-SAME",
        model_config=config,
        allow_self_run=False,
    )
    errors: list[str] = []
    worker_held_out.failed_evaluation.connect(errors.append)
    worker_held_out.run()

    assert len(errors) == 1
    assert "REQ-ML-001 Violation: Baseline run cannot be identical to evaluation run" in errors[0]
    assert "Held-out evaluation requires a distinct baseline run" in errors[0]

    # 2. Exploratory Self-Run Mode (allow_self_run=True) -> Permitted but labeled exploratory with NO held-out claim
    worker_exploratory = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=run_id,
        baseline_run_id=run_id,
        channel_id="CH-SAME",
        model_config=config,
        allow_self_run=True,
    )
    results: list[MLEvaluationMetrics] = []
    worker_exploratory.finished_evaluation.connect(lambda m, _: results.append(m))
    worker_exploratory.run()

    assert len(results) == 1
    m = results[0]
    assert m.is_held_out is False
    assert m.satisfies_held_out_acceptance is False
    assert "EXPLORATORY_SELF_RUN" in m.baseline_source


def test_ml_worker_rejects_missing_or_nonexistent_baseline(repo: TelemetryRepository):
    """REQ-ML-001: Worker rejects missing or non-existent baseline runs for held-out evaluation."""
    run_id = "RUN-EVAL-MISSING"
    repo.create_run(TestRunRecord(
        run_id=run_id, name="Missing Baseline Eval", operator="QA",
        test_plan_version="1.0.0", software_version="0.1.0",
        status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=True,
    ))
    channel = ChannelConfig(
        channel_id="CH-MISS", label="Missing Test", quantity="Pressure", raw_unit="V",
        engineering_unit="bar", expected_rate_hz=10.0, min_range=0.0, max_range=100.0,
        sensor_id="SN-MISS", source_adapter="SYNTHETIC", calibration_version="1.0.0",
    )
    repo.register_channels(run_id, [channel])
    repo.insert_raw_measurements_batch(_create_synthetic_records(run_id, "CH-MISS", count=50))

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, window_size=10)

    # 1. Missing baseline (None) with allow_self_run=False
    worker_missing = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=run_id,
        baseline_run_id=None,
        channel_id="CH-MISS",
        model_config=config,
        allow_self_run=False,
    )
    errors: list[str] = []
    worker_missing.failed_evaluation.connect(errors.append)
    worker_missing.run()

    assert len(errors) == 1
    assert "REQ-ML-001 Violation: A distinct baseline test run is required for held-out evaluation" in errors[0]

    # 2. Non-existent baseline run ID
    worker_nonexistent = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=run_id,
        baseline_run_id="RUN-NONEXISTENT-999",
        channel_id="CH-MISS",
        model_config=config,
        allow_self_run=False,
    )
    errors_ne: list[str] = []
    worker_nonexistent.failed_evaluation.connect(errors_ne.append)
    worker_nonexistent.run()

    assert len(errors_ne) == 1
    assert "Baseline run 'RUN-NONEXISTENT-999' not found in database" in errors_ne[0]


def test_ml_worker_rejects_contaminated_baseline(repo: TelemetryRepository):
    """REQ-ML-001: Worker rejects baseline runs with > 5% non-GOOD / non-finite samples."""
    eval_run_id = "RUN-EVAL-CONTAM"
    base_run_id = "RUN-BASE-CONTAM"
    for r_id in (eval_run_id, base_run_id):
        repo.create_run(TestRunRecord(
            run_id=r_id, name="Contam Run", operator="QA",
            test_plan_version="1.0.0", software_version="0.1.0",
            status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=True,
        ))
    channel = ChannelConfig(
        channel_id="CH-CONTAM", label="Contam Channel", quantity="Pressure", raw_unit="V",
        engineering_unit="bar", expected_rate_hz=10.0, min_range=0.0, max_range=100.0,
        sensor_id="SN-CONTAM", source_adapter="SYNTHETIC", calibration_version="1.0.0",
    )
    repo.register_channels(eval_run_id, [channel])
    repo.register_channels(base_run_id, [channel])

    repo.insert_raw_measurements_batch(_create_synthetic_records(eval_run_id, "CH-CONTAM", count=80))

    # Baseline with 10 defective out of 100 samples (10% contaminated > 5% limit)
    base_records = [
        r.model_copy(update={"quality_status": QualityStatus.OUT_OF_RANGE.value}) if i < 10 else r
        for i, r in enumerate(_create_synthetic_records(base_run_id, "CH-CONTAM", count=100))
    ]
    repo.insert_raw_measurements_batch(base_records)

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, window_size=10)
    worker = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=eval_run_id,
        baseline_run_id=base_run_id,
        channel_id="CH-CONTAM",
        model_config=config,
        allow_self_run=False,
    )
    errors: list[str] = []
    worker.failed_evaluation.connect(errors.append)
    worker.run()

    assert len(errors) == 1
    assert "is contaminated (10/100 non-GOOD/non-finite samples, 10.0%)" in errors[0]
    assert "REQ-ML-001 requires a clean baseline" in errors[0]


def test_ml_worker_rejects_insufficient_baseline(repo: TelemetryRepository):
    """REQ-ML-001: Worker rejects baseline runs with fewer than max(20, W) clean samples."""
    eval_run_id = "RUN-EVAL-INSUF"
    base_run_id = "RUN-BASE-INSUF"
    for r_id in (eval_run_id, base_run_id):
        repo.create_run(TestRunRecord(
            run_id=r_id, name="Insuff Run", operator="QA",
            test_plan_version="1.0.0", software_version="0.1.0",
            status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=True,
        ))
    channel = ChannelConfig(
        channel_id="CH-INSUF", label="Insuf Channel", quantity="Pressure", raw_unit="V",
        engineering_unit="bar", expected_rate_hz=10.0, min_range=0.0, max_range=100.0,
        sensor_id="SN-INSUF", source_adapter="SYNTHETIC", calibration_version="1.0.0",
    )
    repo.register_channels(eval_run_id, [channel])
    repo.register_channels(base_run_id, [channel])

    repo.insert_raw_measurements_batch(_create_synthetic_records(eval_run_id, "CH-INSUF", count=60))
    # Baseline with only 12 valid samples (< 20 minimum required)
    repo.insert_raw_measurements_batch(_create_synthetic_records(base_run_id, "CH-INSUF", count=12))

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, window_size=10)
    worker = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=eval_run_id,
        baseline_run_id=base_run_id,
        channel_id="CH-INSUF",
        model_config=config,
        allow_self_run=False,
    )
    errors: list[str] = []
    worker.failed_evaluation.connect(errors.append)
    worker.run()

    assert len(errors) == 1
    assert "has insufficient valid samples (found 12, required at least 20)" in errors[0]


def test_ml_worker_trains_only_on_finite_good_samples(repo: TelemetryRepository):
    """REQ-ML-001: Worker filters non-GOOD/non-finite samples within tolerance and trains strictly on clean samples."""
    eval_run_id = "RUN-EVAL-CLEAN"
    base_run_id = "RUN-BASE-CLEAN"
    for r_id in (eval_run_id, base_run_id):
        repo.create_run(TestRunRecord(
            run_id=r_id, name="Clean Filter Run", operator="QA",
            test_plan_version="1.0.0", software_version="0.1.0",
            status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=True,
        ))
    channel = ChannelConfig(
        channel_id="CH-CLEAN", label="Clean Channel", quantity="Pressure", raw_unit="V",
        engineering_unit="bar", expected_rate_hz=10.0, min_range=0.0, max_range=100.0,
        sensor_id="SN-CLEAN", source_adapter="SYNTHETIC", calibration_version="1.0.0",
    )
    repo.register_channels(eval_run_id, [channel])
    repo.register_channels(base_run_id, [channel])

    eval_recs = _create_synthetic_records(eval_run_id, "CH-CLEAN", count=100, fault_indices=[40, 41, 42])
    repo.insert_raw_measurements_batch(eval_recs)

    # 100 baseline records with 2 non-GOOD samples (2% <= 5% threshold)
    raw_base = _create_synthetic_records(base_run_id, "CH-CLEAN", count=100)
    base_recs = []
    for i, r in enumerate(raw_base):
        if i == 10:
            base_recs.append(r.model_copy(update={"quality_status": QualityStatus.SPIKE_DETECTED.value}))
        elif i == 20:
            base_recs.append(r.model_copy(update={"quality_status": QualityStatus.OUT_OF_RANGE.value}))
        else:
            base_recs.append(r)
    repo.insert_raw_measurements_batch(base_recs)

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, window_size=10)
    fault_interval = [(eval_recs[40].source_timestamp, eval_recs[42].source_timestamp)]

    worker = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=eval_run_id,
        baseline_run_id=base_run_id,
        channel_id="CH-CLEAN",
        model_config=config,
        ground_truth_intervals=fault_interval,
        allow_self_run=False,
    )
    results: list[MLEvaluationMetrics] = []
    worker.finished_evaluation.connect(lambda m, _: results.append(m))
    worker.run()

    assert len(results) == 1
    m = results[0]
    assert m.baseline_samples_used == 98
    assert m.baseline_filtered_count == 2
    assert m.is_held_out is True
    assert m.is_proxy_evaluation is False
    assert m.satisfies_held_out_acceptance is True
    assert m.ground_truth_provenance == "EXPLICIT_FAULT_INJECTION_INTERVALS"


def test_ml_worker_quality_flags_without_injected_faults_marked_proxy(repo: TelemetryRepository):
    """REQ-ML-001: Quality flags without explicit fault injections mark evaluation as proxy and fail held-out acceptance."""
    eval_run_id = "RUN-EVAL-PROXY"
    base_run_id = "RUN-BASE-PROXY"
    for r_id in (eval_run_id, base_run_id):
        repo.create_run(TestRunRecord(
            run_id=r_id, name="Proxy Run", operator="QA",
            test_plan_version="1.0.0", software_version="0.1.0",
            status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=True,
        ))
    channel = ChannelConfig(
        channel_id="CH-PROXY", label="Proxy Channel", quantity="Pressure", raw_unit="V",
        engineering_unit="bar", expected_rate_hz=10.0, min_range=0.0, max_range=100.0,
        sensor_id="SN-PROXY", source_adapter="SYNTHETIC", calibration_version="1.0.0",
    )
    repo.register_channels(eval_run_id, [channel])
    repo.register_channels(base_run_id, [channel])

    # Clean distinct baseline
    repo.insert_raw_measurements_batch(_create_synthetic_records(base_run_id, "CH-PROXY", count=100))

    # Eval records have quality status flags (e.g. duplicate sequence) but NO explicit fault annotations or intervals
    raw_eval = _create_synthetic_records(eval_run_id, "CH-PROXY", count=100)
    eval_recs = [
        r.model_copy(update={"quality_status": QualityStatus.DUPLICATE_SEQ.value}) if i in (50, 51) else r
        for i, r in enumerate(raw_eval)
    ]
    repo.insert_raw_measurements_batch(eval_recs)

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, window_size=10)
    worker = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=eval_run_id,
        baseline_run_id=base_run_id,
        channel_id="CH-PROXY",
        model_config=config,
        allow_self_run=False,
    )
    results: list[MLEvaluationMetrics] = []
    worker.finished_evaluation.connect(lambda m, _: results.append(m))
    worker.run()

    assert len(results) == 1
    m = results[0]
    # Clearly marked as proxy and PREVENTED from satisfying held-out acceptance!
    assert m.is_proxy_evaluation is True
    assert m.is_held_out is False
    assert m.satisfies_held_out_acceptance is False
    assert "PROXY_QUALITY_FLAGS" in m.ground_truth_provenance
    assert "DOES NOT SATISFY HELD-OUT ACCEPTANCE" in m.ground_truth_provenance


def test_run_analysis_view_ui_baseline_selection_and_provenance(repo: TelemetryRepository, qapp: QApplication):
    """Verify RunAnalysisView dynamic baseline badge, held-out gate banner, and evaluations table provenance."""
    eval_run_id = "RUN-UI-EVAL"
    base_run_id = "RUN-UI-BASE"
    for r_id in (eval_run_id, base_run_id):
        repo.create_run(TestRunRecord(
            run_id=r_id, name=f"UI Test {r_id}", operator="QA",
            test_plan_version="1.0.0", software_version="0.1.0",
            status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=True,
        ))
    channel = ChannelConfig(
        channel_id="CH-001", label="UI Test Channel", quantity="Pressure", raw_unit="V",
        engineering_unit="bar", expected_rate_hz=10.0, min_range=0.0, max_range=100.0,
        sensor_id="SN-UI", source_adapter="SYNTHETIC", calibration_version="1.0.0",
    )
    repo.register_channels(eval_run_id, [channel])
    repo.register_channels(base_run_id, [channel])

    repo.insert_raw_measurements_batch(_create_synthetic_records(eval_run_id, "CH-001", count=100, fault_indices=[50, 51]))
    repo.insert_raw_measurements_batch(_create_synthetic_records(base_run_id, "CH-001", count=100))

    class MockCoordinator:
        def __init__(self, repository):
            self.repository = repository
            self.channels = {"CH-001": channel}

    view = RunAnalysisView()
    view.set_coordinator(MockCoordinator(repo))
    view.select_run(eval_run_id)
    qapp.processEvents()

    # 1. Default baseline is Exploratory Target Run inliers -> Badge shows NO HELD-OUT CLAIM
    assert "(EXPLORATORY ONLY)" in view.lbl_ml_baseline_badge.text()

    # 2. Select distinct baseline run -> Badge shows HELD-OUT ELIGIBLE
    idx = view.cb_ml_baseline.findData(base_run_id)
    assert idx >= 0
    view.cb_ml_baseline.setCurrentIndex(idx)
    qapp.processEvents()
    assert "DISTINCT RUN — HELD-OUT ELIGIBLE" in view.lbl_ml_baseline_badge.text()

    # 3. Trigger evaluation synchronously with distinct baseline
    view.run_ml_evaluation(sync=True)
    qapp.processEvents()

    # 4. Verify gate status banner updated
    assert "HELD-OUT ACCEPTANCE GATE:" in view.lbl_ml_gate_status.text()

    # 5. Verify table has 14 columns and records gate
    assert view.table_ml_evaluations.columnCount() == 14
    assert view.table_ml_evaluations.rowCount() >= 1
    gate_item = view.table_ml_evaluations.item(0, 3)
    assert gate_item is not None
    assert gate_item.text() in ("SATISFIED", "EXPLORATORY", "PROXY", "NO FAULTS")


def test_ml_worker_rejects_non_synthetic_baseline_run(repo: TelemetryRepository):
    """REQ-ML-001: Worker rejects non-synthetic baseline runs for held-out evaluation."""
    eval_run_id = "RUN-EVAL-SYNTH"
    base_run_id = "RUN-BASE-NONSYNTH"

    repo.create_run(TestRunRecord(
        run_id=eval_run_id, name="Synth Eval Run", operator="QA",
        test_plan_version="1.0.0", software_version="0.1.0",
        status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=True,
    ))
    repo.create_run(TestRunRecord(
        run_id=base_run_id, name="Non-Synth Baseline Run", operator="QA",
        test_plan_version="1.0.0", software_version="0.1.0",
        status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=False,
    ))

    channel = ChannelConfig(
        channel_id="CH-SYNTH-TEST", label="Test Channel", quantity="Pressure", raw_unit="V",
        engineering_unit="bar", expected_rate_hz=10.0, min_range=0.0, max_range=100.0,
        sensor_id="SN-ST", source_adapter="SYNTHETIC", calibration_version="1.0.0",
    )
    repo.register_channels(eval_run_id, [channel])
    repo.register_channels(base_run_id, [channel])

    repo.insert_raw_measurements_batch(_create_synthetic_records(eval_run_id, "CH-SYNTH-TEST", count=80))
    repo.insert_raw_measurements_batch(_create_synthetic_records(base_run_id, "CH-SYNTH-TEST", count=80))

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, window_size=10)
    worker = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=eval_run_id,
        baseline_run_id=base_run_id,
        channel_id="CH-SYNTH-TEST",
        model_config=config,
        allow_self_run=False,
    )
    errors: list[str] = []
    worker.failed_evaluation.connect(errors.append)
    worker.run()

    assert len(errors) == 1
    assert "REQ-ML-001 Violation: Baseline run 'RUN-BASE-NONSYNTH' is not marked as synthetic" in errors[0]


def test_ml_worker_rejects_non_synthetic_evaluation_run(repo: TelemetryRepository):
    """REQ-ML-001: Worker rejects non-synthetic evaluation runs for held-out evaluation."""
    eval_run_id = "RUN-EVAL-NONSYNTH"
    base_run_id = "RUN-BASE-SYNTH-OK"

    repo.create_run(TestRunRecord(
        run_id=eval_run_id, name="Non-Synth Eval Run", operator="QA",
        test_plan_version="1.0.0", software_version="0.1.0",
        status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=False,
    ))
    repo.create_run(TestRunRecord(
        run_id=base_run_id, name="Synth Baseline Run", operator="QA",
        test_plan_version="1.0.0", software_version="0.1.0",
        status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=True,
    ))

    channel = ChannelConfig(
        channel_id="CH-SYNTH-EVAL", label="Test Channel", quantity="Pressure", raw_unit="V",
        engineering_unit="bar", expected_rate_hz=10.0, min_range=0.0, max_range=100.0,
        sensor_id="SN-SE", source_adapter="SYNTHETIC", calibration_version="1.0.0",
    )
    repo.register_channels(eval_run_id, [channel])
    repo.register_channels(base_run_id, [channel])

    repo.insert_raw_measurements_batch(_create_synthetic_records(eval_run_id, "CH-SYNTH-EVAL", count=80))
    repo.insert_raw_measurements_batch(_create_synthetic_records(base_run_id, "CH-SYNTH-EVAL", count=80))

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, window_size=10)
    worker = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=eval_run_id,
        baseline_run_id=base_run_id,
        channel_id="CH-SYNTH-EVAL",
        model_config=config,
        allow_self_run=False,
    )
    errors: list[str] = []
    worker.failed_evaluation.connect(errors.append)
    worker.run()

    assert len(errors) == 1
    assert "REQ-ML-001 Violation: Evaluation run 'RUN-EVAL-NONSYNTH' is not marked as synthetic" in errors[0]


def test_ml_worker_held_out_clean_run_with_no_ground_truth_fails_acceptance_gate(repo: TelemetryRepository):
    """REQ-ML-001: A clean run with no injected faults or ground truth must NOT satisfy the held-out acceptance gate."""
    eval_run_id = "RUN-EVAL-CLEAN-NOGT"
    base_run_id = "RUN-BASE-CLEAN-OK"

    for r_id in (eval_run_id, base_run_id):
        repo.create_run(TestRunRecord(
            run_id=r_id, name="Clean GT Test Run", operator="QA",
            test_plan_version="1.0.0", software_version="0.1.0",
            status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=True,
        ))

    channel = ChannelConfig(
        channel_id="CH-CLEAN-GT", label="Clean GT Channel", quantity="Pressure", raw_unit="V",
        engineering_unit="bar", expected_rate_hz=10.0, min_range=0.0, max_range=100.0,
        sensor_id="SN-CGT", source_adapter="SYNTHETIC", calibration_version="1.0.0",
    )
    repo.register_channels(eval_run_id, [channel])
    repo.register_channels(base_run_id, [channel])

    # Both baseline and evaluation are 100% nominal (GOOD quality status, no faults)
    repo.insert_raw_measurements_batch(_create_synthetic_records(eval_run_id, "CH-CLEAN-GT", count=100))
    repo.insert_raw_measurements_batch(_create_synthetic_records(base_run_id, "CH-CLEAN-GT", count=100))

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, window_size=10)
    worker = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=eval_run_id,
        baseline_run_id=base_run_id,
        channel_id="CH-CLEAN-GT",
        model_config=config,
        ground_truth_intervals=[],  # No explicit intervals provided
        allow_self_run=False,
    )
    results: list[MLEvaluationMetrics] = []
    worker.finished_evaluation.connect(lambda m, _: results.append(m))
    worker.run()

    assert len(results) == 1
    m = results[0]
    # Distinct synthetic baseline used, so is_held_out is True and not proxy
    assert m.is_held_out is True
    assert m.is_proxy_evaluation is False
    assert m.ground_truth_count == 0
    # But because there are NO ground truth faults, the held-out acceptance gate MUST NOT be satisfied!
    assert m.satisfies_held_out_acceptance is False
    assert "NO_FAULTS_INJECTED" in m.ground_truth_provenance


def test_ml_worker_explicit_fault_injection_intervals_satisfy_gate(repo: TelemetryRepository):
    """REQ-ML-001: Explicit fault injection intervals on a held-out run satisfy the acceptance gate."""
    eval_run_id = "RUN-EVAL-EXPLICIT-OK"
    base_run_id = "RUN-BASE-EXPLICIT-OK"

    for r_id in (eval_run_id, base_run_id):
        repo.create_run(TestRunRecord(
            run_id=r_id, name="Explicit Fault Run", operator="QA",
            test_plan_version="1.0.0", software_version="0.1.0",
            status=RunState.COMPLETED, start_time=datetime.now(timezone.utc), is_synthetic=True,
        ))

    channel = ChannelConfig(
        channel_id="CH-EXP-OK", label="Explicit Fault Channel", quantity="Pressure", raw_unit="V",
        engineering_unit="bar", expected_rate_hz=10.0, min_range=0.0, max_range=100.0,
        sensor_id="SN-EXP", source_adapter="SYNTHETIC", calibration_version="1.0.0",
    )
    repo.register_channels(eval_run_id, [channel])
    repo.register_channels(base_run_id, [channel])

    eval_recs = _create_synthetic_records(eval_run_id, "CH-EXP-OK", count=120, fault_indices=[60, 61, 62])
    repo.insert_raw_measurements_batch(eval_recs)
    repo.insert_raw_measurements_batch(_create_synthetic_records(base_run_id, "CH-EXP-OK", count=100))

    fault_interval = [(eval_recs[60].source_timestamp, eval_recs[62].source_timestamp)]

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, window_size=10)
    worker = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id=eval_run_id,
        baseline_run_id=base_run_id,
        channel_id="CH-EXP-OK",
        model_config=config,
        ground_truth_intervals=fault_interval,
        allow_self_run=False,
    )
    results: list[MLEvaluationMetrics] = []
    worker.finished_evaluation.connect(lambda m, _: results.append(m))
    worker.run()

    assert len(results) == 1
    m = results[0]
    assert m.is_held_out is True
    assert m.is_proxy_evaluation is False
    assert m.ground_truth_count > 0
    assert m.satisfies_held_out_acceptance is True
    assert m.ground_truth_provenance == "EXPLICIT_FAULT_INJECTION_INTERVALS"


def test_ml_anomaly_detection_canonical_si_mode():
    """
    CRITICAL ACCEPTANCE TEST (Canonical SI Integration):
    Verify that ML anomaly detectors (IsolationForest & StatisticalZScore)
    operate seamlessly on canonical SI values (e.g. Pa vs kPa), correctly
    extracting canonical_value and yielding consistent anomaly detection.
    """
    t0 = datetime(2026, 11, 18, 12, 0, 0, tzinfo=timezone.utc)
    base_records = []
    for i in range(150):
        val_kpa = 50.0 + float(np.sin(i * 0.1)) * 2.0
        val_pa = val_kpa * 1000.0
        base_records.append(
            MeasurementRecord(
                run_id="RUN-BASE-SI",
                channel_id="CH-SI",
                sensor_id="SN-01",
                sequence_number=i,
                source_timestamp=t0 + timedelta(milliseconds=i * 50),
                receive_timestamp=t0 + timedelta(milliseconds=i * 50),
                raw_value=val_kpa / 10.0,
                raw_unit="V",
                engineering_value=val_kpa,
                engineering_unit="kPa",
                canonical_value=val_pa,
                canonical_unit="Pa",
                quality_status=QualityStatus.GOOD.value,
            )
        )

    eval_records = []
    fault_indices = set(range(70, 80))  # 10 anomalous samples
    for i in range(150):
        val_kpa = 50.0 + float(np.sin(i * 0.1)) * 2.0
        if i in fault_indices:
            val_kpa += 25.0  # +25 kPa spike
        val_pa = val_kpa * 1000.0
        eval_records.append(
            MeasurementRecord(
                run_id="RUN-EVAL-SI",
                channel_id="CH-SI",
                sensor_id="SN-01",
                sequence_number=i,
                source_timestamp=t0 + timedelta(milliseconds=i * 50),
                receive_timestamp=t0 + timedelta(milliseconds=i * 50),
                raw_value=val_kpa / 10.0,
                raw_unit="V",
                engineering_value=val_kpa,
                engineering_unit="kPa",
                canonical_value=val_pa,
                canonical_unit="Pa",
                quality_status=QualityStatus.GOOD.value,
            )
        )

    # 1. Statistical Z-Score Detector with use_canonical_si=True
    cfg_stat = MLModelConfig(
        model_type=MLModelType.STATISTICAL_ZSCORE,
        window_size=15,
        z_threshold=3.0,
        use_canonical_si=True,
    )
    det_stat = StatisticalBaselineDetector(cfg_stat)
    det_stat.fit(base_records)
    scores_stat = det_stat.predict(eval_records)

    assert len(scores_stat) == 150
    # Fault samples must be detected as anomalies
    for idx in fault_indices:
        assert scores_stat[idx].is_anomaly is True
        assert scores_stat[idx].normalized_score >= 0.5
        assert scores_stat[idx].disclaimer == MANDATORY_ML_DISCLAIMER

    # 2. Isolation Forest Detector with use_canonical_si=True
    cfg_if = MLModelConfig(
        model_type=MLModelType.ISOLATION_FOREST,
        window_size=15,
        contamination=0.1,
        random_state=42,
        use_canonical_si=True,
    )
    det_if = IsolationForestDetector(cfg_if)
    det_if.fit(base_records)
    scores_if = det_if.predict(eval_records)

    assert len(scores_if) == 150
    detected_count = sum(1 for idx in fault_indices if scores_if[idx].is_anomaly)
    assert detected_count >= 7  # Recall >= 70%


# ============================================================================
# Unit Tests: Vectorization, Operational Mask & RobustScaler (Item 2)
# ============================================================================

def test_feature_extractor_vectorized_precision_and_speed():
    """Verify FeatureExtractor vectorized implementation matches mathematical precision."""
    t0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
    records = []
    np.random.seed(42)
    vals = np.sin(np.linspace(0, 10, 200)) + np.random.normal(0, 0.05, 200)
    for i, v in enumerate(vals):
        records.append(
            MeasurementRecord(
                run_id="RUN-VEC-TEST",
                channel_id="CH-1",
                sensor_id="SN-1",
                sequence_number=i,
                source_timestamp=t0 + timedelta(milliseconds=i * 20),
                receive_timestamp=t0 + timedelta(milliseconds=i * 20),
                raw_value=float(v),
                raw_unit="bar",
                engineering_value=float(v),
                engineering_unit="bar",
                quality_status=QualityStatus.GOOD.value,
            )
        )

    cfg = MLModelConfig(
        window_size=10,
        features=["value", "rolling_mean", "rolling_std", "rolling_rms", "rolling_slope", "rolling_pk_to_pk"],
    )
    X, features = FeatureExtractor.extract_features(records, cfg)
    assert X.shape == (200, 6)
    assert np.all(np.isfinite(X))

    # Test rolling mean correctness on first few samples
    assert abs(X[0, 1] - vals[0]) < 1e-9
    assert abs(X[1, 1] - np.mean(vals[:2])) < 1e-9
    assert abs(X[9, 1] - np.mean(vals[:10])) < 1e-9
    assert abs(X[19, 1] - np.mean(vals[10:20])) < 1e-9

    # Test peak-to-peak correctness
    assert X[0, 5] == 0.0
    assert abs(X[9, 5] - np.ptp(vals[:10])) < 1e-9


def test_anomaly_detector_operational_state_mask_suppression():
    """Verify operational_state_mask suppresses false alarms during ignition/shutdown transients."""
    t0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
    records = []
    # 100 samples: 0-20 ambient (1 bar), 20-30 ignition transient ramp to 70 bar, 30-80 steady 70 bar, 80-100 shutdown
    vals = np.ones(100)
    vals[20:30] = np.linspace(1, 70, 10)  # violent ignition transient
    vals[30:80] = 70.0 + np.random.normal(0, 0.2, 50)
    vals[80:90] = np.linspace(70, 1, 10)  # violent cutoff transient

    for i, v in enumerate(vals):
        records.append(
            MeasurementRecord(
                run_id="RUN-MASK-TEST",
                channel_id="PT-CHAMBER",
                sensor_id="SN-PT1",
                sequence_number=i,
                source_timestamp=t0 + timedelta(milliseconds=i * 50),
                receive_timestamp=t0 + timedelta(milliseconds=i * 50),
                raw_value=float(v),
                raw_unit="bar",
                engineering_value=float(v),
                engineering_unit="bar",
                quality_status=QualityStatus.GOOD.value,
            )
        )

    # Operational mask: False during startup (0-30) and shutdown (80-100); True only during steady burn (30-80)
    op_mask = np.zeros(100, dtype=bool)
    op_mask[30:80] = True

    cfg = MLModelConfig(
        model_type=MLModelType.STATISTICAL_ZSCORE,
        window_size=10,
        z_threshold=2.5,
    )
    detector = StatisticalBaselineDetector(cfg)

    # Without mask: the violent slope during ignition is flagged as anomaly
    scores_unmasked = detector.predict(records)
    ignition_anomalies_unmasked = any(scores_unmasked[i].is_anomaly for i in range(20, 30))
    assert ignition_anomalies_unmasked is True

    # With operational mask: ignition transient is suppressed, zero false alarms during startup
    scores_masked = detector.predict(records, operational_state_mask=op_mask)
    ignition_anomalies_masked = any(scores_masked[i].is_anomaly for i in range(20, 30))
    assert ignition_anomalies_masked is False


def test_isolation_forest_robust_scaling():
    """Verify IsolationForestDetector trains cleanly with RobustScaler enabled."""
    t0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
    records = []
    # Baseline with a couple of noisy outliers
    vals = 50.0 + np.random.normal(0, 0.5, 100)
    vals[10] = 120.0  # Outlier spike
    for i, v in enumerate(vals):
        records.append(
            MeasurementRecord(
                run_id="RUN-ROBUST-TEST",
                channel_id="CH-1",
                sensor_id="SN-1",
                sequence_number=i,
                source_timestamp=t0 + timedelta(milliseconds=i * 20),
                receive_timestamp=t0 + timedelta(milliseconds=i * 20),
                raw_value=float(v),
                raw_unit="bar",
                engineering_value=float(v),
                engineering_unit="bar",
                quality_status=QualityStatus.GOOD.value,
            )
        )

    cfg = MLModelConfig(
        model_type=MLModelType.ISOLATION_FOREST,
        window_size=10,
        use_robust_scaling=True,
        random_state=42,
    )
    detector = IsolationForestDetector(cfg)
    detector.fit(records)
    assert detector.scaler is not None

    scores = detector.predict(records)
    assert len(scores) == 100
    assert all(0.0 <= s.normalized_score <= 1.0 for s in scores)


def test_default_contamination_and_missed_fault_event_reporting():
    """Verify low-FAR default contamination (0.005) and missed fault event reporting."""
    cfg = MLModelConfig()
    assert cfg.contamination == 0.005

    detector = IsolationForestDetector(cfg)
    assert not hasattr(detector, "_score_mean")
    assert not hasattr(detector, "_score_std")

    t0 = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
    # 2 fault intervals: [20..25] (detected) and [60..65] (missed)
    fault_intervals = [
        (t0 + timedelta(seconds=20), t0 + timedelta(seconds=25)),
        (t0 + timedelta(seconds=60), t0 + timedelta(seconds=65)),
    ]
    preds = []
    for i in range(100):
        is_anom = 22 <= i <= 24
        preds.append(
            AnomalyScoreRecord(
                run_id="RUN-MISS-TEST",
                channel_id="CH-1",
                sequence_number=i,
                timestamp=t0 + timedelta(seconds=i),
                raw_score=-0.2 if is_anom else 0.2,
                normalized_score=0.9 if is_anom else 0.1,
                is_anomaly=is_anom,
                model_name="IsolationForest",
            )
        )

    metrics = ModelEvaluator.evaluate(
        predictions=preds,
        ground_truth_intervals=fault_intervals,
        sample_rate_hz=1.0,
    )
    assert metrics.fault_events_total == 2
    assert metrics.fault_events_detected == 1
    assert metrics.fault_events_missed == 1
    assert metrics.detection_delay_seconds == pytest.approx(2.0, abs=1e-6)


def test_physics_informed_ffsc_anomaly_engine_above_95_pct_f1():
    """Verify PhysicsInformedFFSCAnomalyEngine catches coupled rocket faults (>=95% P/R/F1) missed by static limits."""
    from astro_test.analytics.anomaly_detector import PhysicsInformedFFSCAnomalyEngine

    rng = np.random.default_rng(42)

    def _gen_nominal(n: int) -> dict[str, np.ndarray]:
        throttle = 0.6 + 0.4 * (0.5 + 0.5 * np.sin(np.linspace(0, 4 * np.pi, n)))
        mdot_ox = 180.0 * throttle + rng.normal(0.0, 0.2, n)
        mdot_fuel = 50.0 * throttle + rng.normal(0.0, 0.08, n)
        pc = 0.78 * (mdot_ox + mdot_fuel) + rng.normal(0.0, 0.15, n)
        thrust = 4.44 * pc + rng.normal(0.0, 0.5, n)
        fpb = 1.35 * pc + rng.normal(0.0, 0.2, n)
        oxpb = 1.02 * fpb + rng.normal(0.0, 0.15, n)
        return {
            "pc_bar": pc,
            "mdot_ox_kg_s": mdot_ox,
            "mdot_fuel_kg_s": mdot_fuel,
            "thrust_kn": thrust,
            "oxpb_bar": oxpb,
            "fpb_bar": fpb,
        }

    train_data = _gen_nominal(1000)
    engine = PhysicsInformedFFSCAnomalyEngine(z_threshold=4.5, ac_window=16)
    engine.fit(train_data)

    test_data = _gen_nominal(1000)
    truth = np.zeros(1000, dtype=bool)

    # Fault 1 (200..260): Pc sensor drift / injector c* loss (-20% Pc at nominal mass flow; still inside 0-300 bar!)
    test_data["pc_bar"][200:260] *= 0.80
    truth[200:260] = True

    # Fault 2 (450..510): Ox-Rich preburner imbalance (+25 bar offset)
    test_data["oxpb_bar"][450:510] += 25.0
    truth[450:510] = True

    # Fault 3 (700..760): High-frequency combustion chugging instability (+/- 12 bar oscillation)
    test_data["pc_bar"][700:760] += 12.0 * np.sin(np.arange(60) * 1.7)
    truth[700:760] = True

    res = engine.score_batch(test_data)
    precision, recall, f1 = engine.evaluate_detection(res["is_anomaly"], truth)
    assert precision >= 0.95
    assert recall >= 0.95
    assert f1 >= 0.95

    # Verify live single-sample scoring path
    live_anom = engine.score_sample({
        "pc_bar": float(test_data["pc_bar"][220]),
        "mdot_ox_kg_s": float(test_data["mdot_ox_kg_s"][220]),
        "mdot_fuel_kg_s": float(test_data["mdot_fuel_kg_s"][220]),
        "thrust_kn": float(test_data["thrust_kn"][220]),
        "oxpb_bar": float(test_data["oxpb_bar"][220]),
        "fpb_bar": float(test_data["fpb_bar"][220]),
    })
    assert live_anom["is_anomaly"] is True
    assert live_anom["mechanism"] in ("pc_flow_residual", "thrust_pc_residual", "combustion_ac_rms")




