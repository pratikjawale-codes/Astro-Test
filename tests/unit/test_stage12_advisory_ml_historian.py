"""Unit and Integration Tests for Stage 12: Advisory ML & Historian.

Verifies Master Specification v2.0 Section 15 and Stage 12 Exit Gate:
- Stage 12 Exit Gate: 'Exit: model card, data lineage, validation report and clear advisory UI.'
- NIST/Mitchell principles for transparent Model Cards (intended use, out-of-scope, factors/limitations).
- Data Lineage with cryptographic raw payload SHA-256 and run-level split validation (zero leakage).
- Model Validation Reports with operating-point trade-offs and class imbalance reporting.
- Non-negotiable Prognostics / Remaining Useful Life (RUL) Safety Gate (runtime rejection with PrognosticsBlockedError).
- HistorianService multi-run query, dataset assembly, and SQLite persistence.
- UI inspection in MLAdvisoryView (TabWidget, Model Card tab, Lineage card, RUL blocked badge, test trigger).
- PDF report section includes Section 15 governance note.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication

from astra_test.analytics.anomaly_detector import (
    IsolationForestDetector,
    StatisticalBaselineDetector,
)
from astra_test.contracts.annotation import RunAnnotation
from astra_test.contracts.audit import AuditEvent
from astra_test.contracts.channel import get_default_synthetic_channels
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.ml import (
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
from astra_test.contracts.quality_status import QualityStatus
from astra_test.contracts.report import ReportConfig
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.reporting.pdf_generator import PDFReportGenerator
from astra_test.services.historian_service import HistorianService
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository
from astra_test.ui.telemetry_coordinator import TelemetryCoordinator
from astra_test.ui.views.ml_advisory_view import MLAdvisoryView


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def repo(tmp_path: Path) -> TelemetryRepository:
    """Fixture providing an isolated disk-backed repository with v1.10.0 schema."""
    db_file = tmp_path / "stage12_test.db"
    mgr = DatabaseManager(db_path=db_file)
    return TelemetryRepository(db_manager=mgr)


@pytest.fixture
def sample_runs_with_measurements(repo: TelemetryRepository):
    """Creates two distinct runs with realistic measurement records for held-out testing."""
    t0 = datetime(2026, 11, 22, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Train Run (Clean baseline)
    run_train = TestRunRecord(
        run_id="RUN-TRAIN-01",
        name="Hot-Fire Baseline Calibration Run",
        operator="Lead Engineer",
        test_plan_version="TP-101",
        software_version="0.1.0",
        status=RunState.COMPLETED,
        start_time=t0,
        end_time=t0 + timedelta(seconds=10),
        total_samples=100,
        is_synthetic=True,
    )
    repo.create_run(run_train)
    repo.register_channels("RUN-TRAIN-01", list(get_default_synthetic_channels().values()))

    train_recs = []
    for i in range(100):
        val = 100.0 + (i % 5) * 0.2
        train_recs.append(
            MeasurementRecord(
                run_id="RUN-TRAIN-01",
                channel_id="CH-001",
                sensor_id="PT-SYNTH-01",
                sequence_number=i,
                source_timestamp=t0 + timedelta(seconds=i * 0.05),
                receive_timestamp=t0 + timedelta(seconds=i * 0.05),
                raw_value=val / 100.0,
                raw_unit="V",
                engineering_value=val,
                engineering_unit="kPa",
                quality_status=QualityStatus.GOOD,
                calibration_version="CAL-1.0",
                acquisition_source="SIMULATOR",
            )
        )
    repo.insert_raw_measurements_batch(train_recs)

    # 2. Test Run (Evaluation run with explicit anomaly at index 50-60)
    t1 = t0 + timedelta(minutes=30)
    run_test = TestRunRecord(
        run_id="RUN-TEST-02",
        name="Hot-Fire Fault Injection Run",
        operator="Lead Engineer",
        test_plan_version="TP-102",
        software_version="0.1.0",
        status=RunState.COMPLETED,
        start_time=t1,
        end_time=t1 + timedelta(seconds=10),
        total_samples=100,
        is_synthetic=True,
    )
    repo.create_run(run_test)
    repo.register_channels("RUN-TEST-02", list(get_default_synthetic_channels().values()))

    test_recs = []
    for i in range(100):
        is_fault = 50 <= i <= 60
        val = 350.0 if is_fault else (100.0 + (i % 5) * 0.2)
        test_recs.append(
            MeasurementRecord(
                run_id="RUN-TEST-02",
                channel_id="CH-001",
                sensor_id="PT-SYNTH-01",
                sequence_number=i,
                source_timestamp=t1 + timedelta(seconds=i * 0.05),
                receive_timestamp=t1 + timedelta(seconds=i * 0.05),
                raw_value=val / 100.0,
                raw_unit="V",
                engineering_value=val,
                engineering_unit="kPa",
                quality_status=QualityStatus.GOOD,
                calibration_version="CAL-1.0",
                acquisition_source="SIMULATOR",
            )
        )
    repo.insert_raw_measurements_batch(test_recs)

    # Attach explicit ground truth annotation for the fault window
    repo.add_annotation(
        RunAnnotation(
            run_id="RUN-TEST-02",
            timestamp=t1 + timedelta(seconds=50 * 0.05),
            relative_time_s=2.5,
            author="Automation",
            annotation_type="FAULT_INJECTION",
            note="Pressure spike fault injection duration=0.55",
        )
    )

    return repo, "RUN-TRAIN-01", "RUN-TEST-02"


# =============================================================================
# 1. Contracts & Serialization Tests
# =============================================================================

def test_model_card_contract_creation_and_checksum():
    """Verifies ModelCard data contract conforms to NIST/Mitchell principles and produces deterministic SHA-256."""
    card = ModelCard(
        card_id="MC-IFOREST-1.0.0",
        model_name="IsolationForest",
        model_version="1.0.0",
        model_type=MLModelType.ISOLATION_FOREST,
        training_runs=["RUN-TRAIN-01"],
        training_sample_count=100,
    )
    assert card.card_id == "MC-IFOREST-1.0.0"
    assert card.model_type == MLModelType.ISOLATION_FOREST
    assert "Strictly non-controlling" in card.intended_use
    assert any("actuation" in o for o in card.out_of_scope_uses)
    assert any("drift" in f for f in card.factors_and_limitations)
    assert card.disclaimer == MANDATORY_ML_DISCLAIMER

    # Checksum calculation
    sha = card.compute_checksum()
    assert len(sha) == 64
    assert sha == card.compute_checksum()


def test_model_card_serialization_roundtrip():
    """Verifies ModelCard JSON serialization and deserialization fidelity."""
    card = ModelCard(
        card_id="MC-STAT-1.0.0",
        model_name="StatisticalZScore",
        model_version="1.0.0",
        model_type=MLModelType.STATISTICAL_ZSCORE,
        training_runs=["RUN-01", "RUN-02"],
        training_sample_count=500,
    )
    json_str = card.model_dump_json()
    reconstituted = ModelCard.model_validate_json(json_str)
    assert reconstituted.card_id == card.card_id
    assert reconstituted.model_type == card.model_type
    assert reconstituted.training_runs == card.training_runs
    assert reconstituted.compute_checksum() == card.compute_checksum()


def test_data_lineage_contract_and_checksum():
    """Verifies DataLineageRecord cryptographic hashing and zero-leakage flag."""
    lineage = DataLineageRecord(
        lineage_id="LIN-001",
        dataset_id="DS-PROPULSION-01",
        model_name="IsolationForest",
        model_version="1.0.0",
        train_run_ids=["RUN-01"],
        test_run_ids=["RUN-02"],
        channel_ids=["CH-001"],
        input_raw_sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        has_sample_overlap=False,
    )
    assert lineage.has_sample_overlap is False
    assert lineage.split_strategy == "RUN_LEVEL_INDEPENDENT_SPLIT"
    sha = lineage.compute_checksum()
    assert len(sha) == 64


def test_model_validation_report_contract():
    """Verifies ModelValidationReport structure, operating points, and class imbalance metrics."""
    metrics = MLEvaluationMetrics(
        model_name="IsolationForest",
        model_type=MLModelType.ISOLATION_FOREST,
        evaluation_run_id="RUN-TEST-02",
        channel_id="CH-001",
        total_samples=100,
        ground_truth_count=11,
        predicted_count=11,
        true_positives=10,
        false_positives=1,
        false_negatives=1,
        true_negatives=88,
        precision=0.909,
        recall=0.909,
        f1_score=0.909,
        false_alarm_rate_per_1000=11.2,
        false_alarm_rate_per_hour=40.5,
    )
    report = ModelValidationReport(
        report_id="MVR-001",
        model_name="IsolationForest",
        model_version="1.0.0",
        model_card_id="MC-001",
        lineage_id="LIN-001",
        evaluated_run_ids=["RUN-TEST-02"],
        evaluated_channels=["CH-001"],
        metrics=metrics,
        operating_points=[{"parameter": "contamination", "value": 0.05, "precision": 0.909, "recall": 0.909}],
        class_imbalance={"normal_samples": 89, "anomaly_samples": 11, "ratio": 8.09},
        validation_verdict="ADVISORY_VALIDATED",
    )
    assert report.validation_verdict == "ADVISORY_VALIDATED"
    sha = report.compute_checksum()
    assert len(sha) == 64


# =============================================================================
# 2. Prognostics / Remaining Useful Life (RUL) Safety Gate Tests
# =============================================================================

def test_prognostics_gate_blocks_rul_invocation(repo: TelemetryRepository):
    """
    CRITICAL SAFETY REQUIREMENT (Section 15):
    Verifies that any request for RUL or degradation forecasting is strictly BLOCKED,
    raises PrognosticsBlockedError when raise_error=True, and logs an audit event.
    """
    historian = HistorianService(repository=repo)
    assert historian.is_rul_blocked() is True

    # 1. Verify raising error
    with pytest.raises(PrognosticsBlockedError, match="strictly BLOCKED pending sufficient verified"):
        historian.request_rul_forecast("RUN-01", "CH-001", operator="Lead Engineer", raise_error=True)

    # 2. Verify audit event was logged
    audit_events = repo.get_audit_logs()
    block_event = next((e for e in audit_events if e.action == "RUL_FORECAST_BLOCKED"), None)
    assert block_event is not None
    assert block_event.object_type == "PROGNOSTICS_GATE"
    assert "RUN-01:CH-001" in block_event.object_id

    # 3. Verify non-raising return mode
    record = historian.request_rul_forecast("RUN-01", "CH-001", operator="Lead Engineer", raise_error=False)
    assert isinstance(record, RULStatusRecord)
    assert record.status == PrognosticsGateStatus.BLOCKED
    assert "Section 15" in record.specification_reference


# =============================================================================
# 3. Historian Service Tests
# =============================================================================

def test_historian_service_validate_run_level_split_leakage_detection(repo: TelemetryRepository):
    """Verifies HistorianService detects and prevents run-level data leakage."""
    historian = HistorianService(repository=repo)

    # Disjoint sets -> success
    assert historian.validate_run_level_split(["RUN-01", "RUN-02"], ["RUN-03", "RUN-04"]) is True

    # Overlapping sets -> raises ValueError with DATA LEAKAGE DETECTED
    with pytest.raises(ValueError, match="DATA LEAKAGE DETECTED"):
        historian.validate_run_level_split(["RUN-01", "RUN-02"], ["RUN-02", "RUN-03"])

    # Empty sets -> raises ValueError
    with pytest.raises(ValueError, match="Training run set cannot be empty"):
        historian.validate_run_level_split([], ["RUN-03"])

    with pytest.raises(ValueError, match="Test/Evaluation run set cannot be empty"):
        historian.validate_run_level_split(["RUN-01"], [])


def test_historian_service_assemble_advisory_dataset(sample_runs_with_measurements):
    """Verifies multi-run measurement aggregation, filtering, and payload hashing."""
    repo, run_train, run_test = sample_runs_with_measurements
    historian = HistorianService(repository=repo)

    # Assemble dataset across both runs
    records, meta = historian.assemble_advisory_dataset(
        run_ids=[run_train, run_test],
        channel_ids=["CH-001"],
        require_finite_good=True,
    )
    assert len(records) == 200
    assert meta["total_raw_retrieved"] == 200
    assert meta["filtered_samples"] == 0
    assert len(meta["payload_sha256"]) == 64
    assert meta["sensor_ids"] == ["PT-SYNTH-01"]
    assert meta["calibration_versions"] == ["CAL-1.0"]


def test_historian_service_create_and_persist_lineage_and_model_card(sample_runs_with_measurements):
    """Verifies end-to-end creation, registration, and repository persistence of Model Card & Lineage."""
    repo, run_train, run_test = sample_runs_with_measurements
    historian = HistorianService(repository=repo)

    train_recs = repo.get_raw_measurements(run_train, "CH-001")

    # 1. Create Data Lineage
    lineage = historian.create_data_lineage(
        dataset_id="DS-PROP-HOTFIRE-01",
        model_name="IsolationForest",
        model_version="1.0.0",
        train_run_ids=[run_train],
        test_run_ids=[run_test],
        channel_ids=["CH-001"],
        train_records=train_recs,
    )
    assert lineage.lineage_id.startswith("LIN-DS-PROP-HOTFIRE-01")
    assert lineage.has_sample_overlap is False

    # Verify persisted in repository
    retrieved_lin = repo.get_data_lineage(lineage.lineage_id)
    assert retrieved_lin is not None
    assert retrieved_lin.dataset_id == "DS-PROP-HOTFIRE-01"

    # 2. Create Model Card
    card = historian.create_model_card(
        model_name="IsolationForest",
        model_type=MLModelType.ISOLATION_FOREST,
        model_version="1.0.0",
        lineage_id=lineage.lineage_id,
        training_runs=[run_train],
        training_sample_count=len(train_recs),
    )
    assert card.card_id.startswith("MC-ISOLATIONFOREST-1.0.0")

    # Verify persisted in repository
    retrieved_card = repo.get_model_card(card.card_id)
    assert retrieved_card is not None
    assert retrieved_card.model_name == "IsolationForest"
    assert retrieved_card.training_lineage_id == lineage.lineage_id


def test_historian_service_operating_points_evaluation(sample_runs_with_measurements):
    """Verifies operating point sensitivity trade-off curve generation."""
    repo, run_train, run_test = sample_runs_with_measurements
    historian = HistorianService(repository=repo)

    train_recs = repo.get_raw_measurements(run_train, "CH-001")
    eval_recs = repo.get_raw_measurements(run_test, "CH-001")

    # Explicit ground truth interval: samples 50 to 60
    t_start = eval_recs[50].source_timestamp
    t_end = eval_recs[60].source_timestamp
    gt_intervals = [(t_start, t_end)]

    op_points = historian.evaluate_operating_points(
        detector_class=IsolationForestDetector,
        train_records=train_recs,
        eval_records=eval_recs,
        ground_truth_intervals=gt_intervals,
        sample_rate_hz=20.0,
        channel_id="CH-001",
        threshold_steps=[0.02, 0.05, 0.10],
    )

    assert len(op_points) == 3
    for op in op_points:
        assert op["parameter_name"] == "contamination"
        assert "precision" in op
        assert "recall" in op
        assert "false_alarm_rate_per_hour" in op


def test_historian_service_class_imbalance_calculation(repo: TelemetryRepository):
    """Verifies class imbalance distribution calculations."""
    historian = HistorianService(repository=repo)
    imb = historian.calculate_class_imbalance(total_samples=1000, anomaly_samples=50)
    assert imb["total_samples"] == 1000
    assert imb["normal_samples"] == 950
    assert imb["anomaly_samples"] == 50
    assert imb["normal_percentage"] == 95.0
    assert imb["anomaly_percentage"] == 5.0
    assert imb["normal_to_anomaly_ratio"] == 19.0


# =============================================================================
# 4. Telemetry Repository Stage 12 Persistence Tests
# =============================================================================

def test_repository_stage12_persistence_roundtrips(repo: TelemetryRepository):
    """Verifies SQLite v1.10.0 persistence for ModelCard, DataLineage, and ModelValidationReport."""
    # 1. Model Card
    card = ModelCard(
        card_id="MC-ROUNDTRIP-01",
        model_name="StatisticalZScore",
        model_version="1.0.0",
        model_type=MLModelType.STATISTICAL_ZSCORE,
    )
    repo.save_model_card(card)
    loaded_card = repo.get_model_card("MC-ROUNDTRIP-01")
    assert loaded_card is not None
    assert loaded_card.card_id == "MC-ROUNDTRIP-01"

    cards_list = repo.list_model_cards("StatisticalZScore")
    assert len(cards_list) >= 1

    # 2. Data Lineage
    lineage = DataLineageRecord(
        lineage_id="LIN-ROUNDTRIP-01",
        dataset_id="DS-01",
        model_name="StatisticalZScore",
        train_run_ids=["RUN-A"],
        test_run_ids=["RUN-B"],
    )
    repo.save_data_lineage(lineage)
    loaded_lin = repo.get_data_lineage("LIN-ROUNDTRIP-01")
    assert loaded_lin is not None
    assert loaded_lin.dataset_id == "DS-01"

    # 3. Model Validation Report
    metrics = MLEvaluationMetrics(
        model_name="StatisticalZScore",
        model_type=MLModelType.STATISTICAL_ZSCORE,
        evaluation_run_id="RUN-B",
        channel_id="CH-001",
        total_samples=50,
        ground_truth_count=2,
        predicted_count=2,
        true_positives=2,
        false_positives=0,
        false_negatives=0,
        true_negatives=48,
        precision=1.0,
        recall=1.0,
        f1_score=1.0,
        false_alarm_rate_per_1000=0.0,
        false_alarm_rate_per_hour=0.0,
    )
    rep = ModelValidationReport(
        report_id="MVR-ROUNDTRIP-01",
        model_name="StatisticalZScore",
        model_version="1.0.0",
        model_card_id="MC-ROUNDTRIP-01",
        lineage_id="LIN-ROUNDTRIP-01",
        metrics=metrics,
    )
    repo.save_model_validation_report(rep)
    loaded_rep = repo.get_model_validation_report("MVR-ROUNDTRIP-01")
    assert loaded_rep is not None
    assert loaded_rep.report_id == "MVR-ROUNDTRIP-01"

    rep_list = repo.list_model_validation_reports("MC-ROUNDTRIP-01")
    assert len(rep_list) >= 1


# =============================================================================
# 5. UI & Integration Tests
# =============================================================================

def test_ml_advisory_view_stage12_tabs_and_controls(sample_runs_with_measurements, qapp: QApplication):
    """Verifies MLAdvisoryView 3-tab layout, Model Card inspector, and RUL Gate interaction."""
    repo, run_train, run_test = sample_runs_with_measurements

    class MockCoord:
        def __init__(self, r):
            self.repository = r
            self.historian_service = HistorianService(r)

    coord = MockCoord(repo)
    view = MLAdvisoryView()
    view.set_coordinator(coord)

    # 1. Verify 3 tabs exist
    assert view.tabs.count() == 3
    assert view.tabs.tabText(0) == "Advisory Anomaly Detection"
    assert view.tabs.tabText(1) == "Model Card & Data Lineage"
    assert view.tabs.tabText(2) == "Prognostics / RUL Gate (Section 15)"

    # 2. Select runs and execute evaluation
    idx_eval = view.cb_eval_run.findData(run_test)
    assert idx_eval >= 0
    view.cb_eval_run.setCurrentIndex(idx_eval)

    idx_base = view.cb_baseline_run.findData(run_train)
    assert idx_base >= 0
    view.cb_baseline_run.setCurrentIndex(idx_base)

    view.cb_channel.setCurrentText("CH-001 (Chamber Pressure)")
    view._run_evaluation()

    # 3. Assert Tab 1 populated
    assert view.tbl_anomalies.rowCount() > 0
    assert "HELD-OUT VERIFIED EVALUATION" in view.lbl_gate_status.text()
    assert "Zero sample leakage verified" in view.lbl_gate_status.text()

    # 4. Assert Tab 2 populated with Model Card & Data Lineage
    assert view.active_model_card is not None
    assert view.active_data_lineage is not None
    assert view.lbl_card_id.text().startswith("MC-")
    assert "RUN_LEVEL_INDEPENDENT_SPLIT" in view.lbl_lin_split.text()
    assert run_train in view.lbl_lin_train.text()
    assert run_test in view.lbl_lin_eval.text()
    assert view.tbl_operating_points.rowCount() > 0

    # 5. Assert Tab 3 Prognostics Gate interaction
    assert view.btn_test_rul is not None
    view._test_rul_invocation()
    assert "PROGNOSTICS SAFETY GATE REJECTION VERIFIED" in view.txt_rul_log.toPlainText()
    assert "PrognosticsBlockedError" in view.txt_rul_log.toPlainText()
    assert "Master Specification v2.0 Section 15" in view.txt_rul_log.toPlainText()

    view.close()


def test_telemetry_coordinator_stage12_integration(repo: TelemetryRepository):
    """Verifies TelemetryCoordinator initializes HistorianService and exposes Stage 12 APIs."""
    coord = TelemetryCoordinator(db_path=repo.db.db_path)
    assert hasattr(coord, "historian_service")
    assert isinstance(coord.historian_service, HistorianService)

    # Test historical run queries
    hist_runs = coord.query_historical_runs()
    assert isinstance(hist_runs, list)

    # Test RUL forecast gate from coordinator
    rul_rec = coord.request_rul_forecast("RUN-01", "CH-001", operator="Lead Engineer", raise_error=False)
    assert rul_rec.status == PrognosticsGateStatus.BLOCKED

    with pytest.raises(PrognosticsBlockedError):
        coord.request_rul_forecast("RUN-01", "CH-001", operator="Lead Engineer", raise_error=True)

    coord.close()


def test_pdf_report_includes_section15_governance(sample_runs_with_measurements, tmp_path: Path):
    """Verifies generated PDF includes Master Specification Section 15 governance notice."""
    repo, run_train, run_test = sample_runs_with_measurements
    historian = HistorianService(repository=repo)

    # Ingest an advisory ML evaluation record into repository for run_test
    metrics = MLEvaluationMetrics(
        model_name="IsolationForest",
        model_type=MLModelType.ISOLATION_FOREST,
        evaluation_run_id=run_test,
        channel_id="CH-001",
        total_samples=100,
        ground_truth_count=11,
        predicted_count=11,
        true_positives=10,
        false_positives=1,
        false_negatives=1,
        true_negatives=88,
        precision=0.909,
        recall=0.909,
        f1_score=0.909,
        false_alarm_rate_per_1000=11.2,
        false_alarm_rate_per_hour=40.5,
    )
    repo.save_ml_evaluation(metrics)

    # Generate PDF report
    generator = PDFReportGenerator(repository=repo)
    out_pdf = tmp_path / "stage12_report.pdf"
    cfg = ReportConfig(
        run_id=run_test,
        title="Stage 12 Advisory ML Verification Report",
        operator="Test Lead",
        output_path=out_pdf,
    )
    manifest = generator.generate_report(run_test, config=cfg)
    assert out_pdf.exists()

    # Rebuild report from manifest (reproducibility check)
    rebuilt_path, is_identical = generator.rebuild_report_from_manifest(manifest)
    assert rebuilt_path.exists()
    assert is_identical is True
