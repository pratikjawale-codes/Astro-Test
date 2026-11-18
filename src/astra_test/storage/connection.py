"""SQLite database connection and migration manager."""

import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Generator

from astra_test.storage.schema import CREATE_SCHEMA_SQL, SCHEMA_VERSION

logger = logging.getLogger("astra_test.storage.connection")


class DatabaseManager:
    """
    Manages SQLite database connections, WAL mode pragmas, schema migrations,
    and thread-safe concurrent access via connection locking.
    """

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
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

        # Enable WAL mode for disk-based databases
        if self.db_path != ":memory:":
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")

        return conn

    def _initialize_schema(self) -> None:
        """Applies initial schema DDL and records migration version."""
        with self.transaction() as cur:
            cur.executescript(CREATE_SCHEMA_SQL)

            # Record schema migration version
            cur.execute("SELECT version_id FROM schema_migrations WHERE version_id = ?", (SCHEMA_VERSION,))
            if not cur.fetchone():
                now_utc = datetime.now(timezone.utc).isoformat()
                cur.execute(
                    "INSERT INTO schema_migrations (version_id, applied_at, description) VALUES (?, ?, ?)",
                    (SCHEMA_VERSION, now_utc, "Initial ASTRA-TEST persistence schema v1.0.0"),
                )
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

    def close(self) -> None:
        """Thread-safely closes the underlying database connection."""
        with self._lock:
            try:
                self._conn.close()
                logger.info("Database connection closed: %s", self.db_path)
            except Exception as exc:
                logger.warning("Error closing database: %s", exc)
