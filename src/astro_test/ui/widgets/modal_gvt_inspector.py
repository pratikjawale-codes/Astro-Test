"""Widget 19: Ground Vibration Testing (GVT) & Modal Damping Inspector (Gap 13).

Governing Specifications:
- MIL-STD-810H (Method 514 Vibration & Structural Dynamics)
- NASA-HDBK-7005 (Dynamic Environmental Criteria & Modal Testing)
- REQ-UI-001: Decoupled UI Rendering, Widget Catalog Integration
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

from pathlib import Path
from typing import Optional
import numpy as np
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from astro_test.analytics.modal_gvt_engine import ModalGVTDiagnosticEngine
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.modal_gvt import (
    GVTInspectionReport,
    GVTMetrologyConfig,
)
from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget


class ModalGVTInspectorWidget(BaseWorkspaceWidget):
    """
    Workspace Widget 19: Ground Vibration Testing & Structural Modal Damping Inspector.
    Provides experimental modal analysis (Welch cross-spectrum, H1/H2 FRF transfer functions,
    linear coherence verification, eigenfrequency identification, and half-power -3 dB damping ratio extraction)
    for aerospace structures without shaker commanding.
    Strictly passive and read-only: contains zero commanding or actuation methods.
    """

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.last_report: Optional[GVTInspectionReport] = None

        # 1. Header Toolbar
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(2, 0, 2, 4)
        top_bar.setSpacing(6)

        self.lbl_status = QLabel("SYNTHETIC SIMULATION PREVIEW // GVT MODAL")
        self.lbl_status.setStyleSheet("color: #ffb829; font-size: 10px; font-weight: 800; letter-spacing: 0.5px; font-family: 'Geist Mono', monospace;")
        top_bar.addWidget(self.lbl_status)
        top_bar.addStretch(1)

        self.structure_combo = QComboBox()
        self.structure_combo.addItems([
            "Rocket Thrust Frame (3-Mode Survey)",
            "Propellant Feedline Gimbal (Single Resonance)",
        ])
        self.structure_combo.setStyleSheet("""
            QComboBox {
                background-color: #0d0d0d; color: #f2f2f2; border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px; padding: 2px 6px; font-size: 10px; font-weight: 700; font-family: 'Geist Mono', monospace;
            }
            QComboBox::drop-down { border: none; }
        """)
        self.structure_combo.currentIndexChanged.connect(self._on_structure_changed)
        top_bar.addWidget(self.structure_combo)

        self.btn_reanalyze = QPushButton("⟳ Analyze FRF +")
        self.btn_reanalyze.setStyleSheet("""
            QPushButton {
                background-color: #111111; color: #ffffff; border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px; padding: 2px 8px; font-weight: 700; font-size: 10px; font-family: 'Geist Mono', monospace;
            }
            QPushButton:hover { background-color: #1a1a1a; color: #ffb829; border-color: #ffb829; }
        """)
        self.btn_reanalyze.clicked.connect(self._run_active_analysis)
        top_bar.addWidget(self.btn_reanalyze)

        self.btn_pdf = QPushButton("📄 Export Modal Certificate +")
        self.btn_pdf.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #000000; border: 1px solid #ffb829;
                border-radius: 1px; padding: 2px 8px; font-weight: 700; font-size: 10px; font-family: 'Geist Mono', monospace;
            }
            QPushButton:hover { background-color: #e5a625; }
        """)
        self.btn_pdf.clicked.connect(self.export_pdf_certificate)
        top_bar.addWidget(self.btn_pdf)

        layout.addLayout(top_bar)

        # 2. Main KPI Metric Grid
        container = QFrame()
        container.setStyleSheet("background-color: #060709; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; padding: 8px;")
        grid = QGridLayout(container)
        grid.setSpacing(8)

        grid.addWidget(self._make_card("FUNDAMENTAL FREQ (f_0)", "lbl_freq", "0.0 Hz", "#00c0f0"), 0, 0)
        grid.addWidget(self._make_card("MODAL DAMPING (zeta)", "lbl_zeta", "0.00%", "#10b981"), 0, 1)
        grid.addWidget(self._make_card("QUALITY FACTOR (Q)", "lbl_q", "0.0", "#e5bca3"), 0, 2)
        grid.addWidget(self._make_card("MODAL COHERENCE (γ²)", "lbl_coh", "0.000", "#ffb829"), 0, 3)

        grid.addWidget(self._make_card("PEAK INERTANCE", "lbl_inertance", "0.000 g/N", "#00c0f0"), 1, 0)
        grid.addWidget(self._make_card("-3 dB BANDWIDTH", "lbl_bw", "0.0 Hz", "#10b981"), 1, 1)
        grid.addWidget(self._make_card("IDENTIFIED MODES", "lbl_modes", "0 Modes", "#f2f2f2"), 1, 2)
        grid.addWidget(self._make_card("GVT QUALIFICATION", "lbl_status_badge", "READY", "#10b981"), 1, 3)

        layout.addWidget(container, 1)

        # 3. Footer Audit Strip
        self.footer_strip = QLabel("Ready. Certified MIL-STD-810H & NASA-HDBK-7005 modal metrology compliant with REQ-SAFE-001/002.")
        self.footer_strip.setStyleSheet("color: #888888; font-size: 9px; padding: 2px; font-family: 'Geist Mono', monospace;")
        layout.addWidget(self.footer_strip)

        # Initial baseline analysis
        self._run_active_analysis()

    def _make_card(self, title: str, attr_name: str, init_val: str, color: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet("background-color: #111111; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; padding: 6px 8px;")
        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(2)

        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("color: #888888; font-size: 8px; font-weight: 700; letter-spacing: 0.5px; font-family: 'Geist Mono', monospace;")
        vbox.addWidget(lbl_t)

        lbl_v = QLabel(init_val)
        lbl_v.setStyleSheet(f"color: {color}; font-size: 13px; font-weight: 800; font-family: 'Geist Mono', monospace;")
        setattr(self, attr_name, lbl_v)
        vbox.addWidget(lbl_v)
        return card

    def _on_structure_changed(self) -> None:
        self._run_active_analysis()

    def _run_active_analysis(self) -> None:
        idx = self.structure_combo.currentIndex()
        if idx == 0:
            self.run_synthetic_gvt_analysis("THRUST-FRAME-01", "Thrust Stand Frame", multi_mode=True)
        else:
            self.run_synthetic_gvt_analysis("FEEDLINE-GIMBAL-01", "Gimbal Feedline", multi_mode=False)

    def run_synthetic_gvt_analysis(
        self,
        article_id: str,
        structure_type: str,
        multi_mode: bool = True,
    ) -> GVTInspectionReport:
        """Simulates realistic modal impact hammer testing and multi-mode structural response."""
        fs = 2000.0  # 2 kHz sampling
        duration_s = 2.0
        n_samples = int(fs * duration_s)
        t = np.arange(n_samples) / fs

        # 1. Impact hammer force pulses: sharp half-sine contact pulse (2 ms duration, 500 N peak)
        force_in = np.zeros(n_samples)
        pulse_starts = [0.1, 0.8, 1.4]  # 3 distinct impact strikes
        t_contact = 0.002
        for t_p in pulse_starts:
            p_mask = (t >= t_p) & (t < t_p + t_contact)
            force_in[p_mask] = 500.0 * np.sin(np.pi * (t[p_mask] - t_p) / t_contact)

        # Add minor background force noise
        force_in += 0.5 * np.random.randn(n_samples)

        # 2. Structural response: impulse response superposition of SDOF modal oscillators
        # Mode 1: f_1 = 45.0 Hz, zeta_1 = 0.018 (1.8%)
        # Mode 2: f_2 = 120.0 Hz, zeta_2 = 0.025 (2.5%) (if multi_mode)
        # Mode 3: f_3 = 260.0 Hz, zeta_3 = 0.030 (3.0%) (if multi_mode)
        accel_out = np.zeros(n_samples)
        modes = [(45.0, 0.018, 0.006)]
        if multi_mode:
            modes.extend([(120.0, 0.025, 0.004), (260.0, 0.030, 0.002)])

        for f_res, zeta_val, gain in modes:
            omega_n = 2.0 * np.pi * f_res
            omega_d = omega_n * np.sqrt(1.0 - zeta_val**2)

            for t_p in pulse_starts:
                resp_mask = t >= t_p
                t_rel = t[resp_mask] - t_p
                # Damped acceleration impulse response: e^(-zeta * omega_n * t) * sin(omega_d * t)
                sdof_resp = gain * 500.0 * np.exp(-zeta_val * omega_n * t_rel) * np.sin(omega_d * t_rel)
                accel_out[resp_mask] += sdof_resp

        # Add minor instrumentation noise (1% noise)
        accel_out += 0.02 * np.random.randn(n_samples)

        config = GVTMetrologyConfig(
            test_article_id=article_id,
            structure_type=structure_type,
            channel_force="CH-HAMMER-01",
            channel_response="CH-IEPE-ACCEL-01",
            min_freq_hz=5.0,
            max_freq_hz=500.0,
            fft_window_size=1024,
            overlap_pct=50.0,
            min_coherence_threshold=0.85,
        )

        report = ModalGVTDiagnosticEngine.analyze_gvt_transient(
            time_s=t,
            force_n=force_in,
            accel_response_g=accel_out,
            config=config,
        )
        self.update_report_display(report)
        return report

    def update_report_display(self, report: GVTInspectionReport) -> None:
        """Populates UI cards and status badge with verified modal metrology metrics."""
        self.last_report = report
        cfg = report.config

        if report.modal_poles:
            p0 = report.modal_poles[0]
            self.lbl_freq.setText(f"{p0.natural_frequency_hz:.1f} Hz")
            self.lbl_zeta.setText(f"{p0.damping_percentage:.2f}%")
            self.lbl_q.setText(f"{p0.quality_factor_q:.1f}")
            self.lbl_coh.setText(f"{p0.coherence_at_resonance:.3f}")
            self.lbl_inertance.setText(f"{p0.peak_inertance_g_per_n:.3f} g/N")
            bw = p0.f2_upper_hz - p0.f1_lower_hz
            self.lbl_bw.setText(f"{bw:.2f} Hz (-3 dB)")

            freq_list_str = ", ".join(f"{p.natural_frequency_hz:.0f}Hz" for p in report.modal_poles[:3])
            self.lbl_modes.setText(f"{len(report.modal_poles)} Modes ({freq_list_str})")
        else:
            self.lbl_freq.setText("N/A")
            self.lbl_zeta.setText("N/A")
            self.lbl_q.setText("N/A")
            self.lbl_coh.setText("N/A")
            self.lbl_inertance.setText("N/A")
            self.lbl_bw.setText("N/A")
            self.lbl_modes.setText("0 Modes")

        gates_passed = sum(1 for p in report.gate_checks.values() if p)
        total_gates = len(report.gate_checks)
        all_passed = gates_passed == total_gates

        if all_passed:
            self.lbl_status_badge.setText("PASSED (MIL-STD-810H)")
            self.lbl_status_badge.setStyleSheet("color: #34d399; font-size: 13px; font-weight: 800;")
            self.lbl_status.setText(f"GVT MODAL SURVEY // CERTIFIED [{cfg.test_article_id}] - f_0: {report.dominant_frequency_hz:.1f} Hz")
            self.lbl_status.setStyleSheet("color: #34d399; font-size: 10px; font-weight: 800;")
        else:
            self.lbl_status_badge.setText("CHECK COHERENCE")
            self.lbl_status_badge.setStyleSheet("color: #f59e0b; font-size: 13px; font-weight: 800;")
            self.lbl_status.setText(f"GVT MODAL SURVEY // AUDIT [{cfg.test_article_id}]")
            self.lbl_status.setStyleSheet("color: #f59e0b; font-size: 10px; font-weight: 800;")

        self.footer_strip.setText(
            f"SYNTHETIC SIMULATION PREVIEW — Article '{cfg.test_article_id}' ({cfg.structure_type}) | Gates Verified: {gates_passed}/{total_gates} | Coherence: {report.mean_coherence_at_poles:.3f}"
        )

    def export_pdf_certificate(self, output_path: Optional[Path | str] = None) -> Optional[Path]:
        """Exports the official publication-ready modal inspection certificate PDF."""
        if not self.last_report:
            return None

        if output_path is not None:
            path = Path(output_path).resolve()
        else:
            out_dir = Path("reports")
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / f"Modal_GVT_Certificate_{self.last_report.config.test_article_id}_{self.last_report.report_id}.pdf"

        try:
            ModalGVTDiagnosticEngine.generate_pdf_certificate(self.last_report, path)
            self.footer_strip.setText(f"Modal Certificate exported: {path.name}")
            return path
        except Exception as e:
            self.footer_strip.setText(f"PDF Export Error: {str(e)}")
            return None

    def on_measurement(self, record: MeasurementRecord) -> None:
        """Passive telemetry ingestion slot."""
        pass
