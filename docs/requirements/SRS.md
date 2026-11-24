# ASTRO-TEST — Software Requirements Specification (SRS)

**Document ID:** SRS-ASTRO-002  
**Version:** 2.0.0-FREEZE  
**Status:** APPROVED SYSTEM REQUIREMENTS SPECIFICATION  
**Date:** 21 November 2026  
**Governing Specification:** ASTRO_TEST_Development_Ready_Master_Specification_v2.0 (Doc ID: `ASTRO-MASTER-PY-DAQ-002`)  
**Lead Architect:** Lead Software Architect & Systems Engineer  
**Project Owner:** Pratik Jawale  

---

## 1. Document Control & Non-Negotiable Safety Boundary

### 1.1 Purpose and Scope
This document specifies the complete functional, non-functional, data integrity, and safety requirements for **ASTRO-TEST**, a Python-first, offline-first Windows 11 x64 engineering data acquisition (DAQ), monitoring, analysis, and technical reporting application. ASTRO-TEST is designed for rocket test stands, pressure vessels, and thermal-structural engineering monitoring.

### 1.2 Non-Negotiable Safety Boundary
> [!CAUTION]
> **ABSOLUTE SAFETY AND ACTUATION RESTRICTION (REQ-SAFE-001, REQ-SAFE-002)**  
> ASTRO-TEST is strictly a passive, read-only measurement acquisition and engineering analysis application.  
> 1. It **must NEVER** command actuators, valves, relays, ignition systems, pumps, test-stand machinery, or safety systems.  
> 2. It **must NEVER** execute physical test sequences, approve tests, or autonomously trip, abort, or shut down equipment.  
> 3. All alarms, event detections, and machine learning outputs are strictly **advisory monitoring notices** for human operators. Physical safety interlocks and certified emergency abort systems must always operate independently on dedicated, certified hardware.  
> 4. Any vendor SDK API (e.g., NI-DAQmx) that combines input and output capabilities must be wrapped with a strict read-only allowlist. Output channels, digital output lines, and counter outputs are strictly unreachable in code and tests.

### 1.3 Evidence Model and Discipline
Per Master Specification Section 2, all claims must be classified into one of five evidence tiers:
* **AUDIT-REPORTED**: Sourced from prior agent audit reports; not independently verified.
* **OFFICIAL-DOCUMENTED**: Stated in official vendor/project documentation (e.g. NI-DAQmx, Qt, SciPy).
* **PROPOSED**: Architecture, library, or requirement recommended for implementation.
* **REPO-VERIFIED**: Observed in actual source tree and reproduced by exact commands and tests.
* **HARDWARE-VERIFIED**: Tested on exact named physical device/sensor/driver/firmware configuration.
* **BLOCKED/UNKNOWN**: Input or hardware absent. Must not be guessed or fabricated.

---

## 2. Product Architecture & Hardware Baseline

### 2.1 Deployment & Architecture Target
* **Target OS:** Windows 11 x64.
* **Architecture:** Python-first Desktop Modular Monolith (Single-process PySide6 / Qt 6.12.0).
* **Storage:** SQLite 3 with Write-Ahead Logging (`PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;`).
* **Runtime:** Python 3.15.2 (with an approved 1-click fallback policy to Python 3.12 LTS if native wheel barriers emerge).
* **Licensing & Cost:** 100% Free & Open-Source Software ($0 total software spend).

### 2.2 Approved Hardware Baseline (Decision 4)
Physical hardware integration is governed by the approved National Instruments (NI) CompactDAQ architecture:
* **Chassis Models:**
  1. **cDAQ-9177:** 8-slot USB 2.0 / USB-C desktop chassis.
  2. **cDAQ-9187:** 8-slot Gigabit Ethernet (RJ-45) chassis.
  3. **cDAQ-9189:** 8-slot Time-Sensitive Networking (TSN) Gigabit Ethernet chassis with IEEE 802.1AS / IEEE 1588 hardware synchronization.
* **C Series I/O Modules:**
  1. **NI 9205:** 32-channel SE / 16-channel DIFF Voltage ($\pm 200\text{ mV}$ to $\pm 10\text{ V}$, 16-bit, 250 kS/s aggregate).
  2. **NI 9213:** 16-channel Thermocouple (Types J, K, T, E, R, S, B, N, 24-bit delta-sigma, built-in CJC, 75 S/s).
  3. **NI 9237:** 4-channel Bridge/Strain Gauge (Quarter, Half, Full bridge, 24-bit simultaneous, up to 50 kS/s/channel).
  4. **NI 9216 / NI 9217:** 8-ch / 4-ch RTD Temperature (PT100 / PT1000, 24-bit, 400 S/s).
  5. **NI 9234:** 4-channel IEPE Dynamic Vibration/Acoustic ($\pm 5\text{ V}$, 24-bit delta-sigma, 51.2 kS/s/channel simultaneous, software-selectable AC/DC coupling).
* **Physical Driver Stack:** NI-DAQmx C runtime (`nicaiu.dll`) accessed via the official `nidaqmx` Python package.

---

## 3. Master Functional Requirements

### 3.1 Safety Requirements
* **REQ-SAFE-001 (Priority: P0):** The application API, device adapters, and plugin boundaries shall not contain or expose any actuator, valve, relay, ignition, or equipment control interface. Negative unit tests shall verify that control endpoints are unreachable.
* **REQ-SAFE-002 (Priority: P0):** Machine learning models, statistical anomaly detectors, and alarm evaluations shall be strictly advisory. They shall have no authority to command hardware, approve test runs, or initiate safety aborts.

### 3.2 Data Integrity and Persistence Requirements
* **REQ-DATA-001 (Priority: P0):** Raw acquired measurement samples shall be append-only at the application and storage levels. Database triggers (`prevent_raw_update`, `prevent_raw_delete`) and file write policies shall prevent any modification or deletion of historical raw data. Derived values (calibrated, filtered, resampled) shall be stored separately with full transformation provenance.
* **REQ-DATA-002 (Priority: P0):** Every acquisition run shall produce an immutable, durable run manifest containing run configuration snapshots, device/sensor metadata, chunk inventories, software versions, and cryptographic SHA-256 hashes. Abnormal terminations and crashes shall be explicitly identified; partial runs shall never be silently marked complete.

### 3.3 Channel Identity & Ingestion Requirements
* **REQ-CHAN-001 (Priority: P0):** Channel identifiers shall be stable, immutable keys (e.g., UUID or system slug) independent of user-facing display names. Renaming a channel shall not break foreign key references, historical runs, or workspace bindings.
* **REQ-IMP-001 (Priority: P0):** The application shall support both tall-format and wide-format CSV file import with schema preview, delimiter/encoding detection, and dynamic channel registration. External files containing un-registered channels shall not be rejected; the importer shall offer deterministic channel auto-registration mapping. Duplicate or blank headers shall require user-confirmed disambiguation.

### 3.4 Timing and Synchronization Requirements
* **REQ-TIME-001 (Priority: P1):** The data acquisition subsystem shall preserve source/device hardware timestamps separately from host receive timestamps (`time.perf_counter_ns()`) and monotonic process timestamps. Clocks shall record their domain, timebase ID, nominal rate, and synchronization status. UTC wall-clock time shall be used for display and human logging, never for elapsed time calculations.

### 3.5 Acquisition Pipeline & Buffer Management
* **REQ-ACQ-001 (Priority: P0):** All internal queues (ingestion, persistence, display, analysis) shall be strictly bounded with explicit overflow policies. Queue depth, high-water marks, ingestion rates, consumer rates, and dropped/rejected chunk counts shall be observable. When queues reach capacity under sustained load, the system shall log a durable `QUEUE_OVERFLOW_LOSS` event and mark the run incomplete/degraded rather than silently dropping samples.
* **REQ-TRIG-001 (Priority: P1):** Pre-trigger and post-trigger capture boundaries shall be deterministic. A bounded circular ring buffer shall hold pre-trigger samples for each channel. Supported trigger modes shall include rising edge, falling edge, window enter/exit, pulse width, slope ($dV/dt$), and delta. Boundary sample inclusion shall be verified via deterministic fixtures.

### 3.6 File Interchange & Portability
* **REQ-IO-001 (Priority: P1):** In addition to CSV and JSON, the application shall support ASAM MDF4 (`.mf4`) for standardized DAQ archival and Apache Parquet (`.parquet`) for high-throughput columnar analytics. Every import and export operation shall generate an Interchange Loss Report detailing preserved, transformed, and unsupported fields.

### 3.7 Signal Processing & Numerical Validation
* **REQ-DSP-001 (Priority: P1):** All digital signal processing (DSP) transforms—including FIR/IIR Butterworth/Bessel filters, numerical integration, finite-difference differentiation, Welch PSD, FFT magnitude, and cross-correlation—shall be modeled as immutable, versioned recipe nodes. Each algorithm shall be validated against published golden vectors with explicit tolerance calculations. Filter delay and phase characteristics shall be documented and displayed.

### 3.8 User Interface & Workspace System
* **REQ-UI-001 (Priority: P1):** The user interface shall provide dockable, versioned JSON workspaces allowing operators to add, remove, resize, and reorder widgets. The widget catalog shall include: Time Recorder, XY Plot, Digital Meter, Bar/Thermometer, FFT/PSD Spectrum, Tabular Grid, Event Timeline, Channel Health Matrix, Run Summary, Calibration Inspector, Scope/Trigger View, and Diagnostics Log. Widgets shall bind to stable channel IDs, not display strings. UI rendering shall be decoupled from acquisition and shall never block ingestion threads.

### 3.9 Engineering Calculations & Structural Governance
* **REQ-ENG-001 (Priority: P1):** Engineering calculations (thin-wall cylinder hoop/axial stress, linear/volumetric thermal expansion, pressure vessel stresses) shall expose all physical assumptions, equations, units (enforced via Pint), and G1–G5 validity gates. Material properties (Young's modulus, Poisson's ratio, yield strength, CTE) shall reference traceable sources and temperature validity ranges; no alloy properties shall be invented.

### 3.10 Security, Supply Chain & Packaging
* **REQ-SEC-001 (Priority: P1):** The application shall operate fully offline without external cloud dependencies or telemetry tracking. An offline Windows 11 installer shall be reproducible with a verified Software Bill of Materials (SBOM) and open-source license audit. Path traversal, symlinks, and untrusted file inputs shall be strictly validated.
* **REQ-REL-001 (Priority: P1):** Release claims shall be strictly mapped to verifiable test evidence and measured hardware configurations. Blanket marketing parity claims are prohibited; only explicit, test-verified engineering specifications are permitted.

---

## 4. Sensor Registry and Calibration Requirements (SEN-01 to SEN-06)

* **SEN-01:** Sensor model, serial number, transducer type, and physical channel assignment shall be explicit. Missing metadata shall remain `null`/`unknown` and shall not be fabricated.
* **SEN-02:** Operational range, sensitivity, excitation voltage, bridge wiring configuration (quarter, half, full), cold-junction compensation (CJC), and hardware filter settings shall be recorded only when supported by hardware evidence.
* **SEN-03:** Calibration records shall contain certificate IDs, calibration dates, validity intervals, polynomial coefficients ($y = \sum a_i x^i$), expanded measurement uncertainty ($U_{95}$), and cryptographic source hashes.
* **SEN-04:** Expired or missing calibrations shall be visibly flagged in the UI. Calculations and reports requiring calibration shall reject or flag uncalibrated channels without inventing default factors.
* **SEN-05:** Scaling transformations shall be versioned and reproducible. Modifying sensor scaling or calibration shall create a new revision and derived results; historical raw data shall never be rewritten.
* **SEN-06:** Transducer Electronic Data Sheet (TEDS, IEEE 1451.4) support shall be conditional on hardware module support. Raw TEDS binary payloads and parser versions shall be preserved.

---

## 5. Non-Functional Requirements (NFR)

* **NFR-PERF-001:** Telemetry ingestion pipeline shall support an aggregate rate $\ge 5,000\text{ samples/sec}$ with $< 5\%\text{ CPU}$ utilization on the baseline test workstation.
* **NFR-PERF-002:** SQLite batch write latency shall remain $< 25.0\text{ ms}$ for 100-sample batches under Write-Ahead Logging (WAL).
* **NFR-PERF-003:** Live visualization streaming refresh rate shall maintain 30 Hz without blocking or slowing ingestion threads.
* **NFR-MEM-001:** Application memory footprint shall remain $< 250\text{ MB}$ RSS during continuous 10-minute acquisition runs.
* **NFR-REL-001:** Zero data corruption or silent loss during simulated unexpected application termination, power-loss events, or disk-full conditions. Run state shall transition to `INCOMPLETE` with audit logging.
