"""Wide and Tall CSV Import, Format Detection, Schema Validation, and Unpivoting Engine.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
Solves:
- GAP-01: Inability to ingest wide-format matrix CSV files (Time + N Channels).
- GAP-02: SQLite foreign key failures on external unregistered channel names.
"""

from collections.abc import Iterator, Sequence
import csv
from datetime import datetime, timezone, timedelta, tzinfo
import hashlib
import logging
import math
from pathlib import Path
import re
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.interchange import InterchangeLossReport
from astro_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityFlag, QualityStatus

logger = logging.getLogger("astro_test.interchange.csv_importer")

MAX_CSV_FILE_SIZE_BYTES: int = 500 * 1024 * 1024  # 500 MB safety limit
MAX_CSV_ROW_COUNT: int = 1_000_000                # 1,000,000 rows (10 lakh rows)

_ROW_FLAG_SYNTHETIC = 1
_ROW_FLAG_OUT_OF_ORDER = 2
_CELL_FLAG_MISSING = 1
_CELL_FLAG_NON_FINITE = 2


class WideCsvLazyDataset(Sequence[MeasurementRecord]):
    """
    Memory-compact columnar sequence of wide-CSV MeasurementRecords.
    Stores numeric values and quality bitmasks in contiguous NumPy arrays (~100x smaller
    than 1.77M Pydantic objects) and materializes MeasurementRecord instances on demand.
    """

    def __init__(
        self,
        run_id: str,
        channel_ids: list[str],
        sensor_ids: list[str],
        channel_units: list[str],
        row_timestamps: list[datetime],
        row_receive_timestamps: list[datetime],
        row_flags_mask: np.ndarray,
        values_matrix: np.ndarray,
        status_matrix: np.ndarray,
        cell_flag_matrix: np.ndarray,
    ) -> None:
        self.run_id = run_id
        self.channel_ids = channel_ids
        self.sensor_ids = sensor_ids
        self.channel_units = channel_units
        self.row_timestamps = row_timestamps
        self.row_receive_timestamps = row_receive_timestamps
        self.row_flags_mask = row_flags_mask
        self.values_matrix = values_matrix
        self.status_matrix = status_matrix
        self.cell_flag_matrix = cell_flag_matrix
        self._n_rows = len(row_timestamps)
        self._n_cols = len(channel_ids)

    def __len__(self) -> int:
        return self._n_rows * self._n_cols

    def _build_record(self, row_idx: int, col_idx: int) -> MeasurementRecord:
        ch_flags: list[QualityFlag] = []
        r_mask = int(self.row_flags_mask[row_idx])
        if r_mask & _ROW_FLAG_SYNTHETIC:
            ch_flags.append(QualityFlag.SYNTHETIC_ORIGIN)
        if r_mask & _ROW_FLAG_OUT_OF_ORDER:
            ch_flags.append(QualityFlag.OUT_OF_ORDER)
        c_flag = int(self.cell_flag_matrix[row_idx, col_idx])
        if c_flag == _CELL_FLAG_MISSING:
            ch_flags.append(QualityFlag.MISSING_SAMPLE)
        elif c_flag == _CELL_FLAG_NON_FINITE:
            ch_flags.append(QualityFlag.NON_FINITE)

        val = float(self.values_matrix[row_idx, col_idx])
        ts_utc = self.row_timestamps[row_idx]
        rx_utc = self.row_receive_timestamps[row_idx]
        return MeasurementRecord.model_construct(
            run_id=self.run_id,
            channel_id=self.channel_ids[col_idx],
            sensor_id=self.sensor_ids[col_idx],
            sequence_number=row_idx,
            source_timestamp=ts_utc,
            receive_timestamp=rx_utc,
            raw_value=val,
            raw_unit="unit unknown" if self.channel_units[col_idx] == "unit unknown" else "V",
            engineering_value=val,
            engineering_unit=self.channel_units[col_idx],
            quality_status=int(self.status_matrix[row_idx, col_idx]),
            quality_flags=ch_flags,
            calibration_version="1.0.0",
            acquisition_source="CSV_WIDE_IMPORT",
            sequence_origin=SequenceOrigin.IMPORT,
            schema_version="2.0.0",
        )

    def __getitem__(self, index: int | slice) -> Any:
        total = len(self)
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(total))]
        if index < 0:
            index += total
        if index < 0 or index >= total:
            raise IndexError("WideCsvLazyDataset index out of range")
        row_idx, col_idx = divmod(index, self._n_cols)
        return self._build_record(row_idx, col_idx)

    def __iter__(self) -> Iterator[MeasurementRecord]:
        for r in range(self._n_rows):
            for c in range(self._n_cols):
                yield self._build_record(r, c)

    @property
    def all_cells_non_finite_or_missing(self) -> bool:
        if self._n_rows == 0 or self._n_cols == 0:
            return True
        return bool((self.cell_flag_matrix != 0).all())

    @property
    def unique_timestamp_count(self) -> int:
        return len(set(self.row_timestamps))

    def clear(self) -> None:
        self.row_timestamps = []
        self.row_receive_timestamps = []
        self.row_flags_mask = np.empty(0, dtype=np.uint8)
        self.values_matrix = np.empty((0, 0), dtype=np.float64)
        self.status_matrix = np.empty((0, 0), dtype=np.uint32)
        self.cell_flag_matrix = np.empty((0, 0), dtype=np.uint8)
        self._n_rows = 0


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
    time_scale_to_seconds: float = Field(default=1.0, description="Multiplier converting numeric timestamps to seconds")
    time_is_epoch: bool = Field(default=False, description="True when numeric timestamps represent Unix epoch time")
    tall_timestamp_column: str | None = Field(None, description="Resolved timestamp column for tall/long format")
    tall_channel_column: str | None = Field(None, description="Resolved channel column for tall/long format")
    tall_value_column: str | None = Field(None, description="Resolved value column for tall/long format")
    tall_unit_column: str | None = Field(None, description="Resolved unit column for tall/long format")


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

    ALLOWED_DROPOUT_TOKENS = {
        "", "nan", "null", "none", "nil", "na", "n/a", "err", "error", "inf", "+inf", "-inf"
    }

    TALL_CHANNEL_ALIASES = {
        "channel_id", "channel", "channel_name", "ch", "ch_id", "sensor", "sensor_id",
        "sensor_name", "signal", "signal_name", "tag", "tag_name", "parameter", "param",
        "variable", "var", "metric"
    }
    TALL_VALUE_ALIASES = {
        "engineering_value", "value", "val", "eng_value", "raw_value", "reading",
        "measurement", "meas", "sample_value", "data", "y"
    }
    TALL_UNIT_ALIASES = {"engineering_unit", "unit", "units", "uom", "eng_unit"}
    TALL_EXPLICIT_CHANNEL_NAMES = {"channel_id", "channel", "channel_name", "signal_name", "sensor_name", "tag_name"}
    TALL_EXPLICIT_VALUE_NAMES = {"value", "engineering_value", "eng_value", "raw_value", "reading", "measurement"}

    _COMMA_DEC_RE = re.compile(r"^[+-]?(?:\d+|\d{1,3}(?:\.\d{3})+),\d+(?:[eE][+-]?\d+)?$")
    _DOT_DEC_RE = re.compile(r"^[+-]?\d+\.\d+(?:[eE][+-]?\d+)?$")
    _TIME_UNIT_RE = re.compile(
        r"(?:^|[_\s\[\(/])(ns|nanosec\w*|us|µs|microsec\w*|ms|millisec\w*)(?:$|[\]\)/_\s])",
        re.IGNORECASE,
    )

    @staticmethod
    def _parse_float(raw_str: str, decimal_separator: str = ".") -> float:
        """Parses numeric text with support for dot or European comma decimals."""
        s = raw_str.strip()
        if not s:
            raise ValueError("Empty numeric string")
        if decimal_separator == ",":
            if "," in s and "." in s:
                s = s.replace(".", "").replace(",", ".")
            elif "," in s:
                s = s.replace(",", ".")
        return float(s)

    @classmethod
    def _iter_delimited_rows(cls, lines: list[str], delimiter: str) -> list[list[str]]:
        """Splits a list of non-header CSV lines cleanly using the target delimiter."""
        rows: list[list[str]] = []
        if delimiter == " ":
            for line in lines:
                stripped = line.strip()
                if not stripped or stripped.startswith(("#", "//", "--", "/*")):
                    continue
                parts = [c.strip() for c in re.split(r"\s+", stripped) if c.strip()]
                if parts:
                    rows.append(parts)
            return rows

        reader = csv.reader(lines, delimiter=delimiter)
        for row in reader:
            if not row or all(c.strip() == "" for c in row):
                continue
            if row[0].strip().startswith(("#", "//", "--", "/*")):
                continue
            rows.append(row)
        return rows

    @classmethod
    def _detect_decimal_separator(cls, data_lines: list[str], delimiter: str) -> str:
        """Detects European comma decimal notation across sampled cells."""
        comma_hits = 0
        dot_hits = 0
        for row in cls._iter_delimited_rows(data_lines[:30], delimiter):
            for cell in row:
                token = cell.strip()
                if not token:
                    continue
                if cls._COMMA_DEC_RE.match(token):
                    comma_hits += 1
                elif cls._DOT_DEC_RE.match(token):
                    dot_hits += 1
        if comma_hits > 0 and comma_hits >= dot_hits:
            return ","
        return "."

    @staticmethod
    def _parse_iso_datetime(raw_str: str, default_tz: tzinfo = timezone.utc) -> datetime:
        """Parses ISO-8601 timestamp strings into UTC timezone-aware datetimes."""
        dt = datetime.fromisoformat(raw_str.strip())
        if dt.tzinfo is None:
            return dt.replace(tzinfo=default_tz).astimezone(timezone.utc)
        return dt.astimezone(timezone.utc)

    @classmethod
    def _infer_numeric_time_scale(
        cls,
        raw_samples: list[float],
        timestamp_col: str | None = None,
    ) -> tuple[float, bool]:
        """Infers `(scale_to_seconds, is_epoch)` from numeric timestamp magnitude & header."""
        if raw_samples:
            max_abs = max(abs(x) for x in raw_samples)
            if max_abs >= 1e17:
                return 1e-9, True
            if max_abs >= 1e14:
                return 1e-6, True
            if max_abs >= 1e11:
                return 1e-3, True
            if max_abs >= 9e8:
                return 1.0, True

        if timestamp_col:
            m = cls._TIME_UNIT_RE.search(timestamp_col)
            if m:
                unit_tok = m.group(1).lower()
                if unit_tok.startswith("ns") or "nano" in unit_tok:
                    return 1e-9, False
                if unit_tok.startswith(("us", "µs")) or "micro" in unit_tok:
                    return 1e-6, False
                if unit_tok.startswith("ms") or "milli" in unit_tok:
                    return 1e-3, False
        return 1.0, False

    @staticmethod
    def _numeric_time_to_utc(
        val: float,
        scale: float,
        is_epoch: bool,
        anchor_utc: datetime,
    ) -> tuple[datetime, float]:
        """Converts numeric timestamp to UTC datetime and seconds without timedelta overflow."""
        if not math.isfinite(val):
            raise ValueError(f"Non-finite timestamp value: {val}")
        sec = float(val) * scale
        if is_epoch:
            if not (0.0 <= sec <= 4_102_444_800.0):
                raise ValueError(f"Unix epoch timestamp out of range: {val} (scaled={sec}s)")
            return datetime.fromtimestamp(sec, tz=timezone.utc), sec
        if abs(sec) > 86400.0 * 36500.0:
            raise ValueError(f"Relative timestamp out of range: {val} (scaled={sec}s)")
        return anchor_utc + timedelta(seconds=sec), sec

    @classmethod
    def _extract_unit_for_channel(cls, raw_h: str, clean_h: str) -> str:
        """Extracts or infers physical engineering unit for a channel header."""
        bracket_match = re.search(r"[\[\(]([a-zA-Z0-9\/\^\-\.\%°\s]+)[\]\)]", raw_h)
        if bracket_match:
            candidate = bracket_match.group(1).strip()
            if any(c.isalpha() or c in ("%", "°") for c in candidate):
                return candidate.replace("degC", "°C").replace("deg_C", "°C")
        suffix_match = re.search(r"[\/\_]([a-zA-Z0-9\/\^\-\.\%°]+)$", raw_h)
        if suffix_match:
            candidate = suffix_match.group(1).strip().lower()
            if candidate in cls.KNOWN_ENGINEERING_UNITS:
                return candidate.replace("degc", "°C")

        return "unit unknown"

    @classmethod
    def _resolve_tall_columns(
        cls,
        cleaned_headers: list[str],
        raw_headers: list[str],
        data_sample_lines: list[str],
        delimiter: str,
        decimal_separator: str,
    ) -> dict[str, str | None] | None:
        """
        Identifies tall/long-format column roles for both full ASTRO-TEST tall files
        and general long-format DAQ exports (e.g. timestamp, channel, value[, unit]).
        """
        lower_to_cleaned: dict[str, str] = {}
        for clean_h, raw_h in zip(cleaned_headers, raw_headers):
            lower_to_cleaned.setdefault(clean_h.lower(), clean_h)
            lower_to_cleaned.setdefault(raw_h.strip().lower(), clean_h)

        # Case A: Strict ASTRO-TEST normalized tall schema
        if cls.TALL_MANDATORY_COLUMNS.issubset(set(lower_to_cleaned.keys())):
            ts_col = lower_to_cleaned.get("source_timestamp")
            ch_col = lower_to_cleaned.get("channel_id")
            val_col = lower_to_cleaned.get("engineering_value")
            unit_col = next((lower_to_cleaned[u] for u in cls.TALL_UNIT_ALIASES if u in lower_to_cleaned), None)
            return {"timestamp": ts_col, "channel": ch_col, "value": val_col, "unit": unit_col}

        # Case B: Flexible long-format schema (e.g. timestamp, channel, value, unit)
        if len(cleaned_headers) > 10:
            return None

        ch_col: str | None = None
        ch_idx = -1
        val_col: str | None = None
        val_idx = -1
        ts_col: str | None = None
        unit_col: str | None = None

        for idx, (clean_h, raw_h) in enumerate(zip(cleaned_headers, raw_headers)):
            kl = clean_h.lower()
            rl = raw_h.strip().lower()
            if ch_col is None and (kl in cls.TALL_CHANNEL_ALIASES or rl in cls.TALL_CHANNEL_ALIASES):
                ch_col = clean_h
                ch_idx = idx
            elif val_col is None and (kl in cls.TALL_VALUE_ALIASES or rl in cls.TALL_VALUE_ALIASES):
                val_col = clean_h
                val_idx = idx
            elif unit_col is None and (kl in cls.TALL_UNIT_ALIASES or rl in cls.TALL_UNIT_ALIASES):
                unit_col = clean_h
            elif ts_col is None:
                for pat in cls.TIMESTAMP_PATTERNS:
                    if pat.match(clean_h) or pat.match(raw_h.strip()):
                        ts_col = clean_h
                        break

        if ch_col is None or val_col is None:
            return None

        # Verify against sample rows so wide sensor matrices named generically aren't misclassified
        sample_rows = cls._iter_delimited_rows(data_sample_lines[:20], delimiter)
        ch_tokens = [r[ch_idx].strip() for r in sample_rows if ch_idx < len(r) and r[ch_idx].strip()]
        val_tokens = [r[val_idx].strip() for r in sample_rows if val_idx < len(r) and r[val_idx].strip()]

        def _is_float_tok(tok: str) -> bool:
            try:
                cls._parse_float(tok, decimal_separator)
                return True
            except ValueError:
                return False

        has_non_numeric_ch = any(not _is_float_tok(t) for t in ch_tokens)
        explicit_ch_and_val = (
            ch_col.lower() in cls.TALL_EXPLICIT_CHANNEL_NAMES
            and val_col.lower() in cls.TALL_EXPLICIT_VALUE_NAMES
        )
        has_numeric_val = any(_is_float_tok(t) for t in val_tokens) if val_tokens else True

        if not (has_non_numeric_ch or (explicit_ch_and_val and has_numeric_val)):
            return None

        return {"timestamp": ts_col, "channel": ch_col, "value": val_col, "unit": unit_col}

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
        override_decimal_separator: str | None = None,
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
        if not path.is_file():
            raise ValueError(f"Path is not a regular file: {path}")

        file_size = path.stat().st_size
        if file_size == 0:
            raise ValueError(f"CSV file is empty: {path.name}")
        if file_size > MAX_CSV_FILE_SIZE_BYTES:
            raise ValueError(f"File size {file_size} exceeds {MAX_CSV_FILE_SIZE_BYTES} bytes limit")

        # 1. Reject binary / non-CSV formats before decoding
        with open(path, "rb") as f:
            raw_sample = f.read(65536)

        if not raw_sample:
            raise ValueError(f"CSV file is empty: {path.name}")
        if raw_sample.startswith((b"\xff\xfe", b"\xfe\xff")):
            raise ValueError(
                f"File '{path.name}' uses UTF-16 encoding; re-export as UTF-8 CSV before importing."
            )
        binary_magics = (b"PK\x03\x04", b"%PDF-", b"\x89PNG", b"MDF     ", b"PAR1", b"MZ")
        if raw_sample.startswith(binary_magics) or b"\x00" in raw_sample:
            raise ValueError(
                f"File '{path.name}' appears to be binary or compressed, not a plain-text CSV/TSV file."
            )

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

        # 2. Decode text sample, reject HTML/XML markup, detect preamble/header/delimiter
        sample_text = raw_sample.decode(encoding, errors="replace")
        head_lower = sample_text.lstrip().lower()
        if head_lower.startswith(("<!doctype html", "<html", "<?xml")):
            raise ValueError(
                f"File '{path.name}' contains HTML/XML markup instead of tabular telemetry CSV data."
            )
        all_raw_lines = sample_text.splitlines()
        if not all_raw_lines or not any(l.strip() for l in all_raw_lines):
            raise ValueError(f"CSV file is empty: {path.name}")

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

        # 4. Pre-slice sample data rows, detect decimal separator, and check wide vs tall/long layout
        data_sample_lines = all_raw_lines[header_row_index + 1 : header_row_index + 31]
        decimal_separator = override_decimal_separator or cls._detect_decimal_separator(data_sample_lines, delimiter)
        tall_cols = cls._resolve_tall_columns(
            cleaned_headers=cleaned_headers,
            raw_headers=raw_headers,
            data_sample_lines=data_sample_lines,
            delimiter=delimiter,
            decimal_separator=decimal_separator,
        )
        is_tall = tall_cols is not None
        is_wide = not is_tall

        # 5. Identify timestamp and channel columns
        timestamp_col = None
        timestamp_idx = 0
        channel_cols: list[str] = []
        channel_indices: list[int] = []
        channel_units: dict[str, str] = {}
        ignored_set = set(ignored_columns or [])
        time_scale_to_seconds = 1.0
        time_is_epoch = False
        tall_ts_col = tall_cols["timestamp"] if tall_cols else None
        tall_ch_col = tall_cols["channel"] if tall_cols else None
        tall_val_col = tall_cols["value"] if tall_cols else None
        tall_unit_col = tall_cols["unit"] if tall_cols else None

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

                if h in ignored_set or raw_h in ignored_set:
                    continue

                channel_cols.append(h)
                channel_indices.append(idx)
                channel_units[h] = cls._extract_unit_for_channel(raw_h, h)

            if units_override:
                for k, v in units_override.items():
                    if k in channel_units or k in cleaned_headers:
                        channel_units[k] = v

            # When no header matched a timestamp pattern, never steal a sensor column as timestamps
            # unless col 0 explicitly holds ISO timestamps or monotonic Unix epoch values.
            is_synthetic = False
            if timestamp_col is None and cleaned_headers:
                col0_is_explicit_time = False
                sample_rows = cls._iter_delimited_rows(data_sample_lines[:15], delimiter)
                col0_vals = [r[0].strip() for r in sample_rows if r and r[0].strip()]
                if col0_vals and cleaned_headers[0] not in ignored_set:
                    iso_hits = 0
                    epoch_vals: list[float] = []
                    for v_str in col0_vals:
                        try:
                            cls._parse_iso_datetime(v_str)
                            iso_hits += 1
                            continue
                        except ValueError:
                            pass
                        try:
                            fv = cls._parse_float(v_str, decimal_separator)
                            if math.isfinite(fv) and abs(fv) >= 9e8:
                                epoch_vals.append(fv)
                        except ValueError:
                            pass
                    if iso_hits == len(col0_vals):
                        col0_is_explicit_time = True
                    elif len(epoch_vals) == len(col0_vals) and all(
                        epoch_vals[i] >= epoch_vals[i - 1] for i in range(1, len(epoch_vals))
                    ):
                        col0_is_explicit_time = True

                if col0_is_explicit_time:
                    timestamp_col = cleaned_headers[0]
                    timestamp_idx = 0
                    channel_cols = [c for i, c in enumerate(cleaned_headers) if i != 0 and c not in ignored_set]
                    channel_indices = [i for i in range(len(cleaned_headers)) if i != 0 and cleaned_headers[i] not in ignored_set]
                else:
                    is_synthetic = True
                    timestamp_col = "SYNTHETIC_TIME"
                    timestamp_idx = -1
                    channel_cols = [c for c in cleaned_headers if c not in ignored_set]
                    channel_indices = [i for i in range(len(cleaned_headers)) if cleaned_headers[i] not in ignored_set]
        else:
            is_synthetic = tall_ts_col is None
            timestamp_col = tall_ts_col or "SYNTHETIC_TIME"
            timestamp_idx = cleaned_headers.index(tall_ts_col) if tall_ts_col in cleaned_headers else -1

            ch_idx = cleaned_headers.index(tall_ch_col) if tall_ch_col in cleaned_headers else -1
            unit_idx = cleaned_headers.index(tall_unit_col) if tall_unit_col in cleaned_headers else -1
            seen_chs: list[str] = []
            for row in cls._iter_delimited_rows(data_sample_lines, delimiter):
                if 0 <= ch_idx < len(row):
                    cid = row[ch_idx].strip()
                    if alias_map:
                        from astro_test.analytics.channel_alias_manager import ChannelAliasManager
                        cid = ChannelAliasManager.resolve_channel(cid, alias_map)
                    if cid and cid not in ignored_set and cid not in seen_chs:
                        seen_chs.append(cid)
                        unit_val = row[unit_idx].strip() if 0 <= unit_idx < len(row) else ""
                        channel_units[cid] = unit_val or cls._extract_unit_for_channel(cid, cid)
            channel_cols = seen_chs
            if units_override:
                for k, v in units_override.items():
                    if k in channel_units or k in channel_cols:
                        channel_units[k] = v

        # 6. Estimate sample rate and time scale (handling decimal comma, epoch-ms, and per-channel tall series)
        est_rate = 100.0 if is_synthetic else None
        if not is_synthetic and timestamp_col and data_sample_lines and timestamp_idx >= 0:
            try:
                sample_rows = cls._iter_delimited_rows(data_sample_lines, delimiter)
                if is_wide:
                    raw_num_vals: list[float] = []
                    iso_secs: list[float] = []
                    for row in sample_rows:
                        if timestamp_idx < len(row):
                            raw_val = row[timestamp_idx].strip()
                            if not raw_val:
                                continue
                            try:
                                raw_num_vals.append(cls._parse_float(raw_val, decimal_separator))
                            except ValueError:
                                try:
                                    iso_secs.append(cls._parse_iso_datetime(raw_val).timestamp())
                                except Exception:
                                    pass
                        if len(raw_num_vals) + len(iso_secs) >= 12:
                            break

                    if raw_num_vals and len(raw_num_vals) >= len(iso_secs):
                        time_scale_to_seconds, time_is_epoch = cls._infer_numeric_time_scale(raw_num_vals, timestamp_col)
                        t_vals = [v * time_scale_to_seconds for v in raw_num_vals]
                    else:
                        t_vals = iso_secs

                    if len(t_vals) >= 2:
                        diffs = [t_vals[i] - t_vals[i - 1] for i in range(1, len(t_vals)) if t_vals[i] > t_vals[i - 1]]
                        if diffs:
                            mean_dt = sum(diffs) / len(diffs)
                            if mean_dt > 0:
                                est_rate = round(1.0 / mean_dt, 2)
                else:
                    # Tall/long format: compute rate within each individual channel series
                    ch_idx = cleaned_headers.index(tall_ch_col) if tall_ch_col in cleaned_headers else -1
                    per_ch_num: dict[str, list[float]] = {}
                    per_ch_iso: dict[str, list[float]] = {}
                    all_nums: list[float] = []
                    for row in sample_rows:
                        if timestamp_idx >= len(row) or ch_idx < 0 or ch_idx >= len(row):
                            continue
                        cid = row[ch_idx].strip() or "DEFAULT"
                        raw_val = row[timestamp_idx].strip()
                        if not raw_val:
                            continue
                        try:
                            fv = cls._parse_float(raw_val, decimal_separator)
                            per_ch_num.setdefault(cid, []).append(fv)
                            all_nums.append(fv)
                        except ValueError:
                            try:
                                dt_s = cls._parse_iso_datetime(raw_val).timestamp()
                                per_ch_iso.setdefault(cid, []).append(dt_s)
                            except Exception:
                                pass

                    if all_nums:
                        time_scale_to_seconds, time_is_epoch = cls._infer_numeric_time_scale(all_nums, timestamp_col)
                    diffs_all: list[float] = []
                    for series in per_ch_num.values():
                        if len(series) >= 2:
                            scaled = [v * time_scale_to_seconds for v in series]
                            diffs_all.extend(scaled[i] - scaled[i - 1] for i in range(1, len(scaled)) if scaled[i] > scaled[i - 1])
                    for series in per_ch_iso.values():
                        if len(series) >= 2:
                            diffs_all.extend(series[i] - series[i - 1] for i in range(1, len(series)) if series[i] > series[i - 1])
                    if diffs_all:
                        mean_dt = sum(diffs_all) / len(diffs_all)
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
            decimal_separator=decimal_separator,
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
            time_scale_to_seconds=time_scale_to_seconds,
            time_is_epoch=time_is_epoch,
            tall_timestamp_column=tall_ts_col,
            tall_channel_column=tall_ch_col,
            tall_value_column=tall_val_col,
            tall_unit_column=tall_unit_col,
        )

    @staticmethod
    def _format_channel_label(channel_id: str, unit: str) -> str:
        """Formats a channel identifier into a clear aerospace engineering label."""
        from astro_test.analytics.channel_router import ChannelRouter

        role = ChannelRouter.classify_channel(channel_id, unit=unit)
        return ChannelRouter.format_display_title(channel_id, role)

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
            expected_col_count = len(cleaned_fieldnames)
            preview_anchor = datetime.now(timezone.utc)
            unparseable_errors: list[str] = []
            valid_numeric_counts: dict[str, int] = {ch: 0 for ch in profile.channel_columns}
            tall_channels: list[str] = list(profile.channel_columns)
            tall_channel_units: dict[str, str] = dict(profile.channel_units)

            ts_idx = profile.timestamp_column_index if not profile.is_synthetic_timestamp else -1
            ch_idx = cleaned_fieldnames.index(profile.tall_channel_column) if profile.tall_channel_column in cleaned_fieldnames else -1
            val_idx = cleaned_fieldnames.index(profile.tall_value_column) if profile.tall_value_column in cleaned_fieldnames else -1
            unit_idx = cleaned_fieldnames.index(profile.tall_unit_column) if profile.tall_unit_column in cleaned_fieldnames else -1
            seen_ts_by_channel: dict[str, set[float]] = {}
            dup_ts_count = 0
            first_dup_row: int | None = None
            saw_relative_numeric_ts = False

            for row in row_iterator:
                if not row or all(c.strip() == "" for c in row):
                    continue
                if row[0].strip().startswith(("#", "//", "--", "/*")):
                    continue

                total_rows += 1
                if total_rows > MAX_CSV_ROW_COUNT:
                    warnings.append(f"Row count exceeds safety maximum of {MAX_CSV_ROW_COUNT}; truncated.")
                    break

                padded_row = list(row)
                if len(padded_row) < expected_col_count:
                    padded_row.extend([""] * (expected_col_count - len(padded_row)))

                # Check data rows thoroughly for silent parse failures (bad decimal/comma splits/bad timestamps/text)
                if len(row) > expected_col_count and len(unparseable_errors) < 10:
                    unparseable_errors.append(
                        f"Row {total_rows}: expected {expected_col_count} columns but found {len(row)} "
                        f"(possible unquoted comma or delimiter/decimal mismatch)."
                    )

                if 0 <= ts_idx < len(padded_row):
                    raw_ts = padded_row[ts_idx].strip()
                    if raw_ts:
                        ts_key: float | None = None
                        try:
                            num_t = cls._parse_float(raw_ts, profile.decimal_separator)
                            cls._numeric_time_to_utc(
                                num_t, profile.time_scale_to_seconds, profile.time_is_epoch, preview_anchor
                            )
                            ts_key = num_t
                            if not profile.time_is_epoch and abs(num_t) < 9e8:
                                saw_relative_numeric_ts = True
                        except ValueError:
                            try:
                                dt_t = cls._parse_iso_datetime(raw_ts)
                                ts_key = dt_t.timestamp()
                            except Exception:
                                if len(unparseable_errors) < 10:
                                    unparseable_errors.append(
                                        f"Row {total_rows}: invalid timestamp '{raw_ts}'."
                                    )
                        if ts_key is not None:
                            ts_scope = (
                                padded_row[ch_idx].strip()
                                if (not profile.is_wide and 0 <= ch_idx < len(padded_row) and padded_row[ch_idx].strip())
                                else "__wide__"
                            )
                            scope_seen = seen_ts_by_channel.setdefault(ts_scope, set())
                            if ts_key in scope_seen:
                                dup_ts_count += 1
                                if first_dup_row is None:
                                    first_dup_row = total_rows
                            else:
                                scope_seen.add(ts_key)

                if profile.is_wide:
                    for c_idx, ch_key in zip(profile.channel_column_indices, profile.channel_columns):
                        cell = padded_row[c_idx].strip() if c_idx < len(padded_row) else ""
                        if cell.lower() in cls.ALLOWED_DROPOUT_TOKENS:
                            continue
                        try:
                            parsed = cls._parse_float(cell, profile.decimal_separator)
                            if math.isfinite(parsed):
                                valid_numeric_counts[ch_key] = valid_numeric_counts.get(ch_key, 0) + 1
                        except ValueError:
                            if len(unparseable_errors) < 10:
                                unparseable_errors.append(
                                    f"Row {total_rows}, {ch_key}: invalid number '{cell}' "
                                    f"(decimal_separator='{profile.decimal_separator}')."
                                )
                else:
                    if 0 <= ch_idx < len(padded_row):
                        cid = padded_row[ch_idx].strip()
                        if alias_map:
                            from astro_test.analytics.channel_alias_manager import ChannelAliasManager
                            cid = ChannelAliasManager.resolve_channel(cid, alias_map)
                        if cid:
                            if cid not in tall_channels:
                                tall_channels.append(cid)
                            if cid not in tall_channel_units:
                                u_tok = padded_row[unit_idx].strip() if 0 <= unit_idx < len(padded_row) else ""
                                tall_channel_units[cid] = u_tok or cls._extract_unit_for_channel(cid, cid)
                            if 0 <= val_idx < len(padded_row):
                                v_tok = padded_row[val_idx].strip()
                                if v_tok.lower() not in cls.ALLOWED_DROPOUT_TOKENS:
                                    try:
                                        parsed = cls._parse_float(v_tok, profile.decimal_separator)
                                        if math.isfinite(parsed):
                                            valid_numeric_counts[cid] = valid_numeric_counts.get(cid, 0) + 1
                                    except ValueError:
                                        if len(unparseable_errors) < 10:
                                            unparseable_errors.append(
                                                f"Row {total_rows}, {cid}: invalid number '{v_tok}' "
                                                f"(decimal_separator='{profile.decimal_separator}')."
                                            )

                if len(preview_rows) < max_rows:
                    row_dict = {}
                    for col_idx, col_name in enumerate(cleaned_fieldnames):
                        val = padded_row[col_idx] if col_idx < len(padded_row) else None
                        row_dict[col_name] = val
                    if not profile.is_wide:
                        cid_val = padded_row[ch_idx].strip() if 0 <= ch_idx < len(padded_row) else ""
                        if alias_map and cid_val:
                            from astro_test.analytics.channel_alias_manager import ChannelAliasManager
                            cid_val = ChannelAliasManager.resolve_channel(cid_val, alias_map)
                        eng_val = padded_row[val_idx].strip() if 0 <= val_idx < len(padded_row) else ""
                        ts_val = padded_row[ts_idx].strip() if 0 <= ts_idx < len(padded_row) else ""
                        u_val = padded_row[unit_idx].strip() if 0 <= unit_idx < len(padded_row) else tall_channel_units.get(cid_val, "unit unknown")
                        row_dict.setdefault("channel_id", cid_val)
                        row_dict.setdefault("sequence_number", total_rows - 1)
                        row_dict.setdefault("source_timestamp", ts_val)
                        row_dict.setdefault("raw_value", eng_val)
                        row_dict.setdefault("engineering_value", eng_val)
                        row_dict.setdefault("engineering_unit", u_val)
                    preview_rows.append(row_dict)

        effective_channels = profile.channel_columns if profile.is_wide else tall_channels
        has_valid_numeric = any(v > 0 for v in valid_numeric_counts.values())
        if total_rows == 0:
            unparseable_errors.append("File contains headers but zero data rows.")
        elif len(effective_channels) == 0:
            unparseable_errors.append("No numeric telemetry channels detected in file.")
        elif not has_valid_numeric:
            unparseable_errors.append(
                "No valid finite numeric samples were detected in any channel (file contains only empty/non-finite tokens)."
            )

        if unparseable_errors:
            warnings.extend(unparseable_errors)
        if dup_ts_count > 0:
            warnings.append(
                f"Duplicate timestamp warning: {dup_ts_count} duplicate timestamp(s) detected (first at row {first_dup_row})."
            )
        if saw_relative_numeric_ts and not profile.is_synthetic_timestamp:
            warnings.append(
                f"Relative timestamps detected (column '{profile.timestamp_column}'); "
                f"start time is anchored to today's current UTC clock ({preview_anchor.strftime('%Y-%m-%d %H:%M:%S UTC')})."
            )
        ts_col_lower = (profile.timestamp_column or "").strip().lower()
        has_entity_col = any(c.strip().lower() in ("unit_number", "engine_id", "unit_id") for c in profile.cleaned_headers)
        if ts_col_lower in ("cycle_index", "cycle", "cycles", "step", "step_index") or has_entity_col:
            warnings.append(
                f"Cycle-indexed multi-unit dataset detected (column '{profile.timestamp_column}', "
                f"{profile.estimated_sample_rate_hz or 1.0:.1f} Hz nominal pacing); "
                "use 10x–100x playback speed and 'All Channels Grid (Scrollable)' for smooth multi-channel viewing."
            )

        # Build detected channel descriptors
        detected_channels = []
        missing_unit_channels = []
        metadata_channels = []
        meta_exact = {
            "unit_number", "unit_id", "engine_id", "test_id", "run_id", "sample_id",
            "row_id", "index", "cycle", "cycle_index", "cycle_num",
            "time", "time_s", "time_ms", "timestamp", "timestamp_s", "timestamp_ms",
            "datetime", "utc_time", "elapsed_s", "seq", "sequence", "sequence_number",
        }
        for ch in effective_channels:
            unit_val = profile.channel_units.get(ch, tall_channel_units.get(ch, "unit unknown"))
            if unit_val == "unit unknown":
                missing_unit_channels.append(ch)
            ch_low = ch.strip().lower()
            if ch_low in meta_exact or ch_low.startswith(("unnamed_col_", "unnamed:", "op_setting_", "setting_")):
                metadata_channels.append(ch)
            detected_channels.append({
                "channel_id": ch,
                "label": cls._format_channel_label(ch, unit_val),
                "quantity": cls._infer_quantity_from_unit(unit_val),
                "unit": unit_val,
                "expected_rate_hz": profile.estimated_sample_rate_hz or 100.0,
            })

        if missing_unit_channels:
            preview_list = ", ".join(missing_unit_channels[:5])
            extra_cnt = f" (+{len(missing_unit_channels) - 5} more)" if len(missing_unit_channels) > 5 else ""
            warnings.append(
                f"Missing engineering units on {len(missing_unit_channels)} channel(s): {preview_list}{extra_cnt} "
                "(labeled 'unit unknown'; assign units in Import Wizard if SI conversion is required)."
            )
        if metadata_channels:
            meta_list = ", ".join(metadata_channels[:5])
            extra_m = f" (+{len(metadata_channels) - 5} more)" if len(metadata_channels) > 5 else ""
            warnings.append(
                f"Metadata/index column(s) detected: {meta_list}{extra_m} "
                "(preserved in run metadata and deprioritized in sensor gauges)."
            )

        is_valid = len(detected_channels) > 0 and total_rows > 0 and len(unparseable_errors) == 0 and has_valid_numeric

        return CsvImportPreview(
            file_name=path.name,
            file_size_bytes=file_size,
            file_sha256=file_sha256,
            format_profile=profile,
            total_rows_estimated=total_rows,
            detected_channels=detected_channels,
            preview_rows=preview_rows,
            validation_warnings=warnings,
            is_valid=is_valid,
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
        lazy_ds, channel_configs, loss_report = cls.unpivot_wide_csv_lazy(
            file_path=file_path,
            profile=profile,
            run_id=run_id,
            start_time=start_time,
            fill_strategy=fill_strategy,
            alias_map=alias_map,
        )
        return list(lazy_ds), channel_configs, loss_report

    @classmethod
    def unpivot_wide_csv_lazy(
        cls,
        file_path: Path | str,
        profile: CsvFormatProfile | None = None,
        run_id: str | None = None,
        start_time: datetime | None = None,
        fill_strategy: str = "sample_and_hold",
        alias_map: dict[str, str] | None = None,
    ) -> tuple[WideCsvLazyDataset, list[ChannelConfig], InterchangeLossReport]:
        """
        Memory-compact wide CSV unpivoting returning a lazy NumPy-backed sequence
        (avoids multi-gigabyte Pydantic object allocation on large multi-channel files).
        """
        path = Path(file_path)
        if profile is None:
            profile = cls.detect_format(path, alias_map=alias_map)

        if not profile.is_wide:
            raise ValueError(f"File {path.name} is tall-format. Use standard tall ingestion.")

        file_sha256 = cls.compute_file_sha256(path)
        effective_run_id = run_id or f"RUN-{path.stem.upper()}"
        anchor_utc = start_time or datetime.now(timezone.utc)

        warnings: list[str] = []
        if profile.nyquist_warning:
            warnings.append(profile.nyquist_warning)
        if profile.preamble_lines:
            warnings.append(f"Ignored {len(profile.preamble_lines)} metadata/preamble line(s).")

        channel_configs: list[ChannelConfig] = []
        channel_ids = list(profile.channel_columns)
        sensor_ids = [f"SENSOR_{ch}" for ch in channel_ids]
        channel_units = [profile.channel_units.get(ch, "unit unknown") for ch in channel_ids]
        for ch_key, s_id, eng_unit in zip(channel_ids, sensor_ids, channel_units):
            qty = cls._infer_quantity_from_unit(eng_unit)
            channel_configs.append(
                ChannelConfig(
                    channel_id=ch_key,
                    label=cls._format_channel_label(ch_key, eng_unit),
                    quantity=qty,
                    raw_unit="unit unknown" if eng_unit == "unit unknown" else "V",
                    engineering_unit=eng_unit,
                    expected_rate_hz=profile.estimated_sample_rate_hz or 100.0,
                    min_range=-1_000_000_000.0,
                    max_range=1_000_000_000.0,
                    sensor_id=s_id,
                    source_adapter="CSV_WIDE_IMPORT",
                    calibration_version="1.0.0",
                    is_synthetic=False,
                )
            )

        n_cols = len(channel_ids)
        col_indices = list(profile.channel_column_indices)
        last_valid_values = [0.0] * n_cols
        has_last_valid = [False] * n_cols
        missing_count = 0
        non_finite_count = 0
        previous_time_val: float | None = None
        seen_times: set[float] = set()
        dup_ts_count = 0
        first_dup_row: int | None = None
        time_idx = profile.timestamp_column_index
        expected_len = len(profile.cleaned_headers)

        row_timestamps: list[datetime] = []
        row_receive_timestamps: list[datetime] = []
        row_flags_list: list[int] = []

        cap = 4096
        values_mat = np.empty((cap, n_cols), dtype=np.float64)
        status_mat = np.zeros((cap, n_cols), dtype=np.uint32)
        cell_flag_mat = np.zeros((cap, n_cols), dtype=np.uint8)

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

                if row_counter >= MAX_CSV_ROW_COUNT:
                    warnings.append(f"Reached row limit of {MAX_CSV_ROW_COUNT}; remainder skipped.")
                    break

                if row_counter >= cap:
                    new_cap = min(MAX_CSV_ROW_COUNT, cap * 2)
                    if new_cap <= cap:
                        new_cap = cap + 4096
                    new_vals = np.empty((new_cap, n_cols), dtype=np.float64)
                    new_vals[:cap] = values_mat
                    values_mat = new_vals

                    new_stat = np.zeros((new_cap, n_cols), dtype=np.uint32)
                    new_stat[:cap] = status_mat
                    status_mat = new_stat

                    new_cflg = np.zeros((new_cap, n_cols), dtype=np.uint8)
                    new_cflg[:cap] = cell_flag_mat
                    cell_flag_mat = new_cflg
                    cap = new_cap

                r_idx = row_counter
                row_counter += 1
                row_len = len(row)

                sample_time_utc = anchor_utc
                time_float: float | None = None
                row_flag_mask = 0

                if profile.is_synthetic_timestamp or time_idx < 0:
                    rate = profile.estimated_sample_rate_hz or 100.0
                    elapsed_sec = r_idx / rate
                    sample_time_utc = anchor_utc + timedelta(seconds=elapsed_sec)
                    time_float = elapsed_sec
                    row_flag_mask |= _ROW_FLAG_SYNTHETIC
                else:
                    raw_time_str = row[time_idx].strip() if time_idx < row_len else ""
                    if raw_time_str:
                        try:
                            raw_num_t = cls._parse_float(raw_time_str, profile.decimal_separator)
                            t_scale = profile.time_scale_to_seconds
                            t_epoch = profile.time_is_epoch
                            if not t_epoch and abs(raw_num_t) >= 9e8:
                                t_scale, t_epoch = cls._infer_numeric_time_scale([raw_num_t], profile.timestamp_column)
                            sample_time_utc, time_float = cls._numeric_time_to_utc(
                                raw_num_t, t_scale, t_epoch, anchor_utc
                            )
                        except ValueError:
                            try:
                                sample_time_utc = cls._parse_iso_datetime(raw_time_str)
                                time_float = sample_time_utc.timestamp()
                            except Exception:
                                warnings.append(f"Row {row_counter}: unparseable timestamp '{raw_time_str}', using elapsed step.")
                                sample_time_utc = anchor_utc + timedelta(milliseconds=row_counter * 10)

                base_status = 0
                if time_float is not None and not profile.is_synthetic_timestamp:
                    if time_float in seen_times:
                        dup_ts_count += 1
                        if first_dup_row is None:
                            first_dup_row = row_counter
                    else:
                        seen_times.add(time_float)
                    if previous_time_val is not None and time_float < previous_time_val:
                        row_flag_mask |= _ROW_FLAG_OUT_OF_ORDER
                        base_status |= QualityStatus.OUT_OF_ORDER.value
                        warnings.append(f"Row {row_counter}: non-monotonic timestamp ({time_float} < {previous_time_val}).")
                    previous_time_val = time_float

                row_timestamps.append(sample_time_utc)
                row_receive_timestamps.append(sample_time_utc + timedelta(milliseconds=1))
                row_flags_list.append(row_flag_mask)

                dec_sep = profile.decimal_separator
                for c_pos, col_idx in enumerate(col_indices):
                    raw_val_str = row[col_idx].strip() if (col_idx < row_len and col_idx < expected_len) else ""
                    if col_idx >= row_len:
                        raw_val_str = ""

                    val = 0.0
                    status_mask = base_status
                    c_flag = 0
                    is_missing = False
                    is_non_finite = False

                    low_val = raw_val_str.lower()
                    if raw_val_str == "" or low_val in ("null", "none", "nil"):
                        is_missing = True
                        missing_count += 1
                        c_flag = _CELL_FLAG_MISSING
                        status_mask |= QualityStatus.MISSING_SEQ.value
                    elif low_val in ("nan", "na", "n/a", "err", "error"):
                        is_non_finite = True
                        non_finite_count += 1
                        c_flag = _CELL_FLAG_NON_FINITE
                        status_mask |= QualityStatus.NON_FINITE.value
                    else:
                        try:
                            parsed_val = cls._parse_float(raw_val_str, dec_sep)
                            if math.isnan(parsed_val) or math.isinf(parsed_val):
                                is_non_finite = True
                                non_finite_count += 1
                                c_flag = _CELL_FLAG_NON_FINITE
                                status_mask |= QualityStatus.NON_FINITE.value
                            else:
                                val = parsed_val
                                last_valid_values[c_pos] = val
                                has_last_valid[c_pos] = True
                        except ValueError:
                            is_non_finite = True
                            non_finite_count += 1
                            c_flag = _CELL_FLAG_NON_FINITE
                            status_mask |= QualityStatus.NON_FINITE.value
                            warnings.append(f"Row {row_counter}, {channel_ids[c_pos]}: invalid numeric '{raw_val_str}'.")

                    if is_missing or is_non_finite:
                        if fill_strategy == "sample_and_hold" and has_last_valid[c_pos]:
                            val = last_valid_values[c_pos]
                        else:
                            val = 0.0

                    values_mat[r_idx, c_pos] = val
                    status_mat[r_idx, c_pos] = status_mask
                    cell_flag_mat[r_idx, c_pos] = c_flag

        if missing_count > 0 or non_finite_count > 0:
            warnings.append(
                f"Data quality mitigation applied ({fill_strategy}): "
                f"{missing_count} missing cell(s), {non_finite_count} non-finite cell(s)."
            )
        if dup_ts_count > 0:
            warnings.append(
                f"Duplicate timestamp warning: {dup_ts_count} duplicate timestamp(s) detected (first at row {first_dup_row})."
            )

        has_data_loss = (
            missing_count > 0
            or non_finite_count > 0
            or any("non-monotonic" in w or "unparseable" in w or "truncated" in w for w in warnings)
        )

        n_actual = len(row_timestamps)
        lazy_ds = WideCsvLazyDataset(
            run_id=effective_run_id,
            channel_ids=channel_ids,
            sensor_ids=sensor_ids,
            channel_units=channel_units,
            row_timestamps=row_timestamps,
            row_receive_timestamps=row_receive_timestamps,
            row_flags_mask=np.asarray(row_flags_list, dtype=np.uint8),
            values_matrix=values_mat[:n_actual].copy() if n_actual < cap else values_mat,
            status_matrix=status_mat[:n_actual].copy() if n_actual < cap else status_mat,
            cell_flag_matrix=cell_flag_mat[:n_actual].copy() if n_actual < cap else cell_flag_mat,
        )

        loss_report = InterchangeLossReport(
            operation="IMPORT",
            file_format="CSV_WIDE",
            source_file=path.name,
            source_file_sha256=file_sha256,
            total_records_processed=len(lazy_ds),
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

        return lazy_ds, channel_configs, loss_report

    @classmethod
    def load_tall_csv(
        cls,
        file_path: Path | str,
        profile: CsvFormatProfile | None = None,
        run_id: str | None = None,
        start_time: datetime | None = None,
        default_timezone: tzinfo = timezone.utc,
        fill_strategy: str = "sample_and_hold",
        alias_map: dict[str, str] | None = None,
        source_id: str = "CSV_TALL_IMPORT",
    ) -> tuple[list[MeasurementRecord], list[ChannelConfig], InterchangeLossReport]:
        """
        Loads both ASTRO-TEST normalized tall CSVs and flexible long-format CSVs
        (e.g. timestamp, channel, value[, unit]) into normalized MeasurementRecords,
        ChannelConfig objects, and an InterchangeLossReport.
        """
        path = Path(file_path)
        if profile is None:
            profile = cls.detect_format(path, alias_map=alias_map)

        if profile.is_wide:
            return cls.unpivot_wide_csv(
                path,
                profile=profile,
                run_id=run_id,
                start_time=start_time,
                fill_strategy=fill_strategy,
                alias_map=alias_map,
            )

        file_sha256 = cls.compute_file_sha256(path)
        effective_run_id = run_id or f"RUN-{path.stem.upper()}"
        anchor_utc = start_time or datetime.now(timezone.utc)
        cleaned = profile.cleaned_headers
        lower_idx = {h.lower(): i for i, h in enumerate(cleaned)}

        ts_idx = cleaned.index(profile.tall_timestamp_column) if profile.tall_timestamp_column in cleaned else -1
        ch_idx = cleaned.index(profile.tall_channel_column) if profile.tall_channel_column in cleaned else lower_idx.get("channel_id", -1)
        val_idx = cleaned.index(profile.tall_value_column) if profile.tall_value_column in cleaned else lower_idx.get("engineering_value", -1)
        unit_idx = cleaned.index(profile.tall_unit_column) if profile.tall_unit_column in cleaned else lower_idx.get("engineering_unit", -1)

        seq_idx = next((lower_idx[k] for k in ("sequence_number", "seq", "sequence") if k in lower_idx), -1)
        run_col_idx = lower_idx.get("run_id", -1)
        sensor_col_idx = lower_idx.get("sensor_id", -1)
        source_col_idx = lower_idx.get("source_id", -1)
        rx_ts_idx = lower_idx.get("receive_timestamp", -1)
        raw_val_idx = lower_idx.get("raw_value", -1)
        raw_unit_idx = lower_idx.get("raw_unit", -1)
        can_val_idx = lower_idx.get("canonical_value", -1)
        can_unit_idx = lower_idx.get("canonical_unit", -1)
        qual_idx = next((lower_idx[k] for k in ("quality_status", "quality") if k in lower_idx), -1)
        seq_orig_idx = lower_idx.get("sequence_origin", -1)
        cal_idx = lower_idx.get("calibration_version", -1)
        acq_idx = lower_idx.get("acquisition_source", -1)
        schema_idx = lower_idx.get("schema_version", -1)

        if ch_idx < 0 or val_idx < 0:
            raise ValueError(f"Tall/long CSV '{path.name}' is missing identifiable channel or value column.")

        records: list[MeasurementRecord] = []
        warnings: list[str] = []
        channel_seq_counters: dict[str, int] = {}
        channel_units: dict[str, str] = dict(profile.channel_units)
        channel_raw_units: dict[str, str] = {}
        sensor_ids: dict[str, str] = {}
        last_valid_values: dict[str, float] = {}
        previous_time_per_ch: dict[str, float] = {}
        missing_count = 0
        non_finite_count = 0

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
                raise ValueError(f"CSV file '{path.name}' has no headers.")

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

                ch_raw = row[ch_idx].strip() if ch_idx < len(row) else ""
                if not ch_raw:
                    continue
                if alias_map:
                    from astro_test.analytics.channel_alias_manager import ChannelAliasManager
                    ch_key = ChannelAliasManager.resolve_channel(ch_raw, alias_map)
                else:
                    ch_key = ch_raw

                seq = channel_seq_counters.get(ch_key, 0)
                if 0 <= seq_idx < len(row) and row[seq_idx].strip():
                    try:
                        seq = int(row[seq_idx].strip())
                    except ValueError:
                        pass
                channel_seq_counters[ch_key] = seq + 1

                # Parse timestamp
                sample_time_utc = anchor_utc + timedelta(seconds=seq / (profile.estimated_sample_rate_hz or 100.0))
                time_float: float | None = None
                ch_flags: list[QualityFlag] = []
                if ts_idx < 0:
                    ch_flags.append(QualityFlag.SYNTHETIC_ORIGIN)
                elif ts_idx < len(row) and row[ts_idx].strip():
                    raw_t = row[ts_idx].strip()
                    try:
                        num_t = cls._parse_float(raw_t, profile.decimal_separator)
                        t_scale = profile.time_scale_to_seconds
                        t_epoch = profile.time_is_epoch
                        if not t_epoch and abs(num_t) >= 9e8:
                            t_scale, t_epoch = cls._infer_numeric_time_scale([num_t], profile.tall_timestamp_column)
                        sample_time_utc, time_float = cls._numeric_time_to_utc(num_t, t_scale, t_epoch, anchor_utc)
                    except ValueError:
                        try:
                            sample_time_utc = cls._parse_iso_datetime(raw_t, default_timezone)
                            time_float = sample_time_utc.timestamp()
                        except Exception as exc:
                            raise ValueError(f"Row {row_counter}, {ch_key}: invalid timestamp '{raw_t}'") from exc

                if time_float is not None:
                    prev_t = previous_time_per_ch.get(ch_key)
                    if prev_t is not None and time_float < prev_t:
                        ch_flags.append(QualityFlag.OUT_OF_ORDER)
                        warnings.append(f"Row {row_counter}, {ch_key}: non-monotonic timestamp.")
                    previous_time_per_ch[ch_key] = time_float

                if 0 <= rx_ts_idx < len(row) and row[rx_ts_idx].strip():
                    rx_utc = cls._parse_iso_datetime(row[rx_ts_idx].strip(), default_timezone)
                else:
                    rx_utc = sample_time_utc + timedelta(milliseconds=1)

                # Parse value
                raw_val_str = row[val_idx].strip() if val_idx < len(row) else ""
                eng_val = 0.0
                status_mask = 0
                if 0 <= qual_idx < len(row) and row[qual_idx].strip():
                    try:
                        status_mask = int(row[qual_idx].strip())
                    except ValueError:
                        status_mask = 0

                if QualityFlag.OUT_OF_ORDER in ch_flags:
                    status_mask |= QualityStatus.OUT_OF_ORDER.value

                if raw_val_str == "" or raw_val_str.lower() in ("null", "none", "nil"):
                    missing_count += 1
                    ch_flags.append(QualityFlag.MISSING_SAMPLE)
                    status_mask |= QualityStatus.MISSING_SEQ.value
                    eng_val = last_valid_values[ch_key] if (fill_strategy == "sample_and_hold" and ch_key in last_valid_values) else 0.0
                elif raw_val_str.lower() in ("nan", "na", "n/a", "err", "error"):
                    non_finite_count += 1
                    ch_flags.append(QualityFlag.NON_FINITE)
                    status_mask |= QualityStatus.NON_FINITE.value
                    eng_val = last_valid_values[ch_key] if (fill_strategy == "sample_and_hold" and ch_key in last_valid_values) else 0.0
                else:
                    parsed_v = cls._parse_float(raw_val_str, profile.decimal_separator)
                    if not math.isfinite(parsed_v):
                        non_finite_count += 1
                        ch_flags.append(QualityFlag.NON_FINITE)
                        status_mask |= QualityStatus.NON_FINITE.value
                        eng_val = last_valid_values[ch_key] if (fill_strategy == "sample_and_hold" and ch_key in last_valid_values) else 0.0
                    else:
                        eng_val = parsed_v
                        last_valid_values[ch_key] = eng_val

                raw_val = eng_val
                if 0 <= raw_val_idx < len(row) and row[raw_val_idx].strip():
                    raw_val = cls._parse_float(row[raw_val_idx].strip(), profile.decimal_separator)

                eng_u = row[unit_idx].strip() if (0 <= unit_idx < len(row) and row[unit_idx].strip()) else ""
                if eng_u:
                    channel_units[ch_key] = eng_u
                elif ch_key not in channel_units:
                    channel_units[ch_key] = cls._extract_unit_for_channel(ch_key, ch_key)
                eng_u = channel_units[ch_key]

                raw_u = row[raw_unit_idx].strip() if (0 <= raw_unit_idx < len(row) and row[raw_unit_idx].strip()) else eng_u
                channel_raw_units.setdefault(ch_key, raw_u)
                can_val = cls._parse_float(row[can_val_idx].strip(), profile.decimal_separator) if (0 <= can_val_idx < len(row) and row[can_val_idx].strip()) else None
                can_u = row[can_unit_idx].strip() if (0 <= can_unit_idx < len(row) and row[can_unit_idx].strip()) else None

                sid = row[sensor_col_idx].strip() if (0 <= sensor_col_idx < len(row) and row[sensor_col_idx].strip()) else f"SENSOR_{ch_key}"
                sensor_ids[ch_key] = sid
                rec_run_id = row[run_col_idx].strip() if (run_id is None and 0 <= run_col_idx < len(row) and row[run_col_idx].strip()) else effective_run_id
                rec_src_id = row[source_col_idx].strip() if (0 <= source_col_idx < len(row) and row[source_col_idx].strip()) else source_id

                seq_orig = SequenceOrigin.IMPORT
                if 0 <= seq_orig_idx < len(row) and row[seq_orig_idx].strip():
                    try:
                        seq_orig = SequenceOrigin(row[seq_orig_idx].strip())
                    except Exception:
                        seq_orig = SequenceOrigin.IMPORT

                rec = MeasurementRecord.model_construct(
                    run_id=rec_run_id,
                    channel_id=ch_key,
                    sensor_id=sid,
                    source_id=rec_src_id,
                    sequence_number=seq,
                    sequence_origin=seq_orig,
                    source_timestamp=sample_time_utc,
                    receive_timestamp=rx_utc,
                    raw_value=raw_val,
                    raw_unit=raw_u,
                    engineering_value=eng_val,
                    engineering_unit=eng_u,
                    canonical_value=can_val,
                    canonical_unit=can_u,
                    raw_payload_hash=file_sha256,
                    quality_status=status_mask,
                    quality_flags=ch_flags,
                    calibration_version=row[cal_idx].strip() if (0 <= cal_idx < len(row) and row[cal_idx].strip()) else "CAL-V1",
                    acquisition_source=row[acq_idx].strip() if (0 <= acq_idx < len(row) and row[acq_idx].strip()) else "CSV_REPLAY",
                    schema_version=row[schema_idx].strip() if (0 <= schema_idx < len(row) and row[schema_idx].strip()) else "2.0.0",
                )
                records.append(rec)

        channel_configs: list[ChannelConfig] = []
        for ch_key in channel_seq_counters.keys():
            eng_unit = channel_units.get(ch_key, "unit unknown")
            channel_configs.append(
                ChannelConfig(
                    channel_id=ch_key,
                    label=cls._format_channel_label(ch_key, eng_unit),
                    quantity=cls._infer_quantity_from_unit(eng_unit),
                    raw_unit=channel_raw_units.get(ch_key, eng_unit),
                    engineering_unit=eng_unit,
                    expected_rate_hz=profile.estimated_sample_rate_hz or 100.0,
                    min_range=-1_000_000_000.0,
                    max_range=1_000_000_000.0,
                    sensor_id=sensor_ids.get(ch_key, f"SENSOR_{ch_key}"),
                    source_adapter="CSV_TALL_IMPORT",
                    calibration_version="1.0.0",
                    is_synthetic=False,
                )
            )

        has_data_loss = missing_count > 0 or non_finite_count > 0 or len(warnings) > 0
        loss_report = InterchangeLossReport(
            operation="IMPORT",
            file_format="CSV_TALL",
            source_file=path.name,
            source_file_sha256=file_sha256,
            total_records_processed=len(records),
            channels_detected=list(channel_seq_counters.keys()),
            fields_preserved=["timestamp", "channel_id", "value", "unit"],
            fields_transformed=["timestamps_aligned_to_utc", f"decimal_separator_{profile.decimal_separator}"],
            fields_omitted=[],
            fields_unsupported=[],
            validation_warnings=warnings,
            is_lossless=not has_data_loss,
        )
        return records, channel_configs, loss_report

    @staticmethod
    def _infer_quantity_from_unit(unit_str: str) -> str:
        """Infers physical engineering quantity from standard unit strings."""
        u = unit_str.strip().lower()
        if u in ("unit unknown", "unknown", ""):
            return "Unknown"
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
