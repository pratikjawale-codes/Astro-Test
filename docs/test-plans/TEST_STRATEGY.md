# ASTRA-TEST — Verification & Testing Strategy

**Document ID:** TP-ASTRA-002  
**Version:** 2.0.0-FREEZE  
**Status:** STAGE 1 DESIGN FREEZE  
**Date:** 21 November 2026  
**Governing Specification:** ASTRA_TEST_Development_Ready_Master_Specification_v2.0 (Doc ID: `ASTRA-MASTER-PY-DAQ-002`)  
**Lead Architect:** Lead Software Architect & Systems Engineer  
**Project Owner:** Pratik Jawale  

---

## 1. Testing Philosophy & Zero-Hallucination Governance

The ASTRA-TEST verification framework enforces strict engineering discipline:
1. **Never Claim Without Executing:** A test is only reported as passing if it was executed in the target Windows 11 x64 environment and returned exit code 0. No fabricated test results, assumed passes, or unmeasured benchmarks are permitted.
2. **Explicit Verification Governance (Owner Mandate):**
   * **After Every Stage:** Execute a formal **Two-Pass Verification Protocol**:
     * **Verification Pass 1:** Complete audit of all stage artifacts, source code, data contracts, and safety boundaries against the governing specification.
     * **Verification Pass 2:** Complete execution of the automated warning-strict test suite (`uv run pytest -W error::UserWarning -W error::DeprecationWarning`) and git tree integrity check. If incomplete or failing, resolve immediately before proceeding.
   * **Every 3 Stages (Stages 3, 6, 9, 12):** Perform a comprehensive, deep gap analysis across all project layers, comparing implementation against DewesoftX workflows and master specification requirements. All discovered gaps must be resolved before proceeding to subsequent stages.
3. **Mandatory Evidence Records:** Every test claim must record: requirement ID, git commit hash, changed files, dependency versions, exact CLI command, test input fixture, expected vs. observed output, host environment, and exit code.

---

## 2. 8-Tier Testing Pyramid

```
                / \
               /   \      Tier 8: Release Hardening (Clean VM, Offline Installer, SBOM)
              /-----\
             /       \    Tier 7: Hardware-in-the-Loop (cDAQ-9177/9187/9189, C Series Modules)
            /---------\
           /           \  Tier 6: Fault Injection & Soak (Crash, Disk-Full, Buffer Overflow)
          /-------------\
         /               \ Tier 5: Performance & Benchmarking (Throughput, Latency, Heap RSS)
        /-----------------\
       /                   \ Tier 4: UI & Workflow Testing (PySide6 / pytest-qt, Workspaces)
      /---------------------\
     /                       \ Tier 3: Integration & Storage (SQLite WAL, Chunks, Manifests)
    /-------------------------\
   /                           \ Tier 2: Property-Based Testing (Hypothesis Invariants, Parsers)
  /-----------------------------\
 /                               \ Tier 1: Unit & Numerical Testing (SciPy Vectors, Contracts)
/---------------------------------\
```

### Tier 1: Unit & Numerical Verification (`tests/unit/`)
* **Data Contracts:** Validate Pydantic v2 schemas, type safety, field ranges, and immutable model enforcement (`frozen=True`).
* **Validation Bitmasks:** Test each quality flag bitmask (`VALID`, `MISSING`, `INVALID`, `SATURATED`, `OUT_OF_RANGE`, etc.).
* **DSP & Math Vectors:** Verify FFT magnitude, Welch PSD, Butterworth/Bessel filters, and numerical integration against published analytical golden vectors with strict tolerances ($10^{-9}$ relative tolerance where mathematically exact).
* **Engineering Formulas:** Validate thin-walled cylinder stress (hoop/axial) and thermal expansion across G1–G5 validity ranges. Verify rejection of out-of-bounds inputs.

### Tier 2: Property-Based Invariant Testing (Hypothesis)
* **Parser Fuzzing:** Generate arbitrary binary/text byte streams into CSV and chunk parsers to verify crash-free error handling and safe rejection.
* **Unit Conversions:** Test bidirectional unit conversions across arbitrary physical values with Pint; assert that dimensional round-trips preserve numerical value within machine epsilon.
* **Timestamp Monotonicity:** Test clock unwrapping, jitter tolerance, and sequence gap detection across randomized sequence counter streams.

### Tier 3: Integration & Persistence (`tests/integration/`)
* **Append-Only Enforcement:** Attempt explicit `UPDATE` and `DELETE` queries on `measurements_raw` and verify that SQLite triggers abort with `RAISE(ABORT)`.
* **Database Reopening & Reconciliation:** Write runs of 10,000+ samples, cleanly close connections, reopen, and assert 100% record reconciliation and manifest SHA-256 match.
* **WAL Concurrency:** Continuous background writes while UI thread executes read queries; verify zero `database is locked` errors.

### Tier 4: User Interface & Workflow Testing (`tests/ui/`)
* **PySide6 / pytest-qt:** Test main navigation, workspace dock switching, plot zoom/pan interactions, and channel selection without manual clicking.
* **Non-Blocking GUI:** Verify that high-rate streaming does not starve the Qt event loop ($< 16\text{ ms}$ processing time per frame).

### Tier 5: Performance & Soak Testing (`tests/benchmarks/`)
* **Sustained Ingestion SLA:** Ingestion rate $\ge 1,000\text{ samples/sec}$ (measured baseline: $3,913\text{ samples/sec}$).
* **Database Write Latency:** SQLite batch write latency $< 25.0\text{ ms}$ (measured baseline: $4.60\text{ ms}$).
* **Heap Memory Stability:** 10-minute continuous soak test asserting flat heap memory slope without memory leaks.

### Tier 6: Fault Injection & Recovery (`tests/fault/`)
* **Process Crash Simulation:** Terminate Python process abruptly during active chunk writing; verify on relaunch that recovery journal detects incomplete run and marks state `INCOMPLETE` with audit entry.
* **Disk Full Simulation:** Trigger simulated `OSError(ENOSPC)`; assert pipeline gracefully pauses, enters `DEGRADED_LOGGING`, records `QUEUE_OVERFLOW_LOSS`, and preserves uncorrupted data.
* **Network & Driver Disconnect:** Simulate Ethernet cable unplug on cDAQ-9187/9189; assert transition to `RECOVERING` state without crashing UI.

### Tier 7: Hardware-in-the-Loop (HIL) Testing (`tests/hardware/`)
* **NI-DAQmx Verification:** Test device enumeration, channel configuration, cold-junction compensation, and continuous streaming using NI-DAQmx simulated chassis or physical cDAQ hardware.
* **Strict Read-Only Enforcement:** Automated negative test verifying that `ao_channels`, `do_channels`, and relay methods raise permission exceptions and cannot be invoked.

### Tier 8: Release Hardening & Packaging (`tests/release/`)
* **Clean Machine Test:** Verify installation and smoke launch on clean Windows 11 x64 environment without pre-installed Python, compilers, or developer tools.
* **Supply Chain Audit:** Generate complete Software Bill of Materials (SBOM) and open-source license audit verifying 100% FOSS compliance ($0 spend).

---

## 3. Regression & Verification Command Baseline

All development stages must pass the warning-strict automated test suite:
```powershell
uv run pytest -W error::UserWarning -W error::DeprecationWarning
```
* **Required Exit Code:** `0`
* **Current Passing Baseline:** **244 passed, 0 failed, 0 warnings in 152.16s** (Commit `c360114`).
