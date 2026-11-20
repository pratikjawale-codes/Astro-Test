# ASTRA-TEST — System Architecture & Component Design

**Document ID:** ARCH-ASTRA-001  
**Version:** 1.0.0-APPROVED  
**Status:** CONFIRMED & APPROVED (Stage 0 Approved by Project Owner)  
**Date:** 18 November 2026  
**Author:** Lead Software & Systems Engineer (Coding Agent)  
**Governance Authority:** ASTRA-TEST Engineering Architecture Baseline

---

## 1. Architectural Principles & Goals

ASTRA-TEST is architected around six core engineering principles:

1. **Strict Pipeline Decoupling**: Hardware I/O / simulation, validation, live visualization, alarm rule evaluation, and database persistence operate across independent queue-decoupled boundaries. A slow disk write or complex chart rendering must **never** drop samples or block telemetry ingestion.
2. **Measurement Immutability**: Raw incoming samples are immutable. Derived transformations (calibrations, filters) are stored as separate entities with full transform provenance.
3. **Responsive Operator Interface**: The PySide6 GUI thread handles user interaction and pyqtgraph rendering only. All mathematical calculations, disk writes, and synthetic sample generation run on dedicated background threads.
4. **Deterministic Repeatability**: Given identical random seeds and channel configurations, the entire test run lifecycle can be replayed bit-for-bit.
5. **Advisory Safety Separation**: The software provides advisory monitoring only. It is completely isolated from hardware actuation, valve control, or shutdown authority.
6. **Single-Machine Simplicity for Release 1**: Built as a self-contained local desktop application using SQLite and in-memory thread queues. No external broker, microservices, cloud dependencies, or database servers are permitted in Release 1.

---

## 2. High-Level System Architecture Diagram

```mermaid
flowchart TD
    subgraph SOURCELAYER["Layer 1: Telemetry Data Sources"]
        SIM["Deterministic Synthetic Simulator<br>(Fixed Seed, Fault Injection)"]
        CSV["CSV Replay Adapter<br>(Historical / Fixture Playback)"]
        FUTURE["Future Hardware DAQ Adapter<br>(Deferred / Authorised Only)"]
    end

    subgraph ADAPTERLAYER["Layer 2: Acquisition Adapter Boundary"]
        ACQ_IF["BaseAcquisitionSource Interface"]
        SIM --> ACQ_IF
        CSV --> ACQ_IF
        FUTURE -.-> ACQ_IF
    end

    subgraph PIPELINELAYER["Layer 3 & 4: Ingestion & Validation Pipeline (Worker Thread)"]
        RING_BUF["Thread-Safe Ingestion Queue"]
        ACQ_IF --> RING_BUF
        VAL["Data Validation Engine<br>• Schema & Type Checks<br>• Monotonic Sequence Checks<br>• Timestamp Skew Checks<br>• Bitmask Quality Flagging"]
        RING_BUF --> VAL
    end

    subgraph DISPATCHLAYER["Layer 5: Internal Dispatch & Event Bus"]
        VAL --> RAW_STREAM["Validated Raw Stream"]
        RAW_STREAM --> ROUTER{"Internal Dispatcher"}
    end

    subgraph STORAGELAYER["Layer 6: Persistence Engine (Dedicated Thread)"]
        ROUTER --> DB_QUEUE["Batch Write Queue"]
        DB_QUEUE --> DB_WRITER["SQLite WAL Repository<br>• Append-Only Raw Records<br>• Derived Records<br>• Events & Audit Trail"]
    end

    subgraph PROCLAYER["Layer 7: Processing & Advisory Engine (Worker Thread)"]
        ROUTER --> CALIB["Engineering Unit Calibration"]
        CALIB --> DERIVED_STREAM["Derived Stream"]
        DERIVED_STREAM --> ALARM_ENG["Deterministic Rule Engine<br>• Threshold / RoC / Flatline<br>• Persistence & Hysteresis"]
        ALARM_ENG --> EVENT_QUEUE["Event Dispatch"]
        EVENT_QUEUE --> DB_QUEUE
    end

    subgraph UILAYER["Layer 8: PySide6 Desktop GUI (Main GUI Thread)"]
        ROUTER --> UI_THROTTLE["UI Rate Limiter (30-60 Hz)"]
        UI_THROTTLE --> LIVE_PLOTS["pyqtgraph Real-Time Trends"]
        UI_THROTTLE --> OP_VIEW["Operations Overview & Channel Badges"]
        EVENT_QUEUE --> ALARM_VIEW["Advisory Alarm Centre"]
    end

    subgraph OFFLINELAYER["Layer 9: Post-Run Analysis & Reporting"]
        DB_WRITER -.-> POST_ANALYSIS["SciPy Signal Analytics<br>• Welch PSD / FFT<br>• RMS / Variance / MAD"]
        DB_WRITER -.-> REPORT_GEN["ReportLab PDF & CSV Generator"]
    end
```

---

## 3. Package & Module Directory Structure

Following the approved Python-First repository layout:

```
D:\AAPratik\AstroBase\
├── pyproject.toml                     # Project metadata, dependencies, and tool settings
├── README.md                          # Quickstart, architecture overview, safety disclaimers
├── .gitignore                         # Standard Python / IDE exclusions
├── docs/                              # Comprehensive engineering documentation
│   ├── requirements/                  # SRS, Data Contracts, Requirements Traceability
│   ├── architecture/                  # System Architecture, Database Schema
│   ├── test-plans/                    # Test Strategy, Acceptance Test Matrix
│   └── decisions/                     # Decision Register, Risk Register
├── src/
│   └── astra_test/                    # Primary application package
│       ├── __init__.py                # Package version and export definitions
│       ├── app.py                     # Main application entry point & QApplication lifecycle
│       ├── config/                    # Global constants, version flags, configuration loader
│       ├── contracts/                 # Pydantic data contracts (Measurement, Event, Run, Channel)
│       ├── simulator/                 # Deterministic 4-channel generator & fault injection engines
│       ├── acquisition/               # Source adapter base classes, CSV replay, stream coordinator
│       ├── validation/                # Timestamp, sequence, range, quality flag evaluation
│       ├── processing/                # Calibration transforms, digital filters, unit conversions
│       ├── alarms/                    # Advisory rule engine, persistence, hysteresis, event lifecycle
│       ├── storage/                   # SQLite schema, migrations, connection pool, append-only repository
│       ├── analytics/                 # SciPy signal statistics, FFT, Welch PSD, cross-correlation
│       ├── reporting/                 # ReportLab PDF generator, CSV exporter, run comparisons
│       └── ui/                        # PySide6 desktop interface
│           ├── main_window.py         # Main application window & navigation sidebar
│           ├── views/                 # Individual view widgets (Operations, Live Trends, Alarms, etc.)
│           ├── components/            # Reusable UI widgets (channel badges, metric cards, status lights)
│           ├── plots/                 # pyqtgraph real-time trend widgets & cursor inspectors
│           └── view_models/           # Qt models, signal/slot adapters, event bridges
├── tests/
│   ├── conftest.py                    # Shared pytest fixtures (temporary DBs, synthetic generators)
│   ├── unit/                          # Unit tests for contracts, validation, math, alarm logic
│   ├── integration/                   # Pipeline integration tests (simulator -> validation -> storage)
│   ├── replay/                        # Replay fidelity and deterministic seed verification
│   ├── acceptance/                    # End-to-end acceptance tests matching SRS criteria
│   └── fixtures/                      # Known reference data, golden CSV files, calibration certs
└── data/
    └── synthetic/                     # Generated reference datasets (strictly labelled SYNTHETIC)
```

---

## 4. Concurrency & Threading Model

To ensure deterministic acquisition and rock-solid UI responsiveness:

```
[ Thread 1: Acquisition Worker (QThread / threading.Thread) ]
    │   Generates or polls incoming raw samples at target frequency (e.g. 100-500 Hz).
    │   Performs validation checks and quality bitmask calculation.
    ▼
[ Queue A: Thread-Safe Ingestion Buffer (collections.deque / queue.Queue) ]
    │
    ├──▶ [ Thread 2: Database Persistence Worker ]
    │         Batches up to 100 samples or writes every 50 ms in a single SQLite transaction.
    │         Guarantees zero blocking of incoming telemetry.
    │
    ├──▶ [ Thread 3: Advisory Alarm Evaluator ]
    │         Applies persistence timers, hysteresis checks, and raises EventRecords.
    │
    └──▶ [ Main GUI Thread: PySide6 Event Loop ]
              Updates pyqtgraph curves via a throttled QTimer (30 Hz refresh rate).
              Plots downsampled or rolling-window buffers without GUI lag.
```

---

## 5. Technology Stack Selection & Cost Verification ($0 Spend)

Every selected tool, runtime library, and database engine is verified to be 100% Free and Open-Source Software (FOSS) with **zero licensing, subscription, or infrastructure cost ($0 total spend)**:

| Component | Selected Technology | License | Cost | Architecture Boundary & Rationale |
| :--- | :--- | :---: | :---: | :--- |
| **Desktop GUI** | `PySide6` (Qt 6 for Python) | LGPLv3 | **$0** | Official open-source Qt for Python. Free for local and open-source applications; no commercial Qt license required. |
| **Plotting Engine** | `pyqtgraph` | MIT | **$0** | Free, open-source high-performance live time-series plotting. |
| **Contracts** | `Pydantic v2` / `dataclasses` | MIT / Python PSF | **$0** | Open-source data validation and serialization. |
| **Signal Processing** | `SciPy` & `NumPy` | BSD 3-Clause | **$0** | Industry standard open-source scientific computing libraries. |
| **Data Handling** | `Pandas` | BSD 3-Clause | **$0** | Open-source tabular data and CSV analysis. |
| **Persistence** | `SQLite3` (Python standard lib) | Public Domain | **$0** | Built into Python. Zero configuration, zero server maintenance, zero cloud hosting bills. |
| **Reporting** | `ReportLab` (Open Source) | BSD License | **$0** | Community open-source edition on PyPI (`pip install reportlab`). Free PDF generation without ReportLab Plus commercial add-ons. |
| **Testing** | `pytest` & `pytest-qt` | MIT | **$0** | Standard free open-source automated test framework. |
| **ML Baseline** | `scikit-learn` | BSD 3-Clause | **$0** | Free CPU-based machine learning library; no paid external AI/LLM API calls. |
| **Package Manager** | `uv` | Apache 2.0 / MIT | **$0** | Free, ultra-fast Python package and venv manager. |
| **Packaging** | `PyInstaller` | GPLv2 with exception | **$0** | Free executable bundler for Windows. |

### Strict Exclusions to Guarantee $0 Spend:
* **No Cloud Hosting / Compute**: Runs 100% locally on your existing Windows PC (no AWS, GCP, Azure, or DigitalOcean charges).
* **No External Database Servers**: No PostgreSQL/Timescale cloud instances or self-hosted server instances requiring licenses.
* **No Paid APIs**: No OpenAI, Anthropic, or proprietary cloud telemetry API subscriptions.
* **No Commercial DAQ Licenses**: Synthetic simulation and standard CSV replay eliminate the need for expensive physical DAQ cards (NI PXI, LabVIEW licenses).

---

## 6. Safety & Security Architecture

1. **Advisory Isolation**:
   * The `alarms` and `analytics` modules have **no outgoing hardware control channels**.
   * No network sockets listen for remote commands.
   * No actuator control interfaces exist in the software.
2. **Defensive Storage**:
   * The database user interface cannot delete or truncate historical test runs through the UI.
   * Raw measurements are written append-only.
3. **Clear Provenance**:
   * All reports and export files automatically embed the Git commit hash, software version, operator name, and the prominent label: `SYNTHETIC — NOT ASTROBASE DATA`.
