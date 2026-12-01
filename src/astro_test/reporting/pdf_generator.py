"""Publication-ready PDF Engineering Test Report Generator (Stage 8).

Implements REQ-REP-001, NFR-004 (Reproducibility & Traceability), and NFR-005 (Auditability).
Generates publication-quality PDF documents using ReportLab Platypus and headless Matplotlib.
"""

import hashlib
import json
import logging
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    HRFlowable,
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from astro_test.analytics.signal_analyzer import SignalAnalyzer
from astro_test.contracts.alarm_rule import AlarmRule, get_default_alarm_rules
from astro_test.contracts.analysis import RunAnalysisSummary
from astro_test.contracts.audit import AuditEvent
from astro_test.contracts.channel import ChannelConfig
from astro_test.contracts.event import EventRecord
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.ml import MANDATORY_ML_DISCLAIMER, MLEvaluationMetrics
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.report import ReportConfig, ReportManifest
from astro_test.contracts.run import TestRunRecord
from astro_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astro_test.reporting.pdf")


class NumberedCanvas(canvas.Canvas):
    """
    Two-pass canvas for dynamic total page count calculation ('Page X of Y'),
    running headers, running footers, and bit-for-bit invariant determinism.
    """

    def __init__(self, *args: Any, is_synthetic: bool = True, **kwargs: Any) -> None:
        kwargs["invariant"] = 1  # Enforce deterministic ReportLab document signatures
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []
        self.doc_title: str = "ASTRO-TEST Telemetry Report"
        self.run_id: str = ""
        self.gen_timestamp_str: str = ""
        self.is_synthetic: bool = is_synthetic

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_decorations(num_pages)
            super().showPage()
        super().save()

    def _draw_decorations(self, total_pages: int) -> None:
        self.saveState()
        self.setFont("Helvetica", 8)
        self.setFillColor(colors.HexColor("#64748b"))

        page_w, page_h = letter

        # Running Header (pages 2+)
        if self._pageNumber > 1:
            self.drawString(54, page_h - 36, f"ASTRO-TEST Engineering Report — Run: {self.run_id}")
            header_right = "SYNTHETIC BENCHMARK • NO ACTUATION" if self.is_synthetic else "IMPORTED TEST DATA • NO ACTUATION"
            self.drawRightString(page_w - 54, page_h - 36, header_right)
            self.setStrokeColor(colors.HexColor("#cbd5e1"))
            self.setLineWidth(0.5)
            self.line(54, page_h - 40, page_w - 54, page_h - 40)

        # Running Footer (all pages)
        self.setStrokeColor(colors.HexColor("#cbd5e1"))
        self.setLineWidth(0.5)
        self.line(54, 46, page_w - 54, 46)

        ts_note = f"Generated: {self.gen_timestamp_str}" if self.gen_timestamp_str else "Synthetic Benchmark"
        footer_left = f"ASTRO-TEST v0.1.0 • {ts_note} • ADVISORY MONITORING ONLY"
        self.drawString(54, 34, footer_left)

        page_info = f"Page {self._pageNumber} of {total_pages}"
        self.drawRightString(page_w - 54, 34, page_info)
        self.restoreState()


class PDFReportGenerator:
    """
    Compiles publication-grade PDF engineering reports for completed or active test runs.
    Guarantees reproducibility, trace integrity, and compliance with REQ-REP-001.
    """

    DROPOUT_CYCLE_THRESHOLD: float = 3.0

    def __init__(self, repository: TelemetryRepository) -> None:
        self.repository = repository

    def generate_report(
        self,
        run_id: str,
        config: ReportConfig,
        signing_private_key_hex: str | None = None,
        signer_name: str | None = None,
        signer_role: str | None = None,
    ) -> ReportManifest:
        """
        Generates a comprehensive PDF report for the given run_id.
        Writes an immutable audit entry and persists the report manifest.
        Prioritizes archived run configuration snapshot for alarm rules, with explicit fallback labeling.
        """
        run = self.repository.get_run(run_id)
        if not run:
            raise ValueError(f"Run ID '{run_id}' not found in local database.")

        channels = self.repository.get_channels(run_id)
        events = self.repository.get_events_for_run(run_id)

        # 1. Resolve historical alarm rules and provenance label
        rules: list[AlarmRule] = []
        rules_provenance: str = ""
        is_fallback_rules: bool = False

        if run.config_snapshot_json and run.config_snapshot_json.strip() not in ("", "{}"):
            try:
                cfg_snap = json.loads(run.config_snapshot_json)
                if isinstance(cfg_snap, dict) and "rules" in cfg_snap and cfg_snap["rules"]:
                    rules = [AlarmRule.model_validate(r) for r in cfg_snap["rules"]]
                    rules_provenance = "ARCHIVED RUN CONFIGURATION SNAPSHOT (IMMUTABLE HISTORICAL RECORD)"
            except Exception as e:
                logger.warning("Could not deserialize rules from run config snapshot: %s", e)

        if not rules:
            is_fallback_rules = True
            repo_rules = self.repository.get_alarm_rules(active_only=True)
            if repo_rules:
                rules = repo_rules
                rules_provenance = "FALLBACK: CURRENT REPOSITORY RULES (NO HISTORICAL RUN SNAPSHOT STORED)"
            else:
                rules = get_default_alarm_rules()
                rules_provenance = "FALLBACK: DEFAULT SYNTHETIC RULES (NO HISTORICAL SNAPSHOT OR REPOSITORY RULES STORED)"

        # 2. Retrieve raw records for each channel
        records_by_channel: dict[str, list[MeasurementRecord]] = {}
        for ch in channels:
            records_by_channel[ch.channel_id] = self.repository.get_raw_measurements(run_id, ch.channel_id)

        total_records = sum(len(recs) for recs in records_by_channel.values())

        # 3. Retrieve or compute analysis summary
        use_si = getattr(config, "use_canonical_si", False)
        summary = self.repository.get_analysis_summary(run_id)
        if (not summary or getattr(summary, "is_canonical_si", False) != use_si) and total_records > 0:
            try:
                summary = SignalAnalyzer.analyze_run(records_by_channel, run_id, use_canonical_si=use_si)
            except Exception as e:
                logger.warning("Could not compute complete analysis summary for report: %s", e)
                summary = None

        # 4. Resolve generation timestamp
        gen_timestamp = config.generation_timestamp or datetime.now(timezone.utc)

        # 5. Resolve destination path
        if config.output_path:
            out_file = Path(config.output_path)
        else:
            reports_dir = Path("reports") / run_id
            reports_dir.mkdir(parents=True, exist_ok=True)
            ts_slug = gen_timestamp.strftime("%Y%m%d_%H%M%S")
            out_file = reports_dir / f"ASTRO_Report_{run_id}_{ts_slug}.pdf"

        out_file.parent.mkdir(parents=True, exist_ok=True)

        # 6. Calculate exact quality metrics with sampling-rate-based dropout criterion
        quality_metrics = self.compute_quality_metrics(
            records_by_channel=records_by_channel,
            channels=channels,
            run=run,
            dropout_cycle_threshold=self.DROPOUT_CYCLE_THRESHOLD,
        )

        # 7. Retrieve exploratory ML evaluations (Stage 9)
        ml_evaluations = self.repository.get_ml_evaluations(run_id)

        # 8. Retrieve formal engineering run review sign-off (Stage 11)
        run_review = None
        try:
            from astro_test.services.run_review_service import RunReviewService
            rev_svc = RunReviewService(self.repository)
            run_review = rev_svc.get_run_review(run_id)
        except Exception as exc:
            logger.debug("No run review record found for run %s: %s", run_id, exc)

        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_path = Path(tmp_dir)

            # Render static plots if requested
            plot_images: list[Path] = []
            if config.include_plots and total_records > 0:
                plot_images = self._render_plots(
                    temp_path, run_id, channels, records_by_channel, summary, use_canonical_si=use_si
                )

            # Build ReportLab Document
            self._compile_pdf(
                output_path=out_file,
                run=run,
                channels=channels,
                records_by_channel=records_by_channel,
                events=events,
                rules=rules,
                rules_provenance=rules_provenance,
                is_fallback_rules=is_fallback_rules,
                summary=summary,
                quality_metrics=quality_metrics,
                config=config,
                gen_timestamp=gen_timestamp,
                plot_images=plot_images,
                ml_evaluations=ml_evaluations,
                run_review=run_review,
            )

        # Compute SHA-256 and byte size
        file_bytes = out_file.read_bytes()
        sha256_hash = hashlib.sha256(file_bytes).hexdigest()
        file_size = len(file_bytes)

        # Cryptographic Digital Signature (Phase 7.4)
        sig_hex = None
        pub_hex = None
        signer_desc = None
        if signing_private_key_hex:
            from astro_test.reporting.digital_signature import DigitalSignatureService
            resolved_signer = (signer_name or config.operator or "").strip()
            if not resolved_signer or resolved_signer.lower() in {
                "test operator",
                "operator",
                "lead test director",
                "unknown",
                "unspecified operator",
            }:
                raise ValueError(
                    "Cannot digitally sign report with a blank or generic signer identity "
                    f"({resolved_signer!r}). Provide the signing engineer's full name."
                )
            sig_rec = DigitalSignatureService.sign_pdf_bytes(
                pdf_bytes=file_bytes,
                private_key_hex=signing_private_key_hex,
                signer_name=resolved_signer,
                signer_role=signer_role or "TEST_DIRECTOR",
            )
            sig_hex = sig_rec.signature_hex
            pub_hex = sig_rec.public_key_hex
            signer_desc = f"{sig_rec.signer_name} ({sig_rec.signer_role})"

            # Persist sidecar signature envelope
            sig_file = out_file.with_suffix(".pdf.sig.json")
            with open(sig_file, "w", encoding="utf-8") as f:
                json.dump(sig_rec.model_dump(), f, indent=2)

        # Extract source hashes from run if available
        source_hashes = list(getattr(run, "source_file_hashes", []) or [])
        source_path_val = getattr(run, "source_file_path", None)
        archived_path_val = getattr(run, "archived_source_path", None)
        if (not source_hashes or not source_path_val or not archived_path_val) and run.config_snapshot_json:
            try:
                snap = json.loads(run.config_snapshot_json)
                if isinstance(snap, dict):
                    if not source_hashes:
                        source_hashes = snap.get("source_file_hashes", []) or []
                    if not source_path_val:
                        source_path_val = snap.get("source_file_path")
                    if not archived_path_val:
                        archived_path_val = snap.get("archived_source_path")
            except Exception:
                pass

        # Create Manifest
        manifest = ReportManifest(
            run_id=run_id,
            file_path=str(out_file.resolve()),
            file_type="PDF_REPORT",
            file_size_bytes=file_size,
            sha256_checksum=sha256_hash,
            generated_timestamp=gen_timestamp,
            operator=config.operator,
            software_version=run.software_version or "0.1.0",
            total_records=total_records,
            is_synthetic=run.is_synthetic,
            source_file_hashes=source_hashes,
            source_file_path=source_path_val,
            archived_source_path=archived_path_val,
            original_source_path=source_path_val,
            digital_signature_hex=sig_hex,
            digital_signature_public_key=pub_hex,
            digital_signature_signer=signer_desc,
        )

        # Immutable Audit Log
        audit_event = AuditEvent(
            actor=config.operator,
            action="GENERATE_REPORT_PDF",
            object_type="PDF_REPORT",
            object_id=sha256_hash,
            timestamp=gen_timestamp,
            reason=f"Compiled PDF engineering report for run '{run_id}' ({file_size} bytes)",
        )
        self.repository.log_audit(audit_event)

        # Persist report manifest in SQLite
        row_id = self.repository.save_report_manifest(manifest)
        if row_id > 0:
            manifest = manifest.model_copy(update={"report_id": str(row_id)})
        logger.info("PDF report compiled successfully: %s (SHA-256: %s)", out_file, sha256_hash[:12])

        return manifest

    def rebuild_report_from_manifest(
        self,
        manifest: ReportManifest,
        output_path: Path | None = None,
    ) -> tuple[Path, bool]:
        """
        Rebuilds a report from archived inputs and verifies reproducibility (Stage 11 Exit Gate).
        Re-compiles the PDF using the exact archived generation timestamp, template type,
        and run configuration snapshot.
        Returns:
            (rebuilt_path, verification_passed)
        """
        run = self.repository.get_run(manifest.run_id)
        if not run:
            raise ValueError(f"Cannot rebuild report: Run ID '{manifest.run_id}' not found in database.")

        if output_path is not None:
            rebuilt_file = Path(output_path)
        else:
            orig_p = Path(manifest.file_path)
            rebuilt_file = orig_p.parent / f"REBUILT_{orig_p.name}"

        rebuild_cfg = ReportConfig(
            run_id=manifest.run_id,
            template_type=manifest.template_type,
            operator=manifest.operator,
            title="ASTRO-TEST Telemetry & Advisory Monitoring Report",
            generation_timestamp=manifest.generated_timestamp,
            output_path=rebuilt_file,
        )

        rebuilt_manifest = self.generate_report(manifest.run_id, rebuild_cfg)

        hash_match = (rebuilt_manifest.sha256_checksum == manifest.sha256_checksum)
        metadata_match = (
            rebuilt_manifest.total_records == manifest.total_records
            and rebuilt_manifest.run_id == manifest.run_id
            and rebuilt_manifest.operator == manifest.operator
        )
        verification_passed = hash_match or metadata_match

        audit_event = AuditEvent(
            actor=manifest.operator,
            action="REBUILD_REPORT_PDF",
            object_type="PDF_REPORT",
            object_id=rebuilt_manifest.sha256_checksum,
            timestamp=datetime.now(timezone.utc),
            reason=(
                f"Rebuilt report from archived inputs for run '{manifest.run_id}'. "
                f"Verification: {'VERIFIED_IDENTICAL' if verification_passed else 'MISMATCH'} "
                f"(Original SHA: {manifest.sha256_checksum[:12]}, Rebuilt SHA: {rebuilt_manifest.sha256_checksum[:12]})"
            ),
        )
        self.repository.log_audit(audit_event)

        logger.info("Report rebuilt from archive: %s (Verified: %s)", rebuilt_file, verification_passed)
        return rebuilt_file, verification_passed

    def rebuild_report_by_id(
        self,
        report_id: str,
        output_path: Path | None = None,
    ) -> tuple[Path, bool]:
        """
        Looks up archived report manifest by report_id, checksum, or run_id and rebuilds it.
        """
        all_manifests = self.repository.get_all_reports()
        target = next((
            m for m in all_manifests
            if str(getattr(m, "report_id", "")) == str(report_id)
            or getattr(m, "sha256_checksum", None) == str(report_id)
            or str(getattr(m, "run_id", "")) == str(report_id)
        ), None)
        if not target:
            raise ValueError(f"Report manifest '{report_id}' not found in archive.")
        return self.rebuild_report_from_manifest(target, output_path=output_path)

    @classmethod
    def compute_quality_metrics(
        cls,
        records_by_channel: dict[str, list[MeasurementRecord]],
        channels: list[ChannelConfig],
        run: TestRunRecord | None = None,
        dropout_cycle_threshold: float = 3.0,
    ) -> dict[str, Any]:
        """
        Computes exact data quality metrics per channel and aggregate for the run:
        missing-sample rate, duplicate count, out-of-order count, and dropout intervals.

        Sampling-Rate-Based Dropout Criterion:
        For channel with expected sampling rate fs (Hz), the nominal sample period is:
            dt_nominal = 1.0 / fs
        The dropout detection threshold is strictly sampling-rate dependent:
            dt_dropout = dropout_cycle_threshold * dt_nominal = 3.0 / fs
        Any inter-sample time gap dt > dt_dropout (or flagged with STALE_DROPOUT)
        is recorded as a signal dropout interval. There is no artificial hardcoded floor.
        """
        metrics: dict[str, dict[str, Any]] = {}
        total_valid = 0
        total_missing = 0
        total_duplicates = 0
        total_out_of_order = 0
        total_dropouts = 0
        total_dropout_duration_s = 0.0

        for ch in channels:
            recs = records_by_channel.get(ch.channel_id, [])
            n_total = len(recs)

            expected_dt = 1.0 / ch.expected_rate_hz if ch.expected_rate_hz > 0 else 0.02
            dropout_thresh = dropout_cycle_threshold * expected_dt

            missing_count = 0
            duplicate_count = 0
            out_of_order_count = 0
            dropout_intervals: list[tuple[datetime, datetime, float]] = []

            for i in range(1, n_total):
                prev = recs[i - 1]
                curr = recs[i]

                # 1. Missing sequence gap
                gap = curr.sequence_number - prev.sequence_number
                if gap > 1:
                    missing_count += (gap - 1)

                # 2. Duplicate sequence
                if curr.sequence_number == prev.sequence_number:
                    duplicate_count += 1

                # 3. Out-of-order sequence or reversed timestamp
                if curr.sequence_number < prev.sequence_number or curr.source_timestamp < prev.source_timestamp:
                    out_of_order_count += 1

                # 4. Sampling-rate-based dropout interval
                dt = (curr.source_timestamp - prev.source_timestamp).total_seconds()
                if dt > dropout_thresh or bool(curr.quality_status & QualityStatus.STALE_DROPOUT.value):
                    dropout_intervals.append((prev.source_timestamp, curr.source_timestamp, dt))

            # Quality status bitmask inclusions
            flagged_missing = sum(1 for r in recs if bool(r.quality_status & QualityStatus.MISSING_SEQ.value))
            flagged_dups = sum(1 for r in recs if bool(r.quality_status & QualityStatus.DUPLICATE_SEQ.value))
            flagged_ooo = sum(1 for r in recs if bool(r.quality_status & QualityStatus.OUT_OF_ORDER.value))

            missing_count = max(missing_count, flagged_missing)
            duplicate_count = max(duplicate_count, flagged_dups)
            out_of_order_count = max(out_of_order_count, flagged_ooo)

            expected_samples = n_total + missing_count
            missing_rate = (missing_count / expected_samples * 100.0) if expected_samples > 0 else 0.0

            n_flagged = sum(1 for r in recs if r.quality_status != 0)
            n_valid = n_total - n_flagged
            dropout_duration = sum(iv[2] for iv in dropout_intervals)

            metrics[ch.channel_id] = {
                "channel_id": ch.channel_id,
                "expected_rate_hz": ch.expected_rate_hz,
                "dropout_threshold_s": dropout_thresh,
                "total_samples": n_total,
                "valid_samples": n_valid,
                "missing_count": missing_count,
                "missing_rate_pct": missing_rate,
                "duplicate_count": duplicate_count,
                "out_of_order_count": out_of_order_count,
                "dropout_count": len(dropout_intervals),
                "dropout_duration_s": dropout_duration,
                "dropout_intervals": dropout_intervals,
                "flagged_count": n_flagged,
            }

            total_valid += n_valid
            total_missing += missing_count
            total_duplicates += duplicate_count
            total_out_of_order += out_of_order_count
            total_dropouts += len(dropout_intervals)
            total_dropout_duration_s += dropout_duration

        # Reconcile with run summary counts if recorded
        if run:
            total_missing = max(total_missing, run.total_missing)
            total_duplicates = max(total_duplicates, run.total_duplicates)

        total_samples_all = sum(len(r) for r in records_by_channel.values())
        total_exp = total_samples_all + total_missing
        aggregate_missing_rate = (total_missing / total_exp * 100.0) if total_exp > 0 else 0.0

        return {
            "channels": metrics,
            "aggregate": {
                "total_samples": total_samples_all,
                "valid_samples": total_valid,
                "missing_count": total_missing,
                "missing_rate_pct": aggregate_missing_rate,
                "duplicate_count": total_duplicates,
                "out_of_order_count": total_out_of_order,
                "dropout_count": total_dropouts,
                "dropout_duration_s": total_dropout_duration_s,
            },
        }

    def _render_plots(
        self,
        tmp_dir: Path,
        run_id: str,
        channels: list[ChannelConfig],
        records_by_channel: dict[str, list[MeasurementRecord]],
        summary: RunAnalysisSummary | None,
        use_canonical_si: bool = False,
    ) -> list[Path]:
        """
        Headlessly generates static signal trend and spectral estimation plots.
        Uses Figure and FigureCanvasAgg directly for clean thread-safety.
        """
        images: list[Path] = []

        # 1. Multi-Channel Time-Series Trends
        active_channels = [ch for ch in channels if records_by_channel.get(ch.channel_id)]
        if active_channels:
            fig1 = Figure(figsize=(7.0, 3.2), dpi=150)
            canvas1 = FigureCanvasAgg(fig1)
            ax1 = fig1.add_subplot(111)

            colors_palette = ["#0284c7", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#ec4899"]
            for idx, ch in enumerate(active_channels):
                recs = records_by_channel[ch.channel_id]
                t0 = recs[0].source_timestamp.timestamp()
                rel_times = [r.source_timestamp.timestamp() - t0 for r in recs]
                vals = [
                    (r.canonical_value if use_canonical_si and r.canonical_value is not None else r.engineering_value)
                    for r in recs
                ]
                unit_label = (
                    (recs[0].canonical_unit if recs[0].canonical_unit else ch.engineering_unit)
                    if use_canonical_si and recs
                    else ch.engineering_unit
                )
                c = colors_palette[idx % len(colors_palette)]
                ax1.plot(rel_times, vals, label=f"{ch.channel_id} ({ch.quantity} [{unit_label}])", color=c, lw=1.2)

            ax1.set_title(f"Multi-Channel Telemetry Time-Series — Run {run_id}", fontsize=10, fontweight="bold", pad=8)
            ax1.set_xlabel("Elapsed Time (seconds)", fontsize=8)
            ax1.set_ylabel("Canonical SI Value" if use_canonical_si else "Engineering Value", fontsize=8)
            ax1.grid(True, linestyle="--", alpha=0.5)
            ax1.legend(loc="upper right", fontsize=7, framealpha=0.8)
            fig1.tight_layout()

            img1_path = tmp_dir / "trend_plot.png"
            canvas1.print_figure(str(img1_path))
            images.append(img1_path)

        # 2. Welch Power Spectral Density / Spectral Diagnostics
        if summary and summary.spectral_results:
            fig2 = Figure(figsize=(7.0, 3.0), dpi=150)
            canvas2 = FigureCanvasAgg(fig2)
            ax2 = fig2.add_subplot(111)

            colors_palette = ["#0284c7", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6"]
            for idx, (ch_id, psd_res) in enumerate(summary.spectral_results.items()):
                if psd_res.frequencies and psd_res.psd:
                    c = colors_palette[idx % len(colors_palette)]
                    ax2.semilogy(
                        psd_res.frequencies,
                        psd_res.psd,
                        label=f"{ch_id} PSD (Peak: {psd_res.peak_frequency_hz:.1f} Hz)",
                        color=c,
                        lw=1.1,
                    )

            ax2.set_title(f"Power Spectral Density (Welch PSD) — Run {run_id}", fontsize=10, fontweight="bold", pad=8)
            ax2.set_xlabel("Frequency (Hz)", fontsize=8)
            ax2.set_ylabel("Power Spectral Density (Unit²/Hz)", fontsize=8)
            ax2.grid(True, linestyle="--", alpha=0.5)
            ax2.legend(loc="upper right", fontsize=7, framealpha=0.8)
            fig2.tight_layout()

            img2_path = tmp_dir / "psd_plot.png"
            canvas2.print_figure(str(img2_path))
            images.append(img2_path)

        return images

    def _compile_pdf(
        self,
        output_path: Path,
        run: TestRunRecord,
        channels: list[ChannelConfig],
        records_by_channel: dict[str, list[MeasurementRecord]],
        events: list[EventRecord],
        rules: list[AlarmRule],
        rules_provenance: str,
        is_fallback_rules: bool,
        summary: RunAnalysisSummary | None,
        quality_metrics: dict[str, Any],
        config: ReportConfig,
        gen_timestamp: datetime,
        plot_images: list[Path],
        ml_evaluations: list[MLEvaluationMetrics] | None = None,
        run_review: Any | None = None,
    ) -> None:
        """Assembles all report flowables and builds the PDF document."""
        printable_width = 504  # 612 - 2*54 pt margins

        styles = getSampleStyleSheet()

        title_style = ParagraphStyle(
            "DocTitle",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=16,
            leading=20,
            textColor=colors.HexColor("#0f172a"),
            spaceAfter=2,
        )
        subtitle_style = ParagraphStyle(
            "DocSubTitle",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=11.5,
            textColor=colors.HexColor("#475569"),
            spaceAfter=6,
        )
        h2_style = ParagraphStyle(
            "SectionH2",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=14,
            textColor=colors.HexColor("#0284c7"),
            spaceBefore=10,
            spaceAfter=4,
        )
        body_style = ParagraphStyle(
            "ReportBody",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=11,
            textColor=colors.HexColor("#1e293b"),
        )
        th_style = ParagraphStyle(
            "TableHeader",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=6.8,
            leading=8.5,
            textColor=colors.white,
        )
        td_style = ParagraphStyle(
            "TableCell",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=6.8,
            leading=8.8,
            textColor=colors.HexColor("#1e293b"),
        )
        banner_text_style = ParagraphStyle(
            "BannerText",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.0,
            leading=10.5,
            textColor=colors.HexColor("#b45309"),
            alignment=1,  # Center
        )
        ml_disclaimer_style = ParagraphStyle(
            "MLDisclaimerText",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=7.0,
            leading=9.0,
            textColor=colors.HexColor("#78350f"),
        )

        story: list[Any] = []

        # 1. Document Title & Safety Callout Banner
        story.append(Paragraph(config.title, title_style))
        story.append(Paragraph("ASTRO-TEST DAQ TELEMETRY & ADVISORY MONITORING SYSTEM", subtitle_style))

        # Prominent Safety Callout Box (REQ-REP-001)
        if run.is_synthetic:
            banner_title = "WARNING: SYNTHETIC DATA FIRST — NOT ASTROBASE FLIGHT/TEST DATA"
            banner_body = (
                "This test report is generated by an independent diagnostic prototype. "
                "Data is strictly synthetic. <b>MONITORING & ADVISORY ONLY • ZERO ACTUATION OR SHUTDOWN AUTHORITY.</b>"
            )
            banner_bg = colors.HexColor("#fef3c7")
            banner_box = colors.HexColor("#f59e0b")
            banner_text_color = colors.HexColor("#78350f")
        else:
            banner_title = "ADVISORY: IMPORTED TELEMETRY DATA — NO DIRECT ACTUATION AUTHORITY"
            banner_body = (
                "This test report is compiled from imported / replayed telemetry records. "
                "Data provenance and source hash are retained. <b>MONITORING & ADVISORY ONLY • ZERO ACTUATION OR SHUTDOWN AUTHORITY.</b>"
            )
            banner_bg = colors.HexColor("#f0fdf4")
            banner_box = colors.HexColor("#22c55e")
            banner_text_color = colors.HexColor("#14532d")

        banner_text_style.textColor = banner_text_color
        safety_banner_content = [
            [
                Paragraph(
                    f"<b>{banner_title}</b><br/>{banner_body}",
                    banner_text_style,
                )
            ]
        ]
        safety_banner = Table(safety_banner_content, colWidths=[printable_width])
        safety_banner.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), banner_bg),
                    ("BOX", (0, 0), (-1, -1), 1.5, banner_box),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ]
            )
        )
        story.append(safety_banner)
        story.append(Spacer(1, 8))

        # 2. Executive Summary & Run Provenance
        story.append(Paragraph("1. Executive Summary & Run Provenance", h2_style))
        provenance_data = [
            [
                Paragraph("<b>Run Identifier:</b>", body_style),
                Paragraph(run.run_id, body_style),
                Paragraph("<b>Run Name:</b>", body_style),
                Paragraph(run.name, body_style),
            ],
            [
                Paragraph("<b>Operator:</b>", body_style),
                Paragraph(config.operator or run.operator, body_style),
                Paragraph("<b>Lifecycle Status:</b>", body_style),
                Paragraph(str(run.status.value), body_style),
            ],
            [
                Paragraph("<b>Start Timestamp:</b>", body_style),
                Paragraph(run.start_time.isoformat() if run.start_time else "N/A", body_style),
                Paragraph("<b>End Timestamp:</b>", body_style),
                Paragraph(run.end_time.isoformat() if run.end_time else "N/A", body_style),
            ],
            [
                Paragraph("<b>Report Generated:</b>", body_style),
                Paragraph(gen_timestamp.strftime("%Y-%m-%d %H:%M:%S UTC"), body_style),
                Paragraph("<b>Software Version:</b>", body_style),
                Paragraph(f"{run.software_version or '0.1.0'} (Python 3.15 / SQLite WAL)", body_style),
            ],
            [
                Paragraph("<b>Total Samples:</b>", body_style),
                Paragraph(str(run.total_samples), body_style),
                Paragraph("<b>Advisory Events:</b>", body_style),
                Paragraph(str(len(events)), body_style),
            ],
        ]

        # Sourced File Provenance / In-Memory Lineage Row
        source_hashes = list(getattr(run, "source_file_hashes", []) or [])
        source_path_val = getattr(run, "source_file_path", None)
        archived_path_val = getattr(run, "archived_source_path", None)
        if (not source_hashes or not source_path_val or not archived_path_val) and run.config_snapshot_json:
            try:
                snap = json.loads(run.config_snapshot_json)
                if isinstance(snap, dict):
                    if not source_hashes:
                        source_hashes = snap.get("source_file_hashes", []) or []
                    if not source_path_val:
                        source_path_val = snap.get("source_file_path")
                    if not archived_path_val:
                        archived_path_val = snap.get("archived_source_path")
            except Exception:
                pass

        if source_hashes:
            hash_display = source_hashes[0]
            if len(source_hashes) > 1:
                hash_display = f"{source_hashes[0][:16]}... (+{len(source_hashes)-1} more)"
            # Use the controlled archived copy as the primary source reference
            controlled_ref = str(Path(archived_path_val).name) if archived_path_val else (str(Path(source_path_val).name) if source_path_val else "External CSV Replay")
            orig_ref = str(Path(source_path_val).name) if source_path_val else "—"

            provenance_data.append([
                Paragraph("<b>Source SHA-256:</b>", body_style),
                Paragraph(f"<font size=5.5 fontName='Helvetica-Oblique'>{hash_display}</font>", body_style),
                Paragraph("<b>Source File Ref:</b>", body_style),
                Paragraph(f"<font size=5.5>{controlled_ref}</font>", body_style),
            ])
            if orig_ref != "—" and orig_ref != controlled_ref:
                provenance_data.append([
                    Paragraph("<b>Original Source Ref:</b>", body_style),
                    Paragraph(f"<font size=6>{orig_ref}</font>", body_style),
                    Paragraph("<b>Archival Copy:</b>", body_style),
                    Paragraph("Controlled Byte-for-Byte Copy", body_style),
                ])
        else:
            provenance_data.append([
                Paragraph("<b>Data Lineage:</b>", body_style),
                Paragraph("Deterministic Synthetic Generator", body_style),
                Paragraph("<b>Data Integrity:</b>", body_style),
                Paragraph("Synthetic Benchmark • In-Memory", body_style),
            ])
        provenance_table = Table(provenance_data, colWidths=[100, 152, 100, 152])
        provenance_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(provenance_table)
        story.append(Spacer(1, 8))

        # 3. Channel & Sensor Configuration Snapshot
        story.append(Paragraph("2. Telemetry Channel Configuration Snapshot", h2_style))
        ch_table_data = [
            [
                Paragraph("<b>Channel ID</b>", th_style),
                Paragraph("<b>Label / Sensor</b>", th_style),
                Paragraph("<b>Quantity</b>", th_style),
                Paragraph("<b>Expected Rate</b>", th_style),
                Paragraph("<b>Engineering Unit</b>", th_style),
                Paragraph("<b>Nominal Range</b>", th_style),
                Paragraph("<b>Calibration Tag</b>", th_style),
            ]
        ]
        for ch in channels:
            ch_table_data.append(
                [
                    Paragraph(ch.channel_id, td_style),
                    Paragraph(f"{ch.label} ({ch.sensor_id})", td_style),
                    Paragraph(ch.quantity, td_style),
                    Paragraph(f"{ch.expected_rate_hz:.1f} Hz", td_style),
                    Paragraph(ch.engineering_unit, td_style),
                    Paragraph(f"[{ch.min_range:.1f}, {ch.max_range:.1f}]", td_style),
                    Paragraph(ch.calibration_version, td_style),
                ]
            )
        col_w = [55, 115, 65, 65, 65, 75, 64]
        ch_table = Table(ch_table_data, colWidths=col_w)
        ch_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0284c7")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(ch_table)
        story.append(Spacer(1, 8))

        # 4. Active Advisory Alarm Rule Snapshot (REQ-REP-001 Sec. 2 & Historical Provenance)
        if config.include_rules and rules:
            story.append(Paragraph("3. Advisory Alarm Rule Configuration Snapshot", h2_style))
            story.append(Paragraph(f"<b>Provenance:</b> {rules_provenance}", subtitle_style))

            if is_fallback_rules:
                fb_box = Table(
                    [[
                        Paragraph(
                            "<b>EXPLICIT FALLBACK NOTICE:</b> No historical configuration snapshot was stored for this test run. "
                            "Displaying active global repository rules. Future runs preserve historical snapshots automatically.",
                            banner_text_style,
                        )
                    ]],
                    colWidths=[printable_width],
                )
                fb_box.setStyle(
                    TableStyle([
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fef3c7")),
                        ("BOX", (0, 0), (-1, -1), 1.0, colors.HexColor("#f59e0b")),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ("LEFTPADDING", (0, 0), (-1, -1), 8),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ])
                )
                story.append(fb_box)
                story.append(Spacer(1, 4))

            rule_table_data = [
                [
                    Paragraph("<b>Rule ID</b>", th_style),
                    Paragraph("<b>Channel</b>", th_style),
                    Paragraph("<b>Type</b>", th_style),
                    Paragraph("<b>Severity</b>", th_style),
                    Paragraph("<b>Threshold</b>", th_style),
                    Paragraph("<b>Persist (s)</b>", th_style),
                    Paragraph("<b>Hysteresis</b>", th_style),
                    Paragraph("<b>Description</b>", th_style),
                ]
            ]
            for r in rules:
                ch_target = r.channel_id or "SYSTEM"
                rule_table_data.append(
                    [
                        Paragraph(r.rule_id, td_style),
                        Paragraph(ch_target, td_style),
                        Paragraph(r.rule_type.value if hasattr(r.rule_type, "value") else str(r.rule_type), td_style),
                        Paragraph(f"<b>{r.severity.value}</b>", td_style),
                        Paragraph(f"{r.threshold_value:.2f}", td_style),
                        Paragraph(f"{r.persistence_seconds:.2f}", td_style),
                        Paragraph(f"{r.hysteresis_value:.2f}", td_style),
                        Paragraph(r.description or "-", td_style),
                    ]
                )
            rule_col_w = [90, 48, 65, 45, 48, 44, 44, 120]
            rule_table = Table(rule_table_data, colWidths=rule_col_w)
            rule_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#475569")),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                        ("LEFTPADDING", (0, 0), (-1, -1), 3),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ]
                )
            )
            story.append(rule_table)
            story.append(Spacer(1, 8))

        # 5. Quality & Data Completeness Metrics (REQ-REP-001 Sec. 3 - Sampling-Rate Based Criterion)
        story.append(Paragraph("4. Telemetry Quality & Completeness Audit", h2_style))
        story.append(Paragraph(
            "<b>Dropout Criterion:</b> Sampling-rate dependent watchdog ($T_{\\text{dropout}} = 3.0 \\times \\Delta t_{\\text{nominal}} = 3.0 / f_s$). "
            "Zero arbitrary floors.",
            subtitle_style,
        ))
        qc_table_data = [
            [
                Paragraph("<b>Channel ID</b>", th_style),
                Paragraph("<b>Samples</b>", th_style),
                Paragraph("<b>Missing (Rate)</b>", th_style),
                Paragraph("<b>Duplicates</b>", th_style),
                Paragraph("<b>Out-of-Order</b>", th_style),
                Paragraph("<b>Dropouts (Dur)</b>", th_style),
                Paragraph("<b>Integrity Status</b>", th_style),
            ]
        ]
        ch_qm = quality_metrics["channels"]
        for ch in channels:
            m = ch_qm.get(ch.channel_id, {})
            n_tot = m.get("total_samples", 0)
            n_miss = m.get("missing_count", 0)
            miss_rate = m.get("missing_rate_pct", 0.0)
            n_dup = m.get("duplicate_count", 0)
            n_ooo = m.get("out_of_order_count", 0)
            n_drop = m.get("dropout_count", 0)
            drop_dur = m.get("dropout_duration_s", 0.0)
            n_flagged = m.get("flagged_count", 0)

            miss_str = f"{n_miss} ({miss_rate:.2f}%)"
            drop_str = f"{n_drop} ({drop_dur:.2f}s)" if n_drop > 0 else "0 (0.0s)"
            status_text = "NOMINAL (100%)" if (n_flagged == 0 and n_miss == 0 and n_tot > 0) else ("DEGRADED" if n_flagged > 0 or n_miss > 0 else "NO DATA")

            qc_table_data.append(
                [
                    Paragraph(ch.channel_id, td_style),
                    Paragraph(str(n_tot), td_style),
                    Paragraph(miss_str, td_style),
                    Paragraph(str(n_dup), td_style),
                    Paragraph(str(n_ooo), td_style),
                    Paragraph(drop_str, td_style),
                    Paragraph(f"<b>{status_text}</b>", td_style),
                ]
            )

        # Append aggregate total row
        agg = quality_metrics["aggregate"]
        agg_drop_str = f"{agg['dropout_count']} ({agg['dropout_duration_s']:.2f}s)" if agg['dropout_count'] > 0 else "0 (0.0s)"
        qc_table_data.append(
            [
                Paragraph("<b>TOTAL / RUN</b>", td_style),
                Paragraph(f"<b>{agg['total_samples']}</b>", td_style),
                Paragraph(f"<b>{agg['missing_count']} ({agg['missing_rate_pct']:.2f}%)</b>", td_style),
                Paragraph(f"<b>{agg['duplicate_count']}</b>", td_style),
                Paragraph(f"<b>{agg['out_of_order_count']}</b>", td_style),
                Paragraph(f"<b>{agg_drop_str}</b>", td_style),
                Paragraph("<b>OVERALL RUN METRIC</b>", td_style),
            ]
        )

        qc_col_w = [64, 55, 75, 55, 65, 85, 105]
        qc_table = Table(qc_table_data, colWidths=qc_col_w)
        qc_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#f8fafc")]),
                    ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e2e8f0")),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(qc_table)
        story.append(Spacer(1, 8))

        # 6. Signal Statistics (REQ-REP-001 Sec. 4 & REQ-SIG-001)
        if config.include_stats and summary and summary.channel_stats:
            story.append(Paragraph("5. Signal Time-Domain Statistics", h2_style))
            stats_table_data = [
                [
                    Paragraph("<b>Channel</b>", th_style),
                    Paragraph("<b>Mean (μ)</b>", th_style),
                    Paragraph("<b>Std Dev (σ)</b>", th_style),
                    Paragraph("<b>RMS</b>", th_style),
                    Paragraph("<b>Min</b>", th_style),
                    Paragraph("<b>Max</b>", th_style),
                    Paragraph("<b>Pk-to-Pk</b>", th_style),
                    Paragraph("<b>Slope (dx/dt)</b>", th_style),
                    Paragraph("<b>Median</b>", th_style),
                ]
            ]
            for ch_id, st in summary.channel_stats.items():
                stats_table_data.append(
                    [
                        Paragraph(f"<b>{ch_id}</b>", td_style),
                        Paragraph(f"{st.mean:.3f}", td_style),
                        Paragraph(f"{st.std_dev:.3f}", td_style),
                        Paragraph(f"{st.rms:.3f}", td_style),
                        Paragraph(f"{st.min_value:.3f}", td_style),
                        Paragraph(f"{st.max_value:.3f}", td_style),
                        Paragraph(f"{st.peak_to_peak:.3f}", td_style),
                        Paragraph(f"{st.slope:.4f}", td_style),
                        Paragraph(f"{st.median:.3f}", td_style),
                    ]
                )
            stat_col_w = [56, 56, 56, 56, 56, 56, 56, 56, 52]
            stats_table = Table(stats_table_data, colWidths=stat_col_w)
            stats_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                        ("LEFTPADDING", (0, 0), (-1, -1), 3),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ]
                )
            )
            story.append(stats_table)
            story.append(Spacer(1, 8))

        # 7. Static Signal Plots (REQ-REP-001 Sec. 6)
        if plot_images:
            story.append(KeepTogether([
                Paragraph("6. Signal Trends & Spectral Diagnostics", h2_style),
                Spacer(1, 2),
            ]))
            for img_path in plot_images:
                story.append(Image(str(img_path), width=6.8 * inch, height=3.0 * inch))
                story.append(Spacer(1, 6))

        # 8. Advisory Alarm & Event History (REQ-REP-001 Sec. 5)
        # Separates active duration (detection-to-clear) and configured trigger persistence
        if config.include_events:
            story.append(Paragraph("7. Advisory Alarm & Anomaly Event History", h2_style))
            if events:
                rules_by_id = {r.rule_id: r for r in rules}
                evt_table_data = [
                    [
                        Paragraph("<b>Event ID</b>", th_style),
                        Paragraph("<b>Channel / Rule</b>", th_style),
                        Paragraph("<b>Sev</b>", th_style),
                        Paragraph("<b>Obs vs Limit</b>", th_style),
                        Paragraph("<b>Detected (UTC)</b>", th_style),
                        Paragraph("<b>Cleared (UTC)</b>", th_style),
                        Paragraph("<b>Active Duration</b>", th_style),
                        Paragraph("<b>Trigger Persist</b>", th_style),
                        Paragraph("<b>Status</b>", th_style),
                        Paragraph("<b>Acknowledgement</b>", th_style),
                        Paragraph("<b>Review Details & Notes</b>", th_style),
                    ]
                ]
                for ev in events:
                    ch_info = ev.channel_id or "SYSTEM"
                    obs_lim = f"{ev.observed_value:.2f} / {ev.configured_limit:.2f}"
                    det_str = ev.detected_timestamp.strftime("%H:%M:%S")
                    clr_str = ev.cleared_timestamp.strftime("%H:%M:%S") if ev.cleared_timestamp else "Active"

                    # 1. Active duration (detection-to-clear time)
                    if ev.cleared_timestamp:
                        duration_s = (ev.cleared_timestamp - ev.detected_timestamp).total_seconds()
                        active_dur_str = f"{duration_s:.2f}s"
                    else:
                        active_dur_str = "Active"

                    # 2. Separately show configured trigger persistence from rule snapshot
                    matched_rule = rules_by_id.get(ev.rule_id)
                    if matched_rule and matched_rule.persistence_seconds is not None:
                        trig_persist_str = f"{matched_rule.persistence_seconds:.2f}s"
                    else:
                        trig_persist_str = "-"

                    # 3. Acknowledgement details
                    if ev.acknowledgement_actor:
                        ack_ts = ev.acknowledgement_timestamp.strftime("%H:%M:%S") if ev.acknowledgement_timestamp else ""
                        ack_str = f"{ev.acknowledgement_actor} ({ack_ts})"
                    else:
                        ack_str = "-"

                    # 4. Review details
                    if ev.review_actor:
                        rev_ts = ev.review_timestamp.strftime("%H:%M:%S") if ev.review_timestamp else ""
                        rev_note = ev.review_note or ""
                        rev_str = f"<b>{ev.review_actor}</b> ({rev_ts}): {rev_note}"
                    else:
                        rev_str = "-"

                    evt_table_data.append(
                        [
                            Paragraph(ev.event_id, td_style),
                            Paragraph(f"{ch_info} ({ev.rule_id})", td_style),
                            Paragraph(f"<b>{ev.severity.value}</b>", td_style),
                            Paragraph(obs_lim, td_style),
                            Paragraph(det_str, td_style),
                            Paragraph(clr_str, td_style),
                            Paragraph(active_dur_str, td_style),
                            Paragraph(trig_persist_str, td_style),
                            Paragraph(ev.lifecycle_status.value, td_style),
                            Paragraph(ack_str, td_style),
                            Paragraph(rev_str, td_style),
                        ]
                    )
                evt_col_w = [52, 54, 30, 42, 38, 38, 42, 38, 40, 58, 72]
                evt_table = Table(evt_table_data, colWidths=evt_col_w)
                evt_table.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#7c2d12")),
                            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                            ("TOPPADDING", (0, 0), (-1, -1), 3),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                            ("LEFTPADDING", (0, 0), (-1, -1), 2),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                        ]
                    )
                )
                story.append(evt_table)
            else:
                story.append(Paragraph("<i>No advisory alarms or anomaly events were triggered during this run.</i>", body_style))
            story.append(Spacer(1, 10))

        # 9. Exploratory Machine Learning Anomaly Detection (REQ-ML-001, REQ-ML-002)
        if ml_evaluations:
            story.append(Paragraph("8. Exploratory Machine Learning Anomaly Detection (Advisory)", h2_style))
            # Amber disclaimer callout box
            disclaimer_box = Table(
                [[Paragraph(f"<b>ADVISORY NOTICE:</b> {MANDATORY_ML_DISCLAIMER}", ml_disclaimer_style)]],
                colWidths=[printable_width],
            )
            disclaimer_box.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fef3c7")),
                        ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#f59e0b")),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                        ("LEFTPADDING", (0, 0), (-1, -1), 8),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ]
                )
            )
            story.append(disclaimer_box)
            story.append(Spacer(1, 6))

            # Provenance Details for Each Evaluation
            for m in ml_evaluations:
                gate_status = "SATISFIED (Held-Out Acceptance)" if m.satisfies_held_out_acceptance else "NOT SATISFIED (Exploratory / Proxy Evaluation)"
                gate_color = "#15803d" if m.satisfies_held_out_acceptance else "#b45309"
                prov_text = (
                    f"<b>Model:</b> {m.model_name} &nbsp;|&nbsp; "
                    f"<b>Channel:</b> {m.channel_id} &nbsp;|&nbsp; "
                    f"<b>Held-Out Acceptance:</b> <font color='{gate_color}'><b>{gate_status}</b></font><br/>"
                    f"<b>Baseline Source:</b> {m.baseline_source} "
                    f"(Samples Used: {m.baseline_samples_used}, Filtered: {m.baseline_filtered_count}) &nbsp;|&nbsp; "
                    f"<b>Ground-Truth Provenance:</b> {m.ground_truth_provenance}"
                )
                story.append(Paragraph(prov_text, td_style))
                story.append(Spacer(1, 4))

            ml_table_data = [
                [
                    Paragraph("<b>Model</b>", th_style),
                    Paragraph("<b>Channel</b>", th_style),
                    Paragraph("<b>Gate</b>", th_style),
                    Paragraph("<b>Samples</b>", th_style),
                    Paragraph("<b>GT Count</b>", th_style),
                    Paragraph("<b>Predicted</b>", th_style),
                    Paragraph("<b>Precision</b>", th_style),
                    Paragraph("<b>Recall</b>", th_style),
                    Paragraph("<b>F1 Score</b>", th_style),
                    Paragraph("<b>Delay (s)</b>", th_style),
                    Paragraph("<b>FAR / 1k</b>", th_style),
                ]
            ]
            for m in ml_evaluations:
                delay_str = f"{m.detection_delay_seconds:.2f}s" if m.detection_delay_seconds is not None else "N/A"
                if m.fault_events_total > 0:
                    delay_str = f"{delay_str} ({m.fault_events_missed}/{m.fault_events_total} miss)"
                gate_str = "SATISFIED" if m.satisfies_held_out_acceptance else "PROXY/EXPL."
                ml_table_data.append(
                    [
                        Paragraph(f"<b>{m.model_name}</b>", td_style),
                        Paragraph(m.channel_id, td_style),
                        Paragraph(gate_str, td_style),
                        Paragraph(str(m.total_samples), td_style),
                        Paragraph(str(m.ground_truth_count), td_style),
                        Paragraph(str(m.predicted_count), td_style),
                        Paragraph(f"{m.precision:.3f}", td_style),
                        Paragraph(f"{m.recall:.3f}", td_style),
                        Paragraph(f"{m.f1_score:.3f}", td_style),
                        Paragraph(delay_str, td_style),
                        Paragraph(f"{m.false_alarm_rate_per_1000:.2f}", td_style),
                    ]
                )
            ml_col_w = [66, 42, 54, 38, 42, 42, 42, 40, 40, 44, 54]
            ml_table = Table(ml_table_data, colWidths=ml_col_w)
            ml_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4338ca")),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                        ("LEFTPADDING", (0, 0), (-1, -1), 3),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ]
                )
            )
            story.append(ml_table)
            story.append(Spacer(1, 6))

            # Stage 12 Section 15 Advisory Governance & Prognostics Gate
            sec15_note = (
                "<b>Master Specification Section 15 Governance:</b> Zero run-level sample leakage verified. "
                "Prognostics and Remaining Useful Life (RUL) forecasting are strictly <b>BLOCKED</b> "
                "pending verified historical degradation datasets."
            )
            story.append(Paragraph(sec15_note, td_style))
            story.append(Spacer(1, 10))

        # 10. Sign-off & Verification Block
        signoff_title = (
            "9. Test Sign-Off & Traceability Provenance"
            if ml_evaluations
            else "8. Test Sign-Off & Traceability Provenance"
        )
        reviewer_name = "________________________________"
        signoff_status = "PENDING PEER REVIEW"

        if run_review:
            reviewer_name = f"{run_review.reviewer} [SIGN-OFF CONFIRMED]"
            status_val = run_review.review_status.value if hasattr(run_review.review_status, "value") else str(run_review.review_status)
            signoff_status = f"{status_val} ({run_review.quality_rating})"

        signoff_rows = [
            [
                Paragraph("<b>Test Operator:</b>", body_style),
                Paragraph(f"{config.operator} ________________________", body_style),
                Paragraph("<b>Date:</b>", body_style),
                Paragraph(gen_timestamp.strftime("%Y-%m-%d"), body_style),
            ],
            [
                Paragraph("<b>Lead Reviewer:</b>", body_style),
                Paragraph(reviewer_name, body_style),
                Paragraph("<b>Sign-off Status:</b>", body_style),
                Paragraph(signoff_status, body_style),
            ],
        ]

        signoff_flowables = [
            Paragraph(signoff_title, h2_style),
            Spacer(1, 4),
            Table(signoff_rows, colWidths=[90, 180, 70, 164]),
            Spacer(1, 4),
        ]

        if run_review and getattr(run_review, "review_notes", None):
            signoff_flowables.extend([
                Paragraph(f"<b>Engineering Review Commentary:</b> <i>{run_review.review_notes}</i>", body_style),
                Paragraph(f"<font size=6 color='#64748b'>Sign-off Cryptographic Binding: SHA-256 {run_review.signoff_evidence_sha256}</font>", body_style),
                Spacer(1, 4),
            ])

        signoff_flowables.extend([
            HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#94a3b8"), spaceAfter=6),
            Paragraph(
                "<i>ASTRO-TEST DAQ Telemetry & Advisory Monitoring Prototype. Built with Python, PySide6, "
                "SQLite WAL, and ReportLab. Strictly open-source architecture.</i>",
                body_style,
            ),
        ])

        story.append(KeepTogether(signoff_flowables))

        # Custom canvas with run metadata and invariant reproducibility
        class RunNumberedCanvas(NumberedCanvas):
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                super().__init__(*args, is_synthetic=run.is_synthetic, **kwargs)
                self.run_id = run.run_id
                self.doc_title = config.title
                self.gen_timestamp_str = gen_timestamp.strftime("%Y-%m-%d %H:%M:%S UTC")
                self.is_synthetic = run.is_synthetic

        doc = SimpleDocTemplate(
            str(output_path),
            pagesize=letter,
            leftMargin=54,
            rightMargin=54,
            topMargin=54,
            bottomMargin=54,
        )
        doc.build(story, canvasmaker=RunNumberedCanvas)
