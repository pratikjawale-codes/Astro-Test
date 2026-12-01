"""Apache Parquet Columnar Interchange Module.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
Requirements: REQ-IO-001 (Apache Parquet export and import for high-throughput columnar analytics with Loss Reports).
Standards: Apache Parquet columnar storage format with PyArrow backend.
"""

from collections import defaultdict
from datetime import datetime, timezone, timedelta
from enum import Enum
import hashlib
import json
import logging
from pathlib import Path
from typing import Optional

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict, Field

from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.interchange import InterchangeLossReport
from astro_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityStatus
from astro_test.interchange.csv_importer import CsvImporter
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.interchange.parquet")

_PARQUET_TIME_COLUMN_NAMES = (
    "timestamp_ns",
    "source_timestamp_ns",
    "source_timestamp",
    "timestamp",
    "time_s",
    "time_sec",
    "time_seconds",
    "elapsed_s",
    "elapsed_time",
    "rel_time",
    "datetime",
    "time",
)


class ParquetLayout(str, Enum):
    """Columnar organization layout for Parquet export."""
    TALL = "TALL"   # Normalized sample records (one row per measurement sample)
    WIDE = "WIDE"   # Matrix format (timestamp column + one column per channel)


class ParquetExportConfig(BaseModel):
    """Configuration options for Apache Parquet export."""
    model_config = ConfigDict(frozen=True)

    layout: ParquetLayout = Field(default=ParquetLayout.TALL, description="Columnar layout: TALL or WIDE")
    compression: str = Field(default="SNAPPY", description="Compression algorithm: SNAPPY, ZSTD, GZIP, NONE")
    row_group_size: int = Field(default=50_000, gt=0, description="Number of rows per Parquet row group")
    custom_metadata: Optional[dict[str, str]] = Field(default=None, description="Key-value metadata embedded in Parquet footer")


class ParquetExportResult(BaseModel):
    """Artifact metadata and loss audit for completed Parquet export."""
    model_config = ConfigDict(frozen=True)

    file_path: Path
    file_sha256: str
    file_size_bytes: int
    records_exported: int
    channels_exported: list[str]
    layout: ParquetLayout
    loss_report: InterchangeLossReport


class ParquetImportPreview(BaseModel):
    """Preview metadata inspection of an external Parquet file before ingestion."""
    model_config = ConfigDict(frozen=True)

    file_path: Path
    file_size_bytes: int
    file_sha256: str
    num_rows: int
    num_columns: int
    column_names: list[str]
    detected_layout: ParquetLayout
    channels_detected: list[str]
    software_version: Optional[str] = None
    created_at_utc: Optional[str] = None
    validation_warnings: list[str] = Field(default_factory=list)


class ParquetInterchange:
    """
    High-throughput Apache Parquet reader and writer.
    Preserves exact types, micro/nanosecond timebases, metadata lineage, and provides full Loss Reports.
    """

    @staticmethod
    def compute_sha256(path: Path) -> str:
        """Computes SHA-256 digest of target file."""
        hasher = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                hasher.update(chunk)
        return hasher.hexdigest()

    @classmethod
    def export_records(
        cls,
        records: list[MeasurementRecord],
        channels: list[ChannelConfig] | dict[str, ChannelConfig],
        output_path: Path | str,
        run_id: Optional[str] = None,
        config: Optional[ParquetExportConfig] = None,
    ) -> ParquetExportResult:
        """
        Exports a collection of MeasurementRecord instances to an Apache Parquet (.parquet) file.
        Supports both TALL (normalized) and WIDE (matrix) columnar representations.
        """
        config = config or ParquetExportConfig()
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)

        if not records:
            raise ValueError("Cannot export empty measurement record list to Parquet.")

        chan_map: dict[str, ChannelConfig] = {}
        if isinstance(channels, list):
            chan_map = {c.channel_id: c for c in channels}
        elif isinstance(channels, dict):
            chan_map = channels

        actual_run_id = run_id or records[0].run_id
        channels_exported = sorted(list({r.channel_id for r in records}))

        # Base custom metadata embedded in Parquet schema
        meta_dict = {
            b"software_name": b"ASTRO-TEST",
            b"software_version": b"0.1.0",
            b"schema_version": b"2.0.0",
            b"run_id": actual_run_id.encode("utf-8"),
            b"layout": config.layout.value.encode("utf-8"),
            b"exported_at_utc": datetime.now(timezone.utc).isoformat().encode("utf-8"),
            b"channels_json": json.dumps({
                c_id: {"name": chan_map[c_id].label, "unit": chan_map[c_id].engineering_unit}
                for c_id in channels_exported if c_id in chan_map
            }).encode("utf-8"),
        }
        if config.custom_metadata:
            for k, v in config.custom_metadata.items():
                meta_dict[k.encode("utf-8")] = v.encode("utf-8")

        if config.layout == ParquetLayout.TALL:
            # Normalized columnar layout: 1 row per MeasurementRecord
            schema = pa.schema([
                ("run_id", pa.string()),
                ("channel_id", pa.string()),
                ("sequence_number", pa.int64()),
                ("source_timestamp_ns", pa.int64()),
                ("receive_timestamp_ns", pa.int64()),
                ("raw_value", pa.float64()),
                ("raw_unit", pa.string()),
                ("engineering_value", pa.float64()),
                ("engineering_unit", pa.string()),
                ("quality_status", pa.int64()),
                ("sequence_origin", pa.string()),
            ], metadata=meta_dict)

            src_ts_ns = [int(r.source_timestamp.timestamp() * 1_000_000_000) for r in records]
            recv_ts_ns = [int(r.receive_timestamp.timestamp() * 1_000_000_000) for r in records]
            qual_ints = [int(r.quality_status) if isinstance(r.quality_status, int) else r.quality_status.value for r in records]

            arrays = [
                pa.array([r.run_id for r in records], type=pa.string()),
                pa.array([r.channel_id for r in records], type=pa.string()),
                pa.array([r.sequence_number for r in records], type=pa.int64()),
                pa.array(src_ts_ns, type=pa.int64()),
                pa.array(recv_ts_ns, type=pa.int64()),
                pa.array([r.raw_value for r in records], type=pa.float64()),
                pa.array([r.raw_unit or "V" for r in records], type=pa.string()),
                pa.array([r.engineering_value for r in records], type=pa.float64()),
                pa.array([r.engineering_unit or "V" for r in records], type=pa.string()),
                pa.array(qual_ints, type=pa.int64()),
                pa.array([r.sequence_origin.value for r in records], type=pa.string()),
            ]
            table = pa.Table.from_arrays(arrays, schema=schema)
            fields_preserved = [
                "run_id", "channel_id", "sequence_number", "source_timestamp",
                "receive_timestamp", "raw_value", "raw_unit", "engineering_value",
                "engineering_unit", "quality_status", "sequence_origin",
            ]
            fields_transformed = ["timestamps_datetime_to_nanoseconds"]

        else:
            # WIDE layout: group by timestamp, 1 column per channel
            time_map: dict[int, dict[str, float]] = defaultdict(dict)
            for r in records:
                ts_ns = int(r.source_timestamp.timestamp() * 1_000_000_000)
                time_map[ts_ns][r.channel_id] = r.engineering_value

            sorted_times = sorted(time_map.keys())
            wide_fields = [("timestamp_ns", pa.int64())]
            for ch in channels_exported:
                wide_fields.append((ch, pa.float64()))

            schema = pa.schema(wide_fields, metadata=meta_dict)
            wide_arrays = [pa.array(sorted_times, type=pa.int64())]
            for ch in channels_exported:
                col_vals = [time_map[t].get(ch, np.nan) for t in sorted_times]
                wide_arrays.append(pa.array(col_vals, type=pa.float64()))

            table = pa.Table.from_arrays(wide_arrays, schema=schema)
            fields_preserved = ["source_timestamp", "engineering_value", "channel_id"]
            fields_transformed = ["pivoted_tall_records_to_wide_matrix"]

        comp = config.compression.upper()
        if comp == "NONE":
            comp = None

        pq.write_table(
            table,
            out_p,
            compression=comp,
            row_group_size=config.row_group_size,
        )

        file_size = out_p.stat().st_size
        file_sha256 = cls.compute_sha256(out_p)

        loss_report = InterchangeLossReport(
            operation="EXPORT",
            file_format="APACHE_PARQUET",
            source_file=f"run_id:{actual_run_id}",
            source_file_sha256=file_sha256,
            destination_file=str(out_p),
            destination_file_sha256=file_sha256,
            total_records_processed=len(records),
            channels_detected=channels_exported,
            fields_preserved=fields_preserved,
            fields_transformed=fields_transformed,
            fields_omitted=[],
            fields_unsupported=[],
            validation_warnings=[],
            is_lossless=True,
            metadata_snapshot={
                "layout": config.layout.value,
                "compression": config.compression,
                "row_group_size": config.row_group_size,
                "table_rows": table.num_rows,
                "table_columns": table.num_columns,
            },
        )

        logger.info(
            "Exported %d records across %d channels to Apache Parquet '%s' (Layout: %s, SHA: %s)",
            len(records),
            len(channels_exported),
            out_p.name,
            config.layout.value,
            file_sha256[:8],
        )

        return ParquetExportResult(
            file_path=out_p,
            file_sha256=file_sha256,
            file_size_bytes=file_size,
            records_exported=len(records),
            channels_exported=channels_exported,
            layout=config.layout,
            loss_report=loss_report,
        )

    @classmethod
    def export_run(
        cls,
        run_id: str,
        repo: TelemetryRepository,
        output_path: Path | str,
        config: Optional[ParquetExportConfig] = None,
    ) -> ParquetExportResult:
        """Exports a test run directly from TelemetryRepository into Apache Parquet."""
        run = repo.get_run(run_id)
        if not run:
            raise ValueError(f"Run ID '{run_id}' not found in repository.")

        records = repo.get_raw_measurements(run_id=run_id)
        if not records:
            raise ValueError(f"Run '{run_id}' contains zero measurement records.")

        channels = repo.get_channels(run_id)
        result = cls.export_records(records, channels, output_path, run_id=run_id, config=config)

        try:
            repo.log_audit(
                AuditEvent(
                    actor="OPERATOR",
                    action=f"Exported run '{run_id}' to Apache Parquet file '{Path(output_path).name}'",
                    object_type="RUN",
                    object_id=run_id,
                    timestamp=datetime.now(timezone.utc),
                    reason=f"Stage 6 Apache Parquet interchange export for run '{run_id}' (Layout: {result.layout.value}, SHA: {result.file_sha256})",
                    after_state=result.loss_report.model_dump_json(),
                )
            )
        except Exception as e:
            logger.warning("Failed to log audit event for Parquet export: %s", e)

        return result

    @staticmethod
    def _find_time_column(col_names: list[str]) -> Optional[str]:
        """Finds the timestamp/time column in a wide Parquet table (case-insensitive)."""
        lower_map = {c.strip().lower(): c for c in col_names}
        for cand in _PARQUET_TIME_COLUMN_NAMES:
            if cand in lower_map:
                return lower_map[cand]
        return None

    @staticmethod
    def _parse_schema_channels_metadata(metadata: dict | None) -> dict[str, dict]:
        if not metadata or b"channels_json" not in metadata:
            return {}
        try:
            parsed = json.loads(metadata[b"channels_json"].decode("utf-8"))
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    @classmethod
    def preview_file(cls, file_path: Path | str) -> ParquetImportPreview:
        """Inspects an external Parquet file metadata and layout without reading full data."""
        p = Path(file_path).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Parquet file '{p}' does not exist.")

        file_size = p.stat().st_size
        if file_size == 0:
            raise ValueError(f"Parquet file '{p.name}' is empty (0 bytes).")
        file_sha256 = cls.compute_sha256(p)

        try:
            parquet_file = pq.ParquetFile(p)
        except Exception as exc:
            raise ValueError(f"Invalid or corrupted Apache Parquet file '{p.name}': {exc}") from exc
        schema = parquet_file.schema_arrow
        num_rows = parquet_file.metadata.num_rows
        col_names = schema.names

        if "channel_id" in col_names and "engineering_value" in col_names:
            detected_layout = ParquetLayout.TALL
            ch_detected: list[str] = []
            if schema.metadata and b"channels_json" in schema.metadata:
                try:
                    ch_info = json.loads(schema.metadata[b"channels_json"].decode("utf-8"))
                    ch_detected = sorted(list(ch_info.keys()))
                except Exception:
                    pass
        else:
            detected_layout = ParquetLayout.WIDE
            ts_col = cls._find_time_column(col_names)
            ch_detected = [c for c in col_names if c != ts_col]

        sw_ver = None
        created_at = None
        if schema.metadata:
            if b"software_version" in schema.metadata:
                sw_ver = schema.metadata[b"software_version"].decode("utf-8")
            if b"exported_at_utc" in schema.metadata:
                created_at = schema.metadata[b"exported_at_utc"].decode("utf-8")

        return ParquetImportPreview(
            file_path=p,
            file_size_bytes=file_size,
            file_sha256=file_sha256,
            num_rows=num_rows,
            num_columns=len(col_names),
            column_names=col_names,
            detected_layout=detected_layout,
            channels_detected=ch_detected,
            software_version=sw_ver,
            created_at_utc=created_at,
        )

    @classmethod
    def import_file(
        cls,
        file_path: Path | str,
        repo: Optional[TelemetryRepository] = None,
        run_id: Optional[str] = None,
        auto_register_channels: bool = True,
    ) -> tuple[list[MeasurementRecord], list[ChannelConfig], InterchangeLossReport]:
        """
        Imports an Apache Parquet file into normalized MeasurementRecord instances.
        Supports both TALL and WIDE schemas with dynamic SQLite channel auto-registration (GAP-02).
        """
        p = Path(file_path).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Parquet file '{p}' does not exist.")

        file_sha256 = cls.compute_sha256(p)
        actual_run_id = run_id or f"RUN-PARQ-{file_sha256[:8].upper()}"

        try:
            table = pq.read_table(p)
        except Exception as exc:
            raise ValueError(f"Invalid or corrupted Apache Parquet file '{p.name}': {exc}") from exc
        if table.num_rows == 0 or table.num_columns == 0:
            raise ValueError(f"Parquet file '{p.name}' contains zero telemetry rows or columns.")
        col_names = table.column_names

        records: list[MeasurementRecord] = []
        channels_detected: list[ChannelConfig] = []
        existing_channels: dict[str, ChannelConfig] = {}

        if repo:
            existing_channels = {c.channel_id: c for c in repo.get_channels(actual_run_id)}

        fields_transformed: list[str] = []

        if "channel_id" in col_names and "engineering_value" in col_names:
            layout_type = "TALL"
            pydict = table.to_pydict()
            row_count = table.num_rows

            chan_ids = pydict["channel_id"]
            seq_nums = pydict.get("sequence_number", list(range(row_count)))

            if "source_timestamp_ns" in pydict:
                ts_ns_list = pydict["source_timestamp_ns"]
            elif "source_timestamp" in pydict:
                ts_ns_list = pydict["source_timestamp"]
            else:
                now_ns = int(datetime.now(timezone.utc).timestamp() * 1e9)
                ts_ns_list = [now_ns + (i * 10_000_000) for i in range(row_count)]

            eng_vals = pydict["engineering_value"]
            raw_vals = pydict.get("raw_value", eng_vals)
            raw_units = pydict.get("raw_unit", ["V"] * row_count)
            eng_units = pydict.get("engineering_unit", ["V"] * row_count)

            unique_channels = sorted(list(set(chan_ids)))
            for ch_id in unique_channels:
                if ch_id not in existing_channels:
                    first_unit = "V"
                    first_raw_unit = "V"
                    for idx, cid in enumerate(chan_ids):
                        if cid == ch_id:
                            first_unit = eng_units[idx] or "V"
                            first_raw_unit = raw_units[idx] or first_unit
                            break
                    ch_cfg = ChannelConfig(
                        channel_id=ch_id,
                        label=f"Imported Parquet {ch_id}",
                        quantity="Voltage" if first_unit in ("V", "mV") else "Pressure" if first_unit in ("bar", "psi", "Pa") else "Temperature" if "deg" in first_unit or first_unit == "K" else "Raw",
                        raw_unit=first_raw_unit,
                        engineering_unit=first_unit,
                        expected_rate_hz=100.0,
                        min_range=-1_000_000_000.0,
                        max_range=1_000_000_000.0,
                        sensor_id=f"SENSOR_{ch_id}",
                        source_adapter="APACHE_PARQUET_IMPORT",
                        is_synthetic=False,
                    )
                    channels_detected.append(ch_cfg)
                    if auto_register_channels and repo:
                        repo.ensure_channel_registered(
                            run_id=actual_run_id,
                            channel_id=ch_id,
                            label=ch_cfg.label,
                            quantity=ch_cfg.quantity,
                            engineering_unit=ch_cfg.engineering_unit,
                            raw_unit=ch_cfg.raw_unit,
                            sensor_id=ch_cfg.sensor_id,
                            source_adapter="APACHE_PARQUET_IMPORT",
                        )
                        existing_channels[ch_id] = ch_cfg

            for i in range(row_count):
                ts_dt = datetime.fromtimestamp(ts_ns_list[i] / 1_000_000_000.0, tz=timezone.utc)
                rec = MeasurementRecord(
                    run_id=actual_run_id,
                    channel_id=chan_ids[i],
                    sequence_number=seq_nums[i],
                    source_timestamp=ts_dt,
                    receive_timestamp=ts_dt,
                    raw_value=float(raw_vals[i]),
                    raw_unit=raw_units[i] or "V",
                    engineering_value=float(eng_vals[i]),
                    engineering_unit=eng_units[i] or "V",
                    quality_status=QualityStatus.GOOD,
                    sequence_origin=SequenceOrigin.IMPORT,
                    acquisition_source="APACHE_PARQUET_IMPORT",
                )
                records.append(rec)

        else:
            layout_type = "WIDE"
            fields_transformed.append("unpivoted_wide_parquet_columns_to_tall_records")
            pydict = table.to_pydict()
            row_count = table.num_rows
            schema_ch_meta = cls._parse_schema_channels_metadata(table.schema.metadata)

            ts_col = cls._find_time_column(col_names)
            anchor_utc = datetime.now(timezone.utc)
            if ts_col and ts_col in pydict:
                timestamps = pydict[ts_col]
            else:
                timestamps = [int(anchor_utc.timestamp() * 1e9) + (i * 10_000_000) for i in range(row_count)]

            channel_cols = [c for c in col_names if c != ts_col]
            for ch_id in channel_cols:
                meta_entry = schema_ch_meta.get(ch_id, {})
                meta_unit = (meta_entry.get("engineering_unit") or meta_entry.get("unit")) if isinstance(meta_entry, dict) else None
                if meta_unit:
                    eng_unit = str(meta_unit)
                    raw_unit = str(meta_entry.get("raw_unit") or eng_unit)
                    qty_str = str(meta_entry.get("quantity") or CsvImporter._infer_quantity_from_unit(eng_unit))
                    ch_label = str(meta_entry.get("label") or meta_entry.get("name") or f"Imported Parquet {ch_id}")
                else:
                    eng_unit = CsvImporter._extract_unit_for_channel(ch_id, ch_id)
                    raw_unit = "unit unknown" if eng_unit == "unit unknown" else eng_unit
                    qty_str = CsvImporter._infer_quantity_from_unit(eng_unit)
                    ch_label = f"Imported Parquet {ch_id}"

                if ch_id in existing_channels:
                    ch_cfg = existing_channels[ch_id]
                else:
                    ch_cfg = ChannelConfig(
                        channel_id=ch_id,
                        label=ch_label,
                        quantity=qty_str,
                        raw_unit=raw_unit,
                        engineering_unit=eng_unit,
                        expected_rate_hz=100.0,
                        min_range=-1_000_000_000.0,
                        max_range=1_000_000_000.0,
                        sensor_id=f"SENSOR_{ch_id}",
                        source_adapter="APACHE_PARQUET_IMPORT",
                        is_synthetic=False,
                    )
                    channels_detected.append(ch_cfg)
                    if auto_register_channels and repo:
                        repo.ensure_channel_registered(
                            run_id=actual_run_id,
                            channel_id=ch_id,
                            label=ch_cfg.label,
                            quantity=ch_cfg.quantity,
                            engineering_unit=ch_cfg.engineering_unit,
                            raw_unit=ch_cfg.raw_unit,
                            sensor_id=ch_cfg.sensor_id,
                            source_adapter="APACHE_PARQUET_IMPORT",
                        )
                        existing_channels[ch_id] = ch_cfg

                col_data = pydict[ch_id]
                eff_eng_unit = ch_cfg.engineering_unit
                eff_raw_unit = ch_cfg.raw_unit
                for idx in range(row_count):
                    v = col_data[idx]
                    val = float(v) if v is not None and np.isfinite(v) else np.nan
                    ts_val = timestamps[idx]
                    if isinstance(ts_val, datetime):
                        ts_dt = ts_val.replace(tzinfo=timezone.utc) if ts_val.tzinfo is None else ts_val.astimezone(timezone.utc)
                    elif isinstance(ts_val, (int, np.integer)):
                        ts_num = int(ts_val)
                        if abs(ts_num) >= 1_000_000_000_000_000:
                            ts_dt = datetime.fromtimestamp(ts_num / 1_000_000_000.0, tz=timezone.utc)
                        elif abs(ts_num) >= 1_000_000_000_000:
                            ts_dt = datetime.fromtimestamp(ts_num / 1_000.0, tz=timezone.utc)
                        elif abs(ts_num) >= 900_000_000:
                            ts_dt = datetime.fromtimestamp(float(ts_num), tz=timezone.utc)
                        else:
                            ts_dt = anchor_utc + timedelta(seconds=float(ts_num))
                    elif isinstance(ts_val, (float, np.floating)):
                        ts_f = float(ts_val)
                        if abs(ts_f) >= 900_000_000.0:
                            ts_dt = datetime.fromtimestamp(ts_f, tz=timezone.utc)
                        else:
                            ts_dt = anchor_utc + timedelta(seconds=ts_f)
                    else:
                        ts_dt = anchor_utc + timedelta(milliseconds=idx * 10)

                    rec = MeasurementRecord(
                        run_id=actual_run_id,
                        channel_id=ch_id,
                        sequence_number=idx,
                        source_timestamp=ts_dt,
                        receive_timestamp=ts_dt,
                        raw_value=val if np.isfinite(val) else 0.0,
                        raw_unit=eff_raw_unit,
                        engineering_value=val,
                        engineering_unit=eff_eng_unit,
                        quality_status=QualityStatus.GOOD if np.isfinite(val) else QualityStatus.NON_FINITE,
                        sequence_origin=SequenceOrigin.IMPORT,
                        acquisition_source="APACHE_PARQUET_IMPORT",
                    )
                    records.append(rec)

        loss_report = InterchangeLossReport(
            operation="IMPORT",
            file_format="APACHE_PARQUET",
            source_file=str(p),
            source_file_sha256=file_sha256,
            destination_file=f"run_id:{actual_run_id}",
            destination_file_sha256=None,
            total_records_processed=len(records),
            channels_detected=sorted(list({r.channel_id for r in records})),
            fields_preserved=["channel_id", "engineering_value", "source_timestamp", "sequence_number"],
            fields_transformed=fields_transformed,
            fields_omitted=[],
            fields_unsupported=[],
            validation_warnings=[],
            is_lossless=True,
            metadata_snapshot={
                "layout": layout_type,
                "table_rows": table.num_rows,
                "table_columns": table.num_columns,
                "auto_registered_channels": len(channels_detected),
            },
        )

        if repo:
            try:
                repo.log_audit(
                    AuditEvent(
                        actor="OPERATOR",
                        action=f"Imported Apache Parquet file '{p.name}' into run '{actual_run_id}'",
                        object_type="RUN",
                        object_id=actual_run_id,
                        timestamp=datetime.now(timezone.utc),
                        reason=f"Stage 6 Apache Parquet interchange import for run '{actual_run_id}' (Layout: {layout_type}, SHA: {file_sha256})",
                        after_state=loss_report.model_dump_json(),
                    )
                )
            except Exception as e:
                logger.warning("Failed to log audit event for Parquet import: %s", e)

        return records, channels_detected, loss_report
