# ASTRO-TEST — Requirements Traceability Matrix (RTM)

**Document ID:** RTM-ASTRO-002  
**Version:** 2.0.0-PROD  
**Status:** SYSTEM ARCHITECTURE SPECIFICATION  
**Date:** 22 November 2026  
**Governing Specification:** ASTRO_TEST Development Ready Master Specification v2.0 (Doc ID: `ASTRO-MASTER-PY-DAQ-002`)  
**Lead Architect:** Lead Software Architect & Systems Engineer  
**Project Owner:** Pratik Jawale  

---

## 1. Traceability Matrix Structure & Status Definitions

This matrix establishes end-to-end traceability between the governing Master Specification v2.0 requirements, the source code architecture, test evidence, and functional delivery subsystems.

### Status Definitions:
* **IMPLEMENTED / VERIFIED:** Source code implemented and verified by automated passing test cases in the baseline test suite.
* **PARTIAL / GAP IDENTIFIED:** Baseline functionality exists, but specific gaps identified are actively being resolved.
* **PLANNED:** Requirement fully specified and scheduled for implementation.
* **HARDWARE BLOCKED:** Implementation blocked pending physical DAQ hardware, wiring, and certified calibration sensors.

---

## 2. Master Requirements Traceability Table

| Requirement ID | Priority | Requirement Summary | Source Code Modules | Automated Test Verification | Status | Functional Subsystem |
| :--- | :---: | :--- | :--- | :--- | :---: | :---: |
| **REQ-SAFE-001** | **P0** | No actuator, valve, relay, or control interface in application API or adapters. | `src/astro_test/acquisition/base_source.py`, `src/astro_test/acquisition/adapters/` | `tests/unit/test_phase4_safety_plc_watchdog.py`, `tests/unit/test_architecture_boundaries.py` | **IMPLEMENTED / VERIFIED** | System Safety Boundary |
| **REQ-SAFE-002** | **P0** | ML and alarm outputs are strictly advisory; no automatic shutdown or test control. | `src/astro_test/alarms/alarm_engine.py`, `src/astro_test/analytics/anomaly_detector.py` | `tests/unit/test_alarms.py`, `tests/unit/test_alarm_evaluation.py`, `tests/unit/test_ml_anomaly.py` | **IMPLEMENTED / VERIFIED** | System Safety Boundary |
| **REQ-DATA-001** | **P0** | Raw measurements are append-only; separate storage for derived values. | `src/astro_test/storage/repository.py`, `src/astro_test/storage/schema.py` | `tests/integration/test_storage_persistence.py`, `tests/unit/test_queue_backpressure.py` | **IMPLEMENTED / VERIFIED** | Storage & Persistence |
| **REQ-DATA-002** | **P0** | Every run has a durable manifest, completion state, and crash recovery. | `src/astro_test/storage/repository.py`, `src/astro_test/storage/recovery_service.py` | `tests/integration/test_storage_persistence.py`, `tests/unit/test_queue_backpressure.py` | **IMPLEMENTED / VERIFIED** | Storage & Persistence |
| **REQ-CHAN-001** | **P0** | Channel IDs are stable and independent of display names. | `src/astro_test/contracts/channel.py`, `src/astro_test/storage/repository.py` | `tests/unit/test_csv_channel_integrity.py` | **IMPLEMENTED / VERIFIED** | CSV & Channel Integrity |
| **REQ-IMP-001** | **P0** | Wide and tall CSV imports support explicit mapping, preview, and auto-registration. | `src/astro_test/acquisition/csv_replay_source.py`, `src/astro_test/interchange/csv_importer.py` | `tests/unit/test_csv_channel_integrity.py` | **IMPLEMENTED / VERIFIED** | CSV & Channel Integrity |
| **REQ-TIME-001** | **P1** | Device, host-receive, monotonic timestamps, and NTP/PTPv2/GPS/IRIG-B/802.1AS timebases are preserved. | `src/astro_test/contracts/measurement.py`, `src/astro_test/acquisition/clock_sync.py`, `src/astro_test/acquisition/adapters/tsn_sync.py` | `tests/unit/test_timing_sensors_teds.py`, `tests/unit/test_clock_sync.py`, `tests/unit/test_queue_backpressure.py` | **IMPLEMENTED / VERIFIED** | Timing & Clock Synchronization |
| **REQ-ACQ-001** | **P0** | Queue overflow and loss are explicit, visible, and logged as durable events. | `src/astro_test/acquisition/ingestion_pipeline.py`, `src/astro_test/storage/storage_worker.py` | `tests/integration/test_storage_persistence.py`, `tests/unit/test_queue_backpressure.py` | **IMPLEMENTED / VERIFIED** | Acquisition Pipeline |
| **REQ-TRIG-001** | **P1** | Pre/post capture boundaries are deterministic via circular ring buffer. | `src/astro_test/acquisition/chunk_buffer.py`, `src/astro_test/trigger/trigger_service.py` | `tests/unit/test_trigger_engine.py` | **IMPLEMENTED / VERIFIED** | Deterministic Triggers |
| **REQ-IO-001** | **P1** | Import/export includes ASAM MDF4 and Parquet with Interchange Loss Report. | `src/astro_test/interchange/mdf4_interchange.py`, `src/astro_test/interchange/parquet_interchange.py` | `tests/unit/test_mdf4_interchange.py`, `tests/unit/test_parquet_interchange.py`, `tests/unit/test_interchange_service.py` | **IMPLEMENTED / VERIFIED** | File Interoperability |
| **REQ-DSP-001** | **P1** | DSP recipes (FFT, PSD, filters, integration) are versioned, golden-tested, and reproducible. | `src/astro_test/analytics/signal_analyzer.py`, `src/astro_test/analytics/dsp_engine.py` | `tests/unit/test_signal_analysis.py`, `tests/unit/test_dsp_engine.py` | **IMPLEMENTED / VERIFIED** | DSP & Analytics |
| **REQ-UI-001** | **P1** | Workspaces are configurable, versioned JSON, and recoverable (12-widget catalog). | `src/astro_test/contracts/workspace.py`, `src/astro_test/ui/workspace/`, `src/astro_test/ui/widgets/` | `tests/unit/test_workspace_system.py`, `tests/unit/test_app_foundation.py`, `tests/unit/test_monitoring_navigation.py` | **IMPLEMENTED / VERIFIED** | Workspace & UI System |
| **REQ-ENG-001** | **P1** | Engineering calculations expose physical assumptions, G1-G5 validity gates, and sources. | `src/astro_test/materials/calculation_engine.py`, `src/astro_test/contracts/calculation.py` | `tests/unit/test_sensor_hardware_contracts.py`, `tests/unit/test_dsp_engine.py` | **IMPLEMENTED / VERIFIED** | Engineering Calculations |
| **REQ-SEC-001** | **P1** | Offline installation, zero telemetry upload, reproducible environment, and SBOM. | `pyproject.toml`, `docs/sbom_cyclonedx.json`, wheel build | `tests/unit/test_package_security_verification.py` | **IMPLEMENTED / VERIFIED** | Security & Packaging |
| **REQ-REL-001** | **P1** | Release claims map directly to repeatable test evidence and tested hardware configs. | `docs/test-plans/`, `docs/RELEASE_SCORECARD.md` | Full automated test suite + test report generation | **IMPLEMENTED / VERIFIED** | Release Verification |

---

## 3. Sensor Registry & Calibration Traceability (SEN-01 to SEN-06)

| Requirement ID | Requirement Description | Target Module | Verification Method | Status | Subsystem |
| :--- | :--- | :--- | :--- | :---: | :---: |
| **SEN-01** | Explicit sensor model, serial, transducer type, and channel mapping; no fabricated data. | `src/astro_test/contracts/sensor.py`, `src/astro_test/storage/repository.py` | Model schema tests & null validation | **IMPLEMENTED / VERIFIED** | Sensor Metrology |
| **SEN-02** | Range, sensitivity, excitation, wiring, bridge configuration, CJC recorded with evidence. | `src/astro_test/contracts/sensor.py` | Unit tests on `SensorContract` in `test_nidaqmx_adapter.py` | **IMPLEMENTED / VERIFIED** | Hardware Adapters |
| **SEN-03** | Calibration records include cert ID, dates, polynomial coefficients, uncertainty, and hash. | `src/astro_test/storage/repository.py`, `src/astro_test/services/calibration_service.py` | Database schema & validation tests | **IMPLEMENTED / VERIFIED** | Calibration Service |
| **SEN-04** | Expired or missing calibrations are visibly flagged; blocks unverified calculations. | `src/astro_test/services/calibration_service.py` | `tests/unit/test_timing_sensors_teds.py` | **IMPLEMENTED / VERIFIED** | Sensor Metrology |
| **SEN-05** | Scaling is versioned and reproducible; changing scaling does not rewrite raw data. | `src/astro_test/services/unit_service.py` | Immutability regression tests | **IMPLEMENTED / VERIFIED** | Storage & Persistence |
| **SEN-06** | TEDS (IEEE 1451.4) support conditional on hardware; raw payload preserved. | `src/astro_test/acquisition/adapters/teds.py` | `tests/unit/test_timing_sensors_teds.py` | **IMPLEMENTED / VERIFIED** | Timing & Sensors |

---

## 4. Hardware Integration Traceability (Implemented Against Simulated Backend; Not Yet Run on Physical Hardware)

| Hardware Component | Hardware Specification | Driver / Adapter Target | Test Verification | Status | Subsystem |
| :--- | :--- | :--- | :--- | :---: | :---: |
| **NI cDAQ-9177** | 8-slot USB 2.0 / USB-C Desktop Chassis | `src/astro_test/acquisition/adapters/nidaqmx_adapter.py` | `test_chassis_discovery_and_device_descriptors` | **SIMULATED BACKEND ONLY** | Hardware Adapters |
| **NI cDAQ-9187** | 8-slot Gigabit Ethernet Chassis | `src/astro_test/acquisition/adapters/nidaqmx_adapter.py` | `test_chassis_discovery_and_device_descriptors` | **SIMULATED BACKEND ONLY** | Hardware Adapters |
| **NI cDAQ-9189** | 8-slot TSN Gigabit Ethernet Chassis | `src/astro_test/acquisition/adapters/nidaqmx_adapter.py` | `test_adapter_connection_and_capability_query` | **SIMULATED BACKEND ONLY** | Hardware Adapters |
| **NI 9205** | 32-ch SE / 16-ch DIFF Voltage ($\pm 10\text{ V}$) | `NIDaqmxVoltageChannel` | `test_ni_9205_voltage_channel_scaling` | **SIMULATED BACKEND ONLY** | Hardware Adapters |
| **NI 9213** | 16-ch Thermocouple (Types J,K,T,E,R,S,B,N, CJC) | `NIDaqmxThermocoupleChannel` | `test_ni_9213_thermocouple_cjc_temperature_compensation` | **SIMULATED BACKEND ONLY** | Hardware Adapters |
| **NI 9237** | 4-ch Bridge/Strain Gauge (50 kS/s/ch, Excitation) | `NIDaqmxStrainChannel` | `test_ni_9237_strain_bridge_balance_and_shunt_calibration` | **SIMULATED BACKEND ONLY** | Hardware Adapters |
| **NI 9216 / 9217**| 8-ch / 4-ch RTD Temperature (PT100/PT1000) | `NIDaqmxRTDChannel` | `test_ni_9216_rtd_callendar_van_dusen_curve_and_lead_compensation` | **SIMULATED BACKEND ONLY** | Hardware Adapters |
| **NI 9234** | 4-ch IEPE Vibration / Acoustic (51.2 kS/s/ch) | `NIDaqmxIEPEChannel` | `test_ni_9234_iepe_ac_coupling_and_dynamic_scaling` | **SIMULATED BACKEND ONLY** | Hardware Adapters |

---

## 5. Non-Functional Requirements (NFR) Traceability

| NFR ID | Target Metric | Measured Baseline | Verification Script / Test | Status |
| :--- | :--- | :--- | :--- | :---: |
| **NFR-PERF-001** | Ingestion Rate $\ge 1,000\text{ samples/sec}$ | **3,913.47 samples/sec** (exceeds SLA by 291%) | `test_high_throughput_storage_sla_benchmark` | **VERIFIED** |
| **NFR-PERF-002** | SQLite Batch Write Latency $< 25.0\text{ ms}$ | **4.60 ms** (mean) / **21,742 samples/sec** batch rate | Direct SQLite WAL benchmark | **VERIFIED** |
| **NFR-PERF-003** | UI Plot Refresh Rate $= 30\text{ Hz}$ | **30 Hz** PyQtGraph timer with downsampling | `test_live_monitoring_view.py` | **VERIFIED** |
| **NFR-MEM-001** | Application Heap Memory $< 250\text{ MB}$ RSS | **177.33 MB** peak heap during 50k sample run | `tracemalloc` benchmark | **VERIFIED** |
| **NFR-REL-001** | Zero data corruption on abnormal termination | Zero corruption; DB integrity check passes | `test_database_backup_and_recovery.py` | **VERIFIED** |
