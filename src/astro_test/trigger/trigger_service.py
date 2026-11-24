"""Deterministic Trigger Service bridging TriggerEngine, SQLite persistence, and UI notifications.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 8.2).
Requirement: REQ-TRIG-001 (Deterministic Pre/Post Trigger Capture Boundaries).
"""

import logging
from datetime import datetime, timezone
from typing import Callable

from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.trigger import TriggerCaptureRecord, TriggerConfig
from astro_test.storage.repository import TelemetryRepository
from astro_test.trigger.trigger_engine import TriggerEngine

logger = logging.getLogger("astro_test.trigger.service")


class TriggerService:
    """
    Service coordinating multi-rule trigger evaluation, durable persistence
    of captured pre/post trigger event buffers, and audit log generation.
    """

    def __init__(
        self,
        repository: TelemetryRepository,
        run_id: str = "DEFAULT_RUN",
        on_capture_event: Callable[[TriggerCaptureRecord], None] | None = None,
    ) -> None:
        self.repository = repository
        self.run_id = run_id
        self.on_capture_event = on_capture_event
        self.engine = TriggerEngine(
            run_id=run_id,
            on_capture_completed=self._handle_capture_completed,
        )

    def reset(self, run_id: str) -> None:
        """Resets engine state and updates owning run ID."""
        self.run_id = run_id
        self.engine.run_id = run_id
        self.engine.reset_all()

    def arm_all(self) -> None:
        """Arms all registered trigger detectors."""
        self.engine.arm_all()

    def add_trigger(self, config: TriggerConfig) -> None:
        """Registers a new deterministic trigger configuration."""
        self.engine.add_trigger(config)
        logger.info("TriggerService registered trigger: %s (%s on %s)",
                    config.trigger_id, config.trigger_type.value, config.source_channel_id)

    def remove_trigger(self, trigger_id: str) -> None:
        """Removes a trigger configuration."""
        self.engine.remove_trigger(trigger_id)

    def process_sample(self, sample: MeasurementRecord) -> list[TriggerCaptureRecord]:
        """
        Processes a measurement sample through all active trigger detectors.
        Completed captures are automatically persisted and returned.
        """
        return self.engine.process_sample(sample)

    def _handle_capture_completed(self, capture: TriggerCaptureRecord) -> None:
        """
        Callback invoked when a pre/post trigger capture completes:
        1. Persists capture record to SQLite via repository.
        2. Logs durable AuditEvent.
        3. Dispatches capture to external listener / UI signal.
        """
        try:
            # 1. Persist to SQLite
            self.repository.save_trigger_capture(capture)

            # 2. Record durable audit event
            self.repository.log_audit(
                AuditEvent(
                    actor="TriggerService",
                    action="TRIGGER_FIRED",
                    object_type="RUN",
                    object_id=capture.run_id,
                    timestamp=datetime.now(timezone.utc),
                    reason=(
                        f"Deterministic trigger '{capture.trigger_id}' ({capture.trigger_type.value}) "
                        f"for run '{capture.run_id}' fired on channel '{capture.triggered_channel_id}' at seq {capture.trigger_sequence_number} "
                        f"(val={capture.trigger_value:.3f}). Captured {capture.total_samples} samples "
                        f"(pre={capture.pre_trigger_count}, post={capture.post_trigger_count}). "
                        f"Payload SHA-256: {capture.capture_sha256[:12]}"
                    ),
                )
            )
        except Exception as exc:
            logger.error("Failed to persist trigger capture %s: %s", capture.capture_id, exc)

        if self.on_capture_event:
            try:
                self.on_capture_event(capture)
            except Exception as exc:
                logger.error("Error in on_capture_event callback: %s", exc)

    def get_captures_for_run(self, run_id: str | None = None) -> list[TriggerCaptureRecord]:
        """Retrieves persisted trigger captures from the repository."""
        target_run = run_id or self.run_id
        return self.repository.get_trigger_captures(target_run)
