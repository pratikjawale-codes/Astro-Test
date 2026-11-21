# ASTRA-TEST — Engineering Decisions & Hardware Baseline Register

**Document ID:** DR-ASTRA-002  
**Version:** 2.0.0-FREEZE  
**Status:** STAGE 1 DESIGN FREEZE  
**Date:** 21 November 2026  
**Governing Specification:** ASTRA_TEST_Development_Ready_Master_Specification_v2.0 (Doc ID: `ASTRA-MASTER-PY-DAQ-002`)  
**Lead Architect:** Lead Software Architect & Systems Engineer  
**Project Owner:** Pratik Jawale  

---

## 1. Formal Architectural & Engineering Decisions (All Approved by Owner)

The following decisions were formally reviewed and approved by the Project Owner during Stage 0 and Stage 1:

| Decision ID | Engineering Topic | Formally Approved Decision | Implementation Guardrail & Policy |
| :---: | :--- | :--- | :--- |
| **DEC-001** | **System Architecture & Language** | **Single-process Python/PySide6 Desktop Modular Monolith.** | Primary application language is Python. No C++ core rewrite, no microservices, no Kubernetes/Docker, no Redis/Kafka. Native vendor drivers wrapped strictly via Python interfaces. |
| **DEC-002** | **Immediate Implementation Priority (Stage 3)** | **Wide-format CSV Unpivoting & Dynamic Channel Registration.** | Resolve P0 integrity gaps: auto-detect wide CSV schemas, unpivot timestamped column matrices into standardized telemetry records, and dynamically register external channels into SQLite to prevent foreign-key rejection. |
| **DEC-003** | **Binary Measurement Interchange (Stage 6)** | **ASAM MDF4 (`.mf4`) and Apache Parquet (`.parquet`).** | Implement ASAM MDF4 via `asammdf` for aerospace/automotive standard DAQ interchange. Implement Apache Parquet via `pyarrow` for columnar Big Data / ML queries. Maintain CSV/JSON with explicit Interchange Loss Reports. |
| **DEC-004** | **Hardware Target Architecture (Stage 9–10)** | **National Instruments CompactDAQ & C Series Modules.** | Chassis: cDAQ-9177 (8-slot USB-C), cDAQ-9187 (8-slot Ethernet), cDAQ-9189 (8-slot TSN Ethernet with IEEE 802.1AS clock sync).<br>Modules: NI 9205 (Voltage), NI 9213 (Thermocouple), NI 9237 (Strain), NI 9216/9217 (RTD), NI 9234 (IEPE Vibration).<br>Driver: Official `nidaqmx` Python package linking to `nicaiu.dll`. Strictly read-only allowlist. |
| **DEC-005** | **Python Interpreter & Wheel Policy** | **Retain Python 3.15.2 with 1-Click Fallback Policy.** | Retain current Python 3.15.2 environment (all candidate wheels `nidaqmx`, `asammdf`, `pyarrow`, `pytest-cov`, `hypothesis` verified compatible). If any native vendor SDK or C-extension barrier occurs during packaging, execute 1-click fallback to Python 3.12 LTS. |

---

## 2. Owner Input Register Status (Reconciled from Master Spec Section 24)

Per Master Specification Section 24, owner inputs must be explicitly tracked without fabrication:

| Owner Input Item | Specification Status | Current Resolution / Status | Needed Before |
| :--- | :---: | :--- | :--- |
| **Exact DAQ manufacturer / models** | Formally Specified | **RESOLVED:** National Instruments cDAQ-9177, cDAQ-9187, cDAQ-9189 with NI 9205, 9213, 9237, 9216, 9234. | Stage 9 Adapter Implementation |
| **Firmware, driver, and SDK version** | Formally Specified | **RESOLVED:** NI-DAQmx Windows runtime (`nicaiu.dll`) via official `nidaqmx==1.7.0` package. | Stage 9 Adapter Implementation |
| **Target interchange file formats** | Formally Specified | **RESOLVED:** ASAM MDF4 (`.mf4`) and Apache Parquet (`.parquet`). | Stage 6 File Interoperability |
| **Offline-only vs distributed deployment** | Formally Specified | **RESOLVED:** Offline-first desktop modular monolith on Windows 11 x64. | Stage 1 Architecture Freeze |
| **Sensor serials, wiring & pinout** | Pending Bench Data | **BLOCKED:** Physical sensor serials, bridge excitation voltages, and lead-wire resistances to be supplied before live hardware hookup. | Stage 9 Physical Hardware Test |
| **Certified calibration certificates** | Pending Bench Data | **BLOCKED:** Traceable calibration certificates and $U_{95}$ uncertainty budgets to be supplied before certified engineering runs. | Stage 10 Calibrated Engineering |
| **Operational alarm thresholds** | Illustrative Baseline | **SYNTHETIC BASELINE:** Current thresholds are clearly labelled synthetic demonstration values. | Physical Test Stand Commissioning |
| **Calculation method approver** | Sourced Formulas | **TECHNICAL BASELINE:** Formulas derived from Roark's Formulas for Stress and Strain; verified with G1–G5 validity gates. | Formal Engineering Release |

---

## 3. Project Risk Register & Active Mitigations

| Risk ID | Category | Risk Description | Severity | Likelihood | Mitigation Strategy |
| :---: | :--- | :--- | :---: | :---: | :--- |
| **RSK-001** | **Safety** | Accidental actuation or safety control introduced into code or API. | **CRITICAL** | None | Enforce read-only `AcquisitionAdapter` protocol; zero output API methods; automated negative test scans in CI suite (`test_safety_boundary.py`). |
| **RSK-002** | **Integrity** | Database lock or slow disk write causes high-rate telemetry loss. | **HIGH** | Low | Pipeline queue decoupling with bounded capacity (50,000 chunks); SQLite WAL mode; durable `QUEUE_OVERFLOW_LOSS` events if queue exceeds threshold. |
| **RSK-003** | **Traceability**| Modifying calibration or filter alters raw historical measurements. | **HIGH** | Low | Database triggers `prevent_raw_update` and `prevent_raw_delete` raise SQLite errors on any modification attempt; derived data stored separately. |
| **RSK-004** | **Usability** | Sensor dropout or stale signal presented as live telemetry. | **MEDIUM** | Low | Configurable `STALE_DROPOUT` timeout watchdog; channels not receiving samples within timeout are visibly flagged `STALE` and plots paused. |
| **RSK-005** | **Environment**| Future native library or wheel incompatibility under Python 3.15. | **MEDIUM** | Low | Verified dry-run installations for all stage packages; documented 1-click fallback policy to Python 3.12 LTS. |
