# ASTRO-TEST — Explicit Residual Limitations & Operational Boundaries

**Document ID:** LIM-ASTRO-001  
**Version:** 0.1.0-PROTOTYPE  
**Date:** 22 November 2026  
**Governing Specification:** `ASTRO_TEST_Development_Ready_Master_Specification_v2.0.pdf` (Page 18 Exit Gate, Section 15, Section 26)  
**Classification:** Controlled Operational Safety & System Boundary Document  
**Author:** Pratik Jawale (Draft, unreviewed)  

---

## 1. Scope & Purpose

In accordance with the Release Readiness Gate (*"release scorecard signed; all residual limitations explicit"*), this document formally identifies, enumerates, and defines the technical boundaries, unverified operational zones, hardware limitations, and non-negotiable safety restrictions of ASTRO-TEST v0.1.0 (Prototype).

Engineers, test conductors, and operators **must review and respect these boundaries** prior to deploying ASTRO-TEST on any rocket test stand, pressure vessel test bay, or thermal-vacuum facility.

---

## 2. Master Residual Limitations Register

### 2.1 Hardware Safety & Actuation Prohibition (`REQ-SAFE-001`, `REQ-SAFE-002`)
* **Strict Read-Only Acquisition:** ASTRO-TEST contains **zero actuator, valve, relay, or motor control endpoints**. It possesses no hardware commanding authority.
* **Prohibited Safety Authority:** ASTRO-TEST must **NEVER** be relied upon as an emergency shutdown, abort, or interlock system. Hardware safety interlocks must operate independently on certified, deterministic PLC/FPGA hardware.
* **Non-Controlling Sequencer:** The operational workflow sequencer (`NonControllingSequencer`) guides human operator checklists only. Any attempt to invoke hardware actuation raises a non-negotiable safety `RuntimeError`.

### 2.2 National Instruments Hardware Adapter Scope
* **Implemented Target Models (Simulated Backend Only):** Hardware acquisition via NI-DAQmx is implemented and tested against a simulated NI-DAQmx backend (`MockDaqmxBackend`); not yet run on physical hardware. Target models:
  - Chassis: NI CompactDAQ Ethernet/USB (cDAQ-9177, cDAQ-9187, cDAQ-9189).
  - Modules: NI 9205 (Voltage), NI 9213 (Thermocouple), NI 9237 (Bridge/Strain), NI 9216/9217 (RTD), NI 9234 (IEPE Vibration).
* **Unsupported Hardware:** PXI/PXIe chassis, SCXI chassis, FieldPoint, and third-party unsupported proprietary DAQ hardware are **not supported** in v0.1.0 (Prototype).
* **Driver Prerequisite:** Hardware streaming requires the National Instruments NI-DAQmx Runtime driver (v21.0 or higher) installed on the host OS. When the driver or chassis is absent, ASTRO-TEST gracefully falls back to deterministic simulation.

### 2.3 Timing & Synchronization Boundaries
* **Hardware Clock Precision:** Physical hardware timebase synchronization is bounded by the capabilities of the connected NI cDAQ chassis (internal chassis master timebase, or IEEE 802.1AS TSN where supported by cDAQ-9189).
* **Software Skew Monitoring:** Software channel synchronization between distinct hardware adapters is quantified via sliding-window cross-correlation and timestamp drift estimators. It is monitored as an advisory metric and does not constitute a certified nanosecond-accurate hardware PTP clock.
* **Clock Domain Separation:** Device timestamps, host-receive timestamps, and monotonic ingestion clocks are strictly stored as distinct fields in `MeasurementRecord` and never conflated.

### 2.4 Machine Learning & Prognostics Boundaries (`Section 15`)
* **Advisory Decision Support Only:** Isolation Forest and Statistical Z-Score anomaly detectors are exploratory tools. Anomaly scores do not represent physical component failure probabilities or structural risk.
* **Prognostics / RUL Blocked:** Remaining Useful Life (RUL) and component degradation forecasting are strictly **BLOCKED** (`PrognosticsBlockedError`). ASTRO-TEST prohibits unvalidated failure prediction in the absence of certified multi-run flight failure datasets.
* **Run-Level Partitioning:** Models must be trained on distinct, clean baseline runs (`is_held_out = True`). Same-run evaluation is flagged as exploratory self-evaluation with sample leakage present.
* **Lenient Event Metric & Single-Seed Synthetic Tests:** `ModelEvaluator.evaluate` counts an injected fault interval as "caught" if even one sample in the interval is flagged; furthermore, synthetic detector checks used a single seed (`random_state=42`) and should be treated as indicative only.

### 2.5 Storage & Ingestion Performance Boundaries
* **Measured Stream & Persistence Throughput:** In-memory stream-sink buffer writes tested at 32 channels × 50 kS/s in a 160,000-sample burst (< 25 ms per 16,000-sample batch); SQLite WAL batched persistence measured at 25,457.66 records/s mean across 10 trials (range 18,507.36–34,146.18 records/s; best 34,146.18 records/s) in `benchmarks/evaluation_results_10runs.json`. Workloads exceeding 100,000 samples/sec may encounter bounded queue drops under slow disk I/O.
* **Queue Overflow Accounting:** When bounded ingestion queues (capacity 50,000 samples) experience backpressure, samples are counted and logged as `QUEUE_OVERFLOW` audit events. ASTRO-TEST never silently drops data.
* **Database Concurrency:** Storage relies on SQLite WAL mode (`PRAGMA journal_mode = WAL`). Multi-threaded reads are concurrent; writes are serialized via `DatabaseManager` connection locks.

### 2.6 Engineering Calculations & Physical Stress Validity
* **Thin-Wall Cylinder Assumptions:** Hoop and axial stress calculations (`CalculationEngine`) assume thin-wall pressure vessel mechanics ($r/t \ge 10$). Thick-walled cylinders ($r/t < 10$) violate Gate G1 and will trigger calculation rejection.
* **Temperature Validity Envelope:** Thermal expansion formulas require inputs within calibrated range ($-200^\circ\text{C}$ to $+800^\circ\text{C}$). Values outside trigger Gate G4 rejection.
* **Material Traceability:** Calculations require known materials (Inconel 718, SS 316L, Al 6061-T6, Ti-6Al-4V) from the immutable material registry.

---

## 3. Document Provenance & Status

**Prepared by:** Pratik Jawale.  
**Status:** Draft, unreviewed (prototype operational boundaries; not independently certified or hardware-tested).  
*Date: 22 November 2026*
