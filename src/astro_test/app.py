"""Application entry point for ASTRO-TEST."""

import sys
from pathlib import Path
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication
from astro_test.config.logging_config import setup_logging
from astro_test.ui.main_window import MainWindow


def main() -> int:
    """
    Main application bootstrap function.
    Initializes logging, Qt application event loop, Windows AppUserModelID, and main window.
    """
    logger = setup_logging()
    logger.info("Starting ASTRO-TEST application...")

    # Set Windows Taskbar explicit AppUserModelID for distinct taskbar icon and grouping
    if sys.platform == "win32":
        try:
            import ctypes
            app_id = "AstroTest.TelemetryWorkstation.Production.1.0"
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        except Exception as exc:
            logger.debug("Could not set Windows AppUserModelID: %s", exc)

    # Enable high-DPI scaling attributes if needed
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    app.setApplicationName("ASTRO-TEST")
    app.setApplicationVersion("1.0.0")
    app.setOrganizationName("ASTRO-TEST Aerospace Solutions")

    # Set application-wide icon
    icon_path = Path("assets/astro_test_icon.ico").resolve()
    if not icon_path.exists():
        icon_path = Path("assets/astro_test_icon.png").resolve()
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    if icon_path.exists():
        window.setWindowIcon(QIcon(str(icon_path)))

    # If --test-launch flag is passed, close immediately after successful display
    if "--test-launch" in sys.argv:
        logger.info("Test launch detected. Showing and closing immediately...")
        window.show()
        window.close()
        return 0

    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
