# ASTRA-TEST

**Engineering Test-Data Acquisition & Advisory Telemetry Monitoring Prototype**

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![UI: PySide6](https://img.shields.io/badge/GUI-PySide6%20%2F%20Qt6-green.svg)](https://doc.qt.io/qtforpython-6/)
[![Plots: pyqtgraph](https://img.shields.io/badge/Plots-pyqtgraph-orange.svg)](https://www.pyqtgraph.org/)
[![Database: SQLite](https://img.shields.io/badge/Storage-SQLite%20WAL-lightgrey.svg)](https://www.sqlite.org/)
[![Cost: $0 Spend](https://img.shields.io/badge/Cost-%240%20(100%25%20FOSS)-brightgreen.svg)]()

---

## 1. Project Purpose & Scope Boundary

**ASTRA-TEST** is an independent desktop-first engineering research and portfolio prototype. It demonstrates the complete lifecycle of test-bench data:
1. **Acquisition & Simulation**: Deterministic 4-channel synthetic sensor simulation and CSV playback with precise timestamps and sequence numbers.
2. **Quality Validation**: Ingestion checks for missing, duplicate, stale, out-of-order, flatline, and out-of-range samples.
3. **Live Telemetry Monitoring**: Real-time multi-channel time-series trends using `pyqtgraph` and PySide6.
4. **Deterministic Advisory Events**: Threshold, rate-of-change, and dropout alarms with hysteresis and persistence tracking.
5. **Auditable Persistence**: Append-only local storage in SQLite with WAL mode.
6. **Signal Processing & Reporting**: Time and frequency-domain statistics (RMS, Welch PSD) and automated PDF reports.

> [!CAUTION]
> ### NON-NEGOTIABLE SAFETY SEPARATION
> * This prototype is **strictly for telemetry monitoring, analysis, and reporting**.
> * It **must never** actuate hardware, trigger relays, command valves, control ignition circuits, approve tests, or make automatic safety shutdown decisions.
> * Physical safety interlocks and certified abort systems must operate independently on dedicated hardware.
> * All telemetry is explicitly tagged: **`SYNTHETIC — NOT ASTROBASE DATA`**.

---

## 2. Astrobase Career-Relevance Context

Astrobase Space Technologies is a Bengaluru-based space technology company. Public job listings for their Automated Test Equipment (ATE) and Data Acquisition (DAQ) System Engineer role describe responsibilities spanning automated testing, DAQ hardware interfaces, telemetry logging, and HIL simulation. 

ASTRA-TEST is an **independent prototype** designed to demonstrate technical proficiency in these core DAQ lifecycle concepts. It is **not** an Astrobase internal system, has no access to internal company equipment, and does not disclose or utilize any proprietary sensor maps, sampling rates, or test procedures.

---

## 3. Technology Stack ($0 Total Spend / 100% FOSS)

The entire application runs locally on your PC with zero licensing or subscription fees:
* **Application Framework**: Python 3.11+
* **Desktop GUI**: PySide6 (Qt 6 for Python, LGPLv3)
* **High-Speed Streaming Plots**: `pyqtgraph` (MIT)
* **Data Contracts**: Pydantic v2 (MIT)
* **Scientific Computing**: NumPy & SciPy (BSD 3-Clause)
* **Data Persistence**: SQLite3 with WAL mode (Public Domain)
* **Automated Testing**: `pytest` & `pytest-qt` (MIT)
* **PDF Report Generation**: ReportLab Community Edition (BSD)
* **Toolchain & Venv Manager**: `uv` (Apache 2.0 / MIT)

---

## 4. Setup & Launch Instructions (Windows PowerShell)

### Prerequisites
* Windows 10 or 11
* `uv` package manager (installed at `C:\Users\Asus\.local\bin\uv.exe` or on PATH)

### Quick Start
Open PowerShell and navigate to the project directory:

```powershell
Set-Location "D:\AAPratik\AstroBase"

# Launch the desktop application
uv run astra-test
```

### Running Automated Tests
```powershell
# Run all unit tests headlessly
uv run pytest
```

---

## 5. Repository Layout

```
D:\AAPratik\AstroBase/
├── pyproject.toml             # Project dependencies and tool configurations
├── README.md                  # Project overview and instructions
├── .gitignore                 # Version control exclusions
├── docs/                      # Complete Stage 0 specifications
│   ├── requirements/          # SRS and Data Contracts
│   ├── architecture/          # System Architecture and SQLite Schema
│   ├── test-plans/            # Test Strategy and Acceptance Gates
│   └── decisions/             # Open Decisions and Risk Register
├── src/
│   └── astra_test/            # Primary application source
│       ├── app.py             # Application entry point
│       ├── config/            # Logging and constants
│       ├── contracts/         # Measurement and event data contracts
│       ├── simulator/         # 4-channel deterministic synthetic generator
│       ├── acquisition/       # Source adapter interface & CSV replay
│       ├── validation/        # Ingestion validation & quality bitmasks
│       ├── processing/        # Calibration transforms & digital filters
│       ├── alarms/            # Advisory rules & event lifecycle
│       ├── storage/           # SQLite repository & migrations
│       ├── analytics/         # SciPy statistics & spectral PSD
│       ├── reporting/         # PDF and CSV export generators
│       └── ui/                # PySide6 desktop views and components
│           ├── main_window.py # Main application window
│           └── views/         # Dedicated navigation view pages
└── tests/
    ├── conftest.py            # Shared test fixtures (pytest-qt)
    └── unit/                  # Unit and foundation smoke tests
```
