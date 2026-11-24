"""Unit and integration test suite for Phase 3: Long-Duration Soak, Stress & OS Hardening.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 6).
Requirements:
- REQ-PERF-003: Continuous Endurance Soak & Jitter < 0.1ms
- REQ-OS-001: Windows OS Real-Time Hardening, Priority Elevation & Sleep Lock
- REQ-SAFE-002: Thread-Safe Cross-Boundary Queued Connections
- REQ-DATA-002: Durable Run Manifest, Completion State & Crash Recovery
"""

from datetime import datetime, timezone
from pathlib import Path
import tempfile
import pytest

from astro_test.contracts.run import RunState, TestRunRecord
from astro_test.storage.connection import DatabaseManager
from astro_test.storage.manifest_service import ManifestService
from astro_test.storage.recovery_service import CrashRecoveryService
from astro_test.storage.repository import TelemetryRepository
from astro_test.system.os_hardening import (
    HIGH_PRIORITY_CLASS,
    NORMAL_PRIORITY_CLASS,
    RealTimeArmedSession,
    audit_os_realtime_readiness,
    get_current_priority_class,
    get_process_memory_mb,
    prevent_system_sleep,
    set_realtime_priority,
)
from astro_test.testing.soak_harness import EnduranceSoakHarness, SoakTestConfig
from astro_test.ui.telemetry_coordinator import TelemetryCoordinator


def test_windows_os_realtime_hardening_api():
    """Verify Win32 sleep prevention, process priority class manipulation and memory profiling."""
    # 1. Sleep prevention
    assert prevent_system_sleep(True) is True
    assert prevent_system_sleep(False) is True

    # 2. Process priority
    orig_prio = get_current_priority_class()
    assert set_realtime_priority("HIGH") is True
    high_prio = get_current_priority_class()
    if orig_prio is not None:
        assert high_prio == HIGH_PRIORITY_CLASS

    assert set_realtime_priority("NORMAL") is True
    norm_prio = get_current_priority_class()
    if orig_prio is not None:
        assert norm_prio == NORMAL_PRIORITY_CLASS

    # 3. Context manager
    with RealTimeArmedSession(priority="HIGH"):
        if orig_prio is not None:
            assert get_current_priority_class() == HIGH_PRIORITY_CLASS

    if orig_prio is not None:
        assert get_current_priority_class() == NORMAL_PRIORITY_CLASS

    # 4. Memory counters
    rss_mb, priv_mb = get_process_memory_mb()
    assert rss_mb > 0.0
    assert priv_mb >= 0.0

    # 5. OS diagnostic report
    report = audit_os_realtime_readiness()
    assert "os_platform" in report
    assert "current_rss_mb" in report
    assert report["current_rss_mb"] > 0.0


def test_telemetry_coordinator_os_hardening_lifecycle(tmp_path: Path):
    """Verify TelemetryCoordinator automatically arms and releases OS real-time state."""
    db_path = tmp_path / "coord_hardening.db"
    coord = TelemetryCoordinator(db_path=db_path)

    try:
        assert coord._realtime_os_session is None

        # Start run - should arm OS session
        run_id = coord.start_new_run(run_name="Soak Hardening Run", operator="Flight Test Lead")
        assert coord._realtime_os_session is not None
        assert coord._realtime_os_session._is_armed is True

        # Stop run - should release OS session
        coord.stop_run()
        assert coord._realtime_os_session is None

        # Priority should be normal after run completion
        prio = get_current_priority_class()
        if prio is not None:
            assert prio == NORMAL_PRIORITY_CLASS
    finally:
        coord.close()


def test_endurance_soak_harness_execution():
    """Verify continuous endurance streaming with zero dropped samples, bounded RSS and jitter < 0.1ms."""
    cfg = SoakTestConfig(
        channel_count=16,
        sample_rate_hz=500.0,
        duration_seconds=2.0,
        accelerated=True,
        max_memory_mb=350.0,
        max_rss_growth_mb=100.0,
        max_heap_growth_mb=15.0,
        max_jitter_std_dev_ms=0.1,  # 100 microseconds max jitter
    )
    harness = EnduranceSoakHarness(cfg)
    result = harness.run()

    assert result.passed is True
    assert result.total_samples_processed >= 5000
    assert result.zero_dropped_samples is True
    assert result.dropped_samples == 0
    assert result.unhandled_exceptions_count == 0
    assert result.rss_within_budget is True
    assert (result.peak_rss_mb - result.initial_rss_mb) <= 100.0
    assert result.heap_growth_bounded is True
    assert result.heap_growth_mb <= 15.0
    assert result.jitter_within_budget is True
    assert result.std_dev_jitter_ms <= 0.1


def test_ui_signals_thread_safety_queued_connection():
    """Verify MainWindow binds cross-thread coordinator signals with Qt.ConnectionType.QueuedConnection."""
    from PySide6.QtCore import Qt
    from astro_test.ui.main_window import MainWindow

    # Check source code inspection to verify strict QueuedConnection binding
    source_path = Path("src/astro_test/ui/main_window.py")
    code = source_path.read_text(encoding="utf-8")

    assert "Qt.ConnectionType.QueuedConnection" in code
    assert "sample_received[str, float, float, float].connect" in code
    assert "self.coordinator.sample_received[str, float, float, float].connect(" in code
    assert "Qt.ConnectionType.QueuedConnection" in code


def test_power_cut_crash_resilience_and_journal(tmp_path: Path):
    """Verify CrashRecoveryService repairs interrupted runs, creates recovery journals and seals manifests."""
    db_path = tmp_path / "crash_test.db"
    db = DatabaseManager(db_path=db_path)
    repo = TelemetryRepository(db)
    manifest_svc = ManifestService(repo)
    recovery_svc = CrashRecoveryService(repo, manifest_svc)

    try:
        # 1. Simulate unfinalized run abandoned mid-recording by a simulated power cut
        run = TestRunRecord(
            run_id="RUN-HOTFIRE-POWER-CUT-99",
            name="Hotfire Abrupt Failure Simulation",
            operator="Safety Officer",
            status=RunState.RUNNING,
            start_time=datetime.now(timezone.utc),
        )
        repo.create_run(run)

        # 2. Database integrity check before recovery
        assert recovery_svc.check_database_integrity() is True

        # 3. Detect unfinalized runs
        interrupted = recovery_svc.detect_interrupted_runs()
        assert len(interrupted) == 1
        assert interrupted[0].run_id == "RUN-HOTFIRE-POWER-CUT-99"

        # 4. Recover run
        recovered = recovery_svc.recover_all_interrupted_runs()
        assert len(recovered) == 1
        journal, manifest = recovered[0]

        # 5. Verify RecoveryJournalContract properties
        assert journal.run_id == "RUN-HOTFIRE-POWER-CUT-99"
        assert journal.detected_state == "RUNNING"
        assert journal.database_integrity_clean is True
        assert journal.recovery_action_taken == "AUTO_MARKED_INCOMPLETE_WITH_EVIDENCE"
        assert len(journal.journal_sha256) == 64

        # 6. Verify RunManifestContract properties
        assert manifest.run_id == "RUN-HOTFIRE-POWER-CUT-99"
        assert manifest.run_status == "CRASH_RECOVERED"
        assert len(manifest.manifest_sha256) == 64

        # 7. Verify SQLite status is ABORTED (never silently marked complete)
        saved_run = repo.get_run("RUN-HOTFIRE-POWER-CUT-99")
        assert saved_run is not None
        assert saved_run.status == RunState.ABORTED

        # 8. Verify no remaining unfinalized runs
        assert len(recovery_svc.detect_interrupted_runs()) == 0
    finally:
        db.close()
