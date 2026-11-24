"""Application entry point for ASTRO-TEST."""

import sys
from PySide6.QtWidgets import QApplication
from astro_test.config.logging_config import setup_logging
from astro_test.ui.main_window import MainWindow


def main() -> int:
    """
    Main application bootstrap function.
    Initializes logging, Qt application event loop, and main window.
    """
    logger = setup_logging()
    logger.info("Starting ASTRO-TEST application...")

    # Enable high-DPI scaling attributes if needed
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    app.setApplicationName("ASTRO-TEST")
    app.setApplicationVersion("0.1.0")
    app.setOrganizationName("AstroBase Prototype")

    window = MainWindow()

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
