"""Wide and Tall CSV Import, Format Detection, Schema Validation, and Unpivoting Engine.

Governing Specification: ASTRA-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
Solves:
- GAP-01: Inability to ingest wide-format matrix CSV files (Time + N Channels).
- GAP-02: SQLite foreign key failures on external unregistered channel names.
"""

import csv
from datetime import datetime, timezone, timedelta
import hashlib
import io
import json
import logging
from pathlib import Path
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from astra_test.contracts.channel import ChannelConfig
from astra_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astra_test.contracts.quality_status import QualityFlag, QualityStatus

logger = logging.getLogger("astra_test.interchange.csv_importer")

MAX_CSV_FILE_SIZE_BYTES: int = 100 * 1024 * 1024  # 100 MB safety limit
MAX_CSV_ROW_COUNT: int = 500_000                  # 500,000 rows


class CsvFormatProfile(BaseModel):
    """Detected or user-specified formatting profile for a CSV file."""
    model_config = ConfigDict(frozen=True)

    is_wide: bool = Field(..., description="True if matrix format (1 timestamp + N channels); False if tall format")
    delimiter: str = Field(default=",", description="Field delimiter character (',', ';', '\\t', '|')")
    decimal_separator: str = Field(default=".", description="Decimal point character ('.' or ',')")
    encoding: str = Field(default="utf-8", description="File character encoding ('utf-8', 'utf-8-sig', 'latin-1')")
    timestamp_column: str | None = Field(None, description="Header name of the time/timestamp column")
    timestamp_column_index: int = Field(default=0, description="0-based column index of timestamp column")
    channel_columns: list[str] = Field(default_factory=list, description="List of recognized channel value column names")
    channel_column_indices: list[int] = Field(default_factory=list, description="List of 0-based column indices for channels")
    cleaned_headers: list[str] = Field(default_factory=list, description="Ordered list of sanitized, unique headers")
    disambiguated_headers: dict[str, str] = Field(default_factory=dict, description="Map of raw column header to cleaned header")
    channel_units: dict[str, str] = Field(default_factory=dict, description="Detected or parsed engineering units per channel")
    estimated_sample_rate_hz: float | None = Field(None, description="Estimated sampling rate derived from timestamp diffs")
    header_row_index: int = Field(default=0, description="0-based row index containing column headers")


class InterchangeLossReport(BaseModel):
    """Detailed metadata mapping and loss audit report for import/export operations (Master Spec 13.2)."""
    model_config = ConfigDict(frozen=True)

    operation: str = Field(default="IMPORT", description="IMPORT or EXPORT")
    file_format: str = Field(default="CSV", description="Format name (CSV, ASAM_MDF4, APACHE_PARQUET)")
    source_file: str = Field(..., description="Name or path of the input file")
    source_file_sha256: str = Field(..., description="Cryptographic SHA-256 digest of original input")
    total_records_processed: int = Field(..., description="Total sample records extracted")
    channels_detected: list[str] = Field(default_factory=list, description="List of channel keys imported")
    fields_preserved: list[str] = Field(default_factory=list, description="Fields cleanly preserved")
    fields_transformed: list[str] = Field(default_factory=list, description="Fields scaled, resampled, or unpivoted")
    fields_omitted: list[str] = Field(default_factory=list, description="Unrecognized or extraneous fields dropped")
    fields_unsupported: list[str] = Field(default_factory=list, description="Requested properties not supported by format")
    validation_warnings: list[str] = Field(default_factory=list, description="Non-fatal warnings encountered during import")
    is_lossless: bool = Field(..., description="True ONLY if zero measurement data or time relationships were lost")
    timestamp_utc: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class CsvImportPreview(BaseModel):
    """Preview metadata and sample rows presented to operator before committing import (Master Spec 13.1)."""
    model_config = ConfigDict(frozen=True)

    file_name: str
    file_size_bytes: int
    file_sha256: str
    format_profile: CsvFormatProfile
    total_rows_estimated: int
    detected_channels: list[dict[str, Any]]
    preview_rows: list[dict[str, Any]]
    validation_warnings: list[str]
    is_valid: bool


class CsvImporter:
    """
    Robust engineering CSV importer supporting wide-format unpivoting,
    tall-format ingestion, header disambiguation, and dynamic channel mapping.
    """

    TALL_MANDATORY_COLUMNS = {
        "run_id",
        "channel_id",
        "sequence_number",
        "source_timestamp",
        "engineering_value",
    }

    TIMESTAMP_PATTERNS = [
        re.compile(r"^time.*", re.IGNORECASE),
        re.compile(r"^timestamp.*", re.IGNORECASE),
        re.compile(r"^datetime.*", re.IGNORECASE),
        re.compile(r"^t_?s.*", re.IGNORECASE),
        re.compile(r"^date.*", re.IGNORECASE),
        re.compile(r"^epoch.*", re.IGNORECASE),
        re.compile(r"^t$", re.IGNORECASE),
    ]

    UNIT_EXTRACTION_PATTERN = re.compile(r"[\[\(\/\_]([a-zA-Z0-9\/\^\-\.\%°]+)[\]\)]?$")

    @staticmethod
    def compute_file_sha256(path: Path | str) -> str:
        """Compute SHA-256 hash of a file."""
        hasher = hashlib.sha256()
        with open(path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    @classmethod
    def detect_format(cls, file_path: Path | str) -> CsvFormatProfile:
        """
        Inspects file headers and initial rows to determine delimiter,
        encoding, wide vs tall layout, timestamp column, and channel headers.
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        file_size = path.stat().st_size
        if file_size > MAX_CSV_FILE_SIZE_BYTES:
            raise ValueError(f"File size {file_size} exceeds {MAX_CSV_FILE_SIZE_BYTES} bytes limit")

        # 1. Detect encoding (UTF-8, UTF-8-SIG, Latin-1)
        encoding = "utf-8"
        raw_sample = b""
        with open(path, "rb") as f:
            raw_sample = f.read(8192)

        if raw_sample.startswith(b"\xef\xbb\xbf"):
            encoding = "utf-8-sig"
        else:
            try:
                raw_sample.decode("utf-8")
                encoding = "utf-8"
            except UnicodeDecodeError:
                encoding = "latin-1"

        # 2. Decode text sample and detect delimiter
        sample_text = raw_sample.decode(encoding, errors="replace")
        lines = [line.strip() for line in sample_text.splitlines() if line.strip()]
        if not lines:
            raise ValueError(f"CSV file is empty: {path.name}")

        first_line = lines[0]
        delimiters = [",", ";", "\t", "|"]
        delimiter = ","
        max_col_count = 0
        for d in delimiters:
            cols = [c.strip() for c in first_line.split(d)]
            if len(cols) > max_col_count:
                max_col_count = len(cols)
                delimiter = d

        # 3. Parse headers and disambiguate
        reader = csv.reader(io.StringIO(sample_text), delimiter=delimiter)
        raw_headers = next(reader, [])
        if not raw_headers:
            raise ValueError(f"Unable to parse CSV headers in {path.name}")

        # Disambiguate duplicate or blank headers
        header_counts: dict[str, int] = {}
        disambiguated: dict[str, str] = {}
        cleaned_headers: list[str] = []

        for idx, h in enumerate(raw_headers):
            clean_name = h.strip()
            if not clean_name:
                clean_name = f"unnamed_col_{idx + 1}"
            
            # Remove units from column name for channel key if present
            base_key = re.sub(r"[\[\(\/].*?[\]\)]", "", clean_name).strip()
            base_key = base_key.replace(" ", "_")
            if not base_key:
                base_key = f"channel_{idx + 1}"

            if base_key in header_counts:
                header_counts[base_key] += 1
                unique_key = f"{base_key}_{header_counts[base_key]}"
            else:
                header_counts[base_key] = 1
                unique_key = base_key

            disambiguated[f"col_{idx}"] = unique_key
            cleaned_headers.append(unique_key)

        # 4. Check for tall format
        lower_headers = {h.lower() for h in cleaned_headers}
        is_tall = cls.TALL_MANDATORY_COLUMNS.issubset(lower_headers)
        is_wide = not is_tall

        # 5. Identify timestamp column (for wide format)
        timestamp_col = None
        timestamp_idx = 0
        channel_cols: list[str] = []
        channel_indices: list[int] = []
        channel_units: dict[str, str] = {}

        if is_wide:
            for idx, h in enumerate(cleaned_headers):
                raw_h = raw_headers[idx]
                if timestamp_col is None:
                    matched_time = False
                    for pat in cls.TIMESTAMP_PATTERNS:
                        if pat.match(h) or pat.match(raw_h):
                            timestamp_col = h
                            timestamp_idx = idx
                            matched_time = True
                            break
                    if matched_time:
                        continue

                # Not the timestamp col -> channel column
                channel_cols.append(h)
                channel_indices.append(idx)

                # Extract unit from header if present e.g. "Chamber Pressure [bar]"
                unit_match = cls.UNIT_EXTRACTION_PATTERN.search(raw_h)
                if unit_match:
                    unit_str = unit_match.group(1).strip()
                    unit_str = unit_str.replace("degC", "°C").replace("deg_C", "°C")
                    channel_units[h] = unit_str
                else:
                    channel_units[h] = "V"

            # If no timestamp column matched by name, assume first column is timestamp
            if timestamp_col is None and cleaned_headers:
                timestamp_col = cleaned_headers[0]
                timestamp_idx = 0
                channel_cols = cleaned_headers[1:]
                channel_indices = list(range(1, len(cleaned_headers)))
        else:
            timestamp_col = "source_timestamp"
            timestamp_idx = 0

        # 6. Estimate sample rate from first few rows if possible
        est_rate = None
        if is_wide and timestamp_col and len(lines) > 2:
            try:
                reader = csv.reader(io.StringIO(sample_text), delimiter=delimiter)
                next(reader)  # skip header
                t_vals = []
                for row in reader:
                    if timestamp_idx < len(row):
                        raw_val = row[timestamp_idx].strip()
                        if raw_val:
                            try:
                                t_vals.append(float(raw_val))
                            except ValueError:
                                try:
                                    dt = datetime.fromisoformat(raw_val)
                                    t_vals.append(dt.timestamp())
                                except Exception:
                                    pass
                    if len(t_vals) >= 5:
                        break

                if len(t_vals) >= 2:
                    diffs = [t_vals[i] - t_vals[i - 1] for i in range(1, len(t_vals)) if t_vals[i] > t_vals[i - 1]]
                    if diffs:
                        mean_dt = sum(diffs) / len(diffs)
                        if mean_dt > 0:
                            est_rate = round(1.0 / mean_dt, 2)
            except Exception as e:
                logger.debug("Could not estimate sample rate: %s", e)

        return CsvFormatProfile(
            is_wide=is_wide,
            delimiter=delimiter,
            decimal_separator=".",
            encoding=encoding,
            timestamp_column=timestamp_col,
            timestamp_column_index=timestamp_idx,
            channel_columns=channel_cols,
            channel_column_indices=channel_indices,
            cleaned_headers=cleaned_headers,
            disambiguated_headers=disambiguated,
            channel_units=channel_units,
            estimated_sample_rate_hz=est_rate,
            header_row_index=0,
        )

    @classmethod
    def preview(
        cls,
        file_path: Path | str,
        profile: CsvFormatProfile | None = None,
        max_rows: int = 5,
    ) -> CsvImportPreview:
        """
        Generates a non-destructive preview of an imported CSV file with format profile,
        detected channels, estimated rows, and validation warnings.
        """
        path = Path(file_path)
        if profile is None:
            profile = cls.detect_format(path)

        file_sha256 = cls.compute_file_sha256(path)
        file_size = path.stat().st_size
        warnings: list[str] = []

        preview_rows: list[dict[str, Any]] = []
        total_rows = 0

        with open(path, "r", encoding=profile.encoding, newline="") as f:
            reader = csv.reader(f, delimiter=profile.delimiter)
            raw_headers = next(reader, None)
            if not raw_headers:
                return CsvImportPreview(
                    file_name=path.name,
                    file_size_bytes=file_size,
                    file_sha256=file_sha256,
                    format_profile=profile,
                    total_rows_estimated=0,
                    detected_channels=[],
                    preview_rows=[],
                    validation_warnings=["File contains no rows."],
                    is_valid=False,
                )

            cleaned_fieldnames = profile.cleaned_headers

            for row_idx, row in enumerate(reader, start=1):
                total_rows += 1
                if total_rows > MAX_CSV_ROW_COUNT:
                    warnings.append(f"Row count exceeds safety maximum of {MAX_CSV_ROW_COUNT}; truncated.")
                    break

                if len(preview_rows) < max_rows:
                    row_dict = {}
                    for col_idx, col_name in enumerate(cleaned_fieldnames):
                        val = row[col_idx] if col_idx < len(row) else None
                        row_dict[col_name] = val
                    preview_rows.append(row_dict)

        # Build detected channel descriptors
        detected_channels = []
        for ch in profile.channel_columns:
            detected_channels.append({
                "channel_id": ch,
                "label": ch.replace("_", " ").title(),
                "quantity": cls._infer_quantity_from_unit(profile.channel_units.get(ch, "V")),
                "unit": profile.channel_units.get(ch, "V"),
                "expected_rate_hz": profile.estimated_sample_rate_hz or 100.0,
            })

        return CsvImportPreview(
            file_name=path.name,
            file_size_bytes=file_size,
            file_sha256=file_sha256,
            format_profile=profile,
            total_rows_estimated=total_rows,
            detected_channels=detected_channels,
            preview_rows=preview_rows,
            validation_warnings=warnings,
            is_valid=len(detected_channels) > 0 and total_rows > 0,
        )

    @classmethod
    def unpivot_wide_csv(
        cls,
        file_path: Path | str,
        profile: CsvFormatProfile | None = None,
        run_id: str | None = None,
        start_time: datetime | None = None,
    ) -> tuple[list[MeasurementRecord], list[ChannelConfig], InterchangeLossReport]:
        """
        Unpivots a wide-format CSV into normalized MeasurementRecord instances
        and generates associated ChannelConfig objects and an InterchangeLossReport.
        """
        path = Path(file_path)
        if profile is None:
            profile = cls.detect_format(path)

        if not profile.is_wide:
            raise ValueError(f"File {path.name} is tall-format. Use standard tall ingestion.")

        file_sha256 = cls.compute_file_sha256(path)
        effective_run_id = run_id or f"RUN-{path.stem.upper()}"
        anchor_utc = start_time or datetime.now(timezone.utc)

        records: list[MeasurementRecord] = []
        warnings: list[str] = []

        # Create ChannelConfig for each wide column
        channel_configs: list[ChannelConfig] = []
        for ch_key in profile.channel_columns:
            eng_unit = profile.channel_units.get(ch_key, "V")
            qty = cls._infer_quantity_from_unit(eng_unit)
            cfg = ChannelConfig(
                channel_id=ch_key,
                label=ch_key.replace("_", " ").title(),
                quantity=qty,
                raw_unit="V",
                engineering_unit=eng_unit,
                expected_rate_hz=profile.estimated_sample_rate_hz or 100.0,
                min_range=-1000.0,
                max_range=1000.0,
                sensor_id=f"SENSOR_{ch_key}",
                source_adapter="CSV_WIDE_IMPORT",
                calibration_version="1.0.0",
                is_synthetic=False,
            )
            channel_configs.append(cfg)

        channel_seq_counters: dict[str, int] = {ch: 0 for ch in profile.channel_columns}
        previous_time_val: float | None = None
        time_idx = profile.timestamp_column_index

        with open(path, "r", encoding=profile.encoding, newline="") as f:
            reader = csv.reader(f, delimiter=profile.delimiter)
            raw_headers = next(reader, None)
            if not raw_headers:
                raise ValueError("CSV file has no headers.")

            for row_idx, row in enumerate(reader, start=1):
                if row_idx > MAX_CSV_ROW_COUNT:
                    warnings.append(f"Reached row limit of {MAX_CSV_ROW_COUNT}; remainder skipped.")
                    break

                if not row or all(c.strip() == "" for c in row):
                    continue

                # 1. Parse timestamp value
                raw_time_str = row[time_idx].strip() if time_idx < len(row) else ""
                sample_time_utc = anchor_utc
                time_float: float | None = None

                if raw_time_str:
                    try:
                        time_float = float(raw_time_str)
                        sample_time_utc = anchor_utc + timedelta(seconds=time_float)
                    except ValueError:
                        try:
                            parsed_dt = datetime.fromisoformat(raw_time_str)
                            if parsed_dt.tzinfo is None:
                                sample_time_utc = parsed_dt.replace(tzinfo=timezone.utc)
                            else:
                                sample_time_utc = parsed_dt.astimezone(timezone.utc)
                            time_float = sample_time_utc.timestamp()
                        except Exception:
                            warnings.append(f"Row {row_idx}: unparseable timestamp '{raw_time_str}', using elapsed step.")
                            sample_time_utc = anchor_utc + timedelta(milliseconds=row_idx * 10)

                # Check monotonicity of time
                quality_flags = []
                if time_float is not None:
                    if previous_time_val is not None and time_float < previous_time_val:
                        quality_flags.append(QualityFlag.OUT_OF_ORDER)
                        warnings.append(f"Row {row_idx}: non-monotonic timestamp ({time_float} < {previous_time_val}).")
                    previous_time_val = time_float

                # 2. Unpivot each channel in the row
                now_receive = datetime.now(timezone.utc)
                for col_idx, ch_key in zip(profile.channel_column_indices, profile.channel_columns):
                    raw_val_str = row[col_idx].strip() if col_idx < len(row) else ""

                    ch_flags = list(quality_flags)
                    val = 0.0
                    status_mask = 0
                    if QualityFlag.OUT_OF_ORDER in ch_flags:
                        status_mask |= QualityStatus.OUT_OF_ORDER.value

                    if raw_val_str == "" or raw_val_str.lower() in ("nan", "null", "none"):
                        ch_flags.append(QualityFlag.MISSING_SAMPLE)
                        status_mask |= QualityStatus.MISSING_SEQ.value
                        val = 0.0
                    else:
                        try:
                            val = float(raw_val_str)
                        except ValueError:
                            ch_flags.append(QualityFlag.NON_FINITE)
                            status_mask |= QualityStatus.NON_FINITE.value
                            val = 0.0
                            warnings.append(f"Row {row_idx}, {ch_key}: invalid numeric '{raw_val_str}'.")

                    seq = channel_seq_counters[ch_key]
                    channel_seq_counters[ch_key] += 1

                    rec = MeasurementRecord(
                        run_id=effective_run_id,
                        channel_id=ch_key,
                        sensor_id=f"SENSOR_{ch_key}",
                        sequence_number=seq,
                        source_timestamp=sample_time_utc,
                        receive_timestamp=now_receive,
                        raw_value=val,
                        raw_unit="V",
                        engineering_value=val,
                        engineering_unit=profile.channel_units.get(ch_key, "V"),
                        quality_status=status_mask,
                        quality_flags=ch_flags,
                        calibration_version="1.0.0",
                        acquisition_source="CSV_WIDE_IMPORT",
                        sequence_origin=SequenceOrigin.IMPORT,
                        schema_version="2.0.0",
                    )
                    records.append(rec)

        loss_report = InterchangeLossReport(
            operation="IMPORT",
            file_format="CSV_WIDE",
            source_file=path.name,
            source_file_sha256=file_sha256,
            total_records_processed=len(records),
            channels_detected=profile.channel_columns,
            fields_preserved=["timestamp", "channel_values", "units", "channel_names"],
            fields_transformed=["unpivoted_from_wide_matrix_to_records", "timestamps_aligned_to_utc"],
            fields_omitted=[],
            fields_unsupported=[],
            validation_warnings=warnings,
            is_lossless=len(warnings) == 0,
        )

        return records, channel_configs, loss_report

    @staticmethod
    def _infer_quantity_from_unit(unit_str: str) -> str:
        """Infers physical engineering quantity from standard unit strings."""
        u = unit_str.strip().lower()
        if u in ("bar", "kpa", "mpa", "pa", "psi", "atm", "torr"):
            return "Pressure"
        if u in ("°c", "c", "k", "degc", "f", "degf"):
            return "Temperature"
        if u in ("g", "m/s2", "m/s^2", "m/s²", "mm/s"):
            return "Vibration"
        if u in ("v", "mv", "kv"):
            return "Voltage"
        if u in ("a", "ma"):
            return "Current"
        if u in ("strain", "ustrain", "με", "um/m"):
            return "Strain"
        if u in ("kg/s", "l/s", "gpm", "m3/s"):
            return "Flow"
        return "Dimensionless"
