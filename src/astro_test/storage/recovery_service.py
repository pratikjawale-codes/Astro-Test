"""Crash Recovery and Run Finalization Service for ASTRO-TEST.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 6.2).
Requirement: REQ-DATA-002 (Durable Run Manifest, Completion State & Crash Recovery).
"""

import logging
import uuid
from datetime import datetime, timezone

from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.run import (
    RecoveryJournalContract,
    RunManifestContract,
    RunState,
    TestRunRecord,
)
from astro_test.storage.manifest_service import ManifestService
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.storage.recovery")


class CrashRecoveryService:
    """
    Detects unfinalized or abnormal run terminations (e.g. power cut, SIGKILL, crash),
    verifies SQLite database integrity via PRAGMA integrity_check, safely finalizes
    run states to ABORTED with clear provenance notes, commits durable Recovery Journals,
    and produces recovery Run Manifests. Partial runs are never silently marked complete.
    """

    def __init__(
        self,
        repository: TelemetryRepository,
        manifest_service: ManifestService | None = None,
    ) -> None:
        self.repository = repository
        self.manifest_service = manifest_service or ManifestService(repository=self.repository)

    def check_database_integrity(self, quick: bool = False) -> bool:
        """Executes PRAGMA quick_check (fast) or integrity_check to verify database storage cleanliness."""
        return self.repository.db.check_integrity(quick=quick)

    def detect_interrupted_runs(self) -> list[TestRunRecord]:
        """
        Scans repository for runs left in active non-terminal states
        (CONFIGURED, RUNNING, PAUSED, STOPPING).
        """
        return self.repository.get_unfinalized_runs()

    def recover_run(
        self,
        run: TestRunRecord,
        operator_notes: str | None = None,
    ) -> tuple[RecoveryJournalContract, RunManifestContract]:
        """
        Recovers a single interrupted run:
        1. Checks database integrity.
        2. Inspects last persisted measurement sequence number and timestamp.
        3. Generates and persists RecoveryJournalContract.
        4. Updates run lifecycle state to ABORTED with explicit crash recovery notes.
        5. Logs durable AuditEvent.
        6. Generates and exports RunManifestContract tagged CRASH_RECOVERED.
        """
        run_id = run.run_id
        detected_state = run.status.value

        # 1. Fast Startup Database Integrity Verification (B-tree/page check without multi-minute full scan)
        is_clean = self.check_database_integrity(quick=True)
        if not is_clean:
            logger.critical("Database integrity check failed while recovering run %s!", run_id)

        # 2. Inspect persisted telemetry stats
        stats = self.repository.get_run_measurement_stats(run_id)
        last_seq = stats.get("max_sequence", 0)
        last_timestamp = stats.get("last_timestamp")
        total_samples = stats.get("total_samples", 0)

        now_utc = datetime.now(timezone.utc)
        now_iso = now_utc.isoformat()

        journal_id = f"JRN-REC-{run_id}-{uuid.uuid4().hex[:6]}"
        journal = RecoveryJournalContract(
            journal_id=journal_id,
            run_id=run_id,
            detected_state=detected_state,
            last_persisted_sequence=last_seq,
            last_persisted_timestamp_utc=last_timestamp,
            total_persisted_samples=total_samples,
            recovery_action_taken="AUTO_MARKED_INCOMPLETE_WITH_EVIDENCE",
            recovered_at_utc=now_iso,
            database_integrity_clean=is_clean,
            operator_acknowledgment=operator_notes or "Automatic startup recovery inspection",
        ).with_computed_hash()

        # 3. Persist Recovery Journal
        self.repository.save_recovery_journal(journal)

        # 4. Finalize Run Record in SQLite to ABORTED
        recovery_reason = (
            f"CRASH_RECOVERED: Interrupted run detected in non-terminal state '{detected_state}'. "
            f"Recovered {total_samples} samples (last seq={last_seq}). Evidence committed."
        )
        self.repository.update_run_status(
            run_id=run_id,
            new_status=RunState.ABORTED,
            end_time=datetime.fromisoformat(last_timestamp) if last_timestamp else now_utc,
        )

        # 5. Log Durable Audit Event
        self.repository.log_audit(
            AuditEvent(
                actor="CrashRecoveryService",
                action="RUN_CRASH_RECOVERED",
                object_type="RUN",
                object_id=run_id,
                timestamp=now_utc,
                before_state=detected_state,
                after_state=RunState.ABORTED.value,
                reason=recovery_reason,
            )
        )

        # 6. Generate Manifest tagged CRASH_RECOVERED
        manifest = self.manifest_service.create_manifest(
            run_id=run_id,
            run_status="CRASH_RECOVERED",
            dropped_count=run.queue_drops,
        )

        logger.warning(
            "Successfully recovered interrupted run %s from state '%s' to ABORTED. Manifest: %s",
            run_id, detected_state, manifest.manifest_id
        )
        return journal, manifest

    def recover_all_interrupted_runs(
        self,
    ) -> list[tuple[RecoveryJournalContract, RunManifestContract]]:
        """
        Discovers all interrupted runs and executes crash recovery for each.
        Returns list of (journal, manifest) pairs.
        """
        unfinalized = self.detect_interrupted_runs()
        recovered = []
        for run in unfinalized:
            logger.info("Found interrupted run needing crash recovery: %s (%s)", run.run_id, run.status.value)
            res = self.recover_run(run)
            recovered.append(res)
        return recovered
