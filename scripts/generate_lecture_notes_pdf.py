#!/usr/bin/env python3
"""
ASTRA-TEST — Comprehensive Lecture Notes PDF Generator.
Compiles the complete lecture on ASTRA-TEST architecture, mathematics, physics,
and Astrobase integration into an authoritative, publication-grade PDF document.
"""

import os
import sys
from pathlib import Path
from datetime import datetime, timezone

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# -----------------------------------------------------------------------------
# Color Palette (AstroBase & Aerospace Slate Theme)
# -----------------------------------------------------------------------------
COLOR_PRIMARY = colors.HexColor("#0f172a")      # Slate 900
COLOR_SECONDARY = colors.HexColor("#0284c7")    # Sky 600
COLOR_ACCENT = colors.HexColor("#ffb829")       # AstroBase Telemetry Amber
COLOR_DARK = colors.HexColor("#1e293b")         # Slate 800
COLOR_LIGHT = colors.HexColor("#f8fafc")        # Slate 50
COLOR_SURFACE = colors.HexColor("#f1f5f9")      # Slate 100
COLOR_BORDER = colors.HexColor("#cbd5e1")       # Slate 300
COLOR_MUTED = colors.HexColor("#64748b")        # Slate 500
COLOR_DANGER = colors.HexColor("#dc2626")       # Red 600
COLOR_WARNING = colors.HexColor("#d97706")      # Amber 600
COLOR_SUCCESS = colors.HexColor("#16a34a")      # Green 600
COLOR_CODE_BG = colors.HexColor("#090d16")      # Terminal Dark

# -----------------------------------------------------------------------------
# Numbered Canvas (Two-Pass Dynamic Header/Footer)
# -----------------------------------------------------------------------------
class NumberedCanvas(canvas.Canvas):
    """Two-pass canvas for dynamic total page count ('Page X of Y') and running headers/footers."""

    def __init__(self, *args, **kwargs):
        kwargs["invariant"] = 1
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_decorations(num_pages)
            super().showPage()
        super().save()

    def _draw_decorations(self, total_pages: int):
        self.saveState()
        page_w, page_h = letter

        # Running Header (pages 2+)
        if self._pageNumber > 1:
            self.setFont("Helvetica-Bold", 8)
            self.setFillColor(COLOR_SECONDARY)
            self.drawString(40, page_h - 28, "ASTRA-TEST // ASTROBASE")
            self.setFont("Helvetica", 8)
            self.setFillColor(COLOR_MUTED)
            self.drawString(165, page_h - 28, "• LECTURE NOTES: DEMYSTIFYING AEROSPACE TELEMETRY & FFSC")
            self.setFont("Helvetica-Bold", 8)
            self.drawRightString(page_w - 40, page_h - 28, "ACADEMIC & INDUSTRIAL MANUAL")

            self.setStrokeColor(COLOR_BORDER)
            self.setLineWidth(0.6)
            self.line(40, page_h - 32, page_w - 40, page_h - 32)

        # Running Footer (all pages)
        self.setStrokeColor(COLOR_BORDER)
        self.setLineWidth(0.6)
        self.line(40, 36, page_w - 40, 36)

        self.setFont("Helvetica", 8)
        self.setFillColor(COLOR_MUTED)
        self.drawString(40, 24, "ASTRA-TEST Telemetry Suite • AstroBase Space Technologies • ISO/IEC 17025 & GUM")
        page_str = f"Page {self._pageNumber} of {total_pages}"
        self.drawRightString(page_w - 40, 24, page_str)

        self.restoreState()


# -----------------------------------------------------------------------------
# PDF Document Builder
# -----------------------------------------------------------------------------
def build_lecture_notes_pdf(output_path: Path):
    output_path.parent.mkdir(parents=True, exist_ok=True)

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=letter,
        leftMargin=40,
        rightMargin=40,
        topMargin=42,
        bottomMargin=46,
    )

    base_styles = getSampleStyleSheet()

    # Custom typography styles
    style_title = ParagraphStyle(
        "DocTitle",
        parent=base_styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=22,
        leading=26,
        textColor=COLOR_PRIMARY,
        alignment=0,
        spaceAfter=6,
    )
    style_subtitle = ParagraphStyle(
        "DocSubtitle",
        parent=base_styles["Normal"],
        fontName="Helvetica",
        fontSize=12,
        leading=16,
        textColor=COLOR_SECONDARY,
        spaceAfter=14,
    )
    style_meta_label = ParagraphStyle(
        "MetaLabel",
        fontName="Helvetica-Bold",
        fontSize=9,
        leading=13,
        textColor=COLOR_DARK,
    )
    style_meta_val = ParagraphStyle(
        "MetaVal",
        fontName="Helvetica",
        fontSize=9,
        leading=13,
        textColor=COLOR_MUTED,
    )
    style_h1 = ParagraphStyle(
        "Heading1_Custom",
        fontName="Helvetica-Bold",
        fontSize=14,
        leading=18,
        textColor=COLOR_PRIMARY,
        spaceBefore=14,
        spaceAfter=6,
        keepWithNext=True,
    )
    style_h2 = ParagraphStyle(
        "Heading2_Custom",
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=15,
        textColor=COLOR_SECONDARY,
        spaceBefore=10,
        spaceAfter=4,
        keepWithNext=True,
    )
    style_h3 = ParagraphStyle(
        "Heading3_Custom",
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=13,
        textColor=COLOR_DARK,
        spaceBefore=8,
        spaceAfter=3,
        keepWithNext=True,
    )
    style_body = ParagraphStyle(
        "Body_Custom",
        fontName="Helvetica",
        fontSize=9,
        leading=13.2,
        textColor=COLOR_DARK,
        spaceAfter=6,
    )
    style_body_bold = ParagraphStyle(
        "BodyBold_Custom",
        fontName="Helvetica-Bold",
        fontSize=9,
        leading=13.2,
        textColor=COLOR_PRIMARY,
        spaceAfter=6,
    )
    style_callout = ParagraphStyle(
        "Callout_Custom",
        fontName="Helvetica-Oblique",
        fontSize=9,
        leading=13,
        textColor=COLOR_PRIMARY,
    )
    style_equation = ParagraphStyle(
        "Equation_Custom",
        fontName="Helvetica",
        fontSize=9.5,
        leading=14,
        textColor=COLOR_PRIMARY,
        alignment=1,  # Center
    )
    style_code_box = ParagraphStyle(
        "CodeBox_Custom",
        fontName="Courier",
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#e2e8f0"),
    )
    style_table_cell = ParagraphStyle(
        "TableCell",
        fontName="Helvetica",
        fontSize=8,
        leading=11,
        textColor=COLOR_DARK,
    )
    style_table_header = ParagraphStyle(
        "TableHeader",
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=11.5,
        textColor=colors.white,
    )

    story = []

    # -------------------------------------------------------------------------
    # COVER / HEADER BLOCK
    # -------------------------------------------------------------------------
    story.append(Paragraph("Lecture Notes: Demystifying ASTRA-TEST", style_title))
    story.append(Paragraph("A Deep-Dive into Aerospace Static Test Telemetry, Physics, Mathematics & Software Logic", style_subtitle))
    story.append(HRFlowable(width="100%", thickness=2, color=COLOR_ACCENT, spaceAfter=10))

    meta_table_data = [
        [
            Paragraph("<b>Instructor:</b>", style_meta_label),
            Paragraph("Lead Aerospace Data Scientist", style_meta_val),
            Paragraph("<b>Entity:</b>", style_meta_label),
            Paragraph("ASTRA-TEST // AstroBase Space Technologies", style_meta_val),
        ],
        [
            Paragraph("<b>Audience:</b>", style_meta_label),
            Paragraph("Data Science, Software Engineering & Mechanical/Aerospace Students", style_meta_val),
            Paragraph("<b>Date & Time:</b>", style_meta_label),
            Paragraph(datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), style_meta_val),
        ],
        [
            Paragraph("<b>Codebase:</b>", style_meta_label),
            Paragraph("<font face='Courier'>src/astra_test/</font> (Master Architecture v2.0)", style_meta_val),
            Paragraph("<b>Standards:</b>", style_meta_label),
            Paragraph("ISO/IEC 17025, GUM Guide 98-3, RFC 8032, ASAM MDF4", style_meta_val),
        ],
    ]
    t_meta = Table(meta_table_data, colWidths=[1.1 * inch, 2.6 * inch, 1.1 * inch, 2.4 * inch])
    t_meta.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(t_meta)
    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=0.8, color=COLOR_BORDER, spaceAfter=12))

    # -------------------------------------------------------------------------
    # WELCOME & THE HOOK
    # -------------------------------------------------------------------------
    story.append(Paragraph("Welcome to the Lecture!", style_h1))
    story.append(Paragraph(
        "Imagine you are standing inside an armored concrete control bunker at a rocket test facility. "
        "Two hundred meters away on the test stand, an engineer presses the ignition switch. Within forty milliseconds, "
        "cryogenic liquid oxygen at <b>-183°C</b> and rocket propellant collide inside an injector dome under 50 atmospheres of pressure. "
        "The combustion temperature instantly spikes past <b>3,000°C</b>—hot enough to vaporize steel. The engine unleashes "
        "30,000 to 800,000 Newtons of thrust, vibrating with destructive acoustic shockwaves.",
        style_body
    ))
    story.append(Paragraph(
        "Nobody can stand near this engine. Nobody can look into the flame with human eyes. <b>All you have is data.</b>",
        style_body_bold
    ))
    story.append(Paragraph(
        "If your data acquisition software drops a packet, lags by 200 milliseconds, or miscalculates the pressure oscillation inside that "
        "combustion chamber, you won't know the engine is about to tear itself apart until you see the fireball on the monitor. "
        "This is the grand challenge that <b>ASTRA-TEST</b> (Aerospace Static Test Recording & Analysis) was built to solve. "
        "Today, we break down this system piece by piece: <b>what it is</b>, <b>what it offers</b>, <b>the logic and architecture behind it</b>, "
        "<b>the mathematical physics driving its algorithms</b>, and <b>its real-world industrial use cases</b>.",
        style_body
    ))
    story.append(Spacer(1, 8))

    # -------------------------------------------------------------------------
    # SECTION 1: THE BIG PICTURE
    # -------------------------------------------------------------------------
    story.append(Paragraph("1. The Big Picture: What is ASTRA-TEST?", style_h1))
    story.append(Paragraph(
        "At its core, <b>ASTRA-TEST</b> is a high-performance, real-time desktop telemetry suite and metrology workstation designed "
        "specifically for ground static testing of rocket engines, spacecraft thrusters, and turbomachinery. It bridges the physical realm "
        "of high-pressure fluids, violent combustion, and load-cell strains with the digital realm of real-time diagnostics and certified records.",
        style_body
    ))
    story.append(Paragraph("Why Not Excel, Jupyter Notebooks, or Generic Dashboards (Grafana)?", style_h2))
    story.append(Paragraph(
        "When students first encounter rocket telemetry, they often ask: <i>'Professor, why can't we just stream data into a Python script, "
        "plot it with Matplotlib, or look at a Grafana web dashboard?'</i> In mission-critical aerospace testing, generic tools fail for three reasons:",
        style_body
    ))

    fail_reasons = [
        "<b>1. Determinism and Sub-Millisecond Latency:</b> When an acoustic combustion instability starts developing at 600 Hz, an engine can destroy itself in under 50 milliseconds. Python garbage-collection pauses or browser WebSocket rendering lags will miss the emergency abort window.",
        "<b>2. Multi-Axis Metrology Decoupling:</b> When a rocket pushes against a test stand, the structural steel flexes. A load cell measuring vertical thrust also feels artificial side forces caused by mechanical bending. You cannot read raw sensor volts; you must perform real-time linear algebraic matrix decoupling (6x6 cross-talk matrix inversion).",
        "<b>3. Regulatory Non-Repudiation (ISO/IEC 17025 & RFC 8032):</b> In spaceflight qualification, test data is a legal artifact. If a rocket fails in flight, investigators demand mathematically verifiable proof that ground test telemetry was never edited. ASTRA-TEST cryptographically signs every dataset using Ed25519 asymmetric cryptography."
    ]
    for r in fail_reasons:
        story.append(Paragraph(f"• {r}", style_body))

    story.append(Spacer(1, 8))

    # -------------------------------------------------------------------------
    # SECTION 2: SYSTEM LOGIC & DATA FLOW
    # -------------------------------------------------------------------------
    story.append(Paragraph("2. System Logic: How Data Flows Through the Machine", style_h1))
    story.append(Paragraph(
        "Let us trace a single millivolt pulse from the physical transducer all the way to the operator's display through five distinct architectural stages:",
        style_body
    ))

    flow_data = [
        [
            Paragraph("<b>Stage</b>", style_table_header),
            Paragraph("<b>Subsystem / Module</b>", style_table_header),
            Paragraph("<b>Operational Description & Data Transformation</b>", style_table_header),
        ],
        [
            Paragraph("<b>1. Physical Domain</b>", style_table_cell),
            Paragraph("Transducers & Sensors<br/><font face='Courier'>contracts/sensor.py</font>", style_table_cell),
            Paragraph("Piezoresistive pressure transducers (Pc), Type-E cryogenic thermocouples (Temp), triaxial piezoelectric accelerometers (Vib), and strain gauge bridge load cells (Thrust).", style_table_cell),
        ],
        [
            Paragraph("<b>2. Hardware DAQ</b>", style_table_cell),
            Paragraph("ADC / PicoScope / NI-DAQmx<br/><font face='Courier'>acquisition/adapters/</font>", style_table_cell),
            Paragraph("Continuous voltage sampling (100 Hz to 25 kHz). Hardware analog antialiasing filters eliminate high-frequency out-of-band spectral noise.", style_table_cell),
        ],
        [
            Paragraph("<b>3. Ingestion Core</b>", style_table_cell),
            Paragraph("CsvReplay / DMA Buffers<br/><font face='Courier'>acquisition/chunk_buffer.py</font>", style_table_cell),
            Paragraph("Matrix unpivoting engine (<font face='Courier'>CsvImporter</font>) converts wide matrix tables into normalized immutable <font face='Courier'>MeasurementRecord</font> streams with 100% lossless reports.", style_table_cell),
        ],
        [
            Paragraph("<b>4. Processing Core</b>", style_table_cell),
            Paragraph("Engines & SQLite WAL<br/><font face='Courier'>storage/repository.py</font>", style_table_cell),
            Paragraph("Direct stream sink populates in-memory ring buffers. Background thread commits samples to SQLite WAL-mode database without locking analytics or UI threads.", style_table_cell),
        ],
        [
            Paragraph("<b>5. Presentation</b>", style_table_cell),
            Paragraph("PySide6 UI & Exporters<br/><font face='Courier'>ui/views/</font>, <font face='Courier'>reporting/</font>", style_table_cell),
            Paragraph("Renders live 60 FPS dial gauges and strip-charts. Exports certified ASAM MDF4 (.mf4) and Apache Parquet files with RFC 8032 Ed25519 digital signatures.", style_table_cell),
        ],
    ]
    t_flow = Table(flow_data, colWidths=[1.3 * inch, 1.8 * inch, 4.1 * inch])
    t_flow.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY),
        ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_LIGHT, COLOR_SURFACE]),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_flow)
    story.append(Spacer(1, 10))

    # -------------------------------------------------------------------------
    # SECTION 3: THE MATHEMATICAL FOUNDATIONS
    # -------------------------------------------------------------------------
    story.append(PageBreak())
    story.append(Paragraph("3. The Mathematical Foundations: The Seven Pillars", style_h1))
    story.append(Paragraph(
        "Inside ASTRA-TEST's analytics modules, data science meets physical rocket dynamics. Seven distinct mathematical pillars govern the system:",
        style_body
    ))

    # Pillar 1
    story.append(Paragraph("Pillar 1: Sensor Calibration Polynomials & ADC Conversion", style_h2))
    story.append(Paragraph(
        "Sensors output analog electrical potential (volts or millivolts). To convert raw voltages <i>x</i> into physical engineering units <i>y</i>, "
        "ASTRA-TEST applies polynomial calibration equations:",
        style_body
    ))
    callout_p1 = [
        [Paragraph("<b>Calibration Polynomial:</b> &nbsp;&nbsp; <i>y</i> = <i>a</i><sub>0</sub> + <i>a</i><sub>1</sub> <i>x</i> + <i>a</i><sub>2</sub> <i>x</i><sup>2</sup> + ... + <i>a<sub>n</sub></i> <i>x<sup>n</sup></i>", style_equation)],
        [Paragraph("<b>Linear Pressure Formula:</b> &nbsp;&nbsp; <i>P</i>(<i>V</i>) = <i>P</i><sub>min</sub> + [ (<i>P</i><sub>max</sub> - <i>P</i><sub>min</sub>) / (<i>V</i><sub>max</sub> - <i>V</i><sub>min</sub>) ] · (<i>V</i> - <i>V</i><sub>min</sub>)", style_equation)],
    ]
    t_p1 = Table(callout_p1, colWidths=[7.2 * inch])
    t_p1.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), COLOR_SURFACE),
        ("BOX", (0, 0), (-1, -1), 1, COLOR_SECONDARY),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_p1)
    story.append(Spacer(1, 6))

    # Pillar 2
    story.append(Paragraph("Pillar 2: Nyquist-Shannon Sampling Theorem & Anti-Aliasing", style_h2))
    story.append(Paragraph(
        "To faithfully reconstruct an analog dynamic signal containing frequencies up to <i>f</i><sub>max</sub> without frequency distortion, "
        "the sampling rate <i>f<sub>s</sub></i> must satisfy the Nyquist-Shannon criterion:",
        style_body
    ))
    callout_p2 = [
        [Paragraph("<b>Nyquist Sampling Criterion:</b> &nbsp;&nbsp; <i>f<sub>s</sub></i> &gt; 2 · <i>f</i><sub>max</sub> &nbsp;&nbsp;&nbsp;&nbsp;|&nbsp;&nbsp;&nbsp;&nbsp; <b>Nyquist Limit:</b> <i>f</i><sub>Nyquist</sub> = <i>f<sub>s</sub></i> / 2", style_equation)],
        [Paragraph("<b>Aliasing Faux Frequency:</b> &nbsp;&nbsp; <i>f</i><sub>alias</sub> = | <i>f</i><sub>true</sub> - <i>k</i> · <i>f<sub>s</sub></i> |", style_equation)],
    ]
    t_p2 = Table(callout_p2, colWidths=[7.2 * inch])
    t_p2.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), COLOR_SURFACE),
        ("BOX", (0, 0), (-1, -1), 1, COLOR_SECONDARY),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_p2)
    story.append(Paragraph(
        "<i>Example:</i> If a combustion chamber vibrates at 125 Hz, but the DAQ samples at only 100 Hz, the Nyquist limit is 50 Hz. "
        "The signal aliases to |125 - 100| = 25 Hz. The software would show a gentle 25 Hz wave while the engine is actually experiencing "
        "destructive 125 Hz acoustic tearing. ASTRA-TEST enforces hardware antialiasing filters and validates sample rates.",
        style_body
    ))
    story.append(Spacer(1, 6))

    # Pillar 3
    story.append(Paragraph("Pillar 3: Discrete Fourier Transform (DFT) & Welch PSD", style_h2))
    story.append(Paragraph(
        "To identify resonant acoustic modes buried inside raw telemetry, ASTRA-TEST transforms the time-domain signal <i>x</i>[<i>n</i>] into the frequency domain <i>X</i>[<i>k</i>]:",
        style_body
    ))
    callout_p3 = [
        [Paragraph("<b>Discrete Fourier Transform:</b> &nbsp;&nbsp; <i>X</i>[<i>k</i>] = ∑<sub><i>n</i>=0</sub><sup><i>N</i>-1</sup> <i>x</i>[<i>n</i>] · <i>e</i><sup>-<i>j</i> (2π / <i>N</i>) <i>k</i> <i>n</i></sup>, &nbsp;&nbsp; <i>k</i> = 0, 1, ..., <i>N</i>-1", style_equation)],
        [Paragraph("<b>Hann Window Function:</b> &nbsp;&nbsp; <i>w</i>[<i>n</i>] = 0.5 · [ 1 - cos( (2π <i>n</i>) / (<i>N</i> - 1) ) ]", style_equation)],
        [Paragraph("<b>Coherent Gain Correction:</b> &nbsp;&nbsp; <i>G</i><sub>coherent</sub> = (1 / <i>N</i>) ∑<sub><i>n</i>=0</sub><sup><i>N</i>-1</sup> <i>w</i>[<i>n</i>] = 0.5 &nbsp;&nbsp;&rArr;&nbsp;&nbsp; <b>True Amplitude:</b> <i>A</i>[<i>k</i>] = (2 · |<i>X</i>[<i>k</i>]|) / (<i>N</i> · <i>G</i><sub>coherent</sub>)", style_equation)],
    ]
    t_p3 = Table(callout_p3, colWidths=[7.2 * inch])
    t_p3.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), COLOR_SURFACE),
        ("BOX", (0, 0), (-1, -1), 1, COLOR_SECONDARY),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_p3)
    story.append(Spacer(1, 6))

    # Pillar 4
    story.append(Paragraph("Pillar 4: Acoustic Combustion Instability (Chug, Buzz, Screech)", style_h2))
    story.append(Paragraph(
        "Inside <font face='Courier'>combustion_instability.py</font>, dynamic pressure fluctuations (<i>P'</i> = <i>P<sub>c</sub></i> - <i>P&#772;<sub>c</sub></i>) are tracked against steady chamber pressure:",
        style_body
    ))
    callout_p4 = [
        [Paragraph("<b>Fluctuation Ratio:</b> &nbsp;&nbsp; Fluctuation Ratio (%) = [ Δ<i>P</i><sub>peak-to-peak</sub> / <i>P&#772;<sub>c</sub></i> ] · 100% &nbsp;&nbsp;&nbsp;&nbsp;(Trip Threshold = 5.0%)", style_equation)],
        [Paragraph("<b>Transverse 1T Screech Cavity Mode:</b> &nbsp;&nbsp; <i>f</i><sub>1T</sub> = (α<sub>1,1</sub> · <i>a</i><sub>gas</sub>) / (π · <i>D</i>) &nbsp;&nbsp;&nbsp;&nbsp;(where α<sub>1,1</sub> &approx; 1.841, <i>a</i><sub>gas</sub> = √(γ <i>R</i> <i>T</i>))", style_equation)],
    ]
    t_p4 = Table(callout_p4, colWidths=[7.2 * inch])
    t_p4.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), COLOR_SURFACE),
        ("BOX", (0, 0), (-1, -1), 1, COLOR_DANGER),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_p4)
    story.append(Paragraph(
        "<b>Acoustic Regimes:</b><br/>"
        "• <b>Chugging (10 - 150 Hz):</b> Feed-system coupling with chamber pressure delay.<br/>"
        "• <b>Buzzing (150 - 1000 Hz):</b> Injector quarter-wave acoustic cavity resonance.<br/>"
        "• <b>Screech (&gt; 1000 Hz):</b> High-frequency transverse/tangential acoustic standing waves capable of burning through chamber walls.",
        style_body
    ))
    story.append(Spacer(1, 6))

    # Pillar 5
    story.append(Paragraph("Pillar 5: Multi-Axis Thrust Decoupling (6x6 Matrix Algebra)", style_h2))
    story.append(Paragraph(
        "Inside <font face='Courier'>thrust_stand_decoupler.py</font>, raw 6-channel load-cell strain bridge voltages are decoupled into orthogonal forces and moments:",
        style_body
    ))
    callout_p5 = [
        [Paragraph("<b>Decoupling Matrix Equation:</b> &nbsp;&nbsp; <b>F</b> = [ <i>F<sub>x</sub></i>, <i>F<sub>y</sub></i>, <i>F<sub>z</sub></i>, <i>M<sub>x</sub></i>, <i>M<sub>y</sub></i>, <i>M<sub>z</sub></i> ]<sup><i>T</i></sup> = <b>C</b><sub>effective</sub> · ( <b>S</b><sub>live</sub> - <b>S</b><sub>tare</sub> )", style_equation)],
        [Paragraph("<b>Normalized Bridge Signal:</b> &nbsp;&nbsp; <b>S</b> = ( <b>V</b> / <i>V</i><sub>excitation</sub> ) · 1000 &nbsp;[mV/V] &nbsp;&nbsp;&nbsp;&nbsp;|&nbsp;&nbsp;&nbsp;&nbsp; <b>Side Force:</b> <i>F</i><sub>side</sub> = √( <i>F<sub>x</sub></i><sup>2</sup> + <i>F<sub>y</sub></i><sup>2</sup> )", style_equation)],
        [Paragraph("<b>Thrust Misalignment Angle:</b> &nbsp;&nbsp; &theta; = arctan( <i>F</i><sub>side</sub> / |<i>F<sub>z</sub></i>| ) · (180 / π) &nbsp;&nbsp;[degrees] &nbsp;&nbsp;&nbsp;&nbsp;(Target: &theta; &lt; 0.5°)", style_equation)],
    ]
    t_p5 = Table(callout_p5, colWidths=[7.2 * inch])
    t_p5.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), COLOR_SURFACE),
        ("BOX", (0, 0), (-1, -1), 1, COLOR_SECONDARY),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_p5)
    story.append(Spacer(1, 6))

    # Pillar 6
    story.append(Paragraph("Pillar 6: Rocket Propulsion Figures of Merit & Ballistics", style_h2))
    story.append(Paragraph(
        "Inside <font face='Courier'>rocket_propulsion.py</font>, fundamental propulsion figures of merit are evaluated:",
        style_body
    ))
    callout_p6 = [
        [Paragraph("<b>Total Delivered Impulse:</b> &nbsp;&nbsp; <i>I</i><sub>tot</sub> = ∫<sub>0</sub><sup><i>t</i><sub>final</sub></sup> <i>F<sub>z</sub></i>(<i>t</i>) <i>dt</i> &approx; ∑<sub><i>i</i>=1</sub><sup><i>N</i>-1</sup> [ (<i>F<sub>i</sub></i> + <i>F</i><sub><i>i</i>+1</sub>) / 2 ] · (<i>t</i><sub><i>i</i>+1</sub> - <i>t<sub>i</sub></i>) &nbsp;&nbsp;[N·s]", style_equation)],
        [Paragraph("<b>Specific Impulse:</b> &nbsp;&nbsp; <i>I</i><sub>sp</sub> = <i>F<sub>z</sub></i> / ( <i>m&#775;</i><sub>total</sub> · <i>g</i><sub>0</sub> ) &nbsp;&nbsp;[s] &nbsp;&nbsp;&nbsp;&nbsp;(where <i>g</i><sub>0</sub> = 9.80665 m/s², <i>m&#775;</i><sub>total</sub> = <i>m&#775;</i><sub>ox</sub> + <i>m&#775;</i><sub>fuel</sub>)", style_equation)],
        [Paragraph("<b>Characteristic Velocity:</b> &nbsp;&nbsp; <i>c</i>* = ( <i>P<sub>c</sub></i> · <i>A<sub>t</sub></i> ) / <i>m&#775;</i><sub>total</sub> &nbsp;&nbsp;[m/s] &nbsp;&nbsp;&nbsp;&nbsp;|&nbsp;&nbsp;&nbsp;&nbsp; <b>Combustion Efficiency:</b> &eta;<sub><i>c</i>*</sub> = ( <i>c</i>*<sub>actual</sub> / <i>c</i>*<sub>theoretical</sub> ) · 100%", style_equation)],
        [Paragraph("<b>Injector Stiffness Ratio:</b> &nbsp;&nbsp; ( Δ<i>P</i><sub>inj</sub> / <i>P<sub>c</sub></i> ) · 100% &ge; 15.0% &nbsp;&nbsp;&nbsp;&nbsp;(Suppresses feedline chug coupling)", style_equation)],
    ]
    t_p6 = Table(callout_p6, colWidths=[7.2 * inch])
    t_p6.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), COLOR_SURFACE),
        ("BOX", (0, 0), (-1, -1), 1, COLOR_SECONDARY),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_p6)
    story.append(Spacer(1, 6))

    # Pillar 7
    story.append(Paragraph("Pillar 7: Metrology & The GUM Uncertainty Budget (ISO/IEC Guide 98-3)", style_h2))
    story.append(Paragraph(
        "Inside <font face='Courier'>uncertainty_engine.py</font>, measurement uncertainty is rigorously propagated per ISO/IEC 17025:",
        style_body
    ))
    callout_p7 = [
        [Paragraph("<b>Type A Statistical Uncertainty:</b> &nbsp;&nbsp; <i>u<sub>A</sub></i> = <i>s</i> / √<i>N</i> = √[ (1 / (<i>N</i>(<i>N</i>-1))) ∑<sub><i>i</i>=1</sub><sup><i>N</i></sup> (<i>x<sub>i</sub></i> - <i>x&#772;</i>)<sup>2</sup> ]", style_equation)],
        [Paragraph("<b>Type B Calibration Divisors:</b> &nbsp;&nbsp; Rectangular: <i>u<sub>B</sub></i> = Δ / √3 &nbsp;|&nbsp; Triangular: <i>u<sub>B</sub></i> = Δ / √6 &nbsp;|&nbsp; U-Shaped: <i>u<sub>B</sub></i> = Δ / √2", style_equation)],
        [Paragraph("<b>Combined Standard Uncertainty:</b> &nbsp;&nbsp; <i>u<sub>c</sub></i> = √[ <i>u<sub>A</sub></i><sup>2</sup> + ∑<sub><i>i</i>=1</sub><sup><i>M</i></sup> (<i>c<sub>i</sub></i> · <i>u</i><sub><i>B</i>,<i>i</i></sub>)<sup>2</sup> ]", style_equation)],
        [Paragraph("<b>Welch-Satterthwaite Effective DoF:</b> &nbsp;&nbsp; &nu;<sub>eff</sub> = <i>u<sub>c</sub></i><sup>4</sup> / ∑<sub><i>i</i>=1</sub><sup><i>M</i></sup> [ (<i>c<sub>i</sub></i> · <i>u<sub>i</sub></i>)<sup>4</sup> / &nu;<sub><i>i</i></sub> ]", style_equation)],
        [Paragraph("<b>Expanded Uncertainty:</b> &nbsp;&nbsp; <i>U</i><sub>95%</sub> = <i>k</i> · <i>u<sub>c</sub></i> &nbsp;&nbsp;(<i>k</i> = 2.0 for 95.45% confidence interval)", style_equation)],
    ]
    t_p7 = Table(callout_p7, colWidths=[7.2 * inch])
    t_p7.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), COLOR_SURFACE),
        ("BOX", (0, 0), (-1, -1), 1, COLOR_SECONDARY),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_p7)
    story.append(Spacer(1, 10))

    # -------------------------------------------------------------------------
    # SECTION 4: WHAT ASTRA-TEST HAS TO OFFER
    # -------------------------------------------------------------------------
    story.append(PageBreak())
    story.append(Paragraph("4. What ASTRA-TEST Has to Offer (The Feature Suite)", style_h1))
    story.append(Paragraph(
        "ASTRA-TEST provides eleven dedicated operator views styled in a high-contrast AstroBase aerospace theme:",
        style_body
    ))

    views_data = [
        [
            Paragraph("<b>View Name</b>", style_table_header),
            Paragraph("<b>Primary Function</b>", style_table_header),
            Paragraph("<b>Key Technical Capabilities</b>", style_table_header),
        ],
        [
            Paragraph("<b>01. Operations Console</b>", style_table_cell),
            Paragraph("Live Test Stand Command", style_table_cell),
            Paragraph("Master dial gauges, live strip-charts, countdown sequencing, emergency e-stop status, 60 FPS rendering.", style_table_cell),
        ],
        [
            Paragraph("<b>02. Sources & Acquisition</b>", style_table_cell),
            Paragraph("Hardware & Replay Hub", style_table_cell),
            Paragraph("Connects to NI-DAQmx, PicoScope, CSV Replay; displays SHA-256 digests and schema previews.", style_table_cell),
        ],
        [
            Paragraph("<b>03. Sensor Registry</b>", style_table_cell),
            Paragraph("Metrology Asset Tracking", style_table_cell),
            Paragraph("Database of pressure transducers, load cells, thermocouples, and calibration polynomial curves.", style_table_cell),
        ],
        [
            Paragraph("<b>04. Alarm & Redline Centre</b>", style_table_cell),
            Paragraph("Active Safety Monitoring", style_table_cell),
            Paragraph("Configurable warning/critical thresholds, rate-of-change (dP/dt) limiters, latching safety trips.", style_table_cell),
        ],
        [
            Paragraph("<b>05. Run Analysis & Spectral</b>", style_table_cell),
            Paragraph("Post-Test DSP Studio", style_table_cell),
            Paragraph("FFT spectral decomposition, Welch PSD, Chug/Buzz band energy, acoustic cavity frequency tracking.", style_table_cell),
        ],
        [
            Paragraph("<b>06. Run Comparison</b>", style_table_cell),
            Paragraph("Cross-Test Benchmarking", style_table_cell),
            Paragraph("Multi-run overlay comparison (e.g. Run-01 vs Run-15) to detect injector erosion and c* degradation.", style_table_cell),
        ],
        [
            Paragraph("<b>07. Test Runs Archive</b>", style_table_cell),
            Paragraph("Historical Data Vault", style_table_cell),
            Paragraph("Searchable database of completed hot-fire runs with full provenance manifests and annotations.", style_table_cell),
        ],
        [
            Paragraph("<b>08. Materials Registry</b>", style_table_cell),
            Paragraph("Cryogenic & Metal Metrology", style_table_cell),
            Paragraph("Material properties (Inconel, Monel, Copper-C18150, LOX, LNG) for thermal stress and fatigue limits.", style_table_cell),
        ],
        [
            Paragraph("<b>09. ML Advisory & Anomalies</b>", style_table_cell),
            Paragraph("Predictive Prognostics", style_table_cell),
            Paragraph("Unsupervised Isolation Forests and Z-score anomaly detection flagging early transducer degradation.", style_table_cell),
        ],
        [
            Paragraph("<b>10. ML Model Cards</b>", style_table_cell),
            Paragraph("Machine Learning Lineage", style_table_cell),
            Paragraph("Model governance, training dataset provenance, F1 scores, false-alarm rate audits, and lineage hashes.", style_table_cell),
        ],
        [
            Paragraph("<b>11. Admin & Audit Trail</b>", style_table_cell),
            Paragraph("Cryptographic Compliance", style_table_cell),
            Paragraph("RFC 8032 Ed25519 digital signature generation, ASAM MDF4 / Parquet export, immutable SQLite WAL logs.", style_table_cell),
        ],
    ]
    t_views = Table(views_data, colWidths=[1.6 * inch, 1.8 * inch, 3.8 * inch])
    t_views.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY),
        ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_LIGHT, COLOR_SURFACE]),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(t_views)
    story.append(Spacer(1, 10))

    # -------------------------------------------------------------------------
    # SECTION 5: REAL-WORLD ENGINEERING USE CASES
    # -------------------------------------------------------------------------
    story.append(Paragraph("5. Real-World Engineering Use Cases", style_h1))

    # Use Case 1
    story.append(Paragraph("Use Case 1: Detecting an Acoustic Chug Before an Engine Explodes", style_h2))
    story.append(Paragraph(
        "• <b>The Scenario:</b> During a 20-second static hot-fire of a methane/LOX engine, ice partially obstructs a propellant feedline valve at <i>t</i> = 8.2 s.<br/>"
        "• <b>What Happens Physically:</b> Propellant flow drops, causing chamber pressure <i>P<sub>c</sub></i> to drop. The pressure drop causes fuel to rush in, triggering an acoustic chug oscillation at 22.5 Hz.<br/>"
        "• <b>How ASTRA-TEST Responds:</b> <font face='Courier'>combustion_instability.py</font> extracts a 512-sample sliding window of dynamic pressure. The Welch PSD detects an amplitude spike of 30.18 kPa centered at 22.53 Hz. The fluctuation ratio hits 6.2% (exceeding the 5.0% safety limit). The Alarm Centre triggers an automated abort trip in under 15 milliseconds, safely shutting down the engine before the injector face melts.",
        style_body
    ))

    # Use Case 2
    story.append(Paragraph("Use Case 2: Multi-Axis Thrust Decoupling on a New Engine Gimbal", style_h2))
    story.append(Paragraph(
        "• <b>The Scenario:</b> A new rocket engine is placed on a test stand to verify whether its thrust vector points straight down (Z-axis).<br/>"
        "• <b>What Happens Physically:</b> The vertical load cell measures 28.7 kN. However, horizontal load cells measure raw voltages suggesting 1.2 kN of side force. Is the engine crooked, or is the test stand bending?<br/>"
        "• <b>How ASTRA-TEST Responds:</b> <font face='Courier'>thrust_stand_decoupler.py</font> multiplies the 6-component raw voltage vector by the calibrated 6x6 decoupling matrix <b>C</b>. It separates true mechanical side force from structural cross-talk, revealing that the true side force is only 0.18 kN, producing a misalignment angle &theta; = 0.36° (within the allowable 0.5° launch envelope).",
        style_body
    ))

    # Use Case 3
    story.append(Paragraph("Use Case 3: Cryogenic Chilldown & Water-Hammer Surge Protection", style_h2))
    story.append(Paragraph(
        "• <b>The Scenario:</b> Liquid nitrogen is pumped through feedlines to cool the hardware down to -180°C prior to ignition. At shutdown, high-speed valves close in 35 milliseconds.<br/>"
        "• <b>What Happens Physically:</b> Propellant traveling at 15 m/s hits closed valve gates, causing a hydraulic Joukowsky water-hammer shockwave.<br/>"
        "• <b>How ASTRA-TEST Responds:</b> <font face='Courier'>cryogenic_engine.py</font> tracks the thermocouple chilldown rate, verifying that film-boiling has ended and the injector dome has reached -182.9°C. At cutoff, the high-rate DAQ captures the +480 kPa water-hammer pressure spike, while the material stress engine verifies that transient stress remained safely below the yield strength of the stainless-steel manifold.",
        style_body
    ))
    story.append(Spacer(1, 8))

    # -------------------------------------------------------------------------
    # SECTION 6: SUMMARY: KEY TAKEAWAYS FOR STUDENTS
    # -------------------------------------------------------------------------
    story.append(Paragraph("6. Summary: Key Takeaways for Students", style_h1))
    story.append(Paragraph(
        "When you build software for aerospace or mission-critical industries, remember these four golden rules embodied in ASTRA-TEST:",
        style_body
    ))
    takeaways = [
        "<b>1. Physics First, Code Second:</b> You cannot write effective telemetry software without understanding the physics of the sensors (thermocouple time constants, load-cell cross-talk, acoustic resonance).",
        "<b>2. Respect the Nyquist Limit:</b> Never process or filter digital signals without knowing your sampling frequency (<i>f<sub>s</sub></i>) and the bandwidth of your physical phenomena.",
        "<b>3. Quantify Your Ignorance (GUM Uncertainty):</b> In real-world data science, a number without an uncertainty budget is an assumption, not a measurement. Always compute <i>u<sub>c</sub></i> and <i>U</i><sub>95%</sub>.",
        "<b>4. Architect for Determinism and Auditability:</b> Real-time data streams must never block on disk I/O; decouple ingestion threads with ring buffers and WAL-mode databases, and sign data with cryptographic hashes to ensure absolute trust."
    ]
    for t in takeaways:
        story.append(Paragraph(f"• {t}", style_body))

    story.append(Spacer(1, 10))

    # -------------------------------------------------------------------------
    # SECTION 7: HOW ASTRA-TEST EMPOWERS ASTROBASE
    # -------------------------------------------------------------------------
    story.append(PageBreak())
    story.append(Paragraph("7. How ASTRA-TEST Directly Empowers Astrobase Space Technologies", style_h1))
    story.append(HRFlowable(width="100%", thickness=1.5, color=COLOR_ACCENT, spaceAfter=8))

    # AstroBase Context Box
    ab_meta = [
        [
            Paragraph("<b>Entity:</b>", style_meta_label),
            Paragraph("<font color='#0284c7'><b>Astrobase Space Technologies</b></font> (Bengaluru & Anantapur, India)", style_meta_val),
        ],
        [
            Paragraph("<b>Flagship Project:</b>", style_meta_label),
            Paragraph("<b>EVEREST</b> — 800 kN (~80-Tonne Thrust) Full-Flow Staged Combustion (FFSC) Methalox Rocket Engine", style_meta_val),
        ],
        [
            Paragraph("<b>Testing Infrastructure:</b>", style_meta_label),
            Paragraph("360-Acre Static Hot-Fire & Stage-Level Test Facility (Anantapur, Andhra Pradesh)", style_meta_val),
        ],
        [
            Paragraph("<b>Regulatory Context:</b>", style_meta_label),
            Paragraph("IN-SPACe Technology Adoption Fund (TAF) & Orbital Launch Qualification (Target: 2028)", style_meta_val),
        ],
    ]
    t_ab_meta = Table(ab_meta, colWidths=[1.8 * inch, 5.4 * inch])
    t_ab_meta.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), COLOR_SURFACE),
        ("BOX", (0, 0), (-1, -1), 1, COLOR_SECONDARY),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(t_ab_meta)
    story.append(Spacer(1, 8))

    story.append(Paragraph("The Core Challenge Facing Astrobase", style_h2))
    story.append(Paragraph(
        "Astrobase is undertaking one of the most ambitious engineering feats in global aerospace: developing the <b>EVEREST engine</b>, "
        "India's first privately developed <b>Full-Flow Staged Combustion (FFSC) Methalox (Liquid Oxygen + Liquid Methane)</b> rocket engine. "
        "Globally, only two entities have ever successfully brought FFSC engines to test stands: <b>SpaceX (Raptor)</b> and <b>historical Soviet research bureaus (RD-270)</b>. "
        "The physics of an FFSC Methalox engine are unforgiving:<br/>"
        "• It operates <b>dual pre-burners</b> (one oxygen-rich, one fuel-rich) that fully gasify 100% of the propellants before injecting them into the main combustion chamber.<br/>"
        "• Main chamber pressures exceed <b>150 to 250 bar (15 - 25 MPa)</b>, generating extreme heat fluxes and intense acoustic power.<br/>"
        "• Liquid methane (CH<sub>4</sub>) and liquid oxygen (LO<sub>2</sub>) are cryogenic fluids operating near boiling points, prone to two-phase flow cavitation and water-hammer shockwaves.<br/>"
        "At their 360-acre test facility in Anantapur, Astrobase engineers cannot rely on generic lab software (LabVIEW, Python scripts, or generic web dashboards). "
        "They require a <b>deterministic, metrologically certified aerospace telemetry platform</b>.",
        style_body
    ))
    story.append(Spacer(1, 6))

    # Five critical capabilities
    story.append(Paragraph("Five Critical Capabilities Tailored to Astrobase's Mission", style_h2))

    ab_caps = [
        ("1. Acoustic Instability & Chug Suppression in the FFSC Cycle",
         "In a full-flow staged combustion engine, the oxidizer-rich preburner, the fuel-rich preburner, dual turbopumps, and the main combustion chamber are coupled into a continuous, high-pressure thermodynamic loop.<br/>"
         "• <b>The Hazard:</b> If a combustion oscillation develops in the main chamber, it can back-propagate into the pre-burners through the gaseous propellant feed lines. A low-frequency chug (20 - 100 Hz) or high-frequency acoustic screech (&gt; 1,000 Hz) can destroy an 800 kN thrust chamber in under 40 milliseconds.<br/>"
         "• <b>How ASTRA-TEST Helps:</b> The <font face='Courier'>combustion_instability.py</font> engine executes continuous Welch Power Spectral Density (PSD) decomposition on high-frequency dynamic pressure sensors. It tracks the injector stiffness ratio (Δ<i>P</i><sub>inj</sub> / <i>P<sub>c</sub></i> &ge; 15.0%), verifying that the injector pressure drop remains stiff enough to isolate chamber acoustics from pre-burner feed lines. If dynamic pressure fluctuations exceed 5.0% of steady <i>P<sub>c</sub></i>, ASTRA-TEST issues an automated abort trip in under 10 milliseconds, preventing catastrophic engine loss."),

        ("2. 800 kN Multi-Axis Thrust Decoupling at the Anantapur Stand",
         "Astrobase's Anantapur facility will test rocket engines delivering up to 800,000 Newtons (~80 tonnes) of thrust.<br/>"
         "• <b>The Hazard:</b> At 800 kN, the test stand steel structure flexes under load. A single load cell measuring vertical thrust (<i>F<sub>z</sub></i>) experiences cross-talk from stand deflection, producing artificial side forces. Furthermore, hot exhaust plumes heat the test structure, causing thermal drift in strain gauge bridges.<br/>"
         "• <b>How ASTRA-TEST Helps:</b> The <font face='Courier'>thrust_stand_decoupler.py</font> engine applies a calibrated 6x6 decoupling matrix <b>C</b> to the 6-component bridge voltage vector: <b>F</b> = <b>C</b><sub>effective</sub> · (<b>S</b><sub>live</sub> - <b>S</b><sub>tare</sub>). It compensates for ambient temperature drift using the Temperature Coefficient of Sensitivity (TCS). It calculates the precise thrust vector misalignment angle &theta; = arctan(√(<i>F<sub>x</sub></i><sup>2</sup> + <i>F<sub>y</sub></i><sup>2</sup>) / |<i>F<sub>z</sub></i>|), proving to Astrobase flight guidance engineers whether the EVEREST engine's thrust line is centered within launch tolerance (&theta; &lt; 0.5°), or whether nozzle gimbal calibration is required."),

        ("3. Cryogenic Methalox Chilldown & Turbopump Protection",
         "Liquid methane and liquid oxygen must be handled with extreme care before an FFSC engine can ignite.<br/>"
         "• <b>The Hazard:</b> If high-pressure turbopumps are spun up while liquid methane or LOX is still boiling inside the volutes or impellers, the resulting vapor cavitation will destroy high-speed turbopump bearings in less than a second. Additionally, rapid valve closures cause hydraulic Joukowsky water-hammer shockwaves: Δ<i>P</i><sub>hammer</sub> = &rho; · <i>a</i> · Δ<i>v</i>.<br/>"
         "• <b>How ASTRA-TEST Helps:</b> The <font face='Courier'>cryogenic_engine.py</font> module monitors feedline thermocouples through the complete two-phase boiling regime (film boiling, transition boiling, and nucleate boiling down to -182.9°C for LOX and -161.5°C for methane). ASTRA-TEST enforces an automated 'Go-for-Chill' interlock: the hotfire ignition sequencer cannot trigger until feedline temperatures stabilize in the single-phase subcooled liquid regime. At engine cutoff, high-rate DAQ tracks the water-hammer pressure surge against material yield limits to protect expensive 3D-printed manifolds."),

        ("4. Rapid Reusability & Multi-Run Degradation Tracking",
         "Astrobase's core commercial goal is rapid reusability—flying the same rocket booster dozens of times to drastically lower launch costs.<br/>"
         "• <b>The Hazard:</b> EVEREST utilizes metal 3D-printed copper-alloy combustion liners with high-pressure regenerative cooling channels. Over repeated firings, thermal cycling and acoustic vibrations cause subtle micro-cracking, injector orifice erosion, and throat creep.<br/>"
         "• <b>How ASTRA-TEST Helps:</b> The <font face='Courier'>run_comparison.py</font> engine performs automated multi-run overlay benchmarking (e.g. comparing Test Run 1 against Test Run 15). It tracks micro-drifts in Characteristic Velocity (<i>c</i>*) and Combustion Efficiency (&eta;<sub><i>c</i>*</sub>): <i>c</i>* = (<i>P<sub>c</sub></i> <i>A<sub>t</sub></i>) / <i>m&#775;</i><sub>total</sub>, &eta;<sub><i>c</i>*</sub> = (<i>c</i>*<sub>actual</sub> / <i>c</i>*<sub>theoretical</sub>) · 100%. A drop of even 1.5% in &eta;<sub><i>c</i>*</sub> or an unexpected shift in throat area <i>A<sub>t</sub></i> alerts engineers to nozzle throat erosion long before structural failure occurs on the test stand."),

        ("5. Regulatory Certification with IN-SPACe & Launch Insurers",
         "To launch an orbital rocket from Indian soil by 2028, Astrobase must qualify its propulsion systems under regulatory oversight of IN-SPACe (Indian National Space Promotion and Authorization Centre), ISRO safety boards, and global launch insurance underwriters.<br/>"
         "• <b>The Hazard:</b> Raw CSV files or spreadsheet graphs are easily modified and lack metrological traceability. Regulatory audits reject uncalibrated data or datasets without formal uncertainty budgets.<br/>"
         "• <b>How ASTRA-TEST Helps:</b> GUM Uncertainty Budgets (ISO/IEC Guide 98-3): ASTRA-TEST's <font face='Courier'>uncertainty_engine.py</font> automatically calculates Type A statistical scatter (<i>u<sub>A</sub></i>) and Type B calibration tolerances (<i>u<sub>B</sub></i>), generating expanded uncertainty bounds (<i>U</i><sub>95%</sub>) for every certified test certificate. Cryptographic Non-Repudiation (RFC 8032 Ed25519): Every static fire dataset exported by ASTRA-TEST (<font face='Courier'>digital_signature.py</font>) is digitally signed with an asymmetric Ed25519 cryptographic key, providing IN-SPACe with mathematically unalterable proof of performance.")
    ]

    for title, desc in ab_caps:
        story.append(Paragraph(f"<b>{title}</b>", style_h3))
        story.append(Paragraph(desc, style_body))
        story.append(Spacer(1, 4))

    # Brand Alignment
    story.append(Paragraph("Brand & Operational Alignment", style_h2))
    story.append(Paragraph(
        "ASTRA-TEST is not a generic off-the-shelf tool; its entire interface has been customized to the <b>AstroBase Design System</b> (astrobase.in):<br/>"
        "• <b>Zero Cognitive Fatigue:</b> Deep pitch-void black canvas (<font face='Courier'>#020203</font>), carbon cards (<font face='Courier'>#111111</font>), and crisp telemetry amber (<font face='Courier'>#ffb829</font>) provide maximum visual contrast in high-stress bunker environments during 24-hour test campaigns.<br/>"
        "• <b>Industrial Monospace Precision:</b> Strict 1px hairline grids and monospace numeric readouts give test engineers instant, unambiguous legibility across multi-monitor control arrays.",
        style_body
    ))
    story.append(Spacer(1, 8))

    # Summary Table
    story.append(Paragraph("Summary: Astrobase Engineering Alignment Matrix", style_h2))
    ab_table_data = [
        [
            Paragraph("<b>Astrobase Engineering Need</b>", style_table_header),
            Paragraph("<b>How ASTRA-TEST Solves It</b>", style_table_header),
        ],
        [
            Paragraph("<b>Full-Flow Staged Combustion Safety</b>", style_table_cell),
            Paragraph("High-speed FFT tracking of Chug (22.5 Hz), Buzz (36.0 Hz), and Screech with 10 ms automated abort triggers.", style_table_cell),
        ],
        [
            Paragraph("<b>800 kN Static Fire Stand (Anantapur)</b>", style_table_cell),
            Paragraph("6-DoF force decoupling matrix resolving structural cross-talk and measuring nozzle alignment angle (&theta; &lt; 0.5°).", style_table_cell),
        ],
        [
            Paragraph("<b>Methalox Cryogenic Handling</b>", style_table_cell),
            Paragraph("Thermocouple Leidenfrost transition tracking to prevent turbopump cavitation and water-hammer damage.", style_table_cell),
        ],
        [
            Paragraph("<b>Engine Reusability Qualification</b>", style_table_cell),
            Paragraph("Cross-run comparison tracking <i>c</i>*, combustion efficiency (&eta;<sub><i>c</i>*</sub>), and throat erosion over 50+ hot-fire cycles.", style_table_cell),
        ],
        [
            Paragraph("<b>IN-SPACe Orbital Licensing</b>", style_table_cell),
            Paragraph("ISO 17025 / GUM uncertainty budgets (<i>U</i><sub>95%</sub>) and RFC 8032 Ed25519 asymmetric cryptographic signing.", style_table_cell),
        ],
    ]
    t_ab = Table(ab_table_data, colWidths=[2.6 * inch, 4.6 * inch])
    t_ab.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), COLOR_PRIMARY),
        ("GRID", (0, 0), (-1, -1), 0.5, COLOR_BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [COLOR_LIGHT, COLOR_SURFACE]),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_ab)
    story.append(Spacer(1, 14))

    # Concluding Sentence
    story.append(HRFlowable(width="100%", thickness=1, color=COLOR_ACCENT, spaceAfter=8))
    story.append(Paragraph(
        "<b>By deploying ASTRA-TEST, Astrobase Space Technologies bridges the gap between hardware engineering and mission control—giving their team the mathematical precision, deterministic speed, and regulatory assurance needed to bring the EVEREST engine to orbital flight by 2028.</b>",
        style_body_bold
    ))

    # Build PDF
    doc.build(story, canvasmaker=NumberedCanvas)
    print(f"Successfully generated PDF: {output_path}")

if __name__ == "__main__":
    out_pdf = Path("reports/manual/ASTRA_TEST_Lecture_Notes_Demystifying_AstroBase.pdf")
    build_lecture_notes_pdf(out_pdf)
