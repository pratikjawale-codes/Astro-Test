#!/usr/bin/env python3
"""ASTRA-TEST — Independent DAQ Telemetry & Advisory Monitoring Desktop Application.

Root-level application launcher (AstroBase).
Allows launching the desktop application directly from the root project directory:
    python main.py

Options:
    --test-launch    Initializes all subsystems, displays UI, and closes immediately (smoke test).
"""

import sys
from pathlib import Path

# Ensure 'src' directory is in sys.path so 'astra_test' package can be imported directly
_ROOT_DIR = Path(__file__).resolve().parent
_SRC_DIR = _ROOT_DIR / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from PySide6.QtWidgets import QApplication

from astra_test.config.logging_config import setup_logging
from astra_test.ui.main_window import MainWindow


def main() -> int:
    """Main application bootstrap function."""
    logger = setup_logging()
    logger.info("=" * 70)
    logger.info("ASTRA-TEST (AstroBase) Telemetry & Advisory Monitoring System")
    logger.info("Initializing application from root launcher: %s", Path(__file__).resolve())
    logger.info("=" * 70)

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    app.setApplicationName("ASTRA-TEST")
    app.setApplicationVersion("0.1.0")
    app.setOrganizationName("AstroBase Prototype")

    window = MainWindow()

    # If --test-launch flag is passed, close immediately after successful initialization
    if "--test-launch" in sys.argv:
        logger.info("Test launch flag detected (--test-launch). Displaying and closing cleanly...")
        window.show()
        window.close()
        logger.info("Test launch completed successfully.")
        return 0

    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
