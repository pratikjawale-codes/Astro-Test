# ASTRA-TEST v1.0.0 — Official Release Notes

**Release Date:** 22 November 2026  
**Release Tag:** `v1.0.0-release`  
**Governing Document:** `ASTRA_TEST_Development_Ready_Master_Specification_v2.0.pdf`  
**Target Platform:** Windows 11 x64 (Python 3.11/3.12/3.15, Qt 6.12 / PySide6 6.12)  
**Distribution:** Standalone Wheel (`dist/astra_test-0.1.0-py3-none-any.whl`) & FOSS Source Repository  

---

## 1. Release Highlights

ASTRA-TEST v1.0.0 is the first production-hardened engineering release of the Python-first Data Acquisition (DAQ), real-time monitoring, signal processing, and technical reporting platform. Engineered specifically for rocket engine test stands, high-pressure fluid networks, and structural test bays, ASTRA-TEST provides reliable acquisition with zero proprietary licensing costs.

### Key Capabilities

1. **Non-Negotiable Safety Architecture (`REQ-SAFE-001`, `REQ-SAFE-002`):**
   - Strictly read-only acquisition architecture; zero actuator, valve, relay, or motor control endpoints.
   - Non-controlling operational sequencer for rocket test stand checklists.
   - All machine learning and alarm outputs are strictly advisory.

2. **Hardware Integration & TEDS Maturity (Stages 9 & 10):**
   - Read-only driver adapter for National Instruments CompactDAQ chassis (cDAQ-9177, cDAQ-9187, cDAQ-9189 TSN) and C Series modules (NI 9205, NI 9213, NI 9237, NI 9216/9217, NI 9234).
   - IEEE 1451.4 TEDS (Transducer Electronic Data Sheet) binary parsing and virtual TEDS file interchange.
   - Hardware-in-the-loop and software timing drift monitoring across clock domains.

3. **High-Integrity Persistence & Crash Recovery (Stage 4):**
   - SQLite Write-Ahead Logging (WAL) with strict append-only raw measurement triggers.
   - Durable run manifests with SHA-256 cryptographic digests.
   - Automatic crash recovery journals restoring interrupted runs on startup.

4. **Deterministic Trigger Engine (Stage 5):**
   - High-speed circular ring buffer providing zero-loss pre-trigger and post-trigger capture.
   - Level, edge, window, and derivative trigger conditions.

5. **Advanced File Interoperability (Stage 6):**
   - Bidirectional interchange for ASAM MDF4 (via `asammdf`) and Apache Parquet (via `pyarrow`).
   - Detailed `InterchangeLossReport` documenting any unmapped metadata fields.

6. **DSP & Engineering Calculation Validity (Stage 7):**
   - Butterworth IIR filtering, Welch Power Spectral Density (PSD), and FFT moments validated against SciPy golden reference vectors.
   - Thin-wall cylinder hoop/axial stress and thermal expansion calculations with physical validity gates (G1-G5).

7. **Configurable Modular Workspace UI (Stage 8):**
   - 12-widget customizable dockable grid with JSON configuration import/export and corrupt layout recovery.

8. **Deterministic Technical Reporting (Stage 11):**
   - Publication-quality PDF technical reports compiled via ReportLab.
   - 100% deterministic report rebuild engine reproducing identical PDFs from archived manifests and timestamps.
   - Engineering review sign-off service with cryptographic SHA-256 evidence digests.

9. **Transparent Advisory AI & Historian Governance (Stage 12):**
   - NIST/Mitchell-compliant machine-readable Model Cards and cryptographic Data Lineage records.
   - Zero run-level sample leakage enforcement.
   - Operating points sensitivity curve (false-alarm vs recall trade-offs) and class imbalance reporting.
   - Strict Prognostics / Remaining Useful Life (RUL) safety gate blocking unvalidated failure assertions.

10. **Release Hardening & Security (Stage 13):**
    - CycloneDX v1.5 JSON SBOM (`docs/sbom_cyclonedx.json`) auditing all 65 dependencies.
    - Verified offline installation reproducibility.
    - Official signed release scorecard and explicit residual limitations register.

---

## 2. Upgrade & Migration Guide

* **Database Schema:** v1.0.0 operates on SQLite schema version `1.10.0`. Previous databases (v1.0.0 through v1.9.0) automatically migrate on startup via `DatabaseManager`.
* **Python Runtime:** Python 3.12 LTS is recommended; verified compatible with Python 3.11 and 3.15.2.
* **National Instruments Hardware:** Requires NI-DAQmx Runtime 21.0 or newer if physical cDAQ chassis are connected.
