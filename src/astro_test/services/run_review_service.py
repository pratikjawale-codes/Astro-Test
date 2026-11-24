"""Engineering post-run review, analytical sign-off, and quality audit service (Stage 11).

Governing Specifications:
- Master Specification v2.0, Section 14.1 (Reports & Review)
- Master Specification v2.0, Page 18 (Stage 11: Reports and workflows)
- Non-inferential sign-off: human approval workflow is explicit, auditable, and traceable.

Implements:
- RunReviewService: Evaluates run completeness, quality metrics, records human sign-off,
  and attaches cryptographic verification hashes.
"""

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any

from astro_test.contracts.annotation import RunAnnotation
from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.workflow import ReviewStatusEnum, RunReviewRecord
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.services.run_review")


class RunReviewService:
    """
    Manages post-test analytical reviews and engineering sign-off for completed runs.
    """

    def __init__(self, repository: TelemetryRepository | None = None) -> None:
        self.repository = repository
        self._in_memory_reviews: dict[str, RunReviewRecord] = {}

    def get_run_review(self, run_id: str) -> RunReviewRecord | None:
        """Retrieves active engineering review record for a test run."""
        if run_id in self._in_memory_reviews:
            return self._in_memory_reviews[run_id]

        if self.repository is not None:
            try:
                # Check for review annotations
                annotations = self.repository.get_annotations_for_run(run_id)
                for a in annotations:
                    if getattr(a, "annotation_type", "") == "ENGINEERING_REVIEW_SIGNOFF":
                        try:
                            # Note payload may store JSON review or text
                            data = json.loads(a.note)
                            if isinstance(data, dict) and "review_status" in data:
                                rev = RunReviewRecord.model_validate(data)
                                self._in_memory_reviews[run_id] = rev
                                return rev
                        except Exception:
                            # Plain text review note
                            sha = hashlib.sha256(f"{run_id}:{a.note}".encode("utf-8")).hexdigest()
                            rev = RunReviewRecord(
                                run_id=run_id,
                                review_status=ReviewStatusEnum.ACCEPTED if "ACCEPTED" in a.note else ReviewStatusEnum.PRELIMINARY,
                                reviewer=a.author,
                                review_notes=a.note,
                                reviewed_at_utc=a.timestamp.isoformat() if hasattr(a.timestamp, "isoformat") else str(a.timestamp),
                                signoff_evidence_sha256=sha,
                            )
                            self._in_memory_reviews[run_id] = rev
                            return rev
            except Exception as exc:
                logger.debug("Failed to retrieve review from repository for run %s: %s", run_id, exc)

        return None

    def review_run(
        self,
        run_id: str,
        review_status: ReviewStatusEnum | str,
        reviewer: str,
        review_notes: str,
        quality_rating: str = "NOMINAL",
    ) -> RunReviewRecord:
        """
        Executes formal post-run engineering review and signs off on telemetry quality.
        Binds review details with a cryptographic SHA-256 digest and logs an immutable audit event.
        """
        if isinstance(review_status, str):
            review_status = ReviewStatusEnum(review_status)

        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()

        # Compute cryptographic evidence digest binding review to run
        evidence_payload = f"{run_id}|{review_status.value}|{reviewer}|{review_notes}|{now_iso}"
        evidence_sha256 = hashlib.sha256(evidence_payload.encode("utf-8")).hexdigest()

        record = RunReviewRecord(
            run_id=run_id,
            review_status=review_status,
            reviewer=reviewer,
            review_notes=review_notes,
            quality_rating=quality_rating,
            reviewed_at_utc=now_iso,
            signoff_evidence_sha256=evidence_sha256,
        )

        self._in_memory_reviews[run_id] = record

        if self.repository is not None:
            try:
                # 1. Store as structured RunAnnotation
                self.repository.add_annotation(
                    RunAnnotation(
                        run_id=run_id,
                        timestamp=now_dt,
                        relative_time_s=0.0,
                        author=reviewer,
                        annotation_type="ENGINEERING_REVIEW_SIGNOFF",
                        note=json.dumps(record.model_dump()),
                    )
                )

                # 2. Store immutable audit event
                self.repository.log_audit(
                    AuditEvent(
                        actor=reviewer,
                        action="RUN_REVIEW_SIGNOFF",
                        object_type="TEST_RUN",
                        object_id=run_id,
                        timestamp=now_dt,
                        reason=f"Recorded review sign-off '{review_status.value}' for run '{run_id}' (SHA: {evidence_sha256[:12]})",
                    )
                )
            except Exception as exc:
                logger.warning("Failed to persist run review to repository: %s", exc)

        logger.info("Run '%s' reviewed by '%s': %s (Rating: %s)",
                    run_id, reviewer, review_status.value, quality_rating)
        return record

    def summarize_run_for_review(self, run_id: str) -> dict[str, Any]:
        """
        Prepares a comprehensive engineering summary of a run before review sign-off.
        """
        summary: dict[str, Any] = {
            "run_id": run_id,
            "status": "UNKNOWN",
            "total_samples": 0,
            "duration_s": 0.0,
            "queue_drops": 0,
            "is_degraded": False,
            "active_alarms_count": 0,
            "unacknowledged_events_count": 0,
            "existing_review": None,
        }

        if self.repository is None:
            return summary

        run = self.repository.get_run(run_id)
        if run:
            summary["status"] = run.status.value if hasattr(run.status, "value") else str(run.status)
            summary["total_samples"] = getattr(run, "total_samples", 0)
            summary["is_degraded"] = bool(getattr(run, "is_degraded", 0))
            summary["queue_drops"] = getattr(run, "queue_drops", 0)

        events = self.repository.get_events_for_run(run_id)
        summary["active_alarms_count"] = len(events)
        summary["unacknowledged_events_count"] = sum(
            1 for e in events if getattr(e, "lifecycle_state", None) == "ACTIVE"
        )

        existing = self.get_run_review(run_id)
        if existing:
            summary["existing_review"] = existing.model_dump()

        return summary
