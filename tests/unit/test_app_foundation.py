"""Foundation smoke tests for ASTRA-TEST (Stage 1)."""

import logging
from pathlib import Path
from PySide6.QtWidgets import QApplication

import astra_test
from astra_test.config.logging_config import setup_logging
from astra_test.ui.main_window import MainWindow
from astra_test.ui.views.base_placeholder import BasePlaceholderView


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
    assert window.lbl_run_state.text() == "RUN: IDLE"
    assert "DISCONNECTED" in window.lbl_acq_status.text()
    assert "0 ACTIVE" in window.lbl_alarms.text()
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
        assert isinstance(current_view, BasePlaceholderView)
        assert current_view.view_title != ""
        assert current_view.target_stage != ""
        assert len(current_view.requirements) > 0

    window.close()


def test_honest_empty_states(qapp: QApplication):
    """Verify that placeholder views display honest empty states (no fake data or fake runs)."""
    window = MainWindow()
    stack = window.views_stack

    for index in range(stack.count()):
        view: BasePlaceholderView = stack.widget(index)
        assert "Stage" in view.target_stage
        # Ensure no simulated readings or mock measurements exist in the view
        assert not hasattr(view, "latest_reading")
        assert not hasattr(view, "mock_data")
        assert not hasattr(view, "fake_stream")

    window.close()
