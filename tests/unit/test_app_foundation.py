"""Foundation tests for ASTRA-TEST shell and navigation."""

import logging
from pathlib import Path
from PySide6.QtWidgets import QApplication, QWidget

import astra_test
from astra_test.config.logging_config import setup_logging
from astra_test.ui.main_window import MainWindow
from astra_test.ui.views.base_placeholder import BasePlaceholderView
from astra_test.ui.views.alarm_centre_view import AlarmCentreView
from astra_test.ui.views.operations_view import OperationsOverviewView
from astra_test.ui.views.live_monitoring_view import LiveMonitoringView
from astra_test.ui.views.reports_view import ReportsView
from astra_test.ui.views.run_analysis_view import RunAnalysisView
from astra_test.ui.views.test_runs_view import TestRunsView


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


def test_main_window_navigation_stack(qapp: QApplication):
    """Verify all 9 navigation pages are correctly registered and switched."""
    window = MainWindow()
    stack = window.views_stack
    assert stack.count() == 9

    # Default is view 0 (Operations Overview)
    assert stack.currentIndex() == 0

    # Test switching to each view
    for index in range(9):
        btn = window.nav_button_group.button(index)
        assert btn is not None
        btn.click()
        assert stack.currentIndex() == index

        current_view = stack.currentWidget()
        assert isinstance(current_view, QWidget)

    # Implemented Stage 5/6/7/8 views
    assert isinstance(stack.widget(0), OperationsOverviewView)
    assert isinstance(stack.widget(2), TestRunsView)
    assert isinstance(stack.widget(3), LiveMonitoringView)
    assert isinstance(stack.widget(4), AlarmCentreView)
    assert isinstance(stack.widget(6), RunAnalysisView)
    assert isinstance(stack.widget(7), ReportsView)

    window.close()


def test_unimplemented_placeholder_views(qapp: QApplication):
    """Verify that remaining roadmap views retain honest empty states."""
    window = MainWindow()
    stack = window.views_stack

    # Views 1, 5, 8 are planned for subsequent stages
    placeholder_indices = [1, 5, 8]
    for idx in placeholder_indices:
        view = stack.widget(idx)
        assert isinstance(view, BasePlaceholderView)
        assert "Stage" in view.target_stage
        assert not hasattr(view, "mock_data")
        assert not hasattr(view, "fake_stream")

    window.close()
