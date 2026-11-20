# ASTRA-TEST — Open Decisions & Risk Register

**Document ID:** DR-ASTRA-001  
**Version:** 1.0.0-APPROVED  
**Status:** CONFIRMED & APPROVED (Stage 0 Approved by Project Owner)  
**Date:** 18 November 2026  
**Author:** Lead Software & Systems Engineer (Coding Agent)  
**Governance Authority:** ASTRA-TEST Technical Decision Baseline

---

## 1. Open Engineering Decisions Register (Strictly Unresolved — Do Not Guess)

Per project engineering standards, the following engineering parameters cannot be filled with guessed or invented values. They are strictly recorded as **OPEN** until supported by an authorised specification or measured physical test bench data.

| Decision ID | Item / Parameter | Current Status | Required Evidence Before Setting | Release 1 Prototype Handling |
| :---: | :--- | :---: | :--- | :--- |
| **OD-001** | Physical DAQ hardware model & manufacturer | **APPROVED (Option A)** | Project Owner instruction: Option A approved. Vendor hardware procurement deferred to future hardware bench phase. | Deterministic synthetic simulator and CSV replay source used exclusively for Release 1. |
| **OD-002** | Physical interface & OS device driver | **APPROVED (Option A+B)** | Project Owner instruction: Option A+B approved. Abstract DAQ interface isolating simulation and CSV playback. | Isolate all acquisition behind `BaseAcquisitionSource` abstract interface. Physical kernel drivers blocked. |
| **OD-003** | Real sensor types, ranges & pin mapping | **APPROVED (Recommended)** | Project Owner instruction: Recommended approved. 4 synthetic channels with honest physical ranges. | Use 4 illustrative synthetic channels (`CH-001` to `CH-004`), explicitly labelled `SYNTHETIC — NOT ASTROBASE DATA`. |
| **OD-004** | Calibration curves & polynomial coefficients | **APPROVED** | Project Owner instruction: Approved. Traceable calibration certificates blocked pending physical sensors. | Use linear baseline ($y = 1.0x + 0.0$) tagged `CAL-SYNTH-V1.0`. Never fabricate coefficients. |
| **OD-005** | Production sampling rates & anti-aliasing | **APPROVED** | Project Owner instruction: Approved. Illustrative rates for software performance benchmarking. | Use illustrative rates (10 Hz to 500 Hz) for software load and ring buffer throughput testing. |
| **OD-006** | Real propulsion operational alarm thresholds | **APPROVED & PROCEED** | Project Owner instruction: Approved and proceed. Strict passive monitoring separation confirmed. | Use clearly labelled synthetic demonstration thresholds. Alarms are advisory only with zero actuator authority. |
| **OD-007** | Target PC hardware benchmark & throughput SLA | **APPROVED / RESOLVED** | Empirical automated benchmark evidence in `test_high_throughput_storage_sla_benchmark`: asserts throughput > 1,000 samples/sec, per-batch transaction write latency < 25.0 ms (both mean and Nearest-Rank P95), and heap memory < 50 MB; operational targets (<15% CPU, <250MB RSS) documented in `docs/DEMO_RUNBOOK.md`. | Stage 10 hardening benchmark verified: exceeds 400 samples/sec NFR-002 SLA by > 250% with zero UI blocking. |
| **OD-008** | Multi-user roles & security authentication | **APPROVED (Deferred)** | Project Owner instruction: Single-operator local desktop deployment for Release 1 prototype. | Single-operator local desktop application for Release 1. Role-based access deferred to future release. |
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
