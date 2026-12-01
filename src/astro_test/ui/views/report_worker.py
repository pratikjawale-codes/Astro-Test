"""Background worker thread for non-blocking report generation and export (Stage 8).

Implements NFR-003 (UI Responsiveness): executes PDF generation and CSV bundle exports
on a dedicated QThread so the PySide6 UI thread never blocks during rendering, disk I/O, or SQLite queries.
"""

import logging
from pathlib import Path
from PySide6.QtCore import QThread, Signal

from astro_test.contracts.interchange import InterchangeFormat
from astro_test.contracts.report import ReportConfig, ReportManifest
from astro_test.reporting.csv_exporter import CSVBundleExporter
from astro_test.reporting.interchange_service import FileInterchangeService
from astro_test.reporting.pdf_generator import PDFReportGenerator
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.ui.report_worker")


class ReportWorker(QThread):
    """
    Dedicated QThread worker for compiling PDF reports and exporting CSV bundles.
    """
    progress_updated = Signal(int, str)
    report_generated = Signal(ReportManifest)
    error_occurred = Signal(str)

    def __init__(
        self,
        repository: TelemetryRepository,
        config: ReportConfig,
        task_type: str = "PDF",  # "PDF" or "CSV"
        signing_private_key_hex: str | None = None,
        signer_name: str | None = None,
        signer_role: str | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.repository = repository
        self.config = config
        self.task_type = task_type.upper()
        self.signing_private_key_hex = signing_private_key_hex
        self.signer_name = signer_name
        self.signer_role = signer_role

    def run(self) -> None:
        """Executes the export task in the background thread."""
        try:
            self.progress_updated.emit(15, f"Initializing {self.task_type} export pipeline...")

            if self.task_type == "PDF":
                self.progress_updated.emit(30, "Querying telemetry time-series, channel snapshot, and events...")
                generator = PDFReportGenerator(self.repository)

                self.progress_updated.emit(60, "Rendering publication-quality charts and ReportLab tables...")
                manifest = generator.generate_report(
                    self.config.run_id,
                    self.config,
                    signing_private_key_hex=self.signing_private_key_hex,
                    signer_name=self.signer_name,
                    signer_role=self.signer_role,
                )

                self.progress_updated.emit(95, "Hashing artifact and committing immutable audit entry...")
            elif self.task_type == "CSV":
                self.progress_updated.emit(30, "Extracting measurements, channels, derived records, and events...")
                exporter = CSVBundleExporter(self.repository)

                self.progress_updated.emit(70, "Formatting CSV datasets and packaging bundle archive...")
                manifest = exporter.export_bundle(self.config.run_id, self.config)

                self.progress_updated.emit(95, "Computing SHA-256 manifest and recording audit entry...")
            elif self.task_type in ("MDF4", "ASAM_MDF4"):
                self.progress_updated.emit(30, "Extracting telemetry and channels for ASAM MDF4 conversion...")
                service = FileInterchangeService(self.repository)
                out_dir = self.config.output_path or Path("exports") / self.config.run_id
                _, _, manifest = service.export_run_to_format(
                    run_id=self.config.run_id,
                    target_format=InterchangeFormat.ASAM_MDF4,
                    output_dir=out_dir,
                    operator=self.config.operator,
                )
                self.progress_updated.emit(95, "Committing ASAM MDF4 audit manifest...")
            elif self.task_type in ("PARQUET", "APACHE_PARQUET"):
                self.progress_updated.emit(30, "Extracting telemetry and channels for Apache Parquet conversion...")
                service = FileInterchangeService(self.repository)
                out_dir = self.config.output_path or Path("exports") / self.config.run_id
                _, _, manifest = service.export_run_to_format(
                    run_id=self.config.run_id,
                    target_format=InterchangeFormat.APACHE_PARQUET,
                    output_dir=out_dir,
                    operator=self.config.operator,
                )
                self.progress_updated.emit(95, "Committing Apache Parquet audit manifest...")
            else:
                raise ValueError(f"Unsupported report task type: '{self.task_type}'")

            self.progress_updated.emit(100, f"{self.task_type} artifact successfully created.")
            self.report_generated.emit(manifest)

        except Exception as exc:
            logger.exception("Report worker failed for run '%s'", self.config.run_id)
            self.error_occurred.emit(str(exc))
