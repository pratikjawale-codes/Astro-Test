"""Deterministic Trigger Detection and Window Capture Engine.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 8.2).
Requirement: REQ-TRIG-001 (Deterministic Pre/Post Trigger Capture Boundaries).
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Callable

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.trigger import (
    TriggerCaptureRecord,
    TriggerConfig,
    TriggerRearmMode,
    TriggerState,
    TriggerType,
)
from astro_test.trigger.ring_buffer import CircularRingBuffer

logger = logging.getLogger("astro_test.trigger.engine")


class TriggerDetector:
    """
    Evaluates telemetry samples against a single TriggerConfig rule.
    Captures exact pre-trigger and post-trigger sample windows deterministically.
    """

    def __init__(
        self,
        config: TriggerConfig,
        run_id: str = "DEFAULT_RUN",
        on_capture: Callable[[TriggerCaptureRecord], None] | None = None,
    ) -> None:
        self.config = config
        self.run_id = run_id
        self.on_capture = on_capture
        self.state = TriggerState.ARMED

        # Bounded Pre-Trigger Circular Ring Buffer
        pre_cap = max(1, config.pre_trigger_samples)
        self.ring_buffer = CircularRingBuffer(capacity=pre_cap)

        # Internal capture tracking
        self.pre_samples: list[MeasurementRecord] = []
        self.trigger_sample: MeasurementRecord | None = None
        self.post_samples: list[MeasurementRecord] = []

        # Previous state tracking for edge/slope/pulse evaluation
        self._prev_sample: MeasurementRecord | None = None
        self._pulse_start_time: float | None = None
        self._pulse_active: bool = False

    def arm(self) -> None:
        """Arms the trigger detector for active evaluation."""
        self.reset()
        self.state = TriggerState.ARMED

    def reset(self) -> None:
        """Resets all internal buffers and state tracking."""
        self.state = TriggerState.RESET
        self.ring_buffer.clear()
        self.pre_samples = []
        self.trigger_sample = None
        self.post_samples = []
        self._prev_sample = None
        self._pulse_start_time = None
        self._pulse_active = False

    def evaluate_condition(self, sample: MeasurementRecord) -> bool:
        """
        Determines whether the incoming sample satisfies the configured trigger criteria.
        Returns True at the exact instant the trigger condition is met.
        """
        if not self.config.enabled:
            return False

        # Only evaluate samples matching the target channel
        if sample.channel_id != self.config.source_channel_id:
            return False

        val = sample.engineering_value
        prev = self._prev_sample

        # If no previous sample exists, establish baseline and return False
        if prev is None:
            if self.config.trigger_type == TriggerType.PULSE_WIDTH and val >= self.config.threshold_primary:
                self._pulse_active = True
                self._pulse_start_time = sample.source_timestamp.timestamp()
            return False

        prev_val = prev.engineering_value
        p_thresh = self.config.threshold_primary
        hyst = self.config.hysteresis
        t_type = self.config.trigger_type

        # 1. Rising Edge (prev <= T - H and curr >= T)
        if t_type == TriggerType.EDGE_RISING:
            return (prev_val <= (p_thresh - hyst)) and (val >= p_thresh)

        # 2. Falling Edge (prev >= T + H and curr <= T)
        if t_type == TriggerType.EDGE_FALLING:
            return (prev_val >= (p_thresh + hyst)) and (val <= p_thresh)

        # 3. Window Enter / Exit
        w_low = min(p_thresh, self.config.threshold_secondary if self.config.threshold_secondary is not None else p_thresh)
        w_high = max(p_thresh, self.config.threshold_secondary if self.config.threshold_secondary is not None else p_thresh)

        prev_in = (w_low <= prev_val <= w_high)
        curr_in = (w_low <= val <= w_high)

        if t_type == TriggerType.WINDOW_ENTER:
            return (not prev_in) and curr_in

        if t_type == TriggerType.WINDOW_EXIT:
            return prev_in and (not curr_in)

        # 4. Slope dV/dt (V/s)
        if t_type == TriggerType.SLOPE:
            dt = sample.source_timestamp.timestamp() - prev.source_timestamp.timestamp()
            if dt > 0:
                slope = abs(val - prev_val) / dt
                return slope >= p_thresh
            return False

        # 5. Delta (instantaneous step change)
        if t_type == TriggerType.DELTA:
            return abs(val - prev_val) >= p_thresh

        # 6. Pulse Width (duration signal stays above threshold)
        if t_type == TriggerType.PULSE_WIDTH:
            now_t = sample.source_timestamp.timestamp()
            min_dur = self.config.min_pulse_duration_s or 0.0
            max_dur = self.config.max_pulse_duration_s or float("inf")

            if val >= p_thresh:
                if not self._pulse_active:
                    self._pulse_active = True
                    self._pulse_start_time = now_t
                else:
                    duration = now_t - (self._pulse_start_time or now_t)
                    if min_dur <= duration <= max_dur:
                        self._pulse_active = False
                        return True
            else:
                self._pulse_active = False

        return False

    def process_sample(self, sample: MeasurementRecord) -> TriggerCaptureRecord | None:
        """
        Processes an incoming sample through the trigger state machine.
        Returns a completed TriggerCaptureRecord when the post-trigger window completes.
        """
        # Only process samples matching target channel
        if sample.channel_id != self.config.source_channel_id:
            return None

        # 1. State: ARMED (monitoring for trigger instant)
        if self.state == TriggerState.ARMED:
            fired = self.evaluate_condition(sample)

            if fired:
                self.state = TriggerState.TRIGGERED
                logger.info(
                    "Trigger fired: %s on channel %s at seq %d (val=%.3f)",
                    self.config.trigger_id, sample.channel_id, sample.sequence_number, sample.engineering_value
                )

                # Freeze pre-trigger buffer snapshot
                raw_pre = self.ring_buffer.snapshot()
                needed_pre = self.config.pre_trigger_samples
                self.pre_samples = raw_pre[-needed_pre:] if needed_pre > 0 else []
                self.trigger_sample = sample
                self.post_samples = []

                # If no post-trigger samples requested, complete immediately
                if self.config.post_trigger_samples <= 0:
                    return self._finalize_capture()
                else:
                    self.state = TriggerState.CAPTURING
            else:
                # Retain sample in circular ring buffer
                if self.config.pre_trigger_samples > 0:
                    self.ring_buffer.append(sample)

            self._prev_sample = sample
            return None

        # 2. State: CAPTURING (accumulating post-trigger samples)
        elif self.state == TriggerState.CAPTURING:
            self.post_samples.append(sample)
            self._prev_sample = sample

            if len(self.post_samples) >= self.config.post_trigger_samples:
                return self._finalize_capture()

        return None

    def _finalize_capture(self) -> TriggerCaptureRecord:
        """Compiles frozen pre-samples, trigger sample, and post-samples into verified record."""
        self.state = TriggerState.COMPLETED

        trig = self.trigger_sample
        if not trig:
            raise RuntimeError("Cannot finalize trigger capture without trigger sample")

        all_samples = list(self.pre_samples) + [trig] + list(self.post_samples)
        capture_uuid = f"CAP-{self.config.trigger_id}-{uuid.uuid4().hex[:8]}"

        record = TriggerCaptureRecord(
            capture_id=capture_uuid,
            run_id=self.run_id,
            trigger_id=self.config.trigger_id,
            trigger_type=self.config.trigger_type,
            triggered_channel_id=self.config.source_channel_id,
            trigger_timestamp_utc=trig.source_timestamp,
            trigger_sequence_number=trig.sequence_number,
            trigger_value=trig.engineering_value,
            pre_trigger_count=len(self.pre_samples),
            post_trigger_count=len(self.post_samples),
            total_samples=len(all_samples),
            samples=all_samples,
        ).with_computed_hash()

        logger.info(
            "Trigger capture completed: %s (total=%d, pre=%d, post=%d, SHA-256=%s)",
            capture_uuid, record.total_samples, record.pre_trigger_count,
            record.post_trigger_count, record.capture_sha256[:12]
        )

        if self.on_capture:
            try:
                self.on_capture(record)
            except Exception as exc:
                logger.error("Error in trigger on_capture callback: %s", exc)

        # Handle AUTO_REARM
        if self.config.rearm_mode == TriggerRearmMode.AUTO_REARM:
            logger.info("Auto-rearming trigger detector: %s", self.config.trigger_id)
            self.arm()

        return record


class TriggerEngine:
    """
    Coordinates evaluation of multiple concurrent TriggerConfig rules
    across incoming telemetry streams.
    """

    def __init__(
        self,
        run_id: str = "DEFAULT_RUN",
        configs: list[TriggerConfig] | None = None,
        on_capture_completed: Callable[[TriggerCaptureRecord], None] | None = None,
    ) -> None:
        self.run_id = run_id
        self.on_capture_completed = on_capture_completed
        self.detectors: dict[str, TriggerDetector] = {}
        self.completed_captures: list[TriggerCaptureRecord] = []

        if configs:
            for cfg in configs:
                self.add_trigger(cfg)

    def add_trigger(self, config: TriggerConfig) -> None:
        """Registers and arms a new trigger rule."""
        detector = TriggerDetector(
            config=config,
            run_id=self.run_id,
            on_capture=self._handle_capture_completed,
        )
        self.detectors[config.trigger_id] = detector

    def remove_trigger(self, trigger_id: str) -> None:
        """Removes a trigger detector."""
        self.detectors.pop(trigger_id, None)

    def arm_all(self) -> None:
        """Arms all active detectors."""
        for d in self.detectors.values():
            d.arm()

    def reset_all(self) -> None:
        """Resets all detectors."""
        for d in self.detectors.values():
            d.reset()

    def process_sample(self, sample: MeasurementRecord) -> list[TriggerCaptureRecord]:
        """
        Dispatches a measurement sample to all matching detectors.
        Returns list of any TriggerCaptureRecord instances completed during this sample.
        """
        completed: list[TriggerCaptureRecord] = []
        for detector in list(self.detectors.values()):
            cap = detector.process_sample(sample)
            if cap is not None:
                completed.append(cap)
        return completed

    def _handle_capture_completed(self, record: TriggerCaptureRecord) -> None:
        """Internal callback storing completed capture and invoking external handler."""
        self.completed_captures.append(record)
        if self.on_capture_completed:
            try:
                self.on_capture_completed(record)
            except Exception as exc:
                logger.error("Error in TriggerEngine on_capture_completed: %s", exc)
