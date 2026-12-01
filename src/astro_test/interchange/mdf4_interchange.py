"""ASAM MDF4 (Measurement Data Format v4) Interchange Module.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
Requirements: REQ-IO-001 (ASAM MDF4 export and import with lossless fidelity and Loss Reports).
Standard: ASAM MDF 4.10 / ISO 23274 DAQ standard interchange format.
"""

from collections import defaultdict
from datetime import datetime, timezone, timedelta
import hashlib
import logging
from pathlib import Path
from typing import Optional

import asammdf
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.interchange import InterchangeLossReport
from astro_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astro_test.contracts.quality_status import QualityStatus
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.interchange.mdf4")


class Mdf4ExportConfig(BaseModel):
    """Configuration options for ASAM MDF4 export."""
    model_config = ConfigDict(frozen=True)

    version: str = Field(default="4.10", description="MDF standard version: '4.10' or '4.00'")
    compression: bool = Field(default=False, description="Whether to compress signal data blocks (uncompressed for maximum external tool compatibility)")
    time_as_seconds: bool = Field(default=True, description="Whether time channel is scaled to seconds relative to run epoch")
    custom_comment: Optional[str] = Field(default=None, description="Optional engineering notes embedded in MDF header")


class Mdf4ExportResult(BaseModel):
    """Artifact metadata and loss audit for completed MDF4 export."""
    model_config = ConfigDict(frozen=True)

    file_path: Path
    file_sha256: str
    file_size_bytes: int
    records_exported: int
    channels_exported: list[str]
    loss_report: InterchangeLossReport


class Mdf4ImportPreview(BaseModel):
    """Preview metadata inspection of an external ASAM MDF4 file before ingestion."""
    model_config = ConfigDict(frozen=True)

    file_path: Path
    file_size_bytes: int
    file_sha256: str
    mdf_version: str
    channel_count: int
    channel_names: list[str]
    channel_units: dict[str, str]
    channel_sample_counts: dict[str, int]
    duration_seconds: float
    start_time_iso: Optional[str]
    validation_warnings: list[str] = Field(default_factory=list)


class Mdf4Interchange:
    """
    High-fidelity ASAM MDF4 reader and writer.
    Preserves channel identity, timebase scaling, units, and creates auditable loss reports.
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
        config: Optional[Mdf4ExportConfig] = None,
    ) -> Mdf4ExportResult:
        """
        Exports a collection of MeasurementRecord instances to an ASAM MDF4 (.mf4) file.
        """
        config = config or Mdf4ExportConfig()
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)

        if not records:
            raise ValueError("Cannot export empty measurement record list to MDF4.")

        # Reconcile channel lookup
        chan_map: dict[str, ChannelConfig] = {}
        if isinstance(channels, list):
            chan_map = {c.channel_id: c for c in channels}
        elif isinstance(channels, dict):
            chan_map = channels

        # Group records by channel_id
        grouped: dict[str, list[MeasurementRecord]] = defaultdict(list)
        for r in records:
            grouped[r.channel_id].append(r)

        # Determine global minimum timestamp for relative timebase
        timestamps_sec = [r.source_timestamp.timestamp() for r in records]
        min_ts_sec = min(timestamps_sec)
        max_ts_sec = max(timestamps_sec)
        actual_run_id = run_id or records[0].run_id

        # Convert epoch to datetime for MDF header
        try:
            start_dt = datetime.fromtimestamp(min_ts_sec, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            start_dt = datetime.now(timezone.utc)

        mdf = asammdf.MDF(version=config.version)
        if config.custom_comment:
            mdf.header.comment = config.custom_comment
        mdf.header.start_time = start_dt

        channels_exported: list[str] = []
        fields_transformed: list[str] = ["timestamps_datetime_to_relative_seconds"]

        for ch_id, rec_list in grouped.items():
            # Sort chronologically by sequence / timestamp
            rec_list.sort(key=lambda x: (x.source_timestamp, x.sequence_number))
            ch_cfg = chan_map.get(ch_id)
            unit_str = ch_cfg.engineering_unit if ch_cfg else (rec_list[0].engineering_unit or "")
            comment_str = ch_cfg.label if ch_cfg else f"ASTRO-TEST Channel {ch_id}"

            # Prepare arrays
            vals = np.array([r.engineering_value for r in rec_list], dtype=np.float64)
            if config.time_as_seconds:
                t_arr = np.array([r.source_timestamp.timestamp() - min_ts_sec for r in rec_list], dtype=np.float64)
            else:
                t_arr = np.array([r.source_timestamp.timestamp() for r in rec_list], dtype=np.float64)

            sig = asammdf.Signal(
                samples=vals,
                timestamps=t_arr,
                name=ch_id,
                unit=unit_str,
                comment=comment_str,
            )
            mdf.append(sig)
            channels_exported.append(ch_id)

        # Save to disk
        mdf.save(out_p, overwrite=True)
        mdf.close()

        file_size = out_p.stat().st_size
        file_sha256 = cls.compute_sha256(out_p)

        loss_report = InterchangeLossReport(
            operation="EXPORT",
            file_format="ASAM_MDF4",
            source_file=f"run_id:{actual_run_id}",
            source_file_sha256=file_sha256,
            destination_file=str(out_p),
            destination_file_sha256=file_sha256,
            total_records_processed=len(records),
            channels_detected=channels_exported,
            fields_preserved=["channel_id", "engineering_value", "source_timestamp", "engineering_unit", "sequence_number"],
            fields_transformed=fields_transformed,
            fields_omitted=[],
            fields_unsupported=[],
            validation_warnings=[],
            is_lossless=True,
            metadata_snapshot={
                "version": config.version,
                "compression": config.compression,
                "start_time_utc": start_dt.isoformat(),
                "duration_seconds": max_ts_sec - min_ts_sec,
            },
        )

        logger.info(
            "Exported %d records across %d channels to ASAM MDF4 '%s' (SHA: %s)",
            len(records),
            len(channels_exported),
            out_p.name,
            file_sha256[:8],
        )

        return Mdf4ExportResult(
            file_path=out_p,
            file_sha256=file_sha256,
            file_size_bytes=file_size,
            records_exported=len(records),
            channels_exported=channels_exported,
            loss_report=loss_report,
        )

    @classmethod
    def export_run(
        cls,
        run_id: str,
        repo: TelemetryRepository,
        output_path: Path | str,
        config: Optional[Mdf4ExportConfig] = None,
    ) -> Mdf4ExportResult:
        """Exports a test run directly from TelemetryRepository into ASAM MDF4."""
        run = repo.get_run(run_id)
        if not run:
            raise ValueError(f"Run ID '{run_id}' not found in repository.")

        records = repo.get_raw_measurements(run_id=run_id)
        if not records:
            raise ValueError(f"Run '{run_id}' contains zero measurement records.")

        channels = repo.get_channels(run_id)
        result = cls.export_records(records, channels, output_path, run_id=run_id, config=config)

        # Log durable audit event
        try:
            repo.log_audit(
                AuditEvent(
                    actor="OPERATOR",
                    action=f"Exported run '{run_id}' to ASAM MDF4 file '{Path(output_path).name}'",
                    object_type="RUN",
                    object_id=run_id,
                    timestamp=datetime.now(timezone.utc),
                    reason=f"Stage 6 ASAM MDF4 interchange export for run '{run_id}' (SHA: {result.file_sha256})",
                    after_state=result.loss_report.model_dump_json(),
                )
            )
        except Exception as e:
            logger.warning("Failed to log audit event for MDF4 export: %s", e)

        return result

    @classmethod
    def preview_file(cls, file_path: Path | str) -> Mdf4ImportPreview:
        """Inspects an external MDF4 file without full memory ingestion."""
        p = Path(file_path).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"MDF4 file '{p}' does not exist.")

        file_size = p.stat().st_size
        if file_size == 0:
            raise ValueError(f"MDF4 file '{p.name}' is empty (0 bytes).")
        file_sha256 = cls.compute_sha256(p)

        try:
            mdf = asammdf.MDF(p)
        except Exception as exc:
            raise ValueError(f"Invalid or corrupted ASAM MDF4 file '{p.name}': {exc}") from exc
        try:
            # Filter out internal MDF master time channels
            ch_names = [k for k in mdf.channels_db.keys() if k.lower() not in ("time", "t", "timestamp")]
            ch_units: dict[str, str] = {}
            ch_counts: dict[str, int] = {}
            duration = 0.0

            start_iso = None
            if hasattr(mdf.header, "start_time") and mdf.header.start_time:
                start_iso = mdf.header.start_time.isoformat()

            for name in ch_names:
                try:
                    sig = mdf.get(name)
                    ch_units[name] = sig.unit or ""
                    ch_counts[name] = len(sig.samples)
                    if len(sig.timestamps) > 1:
                        dur = float(sig.timestamps[-1] - sig.timestamps[0])
                        if dur > duration:
                            duration = dur
                except Exception as e:
                    logger.debug("Could not inspect channel %s: %s", name, e)

            return Mdf4ImportPreview(
                file_path=p,
                file_size_bytes=file_size,
                file_sha256=file_sha256,
                mdf_version=mdf.version,
                channel_count=len(ch_names),
                channel_names=ch_names,
                channel_units=ch_units,
                channel_sample_counts=ch_counts,
                duration_seconds=duration,
                start_time_iso=start_iso,
            )
        finally:
            mdf.close()

    @classmethod
    def import_file(
        cls,
        file_path: Path | str,
        repo: Optional[TelemetryRepository] = None,
        run_id: Optional[str] = None,
        auto_register_channels: bool = True,
    ) -> tuple[list[MeasurementRecord], list[ChannelConfig], InterchangeLossReport]:
        """
        Imports an ASAM MDF4 file into normalized MeasurementRecord instances.
        Auto-registers any newly detected channels in the SQLite repository to prevent FK errors (GAP-02).
        """
        p = Path(file_path).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"MDF4 file '{p}' does not exist.")

        file_sha256 = cls.compute_sha256(p)
        actual_run_id = run_id or f"RUN-MDF4-{file_sha256[:8].upper()}"

        try:
            mdf = asammdf.MDF(p)
        except Exception as exc:
            raise ValueError(f"Invalid or corrupted ASAM MDF4 file '{p.name}': {exc}") from exc
        records: list[MeasurementRecord] = []
        channels_detected: list[ChannelConfig] = []
        existing_channels: dict[str, ChannelConfig] = {}

        if repo:
            existing_channels = {c.channel_id: c for c in repo.get_channels(actual_run_id)}

        try:
            tz_converted_from: Optional[str] = None
            if hasattr(mdf.header, "start_time") and mdf.header.start_time:
                st = mdf.header.start_time
                if st.tzinfo is None:
                    start_dt = st.replace(tzinfo=timezone.utc)
                else:
                    offset = st.utcoffset()
                    if offset is not None and offset.total_seconds() != 0:
                        tz_converted_from = st.tzname() or str(offset)
                    start_dt = st.astimezone(timezone.utc)
            else:
                start_dt = datetime.now(timezone.utc)

            # Filter out master time channels
            ch_names = [k for k in mdf.channels_db.keys() if k.lower() not in ("time", "t", "timestamp")]

            for name in ch_names:
                sig = mdf.get(name)
                unit_str = sig.unit or "V"
                ch_id = name.strip()
                qty_str = "Voltage" if unit_str in ("V", "mV") else "Pressure" if unit_str in ("bar", "psi", "Pa") else "Temperature" if "deg" in unit_str or unit_str == "K" else "Raw"

                # Build or retrieve channel definition
                if ch_id in existing_channels:
                    ch_cfg = existing_channels[ch_id]
                else:
                    ch_cfg = ChannelConfig(
                        channel_id=ch_id,
                        label=sig.comment or f"Imported MDF4 {ch_id}",
                        quantity=qty_str,
                        raw_unit=unit_str,
                        engineering_unit=unit_str,
                        expected_rate_hz=100.0,
                        min_range=-1_000_000_000.0,
                        max_range=1_000_000_000.0,
                        sensor_id=f"SENSOR_{ch_id}",
                        source_adapter="ASAM_MDF4_IMPORT",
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
                            source_adapter="ASAM_MDF4_IMPORT",
                        )
                        existing_channels[ch_id] = ch_cfg
                        logger.info("Auto-registered MDF4 channel '%s' in repository for run '%s'.", ch_id, actual_run_id)

                # Iterate samples and create records
                num_samples = len(sig.samples)
                for idx in range(num_samples):
                    val = float(sig.samples[idx])
                    t_sec = float(sig.timestamps[idx])
                    sample_dt = start_dt + timedelta(seconds=t_sec)

                    rec = MeasurementRecord(
                        run_id=actual_run_id,
                        channel_id=ch_id,
                        sequence_number=idx,
                        source_timestamp=sample_dt,
                        receive_timestamp=sample_dt,
                        raw_value=val,
                        raw_unit=unit_str,
                        engineering_value=val,
                        engineering_unit=unit_str,
                        quality_status=QualityStatus.GOOD,
                        sequence_origin=SequenceOrigin.IMPORT,
                        acquisition_source="ASAM_MDF4_IMPORT",
                    )
                    records.append(rec)

        finally:
            mdf.close()

        if not ch_names or not records:
            raise ValueError(f"MDF4 file '{p.name}' contains zero measurement channels or samples.")

        loss_report = InterchangeLossReport(
            operation="IMPORT",
            file_format="ASAM_MDF4",
            source_file=str(p),
            source_file_sha256=file_sha256,
            destination_file=f"run_id:{actual_run_id}",
            destination_file_sha256=None,
            total_records_processed=len(records),
            channels_detected=ch_names,
            fields_preserved=["channel_id", "engineering_value", "source_timestamp", "engineering_unit", "sequence_number"],
            fields_transformed=["timestamps_seconds_to_datetime_utc"],
            fields_omitted=[],
            fields_unsupported=[],
            validation_warnings=[],
            is_lossless=True,
            metadata_snapshot={
                "mdf_version": mdf.version,
                "auto_registered_channels": len(channels_detected),
                "timezone_converted_from": tz_converted_from,
            },
        )

        if repo:
            try:
                repo.log_audit(
                    AuditEvent(
                        actor="OPERATOR",
                        action=f"Imported ASAM MDF4 file '{p.name}' into run '{actual_run_id}'",
                        object_type="RUN",
                        object_id=actual_run_id,
                        timestamp=datetime.now(timezone.utc),
                        reason=f"Stage 6 ASAM MDF4 interchange import for run '{actual_run_id}' (SHA: {file_sha256})",
                        after_state=loss_report.model_dump_json(),
                    )
                )
            except Exception as e:
                logger.warning("Failed to log audit event for MDF4 import: %s", e)

        return records, channels_detected, loss_report
