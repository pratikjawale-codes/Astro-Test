# ASTRA-TEST — Demonstration Runbook & Operational Verification Manual
**Document Version:** 1.0.0 (Production Deliverable)  
**System Classification:** PASSIVE TELEMETRY MONITORING & ADVISORY DIAGNOSTICS  
**Date:** 18 November 2026  
**Author:** Lead Software & Systems Engineer (Pratik Jawale)  

---

> [!CAUTION]
> **SAFETY & METROLOGICAL SEPARATION BOUNDARY**  
> **INDEPENDENT PROTOTYPE • SYNTHETIC DATA FIRST • ADVISORY MONITORING ONLY • NO ENGINE CONTROL / SHUTDOWN AUTHORITY**  
> ASTRA-TEST is strictly an advisory telemetry visualization, signal analysis, and engineering reporting suite. It possesses **zero** actuation authority, **zero** abort commanding authority, and **zero** physical test-stand control interfaces. All telemetry evaluated in this runbook is generated via deterministic synthetic models.

---

## 1. System Overview & Technology Stack

ASTRA-TEST is an enterprise-grade desktop DAQ telemetry suite engineered with a 100% Free & Open-Source ($0 FOSS) budget:
- **GUI & Visualization:** PySide6 (Qt 6.8+) + pyqtgraph (OpenGL/Qt-accelerated streaming plots).
- **Core Runtime:** Python 3.11+ / 3.12+ / 3.15+ (strictly verified on Python 3.15.2 AMD64).
- **Database Engine:** SQLite 3 in Write-Ahead Logging (`WAL`) mode with strict `PRAGMA foreign_keys = ON` and append-only database triggers.
- **Digital Signal Processing:** NumPy, SciPy (FFT amplitude spectrum, Welch PSD periodograms, Pearson correlation).
- **Machine Learning:** Scikit-Learn (Isolation Forest multivariate anomaly detection, rolling statistical Z-Score).
- **Reporting & Export:** ReportLab publication-ready vector PDF generator + standardized CSV archive bundles.
- **Verification Harness:** Pytest + Pytest-Qt (219+ automated unit, integration, and responsiveness tests).

---

## 2. Pre-Flight Setup & Environment Verification

### Step 2.1: Clone and Install Dependencies
From the root of the project directory (`AstroBase`):
```bash
# Optional: create virtual environment
python -m venv .venv
# Activate environment (Windows PowerShell)
.venv\Scripts\Activate.ps1

# Install all production & testing dependencies
pip install -r requirements.txt
```

### Step 2.2: Automated Health Check (Smoke Launch)
Verify that all subsystems, database schemas, and Qt display hooks initialize cleanly:
```bash
python main.py --test-launch
```
*Expected Output:*
```text
[INFO] ASTRA-TEST logging initialized at level INFO.
[INFO] Database schema v1.6.0 initialized for: data/astra_telemetry.db
[INFO] StorageWorker thread started.
[INFO] MainWindow initialized successfully.
[INFO] Test launch completed successfully.
```

### Step 2.3: Execute Full Automated Test Suite
Confirm that all 244 unit and integration tests pass with zero warning tolerance:
```bash
pytest -W error::UserWarning -W error::DeprecationWarning
```
*Expected Outcome:* `244 passed` in ~50-65 seconds (all tests pass, 0 warnings, 0 failures).

---

## 3. Step-by-Step Operator Demonstration Walkthrough

### Step 3.1: Launch the Desktop Application
Start the interactive Qt desktop application using any of the available entry points:
```bash
python main.py
# Alternatively:
python app.py
# Or if installed as a package:
astra-test
```
The application opens displaying the persistent top safety banner:
`INDEPENDENT PROTOTYPE • SYNTHETIC DATA FIRST • ADVISORY MONITORING ONLY • NO ENGINE CONTROL / SHUTDOWN AUTHORITY`

---

### Step 3.2: Review Acquisition Setup & Transducer Topology (View 02)
1. Click **`02. Acquisition Setup`** in the left sidebar.
2. Review the configured telemetry channels:
   - **`CH-001` (PT-SYNTH-01):** Chamber Pressure (0.0 to 10,000.0 kPa, 100 Hz).
   - **`CH-002` (TC-SYNTH-02):** Feedline Temperature (-200.0 to +300.0 °C, 10 Hz).
   - **`CH-003` (ACC-SYNTH-03):** Turbopump Vibration (-500.0 to +500.0 m/s², 500 Hz).
   - **`CH-004` (FM-SYNTH-04):** Propellant Flow Rate (0.0 to 500.0 L/min, 50 Hz).
3. Confirm source adapter: `DeterministicSimulatorAdapter` with bit-exact seed reproducibility and fault injection capabilities.

---

### Step 3.3: Configure and Start a Deterministic Test Run (View 03)
1. Navigate to **`03. Test Runs`**.
2. Under **Create New Test Run**:
   - **Run Name:** `Everest-FFSC Hot-Fire Demo 01`
   - **Operator:** `Lead Propulsion Engineer`
   - **Random Seed:** `42` (guarantees bit-exact identical pseudorandom noise across test replays).
3. Click **START NEW TEST RUN**.
4. The system automatically registers channels, seeds SQLite tables, transitions the run state to `RUNNING`, and switches automatically to **`01. Operations Overview`**.

---

### Step 3.4: Real-Time Operations & Live Telemetry Monitoring (Views 01 & 04)
1. In **`01. Operations Overview`**:
   - Observe the 4 live telemetry cards displaying current engineering values, raw voltages, and sampling rates.
   - Note the **`QUALITY: 100.0% NOMINAL`** badge and running sample counter.
2. Click **`04. Live Monitoring`**:
   - Observe high-performance 4-channel pyqtgraph plots streaming at up to 100 Hz without UI stutter.
   - Use the **Time Window** selector to toggle between `5s`, `10s`, `30s`, and `60s` rolling views.
   - Click **PAUSE STREAM** to freeze plots for immediate visual inspection; observe that background SQLite batch writes continue uninterrupted.
   - Click **RESUME STREAM** to re-synchronize the rolling viewport.

---

### Step 3.5: Advisory Alarm Management & 4-Stage Lifecycle (View 05)
When a channel exceeds an operational threshold (e.g. chamber pressure > 5,500 kPa):
1. Observe the status bar warning badge: `ADVISORY ALARMS: 1 ACTIVE (1 CRIT, 0 WARN)`.
2. Navigate to **`05. Alarm & Event Centre`**.
3. Locate the active alarm in the **Active & Unacknowledged Alarms** table:
   - State: **`ACTIVE`** (flashing amber/red).
4. Click **ACKNOWLEDGE ALARM**:
   - State transitions to **`ACKNOWLEDGED`**; records operator ID and timestamp in SQLite.
5. Once the transient condition normalizes below the hysteresis threshold:
   - State transitions to **`CLEARED`**.
6. Select the cleared alarm, enter engineering review notes (*"Transient chamber spike observed during throttle transition; verified within structural margins"*), and click **SUBMIT REVIEW**:
   - State transitions to **`REVIEWED`** (final closed state).
   - An immutable audit trail entry is logged.

---

### Step 3.6: Record Operational Phase Markers & Annotations (View 03 / REQ-RUN-003)
1. Navigate to **`03. Test Runs`**.
2. Select the currently active run in the archive table.
3. In the **Run Phase Markers & Operator Annotations** panel:
   - Select marker: `PHASE_MARKER: Chilldown Start`, enter note *"LOX chilldown initiated"*, and click **ATTACH ANNOTATION**.
   - Select marker: `PHASE_MARKER: Mainstage Ignition`, enter note *"Igniter ignition verified"*, and click **ATTACH ANNOTATION**.
   - Select marker: `PHASE_MARKER: Mainstage Cutoff`, enter note *"Nominal scheduled shutdown"*, and click **ATTACH ANNOTATION**.
4. Confirm annotations are immediately visible in the run table with precise relative time ($t_{\text{rel}}$) stamps.

---

### Step 3.7: Stop the Run & Perform Digital Signal Processing (View 07)
1. Return to **`01. Operations Overview`** and click **STOP RUN**. The status bar updates to `RUN: COMPLETED`.
2. Navigate to **`07. Run Analysis`**.
3. Select your test run from the dropdown and ensure channel **`CH-001`** is selected.
4. Under **Signal Analysis & DSP Parameters**:
   - Window: `hann`
   - Segment Length ($N_{\text{perseg}}$): `256`
   - Overlap: `50%`
5. Click **RUN COMPLETE SIGNAL ANALYSIS**:
   - The analysis executes on a dedicated background worker thread (`AnalysisWorker`), leaving the UI 100% responsive.
   - Review Summary Statistics: Mean, Variance, Std Dev, RMS, Peak-to-Peak, Regression Slope, Median, MAD.
   - Inspect the **FFT Amplitude Spectrum** plot displaying dominant frequency components.
   - Inspect the **Welch Power Spectral Density (PSD)** periodogram plot.
   - Review the **Pairwise Cross-Channel Pearson Correlation** matrix.

---

### Step 3.8: Execute Exploratory Machine Learning Anomaly Detection (View 07 / REQ-ML-001)
1. In **`07. Run Analysis`**, switch to the **`Exploratory ML Anomaly Detection`** tab.
2. Review the mandatory amber disclaimer:
   *`ADVISORY EXPLORATORY DETECTION ONLY • NO CONTROL AUTHORITY • NO SHUTDOWN AUTHORITY`*
3. **Select Baseline Run**:
   - Choose a distinct clean synthetic baseline run (e.g. `RUN-BASELINE-01`).
   - The badge dynamically updates to: **`DISTINCT RUN — HELD-OUT ELIGIBLE`**.
   *(Note: Selecting the target evaluation run itself dynamically downgrades the mode to `(EXPLORATORY ONLY — NO HELD-OUT CLAIM)`).*
4. Select Model: **`Isolation Forest`** or **`Statistical Rolling Z-Score`**.
5. Click **EXECUTE ML EVALUATION**:
   - Evaluation metrics populate: Precision, Recall, F1-Score, Detection Delay, False Alarm Rate per 1,000 samples.
   - If evaluated against a distinct clean baseline with explicit fault-injected ground truth:
     Banner displays **`HELD-OUT ACCEPTANCE GATE: SATISFIED`** (in green).
   - If evaluated on a clean run with zero faults:
     Banner displays **`HELD-OUT ACCEPTANCE GATE: NOT SATISFIED (NO FAULTS INJECTED)`**.
   - If evaluated against proxy quality flags:
     Banner displays **`HELD-OUT ACCEPTANCE GATE: NOT SATISFIED (PROXY QUALITY FLAGS)`**.
   - Results are automatically archived to the SQLite `ml_evaluations` table.

---

### Step 3.9: Generate Publication-Ready PDF Engineering Report (View 08)
1. Navigate to **`08. Reports & Export`**.
2. Select your completed run from the dropdown.
3. Configure Report Sections:
   - `[X] Active Alarm Rules Snapshot (Historical Provenance)`
   - `[X] Data Quality & Completeness Summary (Dropouts, Duplicates, Out-of-order)`
   - `[X] Signal Summary Statistics`
   - `[X] Event Lifecycle History (Active Duration vs Trigger Persistence)`
   - `[X] High-Resolution Trend Plots`
   - `[X] Exploratory ML Anomaly Detection Summary`
4. Click **GENERATE PDF ENGINEERING REPORT**:
   - ReportLab generates a multi-page vector PDF in the background.
   - Review the generated PDF: contains full title header, cryptographic SHA-256 manifest hash, metadata tables, active alarm snapshots, and embedded figures.
5. Click **EXPORT CSV BUNDLE**:
   - Generates a timestamped zip bundle containing 100% field-by-field reproductions of `measurements_raw.csv`, `measurements_derived.csv`, `events.csv`, `run_annotations.csv`, `audit_log.csv`, `ml_evaluations.csv`, and `manifest.json`.

---

### Step 3.10: Inspect Immutable System Audit Trail (View 09)
1. Navigate to **`09. Administration & Audit`**.
2. Click **REFRESH AUDIT**:
   - View the chronological ledger of all actions: `RUN_START`, `RUN_STOP`, `ALARM_ACK`, `ADD_ANNOTATION`, `CONFIG_CHANGE`, `REPORT_GEN`.
3. Test the **Actor** and **Action** filter dropdowns to isolate specific operator actions.
4. Review the **System Diagnostics** cards confirming:
   - Journal Mode: `WAL (Write-Ahead Logging)`
   - Foreign Keys: `STRICT / ENFORCED`
   - Zero Proprietary DAQ Licenses: `$0 FOSS Architecture (LGPLv3)`

---

## 4. System Failure Recovery & Resilience Verification

| Scenario | Injected Failure | Recovery Mechanism | Acceptance Verification |
| :--- | :--- | :--- | :--- |
| **Abrupt Power Drop / Hard Crash** | Subprocess terminated via `proc.kill()` (SIGKILL/TerminateProcess) during active uncommitted WAL activity. | SQLite WAL auto-recovery on restart. | Reopening executes clean recovery; `PRAGMA integrity_check` returns `"ok"`; all 500 acknowledged commits intact; uncommitted writes rolled back; database fully writable post-recovery (tested in `test_sqlite_crash_resilience_and_wal_integrity`). |
| **Tamper Attempt** | Direct SQL `DELETE` or `UPDATE` executed on `measurements_raw`. | SQLite append-only triggers. | Query aborts with `IMMUTABILITY ERROR: Deletion/Modification of raw measurement records is prohibited.` |
| **Telemetry Burst** | Ingestion queue bombarded with 3,000 samples exceeding primary queue size. | Secondary `deque` overflow buffer. | Absorbs burst without dropping samples; 100% persisted to disk; `write_errors == 0`. |
| **Malformed Data** | Stream receives `NaN`, `+Inf`, `-Inf`, or out-of-order sequence numbers. | `ValidationEngine` bitmask tagging. | Flagged with `QualityStatus.NON_FINITE` or `OUT_OF_RANGE`; zero pipeline crashes. |
| **GUI Thread Contention** | Heavy FFT/PSD analysis and PDF generation executed concurrently with streaming. | Dedicated `QThread` and `threading.Thread` isolation. | UI remains 100% responsive (60 FPS); plots never freeze; zero Qt event loop lockups. |

---

## 5. Hardware Benchmark & Open Decision Resolutions

### OD-007: Target PC Hardware Benchmark & Throughput SLA

#### Empirical Automated Benchmark Evidence
- **Test Procedure:** Automated test `test_high_throughput_storage_sla_benchmark` in [`tests/integration/test_crash_recovery_resilience.py`](file:///d:/AAPratik/AstroBase/tests/integration/test_crash_recovery_resilience.py).
- **Reproduction Command:**
  ```bash
  pytest tests/integration/test_crash_recovery_resilience.py -k test_high_throughput_storage_sla_benchmark -v
  ```
- **Test Condition:** 4,000 measurement records across 4 channels enqueued in 40 consecutive 100-sample batches to `StorageWorker` with live SQLite WAL disk commits.
- **Measured Metrics (Automated Test SLA Criteria):**
  - **Sustained Batch Persistence Throughput:** Asserted $> 1,000\text{ samples/sec}$ (exceeding the $400\text{ samples/sec}$ NFR-002 SLA by $> 250\%$).
  - **Measured Per-Batch Write Latency (Instrumentation via `worker.batch_latencies_ms`):**
    - Mean Transaction Latency: Asserted $< 25.0\text{ ms}$ per 100-sample commit.
    - P95 Transaction Latency: Asserted $< 25.0\text{ ms}$ per 100-sample commit (Nearest-Rank percentile).
  - **Measured Ingestion Heap Memory:** Peak allocation asserted $< 50\text{ MB}$ measured via Python `tracemalloc`.
  - **ACID Commitment Verification:** 100% of 4,000 records queried and verified post-flush with 0 write errors.

#### Workstation Operational SLA Targets (Continuous Multi-Hour Run Targets)
- **Host CPU Utilization Target:** $< 15\%$ on modern 4-core workstation during combined live streaming, pyqtgraph plotting, and SQLite WAL batch writes.
- **Host Working Set Memory Target:** Stable at $< 250\text{ MB}$ RSS across multi-hour continuous execution.
- **Decision Status:** **APPROVED & CLOSED**.

### OD-009: Windows Packaging & Distribution
- **Evaluation:** ASTRA-TEST runs reliably from virtual environment source (`python main.py`). For standalone deployment without Python installed, standard PyInstaller packaging is supported:
  ```bash
  pyinstaller --noconfirm --onedir --windowed --add-data "src/astra_test;astra_test" main.py
  ```
- **Decision Status:** **APPROVED & CLOSED**.
