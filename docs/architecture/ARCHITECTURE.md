# ASTRO-TEST — System Architecture & Component Design

**Document ID:** ARCH-ASTRO-002  
**Version:** 2.0.0-FREEZE  
**Status:** APPROVED SYSTEM ARCHITECTURE  
**Date:** 21 November 2026  
**Governing Specification:** ASTRO_TEST_Development_Ready_Master_Specification_v2.0 (Doc ID: `ASTRO-MASTER-PY-DAQ-002`)  
**Lead Architect:** Lead Software Architect & Systems Engineer  
**Project Owner:** Pratik Jawale  

---

## 1. Architectural Principles & Invariants

ASTRO-TEST is architected as an offline-first Windows 11 x64 desktop modular monolith. It is governed by six immutable architectural invariants:

1. **Strict Read-Only Acquisition Boundary (REQ-SAFE-001, REQ-SAFE-002):**  
   The application is strictly passive. No actuator, valve, relay, ignition, motor, or physical equipment control commands exist in code, UI, or plugin APIs. All alarm events and ML indicators are strictly advisory monitoring notices.
2. **Measurement Immutability (REQ-DATA-001):**  
   Raw acquired measurements are append-only. They are permanently shielded from updates and deletions by database triggers and filesystem permissions. Derived engineering values (calibrated, filtered, resampled) are stored in separate tables/files with complete algorithm and parameter lineage.
3. **Queue-Decoupled Pipeline (REQ-ACQ-001):**  
   Acquisition, validation, persistence, live plotting, and reporting execute on separate threads isolated by bounded memory queues. Ingestion never waits on disk writes, UI painting, or ML evaluation.
4. **Deterministic Reproducibility:**  
   Given identical input streams, configuration snapshots, and random seeds, test runs, signal transforms, and reports reproduce bit-for-bit.
5. **Decoupled Channel Identity (REQ-CHAN-001):**  
   Channel identity relies on immutable internal IDs. Operator-facing display names can be edited freely without breaking foreign keys, historical runs, or workspace layouts.
6. **Zero Microservices / Single-Process Monolith:**  
   To maximize deterministic real-time performance on Windows 11 x64, the application runs as a cohesive single desktop process. No cloud services, external message brokers (Kafka/RabbitMQ), or multi-container stacks are permitted.

---

## 2. High-Level Modular Monolith Architecture

```mermaid
flowchart TD
    subgraph UI_LAYER["UI Shell Layer (PySide6 / Qt 6.12.0)"]
        MW["MainWindow & Dockable Workspace Manager"]
        WIDGETS["12-Widget Catalogue<br>(Time Recorder, XY, FFT, Meters, Alarms)"]
        MW --> WIDGETS
    end

    subgraph APP_SERVICE_LAYER["Application Services Layer"]
        RUN_SVC["RunLifecycleService<br>(ARM, START, STOP, FINALIZE)"]
        ACQ_SVC["AcquisitionService<br>(Device Session Ownership)"]
        TRIG_SVC["TriggerService<br>(Pre/Post Ring Buffer)"]
        EXP_SVC["InterchangeService<br>(CSV, MDF4, Parquet)"]
        REP_SVC["ReportService<br>(ReportLab PDF Builder)"]
    end

    subgraph DOMAIN_LAYER["Core Domain Layer (Pure Python)"]
        ENTITIES["Entities & Value Objects<br>(Run, Channel, Sensor, Calibration, Manifest)"]
        CONTRACTS["Data Contracts & DTOs<br>(SampleChunkContract, TimebaseDescriptor)"]
        STATE_MCH["Acquisition & Run State Machines"]
    end

    subgraph PIPELINE_LAYER["Acquisition & Pipeline Layer (Dedicated Worker Threads)"]
        INGEST_Q["Bounded Ingestion Queue<br>(Capacity: 50,000 Chunks)"]
        VAL_ENG["Validation Engine<br>(Monotonic Clocks, Rail Checks, Flags)"]
        RING_BUF["Pre/Post Trigger Circular Ring Buffer"]
        INGEST_Q --> VAL_ENG --> RING_BUF
    end

    subgraph ADAPTER_LAYER["Device Adapters Layer (Read-Only)"]
        ADAPT_IF["AcquisitionAdapter Protocol<br>(Strict Allowlist, No Actuation)"]
        SIM_ADAPT["Deterministic Synthetic Simulator"]
        CSV_ADAPT["CSV Replay Adapter (Wide/Tall Auto-Unpivot)"]
        NI_ADAPT["NIDaqmxAdapter<br>(cDAQ-9177/9187/9189 + C Series Modules)"]
        SIM_ADAPT --> ADAPT_IF
        CSV_ADAPT --> ADAPT_IF
        NI_ADAPT --> ADAPT_IF
    end

    subgraph STORAGE_LAYER["Persistence & Storage Layer"]
        SQLITE_DB["SQLite 3 Database (WAL Mode)<br>14 Tables, Metadata, Run Manifests, Triggers"]
        RAW_STORE["Append-Only Raw Chunk Store<br>(Fast Binary Chunks + Cryptographic SHA-256)"]
        RECOVER_JNL["Recovery Journal<br>(Unfinished Run & Crash Detection)"]
    end

    subgraph DSP_ML_LAYER["Processing & Advisory Analytics Layer"]
        DSP_ENG["SciPy DSP Engine<br>(Butterworth/Bessel, Welch PSD, FFT, Integration)"]
        ENG_CALC["Engineering Formulas<br>(Hoop/Axial Stress, Thermal Expansion, G1-G5 Gates)"]
        ADV_ML["Advisory ML Engine<br>(Isolation Forest, Rolling Z-Score / MAD)"]
    end

    %% Dependency Connections
    UI_LAYER --> APP_SERVICE_LAYER
    APP_SERVICE_LAYER --> DOMAIN_LAYER
    APP_SERVICE_LAYER --> PIPELINE_LAYER
    ADAPT_IF --> INGEST_Q
    PIPELINE_LAYER --> STORAGE_LAYER
    APP_SERVICE_LAYER --> STORAGE_LAYER
    APP_SERVICE_LAYER --> DSP_ML_LAYER
```

---

## 3. Dependency Direction Rules

Layer coupling strictly follows the Dependency Inversion Principle:
* **UI Shell** depends on **Application Services** and **Domain Contracts**. UI never directly executes database transactions or accesses hardware drivers.
* **Application Services** orchestrate workflows by invoking interfaces/ports implemented by **Device Adapters**, **Storage Repositories**, and **DSP Processors**.
* **Domain Model** consists of pure Python classes, entities, and Pydantic DTOs. Domain code must **never** import `PySide6`, `SQLAlchemy`, vendor SDKs (`nidaqmx`), or UI widgets.
* **Device Adapters** implement the read-only `AcquisitionAdapter` protocol and communicate with hardware/files. Adapters must never import UI code.
* **Storage** implements repository interfaces for SQLite and binary chunk stores. Storage must never depend on plotting or ML libraries.

---

## 4. Acquisition State Machine

The acquisition lifecycle is governed by an explicit finite state machine with strict transition guards:

```mermaid
stateDiagram-v2
    [*] --> DISCONNECTED
    DISCONNECTED --> CONNECTING : connect(device_id)
    CONNECTING --> READY : device_initialized
    CONNECTING --> ERROR : connection_failed
    
    READY --> ARMED : arm_run(run_config)
    READY --> DISCONNECTING : disconnect()
    
    ARMED --> ACQUIRING : start_acquisition()
    ARMED --> READY : disarm()
    
    ACQUIRING --> STOPPING : stop_acquisition()
    ACQUIRING --> ERROR : hardware_fault / buffer_overflow
    ACQUIRING --> RECOVERING : transient_disconnect
    
    RECOVERING --> READY : reconnected
    RECOVERING --> ERROR : recovery_timeout
    
    STOPPING --> FINALIZING : producers_drained
    
    FINALIZING --> COMPLETE : manifest_verified_committed
    FINALIZING --> INCOMPLETE : data_loss_or_unresolved_error
    
    ERROR --> RECOVERING : attempt_reconnect
    ERROR --> DISCONNECTED : abort_session
    
    COMPLETE --> [*]
    INCOMPLETE --> [*]
    DISCONNECTING --> DISCONNECTED
```

### State Definitions & Guards:
1. **DISCONNECTED:** No hardware session or file handle is open.
2. **CONNECTING:** Hardware capability discovery, module detection, and firmware handshake.
3. **READY:** Device configured; channels mapped; idle waiting for run configuration.
4. **ARMED:** Run metadata, sensor calibration references, and trigger rules validated.
5. **ACQUIRING:** Streaming samples into the bounded ingestion queue.
6. **STOPPING:** Stop command issued; acquisition loops cease; in-flight queues drain.
7. **FINALIZING:** Raw chunks flushed, SHA-256 checksums calculated, run manifest signed.
8. **COMPLETE:** All chunks persisted without loss; run manifest committed to SQLite.
9. **INCOMPLETE:** Run ended abnormally, buffer overflow occurred, or uncommitted chunks detected.
10. **ERROR:** Hardware fault, driver exception, or unhandled pipeline error.
11. **RECOVERING:** Attempting hardware reconnection; data continuity is NOT claimed.

---

## 5. Hardware Integration Architecture (NI cDAQ Baseline)

Physical hardware integration is standardized on National Instruments CompactDAQ:

```mermaid
flowchart TD
    subgraph HARDWARE["National Instruments CompactDAQ Chassis"]
        USB["cDAQ-9177 (USB 2.0/USB-C)"]
        ETH["cDAQ-9187 (Gigabit Ethernet)"]
        TSN["cDAQ-9189 (TSN Ethernet IEEE 802.1AS)"]
    end

    subgraph MODULES["C Series I/O Modules"]
        M1["NI 9205: 32-ch Voltage (±10V, 250 kS/s)"]
        M2["NI 9213: 16-ch Thermocouple (75 S/s, CJC)"]
        M3["NI 9237: 4-ch Bridge/Strain (50 kS/s/ch)"]
        M4["NI 9216/9217: 8/4-ch RTD Temp (PT100/PT1000)"]
        M5["NI 9234: 4-ch IEPE Vibration (51.2 kS/s/ch)"]
    end

    subgraph RUNTIME["NI-DAQmx Windows Runtime"]
        DLL["nicaiu.dll (C Driver Library)"]
        WRAPPER["nidaqmx Python Package (ctypes)"]
        DLL --> WRAPPER
    end

    subgraph READ_ONLY_ADAPTER["NIDaqmxAdapter (Strict Read-Only Boundary)"]
        AI_ONLY["Read-Only Task Wrapper<br>• Task.ai_channels.add_ai_*()<br>• Task.timing.cfg_samp_clk_timing()<br>• Task.read()"]
        PROHIBIT["Prohibited & Blocked:<br>• ao_channels (Analog Output)<br>• do_channels (Digital Output)<br>• co_channels (Counter Output)<br>• Relays / Actuators"]
    end

    HARDWARE --- MODULES
    MODULES --> DLL
    WRAPPER --> AI_ONLY
    AI_ONLY --> INGEST_PIPE["ASTRO-TEST Ingestion Pipeline"]
```

### Read-Only Protocol Definition:
```python
from typing import Protocol, Optional
from astro_test.domain.entities import (
    DeviceDescriptor, ConnectionInfo, DeviceCapabilities,
    InputConfiguration, AppliedConfiguration, SampleChunkContract,
    DeviceDiagnostics
)

class AcquisitionAdapter(Protocol):
    """
    Strictly read-only hardware/source adapter interface.
    No actuation, relay, valve, or output channel methods exist.
    """
    def enumerate_devices(self) -> list[DeviceDescriptor]: ...
    def connect(self, device_id: str) -> ConnectionInfo: ...
    def read_capabilities(self) -> DeviceCapabilities: ...
    def configure_input_channels(self, config: InputConfiguration) -> AppliedConfiguration: ...
    def start_acquisition(self) -> None: ...
    def read_chunk(self, timeout_s: float) -> Optional[SampleChunkContract]: ...
    def stop_acquisition(self) -> None: ...
    def disconnect(self) -> None: ...
    def diagnostics(self) -> DeviceDiagnostics: ...
```

---

## 6. Pre/Post Trigger Ring Buffer Architecture (REQ-TRIG-001)

To capture transient events (e.g. pressure spikes, ignition transients, valve seating acoustics) without losing precursor data:

```mermaid
flowchart LR
    STREAM["Live Ingested Samples"] --> RING["Circular Ring Buffer<br>(Holds T_pre * Fs samples)"]
    STREAM --> EVAL["Trigger Rule Evaluator<br>(Edge, Window, Slope, Pulse)"]
    
    EVAL --"Trigger Condition Met"--> LATCH["Trigger Latch Event<br>(Timestamp, Sequence No)"]
    LATCH --> FREEZE["Snapshot Pre-Trigger Slice<br>from Ring Buffer"]
    STREAM --> POST["Stream Post-Trigger Samples<br>for T_post duration"]
    
    FREEZE --> COMBINE["Contiguous Triggered Event Record"]
    POST --> COMBINE
    COMBINE --> STORE["Trigger Event Manifest & Storage"]
```

### Supported Trigger Types:
1. **Rising Edge:** Signal crosses threshold $\theta$ with positive slope: $x[n-1] < \theta \le x[n]$.
2. **Falling Edge:** Signal crosses threshold $\theta$ with negative slope: $x[n-1] > \theta \ge x[n]$.
3. **Window Enter / Exit:** Signal transitions into or out of bounded interval $[\theta_{\min}, \theta_{\max}]$.
4. **Pulse Width:** Signal remains beyond threshold for duration $T_{\min} \le \Delta t \le T_{\max}$.
5. **Slope ($dV/dt$):** First derivative exceeds rate threshold: $\frac{\Delta x}{\Delta t} \ge \dot{x}_{\text{threshold}}$.
6. **Delta:** Magnitude change within rolling window $W$ exceeds threshold: $|x[n] - x[n-W]| \ge \Delta_{\text{threshold}}$.

---

## 7. Dual-Tier Storage Architecture (REQ-DATA-001, REQ-DATA-002)

To satisfy both relational metadata integrity and ultra-high-rate DAQ throughput:
* **Tier 1: Relational Metadata Database (SQLite 3 WAL Mode)**  
  Stores project definitions, runs, channels, sensors, calibration records, alarm rules, events, run annotations, analysis recipes, reports, and append-only audit logs. Enforces foreign keys (`PRAGMA foreign_keys=ON;`) and append-only triggers on raw measurements and audit logs (`prevent_raw_update`, `prevent_raw_delete`, `prevent_audit_update`, `prevent_audit_delete`; guards against accidental SQL edits, not hash-chained).
* **Tier 2: High-Speed Chunk Store (Binary / Parquet / MDF4)**  
  Stores contiguous numeric measurement arrays (`SampleChunkContract`) with SHA-256 cryptographic digests. Prevents SQLite row-overhead bottlenecks when acquiring $> 100,000\text{ samples/sec}$.
* **Run Manifests & Recovery Journal:**  
  On test completion, writes an immutable `run_manifest.json` linking all database rows and raw binary chunk hashes. On startup, the recovery journal verifies whether any unfinalized runs exist due to sudden power loss or process crash.

---

## 8. User Interface & 12-Widget Catalogue (REQ-UI-001)

The desktop shell utilizes PySide6 (Qt 6.12.0) with dockable, versioned JSON workspaces (`QDockWidget` hierarchy). 

### 12-Widget Catalogue:
1. **Time Recorder:** Multi-trace scientific strip chart powered by `pyqtgraph`, supporting zoom, pan, common time cursors, and engineering units.
2. **XY Plot:** Parametric phase/cross-channel plot (e.g., Pressure vs. Temperature, Stress vs. Strain).
3. **Digital Meter:** High-contrast numerical indicator showing instantaneous value, min, max, RMS, and quality flag status.
4. **Bar / Thermometer:** Vertical/horizontal visual level meter with informational warning and alarm threshold markers.
5. **FFT / PSD Spectrum Analyzer:** Live spectral density plot using Welch's periodogram with peak frequency cursor readouts.
6. **Data Grid / Table:** Scrollable real-time tabular sample display with column sorting and freeze functionality.
7. **Event Timeline:** Chronological waterfall display showing alarms, trigger activations, clock resets, and operator annotations.
8. **Channel Health Matrix:** Grid displaying sensor health, SNR, drift, dropout status, and calibration validity.
9. **Run Summary Card:** Live status card displaying run ID, elapsed time, total samples acquired, and packet drop counters.
10. **Calibration Inspector:** Sensor calibration viewer displaying calibration certificates, expiration dates, and polynomial curves.
11. **Scope / Trigger View:** Oscilloscope-style triggered waveform display with pre-trigger and post-trigger windows.
12. **Diagnostics & System Log:** Real-time health view showing queue depths, memory usage (RSS), disk write latency, and CPU load.

---

## 9. Security, Privacy & Threat Model (REQ-SEC-001)

### STRIDE Threat Evaluation:
* **Spoofing:** Device identifiers and serial numbers are validated upon connection. Synthetic and replay sources are explicitly flagged (`quality_status |= 0x1000` / `0x2000`).
* **Tampering:** SQLite triggers `prevent_raw_update` and `prevent_raw_delete` raise database exceptions on any modification attempt. Raw chunk stores use cryptographic SHA-256 checksums verified during export.
* **Repudiation:** Append-only `audit_log` records all operator actions, run state transitions, calibration selections, and configuration changes with timestamps and user references.
* **Information Disclosure:** Offline-first architecture. Zero telemetry uploads or network outbound connections. Log bundles and export files sanitize sensitive local system paths.
* **Denial of Service:** Ingestion and persistence queues are strictly bounded. Slow disk writes trigger visible backpressure and mark runs incomplete rather than exhausting system RAM.
* **Elevation of Privilege:** No plugin, script, or configuration file can execute arbitrary OS shell commands, access private system APIs, or invoke hardware actuation endpoints.
