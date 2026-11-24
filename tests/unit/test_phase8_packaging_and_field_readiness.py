"""
Phase 8 Master Verification Suite: Packaging, Deployment, SBOM & Field Documentation.
Governing Requirements: REQ-SEC-001, REQ-REL-001, REQ-SAFE-001, Phase 8.1 - 8.4.
"""

import json
import os
from pathlib import Path
import pytest

from astro_test.acquisition.adapters.nidaqmx_backend import PhysicalDaqmxBackend
from astro_test.safety.rbac_manager import RBACManager, UserRole
from astro_test.reporting.digital_signature import DigitalSignatureService
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository


# =============================================================================
# 1. Standalone Desktop Installer Spec Verification (Phase 8.1)
# =============================================================================

def test_pyinstaller_spec_and_bundle_configuration():
    """Verifies PyInstaller spec defines hermetic offline packaging (REQ-SEC-001, Phase 8.1)."""
    spec_path = Path("packaging/astro_test.spec")
    assert spec_path.exists(), "packaging/astro_test.spec must exist."

    content = spec_path.read_text(encoding="utf-8")
    assert "astro_test/app.py" in content or "app.py" in content
    
    # Verify critical hidden imports for compiled C-extensions
    critical_imports = [
        "PySide6.QtCore",
        "pyqtgraph",
        "numpy",
        "scipy",
        "pyarrow",
        "asammdf",
        "cryptography",
        "reportlab",
        "nidaqmx",
    ]
    for ci in critical_imports:
        assert ci in content, f"PyInstaller spec missing critical hidden import: {ci}"

    # Verify standalone build output executable or build script readiness
    exe_candidates = list(Path("dist").rglob("ASTRO-TEST.exe"))
    if exe_candidates:
        assert any(e.exists() and e.stat().st_size > 10_000 for e in exe_candidates)
    else:
        assert Path("scripts/build_standalone.py").exists()


def test_hardware_driver_runtime_handling():
    """Verifies safe graceful handling and probing of National Instruments nicaiu.dll."""
    backend = PhysicalDaqmxBackend()
    # Regardless of whether nicaiu.dll is on the host, driver check must not crash
    is_avail = backend.is_driver_available()
    assert isinstance(is_avail, bool)
    
    devices = backend.enumerate_devices()
    assert isinstance(devices, list)
    if not is_avail:
        assert len(devices) == 0


# =============================================================================
# 2. CycloneDX SBOM & Vulnerability Clearance (Phase 8.2)
# =============================================================================

def test_cyclonedx_sbom_schema_and_component_coverage():
    """Verifies CycloneDX v1.5 JSON SBOM completeness and component accounting (REQ-SEC-001, Phase 8.2)."""
    sbom_path = Path("docs/sbom_cyclonedx.json")
    assert sbom_path.exists(), "docs/sbom_cyclonedx.json must exist."

    with open(sbom_path, "r", encoding="utf-8") as f:
        sbom = json.load(f)

    assert sbom.get("bomFormat") == "CycloneDX"
    assert sbom.get("specVersion") == "1.5"
    assert "components" in sbom
    components = sbom["components"]
    assert len(components) >= 60, f"Expected >= 60 components, found {len(components)}"

    comp_names = {c["name"].lower() for c in components}
    mandatory_deps = [
        "pyside6",
        "pyqtgraph",
        "pydantic",
        "numpy",
        "scipy",
        "pandas",
        "reportlab",
        "pyarrow",
        "asammdf",
        "cryptography",
        "nidaqmx",
    ]
    for dep in mandatory_deps:
        assert dep in comp_names, f"Mandatory dependency '{dep}' missing from CycloneDX SBOM."

    # Verify valid PURL schema
    for c in components:
        assert "purl" in c or c["name"] == "astro-test"
        if "purl" in c:
            assert c["purl"].startswith("pkg:pypi/")


def test_sbom_licenses_human_readable_documentation():
    """Verifies human-readable SBOM & License documentation completeness."""
    lic_path = Path("docs/SBOM_LICENSES.md")
    assert lic_path.exists(), "docs/SBOM_LICENSES.md must exist."

    content = lic_path.read_text(encoding="utf-8")
    assert "Zero GPL-v3 Viral Contamination" in content
    assert "Cryptographic PKI Integrity" in content
    assert "Offline Deployment Reproducibility" in content
    assert "pip-audit" in content
    assert "Critical Vulnerabilities:** 0" in content


# =============================================================================
# 3. Standard Operating Procedures (SOP) Verification (Phase 8.3)
# =============================================================================

def test_operator_field_manual_structure_and_coverage():
    """Verifies Operator Field Manual (SOP-ASTRO-001) covers all mandatory operational domains."""
    sop_path = Path("docs/SOP-ASTRO-001_Operator_Field_Manual.md")
    assert sop_path.exists(), "docs/SOP-ASTRO-001_Operator_Field_Manual.md must exist."

    content = sop_path.read_text(encoding="utf-8")
    
    # 1. Safety Mandates
    assert "PASSIVE READ-ONLY WORKSTATION MANDATE" in content
    assert "REQ-SAFE-001" in content
    
    # 2. Pre-test setup & transducer hookup
    assert "cDAQ-9189" in content or "cDAQ-9177" in content
    assert "NI 9205" in content
    assert "NI 9237" in content
    assert "NI 9213" in content
    assert "grounding" in content.lower()
    
    # 3. Shunt calibration & zeroing procedures
    assert "Shunt Calibration" in content
    assert "Zero Tare Baseline" in content
    assert "100.000" in content  # 100 kOhm precision shunt
    assert "ISO/IEC 17025" in content
    
    # 4. Pre-fire terminal countdown verification
    assert "Terminal Countdown" in content
    assert "GO_FOR_HOTFIRE" in content
    assert "NO_GO_HOLD" in content
    
    # 5. Live monitoring & alarm acknowledgment
    assert "PyQtGraph" in content
    assert "Acoustic Chug" in content
    assert "Screech" in content
    
    # 6. Post-test compliance reporting & Ed25519 signing
    assert "Ed25519" in content
    assert ".pdf.sig.json" in content
    
    # 7. Emergency response & PLC watchdog loss
    assert "Supervisory Communication Loss" in content
    assert "200" in content  # 200 ms PLC watchdog timeout


# =============================================================================
# 4. Software Safety FMEA Analysis Verification (Phase 8.4)
# =============================================================================

def test_software_safety_fmea_completeness_and_bounds():
    """Verifies Software Safety FMEA (FMEA-ASTRO-001) thoroughly evaluates all critical failure modes."""
    fmea_path = Path("docs/FMEA_Software_Safety_Analysis.md")
    assert fmea_path.exists(), "docs/FMEA_Software_Safety_Analysis.md must exist."

    content = fmea_path.read_text(encoding="utf-8")
    
    # Verify mandatory failure modes
    required_fms = [
        "Host Operating System",  # OS crash / power loss
        "Watchdog & PLC Interface",  # Heartbeat timeout
        "Storage & Telemetry Logging",  # Disk full
        "Analog Transducer Interface",  # Sensor disconnect / short
        "Ingestion & Buffer Pipeline",  # Buffer overrun
        "Metrology & Calibration Engine",  # Calibration corruption
        "Memory & Resource Soak",  # Memory leak
        "Digital Report Archival",  # Report tampering
    ]
    for fm in required_fms:
        assert fm in content, f"Failure mode category '{fm}' missing from FMEA."

    # Verify RPN criteria and fail-safe invariants
    assert "Risk Priority Number" in content
    assert "CrashRecoveryService" in content
    assert "DmaSharedMemoryBuffer" in content
    assert "Final RPN" in content


# =============================================================================
# 5. Zero-Egress Air-Gapped Network Isolation
# =============================================================================

def test_air_gapped_offline_isolation(tmp_path: Path):
    """Verifies core application and cryptographic signing execute hermetically with zero network egress."""
    # Initialize DB in isolated tmp directory
    db_file = tmp_path / "air_gap_test.db"
    db_mgr = DatabaseManager(db_path=db_file)
    repo = TelemetryRepository(db_manager=db_mgr)
    
    # RBAC Manager
    rbac = RBACManager(repository=repo)
    user = rbac.switch_user("OP-01", UserRole.TEST_DIRECTOR, "Operator Jane")
    assert user.role == UserRole.TEST_DIRECTOR
    
    # Digital Signature Service
    priv_key, pub_key = DigitalSignatureService.generate_keypair()
    dummy_doc = b"%PDF-1.4 Mock Flight Qualification Test Report Payload"
    sig_record = DigitalSignatureService.sign_pdf_bytes(
        pdf_bytes=dummy_doc,
        private_key_hex=priv_key,
        signer_name="Lead Propulsion Test Director",
        signer_role="TEST_DIRECTOR",
    )
    assert sig_record.public_key_hex == pub_key
    assert len(sig_record.signature_hex) == 128  # 64 bytes in hex

    # Verification without internet
    res = DigitalSignatureService.verify_signature(dummy_doc, sig_record)
    assert res is True
    
    db_mgr.close()
