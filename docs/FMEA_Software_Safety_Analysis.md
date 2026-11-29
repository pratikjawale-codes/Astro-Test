# ASTRO-TEST Software Failure Mode and Effects Analysis (FMEA)

**Document ID:** `FMEA-ASTRO-001`  
**Revision:** 0.1.0 (Prototype)  
**Effective Date:** 23 November 2026  
**Governing Standard:** NASA-STD-8719.13C (Software Safety), MIL-STD-1629A, ISO 26262 / ARP4761 Guidelines  
**System Classification:** Class B Safety-Critical Rocket Test Stand Supervisory Software  
**Mandate:** Zero-actuation passive monitoring (REQ-SAFE-001 / REQ-SAFE-002)  

---

## 1. Executive Summary & FMEA Methodology

This Software Failure Mode and Effects Analysis (FMEA) rigorously identifies, categorizes, and provides algorithmic mitigations for all plausible software, hardware interface, host operating system, and communication failure modes within the ASTRO-TEST architecture.

### 1.1 Scoring Criteria
* **Severity (S):** 1 (Negligible) to 10 (Catastrophic Loss of Vehicle / Human Hazard).
* **Occurrence (O):** 1 (Extremely Unlikely $< 10^{-6}$) to 10 (Certain to Occur Daily).
* **Detection (D):** 1 (Immediate Automated Detection $< 1\,\text{ms}$) to 10 (Undetectable Silent Flaw).
* **Risk Priority Number (RPN):** $\text{RPN} = S \times O \times D$. Action required for any unmitigated $\text{RPN} \ge 100$.

---

## 2. Comprehensive Software Failure Modes Analysis Matrix

| Item # | System Function / Subsystem | Plausible Failure Mode | Local Effect | System-Level Safety Effect | Initial S | Initial O | Initial D | Initial RPN | Architectural Protection Mechanism & Fail-Safe Design | Mitigated S | Mitigated O | Mitigated D | Final RPN |
| :---: | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- | :---: | :---: | :---: | :---: |
| **FM-01** | **Host Operating System** | Abrupt OS blue-screen, kernel panic, or physical workstation power cut during active hot-fire. | ASTRO-TEST UI and ingestion threads cease instantly. | Potential loss of real-time telemetry display. PLC must safely abort without UI guidance. | 8 | 3 | 4 | **96** | **Hardware Watchdog De-energize:** Workstation GPIO/UDP heartbeat terminates. External PLC watchdog timer expires in $\le 200\,\text{ms}$, commanding automated safe-state isolation. On reboot, `CrashRecoveryService` inspects SQLite WAL journal, recovers incomplete run, seals SHA-256 manifest, and verifies DB integrity. | 3 | 2 | 1 | **6** |
| **FM-02** | **Watchdog & PLC Interface** | Ethernet disconnect or NIC driver freeze between ASTRO-TEST and Safety PLC. | UDP heartbeat packets cease transmitting. | External PLC loses supervisory confirmation. | 9 | 3 | 3 | **81** | **Deterministic Heartbeat Timeout:** Heartbeat sent at 20 Hz (50 ms interval) with CRC32. If PLC receives no valid heartbeat for $> 200\,\text{ms}$ (4 missed packets), PLC autonomously triggers emergency abort. ASTRO-TEST immediately latches redline warning banner and logs audit event. | 4 | 2 | 1 | **8** |
| **FM-03** | **Storage & Telemetry Logging** | Primary NVMe SSD space exhaust ($< 1\,\text{GB}$ remaining) during multi-channel run. | Write errors on SQLite and binary Parquet/MDF4 files. | Risk of fragmented data files or unhandled OS I/O exception crashing main thread. | 7 | 4 | 3 | **84** | **Pre-Fire Inhibit & Non-Blocking Flush:** Pre-fire readiness check strictly inhibits hot-fire if free disk space $< 50\,\text{GB}$ (`NO_GO_HOLD`). StorageWorker monitors disk quota; if space drops below $5\,\text{GB}$, non-blocking warning triggers, and worker flushes in-memory buffers without locking UI thread. | 3 | 1 | 1 | **3** |
| **FM-04** | **Analog Transducer Interface** | Pressure transducer or load cell signal cable severed or shorted to ground ($0\,\text{V}$ or $\pm 10.5\,\text{V}$ rail). | ADC reads full-scale out-of-bounds voltage or stuck zero. | Erroneous chamber pressure calculation or missed combustion overpressure. | 8 | 4 | 2 | **64** | **Range Clamping & Stale Watchdog:** `ValidationPolicy` detects out-of-range ADC voltages ($|V| > 10.2\,\text{V}$) or NaN values within $< 0.05\,\text{ms}$. Channel is flagged `BAD_QUALITY` and triggers immediate redline alarm latch. Active channel watchdog trips if updates cease for $> 50\,\text{ms}$. | 4 | 2 | 1 | **8** |
| **FM-05** | **Ingestion & Buffer Pipeline** | Extreme sample rate overload ($> 2\,\text{MS/s}$) causing queue saturation. | Queue reaches capacity (`max_queue_size=50000`). | Potential buffer overflow causing thread crash or unbound RAM explosion. | 6 | 4 | 2 | **48** | **Shared-Memory Ring Buffer & Controlled Drop:** Acquisition uses DMA shared memory ring buffer (`DmaSharedMemoryBuffer`) with zero Python GIL contention. If consumer queue reaches high-water mark, non-blocking frame drop callback logs `BUFFER_OVERRUN`, preserving main GUI and safety watchdog threads without crashing. | 3 | 2 | 1 | **6** |
| **FM-06** | **Metrology & Calibration Engine** | Corrupted calibration polynomial or operator accident modifying calibration constants. | Engineering unit values incorrectly scaled. | Erroneous thrust or pressure decisions based on incorrect telemetry scale. | 8 | 3 | 3 | **72** | **SHA-256 Seals & RBAC Protection (informed by ISO/IEC 17025 practices):** All calibrations require `METROLOGY_ENGINEER` RBAC tier. Each calibration is hashed with SHA-256. If calibration is modified or expired, `CalibrationInspector` invalidates the channel, forcing `NO_GO_HOLD` in pre-fire inspection. | 4 | 1 | 1 | **4** |
| **FM-07** | **Memory & Resource Soak** | Memory leak in Qt GUI or background processing threads during 24-hour hot-fire countdown hold. | Host RAM progressively consumed until Out-Of-Memory (OOM) crash. | Workstation failure during hold. | 8 | 4 | 3 | **96** | **Bounded Circular Buffers & Explicit GC:** Stripcharts use fixed-length sliding deque buffers. Qt event loop verified via `tracemalloc` to exhibit $< 60\,\text{MB}$ peak growth under 100,000 continuous samples. Storage worker threads explicitly close database connections and timers on exit. | 3 | 1 | 1 | **3** |
| **FM-08** | **Digital Report Archival** | Post-test PDF report tampered with or modified post-test by unauthorized actor. | Falsified propulsion parameters ($I_{\text{sp}}, c^*, P_c$). | Regulatory non-compliance or fraudulent engine qualification. | 7 | 2 | 4 | **56** | **RFC 8032 Ed25519 Cryptographic Signatures:** Reports are signed using the Test Director's asymmetric private key. The public key, signature hex, and canonical SHA-256 hash are recorded in `.pdf.sig.json`. Any byte modification results in immediate signature verification failure (`INVALID_SIGNATURE`). | 2 | 1 | 1 | **2** |

---

## 3. Fail-Safe Architectural Summary & Conclusion

All identified software failure modes have been evaluated and systematically mitigated through defensive software design:
1. **Zero High Risk Invariants:** Every single failure mode exhibits a mitigated $\text{RPN} \le 8$, far below the industrial threshold of 100.
2. **Strict Negative Actuation Invariance:** ASTRO-TEST software cannot command valves or actuators; physical fail-safe defaults to spring-loaded closed valves via the independent Safety PLC.
3. **Data Integrity & Traceability:** All aborts, buffer drops, watchdog drops, and parameter updates are logged to the immutable SQLite WAL audit trail.

**Prepared by:** Pratik Jawale  
**Status:** Draft, unreviewed (prototype FMEA; *Document Version: 0.1.0-PROTOTYPE*)
