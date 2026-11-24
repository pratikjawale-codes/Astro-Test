# ASTRO-TEST Standard Operating Procedure (SOP) & Operator Field Manual

**Document ID:** `SOP-ASTRO-001`  
**Revision:** 2.5.0-PRODUCTION  
**Effective Date:** 24 November 2026  
**Lead Systems Author:** Pratik Jawale (Lead Architect & Data Scientist)  
**Security Classification:** Critical Infrastructure / Rocket Test Stand Operations  
**Governing Standard:** ISO/IEC 17025:2017, NASA-STD-8719.13C (Software Safety), Master Spec v2.0  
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

## 3. In-Situ Metrology & Transducer Calibration (ISO/IEC 17025)

Before arming any hot-fire test, all active transducers must possess valid calibration records.

### 3.1 Shunt Calibration & Zero Tare Baseline Procedures
1. Open Calibration Inspector (`Ctrl+2`) and select the primary thrust channel (`CH_THRUST_AXIAL` / `LC-01`).
2. Click **Launch Shunt Wizard**:
   - Verify unforced tare: Click **Zero Tare Baseline** ($\bar{V}_0 \le 0.005\text{ mV/V}$).
   - Engage precision shunt resistor ($R_{\text{shunt}} = 100.000\text{ k}\Omega \pm 0.01\%$).
   - Confirm Shunt Calibration response and verify calculated expanded uncertainty complies with **ISO/IEC 17025** ($U_{95} \le 0.15\%$ Full Scale).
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

Commercial DAQ devices deploy varying conventions for time headers:
* **Recognized Headers:** `Time`, `Timestamp`, `DateTime`, `ElapsedTime`, `RelTime`, `Scan_Count`, `Seconds`, `ms`, `Clock`, `Index`, `Step`.
* **Synthetic Clock Invariant:** If an imported test CSV contains zero time columns (e.g. only raw sensor columns: `AI_01, AI_02, TC_01`), ASTRO-TEST **will not steal column 0 as a time axis** (preventing 75.0 bar pressure from becoming 75.0 seconds). Instead, it retains column 0 as a physical channel and synthesizes a calibrated relative time vector:
  $$t_i = t_0 + \frac{i}{f_s} \quad (f_s = 100.0\text{ Hz})$$
  All generated samples are tagged with `QualityFlag.SYNTHETIC_ORIGIN` (Bit 4), and a visible advisory banner alerts the console operator.

---

## 6. Test Stand Hardware Pin Aliasing Profiles

Test technicians often wire sensors to arbitrary ADC pins on the DAQ card (`AI_01`, `Slot3_Pin12`). ASTRO-TEST decouples physical wiring from operational displays via **Channel Alias Profiles**:

* **Pre-Seeded Profile:** `data/channel_profiles/EVEREST_BAY_3_HOTFIRE.json`
  * `AI_01` $\rightarrow$ `PT_CHAMBER_101` (Combustion Chamber Pressure, bar)
  * `AI_02` $\rightarrow$ `PT_LOX_MANIFOLD` (LOX Injector Dome, bar)
  * `AI_03` $\rightarrow$ `PT_FUEL_MANIFOLD` (Fuel Manifold Pressure, bar)
  * `AI_04` $\rightarrow$ `THRUST_AXIAL` (Main Load Cell Axial Thrust, kN)
  * `AI_05` $\rightarrow$ `VIB_TURBOPUMP_X` (Turbopump Accelerometer, g)
  * `TC_01` $\rightarrow$ `TC_LOX_FEEDLINE` (Cryogenic LOX Feedline, K)
  * `TC_03` $\rightarrow$ `TC_NOZZLE_THROAT` (Regenerative Nozzle Metal, °C)
* **Custom Profiles:** Operators can create a new profile for any test stand by placing a JSON file in `data/channel_profiles/<NAME>.json`. The Acquisition Setup dropdown will automatically discover and load it.

---

## 7. High-Frequency Min-Max Envelope Decimation

For high-rate static hot-fires ($10\text{ kHz}$ to $100\text{ kHz}$):
* **Why Naive Downsampling Fails:** Taking every $N$-th sample or computing rolling averages acts as a low-pass filter, completely erasing microsecond pressure spikes (e.g. water-hammer or explosive ignition hard-starts).
* **Min-Max Windowing Guarantee:** ASTRO-TEST divides the signal into temporal bins and extracts both the true minimum and true maximum values in chronological order:
  $$\text{Window}_k \implies [v_{\min}, t_{\min}], [v_{\max}, t_{\max}]$$
  **Guarantee:** **100% of peak spikes and pressure drops are preserved**, providing 50x–100x memory compression without losing critical extrema.

---

## 8. Terminal Countdown, Live Monitoring & Acoustic Instabilities

### 8.1 Pre-Fire Terminal Countdown Verification
During final terminal countdown:
1. Review the automated readiness checks. If any transducer reports an out-of-bounds anomaly or uncalibrated state, the sequencer issues **`NO_GO_HOLD`**.
2. When all channels, LOX chilldown temperatures ($T \le 95\text{ K}$), and manifold pressures are within nominal green bands, the system confirms **`GO_FOR_HOTFIRE`**.

### 8.2 Live Monitoring via PyQtGraph Stripcharts & Combustion Instability
1. High-frequency real-time **PyQtGraph** multi-channel stripcharts display waveforms with zero lag.
2. The real-time DSP spectral engine continuously tracks acoustic resonance bands:
   * **Acoustic Chug:** Low-frequency bulk oscillations (50 Hz to 200 Hz).
   * **Screech:** High-frequency transverse acoustic waves (>1000 Hz).
   * If Screech power spikes beyond $3.0\times$ baseline, acoustic warnings immediately flash on the console.

---

## 9. Post-Test Compliance Reporting & Cryptographic Signing

1. At the conclusion of the test run, navigate to **Reports & Exports** (`Ctrl+5`).
2. Click **Generate Qualification Report**.
3. In addition to standard SHA-256 digests, the system generates an asymmetric **Ed25519** digital signature certifying data provenance, outputting the detached signature file `*.pdf.sig.json`.

---

## 10. Emergency Protocols & PLC Watchdog Timeout

### 10.1 Software Emergency Abort
In event of structural anomaly or redline breach, hit the **Emergency Abort** button or press `Spacebar`. The software latches in $<10\text{ ms}$ and issues digital cut-off commands.

### 10.2 Supervisory Communication Loss & 200 ms PLC Watchdog
ASTRO-TEST transmits continuous 100 ms heartbeat pulses to the test stand Safety PLC. In the event of host PC crash, operating system hang, or **Supervisory Communication Loss**, the hardware watchdog experiences timeout at **200** ms (`200` ms timeout). The autonomous Safety PLC instantly commands safe nitrogen purge and propellant valve closure.

---

## 11. Troubleshooting Fault Matrix & Operator Decision Tree

| Symptom / Alert | Root Cause | Immediate Operator Corrective Action |
| :--- | :--- | :--- |
| `File exceeds 500 MB limit` | Raw high-speed file exceeds memory bounds. | Run `MinMaxEnvelopeDecimator.decimate_csv_file()` or export via binary ASAM MDF4 (`.mf4`). |
| `Synthetic Clock Active Banner` | CSV lacks an explicit time header. | Informational only. 100 Hz synthetic clock reconstructed. If true time is required, export with `Time [s]`. |
| `HUD Pc displays 0.00 bar` | Channels exported with raw hardware pin names. | In Acquisition Setup, select `Alias Profile: EVEREST_BAY_3_HOTFIRE`, then click Inspect & Activate. |
| `Acoustic Aliasing Warning` | Sampling rate $f_s < 2000\text{ Hz}$ ($f_{\text{Nyquist}} < 1000\text{ Hz}$). | Expected for temperature/slow pressure sensors. For acoustic Screech tracking, verify PCB dynamic transducers sample at $\ge 10\text{ kHz}$. |
| `Sensor Fault / INVALID Flag` | Open circuit, broken BNC wire, or out-of-range ADC voltage. | Inspect sensor wiring on test stand. The channel is safely isolated and will not corrupt other channels. |

---

## 12. Document Sign-Off & Verification Seal

* **Prepared & Verified by:** Pratik Jawale, Lead Systems Architect & Data Scientist  
* **Approved by:** Chief Propulsion Engineer, EVEREST Engine Flight Program  
* **Quality Assurance Audit:** Software Safety Officer, ISO/IEC 17025 Compliance Desk  
* **Cryptographic Seal:** SHA-256 & Ed25519 Verified Release
