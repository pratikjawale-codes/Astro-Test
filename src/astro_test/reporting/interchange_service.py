"""Unified file interchange service integrating CSV, ASAM MDF4, and Apache Parquet.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 13.1 & 13.2).
Requirements: REQ-IO-001 (File Interchange & Portability).
"""

from datetime import datetime, timezone
import logging
from pathlib import Path

from astro_test.contracts.interchange import (
    InterchangeFormat,
    InterchangeLossReport,
)
from astro_test.contracts.report import ReportManifest, ReportTemplateType
from astro_test.interchange.mdf4_interchange import Mdf4ExportConfig, Mdf4Interchange
from astro_test.interchange.parquet_interchange import ParquetExportConfig, ParquetInterchange, ParquetLayout
from astro_test.reporting.csv_exporter import CSVBundleExporter
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.reporting.interchange_service")


class FileInterchangeService:
    """
    Unified high-level facade for DAQ measurement export and import.
    Integrates ASAM MDF4 (.mf4), Apache Parquet (.parquet), and CSV bundles
    with cryptographic SHA-256 integrity and persistent ReportManifest tracking.
    """

    def __init__(self, repository: TelemetryRepository) -> None:
        self.repository = repository
        self.csv_exporter = CSVBundleExporter(repository)

    def export_run_to_format(
        self,
        run_id: str,
        target_format: InterchangeFormat | str,
        output_dir: Path | str,
        operator: str = "Test Operator",
        parquet_layout: ParquetLayout = ParquetLayout.TALL,
    ) -> tuple[Path, InterchangeLossReport, ReportManifest]:
        """
        Exports a test run to the specified interchange format, records durable
        provenance in SQLite, and returns (output_path, loss_report, manifest).
        """
        out_dir = Path(output_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        fmt_str = target_format.value if isinstance(target_format, InterchangeFormat) else str(target_format).upper()
        run = self.repository.get_run(run_id)
        if not run:
            raise ValueError(f"Run '{run_id}' not found in repository.")

        records = self.repository.get_raw_measurements(run_id=run_id)
        if not records:
            raise ValueError(f"Run '{run_id}' contains zero measurement records.")

        ch_ids = sorted(list({r.channel_id for r in records}))

        if fmt_str in ("ASAM_MDF4", "MDF4", "MF4"):
            out_file = out_dir / f"{run_id}_measurements.mf4"
            cfg = Mdf4ExportConfig()
            res = Mdf4Interchange.export_run(run_id, self.repository, out_file, config=cfg)
            loss_report = res.loss_report
            file_path = res.file_path
            sha256_hash = res.file_sha256
            file_size = res.file_size_bytes
            artifact_type = "ASAM_MDF4"

        elif fmt_str in ("APACHE_PARQUET", "PARQUET"):
            out_file = out_dir / f"{run_id}_measurements.parquet"
            p_cfg = ParquetExportConfig(layout=parquet_layout)
            p_res = ParquetInterchange.export_run(run_id, self.repository, out_file, config=p_cfg)
            loss_report = p_res.loss_report
            file_path = p_res.file_path
            sha256_hash = p_res.file_sha256
            file_size = p_res.file_size_bytes
            artifact_type = "APACHE_PARQUET"

        elif fmt_str in ("CSV", "CSV_BUNDLE"):
            csv_path, csv_manifest = self.csv_exporter.export_bundle(
                run_id=run_id,
                output_dir=out_dir,
                operator=operator,
            )
            file_path = csv_path
            sha256_hash = csv_manifest.sha256_checksum
            file_size = csv_manifest.file_size_bytes
            loss_report = InterchangeLossReport(
                operation="EXPORT",
                file_format="CSV_BUNDLE",
                source_file=f"run_id:{run_id}",
                source_file_sha256=sha256_hash,
                destination_file=str(file_path),
                destination_file_sha256=sha256_hash,
                total_records_processed=len(records),
                channels_detected=ch_ids,
                fields_preserved=["channel_id", "engineering_value", "source_timestamp", "unit", "sequence_number"],
                fields_transformed=[],
                fields_omitted=[],
                fields_unsupported=[],
                is_lossless=True,
            )
            return file_path, loss_report, csv_manifest

        else:
            raise ValueError(f"Unsupported interchange format '{target_format}'. Supported: ASAM_MDF4, APACHE_PARQUET, CSV.")

        # Construct and persist durable ReportManifest
        manifest = ReportManifest(
            run_id=run_id,
            run_ids=[run_id],
            template_type=ReportTemplateType.DETAILED_ENGINEERING,
            template_version="2.0.0",
            file_path=str(file_path),
            file_type=artifact_type,
            file_size_bytes=file_size,
            sha256_checksum=sha256_hash,
            generated_timestamp=datetime.now(timezone.utc),
            operator=operator,
            software_version="0.1.0",
            schema_version="2.0.0",
            total_records=len(records),
            raw_row_count=len(records),
            derived_row_count=0,
            channels=ch_ids,
            is_synthetic=True,
        )

        self.repository.save_report_manifest(manifest)
        return file_path, loss_report, manifest

    def export_python_matlab_bundle(
        self,
        run_id: str,
        output_dir: Path | str,
        actor: str = "Engineer",
    ) -> tuple[Path, Path]:
        """
        Exports a Python/MATLAB-ready post-test data reduction bundle:
        1. <run_id>_telemetry.parquet (columnar telemetry for pandas.read_parquet / MATLAB parquetread)
        2. <run_id>_metadata.json (run config, channel units/rates, SHA-256 checksum)
        """
        import json

        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        parquet_path = out_dir / f"{run_id}_telemetry.parquet"
        meta_path = out_dir / f"{run_id}_metadata.json"

        pq_file, loss_report, manifest = self.export_run_to_parquet(
            run_id=run_id,
            output_path=parquet_path,
            actor=actor,
        )
        run = self.repository.get_run(run_id)
        channels = self.repository.get_channels(run_id)
        metadata = {
            "run_id": run_id,
            "run_name": run.name if run else run_id,
            "parquet_file": pq_file.name,
            "parquet_sha256": manifest.artifacts[0].sha256 if manifest.artifacts else "",
            "total_records": loss_report.total_records_processed,
            "channels": [
                {
                    "channel_id": ch.channel_id,
                    "label": ch.label,
                    "engineering_unit": ch.engineering_unit,
                    "expected_rate_hz": ch.expected_rate_hz,
                    "sensor_id": ch.sensor_id,
                }
                for ch in channels
            ],
        }
        meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        return pq_file, meta_path
