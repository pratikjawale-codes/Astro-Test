# ASTRA-TEST — Open Decisions & Risk Register

**Document ID:** DR-ASTRA-001  
**Version:** 1.0.0-DRAFT  
**Status:** DRAFT FOR APPROVAL (Stage 0 Deliverable)  
**Date:** 18 November 2026  
**Author:** Lead Software & Systems Engineer (Coding Agent)  
**Governance Authority:** Blueprint Section 16, 21, 33; Python-First Addendum Section 8

---

## 1. Open Engineering Decisions Register (Strictly Unresolved — Do Not Guess)

Per Section 21 and Section 33 of the ASTRA-TEST Blueprint, the following engineering parameters cannot be filled with guessed or invented values. They are strictly recorded as **OPEN** until supported by an authorised specification or measured physical test bench data.

| Decision ID | Item / Parameter | Current Status | Required Evidence Before Setting | Release 1 Prototype Handling |
| :---: | :--- | :---: | :--- | :--- |
| **OD-001** | Physical DAQ hardware model & manufacturer | **OPEN / DEFERRED** | Exact instrument/DAQ model (e.g. NI PXIe, Advantech, Keysight) and official vendor C/Python SDK documentation. | Deferred to future post-MVP milestone. Simulator and CSV replay used exclusively. |
| **OD-002** | Physical interface & OS device driver | **OPEN / DEFERRED** | Specific PCI/PCIe/PXI/VXI/LXI/Ethernet interface specifications and Windows kernel driver availability. | Isolate all acquisition behind `BaseAcquisitionSource` abstract interface. |
| **OD-003** | Real sensor types, ranges & pin mapping | **OPEN / CANNOT CONFIRM** | Authorised facility sensor map, transducer datasheets, and physical harness connection tables. | Use 4 illustrative synthetic channels (`CH-001` to `CH-004`), explicitly labelled `SYNTHETIC`. |
| **OD-004** | Calibration curves & polynomial coefficients | **OPEN / CANNOT CONFIRM** | Traceable calibration certificates, uncertainty budgets, and valid calibration dates. | Use linear baseline ($y = 1.0x + 0.0$) tagged `CAL-SYNTH-V1.0`. Never fabricate coefficients. |
| **OD-005** | Production sampling rates & anti-aliasing | **OPEN / CANNOT CONFIRM** | Signal bandwidth requirements, physical sensor dynamic response, and analogue hardware filter specifications. | Use illustrative rates (10 Hz to 500 Hz) for software load testing only. |
| **OD-006** | Real propulsion operational alarm thresholds | **OPEN / CANNOT CONFIRM** | Approved propulsion engineering limits, redlines, and system operating procedures. | Use clearly labelled synthetic demonstration thresholds. Alarms are advisory only. |
| **OD-007** | Target PC hardware benchmark & throughput SLA | **APPROVED / RESOLVED** | Empirical automated benchmark evidence in `test_high_throughput_storage_sla_benchmark`: asserts throughput > 1,000 samples/sec, per-batch transaction write latency < 25.0 ms (both mean and Nearest-Rank P95), and heap memory < 50 MB; operational targets (<15% CPU, <250MB RSS) documented in `docs/DEMO_RUNBOOK.md`. | Stage 10 hardening benchmark verified: exceeds 400 samples/sec NFR-002 SLA by > 250% with zero UI blocking. |
| **OD-008** | Multi-user roles & security authentication | **OPEN / DEFERRED** | Approved security policy, operator authorization matrix, and network environment constraints. | Single-operator local desktop application for Release 1. Role-based access deferred. |
| **OD-009** | Windows packaging & distribution | **APPROVED / RESOLVED** | Target workstation deployment requirements and execution policies verified. | Python virtual environment standard execution; PyInstaller standalone `--onedir` specification documented in `docs/DEMO_RUNBOOK.md`. |
| **OD-010** | **Total Project Budget & Licensing** | **APPROVED / BINDING** | Project Owner instruction: 100% Free & Open-Source ($0 total spend). | Use strictly free, open-source libraries (LGPLv3/MIT/BSD/Apache 2.0). Zero paid APIs, zero cloud subscriptions, zero commercial licenses. Local PC execution only. |

---

## 2. Project Risk Register & Mitigations

| Risk ID | Category | Risk Description | Severity | Likelihood | Mitigation Strategy |
| :---: | :--- | :--- | :---: | :---: | :--- |
| **RSK-001** | **Safety** | User or reviewer mistakes advisory alarms for automated safety interlocks or engine shutdown controls. | **CRITICAL** | Low | Prominent UI banners, report headers, and code documentation clearly state: `ADVISORY MONITORING ONLY — NO ACTUATION OR SAFETY INTERLOCK AUTHORITY`. |
| **RSK-002** | **Integrity** | High-rate telemetry ingestion locks SQLite database, causing sample loss or GUI freezing. | **HIGH** | Medium | Multi-threaded pipeline with thread-safe queues. SQLite WAL mode (`PRAGMA journal_mode=WAL;`) enabled with batch commits (50–100 samples per transaction). |
| **RSK-003** | **Accuracy** | Digital filtering or unit conversion alters historical raw data, destroying traceability. | **HIGH** | Low | Architectural immutability. Raw records are written append-only to `measurements_raw`. Converted/filtered data is written exclusively to `measurements_derived`. |
| **RSK-004** | **Usability** | Stale telemetry displayed as active when simulator or source connection drops. | **MEDIUM** | Medium | Explicit `STALE_DROPOUT` timeout watchdog. Channels not receiving samples within $T_{\text{timeout}}$ are immediately flagged `STALE` and visual plots pause live rendering. |
| **RSK-005** | **Environment** | Python version or dependency conflict (e.g. PySide6 or pyqtgraph binary wheels on newer Python versions). | **MEDIUM** | Medium | Use `uv` with pinned, tested Python (3.11/3.12 recommended) and capture exact resolved versions in lockfile. Verify headless imports via automated smoke tests. |
| **RSK-006** | **Scope Creep** | Attempting to introduce web microservices, external message brokers, or distributed databases prematurely. | **LOW** | Low | Strict adherence to Section 4 of Master Operating Instructions: No cloud, no brokers, no separate servers for Release 1. |
