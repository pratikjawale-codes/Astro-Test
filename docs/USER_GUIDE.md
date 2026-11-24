# ASTRO-TEST — Operational User Guide & Runbook

**Document ID:** DOC-USER-001  
**Version:** 1.0.0-RELEASE  
**Date:** 22 November 2026  
**Governing Specification:** `ASTRO_TEST_Development_Ready_Master_Specification_v2.0.pdf`  

---

## 1. Quick Start & Launch

### 1.1 Installation & Startup
ASTRO-TEST requires Windows 11 x64 and Python 3.11+.

```powershell
# Option A: Run directly in workspace via uv
uv run python main.py

# Option B: Run via console script
uv run astro-test

# Option C: Non-GUI smoke test launch
uv run python main.py --test-launch
```

### 1.2 User Interface Navigation
The desktop application features 11 formal views accessible from the primary sidebar:
1. **Home Dashboard:** Quick test launch, active run status, disk usage, and health counters.
2. **Operations Overview:** High-level supervisory display of active test campaigns and alerts.
3. **Live Monitoring:** Real-time 30 Hz PyQtGraph multi-channel stripcharts with auto-clipping.
4. **Acquisition Setup:** Channel configuration, sample rates, adapter selection, and synthetic fault injection.
5. **Sensor Registry:** Sensor metadata, calibration certificates, valid date auditing, and TEDS imports.
6. **Material Registry:** High-temperature aerospace alloys (Inconel 718, SS 316L, etc.) and temperature curves.
7. **Signal Analysis:** Offline moments, FFT spectrum, Welch PSD, and cross-channel correlation.
8. **Run Comparison:** Side-by-side multi-run waveform overlay and mathematical delta diagnostics.
9. **ML Advisory:** Model Cards, Data Lineage, held-out anomaly detection, and the Section 15 RUL Gate.
10. **Reports & Exports:** Technical PDF generation, deterministic report rebuilds, and CSV/MDF4/Parquet exports.
11. **Test Runs & Workflows:** Test run configuration, history, operational checklists, and peer review sign-offs.

---

## 2. Core Operational Workflows

### 2.1 Starting a New Test Run
1. Navigate to **Test Runs & Workflows** -> **Run Configuration & History**.
2. Enter the **Test Run Name**, **Operator Name**, and select a **Random Seed** (for reproducible simulator runs).
3. Click **INITIALIZE TEST RUN**. The run transition to `RUNNING` state, and raw append-only telemetry streams to SQLite WAL.
4. To finish, click **COMPLETE RUN**. A cryptographic run manifest is computed and persisted.

### 2.2 Operational Workflows & Sequencer
1. Navigate to **Test Runs & Workflows** -> **Operational Workflows & Sequencer**.
2. Advance through the 8-step propulsion checklist:
   - Step 1: Sensor Metrology & Calibration Audit
   - Step 2: Timebase & Clock Domain Verification
   - Step 3: Mechanical & Fluid Checklist
   - Step 4: Acquisition Pipeline Verification
   - Step 5: Data Quality Verification
   - Step 6: Test Stand Hot-Fire Active Monitoring
   - Step 7: Post-Test Nitrogen Purge Inspection
   - Step 8: Engineering Review Sign-Off
3. Each step records an immutable audit log entry.
4. Note: Sequencer is **strictly non-controlling**. All physical commands must be executed manually on external hardware.

### 2.3 Generating & Rebuilding Technical Reports
1. Navigate to **Reports & Exports**.
2. Select the completed Run ID, choose a template (Comprehensive Technical Report), and click **GENERATE PDF REPORT**.
3. To verify report reproducibility: Click **Rebuild & Verify** in the Report History table. The rebuild engine compiles the PDF using archived generation timestamps and validates the SHA-256 hash against the database manifest.

### 2.4 Machine Learning & Historian Lineage
1. Navigate to **ML Advisory**.
2. **Tab 1 (Advisory Anomaly Detection):** Select the Target Evaluation Run and a distinct Held-Out Baseline Run. Choose an algorithm (Isolation Forest or Statistical Z-Score) and click **EXECUTE ADVISORY EVALUATION**.
3. **Tab 2 (Model Card & Data Lineage):** Inspect the generated Model Card (intended use, out-of-scope restrictions, limitations) and Data Lineage record. View the operating point trade-off curve across sensitivity levels. Export as JSON if desired.
4. **Tab 3 (Prognostics / RUL Gate):** Review the Section 15 safety gate blocking unvalidated Remaining Useful Life models. Click **TEST PROGNOSTICS INVOCATION** to verify runtime rejection.

### 2.5 Crash Recovery Procedures
If the host workstation experiences unexpected power loss or process termination:
1. Re-launch ASTRO-TEST: `astro-test` (or `python main.py`)
2. `CrashRecoveryService` executes automatically during startup.
3. Interrupted runs are detected from SQLite WAL, marked as `ABORTED`, and durable recovery journals are written.
4. All telemetry persisted up to the last transaction commit is 100% preserved.

### 2.6 External DAQ Ingestion & Test Stand Aliasing
1. Navigate to **Acquisition Setup** (`Ctrl+3`).
2. Under **CSV Telemetry Replay & Ingestion**:
   - Click **Browse** and select any external CSV recording up to **500 MB** and **1,000,000 rows**.
   - Select the test stand in the **Alias Profile** dropdown (e.g. `EVEREST_BAY_3_HOTFIRE`).
   - Click **Inspect CSV**: Review the SHA-256 hash, verified row count, and any Advisory Warnings (Synthetic Clock Reconstruction or Nyquist Acoustic Limits).
3. Click **Activate CSV Replay Source** to configure the coordinator for live playback.
4. For ultra-high-rate telemetry ($10\text{ kHz}$ to $100\text{ kHz}$), use the **Min-Max Envelope Decimator** (`envelope_decimator.py`) to guarantee 100% peak capture of acoustic shockwaves and water-hammer spikes.
5. Refer to `reports/ASTRO_TEST_Engineers_Operational_Manual_and_Technical_Specifications.pdf` (SOP-ASTRO-001) for detailed test stand operating procedures.
