"""Wide and Tall CSV Import, Format Detection, Schema Validation, and Unpivoting Engine.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
Solves:
- GAP-01: Inability to ingest wide-format matrix CSV files (Time + N Channels).
- GAP-02: SQLite foreign key failures on external unregistered channel names.
"""

import csv
from datetime import datetime, timezone, timedelta
import hashlib
import logging
import math
from pathlib import Path
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.interchange import InterchangeLossReport
from astro_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityFlag, QualityStatus
from astro_test.analytics.channel_router import ChannelRole, ChannelRouter

logger = logging.getLogger("astro_test.interchange.csv_importer")

MAX_CSV_FILE_SIZE_BYTES: int = 500 * 1024 * 1024  # 500 MB safety limit
MAX_CSV_ROW_COUNT: int = 1_000_000                # 1,000,000 rows (10 lakh rows)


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
    preamble_lines: list[str] = Field(default_factory=list, description="Extracted metadata preamble or comment lines")
    nyquist_warning: str | None = Field(None, description="Nyquist acoustic bandwidth advisory")
    is_synthetic_timestamp: bool = Field(default=False, description="True if timestamp is synthetically reconstructed")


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
        re.compile(r"^t_?sec.*", re.IGNORECASE),
        re.compile(r"^t_?ms.*", re.IGNORECASE),
        re.compile(r"^date.*", re.IGNORECASE),
        re.compile(r"^epoch.*", re.IGNORECASE),
        re.compile(r"^t$", re.IGNORECASE),
        re.compile(r"^elapsed.*", re.IGNORECASE),
        re.compile(r"^rel.*time.*", re.IGNORECASE),
        re.compile(r"^seconds?.*", re.IGNORECASE),
        re.compile(r"^sec.*", re.IGNORECASE),
        re.compile(r"^ms$", re.IGNORECASE),
        re.compile(r"^millisec.*", re.IGNORECASE),
        re.compile(r"^scan.*", re.IGNORECASE),
        re.compile(r"^sample.*", re.IGNORECASE),
        re.compile(r"^index$", re.IGNORECASE),
        re.compile(r"^clock.*", re.IGNORECASE),
        re.compile(r"^tick.*", re.IGNORECASE),
        re.compile(r"^step$", re.IGNORECASE),
        re.compile(r"^cycle.*", re.IGNORECASE),
    ]

    UNIT_EXTRACTION_PATTERN = re.compile(r"[\[\(\/\_]([a-zA-Z0-9\/\^\-\.\%°]+)[\]\)]?$")

    KNOWN_ENGINEERING_UNITS = {
        "bar", "mbar", "kpa", "mpa", "pa", "psi", "atm", "torr",
        "c", "k", "f", "degc", "degf", "°c", "°f",
        "g", "m/s2", "m/s^2", "m/s²", "mm/s",
        "kn", "n", "lbf", "kg/s", "g/s", "l/min", "l/s", "gpm",
        "v", "mv", "ma", "a", "hz", "khz", "rpm", "%", "rad/s"
    }

    @staticmethod
    def compute_file_sha256(path: Path | str) -> str:
        """Compute SHA-256 hash of a file."""
        hasher = hashlib.sha256()
        with open(path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    @classmethod
    def detect_format(
        cls,
        file_path: Path | str,
        alias_map: dict[str, str] | None = None,
        override_delimiter: str | None = None,
        override_encoding: str | None = None,
        override_header_row: int | None = None,
        override_timestamp_col: str | None = None,
        units_override: dict[str, str] | None = None,
        ignored_columns: list[str] | None = None,
    ) -> CsvFormatProfile:
        """
        Inspects file headers and initial rows to determine delimiter,
        encoding, wide vs tall layout, timestamp column, channel headers,
        and applies optional hardware alias mapping. Allows interactive overrides
        from the Universal Ingestion Wizard.
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        file_size = path.stat().st_size
        if file_size > MAX_CSV_FILE_SIZE_BYTES:
            raise ValueError(f"File size {file_size} exceeds {MAX_CSV_FILE_SIZE_BYTES} bytes limit")

        # 1. Detect or apply override encoding (UTF-8, UTF-8-SIG, Latin-1)
        raw_sample = b""
        with open(path, "rb") as f:
            raw_sample = f.read(65536)

        if override_encoding:
            encoding = override_encoding
        elif raw_sample.startswith(b"\xef\xbb\xbf"):
            encoding = "utf-8-sig"
        else:
            try:
                raw_sample.decode("utf-8")
                encoding = "utf-8"
            except UnicodeDecodeError:
                encoding = "latin-1"

        # 2. Decode text sample, detect preamble lines, header row index, and delimiter
        sample_text = raw_sample.decode(encoding, errors="replace")
        all_raw_lines = sample_text.splitlines()
        if not all_raw_lines or not any(l.strip() for l in all_raw_lines):
            raise ValueError(f"CSV file is empty: {path.name}")

        delimiters = [",", ";", "\t", "|", " "]
        preamble_lines: list[str] = []
        header_row_index = 0
        delimiter = override_delimiter or ","
        best_col_count = 1

        if override_header_row is not None:
            header_row_index = max(0, min(override_header_row, len(all_raw_lines) - 1))
            preamble_lines = [l.strip() for l in all_raw_lines[:header_row_index] if l.strip()]
            if not override_delimiter:
                # Sniff delimiter on the explicit header line
                hdr_str = all_raw_lines[header_row_index].strip()
                for d in [",", ";", "\t", "|"]:
                    p_cnt = len(hdr_str.split(d))
                    if p_cnt > best_col_count:
                        best_col_count = p_cnt
                        delimiter = d
        else:
            # Multi-line inspection to separate preamble comments/metadata from tabular data
            for line_idx, raw_line in enumerate(all_raw_lines[:100]):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                if stripped.startswith(("#", "//", "--", "/*")):
                    preamble_lines.append(stripped)
                    continue

                if override_delimiter:
                    parts = stripped.split(override_delimiter)
                    if len(parts) >= 2:
                        header_row_index = line_idx
                        delimiter = override_delimiter
                        best_col_count = len(parts)
                        break
                else:
                    # Test delimiter splitting on this line
                    line_best_d = ","
                    line_max_cols = 1
                    for d in [",", ";", "\t", "|"]:
                        parts = [c.strip() for c in stripped.split(d)]
                        if len(parts) > line_max_cols:
                            line_max_cols = len(parts)
                            line_best_d = d

                    if line_max_cols >= 2:
                        # Delimited tabular line found
                        header_row_index = line_idx
                        delimiter = line_best_d
                        best_col_count = line_max_cols
                        break
                    else:
                        # 1 column: check if later lines contain multiple columns (indicating this is title metadata)
                        has_multi_later = False
                        for future_line in all_raw_lines[line_idx + 1: line_idx + 25]:
                            f_str = future_line.strip()
                            if f_str and not f_str.startswith(("#", "//", "--", "/*")):
                                if any(len(f_str.split(d)) >= 2 for d in [",", ";", "\t", "|"]):
                                    has_multi_later = True
                                    break
                        if has_multi_later:
                            preamble_lines.append(stripped)
                            continue
                        else:
                            header_row_index = line_idx
                            delimiter = ","
                            best_col_count = 1
                            break

        if override_delimiter:
            delimiter = override_delimiter

        # 3. Parse headers from header_row_index and disambiguate
        header_line = all_raw_lines[header_row_index] if header_row_index < len(all_raw_lines) else ""
        if delimiter == " ":
            # Split on any consecutive whitespace
            raw_headers = [c.strip() for c in re.split(r"\s+", header_line.strip()) if c.strip()]
        else:
            reader = csv.reader([header_line], delimiter=delimiter)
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

            # Apply alias mapping if provided
            if alias_map:
                from astro_test.analytics.channel_alias_manager import ChannelAliasManager
                base_key = ChannelAliasManager.resolve_channel(base_key, alias_map)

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
        ignored_set = set(ignored_columns or [])

        if is_wide:
            # Check for explicit timestamp override first
            if override_timestamp_col:
                for idx, h in enumerate(cleaned_headers):
                    raw_h = raw_headers[idx]
                    if h == override_timestamp_col or raw_h == override_timestamp_col:
                        timestamp_col = h
                        timestamp_idx = idx
                        break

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
                elif idx == timestamp_idx:
                    continue

                # Check if ignored
                if h in ignored_set or raw_h in ignored_set:
                    continue

                # Not the timestamp col and not ignored -> channel column
                channel_cols.append(h)
                channel_indices.append(idx)

                # Extract unit from header if present e.g. "Chamber Pressure [bar]" or "P_bar"
                unit_str = None
                bracket_match = re.search(r"[\[\(]([a-zA-Z0-9\/\^\-\.\%°\s]+)[\]\)]", raw_h)
                if bracket_match:
                    candidate = bracket_match.group(1).strip()
                    if any(c.isalpha() or c in ("%", "°") for c in candidate):
                        unit_str = candidate.replace("degC", "°C").replace("deg_C", "°C")
                else:
                    suffix_match = re.search(r"[\/\_]([a-zA-Z0-9\/\^\-\.\%°]+)$", raw_h)
                    if suffix_match:
                        candidate = suffix_match.group(1).strip().lower()
                        if candidate in cls.KNOWN_ENGINEERING_UNITS:
                            unit_str = candidate.replace("degc", "°C")

                if unit_str:
                    channel_units[h] = unit_str
                else:
                    # Smart physical unit inference based on aerospace channel role
                    role = ChannelRouter.classify_channel(h)
                    if role == ChannelRole.PRESSURE:
                        channel_units[h] = "bar"
                    elif role == ChannelRole.TEMPERATURE:
                        channel_units[h] = "°C"
                    elif role == ChannelRole.VIBRATION:
                        channel_units[h] = "g"
                    elif role == ChannelRole.THRUST_FLOW:
                        lower_h = h.lower()
                        channel_units[h] = "kN" if ("thrust" in lower_h or "force" in lower_h or "fz" in lower_h) else "kg/s"
                    else:
                        channel_units[h] = "V"

            # Apply units override if provided
            if units_override:
                for k, v in units_override.items():
                    if k in channel_units:
                        channel_units[k] = v
                    elif k in cleaned_headers:
                        channel_units[k] = v

            # Pre-slice sample data lines for zero-variance check and sample rate estimation
            data_sample_lines = all_raw_lines[header_row_index + 1 : header_row_index + 20]

            # If no timestamp column matched by name, check whether first column is an explicit physical channel
            is_synthetic = False
            if timestamp_col is None and cleaned_headers:
                first_header = cleaned_headers[0]
                first_role = ChannelRouter.classify_channel(first_header)
                if first_role in (ChannelRole.PRESSURE, ChannelRole.TEMPERATURE, ChannelRole.VIBRATION, ChannelRole.THRUST_FLOW):
                    is_synthetic = True
                    timestamp_col = "SYNTHETIC_TIME"
                    timestamp_idx = -1
                    channel_cols = [c for c in cleaned_headers if c not in ignored_set]
                    channel_indices = [i for i in range(len(cleaned_headers)) if cleaned_headers[i] not in ignored_set]
                else:
                    # Check if column 0 is a static metadata ID with zero variance in preview
                    chosen_idx = 0
                    if data_sample_lines:
                        try:
                            reader_s = csv.reader(data_sample_lines[:15], delimiter=delimiter)
                            col0_vals = [r[0].strip() for r in reader_s if r and len(r) > 1]
                            if len(set(col0_vals)) <= 1 and len(col0_vals) >= 3:
                                reader_s2 = csv.reader(data_sample_lines[:15], delimiter=delimiter)
                                col1_vals = [r[1].strip() for r in reader_s2 if r and len(r) > 1]
                                if len(set(col1_vals)) > 1:
                                    chosen_idx = 1
                        except Exception:
                            chosen_idx = 0

                    timestamp_col = cleaned_headers[chosen_idx]
                    timestamp_idx = chosen_idx
                    channel_cols = [c for i, c in enumerate(cleaned_headers) if i != chosen_idx and c not in ignored_set]
                    channel_indices = [i for i in range(len(cleaned_headers)) if i != chosen_idx and cleaned_headers[i] not in ignored_set]
        else:
            is_synthetic = False
            timestamp_col = "source_timestamp"
            timestamp_idx = 0

        # 6. Estimate sample rate and evaluate Nyquist acoustic bandwidth
        est_rate = 100.0 if is_synthetic else None
        if "data_sample_lines" not in locals():
            data_sample_lines = all_raw_lines[header_row_index + 1 : header_row_index + 20]
        if is_wide and not is_synthetic and timestamp_col and data_sample_lines and timestamp_idx >= 0:
            try:
                reader = csv.reader(data_sample_lines, delimiter=delimiter)
                t_vals = []
                for row in reader:
                    if not row or row[0].strip().startswith(("#", "//", "--")):
                        continue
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
                    if len(t_vals) >= 8:
                        break

                if len(t_vals) >= 2:
                    diffs = [t_vals[i] - t_vals[i - 1] for i in range(1, len(t_vals)) if t_vals[i] > t_vals[i - 1]]
                    if diffs:
                        mean_dt = sum(diffs) / len(diffs)
                        if mean_dt > 0:
                            est_rate = round(1.0 / mean_dt, 2)
            except Exception as e:
                logger.debug("Could not estimate sample rate: %s", e)

        # 7. Physical Aliasing Loss / Nyquist limit calculation
        nyquist_warning = None
        if is_synthetic:
            nyquist_warning = (
                f"Synthetic Clock Active: File lacked an explicit timestamp column; "
                f"reconstructed relative time vector at {est_rate:.1f} Hz (SYNTHETIC_ORIGIN)."
            )
        elif est_rate is not None and est_rate > 0:
            f_nyquist = est_rate / 2.0
            if f_nyquist < 100.0:
                nyquist_warning = (
                    f"Acoustic Aliasing Alert: Sampling rate {est_rate} Hz (Nyquist {f_nyquist:.1f} Hz) "
                    f"is insufficient to resolve rocket combustor Chug instability (< 100 Hz). High risk of acoustic aliasing."
                )
            elif f_nyquist < 1000.0:
                nyquist_warning = (
                    f"Acoustic Aliasing Advisory: Sampling rate {est_rate} Hz (Nyquist {f_nyquist:.1f} Hz) "
                    f"resolves Chug (< 100 Hz) but cannot resolve high-frequency Screech/Squeal (> 1000 Hz)."
                )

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
            header_row_index=header_row_index,
            preamble_lines=preamble_lines,
            nyquist_warning=nyquist_warning,
            is_synthetic_timestamp=is_synthetic,
        )

    @classmethod
    def preview(
        cls,
        file_path: Path | str,
        profile: CsvFormatProfile | None = None,
        max_rows: int = 5,
        alias_map: dict[str, str] | None = None,
    ) -> CsvImportPreview:
        """
        Generates a non-destructive preview of an imported CSV file with format profile,
        detected channels, estimated rows, and validation warnings.
        """
        path = Path(file_path)
        if profile is None:
            profile = cls.detect_format(path, alias_map=alias_map)

        file_sha256 = cls.compute_file_sha256(path)
        file_size = path.stat().st_size
        warnings: list[str] = []

        if profile.nyquist_warning:
            warnings.append(profile.nyquist_warning)
        if profile.preamble_lines:
            warnings.append(f"Ignored {len(profile.preamble_lines)} metadata/preamble line(s).")

        preview_rows: list[dict[str, Any]] = []
        total_rows = 0

        with open(path, "r", encoding=profile.encoding, newline="") as f:
            for _ in range(profile.header_row_index):
                f.readline()

            if profile.delimiter == " ":
                header_line = f.readline().strip()
                raw_headers = [c.strip() for c in re.split(r"\s+", header_line) if c.strip()]
                row_iterator = ([c.strip() for c in re.split(r"\s+", line.strip()) if c.strip()] for line in f)
            else:
                reader = csv.reader(f, delimiter=profile.delimiter)
                raw_headers = next(reader, None)
                row_iterator = reader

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

            for row in row_iterator:
                if not row or all(c.strip() == "" for c in row):
                    continue
                if row[0].strip().startswith(("#", "//", "--", "/*")):
                    continue

                total_rows += 1
                if total_rows > MAX_CSV_ROW_COUNT:
                    warnings.append(f"Row count exceeds safety maximum of {MAX_CSV_ROW_COUNT}; truncated.")
                    break

                if len(preview_rows) < max_rows:
                    row_dict = {}
                    # Pad ragged row if shorter than expected cleaned headers
                    padded_row = list(row)
                    if len(padded_row) < len(cleaned_fieldnames):
                        padded_row.extend([""] * (len(cleaned_fieldnames) - len(padded_row)))
                    for col_idx, col_name in enumerate(cleaned_fieldnames):
                        val = padded_row[col_idx] if col_idx < len(padded_row) else None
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
        fill_strategy: str = "sample_and_hold",
        alias_map: dict[str, str] | None = None,
    ) -> tuple[list[MeasurementRecord], list[ChannelConfig], InterchangeLossReport]:
        """
        Unpivots a wide-format CSV into normalized MeasurementRecord instances
        and generates associated ChannelConfig objects and an InterchangeLossReport.
        """
        path = Path(file_path)
        if profile is None:
            profile = cls.detect_format(path, alias_map=alias_map)

        if not profile.is_wide:
            raise ValueError(f"File {path.name} is tall-format. Use standard tall ingestion.")

        file_sha256 = cls.compute_file_sha256(path)
        effective_run_id = run_id or f"RUN-{path.stem.upper()}"
        anchor_utc = start_time or datetime.now(timezone.utc)

        records: list[MeasurementRecord] = []
        warnings: list[str] = []

        if profile.nyquist_warning:
            warnings.append(profile.nyquist_warning)
        if profile.preamble_lines:
            warnings.append(f"Ignored {len(profile.preamble_lines)} metadata/preamble line(s).")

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
        sensor_ids: dict[str, str] = {ch: f"SENSOR_{ch}" for ch in profile.channel_columns}
        channel_units: dict[str, str] = {ch: profile.channel_units.get(ch, "V") for ch in profile.channel_columns}
        col_ch_pairs = list(zip(profile.channel_column_indices, profile.channel_columns))
        last_valid_values: dict[str, float] = {}
        missing_count = 0
        non_finite_count = 0
        previous_time_val: float | None = None
        time_idx = profile.timestamp_column_index
        expected_len = len(profile.cleaned_headers)

        with open(path, "r", encoding=profile.encoding, newline="") as f:
            for _ in range(profile.header_row_index):
                f.readline()

            if profile.delimiter == " ":
                header_line = f.readline().strip()
                raw_headers = [c.strip() for c in re.split(r"\s+", header_line) if c.strip()]
                row_iterator = ([c.strip() for c in re.split(r"\s+", line.strip()) if c.strip()] for line in f)
            else:
                reader = csv.reader(f, delimiter=profile.delimiter)
                raw_headers = next(reader, None)
                row_iterator = reader

            if not raw_headers:
                raise ValueError("CSV file has no headers.")

            row_counter = 0
            for row in row_iterator:
                if not row or all(c.strip() == "" for c in row):
                    continue
                if row[0].strip().startswith(("#", "//", "--", "/*")):
                    continue

                row_counter += 1
                if row_counter > MAX_CSV_ROW_COUNT:
                    warnings.append(f"Reached row limit of {MAX_CSV_ROW_COUNT}; remainder skipped.")
                    break

                # Pad ragged row to match profile cleaned headers count if needed
                if len(row) < expected_len:
                    padded_row = list(row)
                    padded_row.extend([""] * (expected_len - len(padded_row)))
                else:
                    padded_row = row

                # 1. Parse timestamp value or generate synthetic clock
                sample_time_utc = anchor_utc
                time_float: float | None = None
                quality_flags = []

                if profile.is_synthetic_timestamp or time_idx < 0:
                    rate = profile.estimated_sample_rate_hz or 100.0
                    elapsed_sec = (row_counter - 1) / rate
                    sample_time_utc = anchor_utc + timedelta(seconds=elapsed_sec)
                    time_float = elapsed_sec
                    quality_flags.append(QualityFlag.SYNTHETIC_ORIGIN)
                else:
                    raw_time_str = padded_row[time_idx].strip() if time_idx < len(padded_row) else ""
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
                                warnings.append(f"Row {row_counter}: unparseable timestamp '{raw_time_str}', using elapsed step.")
                                sample_time_utc = anchor_utc + timedelta(milliseconds=row_counter * 10)

                # Check monotonicity of time
                if time_float is not None and not profile.is_synthetic_timestamp:
                    if previous_time_val is not None and time_float < previous_time_val:
                        quality_flags.append(QualityFlag.OUT_OF_ORDER)
                        warnings.append(f"Row {row_counter}: non-monotonic timestamp ({time_float} < {previous_time_val}).")
                    previous_time_val = time_float

                # 2. Unpivot each channel in the row
                now_receive = sample_time_utc + timedelta(milliseconds=1)
                for col_idx, ch_key in col_ch_pairs:
                    raw_val_str = padded_row[col_idx].strip() if col_idx < len(padded_row) else ""

                    ch_flags = list(quality_flags) if quality_flags else []
                    val = 0.0
                    status_mask = 0
                    if QualityFlag.OUT_OF_ORDER in ch_flags:
                        status_mask |= QualityStatus.OUT_OF_ORDER.value

                    is_missing = False
                    is_non_finite = False

                    if raw_val_str == "" or raw_val_str.lower() in ("null", "none", "nil"):
                        is_missing = True
                        missing_count += 1
                        ch_flags.append(QualityFlag.MISSING_SAMPLE)
                        status_mask |= QualityStatus.MISSING_SEQ.value
                    elif raw_val_str.lower() in ("nan", "err", "error"):
                        is_non_finite = True
                        non_finite_count += 1
                        ch_flags.append(QualityFlag.NON_FINITE)
                        status_mask |= QualityStatus.NON_FINITE.value
                    else:
                        try:
                            parsed_val = float(raw_val_str)
                            if math.isnan(parsed_val) or math.isinf(parsed_val):
                                is_non_finite = True
                                non_finite_count += 1
                                ch_flags.append(QualityFlag.NON_FINITE)
                                status_mask |= QualityStatus.NON_FINITE.value
                            else:
                                val = parsed_val
                                last_valid_values[ch_key] = val
                        except ValueError:
                            is_non_finite = True
                            non_finite_count += 1
                            ch_flags.append(QualityFlag.NON_FINITE)
                            status_mask |= QualityStatus.NON_FINITE.value
                            warnings.append(f"Row {row_counter}, {ch_key}: invalid numeric '{raw_val_str}'.")

                    if is_missing or is_non_finite:
                        if fill_strategy == "sample_and_hold" and ch_key in last_valid_values:
                            val = last_valid_values[ch_key]
                        else:
                            val = 0.0

                    seq = channel_seq_counters[ch_key]
                    channel_seq_counters[ch_key] = seq + 1

                    rec = MeasurementRecord.model_construct(
                        run_id=effective_run_id,
                        channel_id=ch_key,
                        sensor_id=sensor_ids[ch_key],
                        sequence_number=seq,
                        source_timestamp=sample_time_utc,
                        receive_timestamp=now_receive,
                        raw_value=val,
                        raw_unit="V",
                        engineering_value=val,
                        engineering_unit=channel_units[ch_key],
                        quality_status=status_mask,
                        quality_flags=ch_flags,
                        calibration_version="1.0.0",
                        acquisition_source="CSV_WIDE_IMPORT",
                        sequence_origin=SequenceOrigin.IMPORT,
                        schema_version="2.0.0",
                    )
                    records.append(rec)

        if missing_count > 0 or non_finite_count > 0:
            warnings.append(
                f"Data quality mitigation applied ({fill_strategy}): "
                f"{missing_count} missing cell(s), {non_finite_count} non-finite cell(s)."
            )

        has_data_loss = (
            missing_count > 0
            or non_finite_count > 0
            or any("non-monotonic" in w or "unparseable" in w or "truncated" in w for w in warnings)
        )

        loss_report = InterchangeLossReport(
            operation="IMPORT",
            file_format="CSV_WIDE",
            source_file=path.name,
            source_file_sha256=file_sha256,
            total_records_processed=len(records),
            channels_detected=profile.channel_columns,
            fields_preserved=["timestamp", "channel_values", "units", "channel_names"],
            fields_transformed=[
                "unpivoted_from_wide_matrix_to_records",
                "timestamps_aligned_to_utc",
                f"quality_handled_{fill_strategy}",
            ],
            fields_omitted=[],
            fields_unsupported=[],
            validation_warnings=warnings,
            is_lossless=not has_data_loss,
        )

        return records, channel_configs, loss_report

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
