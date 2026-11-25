# -*- mode: python ; coding: utf-8 -*-
"""
ASTRO-TEST Industrial DAQ & Telemetry Workstation
PyInstaller Packaging Specification (Windows 11 x64 Standalone Deployment)
Governing Requirements: REQ-SEC-001, REQ-REL-001, Section 8.1
"""

import sys
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

block_cipher = None

# Workspace root
workspace_root = Path(os.path.abspath(".")).resolve()
src_dir = workspace_root / "src"

# Core application entrypoint
entrypoint = str(src_dir / "astro_test" / "app.py")

# Ensure src is in sys.path during spec evaluation
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

# ---------------------------------------------------------------------------
# Collect Hidden Imports for C-Extensions & Dynamic Plugins
# ---------------------------------------------------------------------------
hidden_imports = [
    # Core Application
    "astro_test",
    "astro_test.app",
    "astro_test.contracts",
    "astro_test.services",
    "astro_test.acquisition",
    "astro_test.acquisition.adapters.nidaqmx_adapter",
    "astro_test.acquisition.adapters.nidaqmx_backend",
    "astro_test.acquisition.dma_shared_memory",
    "astro_test.alarms",
    "astro_test.analytics",
    "astro_test.calibration",
    "astro_test.safety",
    "astro_test.safety.rbac_manager",
    "astro_test.reporting",
    "astro_test.reporting.digital_signature",
    "astro_test.storage",
    "astro_test.ui",
    "astro_test.ui.main_window",
    "astro_test.ui.multi_monitor_manager",
    "astro_test.ui.telemetry_coordinator",
    "astro_test.validation",
    "astro_test.workflows",
    
    # PySide6 & Qt Subsystems (QtWidgets only)
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtSvg",
    "shiboken6",
    
    # Real-Time Telemetry & Graphics
    "pyqtgraph",
    "pyqtgraph.graphicsItems",
    
    # C-Extensions & Numerical Engines
    "numpy",
    "scipy",
    "scipy.signal",
    "scipy.optimize",
    "scipy.stats",
    "scipy.interpolate",
    "pandas",
    "sklearn",
    "sklearn.ensemble",
    
    # Serialization & Storage Engines
    "pyarrow",
    "pyarrow.parquet",
    "asammdf",
    
    # Cryptography & Security
    "cryptography",
    "cryptography.hazmat.primitives.asymmetric.ed25519",
    "cryptography.hazmat.primitives.serialization",
    "cffi",
    
    # Reporting
    "reportlab",
    "reportlab.platypus",
    "reportlab.lib",
    "reportlab.lib.colors",
    "reportlab.lib.pagesizes",
    
    # Hardware & Units
    "pint",
    "nidaqmx",
    "nidaqmx.system",
]

# ---------------------------------------------------------------------------
# Data Files & Assets
# ---------------------------------------------------------------------------
datas = []
if (workspace_root / "assets").exists():
    for f in (workspace_root / "assets").glob("*.*"):
        datas.append((str(f), "assets"))

if (workspace_root / "docs").exists():
    datas.append((str(workspace_root / "docs" / "sbom_cyclonedx.json"), "docs"))
    datas.append((str(workspace_root / "docs" / "SBOM_LICENSES.md"), "docs"))

# ---------------------------------------------------------------------------
# Hardware Driver Check (National Instruments nicaiu.dll)
# ---------------------------------------------------------------------------
binaries = []
sys32_nicaiu = Path("C:/Windows/System32/nicaiu.dll")
if sys32_nicaiu.exists():
    binaries.append((str(sys32_nicaiu), "."))
    print(f"[ASTRO-BUILD] Found NI-DAQmx runtime: {sys32_nicaiu} -> Bundled.")
else:
    print("[ASTRO-BUILD] Physical nicaiu.dll not detected in C:/Windows/System32; using mock fallback.")

# ---------------------------------------------------------------------------
# Analysis Specification
# ---------------------------------------------------------------------------
a = Analysis(
    [entrypoint],
    pathex=[str(workspace_root), str(src_dir)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "unittest",
        "IPython",
        "jupyter",
        "notebook",
        "tornado",
        # Heavy unused Qt modules
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtQuickWidgets",
        "PySide6.QtQuick3D",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtSensors",
        "PySide6.QtPositioning",
        "PySide6.QtBluetooth",
        "PySide6.QtNfc",
        "PySide6.QtWebChannel",
        "PySide6.QtWebSockets",
        "PySide6.QtRemoteObjects",
        "PySide6.QtScxml",
        "PySide6.QtDesigner",
        "PySide6.QtHelp",
        "PySide6.QtSql",
        "PySide6.QtTest",
        "pint.testsuite",
        "pytest",
        "matplotlib.tests",
        "numpy.tests",
        "scipy.tests",
        "pandas.tests",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ASTRO-TEST",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # Desktop GUI Application
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(workspace_root / "assets" / "astro_test_icon.ico") if (workspace_root / "assets" / "astro_test_icon.ico").exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ASTRO-TEST",
)
