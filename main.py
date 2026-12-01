#!/usr/bin/env python3
"""ASTRO-TEST — Independent DAQ Telemetry & Advisory Monitoring Desktop Application.

Root-level application launcher (AstroBase).
Allows launching the desktop application directly from the root project directory:
    python main.py

Options:
    --test-launch    Initializes all subsystems, displays UI, and closes immediately (smoke test).
"""

import sys
from pathlib import Path

# Ensure 'src' directory is in sys.path so 'astro_test' package can be imported directly
_ROOT_DIR = Path(__file__).resolve().parent
_SRC_DIR = _ROOT_DIR / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from astro_test.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
