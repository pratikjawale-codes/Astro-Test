"""
Master Acceptance Gate & Final Qualification Test.
Verifies the complete unified ASTRA-TEST architecture in an end-to-end hot-fire rehearsal:
- Stage 1: Pre-Fire Hardware & Metrology Invariants (GUM U95, GO_FOR_HOTFIRE sweep)
- Stage 2: Real-Time Streaming & Direct Sinks (Parquet, 50,000 samples, 0 drops, 20Hz PLC Heartbeat)
- Stage 3: Propulsion & Instability Engines (c*, eta_c*, Isp, Chug/Buzz, 6x6 Thrust Decoupling)
- Stage 4: Cryptographic Flight Qualification Certificate (RFC 8032 Ed25519 asymmetric PKI)
- Stage 5: Production Database Zero-Data Integrity Audit (data/astra_telemetry.db == 0 operational rows)
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest
from scripts.cleanup_data_residue import cleanup_data_residue
from scripts.final_hotfire_qualification_rehearsal import run_qualification_rehearsal


def test_final_hotfire_qualification_rehearsal_and_acceptance_gate():
    """Executes the master end-to-end flight qualification rehearsal across all subsystems."""
    cleanup_data_residue()
    result = run_qualification_rehearsal()

    assert result["status"] == "PASS"
    assert result["verdict"] == "CERTIFIED_READY_FOR_HOTFIRE"
    assert result["samples_persisted"] == 50000
    assert result["dropped_samples"] == 0
    assert result["steady_pc_bar"] == 50.0
    assert result["c_star_m_s"] > 1400.0
    assert result["combustion_efficiency_pct"] >= 85.0
    assert result["specific_impulse_s"] > 150.0
    assert len(result["ed25519_signature"]) == 128
    assert result["production_db_rows"] == 0
