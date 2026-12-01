"""Pytest configuration and shared fixtures for ASTRO-TEST."""

import gc
import os
import pytest
from PySide6.QtCore import QEvent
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


@pytest.fixture(autouse=True)
def _flush_qt_deferred_deletes():
    """Flush Qt DeferredDelete events after each test so widgets don't accumulate across 600+ tests."""
    yield
    app = QApplication.instance()
    if app is not None:
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
    gc.collect()
    if app is not None:
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
