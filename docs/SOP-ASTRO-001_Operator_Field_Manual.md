# ASTRO-TEST Standard Operating Procedure (SOP) & Operator Field Manual

**Document ID:** `SOP-ASTRO-001`  
**Revision:** 0.1.0-PROTOTYPE  
**Effective Date:** 24 November 2026  
**Lead Systems Author:** Pratik Jawale (AI/ML Engineer)  
**Security Classification:** Critical Infrastructure / Rocket Test Stand Operations  
**Reference Practices:** Informed by ISO/IEC 17025 and GUM practices, NASA-STD-8719.13C (Software Safety), Master Spec v2.0 (Prototype; not certified or accredited)
**Target Audience:** Test Directors, Lead Propulsion Engineers, Metrology Engineers, Test Stand Operators  

---

## 1. Safety Mandates & System Operating Philosophy

> [!CAUTION]
> **PASSIVE READ-ONLY WORKSTATION MANDATE (REQ-SAFE-001 / REQ-SAFE-002):**  
> ASTRO-TEST is strictly a supervisory data acquisition, telemetry visualization, DSP analytics, and metrology verification platform.  
> **ASTRO-TEST DOES NOT POSSESS ACTUATOR, VALVE, RELAY, PYROTECHNIC, OR IGNITER CONTROL AUTHORITY.**  
> All physical aborts, valve sequencing, propellant isolation, and emergency shutdowns are executed exclusively by the deterministic, autonomous external Safety PLC and hardware E-Stop hardwired relay loop.

---

## 2. Operational Conditions of Use & Hardware Transducer Hookup

Before deploying ASTRO-TEST on any test stand workstation:
1. **Host Operating System:** Windows 10 or Windows 11 (64-bit) with DirectX/OpenGL GPU acceleration.
2. **Workstation Specifications:** Quad-core Intel Core i7 or Xeon processor, $\ge 16\text{ GB}$ RAM, and high-speed NVMe storage.
3. **DAQ Hardware Prerequisites & Grounding Verification:**
   - Standardized on National Instruments CompactDAQ chassis (e.g. `cDAQ-9189` TSN Ethernet or `cDAQ-9177` USB).
   - Ensure the chassis is firmly grounded via a dedicated copper grounding strap to the single-point star grounding stud on the test stand.
   - **Slot 1 (NI 9205):** 32-Channel $\pm 10\text{ V}$ Differential Analog Input (Chamber, Manifold, Line Pressure Transducers PT-01 to PT-08).
   - **Slot 2 (NI 9237):** 4-Channel Full/Half Bridge Strain Gauge / Load Cell ($10\text{ V}$ excitation for axial thrust LC-01 to LC-03).
   - **Slot 3 (NI 9213):** 16-Channel Type-K / Type-T Thermocouple with internal CJC for cryogenic LOX/CH4 lines (TC-01 to TC-06).
   - **Slot 4 (NI 9234):** 4-Channel IEPE / ICP Accelerometer for combustion vibration & acoustic buzz/screech (ACC-01).
4. **Air-Gap Policy:** ASTRO-TEST is 100% self-contained and operates in air-gapped test bunkers with zero external internet connectivity. Zero outbound HTTP/cloud dependencies exist.
5. **Display Setup:** Minimum 1080p resolution. Multi-monitor setups are recommended to utilize the detached Synoptic Rocket HUD and FFT Spectrogram Waterfall displays.

---

## 3. In-Situ Metrology & Transducer Calibration (Informed by ISO/IEC 17025 & GUM)

Before arming any hot-fire test, all active transducers must possess valid calibration records.

### 3.1 Shunt Calibration & Zero Tare Baseline Procedures
1. Open Calibration Inspector (`Ctrl+2`) and select the primary thrust channel (`CH_THRUST_AXIAL` / `LC-01`).
2. Click **Launch Shunt Wizard**:
   - Verify unforced tare: Click **Zero Tare Baseline** ($\bar{V}_0 \le 0.005\text{ mV/V}$).
   - Engage precision shunt resistor ($R_{\text{shunt}} = 100.000\text{ k}\Omega \pm 0.01\%$).
   - Confirm Shunt Calibration response and verify calculated expanded uncertainty meets the configured threshold ($U_{95} \le 0.15\%$ Full Scale; method informed by **ISO/IEC 17025** and GUM practices, not an accredited lab calibration).
3. Commit the cryptographically sealed calibration record to the local audit vault.

---

## 4. Telemetry Ingestion Boundaries & Format Specifications

ASTRO-TEST natively handles both standard flight telemetry and non-standard vendor test bench outputs:

* **File Capacity Limit:** Up to **500 MB** per individual CSV file.
* **Sample / Row Limit:** Up to **1,000,000 rows** (10 Lakh samples) per test file.
* **Supported Formats:** Wide-format multi-column CSV, Tall normalized CSV, Apache Parquet (`.parquet`), and ASAM MDF4 (`.mf4`).
* **Delimiters:** Auto-sniffing engine supports Comma (`,`), Semicolon (`;`), Tab (`\t`), and Pipe (`|`).
* **Preambles & Headers:** Automatic detection and skipping of calibration lines, operator notes, or comments (`#`, `//`, `--`, `;`).
* **Data Provenance:** Strict read-only ingestion (`r`) with SHA-256 cryptographic hashing and automatic immutable archival under `data/imported_sources/`.

---

## 5. Universal Time Recognition & Synthetic Clock Fallback

Data acquisition systems deploy varying conventions for time headers:
* **Recognized Headers:** `Time`, `Timestamp`, `DateTime`, `ElapsedTime`, `RelTime`, `Scan_Count`, `Seconds`, `ms`, `Clock`, `Index`, `Step`, `Cycle`, `Cycle_Index`.
* **Synthetic Clock Invariant:** If an imported test CSV contains zero time columns (e.g. only raw sensor columns: `AI_01, AI_02, TC_01`), ASTRO-TEST **will not steal column 0 as a time axis** (preventing 75.0 bar pressure from becoming 75.0 seconds). Instead, it retains column 0 as a physical channel and synthesizes a calibrated relative time vector:
  $$t_i = t_0 + \frac{i}{f_s} \quad (f_s = 100.0\text{ Hz})$$
  All generated samples are tagged with `QualityFlag.SYNTHETIC_ORIGIN` (Bit 4), and a visible advisory banner alerts the console operator.
* **Static Metadata Isolation & Monotonic Cycles:** In multi-unit simulated degradation logs (such as NASA C-MAPSS aircraft turbofan data), column 0 is frequently an invariant unit identifier (`unit_number == 1.0` across all rows). The importer automatically evaluates sample row variance, skipping static metadata to prevent zero-delta ($dt=0$) ingestion lockups and locking onto monotonic `cycle_index` steps as discrete operational cycles.
* **Dynamic Timeline Anchor Normalization:** Replay timestamps starting from arbitrary offsets or cycle numbers are normalized relative to active elapsed test time ($T+$) via `_stream_timeline_anchor`, ensuring zero clock jumps and smooth 60 FPS playback. Replay source pacing utilizes a high-precision wall-clock accumulator (`time.perf_counter()`), eliminating thread drift during long multi-thousand-cycle replays.

---

## 6. Test Stand Hardware Pin Aliasing Profiles

Test technicians often wire sensors to arbitrary ADC pins on the DAQ card (`AI_01`, `Slot3_Pin12`). ASTRO-TEST decouples physical wiring from operational displays via **Channel Alias Profiles**:

* **Illustrative Seeded Profile:** `data/channel_profiles/EXAMPLE_HOTFIRE_PROFILE.json` (example mapping; not Astrobase hardware data)
  * `AI_01` $\rightarrow$ `PT_CHAMBER_101` (Combustion Chamber Pressure, bar)
  * `AI_02` $\rightarrow$ `PT_LOX_MANIFOLD` (LOX Injector Dome, bar)
  * `AI_03` $\rightarrow$ `PT_FUEL_MANIFOLD` (Fuel Manifold Pressure, bar)
  * `AI_04` $\rightarrow$ `THRUST_AXIAL` (Main Load Cell Axial Thrust, kN)
  * `AI_05` $\rightarrow$ `VIB_TURBOPUMP_X` (Turbopump Accelerometer, g)
  * `TC_01` $\rightarrow$ `TC_LOX_FEEDLINE` (Cryogenic LOX Feedline, K)
  * `TC_03` $\rightarrow$ `TC_NOZZLE_THROAT` (Regenerative Nozzle Metal, °C)
* **Custom Profiles:** Operators can create a new profile for any test stand by placing a JSON file in `data/channel_profiles/<NAME>.json`. The Acquisition Setup dropdown will automatically discover and load it.

---

## 7. Universal Telemetry Ingestion Wizard Standard Operating Procedure

When interfacing with non-standard logs from NASA, ESA, ISRO, or subcontractor test stands:
1. Open **Acquisition Setup** (`Ctrl+3`) and click **⚡ INGESTION WIZARD +** to open `TelemetryIngestionWizardDialog`.
2. **File Selection & Sniffing:** Select the CSV/TSV log. The sniffer automatically detects delimiters (comma, semicolon, tab, pipe, space) and verifies file integrity via SHA-256.
3. **Preamble Stripping:** Scans up to 100 preamble lines, automatically quarantining comments (`#`, `//`, `--`, `/*`) and detecting the true header row index.
4. **Interactive Mapping & Unit Conversion:** Automatically infers physical quantities across 14 engineering domains from bracketed headers (e.g. `[bar]`, `[psi]`, `[K]`, `[degC]`). Operators configure Canonical Channel IDs and target SI/Imperial units.
5. **Verified Preview & Nyquist Validation:** Inspect the 10-row matrix preview. Verify that non-finite values (NaN/Inf) are absent, timestamps are monotonically increasing, and Nyquist frequency meets the minimum dynamic criteria ($f_{\text{Nyquist}} \ge 1000\text{ Hz}$).
6. **Save Profile & Activate:** Click **Save Profile...** to save the schema for recurring test runs, then click **CONFIRM & ACTIVATE INGESTION**.

---

## 8. High-Frequency Level-of-Detail (LOD) Downsampling (LTTB & Min-Max)

For high-rate static hot-fires ($10\text{ kHz}$ to $100\text{ kHz}$):
* **Why Naive Downsampling Fails:** Taking every $N$-th sample or computing rolling averages acts as a low-pass filter, completely erasing microsecond pressure spikes (e.g. water-hammer or explosive ignition hard-starts).
* **Dual-Engine LOD Modes:**
  * **Min-Max Envelope Mode (Peak Preservation):** Partitions the signal into temporal bins and extracts both the true minimum and maximum values in chronological order:
    $$\text{Window}_k \implies [v_{\min}, t_{\min}], [v_{\max}, t_{\max}]$$
    **Peak Preservation:** Peak spikes and pressure drops are preserved at **20,087,029.15 pts/s** mean (**21,874,179.72 pts/s** best across 10 trials in `benchmarks/evaluation_results_10runs.json`), supporting overpressure redlines and acoustic screech monitoring.
  * **Largest Triangle Three Buckets (LTTB Mode):** Selects points maximizing the triangular area between adjacent bucket centroids, preserving visual curve morphology and slopes.
* **Full-Run Overview:** Setting stripchart time window to `0.0 s` displays the entire multi-million sample historical dataset without UI thread lag.

---

## 9. In-Situ Metrology & Pre-Fire Zero-Tare Assistant (GUM / ISO 17025-Informed)

Sensor zero-drift caused by mechanical clamping torque and thermal gradients must be accounted for before hot-fire ignition:
1. Open **Sensor Recalibration** (`Ctrl+4`) to launch `SensorRecalibrationDialog`.
2. **Pre-Fire Zero-Tare:** Click **Capture Current Zero**. The assistant evaluates the ambient signal and applies an offset shift:
   $$\Delta c_0 = y_{\text{target}} - \sum_{i=0}^n c_i V_{\text{zero}}^i$$
   The correction updates the baseline offset ($c_0$) while strictly preserving transducer polynomial sensitivity ($c_1 \dots c_n$).
3. **Safety Boundary Verification:** If zero drift exceeds **5.0% FS**, the assistant triggers a **Metrology Drift Warning** requiring operator inspection.
4. **Cryptographic Audit Ledger:** Every calibration and zero-tare event is immutably appended to `data/calibration_audit_trail.jsonl` with an SHA-256 digest and operator provenance.

---

## 10. Interactive Mission Playback Scrubber & Event HUD

For post-fire anomaly investigation and presentation to test stand directors:
1. Open the **Operations Console** and select **🎬 REPLAY HUD +** (Tab 3 in Run Analysis).
2. **10,000-Step Scrubber Slider:** Drag the slider across the test timeline with real-time digital clock display ($T+ \text{MM:SS.sss}$).
3. **Sub-10 $\mu\text{s}$ Crosshair Alignment:** Vectorized binary search (`np.searchsorted`) aligns crosshairs across four synchronized channels (Chamber Pressure, Nozzle Temperature, Turbopump Vibration, Fuel Manifold Pressure) with zero display lag.
4. **Automated Event Discovery:** Click any detected event (Ignition, Pressure Ramp, Steady Mainstage, Acoustic Screech Surge, Engine Cutoff) to jump directly to that millisecond.
5. **Rate-of-Change ($dP/dt$):** Inspect live numerical derivatives to distinguish gradual thermal drift from violent hydraulic transients.

---

## 11. Terminal Countdown, Live Monitoring & Acoustic Instabilities

### 11.1 Pre-Fire Terminal Countdown Verification
During final terminal countdown:
1. Review automated readiness checks. If any transducer reports an out-of-bounds anomaly or uncalibrated state, the sequencer issues **`NO_GO_HOLD`**.
2. When all channels, LOX chilldown temperatures ($T \le 95\text{ K}$), and manifold pressures are within nominal green bands, the system confirms **`GO_FOR_HOTFIRE`**.

### 11.2 Live Monitoring via PyQtGraph Stripcharts & Combustion Instability
1. High-frequency real-time **PyQtGraph** multi-channel stripcharts display waveforms with zero lag.
2. The real-time DSP spectral engine continuously tracks acoustic resonance bands:
   * **Acoustic Chug:** Low-frequency bulk oscillations (50 Hz to 200 Hz).
   * **Screech:** High-frequency transverse acoustic waves (>1000 Hz).
   * If Screech power spikes beyond $3.0\times$ baseline, acoustic warnings immediately flash on the console.

### 11.3 Operations Dashboard Responsive Architecture & High-Density Channel Matrix (Zero Layout Crush)
1. **Dark QScrollArea Enclosure:** The entire operations dashboard is wrapped within a dark-themed `QScrollArea` with `setWidgetResizable(True)`.
2. **Hard Minimum Dimensions:** Channel cards enforce `setMinimumHeight(135)` and `setMinimumWidth(220)`. When external matrices stream 25+ simultaneous sensor channels across 11 rows (e.g. NASA C-MAPSS turbomachinery), cards retain their aspect ratio and crisp typography with smooth vertical scrolling rather than shrinking vertically.
3. **CSS Cascade Isolation:** Explicit object ID selectors (`#auxContainer`, `#resultsSummaryCard`, `#quickStrip`) prevent container borders from cascading into child `QLabel` widgets, eliminating gray box borders and text truncation.
4. **Header Deduplication & Unit Scoping:** When channel IDs and human-readable names match, redundant prefixes are deduplicated into clean, single-line gold titles (e.g. `P15 BYPASS DUCT PRESS PSIA PRESSURE`), with unit combo-boxes strictly constrained.
5. **Live Monitoring Viewport Throttling:** PyQtGraph plot refresh cycles skip off-screen stripcharts in multi-channel configurations, ensuring consistent 60 FPS graphics rendering without CPU starvation.

---

## 12. Post-Test Compliance Reporting & Cryptographic Signing

1. At the conclusion of the test run, navigate to **Reports & Exports** (`Ctrl+5`).
2. Click **Generate Qualification Report**.
3. In addition to standard SHA-256 digests, the system generates an asymmetric **Ed25519** digital signature certifying data provenance, outputting the detached signature file `*.pdf.sig.json`.

---

## 13. Emergency Protocols & PLC Watchdog Timeout

### 13.1 Software Emergency Abort
In event of structural anomaly or redline breach, hit the **Emergency Abort** button or press `Spacebar`. The software latches in $<10\text{ ms}$ and issues digital cut-off commands.

### 13.2 Supervisory Communication Loss & 200 ms PLC Watchdog
ASTRO-TEST transmits continuous 100 ms heartbeat pulses to the test stand Safety PLC. In the event of host PC crash, operating system hang, or **Supervisory Communication Loss**, the hardware watchdog experiences timeout at **200** ms (`200` ms timeout). The autonomous Safety PLC instantly commands safe nitrogen purge and propellant valve closure.

---

## 14. Troubleshooting Fault Matrix & Operator Decision Tree

| Symptom / Alert | Root Cause | Immediate Operator Corrective Action |
| :--- | :--- | :--- |
| `File exceeds 500 MB limit` | Raw high-speed file exceeds memory bounds. | Run `MinMaxEnvelopeDecimator.decimate_csv_file()` or export via binary ASAM MDF4 (`.mf4`). |
| `Zero Drift > 5.0% FS Warning` | Sensor zero offset shifted excessively due to clamp torque or thermal gradient. | Verify mechanical mounting integrity. In Recalibration dialog, review SHA-256 ledger. If verified safe, apply zero-tare offset. |
| `Synthetic Clock Active Banner` | CSV lacks an explicit time header. | Informational only. 100 Hz synthetic clock reconstructed. If true time is required, export with `Time [s]`. |
| `HUD Pc displays 0.00 bar` | Channels exported with raw hardware pin names. | In Acquisition Setup, select `Alias Profile: EXAMPLE_HOTFIRE_PROFILE`, or run Ingestion Wizard to auto-map channels. |
| `High-frequency screech smoothed out` | Plot decimation mode is set to LTTB or moving average. | Switch LOD dropdown to **MIN_MAX (Peak Preservation)** mode (100% peak capture guarantee) or zoom in past LOD budget. |
| `Acoustic Aliasing Warning` | Sampling rate $f_s < 2000\text{ Hz}$ ($f_{\text{Nyquist}} < 1000\text{ Hz}$). | Resolves chug (<100 Hz). For high-speed screech tracking, ensure dynamic PCB sensors sample at $\ge 10-50\text{ kHz}$. |
| `Sensor Fault / INVALID Flag` | Open circuit, broken BNC wire, or out-of-range ADC voltage. | Inspect sensor wiring on test stand. The channel is safely isolated and will not corrupt other channels. |
| `Cards squished / text overlapping` | High channel count (25+ transducers) compressing layout. | Handled automatically: operations dashboard is wrapped in dark QScrollArea with 135px minimum card height guarantee. |
| `Replay freeze / dt = 0 stall` | Column 0 is an invariant metadata constant (e.g. unit_number = 1.0). | Handled automatically: importer skips zero-variance columns and locks onto monotonic cycle steps. |
| `Plot lag under 25+ live channels` | Excessive paint events on off-screen stripcharts during high-density runs. | Handled automatically: viewport-only redraw optimization throttles painting of hidden plots, preserving 60 FPS. |

---

## 15. Document Status

* **Prepared by:** Pratik Jawale, AI/ML Engineer  
* **Status:** Draft, unreviewed (prototype documentation; no external or independent engineering sign-off)

