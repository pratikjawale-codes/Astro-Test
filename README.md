# ASTRO-TEST

**Python-First Aerospace DAQ, Real-Time Telemetry Monitoring, Metrology, Digital Signal Processing & Compliance Reporting Platform**

[![Platform: Windows 11 x64](https://img.shields.io/badge/Platform-Windows%2011%20x64-blue.svg)](https://microsoft.com/windows)
[![Release: v0.1.0 Prototype](https://img.shields.io/badge/Release-v0.1.0%20Prototype-purple.svg)](https://github.com/pratikjawale-codes)
[![Python 3.12 LTS](https://img.shields.io/badge/Python-3.12%20LTS-blue.svg)](https://www.python.org/)
[![UI: PySide6 6.8+](https://img.shields.io/badge/GUI-PySide6%206.8%2B%20%2F%20Qt%206.8-green.svg)](https://doc.qt.io/qtforpython-6/)
[![Plots: pyqtgraph](https://img.shields.io/badge/Plots-pyqtgraph%200.14-orange.svg)](https://www.pyqtgraph.org/)
[![Storage: SQLite WAL](https://img.shields.io/badge/Storage-SQLite3%20WAL%20(0%20Residue)-lightgrey.svg)](https://www.sqlite.org/)
[![Tests: 612 Passed (1 skipped w/o wheel, 1 perf deselected)](https://img.shields.io/badge/Tests-612%20Passed%20(1%20skipped%20w%2Fo%20wheel%2C%201%20perf%20deselected)-brightgreen.svg)]()
[![Metrology: Informed by ISO 17025 & GUM](https://img.shields.io/badge/Metrology-Informed%20by%20ISO%2F17025%20%7C%20GUM-purple.svg)]()
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![Author: Pratik Jawale](https://img.shields.io/badge/Author-Pratik%20Jawale-blueviolet.svg)](https://github.com/pratikjawale-codes)

---

## ⚡ 30-Second Customer Quickstart

![Operations Dashboard Telemetry Readouts](assets/dashboard_readings.png)
![Real-Time PyQtGraph Streaming Trends](assets/dashboard_graphs.png)

Get up and running immediately on any Windows 11 x64 machine. No external hardware or complex setup is required to evaluate the entire platform.

### Option 1: 1-Click Windows Native Launcher (Recommended)
Simply double-click or run from PowerShell:
```cmd
run_astro_test.bat
```
*Automatically detects or provisions the virtual environment, verifies dependencies, and boots the UI in about 2 s on a typical PC.*

For an automated corporate workstation setup with desktop shortcuts:
```cmd
install_astro_test.bat
```

### Option 2: Air-Gapped Standalone Executable (Zero Install)
If evaluating via the compiled standalone package:
```powershell
.\dist\standalone\ASTRO-TEST\ASTRO-TEST.exe
```
*Zero Python runtime or driver installation required. Bundles all scientific libraries (NumPy, SciPy, PySide6, PyArrow, asammdf, ReportLab).*

### Option 3: Run from Source (Development / Evaluation)
```powershell
# Using uv (fastest setup):
uv run python main.py

# Or via standard CLI entry point:
uv run astro-test
```

### Option 4: 5-Second Automated Subsystem Self-Test
Verify all 14 core subsystems, safety locks, and database connections without human interaction:
```powershell
uv run python main.py --test-launch
```

---

### 🔌 Hardware Compatibility & Operating Modes

| Mode | Target Use Case | Hardware Required | Driver Prerequisite |
| :--- | :--- | :--- | :--- |
| **High-Fidelity Simulation** | Customer demonstration, UI review, training, algorithmic testing | **None** (Zero hardware required) | Pure Python standard stack |
| **Historical Replay** | Post-test review, flight qualification replay, algorithmic benchmarking | **None** (Loads `.csv`, `.parquet`, `.mf4`) | Standard filesystem access |
| **Physical NI CompactDAQ** *(untested on hardware)* | Live rocket test stand firing, cryogenic chilldown, hydro burst | Implemented & tested against simulated `MockDaqmxBackend` for cDAQ-9177/9187/9189 + C-Series modules; not yet run on physical hardware | NI-DAQmx Runtime 21.0+ (`nicaiu.dll`) |

---

## 1. Executive Overview & Mission Mandate

**ASTRO-TEST** is a Python-first desktop engineering **prototype (not flight-qualified)** built for telemetry acquisition, real-time stripchart monitoring, deterministic signal quality validation, structural/thermal metrology, and automated report generation. 

Tailored specifically for rocket engine test stands (liquid LOX/RP-1, LOX/Methane, solid rocket motors), cryogenic fluid systems, pressure vessel qualification benches (ASME Sec VIII / ISO 11439), and Ground Vibration Testing (GVT), ASTRO-TEST provides an auditable, deterministic metrology platform running on Windows 11 x64 with a $0 commercial licensing footprint.

```mermaid
flowchart LR
    HW["Hardware / Test Stand\n(NI cDAQ, Transducers)"] -->|Analog In| INGEST["High-Integrity\nIngestion Pipeline"]
    CSV["Archived Data / Replay\n(Multi-Regime CSV)"] -->|File Import| INGEST
    INGEST -->|9-Bit Quality Bitmask| VALIDATE["Validation & Metrology Engine\n(Range, NaN/Inf, Monotonicity)"]
    VALIDATE -->|Decoupled RingBuffer| DUAL_STORAGE["Dual-Path Storage Engine"]
    DUAL_STORAGE -->|Metadata & Events| SQLITE["SQLite 3 WAL Database\n(Trigger-Protected Raw & Audit Tables)"]
    DUAL_STORAGE -->|High-Rate Waveforms| MDF4["DirectStreamSink\n(ASAM MDF4 / Parquet)"]
    VALIDATE -->|Real-Time Telemetry| UI["PySide6 Aerospace UI\n(30 Hz pyqtgraph Stripcharts)"]
    VALIDATE -->|Excursions| ALARM["4-Stage Alarm Engine\n(Active, Ack, Clear, Review)"]
    SQLITE -->|Aggregated Lineage| REPORTS["ReportLab PDF Generator\n(Cryptographic SHA-256 Sign-off)"]

    style HW fill:#1e293b,stroke:#38bdf8,color:#fff
    style INGEST fill:#0f172a,stroke:#2563eb,color:#fff
    style VALIDATE fill:#0f172a,stroke:#10b981,color:#fff
    style DUAL_STORAGE fill:#1e1b4b,stroke:#8b5cf6,color:#fff
    style SQLITE fill:#1e293b,stroke:#64748b,color:#fff
    style MDF4 fill:#1e293b,stroke:#a855f7,color:#fff
    style UI fill:#0f172a,stroke:#38bdf8,color:#fff
    style ALARM fill:#7f1d1d,stroke:#ef4444,color:#fff
    style REPORTS fill:#064e3b,stroke:#10b981,color:#fff
```

---

## 2. Non-Negotiable Safety Architecture (REQ-SAFE-001 & REQ-SAFE-002)

> [!CAUTION]
> ### STRICT SAFETY BOUNDARY: PASSIVE SUPERVISORY MONITORING ONLY
> * **Zero Actuator Authority:** ASTRO-TEST possesses **zero actuator command capability**. It does not command valves, energize ignition circuits, trip relays, or actuate hardware.
> * **Advisory Only:** All visual annunciators, chimes, events, and machine learning notices are strictly **advisory metrology alerts** for human test directors and data analysis.
> * **Independent Physical Abort Mandate:** Real-world rocket test stand redline cuts and emergency shutdown (ESD) systems must execute on an autonomous, hard-real-time certified controller (e.g. National Instruments CompactRIO running NI-Linux RT + FPGA, Beckhoff TwinCAT, or an Allen-Bradley Safety PLC) with deterministic $<1\text{ ms}$ response and hardware-wired fail-safe valves.

```mermaid
flowchart TD
    Stand["Rocket Thrust Stand & Fluid Infrastructure"]
    Transducers["Sensors: Pressure Transducers, Thermocouples, Accelerometers, Load Cells"]
    Valves["Pneumatic / Solenoid Control Valves & Igniters"]

    Stand --> Transducers
    Stand --> Valves

    subgraph Hard_Realtime["HARD REAL-TIME & SAFETY CUTOFF LAYER (Autonomous)"]
        PLC["Hardware Safety Controller / FPGA (cRIO / Beckhoff)\n• Hard real-time cycle: < 1 millisecond\n• Autonomous hardware redline abort logic\n• Direct-wired de-energize to fail-close dump valves"]
    end

    subgraph AstroBase_Station["SUPERVISORY & TELEMETRY LAYER (ASTRO-TEST on PC)"]
        NIDAQ["NI CompactDAQ Chassis (USB / Ethernet)\n(Read-Only Analog Input Scanning)"]
        ASTRO_APP["ASTRO-TEST Workstation Application\n• Real-Time Stripcharts & Digital Meters (30 Hz)\n• High-Level Advisory Alarms & Warnings\n• Trigger-Protected Storage (SQLite WAL / MDF4 / Parquet)\n• Ed25519-Signed PDF Summary Reports"]
    end

    Transducers --> PLC
    PLC --> Valves
    Transducers --> NIDAQ
    NIDAQ --> ASTRO_APP

    style Hard_Realtime fill:#7f1d1d,stroke:#ef4444,color:#fff
    style AstroBase_Station fill:#0f172a,stroke:#2563eb,color:#fff
```

---

## 3. Detailed System Architecture & Data Flow

ASTRO-TEST is partitioned into decoupled layers to guarantee deterministic throughput, zero telemetry loss under queue saturation, and responsive 30 Hz graphical visualization.

```mermaid
flowchart TD
    subgraph Layer1["1. HARDWARE & INGESTION ADAPTERS"]
        A1["NI DAQmx Hardware Source\n(cDAQ-9177 / 9187 / 9189)\nRead-Only nicaiu.dll Driver"]
        A2["Replay Engine\n(Historical CSV / Wide & Tall)\nLoss & Skew Reporting"]
        A3["Deterministic Simulator\n(Synthetic LOX/RP-1 Physics)\nCoupled Acoustic Screech & Joukowsky"]
    end

    subgraph Layer2["2. METROLOGY & VALIDATION PIPELINE"]
        B1["Monotonic Nanosecond Timebase\n(Device TS vs. Receive TS Alignment)"]
        B2["Calibration Engine\n(2-Point Linear Gains & Polynomials)\nShunt Cal & Expiration Tracking"]
        B3["9-Bit QualityStatus Bitmask Validator\n(Rejects NaN/Inf, Detects Gaps, Skew)"]
    end

    subgraph Layer3["3. QUEUING & TRIGGER ENGINE"]
        C1["Bounded Ingestion Queue\n(50,000 Sample Circular Ring Buffer)"]
        C2["Deterministic Trigger Engine\n(Analog Edge, Window, Slope, Pre/Post Window)"]
    end

    subgraph Layer4["4. DUAL-PATH PERSISTENCE ARCHITECTURE"]
        D1["StorageWorker Daemon\n(Bounded Batch Flushes & Overflow Buffer)"]
        D2["SQLite 3 Database (WAL Mode)\n(Runs, Channels, Events, Raw Telemetry)\nTrigger-Protected Raw & Audit Tables"]
        D3["DirectStreamSink (High-Bandwidth > 1 kS/s)\n(Direct to Binary ASAM MDF4 / Apache Parquet)\nBypasses Database Row Lock Contention"]
    end

    subgraph Layer5["5. SIGNAL PROCESSING & ALARM ENGINE"]
        E1["Digital Signal Processing (DSP)\n(Butterworth/Bessel Filters, Welch PSD, FFT Spectra)"]
        E2["Advisory Alarm Engine\n(Persistence Window Timers, Deadband Hysteresis)\n4-Stage Lifecycle: Active -> Ack -> Clear -> Review"]
    end

    subgraph Layer6["6. USER INTERFACE & REPORTING ENGINE"]
        F1["Operations Dashboard\n(Hero Presets, Executive KPIs, Channel Cards)"]
        F2["Live Monitoring Stripcharts\n(pyqtgraph Multi-Layout Quad / Stacked / Focus)"]
        F3["ReportLab Technical PDF Generator\n(Vector Charts, Chronology, SHA-256 Provenance)"]
    end

    Layer1 --> Layer2
    Layer2 --> Layer3
    Layer3 --> Layer4
    Layer3 --> Layer5
    Layer4 --> Layer6
    Layer5 --> Layer6
```

---

## 4. Metrology & Quality Validation Engine (9-Bit Bitmask)

Every single incoming telemetry record is evaluated against a 9-bit bitmask (`QualityStatus`) before persistence. If a sensor fails or data is dropped, the bitmask flags the sample without discarding historical provenance:

| Bit Value | Quality Status Enum | Condition Checked | Metrological Impact |
| :---: | :--- | :--- | :--- |
| `0` | `GOOD` | Nominal measurement within configured bounds | Verified clean data point |
| `1` | `OUT_OF_RANGE` | $v < \text{MinRange}$ or $v > \text{MaxRange}$ | Transducer over-scale / limit breach |
| `2` | `NON_FINITE` | IEEE-754 `NaN`, `+Inf`, `-Inf` | Hardware ADC fault or division by zero |
| `4` | `DUPLICATE_SEQ` | Sequence number repeats previous sample | Firmware / bus retransmission artifact |
| `8` | `OUT_OF_ORDER` | $\text{Seq}_k < \text{Seq}_{k-1}$ | Packet arrival order inversion |
| `16` | `MISSING_SEQ` | $\text{Seq}_k > \text{Seq}_{k-1} + 1$ | Unbuffered packet drop over network/bus |
| `32` | `RATE_OF_CHANGE` | $\|dv/dt\| > \text{MaxRateOfChange}$ | Unphysical step discontinuity / noise spike |
| `64` | `STALE_DROPOUT` | No new sample within expected time window | Sensor disconnect or wire breakage |
| `128` | `TIME_SKEW_FUTURE` | Timestamp ahead of host clock by $>1.0\text{ s}$ | PTP / NTP time synchronization failure |

---

## 5. Advisory Alarm Engine & 4-Stage Lifecycle

Alarms in ASTRO-TEST follow a strict 4-stage lifecycle ensuring complete operator accountability:

```mermaid
stateDiagram-v2
    [*] --> NORMAL: Signal Nominal
    NORMAL --> ACTIVE: Threshold Exceeded & Persistence Met
    ACTIVE --> ACKNOWLEDGED: Operator Notes Event & Enters Call-Sign
    ACKNOWLEDGED --> CLEARED: Signal Returns Past Hysteresis Deadband
    ACTIVE --> CLEARED: Signal Returns Past Hysteresis (Auto-Normalized)
    CLEARED --> REVIEWED: Lead Engineer Signs Off with Analysis Note
    REVIEWED --> [*]: Archived in Run Manifest
```

### Hysteresis & Persistence Formulation
To prevent false-alarm chatter in noisy test environments:
* **Persistence Filter:** Violation must persist continuously for $t_{\text{elapsed}} \ge t_{\text{persistence}}$ (e.g. 50 ms for vibration, 200 ms for pressure).
* **Deadband Hysteresis:** Once triggered, a high alarm clears only when the signal drops below:
  $$v_{\text{clear}} = v_{\text{threshold}} - v_{\text{hysteresis}}$$

---

## 6. Multi-Regime 7-Phase Rocket Propulsion Test Profile

ASTRO-TEST includes a researched liquid rocket engine hot-fire dataset (`sample_data/seven_phase_hotfire_test.csv`) reflecting real aerospace thermodynamics across 7 distinct regimes:

$$\text{Normal} \longrightarrow \text{Normal} \longrightarrow \text{High} \longrightarrow \text{Risky} \longrightarrow \text{High} \longrightarrow \text{Normal} \longrightarrow \text{Normal (Cutoff)}$$

```mermaid
flowchart LR
    P1["Phase 1 (0-3s)\nNORMAL\nIgnition & Ramp"] --> P2["Phase 2 (3-6s)\nNORMAL\n100% RPL Cruise"]
    P2 --> P3["Phase 3 (6-9s)\nHIGH\n125% Overpower"]
    P3 --> P4["Phase 4 (9-12s)\nRISKY\nAcoustic Screech & Surge\n⚠️ CRITICAL ALARMS"]
    P4 --> P5["Phase 5 (12-15s)\nHIGH\nDamped Throttle Down\n✅ Alarms Cleared"]
    P5 --> P6["Phase 6 (15-18s)\nNORMAL\nNominal Cruise"]
    P6 --> P7["Phase 7 (18-21s)\nNORMAL\nCutoff & Water Hammer"]

    style P1 fill:#064e3b,stroke:#10b981,color:#fff
    style P2 fill:#064e3b,stroke:#10b981,color:#fff
    style P3 fill:#854d0e,stroke:#eab308,color:#fff
    style P4 fill:#7f1d1d,stroke:#ef4444,color:#fff
    style P5 fill:#854d0e,stroke:#eab308,color:#fff
    style P6 fill:#064e3b,stroke:#10b981,color:#fff
    style P7 fill:#1e293b,stroke:#64748b,color:#fff
```

### Regime-by-Regime Physical Characteristics

| Phase # | Time Window | Operational State | $P_c$ [kPa] | $T_{\text{feed}}$ [°C] | $V_{\text{vib}}$ [$\text{m/s}^2$] | $\dot{m}$ [L/min] | Alarm Behavior |
| :---: | :---: | :--- | :---: | :---: | :---: | :---: | :--- |
| **1** | $0.0 - 3.0\text{ s}$ | **Ignition & Ramp:** Pyro-torch ignition, smooth chamber pressure build | $101 \to 4900$ | $22 \to 42$ | $0 \to 75$ | $0 \to 34$ | `ALL CLEAR (NOMINAL)` |
| **2** | $3.0 - 6.0\text{ s}$ | **100% RPL Steady-State:** Rated power level cruising, stable cooling | $4950 \pm 45$ | $42 \to 54$ | $75 \pm 12$ | $34.2 \pm 0.4$ | `ALL CLEAR (NOMINAL)` |
| **3** | $6.0 - 9.0\text{ s}$ | **125% Overpower Throttle:** Cavitating venturi limit, overpower margin | $4950 \to 7350$ | $54 \to 76$ | $80 \to 230$ | $34 \to 43.5$ | `APPROACHING LIMITS` |
| **4** | $9.0 - 12.0\text{ s}$ | **Acoustic Screech Excursion:** 1T transverse acoustic cavity resonance | **$7350 \to 9180$** | **$76 \to 89.4$** | **$230 \to 466.8$** | **$43.5 \to 50.9$** | 🚨 **CRITICAL ALARMS ACTIVE** |
| **5** | $12.0 - 15.0\text{ s}$ | **Damped Throttle Down:** Acoustic damping, return to controlled 125% | $7350 \to 7050$ | $89.4 \to 72$ | $466.8 \to 190$ | $50.9 \to 40.5$ | `HYSTERESIS CLEAR (SAFE)` |
| **6** | $15.0 - 18.0\text{ s}$ | **Nominal Cruise Recovery:** Stable throttling back to 100% RPL | $7050 \to 4800$ | $72 \to 52$ | $190 \to 70$ | $40.5 \to 33.5$ | `ALL CLEAR (NOMINAL)` |
| **7** | $18.0 - 21.0\text{ s}$ | **Cutoff & Water Hammer:** Main fuel valve closure shock & $\text{LN}_2$ purge | $4800 \to 101$ | $52 \to 18$ | $70 \to 150 \to 0$ | $33.5 \to 0$ | `ALL CLEAR (SHUTDOWN)` |

---

## 7. User Interface Hierarchy & Modern Dark Palette

The desktop shell is designed around **Operator Frequency of Use**, placing mission-critical controls and high-frequency tools at the very top:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ TOP SAFETY BANNER: PASSIVE READ-ONLY • SYNTHETIC DATA FIRST • ZERO ACTUATION          │
├───────────────┬────────────────────────────────────────────────────────────────────────┤
│ SIDEBAR       │ OPERATIONS DASHBOARD (Top: Mission Controls & Quick Test Launcher)     │
│ ───────────── │ ┌────────────────────────────────────────────────────────────────────┐ │
│ 01. 🚀 Ops    │ │ Run: CONFIGURED | T+ 00:00:00 | [ START ] [ PAUSE ] [ STOP ]       │ │
│ 02. ⚡ Acq    │ ├────────────────────────────────────────────────────────────────────┤ │
│ 03. 🚨 Alarms │ │ ⚡ QUICK PRESETS: [🔥 7-Phase] [🚀 Nominal] [⚠️ Alarm] [🔄 Sim]    │ │
│ 04. 📄 Reports│ ├────────────────────────────────────────────────────────────────────┤ │
│ 05. 🔬 Signal │ │ EXECUTIVE KPIs: Peak Pressure | Max Temp | Vibration | Flow | Health│ │
│ 06. ⚖️ Compare │ ├────────────────────────────────────────────────────────────────────┤ │
│ 07. 📋 Runs   │ │ TRANSDUCER CARDS: CH-001 (Pc) | CH-002 (T) | CH-003 (Vib) | CH-004 │ │
│ 08. 🔌 Sensors│ ├────────────────────────────────────────────────────────────────────┤ │
│ 09. 🧱 Thermal│ │ TEST BEHAVIOR & ACTIONS: [📄 Build PDF] [🚨 Alarms] [📈 Analysis]  │ │
│ 10. 🤖 ML Adv │ └────────────────────────────────────────────────────────────────────┘ │
│ 11. ⚙️ Admin  │ STATUS BAR: RUN: IDLE • SOURCE: STREAMING (50 Hz) • QUALITY: 100% OK   │
└───────────────┴────────────────────────────────────────────────────────────────────────┘
```

### Color Palette Architecture
* **Base Foundation:** Deep Obsidian (`#0b0e14`) with elevated Surface Slate (`#151c28`) and subtle borders (`#222c3d`).
* **High-Contrast Text:** Primary crisp text (`#f8fafc`), secondary text (`#94a3b8`), muted labels (`#64748b`).
* **Accents & States:**
  * **Electric Cobalt:** `#2563eb` / `#3b82f6` (Primary action and selection).
  * **Cyber Cyan:** `#38bdf8` (Telemetry values and active highlights).
  * **Nominal Emerald:** `#10b981` / `#059669` (Nominal data, running status, verified quality).
  * **Warning Amber:** `#f59e0b` / `#d97706` (Advisory threshold warning).
  * **Critical Crimson:** `#ef4444` / `#dc2626` (Redline limit breach, stop actions).
  * **Preset Violet:** `#7c3aed` / `#8b5cf6` (7-Phase multi-regime dataset).
* **Tactile Click Feedback:** Universal event filter delivers instantaneous micro-depression (`0.68` opacity pulse and 2px `:pressed` offset) on every button click throughout the application.

---

## 8. Approved Hardware Integration Baseline

Standardized on **National Instruments (NI) CompactDAQ & C Series** instrumentation:
* **Chassis Targets:**
  * **NI cDAQ-9177:** 8-slot USB 2.0 / USB-C desktop chassis.
  * **NI cDAQ-9187:** 8-slot Gigabit Ethernet chassis.
  * **NI cDAQ-9189:** 8-slot TSN Gigabit Ethernet chassis with IEEE 802.1AS / 1588 hardware clock synchronization.
* **C Series I/O Modules:**
  * **NI 9205:** 32-ch Single-Ended / 16-ch Differential Voltage ($\pm 10\text{ V}$, 16-bit, 250 kS/s aggregate).
  * **NI 9213:** 16-ch Thermocouple (Types J, K, T, E, R, S, B, N, 24-bit delta-sigma, built-in CJC, 75 S/s).
  * **NI 9237:** 4-ch Bridge/Strain Gauge (quarter/half/full bridge, 24-bit simultaneous, up to 50 kS/s/ch).
  * **NI 9216 / 9217:** 8-ch / 4-ch RTD Temperature (PT100 / PT1000, 24-bit, 400 S/s).
  * **NI 9234:** 4-ch IEPE Vibration / Dynamic Pressure ($\pm 5\text{ V}$, 24-bit, 51.2 kS/s/ch simultaneous).
* **Driver Layer:** Standard `nidaqmx` Python bindings communicating with `nicaiu.dll`. Restricted exclusively to analog input tasks.

---

## 9. Technology Stack ($0 Total Spend / 100% FOSS)

| Layer | Library / Engine | License | Role in ASTRO-TEST |
| :--- | :--- | :---: | :--- |
| **Language Runtime** | Python 3.12 LTS / 3.15 | PSF | Core execution engine |
| **Desktop GUI Shell** | PySide6 (Qt 6.8.x) | LGPLv3 | Cross-platform hardware-accelerated desktop UI |
| **Real-Time Plotting** | pyqtgraph (0.14.0) | MIT | High-performance 30 Hz GPU-accelerated stripcharts |
| **Data Contracts** | Pydantic v2 (2.14) | MIT | Strict JSON schema serialization and validation |
| **Scientific DSP** | NumPy (2.5) & SciPy (1.18) | BSD-3 | FFT, Welch PSD, digital filtering, regression |
| **Dimensional Units** | Pint (0.26) | BSD-3 | Unit consistency and SI canonical conversion |
| **Relational Storage** | SQLite 3 (WAL Mode) | Public Domain | Trigger-protected append-only audit logs (not hash-chained), runs, metadata, events |
| **Interchange Formats**| ASAM MDF4 (`asammdf`) & Apache Parquet (`pyarrow`) | MIT / Apache | High-throughput binary time-series streaming |
| **Engineering Reports**| ReportLab Community Edition | BSD | Automated publication-ready PDF document generator |
| **Package Toolchain** | `uv` (0.13) | MIT / Apache | Deterministic lockfiles and sub-second virtualenvs |

---

## 10. Empirical Performance Evaluation Metrics (10-Run Benchmarks)

To measure throughput and seek latency under controlled load, ASTRO-TEST was benchmarked using a **10-Run Empirical Benchmark Suite**. Every test was executed across **10 independent trials** with garbage collection cycles and memory flushes between runs.

**Benchmark Environment:** Windows 11 x64 (`10.0.26300`), AMD Ryzen 5 4600H (12 logical cores), 8 GB RAM (7.4 GB usable), Python 3.12.16.  
**Raw Benchmark JSON:** [`benchmarks/evaluation_results_10runs.json`](benchmarks/evaluation_results_10runs.json)  
**Benchmark Runner:** `benchmarks/run_evaluation_metrics_10runs.py` (optional local PDF output is gitignored).

| # | Evaluation Metric | Dataset / Workload | 10-Run Mean | Best Trial Performance |
| :-: | :--- | :--- | :-: | :-: |
| **1** | **Ingestion Throughput** | NASA C-MAPSS Simulated Turbofan (515,775 records, 25 ch) | 52,462.00 rec/s (std 1,753.84) | **53,932.84 rec/s** (9.56 s) |
| **2** | **Min-Max LOD Decimation** | Acoustic Screech Array (500,000 raw samples $\to$ 2,000 pts) | 20,087,029.15 pts/s (29.47 ms) | **21,874,179.72 pts/s** (22.86 ms) |
| **3** | **Vectorized Unit Conversion** | Pressure Array (500,000 samples, kPa $\to$ psi) | 196,415,516.12 conv/s (2.57 ms) | **212,386,373.46 conv/s** (2.35 ms) |
| **4** | **SQLite WAL Batched Persistence** | Batched Telemetry (100,000 records in 5k chunks) | 25,457.66 rec/s (4.02 s) | **34,146.18 rec/s** (2.93 s) |
| **5** | **Mission Playback Seek Latency** | Synchronized 4-Channel HUD (1,000,000 pts, 1,000 seeks) | 10.471 $\mu\text{s}$ / seek (107,372.51 seeks/s) | **8.632 $\mu\text{s}$ / seek** (115,845.32 seeks/s) |

*Key Takeaway: Across 10 local benchmark runs, this **prototype (not flight-qualified)** measured 52,462.00 rec/s mean CSV ingestion (53,932.84 rec/s best), 20,087,029.15 pts/s mean min-max LOD decimation (21,874,179.72 pts/s best, preserving min/max peaks in the synthetic screech trial), 196,415,516.12 conv/s mean unit conversion, 25,457.66 rec/s mean SQLite WAL persistence, and 10.471 $\mu\text{s}$/seek mean HUD seek latency.*

---

## 11. Advanced Subsystems & Operational Capabilities (`v0.1.0` Prototype)

### 11.1 Universal Telemetry Ingestion Wizard (`TelemetryIngestionWizardDialog`)
* **Multi-Format Delimiter Sniffing:** Probes comma, semicolon, tab, pipe, and whitespace delimiters, identifying encoding and BOMs automatically.
* **Non-Data Preamble Stripping:** Scans up to 100 lines of technician notes, comment blocks (`#`, `//`, `--`, `/*`), and metadata, cleanly quarantining preambles.
* **14-Domain Physical Channel Aliasing:** Automatically parses brackets (e.g. `PT_Dome [bar]`), assigns canonical quantities, and converts to target engineering units.
* **Live Ingestion Matrix & Nyquist Aliasing Alert:** Renders a verified 10-row matrix preview, flags non-finite values (NaN, Inf), checks monotonic time increments, and alerts if $f_{\text{Nyquist}} < 1000\text{ Hz}$ for acoustic screech tracking.

### 11.2 Level-of-Detail (LOD) Dual Decimation Engine
* **Min-Max Envelope Mode:** Preserves 100% of sub-millisecond pressure spikes, water-hammer pulses, and acoustic screech transients at **20,087,029.15 pts/s** mean (**21,874,179.72 pts/s** best across 10 trials).
* **Largest Triangle Three Buckets (LTTB):** Downsamples high-rate telemetry into visual waveforms, preserving slopes and curvature.
* **Full-Run Overview (0.0s window):** Enables operators to view entire multi-hour hot-fire records in real-time stripcharts without UI thread stalls.

### 11.3 In-Situ Sensor Recalibration Assistant & Zero-Tare Ledger
* **Pre-Fire Zero-Tare Offset:** Computes ambient sensor drift prior to ignition: $\Delta c_0 = y_{\text{target}} - \sum c_i V_{\text{zero}}^i$, correcting zero-point offsets while strictly preserving factory polynomial sensitivity ($c_1 \dots c_n$).
* **Goodness-of-Fit Gates (informed by ISO/IEC 17025 and GUM practices):** Issues automated warnings if zero drift exceeds 5.0% FS. Requires $R^2 \ge 0.9999$ and residual $\le 0.10\%$ FS.
* **Cryptographic Calibration Ledger:** Every calibration event is appended to `data/calibration_audit_trail.jsonl` with an SHA-256 digest and exportable calibration record (illustrative; not a certified lab certificate).

### 11.4 Interactive Mission Playback Scrubber & Post-Test Event HUD
* **10,000-Step Scrubber Timeline:** Enables ultra-fine mission timeline seeking with synchronized digital clock readout ($T+ \text{MM:SS.sss}$).
* **Fast Crosshair Alignment:** Vectorized binary search (`np.searchsorted`) sweeps a yellow crosshair across 4 synchronized pyqtgraph stripcharts (Chamber Pressure, Nozzle Temperature, Turbopump Vibration, Fuel Manifold Pressure) in **10.471 $\mu\text{s}$** mean (**8.632 $\mu\text{s}$** best).
* **Automated Event & Anomaly Discovery:** Discovers and catalogues Ignition, Chamber Pressure Ramp, Steady Mainstage, Acoustic Screech Surges, and Engine Cutoff with 1-click timeline jumping.

### 11.5 Multi-Column CSV Dataset Ingestion & Timeline Normalization
* **Monotonic Cycle Detection:** Importer recognizes `cycle` and `cycle_index` patterns, enabling replay of cyclic multi-unit matrices (e.g., NASA C-MAPSS simulated aircraft-engine degradation data, used to test large-file import).
* **Static Zero-Variance Metadata Isolation:** Evaluates row variance across potential time columns, automatically bypassing invariant identifiers (e.g. `unit_number == 1.0`) to prevent zero-delta ($dt=0$) ingestion stalls.
* **Dynamic Timeline Anchor Normalization:** Replay timestamps starting from arbitrary epochs or cycle numbers are normalized to elapsed test time ($T+$) via `_stream_timeline_anchor`, maintaining clean 60 FPS stripchart scrolling.
* **Precision Wall-Clock Accumulator:** High-precision accumulator pacing (`time.perf_counter()`) prevents thread drift and sample flood spikes during long multi-cycle replays.
* **Active Session ID Synchronization:** Incoming records dynamically inherit `_active_run.run_id`, preventing SQLite primary key unique constraint collisions.

### 11.6 Operations Dashboard Responsive Architecture (Zero Layout Crush)
* **Dark QScrollArea Enclosure:** Dashboard is wrapped within a dark-themed `QScrollArea` with `setWidgetResizable(True)`.
* **Hard Minimum Dimensions:** Channel cards enforce `setMinimumHeight(135)` and `setMinimumWidth(220)`. When external datasets stream 25+ simultaneous channels across 11 rows, cards retain full aspect ratio, sharp typography, and smooth vertical scrolling with zero vertical compression.
* **CSS Cascade Isolation:** Explicit object ID selectors (`#auxContainer`, `#resultsSummaryCard`, `#quickStrip`) prevent container borders from cascading into child `QLabel` widgets, eliminating gray boxes and text truncation.
* **Header Deduplication & Unit Scoping:** Re-brands identical channel keys and labels into clean, single-line gold identifiers (e.g. `P15 BYPASS DUCT PRESS PSIA PRESSURE`), with unit combo-boxes strictly constrained.
* **Live Monitoring Viewport Throttling:** PyQtGraph plot refresh cycles skip off-screen stripcharts in multi-channel configurations, ensuring consistent 60 FPS graphics rendering without CPU starvation.

### 11.7 Exploratory Advisory ML Anomaly Detection (`REQ-ML-001`, `REQ-ML-002`)
* **Strict Advisory Boundary:** `IsolationForestDetector` and `StatisticalBaselineDetector` (`src/astro_test/analytics/anomaly_detector.py`) operate strictly on held-out runs for post-test exploration; Prognostics / Remaining Useful Life (RUL) forecasting is blocked (`PrognosticsBlockedError`).
* **Indicative Single-Seed Synthetic Result:** In the synthetic step-fault check (`tests/unit/test_ml_anomaly.py`, `200` baseline / `200` evaluation samples, `30`-sample step fault, `contamination=0.08`), `IsolationForestDetector` recorded **1/1 fault event caught** (sample-level recall **0.9667**, precision **0.4915**, F1 **0.6517**, FAR **176.47 / 1,000 samples**).
  * **Lenient event metric:** `ModelEvaluator.evaluate` counts a fault event as **"caught" if even one sample in the interval is flagged** (`is_anomaly=True`), which can mask sample-level false positives or missed portions of an interval.
  * **Single-seed synthetic caveat:** Because this test used a **single seed (`random_state=42`)** on synthetic data, treat these numbers as **indicative only**.

---

## 12. Quickstart & Verification Guide

### 12.1 Environment Setup
```powershell
# Clone the repository
git clone https://github.com/pratikjawale-codes/AstroBase-Test-Monitoring-system.git
cd AstroBase-Test-Monitoring-system

# Synchronize virtual environment with uv
uv sync
```

### 12.2 Run Full Verification Test Suite (612 Passed Default on Fresh Clone; 613 with Wheel; 614 Total with `-m perf`)
```powershell
# Fresh clone default test suite (612 passed, 1 wheel test skipped, 1 @pytest.mark.perf deselected)
uv run pytest

# Optional: build the wheel first so all 613 default tests execute
uv build --wheel && uv run pytest
```

### 12.3 1-Click Launch Options
```powershell
# Option A: Windows native desktop batch launcher (instant setup)
.\run_astro_test.bat

# Option B: Run via uv
uv run python main.py

# Option C: Automated non-interactive smoke test verification
uv run python main.py --test-launch
```

### 12.4 1-Click Replay of the 7-Phase Multi-Regime Hot-Fire Test
1. Launch the application: `.\run_astro_test.bat`.
2. On the **Operations Dashboard**, click the purple preset button:  
   $$\mathbf{[\text{🔥 7-Phase Multi-Regime (21s)} ]}$$
3. Click **START TEST RUN** to begin live playback.
4. Watch the real-time stripcharts, digital meters, and alarm annunciators react to all 7 regimes.
5. Once complete, click **📄 Build PDF Report** to view or export the formal compliance document.

### 12.5 Replay Sample & External Datasets (`sample_data/external/`)
> *See [`sample_data/SOURCES.md`](sample_data/SOURCES.md) for exact provenance, synthetic/simulated status, and license details for every file.*

1. On the **Operations Dashboard**, click **IMPORT CSV...** or launch **⚡ INGESTION WIZARD +** (`Ctrl+3`).
2. Select any dataset under `sample_data/external/`:
   * `nasa_cmapss_propulsion_turbomachinery.csv` — NASA C-MAPSS (**simulated aircraft-engine degradation**, 25 sensor/setting channels across 100 units), used only to test large-file import and multi-channel layout
   * `synthetic_hotfire_example.csv` — **Synthetic** 4-channel hot-fire example generated by `scripts/prepare_external_hotfire_telemetry.py`
   * `high_frequency_acoustic_screech_teststand.csv` — 5 kHz synthetic-style high-frequency pressure/thrust/vibration fixture (unsourced; illustrative channel names)
3. Click **CONFIRM & ACTIVATE INGESTION**, then click **START TEST RUN**.
4. The Operations Dashboard streams all mapped channels within the scrollable layout.

---

## 13. Project Directory Structure

```
AstroBase/
├── benchmarks/                  # 10-run empirical evaluation suite & JSON results
│   ├── run_evaluation_metrics_10runs.py
│   ├── evaluation_results_10runs.json
│   └── evaluation_metrics_chart.png
├── data/                        # Local SQLite WAL database, profiles, & audit trail
│   ├── astro_telemetry.db
│   ├── calibration_audit_trail.jsonl
│   └── channel_profiles/        # Stand-specific channel aliasing profiles
├── docs/                        # Engineering manuals, FMEA, scorecard, specs, and release notes
│   ├── SOP-ASTRO-001_Operator_Field_Manual.md
│   ├── USER_GUIDE.md
│   ├── FMEA_Software_Safety_Analysis.md
│   ├── RELEASE_SCORECARD.md
│   ├── RESIDUAL_LIMITATIONS.md
│   └── RELEASE_NOTES_v0.1.0.md
├── packaging/                   # PyInstaller spec & installer assets
├── reports/                     # Local gitignored PDF reports & certificates
├── sample_data/                 # Test datasets (7-phase hot-fire, external fixtures, SOURCES.md)
├── scripts/                     # Telemetry prep, commissioning, soak test, SBOM, installers, launchers
├── src/                         # Core Python package (astro_test)
└── tests/                       # 614 pytest verification tests (613 default + 1 perf)
```

---

## 14. Engineering Documentation

The following engineering documentation is tracked in the repository (PDF/PPTX deliverables are excluded via `.gitignore`):

1. **SOP-ASTRO-001 Operator Field Manual:**  
   [`docs/SOP-ASTRO-001_Operator_Field_Manual.md`](docs/SOP-ASTRO-001_Operator_Field_Manual.md)  
   *Draft SOP covering safety PLC interlocks, Universal Ingestion Wizard, LOD downsampling, In-Situ Zero-Tare, Mission Playback HUD, and troubleshooting matrix.*

2. **User Guide & Residual Limitations:**  
   [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) and [`docs/RESIDUAL_LIMITATIONS.md`](docs/RESIDUAL_LIMITATIONS.md)  
   *Quickstart operations workflow, hardware validation status (`MockDaqmxBackend`), ML scope boundaries, and known limitations.*

3. **FMEA & Release Scorecard:**  
   [`docs/FMEA_Software_Safety_Analysis.md`](docs/FMEA_Software_Safety_Analysis.md) and [`docs/RELEASE_SCORECARD.md`](docs/RELEASE_SCORECARD.md)  
   *Software safety failure-mode analysis, requirements coverage, and draft verification scorecard.*
