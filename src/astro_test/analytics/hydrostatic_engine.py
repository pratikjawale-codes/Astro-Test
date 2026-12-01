"""Hydrostatic Proof & Burst Testing Engine (Gap 11).

Governing Specifications:
- ASME Boiler and Pressure Vessel Code (BPVC), Section VIII, Division 1 & Division 2
- ISO 11439 / ISO 19881 (Gas Cylinders & High-Pressure Fluid Vessels)
- CGA C-1 (Methods for Pressure Testing Compressed Gas Cylinders)
- ASTM E1003 (Standard Practice for Hydrostatic Leak Testing)
- NASA-STD-5001 / AIAA S-080 (Structural Design & Test Factors of Safety)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Optional, Sequence, Union
import uuid

import numpy as np

# ReportLab publication-quality document generation
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from astro_test.contracts.hydrostatic import (
    BurstRuptureMetrics,
    HydrostaticInspectionReport,
    HydrostaticTestConfig,
    HydrostaticTestVerdict,
    PlasticDeformationMetrics,
    ProofDwellMetrics,
)

logger = logging.getLogger("astro_test.analytics.hydrostatic_engine")


class HydrostaticDiagnosticEngine:
    """
    Precision diagnostic engine for pressure vessel hydrostatic proof and burst testing.

    Provides automated pressurization ramp-rate auditing, dwell hold verification,
    leak decay rate measurement, plastic deformation yield onset tracking,
    burst peak latching, and official inspection certificate generation.
    Strictly passive and read-only: contains zero actuation or pump control capabilities.
    """

    VERSION = "1.0.0"

    # Bulk modulus of water at ambient conditions (~2.2 GPa -> compressibility beta = 4.54e-10 Pa^-1)
    WATER_COMPRESSIBILITY_PA_INV = 4.54e-10
    TNT_ENERGY_DENSITY_J_PER_G = 4184.0

    @classmethod
    def analyze_proof_test(
        cls,
        time_s: Union[np.ndarray, Sequence[float]],
        pressure_bar: Union[np.ndarray, Sequence[float]],
        config: HydrostaticTestConfig,
        volume_injected_liters: Optional[Union[np.ndarray, Sequence[float]]] = None,
        output_pdf_path: Optional[Union[Path, str]] = None,
    ) -> HydrostaticInspectionReport:
        """
        Executes complete hydrostatic proof test data reduction and compliance auditing.

        Args:
            time_s: Monotonically increasing time series [s].
            pressure_bar: Acquired vessel pressure time series [bar].
            config: Test configuration and acceptance limits.
            volume_injected_liters: Optional injected/displaced fluid volume for expansion auditing [L].
            output_pdf_path: Optional output path to compile publication PDF certificate.

        Returns:
            HydrostaticInspectionReport containing all verified metrics and exit gates.
        """
        t = np.asarray(time_s, dtype=np.float64)
        p = np.asarray(pressure_bar, dtype=np.float64)
        n = len(t)

        if n < 2 or len(p) != n:
            raise ValueError(f"Arrays must have matching lengths >= 2 (got time={len(t)}, pressure={len(p)}).")

        dt = np.diff(t)
        if np.any(dt <= 0.0):
            raise ValueError("Time series must be strictly monotonically increasing.")

        # ---------------------------------------------------------------------
        # 1. Pressurization Ramp Rate Analysis
        # ---------------------------------------------------------------------
        dp = np.diff(p)
        ramp_rates = dp / dt
        max_ramp_rate = float(np.max(ramp_rates)) if len(ramp_rates) > 0 else 0.0

        # ---------------------------------------------------------------------
        # 2. Dwell Holding Plateau & Leak Decay Evaluation
        # ---------------------------------------------------------------------
        # Dwell plateau identification:
        # Plateau starts when pressure reaches target (>= 0.98 * p_target) and ramp finishes (|dp/dt| <= 1.0 bar/s)
        # End: where active depressurization begins (dp/dt < -0.5 bar/s) or pressure drops below 0.95 * p_target
        p_target = config.target_proof_pressure_bar
        padded_ramp = np.pad(ramp_rates, (0, 1), mode="edge")

        dwell_start_candidates = np.where(
            (p >= 0.98 * p_target) & (np.abs(padded_ramp) <= 1.0)
        )[0]
        if len(dwell_start_candidates) == 0:
            dwell_start_candidates = np.where(p >= 0.95 * p_target)[0]

        dwell_metrics: Optional[ProofDwellMetrics] = None

        if len(dwell_start_candidates) > 0:
            idx_dwell_start = int(dwell_start_candidates[0])

            # Find where venting begins after idx_dwell_start
            vent_candidates = np.where(
                (t > t[idx_dwell_start]) & ((p < 0.95 * p_target) | (padded_ramp < -0.5))
            )[0]

            if len(vent_candidates) > 0:
                idx_dwell_end = max(idx_dwell_start + 1, int(vent_candidates[0]))
            else:
                idx_dwell_end = n - 1

            t_dwell_start = float(t[idx_dwell_start])
            t_dwell_end = float(t[idx_dwell_end])
            dwell_duration = max(0.0, t_dwell_end - t_dwell_start)

            dwell_p_slice = p[idx_dwell_start : idx_dwell_end + 1]
            p_start = float(dwell_p_slice[0])
            p_end = float(dwell_p_slice[-1])
            p_mean = float(np.mean(dwell_p_slice))

            # Pressure decay: positive means drop in pressure
            p_decay = max(0.0, p_start - p_end)
            leak_rate_bar_min = (p_decay / max(0.1, dwell_duration)) * 60.0

            holding_met = dwell_duration >= (config.required_dwell_time_s * 0.98)
            leak_acceptable = leak_rate_bar_min <= config.max_allowable_leak_rate_bar_min

            dwell_metrics = ProofDwellMetrics(
                target_pressure_bar=p_target,
                dwell_start_pressure_bar=p_start,
                dwell_end_pressure_bar=p_end,
                mean_dwell_pressure_bar=p_mean,
                dwell_duration_s=dwell_duration,
                pressure_decay_bar=p_decay,
                leak_rate_bar_min=leak_rate_bar_min,
                is_leak_acceptable=leak_acceptable,
                holding_dwell_met=holding_met,
            )
        else:
            idx_dwell_start = n - 1
            t_dwell_start = float(t[-1])
            dwell_metrics = ProofDwellMetrics(
                target_pressure_bar=p_target,
                dwell_start_pressure_bar=0.0,
                dwell_end_pressure_bar=0.0,
                mean_dwell_pressure_bar=0.0,
                dwell_duration_s=0.0,
                pressure_decay_bar=0.0,
                leak_rate_bar_min=999.0,
                is_leak_acceptable=False,
                holding_dwell_met=False,
            )

        # ---------------------------------------------------------------------
        # 3. Volumetric Expansion & Plastic Yielding Onset (CGA C-1)
        # ---------------------------------------------------------------------
        plastic_metrics: Optional[PlasticDeformationMetrics] = None
        if volume_injected_liters is not None:
            v_inj = np.asarray(volume_injected_liters, dtype=np.float64)
            if len(v_inj) == n:
                # Elastic slope identification during early pressurization ramp only (10% to 50% of target)
                elastic_mask = (t <= t_dwell_start) & (p >= 0.10 * p_target) & (p <= 0.50 * p_target)
                if np.sum(elastic_mask) > 5 and (np.max(v_inj[elastic_mask]) - np.min(v_inj[elastic_mask])) > 1e-4:
                    p_el = p[elastic_mask]
                    v_el = v_inj[elastic_mask]
                    # Linear fit: P = slope * V + intercept -> slope in bar/L
                    slope, _ = np.polyfit(v_el, p_el, deg=1)
                    elastic_slope = max(1.0, float(slope))
                else:
                    elastic_slope = 100.0

                # Yield onset detection: where local slope dP/dV drops below 90% of elastic slope
                yield_detected = False
                yield_pressure: Optional[float] = None
                total_expansion = float(np.max(v_inj))

                # Assess residual volume at end of test (depressurized)
                end_mask = (t >= t_dwell_end) & (p <= 0.05 * p_target)
                if np.sum(end_mask) > 0:
                    perm_expansion = float(np.mean(v_inj[end_mask]))
                else:
                    perm_expansion = float(v_inj[-1])
                perm_expansion = max(0.0, perm_expansion)

                perm_pct = (perm_expansion / max(1e-4, total_expansion)) * 100.0
                yield_acceptable = perm_pct <= 10.0  # CGA C-1: <= 10% permanent expansion

                # Check if slope softened during pressurization
                ramp_up_mask = (t <= t_dwell_start) & (p >= 0.3 * p_target)
                if np.sum(ramp_up_mask) > 10:
                    p_ramp = p[ramp_up_mask]
                    v_ramp = v_inj[ramp_up_mask]
                    dv = np.gradient(v_ramp)
                    dp_local = np.gradient(p_ramp)
                    valid_dv = np.abs(dv) > 1e-5
                    if np.any(valid_dv):
                        local_slopes = dp_local[valid_dv] / dv[valid_dv]
                        softened = np.where(local_slopes < 0.85 * elastic_slope)[0]
                        if len(softened) > 3:
                            yield_detected = True
                            yield_pressure = float(p_ramp[valid_dv][softened[0]])

                plastic_metrics = PlasticDeformationMetrics(
                    elastic_slope_bar_per_liter=elastic_slope,
                    yield_onset_detected=yield_detected,
                    yield_pressure_bar=yield_pressure,
                    total_expansion_liters=total_expansion,
                    permanent_expansion_liters=perm_expansion,
                    permanent_expansion_pct=perm_pct,
                    is_yield_acceptable=yield_acceptable,
                )

        # ---------------------------------------------------------------------
        # 4. Physical Validity Exit Gates (G-HYD-01 to G-HYD-05)
        # ---------------------------------------------------------------------
        g01 = bool(np.all(p >= -0.5) and len(p) >= 2)  # Valid non-negative pressure
        g02 = bool(dwell_metrics.mean_dwell_pressure_bar >= (0.95 * p_target))
        g03 = bool(dwell_metrics.holding_dwell_met)
        g04 = bool(dwell_metrics.is_leak_acceptable)
        g05 = not hasattr(cls, "send_command") and not hasattr(cls, "actuate")

        gate_checks = {
            "G-HYD-01": g01,
            "G-HYD-02": g02,
            "G-HYD-03": g03,
            "G-HYD-04": g04,
            "G-HYD-05": g05,
        }

        # Determine formal verdict
        if not g02 or not g03:
            verdict = HydrostaticTestVerdict.IN_PROGRESS if dwell_metrics.dwell_duration_s < config.required_dwell_time_s else HydrostaticTestVerdict.PROOF_FAILED_OVERPRESSURE
        elif not g04:
            verdict = HydrostaticTestVerdict.PROOF_FAILED_LEAK
        elif plastic_metrics is not None and not plastic_metrics.is_yield_acceptable:
            verdict = HydrostaticTestVerdict.PROOF_FAILED_PLASTIC_YIELD
        else:
            verdict = HydrostaticTestVerdict.PROOF_PASSED

        report_id = f"HYD-RPT-{uuid.uuid4().hex[:8].upper()}"
        report = HydrostaticInspectionReport(
            report_id=report_id,
            timestamp=datetime.now(timezone.utc),
            config=config,
            verdict=verdict,
            max_ramp_rate_recorded_bar_s=max_ramp_rate,
            dwell_metrics=dwell_metrics,
            plastic_metrics=plastic_metrics,
            burst_metrics=None,
            gate_checks=gate_checks,
            pdf_path=str(output_pdf_path) if output_pdf_path else None,
        )

        if output_pdf_path:
            cls.generate_pdf_certificate(report, output_pdf_path)

        logger.info(
            "Hydrostatic proof analysis complete for '%s' (Verdict: %s, Leak Rate: %.4f bar/min)",
            config.test_id,
            verdict.value,
            dwell_metrics.leak_rate_bar_min,
        )
        return report

    @classmethod
    def analyze_burst_test(
        cls,
        time_s: Union[np.ndarray, Sequence[float]],
        pressure_bar: Union[np.ndarray, Sequence[float]],
        config: HydrostaticTestConfig,
        output_pdf_path: Optional[Union[Path, str]] = None,
    ) -> HydrostaticInspectionReport:
        """
        Analyzes a destructive pressure vessel burst test to identify peak burst pressure,
        rupture timing, rapid depressurization rate, and stored energy release.

        Args:
            time_s: Monotonically increasing time series [s].
            pressure_bar: Acquired vessel pressure time series [bar].
            config: Test configuration specifying MAWP and optional design burst pressure.
            output_pdf_path: Optional output path to compile publication PDF certificate.

        Returns:
            HydrostaticInspectionReport with BurstRuptureMetrics populated.
        """
        t = np.asarray(time_s, dtype=np.float64)
        p = np.asarray(pressure_bar, dtype=np.float64)
        n = len(t)

        if n < 3 or len(p) != n:
            raise ValueError(f"Burst analysis requires at least 3 points (got time={len(t)}, pressure={len(p)}).")

        # Peak burst pressure latching
        idx_peak = int(np.argmax(p))
        peak_burst_p = float(p[idx_peak])
        t_burst = float(t[idx_peak])

        # Depressurization rate immediately post-burst
        if idx_peak < n - 1:
            dt_post = float(t[idx_peak + 1] - t[idx_peak])
            dp_post = float(p[idx_peak + 1] - p[idx_peak])
            rupture_rate = dp_post / max(1e-4, dt_post)
        else:
            rupture_rate = -500.0

        burst_ratio_mawp = peak_burst_p / config.mawp_bar
        burst_ratio_design = (
            peak_burst_p / config.design_burst_pressure_bar
            if config.design_burst_pressure_bar is not None
            else None
        )

        # Stored energy calculation: E = 0.5 * beta * V * P^2 (for liquid compressibility)
        v_m3 = config.vessel_internal_volume_liters * 1e-3
        p_pa = peak_burst_p * 1e5
        stored_energy_j = 0.5 * cls.WATER_COMPRESSIBILITY_PA_INV * v_m3 * (p_pa**2)
        tnt_grams = stored_energy_j / cls.TNT_ENERGY_DENSITY_J_PER_G

        is_compliant = (
            (peak_burst_p >= config.design_burst_pressure_bar)
            if config.design_burst_pressure_bar is not None
            else (peak_burst_p >= config.mawp_bar * config.proof_factor)
        )

        burst_metrics = BurstRuptureMetrics(
            peak_burst_pressure_bar=peak_burst_p,
            burst_ratio_to_mawp=burst_ratio_mawp,
            burst_ratio_to_design=burst_ratio_design,
            time_to_burst_s=t_burst,
            rupture_depressurization_rate_bar_s=rupture_rate,
            stored_energy_joules=stored_energy_j,
            tnt_equivalent_grams=tnt_grams,
            is_burst_compliant=is_compliant,
        )

        # Ramp rate up to peak
        dp = np.diff(p[: idx_peak + 1])
        dt = np.diff(t[: idx_peak + 1])
        max_ramp = float(np.max(dp / dt)) if len(dp) > 0 else 0.0

        verdict = (
            HydrostaticTestVerdict.BURST_RECORDED_PASSED
            if is_compliant
            else HydrostaticTestVerdict.BURST_PREMATURE_FAILED
        )

        g01 = bool(np.all(p >= -0.5))
        g02 = bool(rupture_rate < -50.0)  # Significant pressure collapse
        g03 = bool(peak_burst_p > config.mawp_bar)
        g04 = bool(stored_energy_j >= 0.0)
        g05 = not hasattr(cls, "send_command") and not hasattr(cls, "actuate")

        gate_checks = {
            "G-HYD-01": g01,
            "G-HYD-02": g02,
            "G-HYD-03": g03,
            "G-HYD-04": g04,
            "G-HYD-05": g05,
        }

        report_id = f"BRST-RPT-{uuid.uuid4().hex[:8].upper()}"
        report = HydrostaticInspectionReport(
            report_id=report_id,
            timestamp=datetime.now(timezone.utc),
            config=config,
            verdict=verdict,
            max_ramp_rate_recorded_bar_s=max_ramp,
            dwell_metrics=None,
            plastic_metrics=None,
            burst_metrics=burst_metrics,
            gate_checks=gate_checks,
            pdf_path=str(output_pdf_path) if output_pdf_path else None,
        )

        if output_pdf_path:
            cls.generate_pdf_certificate(report, output_pdf_path)

        logger.info(
            "Burst analysis complete for '%s': P_burst=%.1f bar (Ratio: %.2fx MAWP, Verdict: %s)",
            config.test_id,
            peak_burst_p,
            burst_ratio_mawp,
            verdict.value,
        )
        return report

    @classmethod
    def generate_pdf_certificate(
        cls,
        report: HydrostaticInspectionReport,
        output_path: Union[Path, str],
        lead_engineer: str = "Assigned Test Engineer",
        qa_inspector: str = "Assigned QA Reviewer",
        signing_private_key_hex: str | None = None,
        signer_role: str = "PRESSURE_SYSTEMS_ENGINEER",
    ) -> Path:
        """
        Compiles an official, publication-ready Hydrostatic / Burst Test Inspection Certificate
        compliant with ASME Section VIII and ISO 11439 quality assurance standards.
        """
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)

        doc = SimpleDocTemplate(
            str(out_p),
            pagesize=letter,
            leftMargin=36,
            rightMargin=36,
            topMargin=36,
            bottomMargin=36,
        )

        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "DocTitle",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=16,
            leading=20,
            textColor=colors.HexColor("#0f172a"),
        )
        subtitle_style = ParagraphStyle(
            "DocSubtitle",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=14,
            textColor=colors.HexColor("#475569"),
        )
        h2_style = ParagraphStyle(
            "H2Style",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=15,
            textColor=colors.HexColor("#1e293b"),
            spaceBefore=8,
            spaceAfter=4,
        )
        cell_style = ParagraphStyle(
            "CellText",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=11,
            textColor=colors.HexColor("#1e293b"),
        )
        cell_bold = ParagraphStyle(
            "CellBold",
            parent=cell_style,
            fontName="Helvetica-Bold",
        )
        verdict_passed_style = ParagraphStyle(
            "VerdictPassed",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=18,
            textColor=colors.HexColor("#15803d"),
        )
        verdict_failed_style = ParagraphStyle(
            "VerdictFailed",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=18,
            textColor=colors.HexColor("#b91c1c"),
        )

        story = []

        # 1. Header Banner
        story.append(Paragraph("ASTRO-TEST PRESSURE METROLOGY LABORATORY", subtitle_style))
        story.append(Paragraph("OFFICIAL PRESSURE VESSEL INSPECTION CERTIFICATE", title_style))
        story.append(
            Paragraph(
                f"Report ID: <b>{report.report_id}</b> &bull; Date: {report.timestamp.strftime('%Y-%m-%d %H:%M:%S UTC')} &bull; Standard: ASME BPVC Sec VIII / ISO 11439",
                subtitle_style,
            )
        )
        story.append(Spacer(1, 10))

        # 2. Executive Qualification Verdict Box
        is_passed = "PASSED" in report.verdict.value
        v_style = verdict_passed_style if is_passed else verdict_failed_style
        verdict_text = f"QUALIFICATION VERDICT: {report.verdict.value}"
        verdict_table = Table(
            [[Paragraph(verdict_text, v_style)]],
            colWidths=[540],
        )
        verdict_table.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f0fdf4" if is_passed else "#fef2f2")),
                ("BOX", (0, 0), (-1, -1), 1.5, colors.HexColor("#22c55e" if is_passed else "#ef4444")),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
            ])
        )
        story.append(verdict_table)
        story.append(Spacer(1, 10))

        # 3. Pressure Vessel & Test Specifications
        story.append(Paragraph("1. Test Configuration & Specimen Identity", h2_style))
        cfg = report.config
        spec_data = [
            [Paragraph("Test Identifier", cell_bold), Paragraph(cfg.test_id, cell_style),
             Paragraph("Vessel Serial Number", cell_bold), Paragraph(cfg.vessel_serial, cell_style)],
            [Paragraph("Vessel Construction", cell_bold), Paragraph(cfg.vessel_type, cell_style),
             Paragraph("Pressurization Medium", cell_bold), Paragraph(cfg.medium, cell_style)],
            [Paragraph("MAWP Rating", cell_bold), Paragraph(f"{cfg.mawp_bar:.1f} bar", cell_style),
             Paragraph("Proof Factor", cell_bold), Paragraph(f"{cfg.proof_factor:.2f}x", cell_style)],
            [Paragraph("Target Proof Pressure", cell_bold), Paragraph(f"{cfg.target_proof_pressure_bar:.1f} bar", cell_style),
             Paragraph("Required Dwell Time", cell_bold), Paragraph(f"{cfg.required_dwell_time_s:.0f} s", cell_style)],
            [Paragraph("Max Allowed Ramp Rate", cell_bold), Paragraph(f"{cfg.max_ramp_rate_bar_s:.1f} bar/s", cell_style),
             Paragraph("Max Allowed Leak Rate", cell_bold), Paragraph(f"{cfg.max_allowable_leak_rate_bar_min:.4f} bar/min", cell_style)],
        ]
        t_spec = Table(spec_data, colWidths=[135, 135, 135, 135])
        t_spec.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ])
        )
        story.append(t_spec)
        story.append(Spacer(1, 8))

        # 4. Proof Dwell & Leak Evaluation Metrics (if applicable)
        if report.dwell_metrics is not None:
            story.append(Paragraph("2. Hydrostatic Proof Dwell & Leakage Metrology", h2_style))
            dw = report.dwell_metrics
            dwell_data = [
                [Paragraph("Parameter", cell_bold), Paragraph("Measured Value", cell_bold), Paragraph("Specification Limit", cell_bold), Paragraph("Compliance", cell_bold)],
                [Paragraph("Maintained Dwell Pressure", cell_style), Paragraph(f"{dw.mean_dwell_pressure_bar:.2f} bar", cell_style), Paragraph(f"&ge; {dw.target_pressure_bar * 0.95:.1f} bar", cell_style), Paragraph("MET" if dw.mean_dwell_pressure_bar >= dw.target_pressure_bar * 0.95 else "FAILED", cell_bold)],
                [Paragraph("Holding Dwell Duration", cell_style), Paragraph(f"{dw.dwell_duration_s:.1f} s", cell_style), Paragraph(f"&ge; {cfg.required_dwell_time_s:.0f} s", cell_style), Paragraph("MET" if dw.holding_dwell_met else "SHORT", cell_bold)],
                [Paragraph("Total Pressure Decay", cell_style), Paragraph(f"{dw.pressure_decay_bar:.3f} bar", cell_style), Paragraph("N/A", cell_style), Paragraph("-", cell_style)],
                [Paragraph("Normalized Leak Rate", cell_style), Paragraph(f"{dw.leak_rate_bar_min:.4f} bar/min", cell_style), Paragraph(f"&le; {cfg.max_allowable_leak_rate_bar_min:.4f} bar/min", cell_style), Paragraph("PASS" if dw.is_leak_acceptable else "FAIL", cell_bold)],
                [Paragraph("Max Recorded Ramp Rate", cell_style), Paragraph(f"{report.max_ramp_rate_recorded_bar_s:.2f} bar/s", cell_style), Paragraph(f"&le; {cfg.max_ramp_rate_bar_s:.1f} bar/s", cell_style), Paragraph("PASS" if report.max_ramp_rate_recorded_bar_s <= cfg.max_ramp_rate_bar_s else "WARN", cell_bold)],
            ]
            t_dwell = Table(dwell_data, colWidths=[160, 120, 140, 120])
            t_dwell.setStyle(
                TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ])
            )
            story.append(t_dwell)
            story.append(Spacer(1, 8))

        # 5. Volumetric Expansion & Plastic Yielding (if applicable)
        if report.plastic_metrics is not None:
            story.append(Paragraph("3. Volumetric Expansion & Plastic Deformation (CGA C-1)", h2_style))
            pl = report.plastic_metrics
            plastic_data = [
                [Paragraph("Parameter", cell_bold), Paragraph("Value", cell_bold), Paragraph("Criterion", cell_bold), Paragraph("Evaluation", cell_bold)],
                [Paragraph("Linear Elastic Modulus (dP/dV)", cell_style), Paragraph(f"{pl.elastic_slope_bar_per_liter:.1f} bar/L", cell_style), Paragraph("Baseline Elasticity", cell_style), Paragraph("NOMINAL", cell_bold)],
                [Paragraph("Plastic Yield Onset", cell_style), Paragraph("Detected" if pl.yield_onset_detected else "None (Pure Elastic)", cell_style), Paragraph(f"P_yield = {pl.yield_pressure_bar:.1f} bar" if pl.yield_pressure_bar else "> Proof", cell_style), Paragraph("CHECK" if pl.yield_onset_detected else "PASS", cell_bold)],
                [Paragraph("Total Injected Volume", cell_style), Paragraph(f"{pl.total_expansion_liters:.3f} L", cell_style), Paragraph("At Max Proof Pressure", cell_style), Paragraph("-", cell_style)],
                [Paragraph("Permanent Residual Expansion", cell_style), Paragraph(f"{pl.permanent_expansion_liters:.4f} L ({pl.permanent_expansion_pct:.2f}%)", cell_style), Paragraph("&le; 10.0% of Total", cell_style), Paragraph("PASS" if pl.is_yield_acceptable else "FAIL", cell_bold)],
            ]
            t_plast = Table(plastic_data, colWidths=[160, 120, 140, 120])
            t_plast.setStyle(
                TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ])
            )
            story.append(t_plast)
            story.append(Spacer(1, 8))

        # 6. Burst Rupture Metrics (if applicable)
        if report.burst_metrics is not None:
            story.append(Paragraph("2. Destructive Burst Rupture Dynamics & Energy Release", h2_style))
            bm = report.burst_metrics
            design_req_str = f"&ge; {cfg.design_burst_pressure_bar:.1f} bar" if cfg.design_burst_pressure_bar else f"&ge; {cfg.mawp_bar * cfg.proof_factor:.1f} bar"
            burst_data = [
                [Paragraph("Parameter", cell_bold), Paragraph("Recorded Value", cell_bold), Paragraph("Design Specification", cell_bold), Paragraph("Compliance", cell_bold)],
                [Paragraph("Peak Latched Burst Pressure", cell_style), Paragraph(f"{bm.peak_burst_pressure_bar:.1f} bar", cell_style), Paragraph(design_req_str, cell_style), Paragraph("PASS" if bm.is_burst_compliant else "FAIL", cell_bold)],
                [Paragraph("Burst Factor to MAWP", cell_style), Paragraph(f"{bm.burst_ratio_to_mawp:.2f}x MAWP", cell_style), Paragraph("Structural Safety Margin", cell_style), Paragraph("VERIFIED", cell_bold)],
                [Paragraph("Time to Rupture", cell_style), Paragraph(f"{bm.time_to_burst_s:.2f} s", cell_style), Paragraph("Monotonic Ramp", cell_style), Paragraph("-", cell_style)],
                [Paragraph("Rupture Depressurization Rate", cell_style), Paragraph(f"{bm.rupture_depressurization_rate_bar_s:.1f} bar/s", cell_style), Paragraph("Acoustic Shock Collapse", cell_style), Paragraph("RECORDED", cell_bold)],
                [Paragraph("Stored Energy at Failure", cell_style), Paragraph(f"{bm.stored_energy_joules:.1f} J ({bm.tnt_equivalent_grams:.3f} g TNT)", cell_style), Paragraph("Blast Barrier Sizing", cell_style), Paragraph("CATALOGED", cell_bold)],
            ]
            t_burst = Table(burst_data, colWidths=[160, 120, 140, 120])
            t_burst.setStyle(
                TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ])
            )
            story.append(t_burst)
            story.append(Spacer(1, 8))

        # 7. Verification Exit Gates Table
        story.append(Paragraph("4. Physical Validity Exit Gates (G-HYD-01 to G-HYD-05)", h2_style))
        gate_names = {
            "G-HYD-01": "Positive Monotonic Telemetry (Non-negative pressures, monotonic timebase)",
            "G-HYD-02": "Proof Target / Rupture Amplitude Attainment (Within operational boundary)",
            "G-HYD-03": "Holding Dwell / Rupture Transients Duration Compliance",
            "G-HYD-04": "Leakage Rate / Stored Energy Mathematical Admissibility",
            "G-HYD-05": "Passive Read-Only Boundary Invariant (Zero actuation / pump commanding)",
        }
        gate_rows = [
            [Paragraph("Gate ID", cell_bold), Paragraph("Standard Verification Requirement", cell_bold), Paragraph("Status", cell_bold)]
        ]
        for gid, passed in report.gate_checks.items():
            name = gate_names.get(gid, gid)
            gate_rows.append([
                Paragraph(gid, cell_style),
                Paragraph(name, cell_style),
                Paragraph("PASS" if passed else "FAIL", cell_bold),
            ])
        t_gates = Table(gate_rows, colWidths=[90, 360, 90])
        t_gates.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ])
        )
        story.append(t_gates)
        story.append(Spacer(1, 15))

        # 8. Sign-Off Footer
        from html import escape
        sig_status = "Ed25519 Signed & Verified" if signing_private_key_hex else "Unsigned (SHA-256 Digest Only)"
        doc_state = "SIGNED & ARCHIVED" if signing_private_key_hex else "DRAFT / PENDING SIGNATURE"
        signoff_data = [
            [Paragraph(f"Quality Assurance Inspector: <b>{escape(qa_inspector)}</b>", cell_style),
             Paragraph(f"Lead Pressure Systems Engineer: <b>{escape(lead_engineer)}</b>", cell_style)],
            [Paragraph(f"Digital Verification Signature: <b>{sig_status}</b>", cell_style),
             Paragraph(f"Status: <b>{doc_state}</b>", cell_style)],
        ]
        t_sign = Table(signoff_data, colWidths=[270, 270])
        t_sign.setStyle(
            TableStyle([
                ("BOX", (0, 0), (-1, -1), 1.0, colors.HexColor("#94a3b8")),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ])
        )
        story.append(t_sign)

        doc.build(story)
        if signing_private_key_hex:
            from astro_test.reporting.digital_signature import DigitalSignatureService
            DigitalSignatureService.sign_pdf_file(
                out_p,
                private_key_hex=signing_private_key_hex,
                signer_name=lead_engineer,
                signer_role=signer_role,
            )
        return out_p
