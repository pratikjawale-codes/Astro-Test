"""Foundation tests for ASTRA-TEST shell and 11-screen navigation."""

import logging
from pathlib import Path
from PySide6.QtWidgets import QApplication, QWidget

import astra_test
from astra_test.config.logging_config import setup_logging
from astra_test.ui.main_window import MainWindow
from astra_test.ui.views.base_placeholder import BasePlaceholderView
from astra_test.ui.views.alarm_centre_view import AlarmCentreView
from astra_test.ui.views.home_dashboard_view import HomeDashboardView
from astra_test.ui.views.operations_view import OperationsOverviewView
from astra_test.ui.views.live_monitoring_view import LiveMonitoringView
from astra_test.ui.views.acquisition_setup_view import AcquisitionSetupView
from astra_test.ui.views.sensor_registry_view import SensorRegistryView
from astra_test.ui.views.material_registry_view import MaterialRegistryView
from astra_test.ui.views.run_analysis_view import RunAnalysisView
from astra_test.ui.views.run_comparison_view import RunComparisonView
from astra_test.ui.views.ml_advisory_view import MLAdvisoryView
from astra_test.ui.views.reports_view import ReportsView
from astra_test.ui.views.test_runs_view import TestRunsView
from astra_test.ui.views.admin_view import AdminAuditView


def test_package_metadata():
    """Verify package version and license metadata."""
    assert astra_test.__version__ == "0.1.0"
    assert astra_test.__author__ == "Pratik Jawale"
    assert astra_test.__license__ == "LGPLv3"


def test_logging_setup(tmp_path: Path):
    """Verify structured logging config creates directory and log file."""
    test_log_dir = tmp_path / "test_logs"
    logger = setup_logging(log_level="DEBUG", log_dir=test_log_dir)
    assert logger.name == "astra_test"
    assert test_log_dir.exists()
    logger.info("Test logging message for verification.")
    log_file = test_log_dir / "astra_test.log"
    assert log_file.exists()
    content = log_file.read_text(encoding="utf-8")
    assert "Test logging message for verification." in content


def test_main_window_instantiation(qapp: QApplication):
    """Verify MainWindow initializes with correct titles, banners, and default properties."""
    window = MainWindow()
    assert "ASTRA-TEST" in window.windowTitle()
    assert "SYNTHETIC" in window.windowTitle()
    assert window.minimumWidth() >= 1024
    assert window.minimumHeight() >= 680

    # Verify status bar items
    assert "RUN: " in window.lbl_run_state.text()
    assert "SOURCE: " in window.lbl_acq_status.text()
    assert "ALARMS: " in window.lbl_alarms.text()
    window.close()


def test_main_window_11_screen_navigation_stack(qapp: QApplication):
    """
    Verify all 11 formal screens are registered and switchable in the navigation stack.
    """
    window = MainWindow()
    stack = window.views_stack
    assert stack.count() == 11, f"Expected 11 screens, got {stack.count()}"

    # Default is view 0 (Home / Dashboard)
    assert stack.currentIndex() == 0

    # Test switching to each of the 11 formal screens
    for index in range(11):
        btn = window.nav_button_group.button(index)
        assert btn is not None, f"Navigation button for index {index} must exist"
        btn.click()
        assert stack.currentIndex() == index

        current_view = stack.currentWidget()
        assert isinstance(current_view, QWidget)

    # Verify exact types of the 11 formal screens
    assert isinstance(stack.widget(0), HomeDashboardView)
    assert isinstance(stack.widget(1), AcquisitionSetupView)
    assert isinstance(stack.widget(2), TestRunsView)
    assert isinstance(stack.widget(3), SensorRegistryView)
    assert isinstance(stack.widget(4), MaterialRegistryView)
    assert isinstance(stack.widget(5), RunAnalysisView)
    assert isinstance(stack.widget(6), RunComparisonView)
    assert isinstance(stack.widget(7), MLAdvisoryView)
    assert isinstance(stack.widget(8), AlarmCentreView)
    assert isinstance(stack.widget(9), ReportsView)
    assert isinstance(stack.widget(10), AdminAuditView)

    window.close()


def test_unimplemented_placeholder_views(qapp: QApplication):
    """Verify that remaining hardware/channel setup views retain honest empty/placeholder states."""
    window = MainWindow()
    stack = window.views_stack

    # Views 1 (Acquisition Setup) and 3 (Sensor Registry) retain placeholder base until subsequent phases
    placeholder_indices = [1, 3]
    for idx in placeholder_indices:
        view = stack.widget(idx)
        assert isinstance(view, BasePlaceholderView)
        assert view.target_stage is not None and len(view.target_stage) > 0
        assert not hasattr(view, "mock_data")
        assert not hasattr(view, "fake_stream")

    window.close()


def test_material_registry_view_calculation_readiness_honesty(qapp: QApplication):
    """Verify MaterialRegistryView integrates operational calculation engine and blocks fatigue."""
    view = MaterialRegistryView()

    # 1. Select Generic 6061-T6
    view._inspect_material("MAT-AL-6061-T6")
    banner_text = view.lbl_readiness_banner.text()
    assert "CALCULATION ENGINE: OPERATIONAL" in banner_text
    assert "Fatigue: HARD-BLOCKED" in banner_text

    # Execute a calculation via UI
    view._on_execute_calculation()
    assert "STATUS: CALCULATED" in view.lbl_calc_status_badge.text()

    # 2. Select CS-1020 (secondary unverified source)
    view._inspect_material("MAT-CS-1020")
    banner_cs = view.lbl_readiness_banner.text()
    assert "REVIEW REQUIRED" in banner_cs
    assert "Fatigue: HARD-BLOCKED" in banner_cs

    # 3. Select Astrobase Public Statement (grade unknown)
    view._inspect_material("ASTRO-CHAMBER-COPPER")
    banner_pub = view.lbl_readiness_banner.text()
    assert "BLOCKED" in banner_pub
    assert "Calculations cannot execute" in banner_pub
    view.close()


def test_ml_advisory_view_truthful_state_and_evaluation(tmp_path: Path, qapp: QApplication):
    """Verify MLAdvisoryView initial empty states (no hardcoded metrics) and real execution."""
    from astra_test.storage.connection import DatabaseManager
    from astra_test.storage.repository import TelemetryRepository
    from astra_test.contracts.measurement import MeasurementRecord
    from astra_test.contracts.channel import get_default_synthetic_channels
    from astra_test.contracts.run import TestRunRecord, RunState
    from datetime import datetime, timezone, timedelta

    db_path = tmp_path / "ml_view_test.db"
    db_mgr = DatabaseManager(db_path)
    repo = TelemetryRepository(db_mgr)
    view = MLAdvisoryView()

    # 1. Initial state: Metrics must be uncomputed ("—"), table empty
    assert view.card_prec.lbl_val.text() == "—"
    assert view.card_rec.lbl_val.text() == "—"
    assert view.card_f1.lbl_val.text() == "—"
    assert view.card_fa.lbl_val.text() == "—"
    assert view.tbl_anomalies.rowCount() == 0

    # 2. Bind coordinator dummy
    class DummyCoordinator:
        def __init__(self, r):
            self.repository = r

    coord = DummyCoordinator(repo)
    view.set_coordinator(coord)

    # 3. Without data, evaluation is blocked cleanly
    view._run_evaluation()
    assert "BLOCKED" in view.lbl_gate_status.text()
    assert view.card_prec.lbl_val.text() == "—"

    # 4. Ingest real records for a run
    t0 = datetime(2026, 11, 19, 12, 0, 0, tzinfo=timezone.utc)
    run_eval = TestRunRecord(
        run_id="RUN-EVAL-01",
        name="Evaluation Run",
        status=RunState.RUNNING,
        operator="Test Op",
        start_time=t0,
    )
    repo.create_run(run_eval)
    from astra_test.contracts.channel import get_default_synthetic_channels
    repo.register_channels("RUN-EVAL-01", list(get_default_synthetic_channels().values()))

    records = []
    for i in range(50):
        val = 100.0 if i != 25 else 5000.0  # Anomaly at index 25
        records.append(
            MeasurementRecord(
                run_id="RUN-EVAL-01",
                channel_id="CH-001",
                sensor_id="PT-SYNTH-01",
                sequence_number=i,
                source_timestamp=t0 + timedelta(seconds=i * 0.02),
                receive_timestamp=t0 + timedelta(seconds=i * 0.02),
                raw_value=val / 100.0,
                engineering_value=val,
                engineering_unit="kPa",
            )
        )
    repo.insert_raw_measurements_batch(records)
    view.refresh_runs()

    # Set dropdown to RUN-EVAL-01
    idx = view.cb_eval_run.findData("RUN-EVAL-01")
    assert idx >= 0
    view.cb_eval_run.setCurrentIndex(idx)

    # Execute real evaluation
    view._run_evaluation()

    # Assert real anomalies detected in the table
    assert view.tbl_anomalies.rowCount() > 0
    assert "EVALUATION COMPLETE" in view.lbl_gate_status.text() or "EXPLORATORY" in view.lbl_gate_status.text()
    db_mgr.close()
    view.close()


def test_run_comparison_view_real_data_and_comparability(tmp_path: Path, qapp: QApplication):
    """Verify RunComparisonView checks comparability and compares true data without fake waveforms."""
    from astra_test.storage.connection import DatabaseManager
    from astra_test.storage.repository import TelemetryRepository
    from astra_test.contracts.measurement import MeasurementRecord
    from astra_test.contracts.channel import get_default_synthetic_channels
    from astra_test.contracts.run import TestRunRecord, RunState
    from datetime import datetime, timezone, timedelta

    db_path = tmp_path / "comp_view_test.db"
    db_mgr = DatabaseManager(db_path)
    repo = TelemetryRepository(db_mgr)
    view = RunComparisonView()

    class DummyCoordinator:
        def __init__(self, r):
            self.repository = r

    coord = DummyCoordinator(repo)
    view.set_coordinator(coord)

    # 1. With no runs in database:
    view._on_selection_changed()
    assert "INSUFFICIENT SELECTION" in view.gate_banner.text()

    # 2. Create runs with data
    t0 = datetime(2026, 11, 19, 12, 0, 0, tzinfo=timezone.utc)
    run_a = TestRunRecord(run_id="RUN-A", name="Run A Nominal", status=RunState.RUNNING, operator="Test Op", start_time=t0)
    run_b = TestRunRecord(run_id="RUN-B", name="Run B Hot", status=RunState.RUNNING, operator="Test Op", start_time=t0)
    repo.create_run(run_a)
    repo.create_run(run_b)
    repo.register_channels("RUN-A", list(get_default_synthetic_channels().values()))
    repo.register_channels("RUN-B", list(get_default_synthetic_channels().values()))

    recs_a = [
        MeasurementRecord(
            run_id="RUN-A",
            channel_id="CH-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=i,
            source_timestamp=t0 + timedelta(seconds=i * 0.05),
            receive_timestamp=t0 + timedelta(seconds=i * 0.05),
            raw_value=50.0,
            engineering_value=5000.0,
            engineering_unit="kPa",
        )
        for i in range(40)
    ]
    recs_b = [
        MeasurementRecord(
            run_id="RUN-B",
            channel_id="CH-001",
            sensor_id="PT-SYNTH-01",
            sequence_number=i,
            source_timestamp=t0 + timedelta(seconds=i * 0.05),
            receive_timestamp=t0 + timedelta(seconds=i * 0.05),
            raw_value=51.0,
            engineering_value=5100.0,
            engineering_unit="kPa",
        )
        for i in range(40)
    ]
    repo.insert_raw_measurements_batch(recs_a)
    repo.insert_raw_measurements_batch(recs_b)

    view.refresh_runs()
    idx_a = view.cb_baseline.findData("RUN-A")
    idx_b = view.cb_comparison.findData("RUN-B")
    view.cb_baseline.setCurrentIndex(idx_a)
    view.cb_comparison.setCurrentIndex(idx_b)

    # Assert COMPARABLE gate
    assert "COMPARABLE" in view.gate_banner.text()

    # Execute true comparison
    view._execute_comparison()

    # Assert genuine difference calculated: Mean B (5100) - Mean A (5000) = +100 kPa
    assert view.tbl_metrics.rowCount() == 1
    assert view.tbl_metrics.item(0, 1).text() == "5000.00"
    assert view.tbl_metrics.item(0, 2).text() == "5100.00"
    assert view.tbl_metrics.item(0, 3).text() == "+100.00"
    db_mgr.close()
    view.close()
