# ASTRA-TEST — Software Requirements Specification (SRS)

**Document ID:** SRS-ASTRA-001  
**Version:** 1.0.0-DRAFT  
**Status:** DRAFT FOR APPROVAL (Stage 0 Deliverable)  
**Date:** 18 November 2026  
**Author:** Lead Software & Systems Engineer (Coding Agent)  
**Project Owner:** Pratik Jawale  
**Governance Authority:** ASTRA-TEST Complete Development Blueprint & Python-First Addendum (18 Nov 2026)

---

## 1. Document Control & Scope Notice

### 1.1 Purpose
This document defines the complete functional, non-functional, data integrity, and safety requirements for **ASTRA-TEST**, an independent engineering research and portfolio prototype desktop application. ASTRA-TEST demonstrates the end-to-end engineering test-data acquisition, validation, live telemetry monitoring, deterministic event management, signal diagnostics, auditable data persistence, and technical reporting lifecycle.

### 1.2 Independent Prototype & Public Context Boundary
* **Independent Work**: ASTRA-TEST is an independent research prototype developed solely for educational and portfolio demonstration purposes. It is **not** an Astrobase Space Technologies internal deliverable, has not been commissioned or endorsed by Astrobase, and does not use any proprietary company data, internal sensor maps, or internal test procedures.
* **Public Role Relevance**: Company statements, rocket propulsion descriptions (e.g., the EVEREST LOX-methane full-flow staged combustion engine), and Automated Test Equipment (ATE) / Data Acquisition (DAQ) engineering duties mentioned in project background documents are drawn strictly from publicly accessible recruitment listings and company announcements. They serve as career-relevance context only.
* **Precedence of Implementation Addendum**: Per the project control rules, the **Python-First Addendum** governs Release 1. Python, PySide6, pyqtgraph, SQLite, and pytest take precedence over any historical C++/Qt6/CMake references.

### 1.3 Strict Safety & Actuation Boundary
> [!CAUTION]
> **NON-NEGOTIABLE SAFETY SEPARATION**  
> ASTRA-TEST is strictly a passive telemetry acquisition, monitoring, analysis, and post-test reporting system.  
> 1. It **must never** actuate hardware, trigger relays, open/close valves, control ignition circuits, or command engine hardware.  
> 2. It **must never** automatically alter test parameters, approve test runs, or make automatic safety shutdown decisions.  
> 3. All alarms, event detections, and anomaly scores are strictly **advisory monitoring notices** for human operators. Physical safety interlocks and certified abort systems must always operate independently on dedicated, certified hardware.

---

## 2. Project Glossary

| Term | Definition |
| :--- | :--- |
| **ATE** | Automated Test Equipment: Dedicated instrumentation and control hardware/software used to test devices under test (DUT). |
| **DAQ** | Data Acquisition: The process of sampling signals that measure real-world physical conditions and converting the resulting samples into digital numeric values. |
| **Derived Measurement**| A measurement calculated from raw values through unit conversion, linear calibration transform, or digital filtering. Stored separately from raw records. |
| **HIL** | Hardware-in-the-Loop: A simulation technique where real hardware/controllers interface with simulated physical plant models in real time. |
| **Hysteresis** | An intentional gap between the trigger threshold and the clear threshold of an alarm rule to prevent rapid oscillating (chattering) events near the boundary. |
| **Nyquist Frequency** | The theoretical maximum frequency that can be accurately represented in a sampled signal without aliasing, equal to half the sampling rate ($f_N = f_s / 2$). |
| **Persistence** | The required continuous duration an anomalous condition must exist before an alarm transitions from candidate to Active. |
| **PSD** | Power Spectral Density: A measure of a signal's power content versus frequency, computed using methods such as Welch's averaged periodogram. |
| **Raw Measurement** | An immutable record of an acquired sample exactly as ingested from the source adapter, preserving original bits, timestamp, sequence number, and unit. |
| **RMS** | Root Mean Square: A statistical measure of the magnitude of a varying quantity, defined as $x_{\text{RMS}} = \sqrt{\frac{1}{N}\sum x_i^2}$. |
| **Stale Data** | Telemetry that has not updated within a configured timeout window. Must never be displayed or reported as live. |
| **Synthetic Data** | Artificially generated test signals with known deterministic seeds and injected faults, explicitly labelled `SYNTHETIC — NOT ASTROBASE DATA`. |

---

## 3. System Requirements & Functional Specifications

Every requirement has a unique, stable ID, a clear priority, and an explicit source reference.

### 3.1 Test Run Lifecycle Management (REQ-RUN)

* **REQ-RUN-001 (Priority: P0 | Source: Blueprint Sec. 11, 23 REQ-001)**  
  *Description:* The system shall allow the operator to create a new test run by specifying a unique `run_id`, operator name, run label, test plan version, and versioned channel configuration snapshot.  
  *Acceptance Criteria:* Run metadata is validated, persisted in SQLite, and assigned an initial state of `CONFIGURED`.

* **REQ-RUN-002 (Priority: P0 | Source: Blueprint Sec. 11, 23 REQ-001)**  
  *Description:* The system shall support a formal test run state machine: `CONFIGURED` → `RUNNING` → `PAUSED` (optional) → `STOPPING` → `COMPLETED` or `ABORTED`.  
  *Acceptance Criteria:* Invalid state transitions (e.g., `COMPLETED` → `RUNNING`) are rejected with explicit domain errors. Every state transition is recorded in the audit log with actor and timestamp.

* **REQ-RUN-003 (Priority: P1 | Source: Blueprint Sec. 11, 23 REQ-001)**  
  *Description:* The system shall allow operators to attach timestamped textual annotations and phase markers (e.g., "Chilldown Start", "Ignition Sequence", "Mainstage Cutoff", "Post-fire Purge") to an active or archived run.  
  *Acceptance Criteria:* Annotations are persisted with timestamp, author, annotation category, and content, and are displayed on trend charts and included in final reports.

* **REQ-RUN-004 (Priority: P0 | Source: Blueprint Sec. 11, 23 REQ-001)**  
  *Description:* On run closure (`COMPLETED` or `ABORTED`), the system shall seal the run record, compute aggregate run statistics (total samples, total duration, missing sample count, duplicate count, error count), record end timestamp, and prevent further appending of measurements to that run ID.  
  *Acceptance Criteria:* Closed runs cannot accept subsequent telemetry records; database integrity constraints reject late writes.

---

### 3.2 Synthetic Sensor Simulation & Replay (REQ-SIM)

* **REQ-SIM-001 (Priority: P0 | Source: Blueprint Sec. 05, 23 REQ-002)**  
  *Description:* The system shall include a deterministic synthetic sensor generator producing four illustrative channels:
  1. `CH-001`: Pressure (synthetic chamber / feed line pressure, nominal unit: kPa / bar)
  2. `CH-002`: Temperature (synthetic skin / propellant temperature, nominal unit: °C / K)
  3. `CH-003`: Vibration / Acceleration (synthetic dynamic vibration, nominal unit: m/s² / g)
  4. `CH-004`: Flow / Facility Measurement (synthetic volumetric / mass flow, facility unit: L/min or kg/s)  
  *Acceptance Criteria:* All channels and UI views display the label `SYNTHETIC — NOT ASTROBASE DATA`.

* **REQ-SIM-002 (Priority: P0 | Source: Blueprint Sec. 23 REQ-002)**  
  *Description:* The simulator shall generate reproducible sample sequences based on a user-specified pseudo-random seed.  
  *Acceptance Criteria:* Re-running the simulator with identical seed, sampling rate, and duration yields bit-for-bit identical raw values, sequence numbers, and relative time offsets.

* **REQ-SIM-003 (Priority: P0 | Source: Blueprint Sec. 23 REQ-003)**  
  *Description:* The simulator shall support configurable deterministic fault injection scenarios:
  * `FAULT-SPIKE`: Single or multi-sample extreme impulse deviation.
  * `FAULT-DRIFT`: Gradual linear or quadratic sensor baseline drift.
  * `FAULT-FLATLINE`: Repeated identical sample value over an abnormal duration.
  * `FAULT-DROPOUT`: Abrupt drop to zero or rail value.
  * `FAULT-NOISE`: Increased broadband Gaussian or uniform noise floor.
  * `FAULT-MISSING`: Intentional omission of sequence numbers.
  * `FAULT-DELAY`: Delayed transmission of packet burst.
  * `FAULT-OUT-OF-ORDER`: Inverted sequence number and timestamp arrival.
  * `FAULT-TIME-SKEW`: Source clock jump or drift relative to wall clock.  
  *Acceptance Criteria:* Each fault scenario has documented ground-truth time intervals and is verifiable against automated pytest fixtures.

* **REQ-SIM-004 (Priority: P1 | Source: Blueprint Sec. 04, Python Addendum Sec. 1)**  
  *Description:* The system shall support CSV replay of previously recorded runs or synthetic test fixtures behind the standard acquisition adapter interface.  
  *Acceptance Criteria:* CSV replay produces identical `MeasurementRecord` objects as live simulation, obeying original recorded sampling intervals or configurable replay speed multipliers.

---

### 3.3 Data Ingestion, Quality Validation & Integrity (REQ-VAL)

* **REQ-VAL-001 (Priority: P0 | Source: Blueprint Sec. 05, 22)**  
  *Description:* Every measurement ingested into the system must conform to the minimum `MeasurementRecord` data contract containing all 14 mandatory fields:
  `run_id`, `channel_id`, `sensor_id`, `sequence_number`, `source_timestamp`, `receive_timestamp`, `raw_value`, `raw_unit`, `engineering_value`, `engineering_unit`, `quality_status`, `calibration_version`, `acquisition_source`, `schema_version`.  
  *Acceptance Criteria:* Records failing schema validation are logged, counted in telemetry metrics, and rejected from the valid acquisition stream.

* **REQ-VAL-002 (Priority: P0 | Source: Blueprint Sec. 06, Python Addendum Sec. 7)**  
  *Description:* Raw measurement values must be immutable. No transformation, filter, unit conversion, or calibration shall overwrite the raw ingested record.  
  *Acceptance Criteria:* Processed/engineering-unit data is maintained as separate `DerivedMeasurementRecord` entries linked by `run_id`, `channel_id`, and `sequence_number`.

* **REQ-VAL-003 (Priority: P0 | Source: Blueprint Sec. 06, 23 REQ-004)**  
  *Description:* The validation pipeline shall evaluate each sample and assign explicit, bitmask-compatible `quality_status` flags:
  * `0x0000 (GOOD)`: Sample passes all integrity checks.
  * `0x0001 (OUT_OF_RANGE)`: Sample exceeds physical or sensor electrical range limits.
  * `0x0002 (NON_FINITE)`: Sample value is NaN, +Inf, or -Inf.
  * `0x0004 (DUPLICATE_SEQUENCE)`: Sequence number repeated for the same channel.
  * `0x0008 (OUT_OF_ORDER)`: Sequence number or source timestamp precedes previous sample.
  * `0x0010 (DISCONTINUOUS_SEQUENCE)`: Gap detected between consecutive sequence numbers (missing samples).
  * `0x0020 (TIME_SKEW_FUTURE)`: Source timestamp exceeds receiver wall clock by more than allowable threshold ($T_{\text{future\_limit}}$).
  * `0x0040 (TIME_SKEW_STALE)`: Sample latency exceeds allowable real-time transmission window.
  * `0x0080 (FLATLINE)`: Variance over a sliding window of $N$ samples is exactly zero or below noise threshold.
  * `0x0100 (UNIT_INCOMPATIBLE)`: Ingested unit does not match channel configuration.  
  *Acceptance Criteria:* Quality flags are persisted alongside measurements and surfaced in live indicators and reporting metrics.

* **REQ-VAL-004 (Priority: P0 | Source: Blueprint Sec. 06, Python Addendum Sec. 7)**  
  *Description:* If data stream stops or sample interval exceeds configured channel timeout ($T_{\text{dropout}}$), the channel shall be marked `STALE / UNAVAILABLE`.  
  *Acceptance Criteria:* The user interface immediately displays `STALE` indicators and ceases plotting stale values as live updates. Last-known-value must never be misrepresented as current telemetry.

---

### 3.4 Live Monitoring & User Interface (REQ-UI)

* **REQ-UI-001 (Priority: P0 | Source: Python Addendum Sec. 1, 2)**  
  *Description:* The desktop user interface shall be built using **PySide6 (Qt 6 for Python)** with clean separation between views, view-models, and backend acquisition services.  
  *Acceptance Criteria:* The application launches natively on Windows with documented commands, exhibiting responsive UI navigation without blocking the GUI event loop during data acquisition.

* **REQ-UI-002 (Priority: P0 | Source: Blueprint Sec. 12, Python Addendum Sec. 1)**  
  *Description:* Real-time time-series trend plotting shall be implemented using **pyqtgraph**, providing high-performance line charts for all 4 channels.  
  *Acceptance Criteria:* Plots display at least 50 Hz streaming data smoothly, supporting interactive panning, zooming, auto-ranging, cursor readout, and raw vs. engineering unit toggling.

* **REQ-UI-003 (Priority: P0 | Source: Blueprint Sec. 12, Runbook Sec. 8.2)**  
  *Description:* The application navigation shell shall include dedicated views for:
  1. `Operations Overview`: Global run state, channel summaries, active advisory events, health status.
  2. `Acquisition Setup`: Channel configuration, adapter mapping, simulator settings, calibration profiles.
  3. `Test Runs`: Run creation, state machine control (Start, Pause, Stop), phase annotation entry.
  4. `Live Monitoring`: Multi-channel pyqtgraph trend charts, cursor inspection, quality badges.
  5. `Alarm & Event Centre`: Active/historical advisory events, acknowledgement interface, event filters.
  6. `Sensor & Calibration Registry`: Versioned sensor metadata, calibration coefficients, expiration tracking.
  7. `Run Analysis`: Post-run statistical analysis, PSD/FFT spectrum display, cross-channel correlation.
  8. `Reports & Export`: PDF generation, CSV data export, configuration audit summaries.
  9. `Administration & Audit`: Immutable audit log viewer, software version info, environment diagnostics.  
  *Acceptance Criteria:* All views are navigable via a consistent sidebar/tab layout.

---

### 3.5 Advisory Alarm & Event Management (REQ-ALM)

* **REQ-ALM-001 (Priority: P0 | Source: Blueprint Sec. 07, 23 REQ-007)**  
  *Description:* The alarm engine shall evaluate deterministic rules against incoming measurements. Supported rule types include:
  * High / Low Threshold (Upper Warning, Upper Critical, Lower Warning, Lower Critical).
  * Rate of Change (Slope $\Delta x / \Delta t$ over configured sliding time window).
  * Signal Dropout / Stale Timeout (no sample received within $T_{\text{timeout}}$).
  * Sensor Flatline (signal variance $< \epsilon$ over window $N$).  
  *Acceptance Criteria:* Rules trigger deterministically in unit tests against reference synthetic sequences.

* **REQ-ALM-002 (Priority: P0 | Source: Blueprint Sec. 07, Python Addendum Sec. 7)**  
  *Description:* Alarm evaluation shall enforce persistence time and hysteresis deadbands.
  * A rule triggers only if the condition persists continuously for at least $T_{\text{persist}}$ seconds.
  * A rule clears only when the value returns past the threshold by at least $H_{\text{hysteresis}}$ deadband.  
  *Acceptance Criteria:* Transient noise spikes shorter than $T_{\text{persist}}$ do not fire false alarms; chattering near the limit is prevented by hysteresis.

* **REQ-ALM-003 (Priority: P0 | Source: Blueprint Sec. 07, 23 REQ-008)**  
  *Description:* Every alarm shall follow a strict 4-stage lifecycle:
  $$\text{Active} \longrightarrow \text{Acknowledged} \longrightarrow \text{Cleared} \longrightarrow \text{Reviewed}$$
  * An operator can acknowledge an active alarm, recording operator ID and timestamp.
  * Acknowledging an alarm acknowledges operator awareness; it **never** resolves the underlying condition or asserts safety.
  * When conditions normalize, the alarm transitions to `Cleared`.
  * Post-run, a reviewer marks the event `Reviewed` with mandatory analytical notes.  
  *Acceptance Criteria:* All lifecycle state transitions are logged to the `events` table with complete timestamps, observed values, and operator IDs.

---

### 3.6 Signal Diagnostics & Analytics (REQ-SIG)

* **REQ-SIG-001 (Priority: P0 | Source: Blueprint Sec. 09, 23 REQ-009)**  
  *Description:* The system shall calculate standard time-domain statistical metrics over configured time windows or complete runs:
  * Sample Count ($N$)
  * Arithmetic Mean ($\mu = \frac{1}{N}\sum x_i$)
  * Sample Variance ($s^2 = \frac{1}{N-1}\sum (x_i - \bar{x})^2$)
  * Sample Standard Deviation ($s = \sqrt{s^2}$)
  * Median & Median Absolute Deviation (MAD)
  * Peak-to-Peak swing ($x_{\text{max}} - x_{\text{min}}$)
  * Root Mean Square ($x_{\text{RMS}} = \sqrt{\frac{1}{N}\sum x_i^2}$)
  * Linear Trend Slope ($\Delta x / \Delta t$ via least-squares linear regression).  
  *Acceptance Criteria:* Calculations match independent SciPy/NumPy test fixtures within strict numerical tolerance ($10^{-9}$ relative tolerance).

* **REQ-SIG-002 (Priority: P1 | Source: Blueprint Sec. 09, 23 REQ-009)**  
  *Description:* The system shall provide spectral analysis tools using **SciPy**:
  * Fast Fourier Transform (FFT) amplitude spectrum.
  * Welch Power Spectral Density (PSD) with selectable windowing (Hanning, Hamming), segment length ($N_{\text{perseg}}$), and overlap.  
  *Acceptance Criteria:* Output spectral peaks and power levels reconcile with known synthetic sinusoidal fixtures within $0.5\%$ frequency resolution.

* **REQ-SIG-003 (Priority: P1 | Source: Blueprint Sec. 09, 23 REQ-009)**  
  *Description:* The system shall calculate cross-channel Pearson correlation coefficients:
  $$\rho_{xy} = \frac{\text{Cov}(x,y)}{\sigma_x \sigma_y}$$
  over aligned timestamp windows.  
  *Acceptance Criteria:* Time-aligned cross-channel correlation matrix is computed and displayed for multi-channel trend analysis.

---

### 3.7 Local Storage & Persistence (REQ-DB)

* **REQ-DB-001 (Priority: P0 | Source: Blueprint Sec. 11, Python Addendum Sec. 1)**  
  *Description:* Local persistence shall be managed using **SQLite (`sqlite3`)** with Foreign Key constraints and Write-Ahead Logging (WAL) enabled for concurrency.  
  *Acceptance Criteria:* SQLite database creates tables automatically, enforces relational integrity, and safely handles concurrent writes from acquisition threads and reads from the UI.

* **REQ-DB-002 (Priority: P0 | Source: Blueprint Sec. 11, Python Addendum Sec. 7)**  
  *Description:* The raw measurement store shall be strictly append-only. No `UPDATE` or `DELETE` statements shall be issued against `measurements_raw`.  
  *Acceptance Criteria:* Database triggers or application repository abstraction prevents mutation of historical raw samples.

---

### 3.8 Technical Reporting & Export (REQ-REP)

* **REQ-REP-001 (Priority: P1 | Source: Blueprint Sec. 03, Python Addendum Sec. 1)**  
  *Description:* The system shall generate reproducible, publication-ready PDF engineering test reports using **ReportLab**. The report shall contain:
  1. Title and Header: Project name, Run ID, Operator, Generation Timestamp, Software Version, Synthetic Data Notice.
  2. Configuration Snapshot: Channel parameters, sample rates, calibration versions, active alarm rule set.
  3. Quality & Completeness Summary: Total samples, missing sample rate, duplicate count, out-of-order count, data dropout intervals.
  4. Signal Statistics Table: Mean, Std Dev, Min, Max, RMS, Peak-to-Peak per channel.
  5. Event History Table: All triggered alarms, persistence durations, acknowledgement times, and reviewer notes.
  6. Static Signal Plots: High-resolution raster or vector trend plots embedded directly in the PDF.  
  *Acceptance Criteria:* Reports generated from archived database runs are identical and reproducible across repeated generation requests.

* **REQ-REP-002 (Priority: P0 | Source: Blueprint Sec. 03, 23 REQ-010)**  
  *Description:* The system shall support exporting raw and derived measurements to standardized CSV format with full metadata headers (Run ID, Channel ID, Units, Calibration Version).  
  *Acceptance Criteria:* Exported CSV matches stored SQLite records with 100% row and column fidelity.

---

### 3.9 Exploratory Anomaly Detection (REQ-ML)

* **REQ-ML-001 (Priority: P2 | Source: Blueprint Sec. 10, Python Addendum Sec. 1, 9)**  
  *Description:* Exploratory machine learning models (e.g., scikit-learn Isolation Forest) shall be evaluated **only** after Stage 3 (Acquisition), Stage 4 (Storage), and Stage 6 (Deterministic Rules) pass all acceptance tests.  
  *Acceptance Criteria:* ML features are clearly documented, trained on normal baseline synthetic runs, evaluated on held-out fault injection runs, and reported with precision, recall, F1-score, and false alarm rate.

* **REQ-ML-002 (Priority: P2 | Source: Blueprint Sec. 10, Python Addendum Sec. 9)**  
  *Description:* ML anomaly scores must be strictly labelled **ADVISORY EXPLORATORY DETECTION** and must never be represented as probability of physical component failure or safety shutdowns.  
  *Acceptance Criteria:* UI and reports display prominent disclaimers on all ML-derived views.

---

## 4. Non-Functional Requirements (NFR)

* **NFR-001 (Measurement Timing Integrity):** All timestamps shall be recorded with microsecond resolution and ISO-8601 UTC timezone awareness. Monotonic clock (`time.monotonic_ns()`) shall be used for internal interval and elapsed time calculations to protect against system wall-clock adjustments.
* **NFR-002 (Throughput & Scalability):** The single-machine Python prototype shall comfortably sustain at least 4 channels streaming at 100 samples/sec (400 samples/sec aggregate) with live pyqtgraph plotting and SQLite batch persistence without frame drops or GUI thread blocking.
* **NFR-003 (UI Responsiveness):** The PySide6 UI thread shall never perform synchronous disk I/O, database writes, or heavy mathematical computations. All I/O and processing shall execute on dedicated QThread or background worker threads.
* **NFR-004 (Reproducibility & Traceability):** Every calculation, conversion, or report must record the software version, calibration coefficients version, and exact input parameter snapshot.
* **NFR-005 (Auditability):** Every configuration edit, alarm acknowledgement, run lifecycle command, and report export shall be written to an immutable SQLite `audit_log` table with timestamp and actor name.
* **NFR-006 (Zero Hallucination):** No sensor ranges, engine parameters, or operational thresholds shall be invented. Placeholders must be explicitly designated as synthetic demonstration fixtures.
* **NFR-007 (Zero-Cost & 100% Free / Open-Source Constraint):** The entire application, development toolchain, runtime dependencies, test framework, database, and documentation must utilize exclusively free and open-source software (FOSS) with zero licensing, subscription, cloud hosting, or hardware expenditure ($0 total spend). No paid third-party APIs, commercial SDKs, cloud database instances, or proprietary DAQ licenses shall be required.

---

## 5. Requirements Traceability Matrix Summary

| Requirement Area | REQ IDs | Implementation Stage | Verification Method |
| :--- | :--- | :--- | :--- |
| Run Lifecycle | REQ-RUN-001 to REQ-RUN-004 | Stage 1, Stage 4 | Unit & State Machine Tests |
| Synthetic Simulation | REQ-SIM-001 to REQ-SIM-004 | Stage 2 | Deterministic Seed & Fault Tests |
| Validation & Integrity | REQ-VAL-001 to REQ-VAL-004 | Stage 3 | Pipeline Ingestion & Flag Tests |
| SQLite Persistence | REQ-DB-001, REQ-DB-002 | Stage 4 | ACID, Reopen & Append-Only Tests |
| PySide6 / pyqtgraph UI | REQ-UI-001 to REQ-UI-003 | Stage 1, Stage 5 | Pytest-Qt & GUI Smoke Tests |
| Advisory Alarms | REQ-ALM-001 to REQ-ALM-003 | Stage 6 | Scripted Scenario & Hysteresis Tests |
| Signal Analytics | REQ-SIG-001 to REQ-SIG-003 | Stage 7 | Reference Fixture Tolerance Tests |
| Reporting & Export | REQ-REP-001, REQ-REP-002 | Stage 8 | PDF/CSV Fidelity & Checksum Tests |
| Exploratory ML | REQ-ML-001, REQ-ML-002 | Stage 9 | Held-out Evaluation Metrics |
