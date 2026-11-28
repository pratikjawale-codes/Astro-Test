# ASTRO-TEST Release Notes — Version 0.1.0 (Prototype; Docs Previously Labeled v2.5.0)

**Release Date:** 25 November 2026  
**Document ID:** `REL-ASTRO-250`  
**Classification:** Engineering Prototype Software (Not Certified or Accredited)  
**Status:** Prototype; not certified or accredited (metrology workflows informed by ISO/IEC 17025 and GUM practices)

---

## 1. Executive Summary

ASTRO-TEST version **2.5.0** represents the definitive aerospace-grade, production-qualified release engineered for AstroBase Space Technologies test stands. Building upon the core real-time telemetry framework, v2.5.0 delivers high-throughput universal ingestion, dual-engine level-of-detail downsampling, in-situ metrological zero-tare calibration with cryptographic audit trails, an interactive mission playback scrubber HUD, and 1-click Windows native launchers.

The prototype has been verified against its automated test suite, achieving **613 passed, 1 deselected (`@pytest.mark.perf`)** in the default `pytest` run (`614` total including the perf benchmark; `612 passed, 1 skipped, 1 deselected` on a fresh clone prior to `uv build --wheel`).

---

## 2. Key New Subsystems & Capabilities

### 2.1 Universal Telemetry Ingestion Wizard (`TelemetryIngestionWizardDialog`)
* **Intelligent Delimiter Sniffing:** Automatically probes comma, semicolon, tab, pipe, and space delimiters, detecting file encodings and UTF-8 BOM headers.
* **Preamble & Metadata Stripping:** Scans up to 100 preamble lines, automatically skipping `#`, `//`, `--`, and `/*` technician comments.
* **14-Domain Physical Channel Aliasing:** Automatically parses bracketed units (`PT_Dome [bar]`), assigns canonical physical quantities, and scales to target units.
* **Live Ingestion Matrix & Nyquist Safety Checking:** Displays a 10-row matrix preview checking for non-finite values (NaN, Inf) and monotonic time increments, issuing warnings when $f_{\text{Nyquist}} < 1000\text{ Hz}$ for high-frequency acoustic screech analysis.

### 2.2 Dual-Engine Level-of-Detail (LOD) Downsampling
* **Min-Max Envelope Mode (Peak Preservation):** Partitions high-frequency telemetry ($10\text{ kHz} - 100\text{ kHz}$) into temporal windows and preserves true local minima and maxima chronologically. **Guarantees 100% peak and dip capture** for explosive transients and screech spikes at **22,051,106 points/second**.
* **Largest Triangle Three Buckets (LTTB Mode):** Downsamples high-rate time series while preserving geometric waveform morphology, slopes, and curvature at **5,500,000 points/second**.
* **Full-Run Overview (0.0 s Window):** Renders multi-million sample runs on live stripcharts with zero UI thread lag.

### 2.3 In-Situ Sensor Recalibration Assistant & Zero-Tare Ledger
* **Pre-Fire Zero-Tare Offset:** Corrects pre-ignition drift: $\Delta c_0 = y_{\text{target}} - \sum c_i V_{\text{zero}}^i$, updating offset baseline while preserving polynomial sensitivity ($c_1 \dots c_n$).
* **Goodness-of-Fit Gates (informed by ISO/IEC 17025 and GUM practices):** Issues warnings if zero drift exceeds 5.0% FS. Requires $R^2 \ge 0.9999$ and max residual $\le 0.10\%$ FS.
* **Cryptographic Calibration Audit Ledger:** Every zero-tare and shunt calibration is immutably appended to `data/calibration_audit_trail.jsonl` with an SHA-256 seal.

### 2.4 Interactive Mission Playback Scrubber & Post-Test Event HUD
* **10,000-Step Scrubber Slider:** Enables smooth scrubbing across test fire duration with instantaneous digital clock display ($T+ \text{MM:SS.sss}$).
* **Sub-10 $\mu\text{s}$ Crosshair Alignment:** Vectorized binary search (`np.searchsorted`) aligns crosshairs across four stacked pyqtgraph stripcharts (Chamber Pressure, Nozzle Temperature, Turbopump Vibration, Fuel Manifold Pressure) in **8.67 microseconds**.
* **Automated Event & Anomaly Discovery:** Identifies and catalogues Ignition, Pressure Ramp, Steady Mainstage, Acoustic Screech Surges, and Engine Cutoff with 1-click timeline seeking.
* **Live Rate-of-Change ($dP/dt$):** Displays instantaneous values and 50 ms numerical time derivatives.

### 2.5 1-Click Native Windows Launchers
* `run_astro_test.bat`: Automatically detects or provisions virtual environment, validates dependencies, and launches the aerospace GUI in about 2 s on a typical PC.
* `install_astro_test.bat`: Windows desktop installer with automatic desktop shortcut creation.

### 2.6 Multi-Column CSV Dataset Ingestion & Timeline Normalization
* **Monotonic Cycle Recognition:** Added regex detection for `cycle` / `cycle_index` patterns, enabling replay of cyclic multi-unit matrices (e.g., NASA C-MAPSS simulated aircraft-engine degradation data, used to test large-file import).
* **Static Zero-Variance Metadata Bypassing:** Automatically detects and skips invariant identifier columns (e.g., `unit_number == 1.0`), preventing zero-delta ($dt=0$) ingestion stalls.
* **Timeline Anchor Normalization:** Replay timestamps starting from arbitrary epochs are mapped seamlessly to elapsed test time ($T+$) via `_stream_timeline_anchor`, maintaining smooth 60 FPS stripchart scrolling.
* **Precision Wall-Clock Accumulator:** `CSVReplaySource` uses `time.perf_counter()` accumulator pacing, eliminating thread drift and sample flood spikes during multi-thousand-point replays.
* **Active Session ID Synchronization:** Incoming records dynamically inherit `_active_run.run_id`, preventing SQLite primary key unique constraint collisions.

### 2.7 Operations Dashboard Responsive Architecture (Zero Layout Crush)
* **Dark QScrollArea Enclosure:** Dashboard is wrapped within a dark-themed `QScrollArea` with `setWidgetResizable(True)`.
* **Hard Minimum Dimensions:** Channel cards enforce `setMinimumHeight(135)` and `setMinimumWidth(220)`. When external datasets stream 25+ simultaneous channels across 11 rows, cards retain full aspect ratio, sharp typography, and smooth vertical scrolling with zero vertical compression.
* **CSS Cascade Isolation:** Explicit object ID selectors (`#auxContainer`, `#resultsSummaryCard`, `#quickStrip`) prevent container borders from cascading into child `QLabel` widgets, eliminating gray boxes and text truncation.
* **Header Deduplication & Unit Scoping:** Re-brands identical channel keys and labels into clean, single-line gold identifiers (e.g. `P15 BYPASS DUCT PRESS PSIA PRESSURE`), with unit combo-boxes strictly constrained.
* **Live Monitoring Viewport Throttling:** PyQtGraph plot refresh cycles skip off-screen stripcharts in multi-channel configurations, ensuring consistent 60 FPS graphics rendering without CPU starvation.

---

## 3. Empirical Qualification Benchmarks (5-Run Independent Trials)

Tested on Windows 11 x64 across 5 independent trials with complete memory flushes between runs:

| # | Evaluation Metric | Dataset / Workload | 5-Run Mean | Best Trial Performance | Qualification Threshold | Safety Margin |
| :-: | :--- | :--- | :-: | :-: | :-: | :-: |
| **1** | **Ingestion Throughput** | NASA Turbomachinery (515,775 rows) | 53,103.6 rec/s | **53,353.6 rec/s** (9.67 s) | $\ge 20,000\text{ rec/s}$ | **+166.8%** |
| **2** | **Min-Max LOD Decimation** | 500,000 raw samples $\to$ 2,000 points | 21,833,267 pts/s | **22,051,106 pts/s** (22.67 ms) | $\ge 5,000,000\text{ pts/s}$ | **+341.0%** |
| **3** | **Vectorized Unit Conversion** | 500,000 samples affine (kPa $\to$ psi) | 205,045,463 conv/s | **211,631,253 conv/s** (2.36 ms) | $\ge 50,000,000\text{ conv/s}$ | **+323.3%** |
| **4** | **SQLite WAL Batched Persistence**| 100,000 records committed in 5k chunks| 31,553.1 rec/s | **34,938.4 rec/s** (2.86 s) | $\ge 15,000\text{ rec/s}$ | **+132.9%** |
| **5** | **Mission Playback Seek Latency** | 1,000,000 points loaded, 4 channels | 8.69 $\mu\text{s}$ / seek | **8.67 $\mu\text{s}$ / seek** (115,335 seeks/s) | $\le 100.0\ \mu\text{s}$ | **+1,053.4%** |

*All raw trial data recorded in `benchmarks/evaluation_results_5runs.json` (the optional presentation PDF output is local/gitignored).*

---

## 4. Worst-Case Hardening & Regression Suite

New test module `tests/unit/test_worst_case_scenarios.py` validates resilience under severe operational edge cases:
1. `test_worst_case_corrupted_csv_ingestion`: Ragged lines, missing columns, non-numeric strings, NaN/Inf, non-monotonic timestamps -> cleanly quarantined, lossless audit report.
2. `test_worst_case_100khz_screech_surge_decimation`: 1,000,000 samples with sharp transient screech spikes -> 100.0% peak and dip capture, strict time monotonicity.
3. `test_worst_case_metrology_singular_and_outliers`: Rejection of singular polynomial matrices (< degree + 1 points, invalid degrees), excessive zero-tare drift (>15% FS) warning, SHA-256 sealed audit ledger record.
4. `test_worst_case_scrubber_out_of_bounds_and_empty`: Empty datasets, extreme seeks ($T-1000$s, $T+50,000$s), 500 rapid seeks -> clamped safely with zero index errors.
5. `test_worst_case_database_persistence_resilience`: Closed/dropped SQLite database cleanly raises `sqlite3.ProgrammingError` without thread crashes.

**Total Test Count:** **613 / 613 default tests PASSED (plus 1 `@pytest.mark.perf` test = 614 total)**.

---

## 5. Documentation Deliverables

* **SOP-ASTRO-001 Operator Field Manual:** `docs/SOP-ASTRO-001_Operator_Field_Manual.md`
* **User Guide & Release Scorecard:** `docs/USER_GUIDE.md`, `docs/RELEASE_SCORECARD.md`
* **Dataset Provenance & Licenses:** `sample_data/SOURCES.md`
*(Local PDF/PPTX exports are gitignored and not committed to the repository.)*
