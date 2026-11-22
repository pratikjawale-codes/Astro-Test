# ASTRA-TEST

**Python-First Engineering DAQ, Real-Time Monitoring, Analysis and Reporting Platform**

[![Platform: Windows 11 x64](https://img.shields.io/badge/Platform-Windows%2011%20x64-blue.svg)](https://microsoft.com/windows)
[![Python 3.15.2](https://img.shields.io/badge/Python-3.15.2-blue.svg)](https://www.python.org/)
[![UI: PySide6 6.12](https://img.shields.io/badge/GUI-PySide6%206.12%20%2F%20Qt%206.12-green.svg)](https://doc.qt.io/qtforpython-6/)
[![Plots: pyqtgraph](https://img.shields.io/badge/Plots-pyqtgraph%200.14-orange.svg)](https://www.pyqtgraph.org/)
[![Database: SQLite WAL](https://img.shields.io/badge/Storage-SQLite3%20WAL%20v1.10-lightgrey.svg)](https://www.sqlite.org/)
[![Tests: 490 Passed](https://img.shields.io/badge/Tests-490%20passed%2C%200%20warnings-brightgreen.svg)]()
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
* **Standard Measurement Interchange:** ASAM MDF4 (`asammdf`) and Apache Parquet (`pyarrow`).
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

## 5. Architectural Subsystems & Functional Capabilities

The platform is structured into modular functional subsystems:

| Subsystem | Functional Scope | Key Capabilities |
| :--- | :--- | :--- |
| **Safety & Governance** | Passive Read-Only Boundary | Absolute actuation prohibition (`REQ-SAFE-001`), advisory-only notices (`REQ-SAFE-002`). |
| **Device Adapters** | Hardware Ingestion | NI CompactDAQ (`NIDaqmxAdapter`), TEDS IEEE 1451.4 smart sensors, synthetic physics simulation. |
| **Timing & Synchronization**| Metrological Timebases | Nanosecond device timestamps, monotonic clocks, IEEE 802.1AS TSN synchronization tracking. |
| **Pipeline & Buffering** | Decoupled Ingestion | Bounded memory queues (50,000 capacity), backpressure metrics, queue overflow loss auditing. |
| **Trigger Engine** | Deterministic Windowing | Circular pre/post ring buffer, edge, window, slope, pulse triggers. |
| **Storage & Persistence** | Tamper-Evident Database | SQLite 3 WAL mode, append-only triggers, crash recovery journals, SHA-256 run manifests. |
| **File Interoperability** | Standard Formats | ASAM MDF4 (`.mf4`), Apache Parquet (`.parquet`), wide/tall CSV import with loss reporting. |
| **Digital Signal Processing**| Engineering Analytics | SciPy Butterworth/Bessel filters, Welch PSD, FFT spectra, numerical calculus, moments. |
| **Structural & Thermal** | Materials Calculations | Thin-walled vessel hoop/axial stress, linear/volumetric thermal expansion, G1–G5 gates. |
| **Workspace & UI** | Modular Desktop Shell | 19 dockable Qt engineering widgets, versioned JSON layouts, 30 Hz real-time plots. |
| **Reporting & Workflows** | Documentation & Audits | 10-section ReportLab PDF builder, operator checklists (`NonControllingSequencer`). |
| **Advisory Analytics** | Machine Learning | Isolation Forest, rolling Z-score, model cards, data lineage, RUL safety block. |

### 5.1 AstroBase Aerospace DAQ Evolution Roadmap

To advance AstroBase for liquid rocket engine test stands, pressure vessels, and thermal-structural facilities:

| Feature ID | Module / Deliverable | Purpose & Physics Formulation | Status |
| :---: | :--- | :--- | :---: |
| **GAP-01** | **Rocket Propulsion Performance Engine** | Ingestion & calculation of $c^*$, $\eta_{c^*}$, $C_F$, $I_{sp}$, $O/F$ ratio, injector $\Delta P$, and acoustic stiffness margins ($\ge 15\%$ chug suppression). | **COMPLETED & VERIFIED (403 Tests Passing)** |
| **GAP-02** | **Combustion Instability & Acoustic Tracker** | Real-time spectral decomposition of dynamic pressure ($10\text{--}50\text{ kHz}$) into Chug ($10\text{--}150\text{ Hz}$), Buzz ($150\text{--}1,000\text{ Hz}$), and Screech ($1\text{--}25\text{ kHz}$, 1T/2T/1L acoustic modes) with 5% $P_c$ peak threshold warning. | **COMPLETED & VERIFIED (409 Tests Passing)** |
| **GAP-03** | **Multi-Axis Thrust Stand $6\times 6$ Decoupling Matrix** | Inverting load cell interaction matrices to decouple axial thrust ($F_z$) from test stand frame bending moments and side forces ($F_x, F_y, M_x, M_y, M_z$) with tare zeroing and JSON/CSV calibration import. | **COMPLETED & VERIFIED (416 Tests Passing)** |
| **GAP-04** | **Cryogenic Metrology & Callendar-Van Dusen Engine** | Negative-temperature RTD Callendar-Van Dusen formulas (down to $77\text{ K}$ $\text{LN}_2$ and $90\text{ K}$ LOX), Type-T thermocouple extension, and automated cryogenic chilldown steady-state detector. | **COMPLETED & VERIFIED (422 Tests Passing)** |
| **GAP-05** | **Turbine Flowmeter Digital Pulse Frequency Counter** | Converting digital pickoff frequency inputs ($f$ in Hz) to volumetric and mass flow rates ($\dot{m}$) using sensor-specific $K$-factor polynomials. | **COMPLETED & VERIFIED (433 Tests Passing)** |
| **GAP-06** | **Dedicated Rocket Test Stand Overview Qt Widget** | Interactive PySide6 overview screen: chamber pressure gauge with $dP/dt$ transient slope, injector $\Delta P$ margins, real-time $O/F$, $c^*$, $I_{sp}$ cards, and combustion instability indicator. | **COMPLETED & VERIFIED (439 Tests Passing)** |
| **GAP-07** | **High-Throughput Binary Streaming Decoupling (MDF4 Direct-to-Disk)** | Streaming dynamic waveforms ($> 1\text{ kS/s}$) directly to append-only ASAM MDF4 (`.mf4`), shielding SQLite WAL from database row bloat during multi-channel hot-fires with real-time decimation envelopes. | **COMPLETED & VERIFIED (448 Tests Passing)** |
| **GAP-08** | **Real-Time Acoustic & Vibration Spectral Waterfall (Spectrogram Widget)** | Rolling 2D time-frequency waterfall display ($0\text{--}25\text{ kHz}$) with sub-bin parabolic peak tracking, color-mapped PSD in dB, and Chug, Buzz, and Screech acoustic mode overlays. | **COMPLETED & VERIFIED (455 Tests Passing)** |
| **GAP-09** | **Automated Pre-Fire Readiness & Chilldown Advisory Verification Engine** | Terminal countdown automated verification across cryo chilldown ($T \le T_{boil}$, $|dT/dt| \le 0.05\text{ K/s}$), tank pressures, acoustic stiffness ($\Delta P_{inj} \ge 15\%$), 6x6 tare, sensor calibration currency, and armed DAQ sinks. | **COMPLETED & VERIFIED (465 Tests Passing)** |
| **GAP-10** | **Automated Post-Fire Hot-Run Performance & Cutoff Diagnostics Engine** | Numerical integration of total impulse ($I_{tot}$), action/burn times ($t_{10\%}, t_{90\%}$), delivered $I_{sp}$, characteristic velocity ($c^*, \eta_{c^*}$), thrust coefficient ($C_F$), side force vector misalignment, cutoff Joukowsky water hammer surge margin, and publication-ready ReportLab PDF scorecard. | **COMPLETED & VERIFIED (469 Tests Passing)** |
| **GAP-11** | **Pressure Vessel Hydrostatic Proof & Burst Testing Engine** | ASME Section VIII Div 1/2 & ISO 11439 compliant: Automated pressurization rate ($dP/dt$), holding dwell with precision leak decay ($\Delta P / \Delta t$), volumetric expansion / plastic yield onset (CGA C-1), burst peak latching, stored energy ($E_{\text{comp}}$), and publication PDF inspection certificate. | **COMPLETED & VERIFIED (476 Tests Passing)** |
| **GAP-12** | **Passive Valve Response Signature & Timing Metrology** | ISA-75.01 & ASME OM-2017 compliant: High-speed electromechanical motion extraction from passive solenoid coil current signatures (motional back-EMF inflection cusps) and LVDT displacement, dead time ($t_{\text{dead}}$), travel time ($t_{\text{travel}}$), seat impact bounce, and wear drift health advisory. | **COMPLETED & VERIFIED (483 Tests Passing)** |
| **GAP-13** | **Ground Vibration Testing (GVT) & Structural Modal Damping Engine** | MIL-STD-810H & NASA-HDBK-7005 compliant: Cross/auto-spectral densities ($S_{ff}, S_{xx}, S_{fx}$), $H_1/H_2$ Frequency Response Functions, linear coherence ($\gamma^2(f)$), resonant eigenfrequency identification, half-power $-3\text{ dB}$ modal damping solver ($\zeta = \Delta f / 2f_0$, $Q = 1 / 2\zeta$), and publication PDF inspection certificate. | **COMPLETED & VERIFIED (490 Tests Passing)** |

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
