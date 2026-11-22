# ASTRA-TEST — Requirements Traceability Matrix (RTM)

**Document ID:** RTM-ASTRA-002  
**Version:** 2.0.0-FREEZE  
**Status:** STAGE 1 DESIGN FREEZE  
**Date:** 21 November 2026  
**Governing Specification:** ASTRA_TEST_Development_Ready_Master_Specification_v2.0 (Doc ID: `ASTRA-MASTER-PY-DAQ-002`)  
**Lead Architect:** Lead Software Architect & Systems Engineer  
**Project Owner:** Pratik Jawale  

---

## 1. Traceability Matrix Structure & Status Definitions

This matrix establishes end-to-end traceability between the governing Master Specification v2.0 requirements, the source code architecture, test evidence, and staged delivery milestones.

### Status Definitions:
* **IMPLEMENTED / VERIFIED:** Source code implemented and verified by automated passing test cases in the baseline test suite.
* **PARTIAL / GAP IDENTIFIED:** Baseline functionality exists, but specific gaps identified in the audit must be resolved in an upcoming stage.
* **PLANNED (STAGE N):** Requirement fully specified and scheduled for implementation in designated Stage N.
* **HARDWARE BLOCKED:** Implementation blocked pending physical DAQ hardware, wiring, and certified calibration sensors.

---

## 2. Master Requirements Traceability Table

| Requirement ID | Priority | Requirement Summary | Source Code Modules | Automated Test Verification | Status | Staged Milestone |
| :--- | :---: | :--- | :--- | :--- | :---: | :---: |
| **REQ-SAFE-001** | **P0** | No actuator, valve, relay, or control interface in application API or adapters. | `src/astra_test/domain/ports/acquisition.py`, `src/astra_test/acquisition/adapters/` | `tests/unit/test_safety_boundary.py`, negative API scans | **IMPLEMENTED / VERIFIED** | Stage 0 / Verified Baseline |
| **REQ-SAFE-002** | **P0** | ML and alarm outputs are strictly advisory; no automatic shutdown or test control. | `src/astra_test/events/alarm_engine.py`, `src/astra_test/ml/` | `tests/unit/test_alarm_engine.py`, `tests/unit/test_ml_isolation_forest.py` | **IMPLEMENTED / VERIFIED** | Stage 0 / Verified Baseline |
| **REQ-DATA-001** | **P0** | Raw measurements are append-only; separate storage for derived values. | `src/astra_test/storage/repository.py`, `src/astra_test/storage/schema.py` | `tests/integration/test_stage4_persistence.py`, `tests/unit/test_stage4_hardening.py` | **IMPLEMENTED / VERIFIED** | Stage 4 (Persistence Hardening) |
| **REQ-DATA-002** | **P0** | Every run has a durable manifest, completion state, and crash recovery. | `src/astra_test/storage/repository.py`, `src/astra_test/services/recovery_service.py` | `tests/integration/test_stage4_persistence.py`, `tests/unit/test_stage4_hardening.py` | **IMPLEMENTED / VERIFIED** | Stage 4 (Persistence Hardening) |
| **REQ-CHAN-001** | **P0** | Channel IDs are stable and independent of display names. | `src/astra_test/contracts/channel.py`, `src/astra_test/storage/repository.py` | `tests/unit/test_csv_channel_integrity.py` | **IMPLEMENTED / VERIFIED** | Stage 3 (CSV & Channel Integrity) |
| **REQ-IMP-001** | **P0** | Wide and tall CSV imports support explicit mapping, preview, and auto-registration. | `src/astra_test/acquisition/csv_replay.py`, `src/astra_test/interchange/csv_importer.py` | `tests/unit/test_csv_channel_integrity.py` | **IMPLEMENTED / VERIFIED** | Stage 3 (CSV & Channel Integrity) |
| **REQ-TIME-001** | **P1** | Device, host-receive, monotonic timestamps, and IEEE 802.1AS TSN timebases are preserved. | `src/astra_test/contracts/measurement.py`, `src/astra_test/acquisition/adapters/tsn_sync.py` | `tests/unit/test_stage10_timing_sensor.py`, `tests/unit/test_stage4_hardening.py` | **IMPLEMENTED / VERIFIED** | Stage 10 (Timing & TSN Synchronization) |
| **REQ-ACQ-001** | **P0** | Queue overflow and loss are explicit, visible, and logged as durable events. | `src/astra_test/acquisition/pipeline.py`, `src/astra_test/storage/worker.py` | `tests/integration/test_stage4_persistence.py`, `tests/unit/test_stage4_hardening.py` | **IMPLEMENTED / VERIFIED** | Stage 4 (Acquisition Hardening) |
| **REQ-TRIG-001** | **P1** | Pre/post capture boundaries are deterministic via circular ring buffer. | `src/astra_test/acquisition/ring_buffer.py`, `src/astra_test/events/trigger_engine.py` | `tests/unit/test_trigger_engine.py` | **IMPLEMENTED / VERIFIED** | Stage 5 (Trigger Engine) |
| **REQ-IO-001** | **P1** | Import/export includes ASAM MDF4 and Parquet with Interchange Loss Report. | `src/astra_test/interchange/mdf4_interchange.py`, `src/astra_test/interchange/parquet_interchange.py` | `tests/unit/test_mdf4_interchange.py`, `tests/unit/test_parquet_interchange.py`, `tests/unit/test_interchange_service.py` | **IMPLEMENTED / VERIFIED** | Stage 6 (File Interoperability) |
| **REQ-DSP-001** | **P1** | DSP recipes (FFT, PSD, filters, integration) are versioned, golden-tested, and reproducible. | `src/astra_test/analytics/signal_analyzer.py`, `src/astra_test/analytics/dsp_engine.py` | `tests/unit/test_signal_analysis.py`, `tests/unit/test_dsp_engine.py` | **IMPLEMENTED / VERIFIED** | Stage 7 (DSP Validation) |
| **REQ-UI-001** | **P1** | Workspaces are configurable, versioned JSON, and recoverable (12-widget catalog). | `src/astra_test/contracts/workspace.py`, `src/astra_test/ui/workspace/`, `src/astra_test/ui/widgets/` | `tests/unit/test_workspace_system.py`, `tests/unit/test_main_window_integration.py` | **IMPLEMENTED / VERIFIED** | Stage 8 (Workspace & UI System) |
| **REQ-ENG-001** | **P1** | Engineering calculations expose physical assumptions, G1-G5 validity gates, and sources. | `src/astra_test/materials/calculation_engine.py`, `src/astra_test/contracts/calculation.py` | `tests/unit/test_contracts_v2.py`, `tests/unit/test_dsp_engine.py` | **IMPLEMENTED / VERIFIED** | Stage 7 (DSP & Eng Validation) |
| **REQ-SEC-001** | **P1** | Offline installation, zero telemetry upload, reproducible environment, and SBOM. | `pyproject.toml`, `docs/sbom_cyclonedx.json`, wheel build | `tests/unit/test_stage13_release_hardening.py` | **IMPLEMENTED / VERIFIED** | Stage 13 (Release Hardening) |
| **REQ-REL-001** | **P1** | Release claims map directly to repeatable test evidence and tested hardware configs. | `docs/test-plans/`, `docs/scorecards/` | Full automated test suite + test report generation | **IMPLEMENTED / VERIFIED** | Continuous (All Stages) |

---

## 3. Sensor Registry & Calibration Traceability (SEN-01 to SEN-06)

| Requirement ID | Requirement Description | Target Module | Verification Method | Status | Milestone |
| :--- | :--- | :--- | :--- | :---: | :---: |
| **SEN-01** | Explicit sensor model, serial, transducer type, and channel mapping; no fabricated data. | `src/astra_test/domain/entities.py`, `src/astra_test/storage/repositories/sensor.py` | Model schema tests & null validation | **IMPLEMENTED / VERIFIED** | Stage 0 / Baseline |
| **SEN-02** | Range, sensitivity, excitation, wiring, bridge configuration, CJC recorded with evidence. | `src/astra_test/contracts/sensor.py` | Unit tests on `SensorContract` in `test_nidaqmx_adapter.py` | **IMPLEMENTED / VERIFIED** | Stage 9 (First Hardware Adapter) |
| **SEN-03** | Calibration records include cert ID, dates, polynomial coefficients, uncertainty, and hash. | `src/astra_test/storage/repositories/calibration.py` | Database schema & validation tests | **IMPLEMENTED / VERIFIED** | Stage 0 / Baseline |
| **SEN-04** | Expired or missing calibrations are visibly flagged; blocks unverified calculations. | `src/astra_test/services/calibration_service.py` | `tests/unit/test_stage10_timing_sensor.py` | **IMPLEMENTED / VERIFIED** | Stage 10 (Sensor Maturity) |
| **SEN-05** | Scaling is versioned and reproducible; changing scaling does not rewrite raw data. | `src/astra_test/pipeline/scaling.py` | Immutability regression tests | **IMPLEMENTED / VERIFIED** | Stage 4 (Persistence) |
| **SEN-06** | TEDS (IEEE 1451.4) support conditional on hardware; raw payload preserved. | `src/astra_test/acquisition/adapters/teds.py` | `tests/unit/test_stage10_timing_sensor.py` | **IMPLEMENTED / VERIFIED** | Stage 10 (Timing/Sensor) |

---

## 4. Hardware Integration Traceability (National Instruments Baseline)

| Hardware Component | Hardware Specification | Driver / Adapter Target | Test Verification | Status | Milestone |
| :--- | :--- | :--- | :--- | :---: | :---: |
| **NI cDAQ-9177** | 8-slot USB 2.0 / USB-C Desktop Chassis | `src/astra_test/acquisition/adapters/nidaqmx_adapter.py` | `test_chassis_discovery_and_device_descriptors` | **IMPLEMENTED / VERIFIED** | Stage 9 (First Hardware Adapter) |
| **NI cDAQ-9187** | 8-slot Gigabit Ethernet Chassis | `src/astra_test/acquisition/adapters/nidaqmx_adapter.py` | `test_chassis_discovery_and_device_descriptors` | **IMPLEMENTED / VERIFIED** | Stage 9 (First Hardware Adapter) |
| **NI cDAQ-9189** | 8-slot TSN Gigabit Ethernet Chassis | `src/astra_test/acquisition/adapters/nidaqmx_adapter.py` | `test_adapter_connection_and_capability_query` | **IMPLEMENTED / VERIFIED** | Stage 9 (First Hardware Adapter) |
| **NI 9205** | 32-ch SE / 16-ch DIFF Voltage ($\pm 10\text{ V}$) | `NIDaqmxVoltageChannel` | `test_ni_9205_voltage_channel_scaling` | **IMPLEMENTED / VERIFIED** | Stage 9 (First Hardware Adapter) |
| **NI 9213** | 16-ch Thermocouple (Types J,K,T,E,R,S,B,N, CJC) | `NIDaqmxThermocoupleChannel` | `test_ni_9213_thermocouple_cjc_temperature_compensation` | **IMPLEMENTED / VERIFIED** | Stage 9 (First Hardware Adapter) |
| **NI 9237** | 4-ch Bridge/Strain Gauge (50 kS/s/ch, Excitation) | `NIDaqmxStrainChannel` | `test_ni_9237_strain_bridge_balance_and_shunt_calibration` | **IMPLEMENTED / VERIFIED** | Stage 9 (First Hardware Adapter) |
| **NI 9216 / 9217**| 8-ch / 4-ch RTD Temperature (PT100/PT1000) | `NIDaqmxRTDChannel` | `test_ni_9216_rtd_callendar_van_dusen_curve_and_lead_compensation` | **IMPLEMENTED / VERIFIED** | Stage 9 (First Hardware Adapter) |
| **NI 9234** | 4-ch IEPE Vibration / Acoustic (51.2 kS/s/ch) | `NIDaqmxIEPEChannel` | `test_ni_9234_iepe_ac_coupling_and_dynamic_scaling` | **IMPLEMENTED / VERIFIED** | Stage 9 (First Hardware Adapter) |

---

## 5. Non-Functional Requirements (NFR) Traceability

| NFR ID | Target Metric | Measured Baseline (Commit `c360114`) | Verification Script / Test | Status |
| :--- | :--- | :--- | :--- | :---: |
| **NFR-PERF-001** | Ingestion Rate $\ge 1,000\text{ samples/sec}$ | **3,913.47 samples/sec** (exceeds SLA by 291%) | `test_high_throughput_storage_sla_benchmark` | **VERIFIED** |
| **NFR-PERF-002** | SQLite Batch Write Latency $< 25.0\text{ ms}$ | **4.60 ms** (mean) / **21,742 samples/sec** batch rate | Direct SQLite WAL benchmark | **VERIFIED** |
| **NFR-PERF-003** | UI Plot Refresh Rate $= 30\text{ Hz}$ | **30 Hz** PyQtGraph timer with downsampling | `test_live_monitoring_view.py` | **VERIFIED** |
| **NFR-MEM-001** | Application Heap Memory $< 250\text{ MB}$ RSS | **177.33 MB** peak heap during 50k sample run | `tracemalloc` benchmark | **VERIFIED** |
| **NFR-REL-001** | Zero data corruption on abnormal termination | Zero corruption; DB integrity check passes | `test_database_backup_and_recovery.py` | **VERIFIED** |
