"""CSV Replay acquisition source adapter."""

import csv
import hashlib
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from astra_test.acquisition.base_source import BaseAcquisitionSource, SourceStatus
from astra_test.contracts.hardware import AcquisitionState, AdapterDiagnostics
from astra_test.contracts.measurement import MeasurementRecord

logger = logging.getLogger("astra_test.acquisition.csv_replay")

MAX_CSV_FILE_SIZE_BYTES: int = 100 * 1024 * 1024  # 100 MB safety limit
MAX_CSV_ROW_COUNT: int = 500_000                  # 500,000 row safety limit


def compute_file_sha256(path: Path) -> str:
    """Computes hexadecimal SHA-256 hash for file content verification."""
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


class CsvReplaySource(BaseAcquisitionSource):
    """
    Acquisition adapter that replays previously recorded telemetry CSV files.
    Enforces file size and row limits, computes and retains SHA-256 hashes,
    and handles explicit timezone mapping.
    """

    MANDATORY_CSV_COLUMNS = {
        "run_id",
        "channel_id",
        "sensor_id",
        "sequence_number",
        "source_timestamp",
        "receive_timestamp",
        "raw_value",
        "raw_unit",
        "engineering_value",
        "engineering_unit",
        "quality_status",
    }

    def __init__(
        self,
        csv_path: Path | str,
        playback_speed: float = 1.0,
        source_id: str = "CSV_REPLAY_01",
        default_timezone: timezone = timezone.utc,
        override_run_id: str | None = None,
    ) -> None:
        super().__init__(source_id=source_id, source_name="CSV Telemetry Replay")
        self.csv_path = Path(csv_path)
        self.playback_speed = playback_speed
        self.default_timezone = default_timezone
        self.override_run_id = override_run_id
        self.file_hash: str | None = None
        self.file_size_bytes: int = 0
        self.row_count: int = 0
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._callback: Callable[[MeasurementRecord], None] | None = None
        self._lock = threading.Lock()
        self._rows: list[MeasurementRecord] = []

    def connect(self) -> bool:
        with self._lock:
            if not self.csv_path.exists():
                logger.error("CSV file not found: %s", self.csv_path)
                self._status = SourceStatus.ERROR
                return False

            self.file_size_bytes = self.csv_path.stat().st_size
            if self.file_size_bytes > MAX_CSV_FILE_SIZE_BYTES:
                logger.error(
                    "CSV file size (%d bytes) exceeds maximum limit (%d bytes)",
                    self.file_size_bytes,
                    MAX_CSV_FILE_SIZE_BYTES,
                )
                self._status = SourceStatus.ERROR
                raise ValueError(
                    f"CSV file exceeds maximum allowed size of {MAX_CSV_FILE_SIZE_BYTES // (1024 * 1024)} MB "
                    f"({self.file_size_bytes / (1024 * 1024):.2f} MB)"
                )

            self.file_hash = compute_file_sha256(self.csv_path)
            logger.info("Computed SHA-256 for replay file %s: %s", self.csv_path.name, self.file_hash)

            try:
                self._rows = self._load_and_validate_csv()
                self.row_count = len(self._rows)
                self._samples_emitted = 0
                self._status = SourceStatus.CONNECTED
                logger.info("CSV replay loaded %d records successfully (SHA-256: %s).", self.row_count, self.file_hash[:16])
                return True
            except Exception as exc:
                logger.exception("Failed to parse CSV replay file: %s", exc)
                self._status = SourceStatus.ERROR
                return False

    def disconnect(self) -> None:
        self.stop_stream()
        with self._lock:
            self._rows.clear()
            self._status = SourceStatus.DISCONNECTED

    def start_stream(self, callback: Callable[[MeasurementRecord], None]) -> None:
        with self._lock:
            if self._status != SourceStatus.CONNECTED:
                if not self.connect():
                    raise RuntimeError(f"Cannot start replay: failed to connect to {self.csv_path}")

            self._callback = callback
            self._stop_event.clear()
            self._status = SourceStatus.STREAMING
            self._thread = threading.Thread(
                target=self._replay_worker,
                name=f"CsvReplayWorker-{self.source_id}",
                daemon=True,
            )
            self._thread.start()

    def stop_stream(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        with self._lock:
            if self._status == SourceStatus.STREAMING:
                self._status = SourceStatus.CONNECTED

    @property
    def diagnostics(self) -> AdapterDiagnostics:
        """Operational diagnostics and health status for CSV replay adapter."""
        state_map = {
            SourceStatus.DISCONNECTED: AcquisitionState.DISCONNECTED,
            SourceStatus.CONNECTING: AcquisitionState.CONFIG_VALIDATED,
            SourceStatus.CONNECTED: AcquisitionState.ARMED,
            SourceStatus.STREAMING: AcquisitionState.ACQUIRING,
            SourceStatus.PAUSED: AcquisitionState.ARMED,
            SourceStatus.ERROR: AcquisitionState.ERROR,
            SourceStatus.COMPLETED: AcquisitionState.CLOSED,
        }
        hash_tag = self.file_hash[:8] if self.file_hash else "UNLOADED"
        return AdapterDiagnostics(
            adapter_id=self.source_id,
            device_identity_verified=True,
            connection_state=state_map.get(self._status, AcquisitionState.DISCONNECTED),
            read_only_capability_confirmed=True,
            driver_version=f"CSV_PARSER_1.0_{hash_tag}",
            firmware_version=None,
            buffer_overrun_count=0,
            clock_sync_status="SYNCHRONIZED_UTC",
            eligible_for_physical_acquisition=False,
        )

    def _load_and_validate_csv(self) -> list[MeasurementRecord]:
        records: list[MeasurementRecord] = []
        with open(self.csv_path, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            header_keys = set(reader.fieldnames or [])
            missing = self.MANDATORY_CSV_COLUMNS - header_keys
            if missing:
                raise ValueError(f"CSV missing mandatory columns: {missing}")

            for row_idx, row in enumerate(reader, start=1):
                if row_idx > MAX_CSV_ROW_COUNT:
                    raise ValueError(f"CSV row count exceeds maximum allowed limit of {MAX_CSV_ROW_COUNT}")

                src_ts = datetime.fromisoformat(row["source_timestamp"])
                if src_ts.tzinfo is None:
                    logger.warning(
                        "Row %d: encountered timezone-naive source_timestamp '%s'; setting configured timezone %s",
                        row_idx,
                        row["source_timestamp"],
                        self.default_timezone,
                    )
                    src_ts = src_ts.replace(tzinfo=self.default_timezone)

                rx_ts = datetime.fromisoformat(row["receive_timestamp"])
                if rx_ts.tzinfo is None:
                    rx_ts = rx_ts.replace(tzinfo=self.default_timezone)

                can_val = float(row["canonical_value"]) if row.get("canonical_value") is not None and row.get("canonical_value") != "" else None
                can_unit = row.get("canonical_unit") or None

                rec = MeasurementRecord(
                    run_id=row["run_id"],
                    channel_id=row["channel_id"],
                    sensor_id=row["sensor_id"],
                    sequence_number=int(row["sequence_number"]),
                    source_timestamp=src_ts,
                    receive_timestamp=rx_ts,
                    raw_value=float(row["raw_value"]),
                    raw_unit=row["raw_unit"],
                    engineering_value=float(row["engineering_value"]),
                    engineering_unit=row["engineering_unit"],
                    canonical_value=can_val,
                    canonical_unit=can_unit,
                    raw_payload_hash=self.file_hash,
                    quality_status=int(row["quality_status"]),
                    calibration_version=row.get("calibration_version", "CAL-V1"),
                    acquisition_source=row.get("acquisition_source", "CSV_REPLAY"),
                    schema_version=row.get("schema_version", "2.0.0"),
                )
                records.append(rec)
        return records

    @classmethod
    def inspect_csv(cls, csv_path: Path | str, max_preview: int = 5) -> dict[str, Any]:
        """
        Inspects a CSV file without full streaming load:
        returns file size, sha256 hash, header validation, row count, and preview rows.
        """
        path = Path(csv_path)
        if not path.exists():
            return {"valid": False, "error": f"File does not exist: {path}"}

        size = path.stat().st_size
        if size > MAX_CSV_FILE_SIZE_BYTES:
            return {
                "valid": False,
                "error": f"File size ({size / (1024*1024):.1f} MB) exceeds maximum allowed limit (100 MB)",
                "file_size_bytes": size,
            }

        file_hash = compute_file_sha256(path)
        rows: list[dict] = []
        total_rows = 0
        try:
            with open(path, mode="r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                headers = reader.fieldnames or []
                missing = cls.MANDATORY_CSV_COLUMNS - set(headers)
                if missing:
                    return {
                        "valid": False,
                        "error": f"CSV missing mandatory columns: {missing}",
                        "file_hash": file_hash,
                        "file_size_bytes": size,
                        "headers": headers,
                    }
                for r in reader:
                    total_rows += 1
                    if len(rows) < max_preview:
                        rows.append(r)
                    if total_rows > MAX_CSV_ROW_COUNT:
                        return {
                            "valid": False,
                            "error": f"File exceeds maximum allowed row limit ({MAX_CSV_ROW_COUNT})",
                            "file_hash": file_hash,
                            "file_size_bytes": size,
                        }
        except Exception as exc:
            return {
                "valid": False,
                "error": f"Failed reading CSV: {exc}",
                "file_hash": file_hash,
                "file_size_bytes": size,
            }

        return {
            "valid": True,
            "file_hash": file_hash,
            "file_size_bytes": size,
            "headers": headers,
            "total_rows": total_rows,
            "preview_rows": rows,
        }

    def _replay_worker(self) -> None:
        try:
            for i, record in enumerate(self._rows):
                if self._stop_event.is_set():
                    break

                if self._callback:
                    emit_rec = record
                    if self.override_run_id and record.run_id != self.override_run_id:
                        emit_rec = record.model_copy(update={"run_id": self.override_run_id})
                    self._callback(emit_rec)
                    self._samples_emitted += 1

                # If pacing is enabled and there is a next record, pause accordingly
                if self.playback_speed > 0 and i < len(self._rows) - 1:
                    next_rec = self._rows[i + 1]
                    delta_s = (next_rec.source_timestamp - record.source_timestamp).total_seconds()
                    if delta_s > 0:
                        sleep_s = delta_s / self.playback_speed
                        time.sleep(min(sleep_s, 1.0))

            with self._lock:
                if not self._stop_event.is_set():
                    self._status = SourceStatus.COMPLETED
                    logger.info("CSV replay completed. Emitted %d samples.", self._samples_emitted)
        except Exception as exc:
            logger.exception("Error during CSV replay streaming: %s", exc)
            with self._lock:
                self._status = SourceStatus.ERROR
