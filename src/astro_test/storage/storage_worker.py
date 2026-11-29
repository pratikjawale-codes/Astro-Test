"""Background SQLite storage worker ensuring non-blocking persistence and zero telemetry discard."""

import collections
import logging
import math
import queue
import sqlite3
import threading
import time
from datetime import datetime
from typing import Any, Callable, Sequence

from astro_test.contracts.event import EventLifecycleState, EventRecord
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.storage.worker")


class StorageWorker:
    """
    Dedicated background persistence worker.
    Processes measurement batches and write operations off the main GUI thread,
    preventing SQLite I/O latency from dropping UI frames or stalling the event loop.
    Guarantees zero telemetry loss under queue saturation and bounded flushes.
    """

    def __init__(self, repository: TelemetryRepository, max_queue_size: int = 10000) -> None:
        self.repository = repository
        self._max_queue_size = max_queue_size
        self._queue: queue.Queue[Any] = queue.Queue(maxsize=max_queue_size)
        self._overflow_buffer: collections.deque[Any] = collections.deque()
        self._overflow_lock = threading.Lock()

        self._flush_condition = threading.Condition(threading.Lock())
        self._pending_batches: int = 0

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._worker_thread_id: int | None = None
        self._last_write_thread_id: int | None = None

        self._total_persisted: int = 0
        self._write_errors: int = 0
        self._overflow_count: int = 0
        self._batch_latencies_ms: collections.deque[float] = collections.deque(maxlen=10000)
        self._batch_checkpoint_counter: int = 0

    @property
    def batch_latencies_ms(self) -> list[float]:
        """Measured per-batch transaction write latencies in milliseconds."""
        return list(self._batch_latencies_ms)

    @property
    def mean_batch_latency_ms(self) -> float:
        """Mean per-batch transaction write latency in milliseconds."""
        return (sum(self._batch_latencies_ms) / len(self._batch_latencies_ms)) if self._batch_latencies_ms else 0.0

    @property
    def p95_batch_latency_ms(self) -> float:
        """
        95th percentile per-batch transaction write latency in milliseconds.
        Uses the standard Nearest-Rank percentile convention:
            rank = ceil(0.95 * N)
            index = rank - 1 (0-based)
        For N=40: rank = ceil(38.0) = 38 -> index 37 (the 38th of 40 values = exactly 95.0%).
        For N=100: rank = ceil(95.0) = 95 -> index 94 (the 95th of 100 values = exactly 95.0%).
        """
        if not self._batch_latencies_ms:
            return 0.0
        sorted_latencies = sorted(self._batch_latencies_ms)
        n = len(sorted_latencies)
        rank = math.ceil(0.95 * n)
        idx = max(0, min(n - 1, rank - 1))
        return sorted_latencies[idx]

    @property
    def worker_thread_id(self) -> int | None:
        """The thread ID of the active worker thread, or None if not started."""
        return self._worker_thread_id

    @property
    def last_write_thread_id(self) -> int | None:
        """The thread ID where the most recent SQLite insert executed."""
        return self._last_write_thread_id

    @property
    def total_persisted(self) -> int:
        """Total number of measurement records persisted to the database."""
        return self._total_persisted

    @property
    def write_errors(self) -> int:
        """Count of failed write operations."""
        return self._write_errors

    @property
    def queue_size(self) -> int:
        """Current number of pending batches in primary queue."""
        return self._queue.qsize()

    @property
    def overflow_count(self) -> int:
        """Count of batches absorbed into secondary overflow buffer under saturation."""
        return self._overflow_count

    @property
    def pending_count(self) -> int:
        """Total number of unwritten batches across primary and overflow queues."""
        with self._flush_condition:
            return self._pending_batches

    def is_alive(self) -> bool:
        """Whether the background worker thread is actively running."""
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Starts the background worker thread if not already running."""
        if self._thread is not None and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="AstroStorageWorker",
            daemon=True,
        )
        self._thread.start()
        logger.info("StorageWorker thread started.")

    def _enqueue_item(self, item: Any, item_desc: str = "item") -> bool:
        """
        Enqueues an item (measurement batch, event insert, or event update).
        Guarantees strict FIFO ordering across primary and overflow queues:
        if items are already waiting in the overflow buffer, subsequent items
        are appended to the overflow buffer rather than jumping ahead into the primary queue.
        """
        with self._flush_condition:
            self._pending_batches += 1

        with self._overflow_lock:
            if self._overflow_buffer:
                self._overflow_buffer.append(item)
                self._overflow_count += 1
                logger.debug(
                    "StorageWorker overflow active (%d queued, %d in overflow). Appending %s to overflow buffer.",
                    self._queue.qsize(),
                    len(self._overflow_buffer),
                    item_desc,
                )
                return True

            try:
                self._queue.put(item, block=False)
                return True
            except queue.Full:
                self._overflow_buffer.append(item)
                self._overflow_count += 1
                logger.warning(
                    "StorageWorker queue saturated (%d in queue). Absorbed %s into overflow buffer.",
                    self._queue.qsize(),
                    item_desc,
                )
                return True

    def enqueue_batch(self, batch: Sequence[MeasurementRecord]) -> bool:
        """
        Enqueues a batch of measurement records for asynchronous persistence.
        Guarantees zero discard: if primary queue is saturated, absorbs the batch
        into an internal overflow buffer and persists without loss.
        """
        if not batch:
            return True

        if not self.is_alive():
            self.start()

        # Decouple caller's list buffer
        records_to_write = list(batch)
        return self._enqueue_item(records_to_write, f"batch of {len(records_to_write)} records")

    def enqueue_event_insert(
        self,
        event: EventRecord,
        on_complete: Callable[[bool, str | None], None] | None = None,
    ) -> bool:
        """
        Enqueues an advisory event insert for background persistence off the GUI thread.
        Preserves strict FIFO ordering relative to measurement batches and event lifecycle updates.
        """
        if not self.is_alive():
            self.start()

        item = ("EVENT_INSERT", event, on_complete)
        return self._enqueue_item(item, f"event insert {event.event_id}")

    def enqueue_event_update(
        self,
        event_id: str,
        new_status: EventLifecycleState,
        actor: str | None = None,
        timestamp: datetime | None = None,
        review_actor: str | None = None,
        review_timestamp: datetime | None = None,
        review_note: str | None = None,
        on_complete: Callable[[bool, str | None], None] | None = None,
    ) -> bool:
        """
        Enqueues an advisory event lifecycle status update for background persistence off the GUI thread.
        Preserves strict FIFO ordering relative to event inserts and earlier updates.
        """
        if not self.is_alive():
            self.start()

        kwargs = {
            "event_id": event_id,
            "new_status": new_status,
            "actor": actor,
            "timestamp": timestamp,
            "review_actor": review_actor,
            "review_timestamp": review_timestamp,
            "review_note": review_note,
        }
        item = ("EVENT_UPDATE", kwargs, on_complete)
        return self._enqueue_item(item, f"event update {event_id} -> {new_status.value}")

    def flush(self, timeout: float | None = 5.0) -> bool:
        """
        Waits up to timeout seconds for all pending batches to be persisted to SQLite.
        Returns True if all pending batches persisted within timeout; False if timed out.
        Genuinely bounded: will not block indefinitely when timeout is set.
        """
        if self.pending_count == 0:
            return True
        if not self.is_alive():
            return False

        start_time = time.monotonic()
        with self._flush_condition:
            while self._pending_batches > 0:
                if timeout is not None:
                    elapsed = time.monotonic() - start_time
                    remaining = timeout - elapsed
                    if remaining <= 0:
                        logger.warning(
                            "StorageWorker flush timed out after %.2fs with %d pending batches.",
                            timeout,
                            self._pending_batches,
                        )
                        return False
                    self._flush_condition.wait(timeout=remaining)
                else:
                    self._flush_condition.wait()
            return self._pending_batches == 0

    def stop(self, timeout: float = 5.0) -> bool:
        """
        Flushes remaining items, terminates the background worker thread, and joins.
        Returns True if flushed, all pending work is zero, and terminated cleanly within timeout;
        False otherwise.
        """
        if not self.is_alive():
            return self.pending_count == 0

        start_time = time.monotonic()
        flushed = self.flush(timeout=timeout)

        # Truncate SQLite WAL file on stop to prevent disk growth
        if hasattr(self.repository, "db_manager"):
            try:
                self.repository.db_manager.checkpoint_wal("TRUNCATE")
            except (sqlite3.Error, OSError) as exc:
                logger.warning("Error during stop WAL checkpoint: %s", exc, exc_info=True)

        self._stop_event.set()
        # Wake worker loop if idle
        try:
            self._queue.put(None, timeout=0.1)
        except queue.Full as exc:
            logger.debug("Wake-up sentinel skipped; storage queue full: %s", exc)

        remaining = timeout - (time.monotonic() - start_time) if timeout else None
        if self._thread and remaining and remaining > 0:
            self._thread.join(timeout=remaining)
        elif self._thread:
            self._thread.join(timeout=0.5)

        is_thread_dead = (self._thread is None or not self._thread.is_alive())
        work_done = (self.pending_count == 0)
        clean = flushed and is_thread_dead and work_done

        # Keep thread handle if still alive OR if pending work remains
        if is_thread_dead and work_done:
            self._thread = None
        else:
            logger.warning(
                "StorageWorker thread %s did not terminate cleanly within %.2fs timeout "
                "(alive=%s, pending=%d) and remains active.",
                self._worker_thread_id,
                timeout,
                self.is_alive(),
                self.pending_count,
            )
        logger.info(
            "StorageWorker stopped. Clean=%s, Persisted=%d, Errors=%d, Overflows=%d, Pending=%d",
            clean,
            self._total_persisted,
            self._write_errors,
            self._overflow_count,
            self.pending_count,
        )
        return clean

    def _run(self) -> None:
        """Main worker loop executing in the background thread."""
        self._worker_thread_id = threading.get_ident()
        logger.debug("StorageWorker running on thread id: %s", self._worker_thread_id)

        while True:
            # Check loop exit condition: stop requested AND all pending work has reached zero!
            if self._stop_event.is_set() and self.pending_count == 0:
                break

            batch = None
            is_from_queue = False

            # 1. Drain from primary queue first (non-blocking)
            try:
                batch = self._queue.get_nowait()
                is_from_queue = True
            except queue.Empty:
                pass

            # If the item pulled from primary queue was the wake-up sentinel None:
            if is_from_queue and batch is None:
                self._queue.task_done()
                is_from_queue = False
                batch = None
                # If stop event is set and pending work reached zero, exit cleanly!
                if self._stop_event.is_set() and self.pending_count == 0:
                    break

            # 2. If primary queue did not yield a data batch, check overflow buffer
            if batch is None:
                with self._overflow_lock:
                    if self._overflow_buffer:
                        batch = self._overflow_buffer.popleft()
                        is_from_queue = False

            # 3. If still None (both primary queue and overflow were empty)
            if batch is None:
                if self._stop_event.is_set() and self.pending_count == 0:
                    break

                try:
                    batch = self._queue.get(timeout=0.05)
                    is_from_queue = True
                except queue.Empty:
                    continue

                if is_from_queue and batch is None:
                    self._queue.task_done()
                    is_from_queue = False
                    batch = None
                    if self._stop_event.is_set() and self.pending_count == 0:
                        break
                    continue

            if batch is None:
                continue

            # 4. Write item to SQLite off GUI thread
            try:
                self._last_write_thread_id = threading.get_ident()
                if isinstance(batch, list):
                    t_write_start = time.perf_counter()
                    count = self.repository.insert_raw_measurements_batch(batch)
                    t_write_end = time.perf_counter()
                    self._batch_latencies_ms.append((t_write_end - t_write_start) * 1000.0)
                    self._total_persisted += count

                    self._batch_checkpoint_counter += 1
                    if self._batch_checkpoint_counter % 25 == 0 and hasattr(self.repository, "db_manager"):
                        try:
                            self.repository.db_manager.check_and_checkpoint_wal()
                        except (sqlite3.Error, OSError) as exc:
                            logger.warning("Error during periodic WAL checkpoint check: %s", exc, exc_info=True)
                elif isinstance(batch, tuple) and batch[0] == "EVENT_INSERT":
                    _, event_rec, cb = batch
                    try:
                        self.repository.insert_event(event_rec)
                        if cb:
                            cb(True, None)
                    except Exception as exc:
                        self._write_errors += 1
                        logger.error("Error inserting event %s in StorageWorker: %s", event_rec.event_id, exc, exc_info=True)
                        if cb:
                            cb(False, str(exc))
                elif isinstance(batch, tuple) and batch[0] == "EVENT_UPDATE":
                    _, update_kwargs, cb = batch
                    try:
                        self.repository.update_event_lifecycle(**update_kwargs)
                        if cb:
                            cb(True, None)
                    except Exception as exc:
                        self._write_errors += 1
                        logger.error("Error updating event %s in StorageWorker: %s", update_kwargs.get("event_id"), exc, exc_info=True)
                        if cb:
                            cb(False, str(exc))
            except Exception as exc:
                self._write_errors += 1
                logger.error("StorageWorker unhandled execution error: %s", exc, exc_info=True)
            finally:
                if is_from_queue:
                    self._queue.task_done()
                with self._flush_condition:
                    self._pending_batches = max(0, self._pending_batches - 1)
                    if self._pending_batches == 0:
                        self._flush_condition.notify_all()
