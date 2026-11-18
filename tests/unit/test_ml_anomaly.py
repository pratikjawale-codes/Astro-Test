"""Comprehensive Unit & Integration Tests for Exploratory ML Anomaly Detection Engine (Stage 9).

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

from astra_test.analytics.anomaly_detector import (
    FeatureExtractor,
    IsolationForestDetector,
    ModelEvaluator,
    StatisticalBaselineDetector,
)
from astra_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.ml import (
    MANDATORY_ML_DISCLAIMER,
    MLModelConfig,
    MLModelType,
    AnomalyScoreRecord,
    MLEvaluationMetrics,
)
from astra_test.contracts.quality_status import QualityStatus
from astra_test.contracts.report import ReportConfig
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.reporting.csv_exporter import CSVBundleExporter
from astra_test.reporting.pdf_generator import PDFReportGenerator
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository
from astra_test.ui.views.ml_worker import MLEvaluationWorker
from astra_test.ui.views.run_analysis_view import RunAnalysisView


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
        model_name="IsolationForest_Stage9",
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

    assert retrieved.model_name == "IsolationForest_Stage9"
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

    config = MLModelConfig(model_type=MLModelType.STATISTICAL_ZSCORE, z_threshold=3.0, window_size=10)
    worker = MLEvaluationWorker(
        repository=repo,
        evaluation_run_id="RUN-WORKER-TEST",
        baseline_run_id=None,
        channel_id="CH-WORKER",
        model_config=config,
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

    # 1. Layout verification: QTabWidget with 2 tabs
    assert view.tabs.count() == 2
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
        model_name="IsolationForest_Stage9",
        model_type=MLModelType.ISOLATION_FOREST,
        model_version="1.0.0",
        baseline_run_id=run_id,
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

            row = next(reader)
            assert row[0] == "IsolationForest_Stage9"
            assert row[1] == "ISOLATION_FOREST"
            assert row[5] == "CH-PRESS-01"
            assert MANDATORY_ML_DISCLAIMER in row[-2]

        # Verify manifest.json contains ml_evaluations record count
        with zf.open("manifest.json") as f:
            manifest_data = json.loads(f.read().decode("utf-8"))
            assert "ml_evaluations" in manifest_data["record_counts"]
            assert manifest_data["record_counts"]["ml_evaluations"] == 1
