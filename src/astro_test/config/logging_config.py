"""Structured logging configuration for ASTRO-TEST."""

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path


from astro_test.config.paths import resolve_writable_dir


def setup_logging(log_level: str = "INFO", log_dir: Path | None = None) -> logging.Logger:
    """
    Configures application-wide logging with both console and rotating file output.
    """
    if log_dir is None:
        log_dir = resolve_writable_dir("logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "astro_test.log"

    numeric_level = getattr(logging, log_level.upper(), logging.INFO)

    root_logger = logging.getLogger("astro_test")
    root_logger.setLevel(numeric_level)

    # Avoid duplicate handlers if setup_logging is called multiple times
    if root_logger.handlers:
        return root_logger

    log_format = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] [%(name)s] [%(threadName)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console Handler (skipped cleanly under pythonw.exe / console=False where stdout is None)
    if sys.stdout is not None:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(numeric_level)
        console_handler.setFormatter(log_format)
        root_logger.addHandler(console_handler)

    # Rotating File Handler (5 MB per file, max 3 files)
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(log_format)
    root_logger.addHandler(file_handler)

    root_logger.info("ASTRO-TEST logging initialized at level %s. Log path: %s", log_level, log_file)
    return root_logger
