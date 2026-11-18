"""CSV Replay acquisition source adapter."""

import csv
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from astra_test.acquisition.base_source import BaseAcquisitionSource, SourceStatus
from astra_test.contracts.measurement import MeasurementRecord

logger = logging.getLogger("astra_test.acquisition.csv_replay")


class CsvReplaySource(BaseAcquisitionSource):
    """
    Acquisition adapter that replays previously recorded telemetry CSV files.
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
    ) -> None:
        super().__init__(source_id=source_id, source_name="CSV Telemetry Replay")
        self.csv_path = Path(csv_path)
        self.playback_speed = playback_speed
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

            logger.info("Loading telemetry replay file: %s", self.csv_path)
            try:
                self._rows = self._load_and_validate_csv()
                self._samples_emitted = 0
                self._status = SourceStatus.CONNECTED
                logger.info("CSV replay loaded %d records successfully.", len(self._rows))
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

    def _load_and_validate_csv(self) -> list[MeasurementRecord]:
        records: list[MeasurementRecord] = []
        with open(self.csv_path, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            header_keys = set(reader.fieldnames or [])
            missing = self.MANDATORY_CSV_COLUMNS - header_keys
            if missing:
                raise ValueError(f"CSV missing mandatory columns: {missing}")

            for row in reader:
                rec = MeasurementRecord(
                    run_id=row["run_id"],
                    channel_id=row["channel_id"],
                    sensor_id=row["sensor_id"],
                    sequence_number=int(row["sequence_number"]),
                    source_timestamp=datetime.fromisoformat(row["source_timestamp"]),
                    receive_timestamp=datetime.fromisoformat(row["receive_timestamp"]),
                    raw_value=float(row["raw_value"]),
                    raw_unit=row["raw_unit"],
                    engineering_value=float(row["engineering_value"]),
                    engineering_unit=row["engineering_unit"],
                    quality_status=int(row["quality_status"]),
                    calibration_version=row.get("calibration_version", "CAL-V1"),
                    acquisition_source=row.get("acquisition_source", "CSV_REPLAY"),
                    schema_version=row.get("schema_version", "1.0.0"),
                )
                records.append(rec)
        return records

    def _replay_worker(self) -> None:
        try:
            for i, record in enumerate(self._rows):
                if self._stop_event.is_set():
                    break

                if self._callback:
                    self._callback(record)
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
