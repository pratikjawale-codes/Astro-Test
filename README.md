# ASTRA-TEST

**Python-First Engineering DAQ, Real-Time Monitoring, Analysis and Reporting Platform**

[![Platform: Windows 11 x64](https://img.shields.io/badge/Platform-Windows%2011%20x64-blue.svg)](https://microsoft.com/windows)
[![Python 3.15.2](https://img.shields.io/badge/Python-3.15.2-blue.svg)](https://www.python.org/)
[![UI: PySide6 6.12](https://img.shields.io/badge/GUI-PySide6%206.12%20%2F%20Qt%206.12-green.svg)](https://doc.qt.io/qtforpython-6/)
[![Plots: pyqtgraph](https://img.shields.io/badge/Plots-pyqtgraph%200.14-orange.svg)](https://www.pyqtgraph.org/)
[![Database: SQLite WAL](https://img.shields.io/badge/Storage-SQLite3%20WAL%20v1.10-lightgrey.svg)](https://www.sqlite.org/)
[![Tests: 422 Passed](https://img.shields.io/badge/Tests-422%20passed%2C%200%20warnings-brightgreen.svg)]()
[![Hardware: NI cDAQ](https://img.shields.io/badge/Hardware-NI%20cDAQ%20%26%20C%20Series-red.svg)]()
[![Cost: $0 Spend](https://img.shields.io/badge/Cost-%240%20(100%25%20FOSS)-brightgreen.svg)]()

---

## 1. Project Purpose & Non-Negotiable Safety Boundary

**ASTRA-TEST** is a Windows 11 x64 desktop-first engineering software platform designed for high-integrity measurement acquisition, real-time monitoring, engineering signal processing, structural calculation, and technical reporting. It is tailored for rocket engine test stands, pressure vessels, and thermal-structural test facilities.

> [!CAUTION]
> ### NON-NEGOTIABLE SAFETY AND ACTUATION RESTRICTION (REQ-SAFE-001, REQ-SAFE-002)
> * ASTRA-TEST is **strictly a passive, read-only measurement and monitoring platform**.
> * It **must NEVER** actuate hardware, trigger relays, command valves, control ignition circuits, control motors, or command equipment.
> * It **must NEVER** execute physical test sequences, approve test runs, or autonomously trip, abort, or shut down equipment.
> * All alarms, events, and machine learning outputs are **advisory monitoring notices** for human engineers. Physical safety interlocks and certified abort systems must always operate independently on dedicated, certified hardware.
> * Hardware drivers and SDKs are strictly wrapped with read-only allowlists. Output channels are unreachable in code and tests.

---

## 2. Approved Hardware Integration Baseline

Formally standardized on **National Instruments (NI) CompactDAQ & C Series** instrumentation:
* **Chassis Targets:**
  * **NI cDAQ-9177:** 8-slot USB 2.0 / USB-C desktop chassis.
  * **NI cDAQ-9187:** 8-slot Gigabit Ethernet chassis.
  * **NI cDAQ-9189:** 8-slot TSN Gigabit Ethernet chassis with IEEE 802.1AS / 1588 hardware clock synchronization.
* **C Series I/O Modules:**
  * **NI 9205:** 32-ch Single-Ended / 16-ch Differential Voltage ($\pm 10\text{ V}$, 16-bit, 250 kS/s aggregate).
  * **NI 9213:** 16-ch Thermocouple (Types J, K, T, E, R, S, B, N, 24-bit delta-sigma, built-in CJC, 75 S/s).
  * **NI 9237:** 4-ch Bridge/Strain Gauge (quarter/half/full bridge, 24-bit simultaneous, up to 50 kS/s/ch).
  * **NI 9216 / 9217:** 8-ch / 4-ch RTD Temperature (PT100 / PT1000, 24-bit, 400 S/s).
  * **NI 9234:** 4-ch IEPE Vibration / Dynamic Pressure ($\pm 5\text{ V}$, 24-bit, 51.2 kS/s/ch simultaneous).
* **Driver Architecture:** Official `nidaqmx` Python package interfacing directly with `nicaiu.dll`. Read-only input task configuration only.

---

## 3. Technology Stack ($0 Total Spend / 100% FOSS)

The entire application runs locally on Windows 11 x64 with zero subscription or commercial licensing fees:
* **Application Framework:** Python 3.15.2 (1-click fallback policy to Python 3.12 LTS if native wheel barriers occur).
* **Desktop UI & Dockable Shell:** PySide6 (Qt 6.12.0 for Python, LGPLv3).
* **Scientific Streaming Plots:** `pyqtgraph` (0.14.0, MIT).
* **Data Contracts & Schemas:** Pydantic v2 (2.14.3, MIT).
* **Scientific Computing & DSP:** NumPy (2.5.5) & SciPy (1.18.1, BSD-3).
* **Dimensional Analysis & Units:** Pint (0.26.2, BSD-3).
* **Local Storage:** SQLite3 with Write-Ahead Logging (`WAL` mode) and schema triggers preventing raw mutation.
* **Standard Measurement Interchange:** ASAM MDF4 (`asammdf`) and Apache Parquet (`pyarrow`) (Stage 6).
* **Technical Report Generation:** ReportLab Community Edition (BSD).
* **Testing & Quality Assurance:** `pytest` (9.2.0), `pytest-qt` (4.5.0), and `hypothesis`.
* **Package Management & Toolchain:** `uv` (0.13.8, Apache-2.0 / MIT).

---

## 4. Empirical Performance Baseline (Commit `c360114`)

Measured directly on the host development workstation:
* **Telemetry Ingestion Throughput:** **3,913.47 samples/sec** (exceeds 1,000 samples/sec SLA by 291%).
* **SQLite WAL Batch Write Rate:** **21,742.17 samples/sec** (mean batch write latency: 4.60 ms).
* **Storage Footprint:** **313.59 bytes/sample** (SQLite schema v1.6.0).
* **DSP Processing Latency:** **172.82 ms** for 10,000-sample Welch PSD + FFT analysis.
* **ML Advisory Latency:** **2,279.81 ms** for 5,000-sample Isolation Forest evaluation.
* **Peak Heap Allocation:** **177.33 MB** during a 50,000-sample sustained workload.

---

## 5. Development Roadmap & Stage Gates

Governed by `ASTRA_TEST_Development_Ready_Master_Specification_v2.0` (`ASTRA-MASTER-PY-DAQ-002`):

| Stage | Name | Key Deliverables | Status |
| :---: | :--- | :--- | :---: |
| **0** | **Baseline Freeze & Audit** | Clean commit checkpoint, full test baseline (244 tests passing), benchmarks, Decisions 1–5 approved. | **COMPLETED & APPROVED** |
| **1** | **Requirements & Design Freeze** | Comprehensive SRS v2.0, Data Contracts, Architecture, RTM, Decisions Register, and Test Strategy. | **STAGE 1 COMPLETE (FROZEN)** |
| **2** | **Safe Refactor & Cleanup** | Establish modular monolith layer boundaries, read-only `AcquisitionAdapter` protocol, eliminate unreferenced imports, add 9 architecture boundary tests. | **STAGE 2 COMPLETE (VERIFIED)** |
| **3** | **CSV & Channel Integrity** | Wide CSV unpivoting (GAP-01), dynamic SQLite channel auto-registration (GAP-02), schema preview, loss reporting. | **STAGE 3 COMPLETE (VERIFIED)** |
| **—** | **Deep Gap Analysis #1** | Full project gap audit (Stages 1–3 checkpoint): safety boundary check, contract parity, zero FK errors. | **AUDIT #1 PASSED (ZERO GAPS)** |
| **4** | **Acquisition & Persistence Hardening** | Sample chunk contracts, distinct timebases, queue backpressure, run manifests, crash recovery journal. | **STAGE 4 COMPLETE (VERIFIED)** |
| **5** | **Deterministic Trigger Engine** | Circular pre/post ring buffer, trigger rules (edge, window, slope, pulse), deterministic fixtures. | **STAGE 5 COMPLETE (VERIFIED)** |
| **6** | **File Interoperability** | ASAM MDF4 (`.mf4`) and Apache Parquet (`.parquet`) export/import with Interchange Loss Reports. | **STAGE 6 COMPLETE (VERIFIED)** |
| **—** | **Deep Gap Analysis #2** | Full project gap audit (Stages 4–6 checkpoint): safety boundary check, contract parity, zero FK errors. | **AUDIT #2 PASSED (ZERO GAPS)** |
| **7** | **DSP & Engineering Validation** | SciPy digital filters, numerical integration/differentiation, golden reference vectors, G1–G6 validity gates, calculated channels math engine. | **STAGE 7 COMPLETE (VERIFIED)** |
| **8** | **Workspace & 12-Widget System** | Versioned JSON workspace schema, 12-widget catalogue, channel binding, dockable layout manager. | **STAGE 8 COMPLETE (VERIFIED)** |
| **9** | **First Physical Hardware Adapter** | Read-only `NIDaqmxAdapter` for cDAQ-9177/9187/9189 with NI 9205, 9213, 9237, 9216, 9234. | **STAGE 9 COMPLETE (VERIFIED)** |
| **10** | **Timing & Sensor Maturity** | Hardware TSN synchronization (IEEE 802.1AS), CJC validation, TEDS IEEE 1451.4 support, SEN-04 calibration audits and gating. | **STAGE 10 COMPLETE (VERIFIED)** |
| **11** | **Reports & Workflows** | ReportLab reproducibility, test run review, operator workflow guidance (non-controlling). | **STAGE 11 COMPLETE (VERIFIED)** |
| **12** | **Advisory ML & Analytics** | Leakage-safe anomaly detection, ROC/PR evaluation curves, advisory-only operator alerts. | **STAGE 12 COMPLETE (VERIFIED)** |
| **13** | **Release Hardening** | Clean VM installer verification, offline deployment, SBOM review, security audit, release scorecard. | **STAGE 13 COMPLETE (VERIFIED)** |

### 5.1 AstroBase Aerospace DAQ Evolution & Master Gap Roadmap

To advance AstroBase for liquid rocket engine test stands, pressure vessels, and thermal-structural facilities:

| Gap ID | Module / Deliverable | Purpose & Physics Formulation | Status |
| :---: | :--- | :--- | :---: |
| **GAP-01** | **Rocket Propulsion Performance Engine** | Ingestion & calculation of $c^*$, $\eta_{c^*}$, $C_F$, $I_{sp}$, $O/F$ ratio, injector $\Delta P$, and acoustic stiffness margins ($\ge 15\%$ chug suppression). | **COMPLETED & VERIFIED (403 Tests Passing)** |
| **GAP-02** | **Combustion Instability & Acoustic Tracker** | Real-time spectral decomposition of dynamic pressure ($10\text{--}50\text{ kHz}$) into Chug ($10\text{--}150\text{ Hz}$), Buzz ($150\text{--}1,000\text{ Hz}$), and Screech ($1\text{--}25\text{ kHz}$, 1T/2T/1L acoustic modes) with 5% $P_c$ peak threshold warning. | **COMPLETED & VERIFIED (409 Tests Passing)** |
| **GAP-03** | **Multi-Axis Thrust Stand $6\times 6$ Decoupling Matrix** | Inverting load cell interaction matrices to decouple axial thrust ($F_z$) from test stand frame bending moments and side forces ($F_x, F_y, M_x, M_y, M_z$) with tare zeroing and JSON/CSV calibration import. | **COMPLETED & VERIFIED (416 Tests Passing)** |
| **GAP-04** | **Cryogenic Metrology & Callendar-Van Dusen Engine** | Negative-temperature RTD Callendar-Van Dusen formulas (down to $77\text{ K}$ $\text{LN}_2$ and $90\text{ K}$ LOX), Type-T thermocouple extension, and automated cryogenic chilldown steady-state detector. | **COMPLETED & VERIFIED (422 Tests Passing)** |
| **GAP-05** | **Turbine Flowmeter Digital Pulse Frequency Counter** | Converting digital pickoff frequency inputs ($f$ in Hz) to volumetric and mass flow rates ($\dot{m}$) using sensor-specific $K$-factor polynomials. | *Planned* |
| **GAP-06** | **Dedicated Rocket Test Stand Overview Qt Widget** | Interactive PySide6 overview screen: chamber pressure gauge with $dP/dt$ transient slope, injector $\Delta P$ margins, real-time $O/F$, $c^*$, $I_{sp}$ cards, and combustion instability indicator. | *Planned* |
| **GAP-07** | **High-Throughput Binary Streaming Decoupling (MDF4 Direct-to-Disk)** | Streaming dynamic waveforms ($> 1\text{ kS/s}$) directly to append-only ASAM MDF4 (`.mf4`), shielding SQLite WAL from database row bloat during multi-channel hot-fires. | *Planned* |

---

## 6. Execution & Verification Instructions

### 6.1 Setup Environment
```powershell
# Using uv (fast, reproducible virtual environment)
uv sync
```

### 6.2 Run Automated Verification Suite
All automated tests run under strict zero-warning policy:
```powershell
uv run pytest -W error::UserWarning -W error::DeprecationWarning
```

### 6.3 Launch Application
```powershell
# Interactive GUI launch
uv run python main.py

# Headless smoke launch verification
uv run python main.py --test-launch
```

---

## 7. Governing Documentation

* **Requirements Specification:** [`docs/requirements/SRS.md`](docs/requirements/SRS.md)
* **Data Contracts & Types:** [`docs/requirements/DATA_CONTRACTS.md`](docs/requirements/DATA_CONTRACTS.md)
* **System Architecture:** [`docs/architecture/ARCHITECTURE.md`](docs/architecture/ARCHITECTURE.md)
* **Requirements Traceability Matrix:** [`docs/requirements/TRACEABILITY_MATRIX.md`](docs/requirements/TRACEABILITY_MATRIX.md)
* **Engineering Decisions & Hardware Baseline:** [`docs/decisions/DECISION_REGISTER.md`](docs/decisions/DECISION_REGISTER.md)
* **Verification & Test Strategy:** [`docs/test-plans/TEST_STRATEGY.md`](docs/test-plans/TEST_STRATEGY.md)
* **Deep Gap Analysis #1 Report (Stages 1–3):** [`docs/audits/GAP_ANALYSIS_01.md`](docs/audits/GAP_ANALYSIS_01.md)
* **Deep Gap Analysis #2 Report (Stages 4–6):** [`docs/audits/GAP_ANALYSIS_02.md`](docs/audits/GAP_ANALYSIS_02.md)
* **DewesoftX Benchmark & Audit Report:** [`docs/ASTRA_TEST_vs_DewesoftX_Deep_Benchmark_Report.pdf`](docs/ASTRA_TEST_vs_DewesoftX_Deep_Benchmark_Report.pdf)
