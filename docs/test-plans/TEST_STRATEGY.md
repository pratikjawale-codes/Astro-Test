# ASTRA-TEST — Verification & Test Strategy

**Document ID:** TP-ASTRA-001  
**Version:** 1.0.0-APPROVED  
**Status:** CONFIRMED & APPROVED (Stage 0 Approved by Project Owner)  
**Date:** 18 November 2026  
**Author:** Lead Software & Systems Engineer (Coding Agent)  
**Governance Authority:** ASTRA-TEST Verification Baseline

---

## 1. Testing Philosophy & Quality Policy

In strict adherence to the **ASTRA-TEST Master Development Operating Instructions**:
1. **Never Claim Without Executing**: A test is only reported as passed if it was actually executed in the environment and returned exit code 0.
2. **Explicit Fixtures**: All signal algorithms, alarm rules, and data validation steps must be evaluated against independent mathematical fixtures.
3. **No Muted Failures**: Tests must fail loudly upon contract violation, data corruption, or timing regressions.

---

## 2. Testing Levels & Pyramid

```
           / \
          /   \     Acceptance Tests (End-to-End Run Lifecycle, PDF Report Checksums)
         /-----\
        /       \   Integration Tests (Replay Fidelity, Database Concurrency, Alarm Timelines)
       /---------\
      /           \ Unit Tests (Contracts, Validation Bitmask, SciPy Math, Persistence DDL)
     /-------------\
```

### 2.1 Level 1: Unit Testing (`tests/unit/`)
* **Contract Tests**: Validate Pydantic schema validation, frozen model immutability, and rejection of invalid payloads.
* **Validation Tests**: Test each individual quality bitmask flag (`OUT_OF_RANGE`, `NON_FINITE`, `DUPLICATE_SEQ`, `OUT_OF_ORDER`, `TIME_SKEW_FUTURE`, `FLATLINE`).
* **Numerical Mathematics Tests**: Verify statistical functions against fixed analytical vectors with strict tolerances ($10^{-9}$ relative tolerance).
* **Alarm Rule Logic**: Verify threshold violations, rate-of-change window differences, and persistence timers.

### 2.2 Level 2: Deterministic Replay & Fault Injection (`tests/replay/`)
* **Fixed Seed Repeatability**: Generate two runs with seed `42` and verify that sample values, sequence numbers, and relative intervals match 100%.
* **Fault Injection Scenarios**:
  * Inject `FAULT-SPIKE` at $t = [10.0, 10.5]$ and verify that alarm engine flags the spike and clears according to hysteresis.
  * Inject `FAULT-DROPOUT` and verify that missing sample counter increments and `quality_status` contains `0x0040 (STALE_DROPOUT)`.
  * Inject `FAULT-FLATLINE` and verify detection after $N$ identical samples.

### 2.3 Level 3: Integration & Persistence (`tests/integration/`)
* **Append-Only Verification**: Execute attempt to `UPDATE` or `DELETE` rows in `measurements_raw` and verify that application repository raises an exception.
* **Database Reopening**: Persist a run of 1,000 samples, close connection, reopen database, and verify that all 1,000 records reconcile with complete field integrity.
* **Concurrency / WAL Test**: Write samples continuously on a background thread while querying aggregates from the UI thread; ensure zero `database is locked` errors.

### 2.4 Level 4: Acceptance & Reporting (`tests/acceptance/`)
* **Full Run Lifecycle**: Create run → acquire 5 seconds of synthetic data → inject alarm condition → acknowledge alarm → annotate run → close run.
* **Report Reproducibility**: Generate PDF report from SQLite archive; regenerate report a second time; verify content and structure match.

---

## 3. Numerical Verification Formulas & Tolerances

All analytical calculations must match independent references within documented tolerances:

| Metric | Mathematical Formula | Reference Implementation | Allowable Numerical Tolerance |
| :--- | :--- | :--- | :--- |
| **Arithmetic Mean** | $\bar{x} = \frac{1}{N}\sum_{i=1}^N x_i$ | `numpy.mean(x)` | Rel Tol: $10^{-9}$ |
| **Sample Variance** | $s^2 = \frac{1}{N-1}\sum_{i=1}^N (x_i - \bar{x})^2$ | `numpy.var(x, ddof=1)` | Rel Tol: $10^{-9}$ |
| **Standard Deviation** | $s = \sqrt{s^2}$ | `numpy.std(x, ddof=1)` | Rel Tol: $10^{-9}$ |
| **RMS** | $x_{\text{RMS}} = \sqrt{\frac{1}{N}\sum_{i=1}^N x_i^2}$ | `np.sqrt(np.mean(x**2))` | Rel Tol: $10^{-9}$ |
| **Peak-to-Peak** | $\Delta x = \max(x) - \min(x)$ | `numpy.ptp(x)` | Absolute Tol: $0.0$ |
| **Slope ($\Delta x / \Delta t$)** | Least-squares linear regression slope | `scipy.stats.linregress(t, x).slope` | Rel Tol: $10^{-7}$ |
| **Welch PSD Peak** | $\hat{S}_{xx}(f)$ via overlapping averaged periodograms | `scipy.signal.welch(x, fs, window='hann', nperseg=256)` | Frequency Tol: $0.5\%$; Peak Amp Tol: $1.0\%$ |

---

## 4. Milestone Acceptance Exit Gates

| Stage | Deliverable | Exit Criteria (What Must Pass) |
| :---: | :--- | :--- |
| **0** | SRS, Data Contracts, Architecture, Schemas, Open Decisions | CONFIRMED & APPROVED BY PROJECT OWNER (Pratik Jawale) — Stage 0 Exit Gate Passed. |
| **1** | Python project foundation, PySide6 shell, pytest configuration | App launches from command line; pytest smoke tests pass; honest empty states. |
| **2** | Deterministic synthetic simulator & fault injection | Fixed seed produces identical outputs; fault scenarios pass pytest assertions. |
| **3** | Acquisition adapter interface & validation pipeline | Known synthetic stream reconciles with validated records; quality flags tested. |
| **4** | SQLite persistence & append-only repository | Database creation, WAL mode, append-only enforcement, run reopening tests pass. |
| **5** | Live PySide6 + pyqtgraph dashboard | Real-time 4-channel plotting without GUI blocking; stale indicator tested. |
| **6** | Advisory alarm & event management engine | Threshold, RoC, flatline, persistence, hysteresis, and lifecycle tests pass. |
| **7** | Signal processing & spectral analysis | Mean, RMS, variance, FFT, and Welch PSD match reference fixtures within tolerance. |
| **8** | ReportLab PDF report generation & CSV export | Reproducible PDF and CSV exports regenerate accurately from archived runs. |
| **9** | Exploratory ML anomaly detection | Baseline + Isolation Forest precision, recall, F1, and delay documented honestly. |
| **10** | Hardening, failure injection & demo runbook | Complete end-to-end failure recovery verified; demo runbook verified clean. |
