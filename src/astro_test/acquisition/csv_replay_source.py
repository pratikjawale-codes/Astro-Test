"""CSV Replay acquisition source adapter."""

import csv
import hashlib
import logging
import shutil
import threading
import time
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from typing import Any, Callable

from astro_test.acquisition.base_source import BaseAcquisitionSource, SourceStatus
from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.hardware import AcquisitionState, AdapterDiagnostics
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.interchange.csv_importer import CsvFormatProfile, CsvImporter, InterchangeLossReport

logger = logging.getLogger("astro_test.acquisition.csv_replay")

MAX_CSV_FILE_SIZE_BYTES: int = 500 * 1024 * 1024  # 500 MB safety limit
MAX_CSV_ROW_COUNT: int = 1_000_000                # 1,000,000 row safety limit


def compute_file_sha256(path: Path) -> str:
    """Computes hexadecimal SHA-256 hash for file content verification."""
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def archive_source_file(
    source_path: Path | str,
    run_id: str,
    archive_dir: Path | str = "data/imported_sources",
    expected_hash: str | None = None,
) -> Path:
    """
    Saves a byte-for-byte controlled archival copy of the source CSV file
    alongside its SHA-256 hash so provenance can be reconstructed.
    If expected_hash is provided, verifies that source_path matches expected_hash
    (e.g., matching the hash computed when replay data was loaded into memory).
    If they differ, raises ValueError to prevent divergent provenance.
    """
    src_p = Path(source_path)
    if not src_p.exists():
        raise FileNotFoundError(f"Source file not found: {src_p}")
    dest_dir = Path(archive_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    file_hash = compute_file_sha256(src_p)
    if expected_hash and file_hash != expected_hash:
        raise ValueError(
            f"Source file content changed on disk since connection/loading: "
            f"expected SHA-256 {expected_hash}, found {file_hash} at archive time. "
            f"Run creation blocked to prevent provenance divergence; please reconnect or reload source."
        )

    dest_file = dest_dir / f"{run_id}_{file_hash[:12]}_{src_p.name}"
    if dest_file.exists() and compute_file_sha256(dest_file) == file_hash:
        logger.info("Controlled archival copy already exists: %s", dest_file)
        return dest_file

    shutil.copy2(src_p, dest_file)
    dest_hash = compute_file_sha256(dest_file)
    if dest_hash != file_hash:
        dest_file.unlink(missing_ok=True)
        raise RuntimeError("Source archival failed: SHA-256 checksum mismatch after copy")
    logger.info("Archived controlled copy of CSV source to: %s (SHA-256: %s)", dest_file, file_hash)
    return dest_file


class CsvReplaySource(BaseAcquisitionSource):
    """
    Acquisition adapter that replays previously recorded telemetry CSV files.
    Enforces file size and row limits, computes and retains SHA-256 hashes,
    and handles explicit timezone mapping, encoding, and delimiter options.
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
        default_timezone: tzinfo = timezone.utc,
        override_run_id: str | None = None,
        delimiter: str = ",",
        encoding: str = "utf-8",
        column_mapping: dict[str, str] | None = None,
        is_synthetic: bool = False,
        archived_copy_path: Path | None = None,
        format_profile: CsvFormatProfile | None = None,
        units_override: dict[str, str] | None = None,
        ignored_columns: list[str] | None = None,
    ) -> None:
        super().__init__(source_id=source_id, source_name="CSV Telemetry Replay")
        self.csv_path = Path(csv_path)
        self.playback_speed = playback_speed
        self.default_timezone = default_timezone
        self.override_run_id = override_run_id
        self.delimiter = delimiter
        self.encoding = encoding
        self.column_mapping = column_mapping or {}
        self.is_synthetic = is_synthetic
        self.archived_copy_path = archived_copy_path
        self.channel_configs: list[ChannelConfig] = []
        self.loss_report: InterchangeLossReport | None = None
        self.format_profile: CsvFormatProfile | None = format_profile
        self._preset_format_profile: CsvFormatProfile | None = format_profile
        self.units_override = units_override or {}
        self.ignored_columns = ignored_columns or []
        self.file_hash: str | None = None
        self.file_size_bytes: int = 0
        self.row_count: int = 0
        self.last_error: str | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._callback: Callable[[MeasurementRecord], None] | None = None
        self._lock = threading.Lock()
        self._rows: list[MeasurementRecord] = []
        self._backpressure_check: Callable[[], bool] | None = None

    def set_backpressure_check(self, check: Callable[[], bool] | None) -> None:
        """Sets an optional queue backpressure predicate to avoid dropping CSV rows during fast replay."""
        self._backpressure_check = check

    @property
    def is_cycle_indexed(self) -> bool:
        """True when the CSV uses cycle/step indices or unit/engine IDs rather than wall-clock time."""
        prof = self.format_profile
        if not prof:
            return False
        ts_col = (prof.timestamp_column or "").strip().lower()
        if ts_col in ("cycle_index", "cycle", "cycles", "step", "step_index"):
            return True
        headers_low = {c.strip().lower() for c in (prof.cleaned_headers or [])}
        return bool(headers_low & {"unit_number", "engine_id", "unit_id"}) and bool(prof.is_synthetic_timestamp)

    def connect(self) -> bool:
        with self._lock:
            self.last_error = None
            if not self.csv_path.exists():
                self.last_error = f"CSV file not found: {self.csv_path}"
                logger.error(self.last_error)
                self._status = SourceStatus.ERROR
                return False
            if not self.csv_path.is_file():
                self.last_error = f"Path is not a file: {self.csv_path}"
                logger.error(self.last_error)
                self._status = SourceStatus.ERROR
                return False

            self.file_size_bytes = self.csv_path.stat().st_size
            if self.file_size_bytes > MAX_CSV_FILE_SIZE_BYTES:
                self.last_error = (
                    f"CSV file exceeds maximum allowed size of {MAX_CSV_FILE_SIZE_BYTES // (1024 * 1024)} MB "
                    f"({self.file_size_bytes / (1024 * 1024):.2f} MB)"
                )
                logger.error(self.last_error)
                self._status = SourceStatus.ERROR
                raise ValueError(self.last_error)

            self.file_hash = compute_file_sha256(self.csv_path)
            logger.info("Computed SHA-256 for replay file %s: %s", self.csv_path.name, self.file_hash)

            try:
                if hasattr(self._rows, "clear"):
                    self._rows.clear()
                self._rows = self._load_and_validate_csv()
                self.row_count = len(self._rows)
                self._samples_emitted = 0
                self._status = SourceStatus.CONNECTED
                logger.info("CSV replay loaded %d records successfully (SHA-256: %s).", self.row_count, self.file_hash[:16])
                return True
            except Exception as exc:
                self.last_error = str(exc)
                logger.exception("Failed to parse CSV replay file: %s", exc)
                self._status = SourceStatus.ERROR
                return False

    def reload(self) -> bool:
        """Reloads the CSV file from disk, updates SHA-256 hash, and re-validates rows."""
        return self.connect()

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
            driver_version=f"CSV_PARSER_2.0_{hash_tag}",
            firmware_version=None,
            buffer_overrun_count=0,
            clock_sync_status="SYNCHRONIZED_UTC",
            eligible_for_physical_acquisition=False,
        )

    def _load_and_validate_csv(self) -> list[MeasurementRecord]:
        # 1. Use pre-configured format profile (e.g. from Ingestion Wizard) or detect automatically
        if self._preset_format_profile is not None:
            profile = self._preset_format_profile
        else:
            profile = CsvImporter.detect_format(
                self.csv_path,
                alias_map=self.column_mapping,
                override_delimiter=self.delimiter if self.delimiter != "," else None,
                override_encoding=self.encoding if self.encoding.lower() != "utf-8" else None,
                units_override=self.units_override or None,
                ignored_columns=self.ignored_columns or None,
            )
        self.format_profile = profile

        # 2. If wide format, execute memory-compact wide unpivoting (GAP-01)
        if profile.is_wide:
            effective_run_id = self.override_run_id or f"RUN-{self.csv_path.stem.upper()}"
            records, channel_configs, loss_report = CsvImporter.unpivot_wide_csv_lazy(
                self.csv_path,
                profile=profile,
                run_id=effective_run_id,
                alias_map=self.column_mapping,
            )
            if not records:
                raise ValueError(f"CSV file '{self.csv_path.name}' contains zero telemetry records.")
            invalid_warnings = [w for w in loss_report.validation_warnings if "invalid numeric" in w]
            if invalid_warnings and (
                len(invalid_warnings) / len(records) > 0.5
                or records.all_cells_non_finite_or_missing
            ):
                raise ValueError(
                    f"Rejected '{self.csv_path.name}': {invalid_warnings[0]} (check delimiter or decimal separator)."
                )
            unparseable_ts_warnings = [w for w in loss_report.validation_warnings if "unparseable timestamp" in w]
            if unparseable_ts_warnings and len(unparseable_ts_warnings) >= records.unique_timestamp_count:
                raise ValueError(
                    f"Rejected '{self.csv_path.name}': {unparseable_ts_warnings[0]}."
                )
            self.channel_configs = channel_configs
            self.loss_report = loss_report
            return records

        # 3. Tall / long-format ingestion (supports both strict 11-col ASTRO-TEST tall and flexible time,channel,value CSVs)
        effective_run_id = self.override_run_id
        records, channel_configs, loss_report = CsvImporter.load_tall_csv(
            self.csv_path,
            profile=profile,
            run_id=effective_run_id,
            default_timezone=self.default_timezone,
            alias_map=self.column_mapping,
            source_id=self.source_id,
        )
        self.channel_configs = channel_configs
        self.loss_report = loss_report
        return records

    @classmethod
    def inspect_csv(
        cls,
        csv_path: Path | str,
        max_preview: int = 5,
        delimiter: str = ",",
        encoding: str = "utf-8",
        default_timezone: tzinfo = timezone.utc,
        column_mapping: dict[str, str] | None = None,
        format_profile: CsvFormatProfile | None = None,
    ) -> dict[str, Any]:
        """
        Inspects and validates a CSV file without full streaming load:
        - File size and row limit checks
        - SHA-256 file hash computation
        - Header schema validation with optional column mapping
        - Full row-by-row parsing to detect malformed numeric/timestamp rows before activation
        - First N preview rows
        """
        path = Path(csv_path)
        if not path.exists():
            return {"valid": False, "error": f"File does not exist: {path}"}
        if not path.is_file():
            return {"valid": False, "error": f"Selected path is a directory, not a file: {path}"}

        size = path.stat().st_size
        if size > MAX_CSV_FILE_SIZE_BYTES:
            max_mb = MAX_CSV_FILE_SIZE_BYTES // (1024 * 1024)
            return {
                "valid": False,
                "error": f"File size ({size / (1024*1024):.1f} MB) exceeds maximum allowed limit ({max_mb} MB)",
                "file_size_bytes": size,
            }

        file_hash = compute_file_sha256(path)
        preview_rows: list[dict[str, Any]] = []
        malformed_rows: list[dict[str, Any]] = []
        total_rows = 0
        col_map = column_mapping or {}

        try:
            # Use supplied format profile or auto-detect format, delimiter, encoding, and decimal separator
            profile = format_profile or CsvImporter.detect_format(
                path,
                alias_map=col_map,
                override_delimiter=delimiter if delimiter != "," else None,
                override_encoding=encoding if encoding.lower() != "utf-8" else None,
            )
            preview_obj = CsvImporter.preview(path, profile=profile, max_rows=max_preview, alias_map=col_map)

            if profile.is_wide:
                err_msg = None
                if not preview_obj.is_valid:
                    err_msg = "; ".join(preview_obj.validation_warnings) or "Wide CSV failed validation."
                return {
                    "valid": preview_obj.is_valid,
                    "error": err_msg,
                    "file_hash": file_hash,
                    "file_size_bytes": size,
                    "headers": profile.cleaned_headers,
                    "preview_rows": preview_obj.preview_rows,
                    "total_rows": preview_obj.total_rows_estimated,
                    "malformed_rows": [],
                    "is_wide": True,
                    "channels": profile.channel_columns,
                    "channel_units": profile.channel_units,
                    "decimal_separator": profile.decimal_separator,
                    "delimiter": profile.delimiter,
                    "estimated_sample_rate_hz": profile.estimated_sample_rate_hz,
                    "is_relative_time": any("Relative timestamps detected" in w for w in preview_obj.validation_warnings),
                    "validation_warnings": preview_obj.validation_warnings,
                }

            eff_delim = profile.delimiter or delimiter
            eff_enc = profile.encoding or encoding

            with open(path, mode="r", encoding=eff_enc, newline="") as f:
                for _ in range(profile.header_row_index):
                    f.readline()

                reader = csv.DictReader(f, delimiter=eff_delim)
                headers = reader.fieldnames or []
                effective_headers = set(col_map.get(h, h) for h in headers)
                is_strict_tall = cls.MANDATORY_CSV_COLUMNS.issubset(effective_headers)

                if not is_strict_tall:
                    err_msg = None
                    if not preview_obj.is_valid:
                        err_msg = "; ".join(preview_obj.validation_warnings) or "Long-format CSV failed validation."
                    return {
                        "valid": preview_obj.is_valid,
                        "error": err_msg,
                        "file_hash": file_hash,
                        "file_size_bytes": size,
                        "headers": headers,
                        "preview_rows": preview_obj.preview_rows,
                        "total_rows": preview_obj.total_rows_estimated,
                        "malformed_rows": [],
                        "is_wide": False,
                        "channels": [ch["channel_id"] for ch in preview_obj.detected_channels],
                        "channel_units": profile.channel_units,
                        "decimal_separator": profile.decimal_separator,
                        "delimiter": eff_delim,
                        "estimated_sample_rate_hz": profile.estimated_sample_rate_hz,
                        "validation_warnings": preview_obj.validation_warnings,
                    }

                seen_ts_by_channel: dict[str, set[float]] = {}
                dup_ts_count = 0
                first_dup_row: int | None = None

                for row_idx, raw_row in enumerate(reader, start=1):
                    if not raw_row:
                        continue
                    total_rows += 1
                    if total_rows > MAX_CSV_ROW_COUNT:
                        return {
                            "valid": False,
                            "error": f"File exceeds maximum allowed row limit ({MAX_CSV_ROW_COUNT})",
                            "file_hash": file_hash,
                            "file_size_bytes": size,
                        }

                    row = {col_map.get(k, k): v for k, v in raw_row.items()}

                    if len(preview_rows) < max_preview:
                        preview_rows.append(row)

                    # Validate row fields (supporting ISO timestamps, epoch-ms, and locale decimals)
                    try:
                        src_str = row.get("source_timestamp")
                        if not src_str:
                            raise ValueError("Missing source_timestamp")
                        try:
                            num_src = CsvImporter._parse_float(src_str, profile.decimal_separator)
                            src_dt, _ = CsvImporter._numeric_time_to_utc(
                                num_src, profile.time_scale_to_seconds, profile.time_is_epoch, datetime.now(timezone.utc)
                            )
                            src_ts_key = num_src
                        except ValueError:
                            src_dt = CsvImporter._parse_iso_datetime(src_str, default_timezone)
                            src_ts_key = src_dt.timestamp()

                        ch_key = str(row.get("channel_id") or "__default__").strip()
                        ch_seen = seen_ts_by_channel.setdefault(ch_key, set())
                        if src_ts_key in ch_seen:
                            dup_ts_count += 1
                            if first_dup_row is None:
                                first_dup_row = total_rows
                        else:
                            ch_seen.add(src_ts_key)

                        rx_str = row.get("receive_timestamp")
                        if not rx_str:
                            raise ValueError("Missing receive_timestamp")
                        try:
                            num_rx = CsvImporter._parse_float(rx_str, profile.decimal_separator)
                            CsvImporter._numeric_time_to_utc(
                                num_rx, profile.time_scale_to_seconds, profile.time_is_epoch, datetime.now(timezone.utc)
                            )
                        except ValueError:
                            CsvImporter._parse_iso_datetime(rx_str, default_timezone)

                        int(row["sequence_number"])
                        CsvImporter._parse_float(row["raw_value"], profile.decimal_separator)
                        CsvImporter._parse_float(row["engineering_value"], profile.decimal_separator)
                        int(row["quality_status"])
                        if row.get("canonical_value") is not None and row.get("canonical_value") != "":
                            CsvImporter._parse_float(row["canonical_value"], profile.decimal_separator)
                    except Exception as row_exc:
                        if len(malformed_rows) < 50:
                            malformed_rows.append({
                                "row_index": row_idx,
                                "error": str(row_exc),
                                "row_data": dict(list(raw_row.items())[:6]),
                            })

        except Exception as exc:
            return {
                "valid": False,
                "error": f"Failed reading CSV: {exc}",
                "file_hash": file_hash,
                "file_size_bytes": size,
            }

        if malformed_rows:
            first_err = malformed_rows[0]
            return {
                "valid": False,
                "error": f"CSV preflight detected {len(malformed_rows)} malformed row(s) (Row {first_err['row_index']}: {first_err['error']})",
                "file_hash": file_hash,
                "file_size_bytes": size,
                "headers": headers,
                "total_rows": total_rows,
                "malformed_rows": malformed_rows,
                "preview_rows": preview_rows,
            }

        validation_warnings: list[str] = []
        if dup_ts_count > 0:
            validation_warnings.append(
                f"Duplicate timestamp warning: {dup_ts_count} duplicate timestamp(s) detected (first at row {first_dup_row})."
            )

        return {
            "valid": True,
            "file_hash": file_hash,
            "file_size_bytes": size,
            "headers": headers,
            "total_rows": total_rows,
            "preview_rows": preview_rows,
            "malformed_rows": [],
            "validation_warnings": validation_warnings,
        }

    def _replay_worker(self) -> None:
        try:
            total_records = len(self._rows)
            if total_records == 0:
                with self._lock:
                    self._status = SourceStatus.COMPLETED
                return

            if self.override_run_id and hasattr(self._rows, "run_id"):
                self._rows.run_id = self.override_run_id

            curr_rec = self._rows[0]
            t_start_file = curr_rec.source_timestamp
            wall_start = time.perf_counter()
            speed = max(0.01, self.playback_speed) if self.playback_speed > 0 else 0.0

            for i in range(total_records):
                if self._stop_event.is_set():
                    break

                record = curr_rec
                if self._backpressure_check is not None:
                    while not self._stop_event.is_set() and self._backpressure_check():
                        time.sleep(0.002)
                if self._stop_event.is_set():
                    break
                if self._callback:
                    emit_rec = record
                    if self.override_run_id and record.run_id != self.override_run_id:
                        emit_rec = record.model_copy(update={"run_id": self.override_run_id})
                    self._callback(emit_rec)
                    self._samples_emitted += 1

                next_rec = self._rows[i + 1] if i < total_records - 1 else None
                # High-precision time-accumulating pacing
                if speed > 0 and next_rec is not None:
                    delta_file = (next_rec.source_timestamp - t_start_file).total_seconds()
                    if delta_file < 0 or delta_file > 3600.0 * 24:
                        # Fallback for irregular timestamps
                        delta_local = (next_rec.source_timestamp - record.source_timestamp).total_seconds()
                        if 0 < delta_local <= 2.0:
                            time.sleep(min(delta_local / speed, 0.05))
                    else:
                        target_wall_elapsed = delta_file / speed
                        actual_wall_elapsed = time.perf_counter() - wall_start
                        ahead = target_wall_elapsed - actual_wall_elapsed
                        if ahead >= 0.002:
                            time.sleep(min(ahead, 0.05))
                elif speed == 0:
                    # Unthrottled: yield cooperatively so Qt GUI thread and ingestion pipeline stay synchronized
                    if (i + 1) % 2500 == 0:
                        time.sleep(0.001)

                if next_rec is not None:
                    curr_rec = next_rec

            with self._lock:
                if not self._stop_event.is_set():
                    self._status = SourceStatus.COMPLETED
                    logger.info("CSV replay completed. Emitted %d samples.", self._samples_emitted)
        except Exception as exc:
            logger.exception("Error during CSV replay streaming: %s", exc)
            with self._lock:
                self._status = SourceStatus.ERROR
