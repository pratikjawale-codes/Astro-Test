"""Telemetry Coordinator bridging IngestionPipeline, SQLite, and Qt UI."""

import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from PySide6.QtCore import QObject, QTimer, Signal

from astra_test.acquisition.ingestion_pipeline import IngestionPipeline
from astra_test.acquisition.simulator_source import SimulatorSource
from astra_test.contracts.channel import ChannelConfig, get_default_synthetic_channels
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.run import RunState, TestRunRecord
from astra_test.simulator.deterministic_simulator import DeterministicSimulator
from astra_test.storage.connection import DatabaseManager
from astra_test.storage.repository import TelemetryRepository
from astra_test.storage.storage_worker import StorageWorker

logger = logging.getLogger("astra_test.ui.coordinator")


class TelemetryCoordinator(QObject):
    """
    Central controller managing acquisition lifecycle, data persistence,
    stale channel monitoring, and throttled UI dispatch.
    """

    # Signals for UI views
    run_state_changed = Signal(str)  # RunState value
    sample_received = Signal(str, float, float)  # (channel_id, t_s, eng_val)
    telemetry_summary_updated = Signal(dict)  # channel_id -> {eng, raw, quality, rate}
    counters_updated = Signal(int, int)  # (total_samples, total_defects)
    channels_stale = Signal(list)  # list of stale channel IDs
    persistence_error_occurred = Signal(str)  # Persistence / flush error message

    def __init__(
        self,
        db_path: Path | str = "data/astra_telemetry.db",
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.channels = get_default_synthetic_channels()
        self.db_manager = DatabaseManager(db_path=db_path)
        self.repository = TelemetryRepository(self.db_manager)
        self.storage_worker = StorageWorker(self.repository)
        self.storage_worker.start()

        self._active_run: TestRunRecord | None = None
        self.last_shutdown_error: str | None = None
        self._start_perf_time: float | None = None
        self._latest_samples: dict[str, dict] = {}
        self._sample_batch_buffer: list[MeasurementRecord] = []
        self._channel_sample_counts: dict[str, int] = {}
        self._last_rate_time = time.time()

        # Build Ingestion Pipeline with Simulator
        self.simulator = DeterministicSimulator(seed=42, channels=self.channels)
        self.source = SimulatorSource(simulator=self.simulator, sample_rate_hz=50.0)
        self.pipeline = IngestionPipeline(source=self.source, channels=self.channels)

        # 1. Throttled UI Plot / Ingestion Drain Timer (30 Hz = ~33ms)
        self._drain_timer = QTimer(self)
        self._drain_timer.timeout.connect(self._drain_telemetry_queue)

        # 2. Watchdog Timer for Stale / Offline Channels (1 Hz)
        self._watchdog_timer = QTimer(self)
        self._watchdog_timer.timeout.connect(self._check_staleness)

    def start_new_run(
        self,
        run_name: str = "Synthetic Test Run",
        operator: str = "Test Operator",
    ) -> str:
        """Initializes and starts a new test run."""
        timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        run_id = f"RUN-{timestamp_str}"

        self._active_run = TestRunRecord(
            run_id=run_id,
            name=run_name,
            operator=operator,
            status=RunState.CONFIGURED,
            start_time=datetime.now(timezone.utc),
            is_synthetic=True,
        )

        # Persist run and channels into SQLite
        self.repository.create_run(self._active_run)
        self.repository.register_channels(run_id, list(self.channels.values()))

        # Start background storage and acquisition pipeline
        self.storage_worker.start()
        self.simulator.run_id = run_id
        self._start_perf_time = time.perf_counter()
        self.pipeline.start()

        self._active_run = self._active_run.model_copy(update={"status": RunState.RUNNING})
        self.repository.update_run_status(run_id, RunState.RUNNING)

        self._drain_timer.start(33)  # 30 Hz drain
        self._watchdog_timer.start(1000)  # 1 Hz watchdog

        self.run_state_changed.emit(RunState.RUNNING.value)
        logger.info("Test run started successfully: %s", run_id)
        return run_id

    def pause_run(self) -> None:
        """Pauses acquisition streaming."""
        if self._active_run and self._active_run.status == RunState.RUNNING:
            self.source.stop_stream()
            self._active_run = self._active_run.model_copy(update={"status": RunState.PAUSED})
            self.repository.update_run_status(self._active_run.run_id, RunState.PAUSED)
            self.run_state_changed.emit(RunState.PAUSED.value)

    def resume_run(self) -> None:
        """Resumes acquisition streaming."""
        if self._active_run and self._active_run.status == RunState.PAUSED:
            self.source.start_stream(self.pipeline._on_raw_record_received)
            self._active_run = self._active_run.model_copy(update={"status": RunState.RUNNING})
            self.repository.update_run_status(self._active_run.run_id, RunState.RUNNING)
            self.run_state_changed.emit(RunState.RUNNING.value)

    def stop_run(self, flush_timeout: float = 3.0) -> bool:
        """
        Stops and finalizes current test run.
        Reports persistence failures without blocking the GUI indefinitely.
        Returns True if run completed and persisted cleanly; False otherwise.
        """
        if not self._active_run or self._active_run.status == RunState.COMPLETED or getattr(self, "_is_closed", False):
            return True

        self._drain_timer.stop()
        self._watchdog_timer.stop()
        self.pipeline.stop()

        self.last_shutdown_error = None
        persistence_ok = True

        # 1. Flush any remaining samples in coordinator buffer to worker
        if not self._flush_batch_to_storage():
            persistence_ok = False
            self.last_shutdown_error = f"Failed to enqueue {len(self._sample_batch_buffer)} buffered samples"

        # 2. Bounded wait for StorageWorker to commit records
        flushed = self.storage_worker.flush(timeout=flush_timeout)
        if not flushed:
            persistence_ok = False
            pending = self.storage_worker.pending_count
            err_msg = f"Storage persistence timed out after {flush_timeout:.1f}s ({pending} batches pending)"
            self.last_shutdown_error = err_msg if not self.last_shutdown_error else f"{self.last_shutdown_error}; {err_msg}"
            logger.error("Run shutdown failure: %s", err_msg)
            self.persistence_error_occurred.emit(err_msg)

        if self.storage_worker.write_errors > 0:
            persistence_ok = False
            err_msg = f"Storage worker encountered {self.storage_worker.write_errors} write error(s)"
            self.last_shutdown_error = err_msg if not self.last_shutdown_error else f"{self.last_shutdown_error}; {err_msg}"
            logger.error("Run shutdown failure: %s", err_msg)
            self.persistence_error_occurred.emit(err_msg)

        # 3. Finalize run in SQLite safely
        end_time = datetime.now(timezone.utc)
        try:
            self.repository.update_run_status(self._active_run.run_id, RunState.COMPLETED, end_time=end_time)
            self.repository.update_run_summary(
                run_id=self._active_run.run_id,
                total_samples=self.pipeline.validator.total_ingested,
                total_missing=self.pipeline.validator.total_defective,
                total_duplicates=0,
                total_events=0,
            )
        except Exception as exc:
            persistence_ok = False
            err_msg = f"Database error updating run summary: {exc}"
            self.last_shutdown_error = err_msg if not self.last_shutdown_error else f"{self.last_shutdown_error}; {err_msg}"
            logger.error("Run shutdown DB update failure: %s", exc)
            self.persistence_error_occurred.emit(str(exc))

        self._active_run = self._active_run.model_copy(update={"status": RunState.COMPLETED, "end_time": end_time})
        self.run_state_changed.emit(RunState.COMPLETED.value)
        logger.info("Test run completed: %s (persistence_ok=%s)", self._active_run.run_id, persistence_ok)
        return persistence_ok

    def close(self, timeout: float = 2.0) -> bool:
        """
        Gracefully halts timers, acquisition pipeline, background storage worker, and DB.
        Propagates failed shutdown and preserves SQLite open if the worker is still active.
        Returns True if shutdown was completely clean, False otherwise.
        """
        if getattr(self, "_is_closed", False):
            return True

        clean = True
        if self._drain_timer.isActive():
            self._drain_timer.stop()
        if self._watchdog_timer.isActive():
            self._watchdog_timer.stop()
        if hasattr(self, "pipeline"):
            self.pipeline.stop()

        if hasattr(self, "storage_worker"):
            self._flush_batch_to_storage()
            worker_clean = self.storage_worker.stop(timeout=timeout)
            if not worker_clean or self.storage_worker.is_alive():
                clean = False
                err_msg = (
                    f"StorageWorker failed to terminate cleanly within {timeout:.1f}s "
                    f"(alive={self.storage_worker.is_alive()}, pending={self.storage_worker.pending_count}). "
                    "Database connection retained open to prevent corruption."
                )
                self.last_shutdown_error = err_msg
                logger.error("Coordinator close failure: %s", err_msg)
                self.persistence_error_occurred.emit(err_msg)

        # DO NOT close database while storage worker may still be active
        if hasattr(self, "db_manager"):
            if hasattr(self, "storage_worker") and self.storage_worker.is_alive():
                logger.warning("DatabaseManager.close() skipped: StorageWorker is still running.")
            else:
                self._is_closed = True
                self.db_manager.close()

        return clean

    def _drain_telemetry_queue(self) -> None:
        """Drains validated samples from pipeline queue and updates UI & batch buffer."""
        records = self.pipeline.drain_records(max_records=150)
        if not records:
            return

        now = time.time()
        dt_rate = now - self._last_rate_time

        for rec in records:
            # 1. Update plot point
            t_offset = (rec.source_timestamp - (self._active_run.start_time or rec.source_timestamp)).total_seconds()
            self.sample_received.emit(rec.channel_id, t_offset, rec.engineering_value)

            # 2. Update telemetry card tracking
            self._channel_sample_counts[rec.channel_id] = self._channel_sample_counts.get(rec.channel_id, 0) + 1
            rate = (self._channel_sample_counts[rec.channel_id] / dt_rate) if dt_rate > 0.5 else 0.0

            self._latest_samples[rec.channel_id] = {
                "engineering_value": rec.engineering_value,
                "raw_value": rec.raw_value,
                "quality_status": rec.quality_status,
                "rate_hz": rate,
            }

            self._sample_batch_buffer.append(rec)

        if dt_rate > 1.0:
            self._last_rate_time = now
            self._channel_sample_counts.clear()

        # Emit summary update to cards
        self.telemetry_summary_updated.emit(self._latest_samples)
        self.counters_updated.emit(
            self.pipeline.validator.total_ingested,
            self.pipeline.validator.total_defective,
        )

        # Batch write to background worker if buffer reaches threshold
        if len(self._sample_batch_buffer) >= 50:
            self._flush_batch_to_storage()

    def _flush_batch_to_storage(self) -> bool:
        """Dispatches buffered samples to background StorageWorker without discarding."""
        if not self._sample_batch_buffer:
            return True
        success = self.storage_worker.enqueue_batch(self._sample_batch_buffer)
        if success:
            self._sample_batch_buffer.clear()
            return True
        else:
            logger.warning(
                "StorageWorker enqueue failed. Retaining %d samples in memory buffer for retry.",
                len(self._sample_batch_buffer),
            )
            return False

    def _check_staleness(self) -> None:
        """Watchdog check for stale/disconnected channels."""
        stale_channels = self.pipeline.validator.check_stale_channels()
        if stale_channels:
            self.channels_stale.emit(stale_channels)
