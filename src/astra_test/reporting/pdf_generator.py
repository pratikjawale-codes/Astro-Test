"""Publication-ready PDF Engineering Test Report Generator (Stage 8).

Implements REQ-REP-001, NFR-004 (Reproducibility & Traceability), and NFR-005 (Auditability).
Generates publication-quality PDF documents using ReportLab Platypus and headless Matplotlib.
"""

import hashlib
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
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from astra_test.analytics.signal_analyzer import SignalAnalyzer
from astra_test.contracts.analysis import RunAnalysisSummary
from astra_test.contracts.audit import AuditEvent
from astra_test.contracts.channel import ChannelConfig
from astra_test.contracts.event import EventRecord
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.report import ReportConfig, ReportManifest
from astra_test.contracts.run import TestRunRecord
from astra_test.storage.repository import TelemetryRepository

logger = logging.getLogger("astra_test.reporting.pdf")


class NumberedCanvas(canvas.Canvas):
    """
    Two-pass canvas for dynamic total page count calculation ('Page X of Y'),
    running headers, and running footers.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []
        self.doc_title: str = "ASTRA-TEST Telemetry Report"
        self.run_id: str = ""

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
            self.drawString(54, page_h - 36, f"ASTRA-TEST Engineering Report — Run: {self.run_id}")
            self.drawRightString(page_w - 54, page_h - 36, "SYNTHETIC BENCHMARK • NO ACTUATION")
            self.setStrokeColor(colors.HexColor("#cbd5e1"))
            self.setLineWidth(0.5)
            self.line(54, page_h - 40, page_w - 54, page_h - 40)

        # Running Footer (all pages)
        self.setStrokeColor(colors.HexColor("#cbd5e1"))
        self.setLineWidth(0.5)
        self.line(54, 46, page_w - 54, 46)

        footer_left = "ASTRA-TEST v0.1.0 • SYNTHETIC DATA • ADVISORY MONITORING ONLY"
        self.drawString(54, 34, footer_left)

        page_info = f"Page {self._pageNumber} of {total_pages}"
        self.drawRightString(page_w - 54, 34, page_info)
        self.restoreState()


class PDFReportGenerator:
    """
    Compiles publication-grade PDF engineering reports for completed or active test runs.
    Guarantees reproducibility, trace integrity, and compliance with REQ-REP-001.
    """

    def __init__(self, repository: TelemetryRepository) -> None:
        self.repository = repository

    def generate_report(self, run_id: str, config: ReportConfig) -> ReportManifest:
        """
        Generates a comprehensive PDF report for the given run_id.
        Writes an immutable audit entry and persists the report manifest.
        """
        run = self.repository.get_run(run_id)
        if not run:
            raise ValueError(f"Run ID '{run_id}' not found in local database.")

        channels = self.repository.get_channels(run_id)
        events = self.repository.get_events_for_run(run_id)

        # Retrieve raw records for each channel
        records_by_channel: dict[str, list[MeasurementRecord]] = {}
        for ch in channels:
            records_by_channel[ch.channel_id] = self.repository.get_raw_measurements(run_id, ch.channel_id)

        total_records = sum(len(recs) for recs in records_by_channel.values())

        # Retrieve or compute analysis summary
        summary = self.repository.get_analysis_summary(run_id)
        if not summary and total_records > 0:
            try:
                summary = SignalAnalyzer.analyze_run(records_by_channel, run_id)
            except Exception as e:
                logger.warning("Could not compute complete analysis summary for report: %s", e)
                summary = None

        # Resolve destination path
        gen_timestamp = datetime.now(timezone.utc)
        if config.output_path:
            out_file = Path(config.output_path)
        else:
            reports_dir = Path("reports") / run_id
            reports_dir.mkdir(parents=True, exist_ok=True)
            ts_slug = gen_timestamp.strftime("%Y%m%d_%H%M%S")
            out_file = reports_dir / f"ASTRA_Report_{run_id}_{ts_slug}.pdf"

        out_file.parent.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_path = Path(tmp_dir)

            # Render static plots if requested
            plot_images: list[Path] = []
            if config.include_plots and total_records > 0:
                plot_images = self._render_plots(temp_path, run_id, channels, records_by_channel, summary)

            # Build ReportLab Document
            self._compile_pdf(
                output_path=out_file,
                run=run,
                channels=channels,
                records_by_channel=records_by_channel,
                events=events,
                summary=summary,
                config=config,
                gen_timestamp=gen_timestamp,
                plot_images=plot_images,
            )

        # Compute SHA-256 and byte size
        file_bytes = out_file.read_bytes()
        sha256_hash = hashlib.sha256(file_bytes).hexdigest()
        file_size = len(file_bytes)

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
            is_synthetic=True,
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
        self.repository.save_report_manifest(manifest)
        logger.info("PDF report compiled successfully: %s (SHA-256: %s)", out_file, sha256_hash[:12])

        return manifest

    def _render_plots(
        self,
        tmp_dir: Path,
        run_id: str,
        channels: list[ChannelConfig],
        records_by_channel: dict[str, list[MeasurementRecord]],
        summary: RunAnalysisSummary | None,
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
                vals = [r.engineering_value for r in recs]
                c = colors_palette[idx % len(colors_palette)]
                ax1.plot(rel_times, vals, label=f"{ch.channel_id} ({ch.quantity} [{ch.engineering_unit}])", color=c, lw=1.2)

            ax1.set_title(f"Multi-Channel Telemetry Time-Series — Run {run_id}", fontsize=10, fontweight="bold", pad=8)
            ax1.set_xlabel("Elapsed Time (seconds)", fontsize=8)
            ax1.set_ylabel("Engineering Value", fontsize=8)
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
        summary: RunAnalysisSummary | None,
        config: ReportConfig,
        gen_timestamp: datetime,
        plot_images: list[Path],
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
            fontSize=9,
            leading=12,
            textColor=colors.HexColor("#475569"),
            spaceAfter=8,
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
            fontSize=7.5,
            leading=9,
            textColor=colors.white,
        )
        td_style = ParagraphStyle(
            "TableCell",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=7.5,
            leading=9.5,
            textColor=colors.HexColor("#1e293b"),
        )
        banner_text_style = ParagraphStyle(
            "BannerText",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=11,
            textColor=colors.HexColor("#b45309"),
            alignment=1,  # Center
        )

        story: list[Any] = []

        # 1. Document Title & Safety Callout Banner
        story.append(Paragraph(config.title, title_style))
        story.append(Paragraph("ASTRA-TEST DAQ TELEMETRY & ADVISORY MONITORING SYSTEM", subtitle_style))

        # Prominent Safety Callout Box (REQ-REP-001 & Blueprint Sec. 03)
        safety_banner_content = [
            [
                Paragraph(
                    "<b>WARNING: SYNTHETIC DATA FIRST — NOT ASTROBASE FLIGHT/TEST DATA</b><br/>"
                    "This test report is generated by an independent diagnostic prototype. "
                    "Data is strictly synthetic. <b>MONITORING & ADVISORY ONLY • ZERO ACTUATION OR SHUTDOWN AUTHORITY.</b>",
                    banner_text_style,
                )
            ]
        ]
        safety_banner = Table(safety_banner_content, colWidths=[printable_width])
        safety_banner.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fef3c7")),
                    ("BOX", (0, 0), (-1, -1), 1.5, colors.HexColor("#f59e0b")),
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

        # 4. Quality & Data Completeness Metrics
        story.append(Paragraph("3. Telemetry Quality & Completeness Audit", h2_style))
        qc_table_data = [
            [
                Paragraph("<b>Channel ID</b>", th_style),
                Paragraph("<b>Valid Samples</b>", th_style),
                Paragraph("<b>Missing</b>", th_style),
                Paragraph("<b>Duplicates</b>", th_style),
                Paragraph("<b>Flagged / Defective</b>", th_style),
                Paragraph("<b>Completeness Rate</b>", th_style),
                Paragraph("<b>Integrity Status</b>", th_style),
            ]
        ]
        for ch in channels:
            recs = records_by_channel.get(ch.channel_id, [])
            n_total = len(recs)
            n_flagged = sum(1 for r in recs if r.quality_status != 0)
            n_valid = n_total - n_flagged
            comp_rate = (n_valid / n_total * 100.0) if n_total > 0 else 100.0
            status_text = "NOMINAL (100%)" if (n_flagged == 0 and n_total > 0) else ("DEGRADED" if n_flagged > 0 else "NO DATA")
            qc_table_data.append(
                [
                    Paragraph(ch.channel_id, td_style),
                    Paragraph(str(n_valid), td_style),
                    Paragraph(str(run.total_missing), td_style),
                    Paragraph(str(run.total_duplicates), td_style),
                    Paragraph(str(n_flagged), td_style),
                    Paragraph(f"{comp_rate:.2f}%", td_style),
                    Paragraph(f"<b>{status_text}</b>", td_style),
                ]
            )
        qc_col_w = [60, 75, 60, 65, 80, 80, 84]
        qc_table = Table(qc_table_data, colWidths=qc_col_w)
        qc_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(qc_table)
        story.append(Spacer(1, 8))

        # 5. Signal Statistics (REQ-SIG-001)
        if config.include_stats and summary and summary.channel_stats:
            story.append(Paragraph("4. Signal Time-Domain Statistics", h2_style))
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

        # 6. Static Signal Plots
        if plot_images:
            story.append(KeepTogether([
                Paragraph("5. Signal Trends & Spectral Diagnostics", h2_style),
                Spacer(1, 2),
            ]))
            for img_path in plot_images:
                story.append(Image(str(img_path), width=6.8 * inch, height=3.0 * inch))
                story.append(Spacer(1, 6))

        # 7. Advisory Alarm & Event History
        if config.include_events:
            story.append(Paragraph("6. Advisory Alarm & Anomaly Event History", h2_style))
            if events:
                evt_table_data = [
                    [
                        Paragraph("<b>Event ID</b>", th_style),
                        Paragraph("<b>Channel / Rule</b>", th_style),
                        Paragraph("<b>Sev</b>", th_style),
                        Paragraph("<b>Obs vs Limit</b>", th_style),
                        Paragraph("<b>Detected (UTC)</b>", th_style),
                        Paragraph("<b>Status</b>", th_style),
                        Paragraph("<b>Reviewer Notes</b>", th_style),
                    ]
                ]
                for ev in events:
                    ch_info = ev.channel_id or "SYSTEM"
                    obs_lim = f"{ev.observed_value:.2f} / {ev.configured_limit:.2f}"
                    det_str = ev.detected_timestamp.strftime("%H:%M:%S")
                    rev_info = f"{ev.review_actor or '-'}: {ev.review_note or '-'}" if ev.review_actor else "-"
                    evt_table_data.append(
                        [
                            Paragraph(ev.event_id, td_style),
                            Paragraph(f"{ch_info} ({ev.rule_id})", td_style),
                            Paragraph(f"<b>{ev.severity.value}</b>", td_style),
                            Paragraph(obs_lim, td_style),
                            Paragraph(det_str, td_style),
                            Paragraph(ev.lifecycle_status.value, td_style),
                            Paragraph(rev_info, td_style),
                        ]
                    )
                evt_col_w = [65, 85, 45, 65, 60, 65, 119]
                evt_table = Table(evt_table_data, colWidths=evt_col_w)
                evt_table.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#7c2d12")),
                            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                            ("TOPPADDING", (0, 0), (-1, -1), 3),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                            ("LEFTPADDING", (0, 0), (-1, -1), 3),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                        ]
                    )
                )
                story.append(evt_table)
            else:
                story.append(Paragraph("<i>No advisory alarms or anomaly events were triggered during this run.</i>", body_style))
            story.append(Spacer(1, 10))

        # 8. Sign-off & Verification Block
        story.append(KeepTogether([
            Paragraph("7. Test Sign-Off & Traceability Provenance", h2_style),
            Spacer(1, 4),
            Table(
                [
                    [
                        Paragraph("<b>Test Operator:</b>", body_style),
                        Paragraph(f"{config.operator} ________________________", body_style),
                        Paragraph("<b>Date:</b>", body_style),
                        Paragraph(gen_timestamp.strftime("%Y-%m-%d"), body_style),
                    ],
                    [
                        Paragraph("<b>Lead Reviewer:</b>", body_style),
                        Paragraph("________________________________", body_style),
                        Paragraph("<b>Sign-off Status:</b>", body_style),
                        Paragraph("PENDING PEER REVIEW", body_style),
                    ],
                ],
                colWidths=[90, 180, 70, 164],
            ),
            Spacer(1, 8),
            HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#94a3b8"), spaceAfter=6),
            Paragraph(
                "<i>ASTRA-TEST DAQ Telemetry & Advisory Monitoring Prototype. Built with Python 3.15, PySide6, "
                "SQLite WAL, and ReportLab. Strictly $0 FOSS stack. All calculations conform to Blueprint Sec. 09.</i>",
                body_style,
            ),
        ]))

        # Custom canvas with run metadata
        class RunNumberedCanvas(NumberedCanvas):
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                super().__init__(*args, **kwargs)
                self.run_id = run.run_id
                self.doc_title = config.title

        doc = SimpleDocTemplate(
            str(output_path),
            pagesize=letter,
            leftMargin=54,
            rightMargin=54,
            topMargin=54,
            bottomMargin=54,
        )
        doc.build(story, canvasmaker=RunNumberedCanvas)
