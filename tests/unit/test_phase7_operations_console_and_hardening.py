"""Master integration and verification test suite for Phase 7: Operations Console, Multi-Monitor & Workflow Hardening.

Governing Specifications:
- Tier-1 Mission Control & Rocket Test Stand Console Standards
- NASA-STD-5001 / AIAA S-080 (Readiness & Terminal Countdown)
- RFC 8032 (Ed25519 Cryptographic Signatures for Non-Repudiation)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Workstation Boundary
- Master Checklist Phase 7 Requirements: 7.1, 7.2, 7.3, 7.4
"""

from datetime import datetime, timezone
import json
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication

from astro_test.analytics.readiness_engine import PreFireReadinessEngine
from astro_test.contracts.channel import get_default_synthetic_channels
from astro_test.contracts.rbac import (
    Permission,
    ROLE_PERMISSIONS,
    UserProfile,
    UserRole,
)
from astro_test.contracts.readiness import (
    CheckStatus,
    ReadinessEvaluationConfig,
    ReadinessSubsystem,
    ReadinessVerdict,
)
from astro_test.contracts.report import ReportConfig, ReportTemplateType
from astro_test.contracts.run import RunState, TestRunRecord
from astro_test.reporting.digital_signature import (
    DigitalSignatureRecord,
    DigitalSignatureService,
)
from astro_test.reporting.pdf_generator import PDFReportGenerator
from astro_test.safety.rbac_manager import RBACManager
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.repository import TelemetryRepository
from astro_test.ui.main_window import MainWindow
from astro_test.ui.multi_monitor_manager import MultiMonitorManager
from astro_test.ui.telemetry_coordinator import TelemetryCoordinator


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def repo(tmp_path: Path) -> TelemetryRepository:
    """Fixture providing isolated temporary disk repository."""
    db_file = tmp_path / "phase7_test.db"
    mgr = DatabaseManager(db_path=db_file)
    return TelemetryRepository(db_manager=mgr)


# =============================================================================
# 7.1 Multi-Monitor Undocking & Multi-Window Display Tests
# =============================================================================

def test_multi_monitor_docking_and_layout_persistence(qapp: QApplication, tmp_path: Path):
    """Verify 7.1: Detachable dock widgets, floating window coordinates, and versioned JSON layout persistence."""
    window = MainWindow()
    mgr = window.multi_monitor

    assert "readiness" in mgr.docks
    assert "alarms" in mgr.docks

    dock_readiness = mgr.docks["readiness"]
    dock_alarms = mgr.docks["alarms"]

    # 1. Initial state: docked in main window
    assert not dock_readiness.isFloating()
    assert not dock_alarms.isFloating()

    # 2. Detach to secondary monitor (simulate multi-screen tearing)
    detach_ok = mgr.detach_widget("readiness", screen_index=0)
    assert detach_ok is True
    assert dock_readiness.isFloating() is True

    # 3. Save layout to versioned JSON file
    layout_file = tmp_path / "layouts" / "test_console_layout.json"
    saved_path = mgr.save_layout_to_file(layout_file)
    assert saved_path.is_file()

    with open(saved_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    assert data["schema_version"] == "1.0.0"
    assert "main_window" in data
    assert "docks" in data
    assert "readiness" in data["docks"]
    assert data["docks"]["readiness"]["is_floating"] is True

    # 4. Dock back and restore from JSON
    mgr.dock_widget("readiness")
    assert not dock_readiness.isFloating()

    restore_ok = mgr.restore_layout_from_file(layout_file)
    assert restore_ok is True
    assert dock_readiness.isFloating() is True

    # 5. Reset to default docked layout
    mgr.reset_default_layout()
    assert not dock_readiness.isFloating()

    window.close()


def test_multi_monitor_off_screen_floating_dock_recovery(qapp: QApplication):
    """Verify Item 3: Docks saved on an external screen clamp to primary monitor if disconnected."""
    window = MainWindow()
    mgr = window.multi_monitor

    dock_alarms = mgr.docks["alarms"]

    # Simulate layout dict where alarms dock was saved on an external display at x=9999, y=9999
    off_screen_layout = {
        "schema_version": "1.0.0",
        "docks": {
            "alarms": {
                "is_floating": True,
                "is_visible": True,
                "x": 99999,
                "y": 99999,
                "width": 600,
                "height": 400,
            }
        }
    }

    restore_ok = mgr.restore_layout_from_dict(off_screen_layout)
    assert restore_ok is True
    assert dock_alarms.isFloating() is True

    # Check that position was clamped onto a connected screen and NOT at (99999, 99999)
    clamped_pos = dock_alarms.pos()
    assert clamped_pos.x() < 90000
    assert clamped_pos.y() < 90000

    # Ensure detach_widget with non-existent screen index safely falls back to primary screen
    detach_ok = mgr.detach_widget("alarms", screen_index=99)
    assert detach_ok is True
    assert dock_alarms.isFloating() is True

    window.close()


# =============================================================================
# 7.2 Pre-Fire Automated Terminal Countdown Verification Tests
# =============================================================================

def test_terminal_countdown_readiness_audit_nominal_and_hold(repo: TelemetryRepository):
    """Verify 7.2: Pre-fire terminal countdown verification for GO vs NO-GO hold determination."""
    engine = PreFireReadinessEngine(ReadinessEvaluationConfig(min_disk_space_gb=50.0))

    # 1. Nominal terminal countdown verification: all prerequisites nominal
    report_nominal = engine.evaluate_readiness(
        run_id="RUN-COUNTDOWN-NOMINAL-01",
        daq_chassis_online=True,
        tsn_jitter_us=0.025,                  # 25 ns jitter (< 1.0 us)
        active_alarms_count=0,                 # Zero active alarms
        plc_heartbeat_acknowledged=True,       # PLC acknowledged
        ox_tank_pressure_bar=55.0,             # Nominal tank pressure
        fuel_tank_pressure_bar=58.0,
        chamber_pressure_target_bar=40.0,
        injector_delta_p_ox_bar=8.0,           # 20% stiffness (>= 15% chug gate)
        injector_delta_p_fuel_bar=8.5,
        cryo_lox_temp_k=88.5,                  # Subcooled LOX
        cryo_lox_slope_k_s=0.010,              # Thermal steady-state
        thrust_stand_tare_offsets_pct=[0.02, -0.01, 0.04, 0.0, 0.01, -0.02],
        thrust_stand_excitation_v=10.0,
        thrust_stand_cal_valid=True,
        sensor_calibration_expired=[],         # Zero expired certs
        ingestion_dropped_samples=0,           # Zero frame loss
        direct_sink_armed=True,
        available_disk_space_gb=120.0,         # 120 GB free (>= 50 GB)
        prefire_acoustic_psd_db=-28.5,
    )

    assert report_nominal.verdict == ReadinessVerdict.GO_FOR_HOTFIRE
    assert report_nominal.failed_checks == 0
    assert len(report_nominal.hold_reasons) == 0
    assert all(report_nominal.gate_checks.values())

    # Verify line items
    items_by_id = {it.check_id: it for it in report_nominal.items}
    assert items_by_id["CHK-DAQ-01"].status == CheckStatus.PASS
    assert items_by_id["CHK-TSN-01"].status == CheckStatus.PASS
    assert items_by_id["CHK-ALARM-01"].status == CheckStatus.PASS
    assert items_by_id["CHK-PLC-01"].status == CheckStatus.PASS
    assert items_by_id["CHK-STORAGE-02"].status == CheckStatus.PASS

    # 2. Injected failures: High TSN jitter (> 1.0 us), active alarms, low disk space, and warm LOX
    report_hold = engine.evaluate_readiness(
        run_id="RUN-COUNTDOWN-FAIL-02",
        daq_chassis_online=False,              # Chassis offline!
        tsn_jitter_us=2.45,                   # 2.45 us jitter (> 1.0 us)
        active_alarms_count=3,                 # 3 active alarms!
        plc_heartbeat_acknowledged=False,      # PLC watchdog timed out!
        ox_tank_pressure_bar=55.0,
        fuel_tank_pressure_bar=58.0,
        chamber_pressure_target_bar=40.0,
        injector_delta_p_ox_bar=4.0,           # 10% stiffness (< 15% chug risk!)
        cryo_lox_temp_k=98.5,                  # Warm LOX (> 90.19 K)
        cryo_lox_slope_k_s=0.18,               # Unsteady thermal transient
        available_disk_space_gb=12.5,          # Low disk space (< 50 GB)
    )

    assert report_hold.verdict == ReadinessVerdict.NO_GO_HOLD
    assert report_hold.failed_checks >= 5
    assert len(report_hold.hold_reasons) >= 5

    # Check that specific hold rationales are present
    hold_text = " ".join(report_hold.hold_reasons)
    assert "chassis offline" in hold_text.lower()
    assert "jitter" in hold_text.lower()
    assert "alarm" in hold_text.lower()
    assert "watchdog" in hold_text.lower()
    assert "disk" in hold_text.lower()


# =============================================================================
# 7.3 Role-Based Access Control (RBAC) & Action Permissions Tests
# =============================================================================

def test_rbac_permission_matrix_and_audit_enforcement(repo: TelemetryRepository):
    """Verify 7.3: Four-tier RBAC permission matrix and immutable audit trail."""
    rbac = RBACManager(repository=repo, default_role=UserRole.OPERATOR, default_user="operator_dave")

    # 1. Operator tier: Authorized for recording, presets, alarms, reports
    assert rbac.has_permission(Permission.START_STOP_RECORDING) is True
    assert rbac.has_permission(Permission.LOAD_PRESETS) is True
    assert rbac.has_permission(Permission.ACK_ALARMS) is True
    assert rbac.has_permission(Permission.GENERATE_REPORTS) is True

    # Operator tier: BLOCKED from Arming, Thresholds, Calibrations, Database Purge
    assert rbac.has_permission(Permission.ARM_TEST_RUN) is False
    assert rbac.has_permission(Permission.MODIFY_ALARM_THRESHOLDS) is False
    assert rbac.has_permission(Permission.EDIT_CALIBRATIONS) is False
    assert rbac.has_permission(Permission.DATABASE_PURGE) is False

    with pytest.raises(PermissionError) as exc_arm:
        rbac.enforce_permission(Permission.ARM_TEST_RUN)
    assert "not authorized" in str(exc_arm.value)

    with pytest.raises(PermissionError) as exc_purge:
        rbac.enforce_permission(Permission.DATABASE_PURGE)
    assert "DATABASE_PURGE" in str(exc_purge.value)

    # 2. Test Director tier: Authorized for Arming, Alarm Limits, and Review Sign-Off
    rbac.switch_user("director_smith", UserRole.TEST_DIRECTOR, full_name="Dr. Eleanor Smith")
    assert rbac.has_permission(Permission.ARM_TEST_RUN) is True
    assert rbac.has_permission(Permission.MODIFY_ALARM_THRESHOLDS) is True
    assert rbac.has_permission(Permission.SIGNOFF_REVIEW) is True
    assert rbac.has_permission(Permission.DATABASE_PURGE) is False  # Still blocked from purge

    # 3. Metrology Engineer tier: Authorized for Calibrations and Channels
    rbac.switch_user("metrologist_chen", UserRole.METROLOGY_ENGINEER, full_name="David Chen")
    assert rbac.has_permission(Permission.EDIT_CALIBRATIONS) is True
    assert rbac.has_permission(Permission.CHANGE_CHANNEL_ASSIGNMENTS) is True
    assert rbac.has_permission(Permission.ARM_TEST_RUN) is False    # Blocked from arming test

    # 4. Administrator tier: Authorized for all operations including purge
    rbac.switch_user("admin_root", UserRole.ADMINISTRATOR, full_name="Systems Administrator")
    for perm in Permission:
        assert rbac.has_permission(perm) is True
    rbac.enforce_permission(Permission.DATABASE_PURGE)  # Must not raise

    # 5. Verify immutable audit logs recorded for authorization denied & logins
    audits = repo.get_audit_logs(limit=20)
    actions = [a.action for a in audits]
    assert "RBAC_AUTHORIZATION_DENIED" in actions
    assert "RBAC_USER_LOGIN" in actions


# =============================================================================
# 7.4 Cryptographic Digital Signatures on PDF Reports Tests
# =============================================================================

def test_pki_ed25519_digital_signatures_and_tamper_detection(repo: TelemetryRepository, tmp_path: Path):
    """Verify 7.4: RFC 8032 Ed25519 digital signature signing, verification, and byte-level tamper detection."""
    # 1. Generate Ed25519 keypair for Test Director
    priv_hex, pub_hex = DigitalSignatureService.generate_keypair()
    assert len(priv_hex) == 64  # 32 bytes in hex
    assert len(pub_hex) == 64

    # 2. Create sample test run with realistic metadata
    run_id = "RUN-SIG-TEST-01"
    t0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
    run_rec = TestRunRecord(
        run_id=run_id,
        name="Digital Signature Verification Run",
        operator="Lead Director",
        test_plan_version="TP-800",
        software_version="0.1.0",
        status=RunState.COMPLETED,
        start_time=t0,
        end_time=t0,
        total_samples=0,
        is_synthetic=True,
    )
    repo.create_run(run_rec)
    repo.register_channels(run_id, list(get_default_synthetic_channels().values()))

    # 3. Generate signed PDF report
    pdf_out = tmp_path / "reports" / f"Report_{run_id}.pdf"
    generator = PDFReportGenerator(repository=repo)
    config = ReportConfig(
        run_id=run_id,
        template_type=ReportTemplateType.EXECUTIVE,
        operator="Dr. Eleanor Smith",
        output_path=pdf_out,
    )

    manifest = generator.generate_report(
        run_id=run_id,
        config=config,
        signing_private_key_hex=priv_hex,
        signer_name="Dr. Eleanor Smith",
        signer_role="LEAD_TEST_DIRECTOR",
    )

    # 4. Verify signature manifest fields and sidecar envelope
    assert manifest.digital_signature_hex is not None
    assert manifest.digital_signature_public_key == pub_hex
    assert "Dr. Eleanor Smith" in manifest.digital_signature_signer

    sig_envelope_file = pdf_out.with_suffix(".pdf.sig.json")
    assert sig_envelope_file.is_file()

    with open(sig_envelope_file, "r", encoding="utf-8") as f:
        sig_data = json.load(f)
    sig_record = DigitalSignatureRecord.model_validate(sig_data)

    # 5. Verify cryptographic non-repudiation signature
    assert DigitalSignatureService.verify_file_signature(pdf_out, sig_record) is True

    # 6. Tamper check: Modify 1 byte in the compiled PDF file
    pdf_bytes = bytearray(pdf_out.read_bytes())
    # Invert first non-header byte
    pdf_bytes[10] ^= 0xFF
    tampered_pdf = tmp_path / "reports" / f"Report_{run_id}_TAMPERED.pdf"
    tampered_pdf.write_bytes(bytes(pdf_bytes))

    # Verification MUST fail on tampered document!
    tamper_result = DigitalSignatureService.verify_file_signature(tampered_pdf, sig_record)
    assert tamper_result is False, "Cryptographic verification MUST detect tampered PDF bytes!"


def test_one_click_customer_hotfire_demo_mode(qapp: QApplication, tmp_path: Path):
    """Verify Item 7: 1-Click Customer Demonstration Mode in LiveMonitoringView."""
    coord = TelemetryCoordinator(db_path=tmp_path / "test_demo.db")
    try:
        window = MainWindow(coordinator=coord)
        live_view = window.view_live_monitoring

        assert hasattr(live_view, "btn_demo")
        assert "LAUNCH HOT-FIRE DEMO" in live_view.btn_demo.text()
        assert live_view.coordinator is not None

        # Trigger demo launch
        live_view.btn_demo.click()

        assert coord._active_run is not None
        assert coord._active_run.name == "7-Phase Hot-Fire Customer Demonstration"
        assert coord._active_run.status == RunState.RUNNING

        # Stop run and close window cleanly
        coord.stop_run()
        window.close()
    finally:
        coord.close()
