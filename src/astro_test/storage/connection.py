"""SQLite database connection and migration manager."""

import logging
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Generator

from astro_test.storage.migrations import apply_migrations
from astro_test.storage.schema import CREATE_SCHEMA_SQL, SCHEMA_VERSION

logger = logging.getLogger("astro_test.storage.connection")


class DatabaseManager:
    """
    Manages SQLite database connections, WAL mode pragmas, schema migrations,
    and thread-safe concurrent access via connection locking.
    """

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._last_wal_checkpoint_time = time.monotonic()
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        self._conn = self._create_connection()
        self._initialize_schema()

    @property
    def connection(self) -> sqlite3.Connection:
        """Active SQLite connection instance."""
        return self._conn

    @property
    def lock(self) -> threading.RLock:
        """Connection lock protecting concurrent reads and writes."""
        return self._lock

    def _create_connection(self) -> sqlite3.Connection:
        """Opens SQLite connection and enables strict integrity pragmas."""
        conn = sqlite3.connect(
            self.db_path,
            check_same_thread=False,
            timeout=30.0,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 30000;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        conn.execute("PRAGMA cache_size = -64000;")

        # Enable WAL mode for disk-based databases
        if self.db_path != ":memory:":
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")

        return conn

    def _initialize_schema(self) -> None:
        """Applies initial schema DDL and runs pending migrations."""
        with self.transaction() as cur:
            cur.executescript(CREATE_SCHEMA_SQL)

        with self._lock:
            apply_migrations(self._conn)

        logger.info("Database schema v%s initialized for: %s", SCHEMA_VERSION, self.db_path)

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Cursor, None, None]:
        """Thread-safe context manager providing ACID transaction semantics."""
        with self._lock:
            cursor = self._conn.cursor()
            try:
                yield cursor
                self._conn.commit()
            except Exception as exc:
                self._conn.rollback()
                logger.error("Transaction rolled back due to error: %s", exc)
                raise
            finally:
                cursor.close()

    @contextmanager
    def cursor(self) -> Generator[sqlite3.Cursor, None, None]:
        """Thread-safe context manager yielding a cursor under the connection lock."""
        with self._lock:
            cur = self._conn.cursor()
            try:
                yield cur
            finally:
                cur.close()

    def check_integrity(self, quick: bool = False) -> bool:
        """Executes PRAGMA quick_check or integrity_check and returns True if database is clean."""
        pragma = "PRAGMA quick_check;" if quick else "PRAGMA integrity_check;"
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute(pragma)
                rows = cur.fetchall()
                return len(rows) == 1 and rows[0][0] == "ok"
            finally:
                cur.close()

    def checkpoint_wal(self, mode: str = "PASSIVE") -> None:
        """Executes a WAL checkpoint (PASSIVE, FULL, RESTART, or TRUNCATE)."""
        if self.db_path != ":memory:":
            with self._lock:
                cur = self._conn.cursor()
                try:
                    cur.execute(f"PRAGMA wal_checkpoint({mode});")
                    self._last_wal_checkpoint_time = time.monotonic()
                finally:
                    cur.close()

    def get_wal_size_bytes(self) -> int:
        """Returns the current size of the SQLite WAL file in bytes, or 0 if absent/in-memory."""
        if self.db_path == ":memory:":
            return 0
        wal_path = f"{self.db_path}-wal"
        if os.path.exists(wal_path):
            try:
                return os.path.getsize(wal_path)
            except OSError:
                return 0
        return 0

    def check_and_checkpoint_wal(
        self,
        max_wal_bytes: int = 250 * 1024 * 1024,
        checkpoint_mode: str = "TRUNCATE",
        max_age_seconds: float = 900.0,
    ) -> bool:
        """
        Monitors WAL growth and auto-checkpoints when size exceeds max_wal_bytes (default 250 MB)
        or when time since last checkpoint exceeds max_age_seconds (default 15 minutes).
        Guarantees .db-wal file stays strictly bounded during long test runs.
        """
        if self.db_path == ":memory:":
            return False

        wal_size = self.get_wal_size_bytes()
        time_since_last = time.monotonic() - self._last_wal_checkpoint_time

        needs_checkpoint = (wal_size >= max_wal_bytes) or (time_since_last >= max_age_seconds and wal_size > 0)
        if needs_checkpoint:
            logger.info(
                "Triggering auto WAL checkpoint (%s): size=%.2f MB, age=%.1f s",
                checkpoint_mode,
                wal_size / (1024 * 1024),
                time_since_last,
            )
            self.checkpoint_wal(mode=checkpoint_mode)
            return True
        return False

    def backup_database(self, dest_path: Path | str, pages_per_step: int = 100) -> Path:
        """
        Creates an online, point-in-time SQLite backup safely while WAL transactions are active.
        Verifies backup integrity before completing.
        """
        dest_p = Path(dest_path)
        dest_p.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self.checkpoint_wal("PASSIVE")
            dest_conn = sqlite3.connect(str(dest_p))
            try:
                self._conn.backup(dest_conn, pages=pages_per_step)
            finally:
                dest_conn.close()

        # Integrity verification on backup file
        verify_conn = sqlite3.connect(str(dest_p))
        try:
            cur = verify_conn.cursor()
            cur.execute("PRAGMA integrity_check;")
            res = cur.fetchall()
            if not (len(res) == 1 and res[0][0] == "ok"):
                raise RuntimeError(f"Database backup failed integrity verification: {res}")
        finally:
            verify_conn.close()

        logger.info("Online database backup created and verified: %s", dest_p)
        return dest_p

    def restore_database(self, src_path: Path | str) -> bool:
        """
        Restores database state from a verified backup file using SQLite online backup API.
        Enforces integrity check and foreign key consistency before and after restore.
        """
        src_p = Path(src_path)
        if not src_p.exists():
            raise FileNotFoundError(f"Source backup file not found: {src_p}")

        # Pre-verify source file
        src_conn = sqlite3.connect(str(src_p))
        try:
            cur = src_conn.cursor()
            cur.execute("PRAGMA integrity_check;")
            res = cur.fetchall()
            if not (len(res) == 1 and res[0][0] == "ok"):
                raise ValueError(f"Backup file failed pre-restore integrity check: {res}")
            cur.execute("PRAGMA foreign_key_check;")
            fk_errs = cur.fetchall()
            if fk_errs:
                raise ValueError(f"Backup file failed foreign key check: {fk_errs}")
        finally:
            src_conn.close()

        # Perform atomic restore
        with self._lock:
            src_conn = sqlite3.connect(str(src_p))
            try:
                src_conn.backup(self._conn)
            finally:
                src_conn.close()

            cur = self._conn.cursor()
            try:
                cur.execute("PRAGMA foreign_keys = ON;")
                cur.execute("PRAGMA integrity_check;")
                res = cur.fetchall()
                if not (len(res) == 1 and res[0][0] == "ok"):
                    raise RuntimeError(f"Database failed post-restore integrity check: {res}")
                cur.execute("PRAGMA foreign_key_check;")
                fk_errs = cur.fetchall()
                if fk_errs:
                    raise RuntimeError(f"Database failed post-restore foreign key check: {fk_errs}")
            finally:
                cur.close()

        logger.info("Database successfully restored and verified from: %s", src_p)
        return True

    def close(self) -> None:
        """Thread-safely closes the underlying database connection."""
        with self._lock:
            try:
                self._conn.close()
                logger.info("Database connection closed: %s", self.db_path)
            except sqlite3.Error as exc:
                logger.warning("Error closing database: %s", exc, exc_info=True)
