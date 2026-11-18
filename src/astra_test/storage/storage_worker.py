"""Background SQLite storage worker ensuring non-blocking persistence."""

import logging
import queue
import threading
from typing import Sequence

from astra_test.contracts.measurement import MeasurementRecord
from astra_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astra_test.storage.worker")


class StorageWorker:
    """
    Dedicated background persistence worker.
    Processes measurement batches and write operations off the main GUI thread,
    preventing SQLite I/O latency from dropping UI frames or stalling the event loop.
    """

    def __init__(self, repository: TelemetryRepository, max_queue_size: int = 10000) -> None:
        self.repository = repository
        self._queue: queue.Queue[list[MeasurementRecord] | None] = queue.Queue(maxsize=max_queue_size)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._worker_thread_id: int | None = None
        self._last_write_thread_id: int | None = None
        self._total_persisted: int = 0
        self._write_errors: int = 0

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
        """Current number of pending batches in queue."""
        return self._queue.qsize()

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
            name="AstraStorageWorker",
            daemon=True,
        )
        self._thread.start()
        logger.info("StorageWorker thread started.")

    def enqueue_batch(self, batch: Sequence[MeasurementRecord]) -> bool:
        """
        Enqueues a batch of measurement records for asynchronous persistence.
        Returns True if enqueued, False if dropped or queue full.
        """
        if not batch:
            return True

        if not self.is_alive():
            self.start()

        # Decouple caller's list buffer
        records_to_write = list(batch)
        try:
            self._queue.put(records_to_write, block=False)
            return True
        except queue.Full:
            logger.error(
                "StorageWorker queue full (%d pending). Dropping batch of %d records!",
                self._queue.qsize(),
                len(records_to_write),
            )
            self._write_errors += 1
            return False

    def flush(self, timeout: float = 5.0) -> None:
        """Blocks until all queued items have been written to SQLite."""
        if not self.is_alive():
            return
        self._queue.join()

    def stop(self, timeout: float = 5.0) -> None:
        """Flushes remaining items, terminates the background worker thread, and joins."""
        if not self.is_alive():
            return

        self._stop_event.set()
        # Enqueue sentinel to wake up worker loop if idle
        try:
            self._queue.put(None, timeout=0.5)
        except queue.Full:
            pass

        if self._thread:
            self._thread.join(timeout=timeout)
            if self._thread.is_alive():
                logger.warning("StorageWorker thread did not terminate within %0.1fs timeout.", timeout)
        self._thread = None
        logger.info("StorageWorker thread stopped. Total persisted: %d", self._total_persisted)

    def _run(self) -> None:
        """Main worker loop executing in the background thread."""
        self._worker_thread_id = threading.get_ident()
        logger.debug("StorageWorker running on thread id: %s", self._worker_thread_id)

        while not self._stop_event.is_set() or not self._queue.empty():
            try:
                batch = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue

            if batch is None:
                self._queue.task_done()
                break

            try:
                self._last_write_thread_id = threading.get_ident()
                count = self.repository.insert_raw_measurements_batch(batch)
                self._total_persisted += count
            except Exception as exc:
                self._write_errors += 1
                logger.error("Error inserting measurement batch in StorageWorker: %s", exc)
            finally:
                self._queue.task_done()
