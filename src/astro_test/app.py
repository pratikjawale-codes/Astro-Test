"""Application entry point for ASTRO-TEST."""

import sys
import traceback
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox
from astro_test.config.logging_config import setup_logging
from astro_test.config.paths import resolve_resource_path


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
    app.setApplicationVersion("0.1.0")
    app.setOrganizationName("ASTRO-TEST Aerospace Solutions")

    # Set application-wide icon using frozen/repo resource resolution
    icon_path = resolve_resource_path("assets/astro_test_icon.ico")
    if not icon_path.exists():
        icon_path = resolve_resource_path("assets/astro_test_icon.png")
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    try:
        from astro_test.ui.main_window import MainWindow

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
    except Exception as exc:
        logger.critical("Fatal error during ASTRO-TEST startup: %s\n%s", exc, traceback.format_exc())
        if "--test-launch" not in sys.argv:
            QMessageBox.critical(
                None,
                "ASTRO-TEST Startup Error",
                f"ASTRO-TEST failed to initialize:\n\n{exc}\n\nSee log file for details.",
            )
        return 1


if __name__ == "__main__":
    sys.exit(main())
