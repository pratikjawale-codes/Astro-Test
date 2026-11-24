"""Pytest configuration and shared fixtures for ASTRO-TEST."""

import os
import pytest
from PySide6.QtWidgets import QApplication

# Force Qt to use offscreen platform during automated test runs
os.environ["QT_QPA_PLATFORM"] = "offscreen"


@pytest.fixture(scope="session")
def qapp():
    """Ensure a single QApplication instance exists for all Qt tests."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app
