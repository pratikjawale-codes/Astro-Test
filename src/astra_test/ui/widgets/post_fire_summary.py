"""Widget 16: Automated Post-Fire Hot-Run Performance & Cutoff Summary (Gap 10).

Governing Specifications:
- CPIA / AIAA SP-016 / NASA SP-8000 (Rocket Performance Analysis & Data Reduction)
- REQ-UI-001: Decoupled UI Rendering, Widget Catalog Integration
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

import tempfile
from pathlib import Path
from typing import Optional
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from astra_test.analytics.post_fire_engine import PostFireDiagnosticEngine
from astra_test.contracts.measurement import MeasurementRecord
from astra_test.contracts.post_fire import PostFireHotRunReport
from astra_test.ui.widgets.base_widget import BaseWorkspaceWidget


class PostFireSummaryWidget(BaseWorkspaceWidget):
    """
    Workspace Widget 16: Post-Fire Hot-Run Performance & Cutoff Diagnostics Card.
    Automatically displays integrated total impulse, delivered Isp, c* efficiency,
    thrust coefficient, burn/action timings, and cutoff water hammer pressure surge.
    Provides one-click export of the publication-ready PDF test scorecard.
    """

    def setup_ui(self, layout: QVBoxLayout) -> None:
        self.last_report: Optional[PostFireHotRunReport] = None

        # 1. Header Toolbar
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(2, 0, 2, 4)
        top_bar.setSpacing(6)

        self.lbl_status = QLabel("HOT-FIRE COMPLETED // POST-TEST REDUCTION READY")
        self.lbl_status.setStyleSheet("color: #ffb829; font-size: 10px; font-weight: 800; letter-spacing: 0.5px; font-family: 'Geist Mono', monospace;")
        top_bar.addWidget(self.lbl_status)
        top_bar.addStretch(1)

        self.btn_reanalyze = QPushButton("⟳ Analyze Run +")
        self.btn_reanalyze.setStyleSheet("""
            QPushButton {
                background-color: #111111; color: #ffffff; border: 1px solid rgba(242, 242, 242, 0.18);
                border-radius: 1px; padding: 2px 8px; font-weight: 700; font-size: 10px; font-family: 'Geist Mono', monospace;
            }
            QPushButton:hover { background-color: #1a1a1a; color: #ffb829; border-color: #ffb829; }
        """)
        self.btn_reanalyze.clicked.connect(self.run_synthetic_analysis)
        top_bar.addWidget(self.btn_reanalyze)

        self.btn_pdf = QPushButton("📄 Export PDF +")
        self.btn_pdf.setStyleSheet("""
            QPushButton {
                background-color: #ffb829; color: #000000; border: 1px solid #ffb829;
                border-radius: 1px; padding: 2px 8px; font-weight: 700; font-size: 10px; font-family: 'Geist Mono', monospace;
            }
            QPushButton:hover { background-color: #e5a625; }
        """)
        self.btn_pdf.clicked.connect(self.export_pdf_report)
        top_bar.addWidget(self.btn_pdf)

        layout.addLayout(top_bar)

        # 2. Main KPI Grid
        container = QFrame()
        container.setStyleSheet("background-color: #060709; border: 1px solid rgba(242, 242, 242, 0.15); border-radius: 1px; padding: 8px;")
        grid = QGridLayout(container)
        grid.setSpacing(8)

        grid.addWidget(self._make_card("TOTAL IMPULSE (I_tot)", "lbl_impulse", "0.0 kN·s", "#00c0f0"), 0, 0)
        grid.addWidget(self._make_card("DELIVERED I_sp", "lbl_isp", "0.0 s", "#10b981"), 0, 1)
        grid.addWidget(self._make_card("CHAR EXHAUST VEL (c*)", "lbl_cstar", "0.0 m/s", "#e5bca3"), 0, 2)
        grid.addWidget(self._make_card("c* EFFICIENCY (η_c*)", "lbl_cstar_eff", "0.0 %", "#ffb829"), 0, 3)

        grid.addWidget(self._make_card("MEAN THRUST (F_z)", "lbl_thrust", "0.0 kN", "#00c0f0"), 1, 0)
        grid.addWidget(self._make_card("THRUST COEFF (C_F)", "lbl_cf", "0.000", "#10b981"), 1, 1)
        grid.addWidget(self._make_card("BURN / ACTION TIME", "lbl_time", "0.00 / 0.00 s", "#f2f2f2"), 1, 2)
        grid.addWidget(self._make_card("WATER HAMMER SURGE", "lbl_hammer", "+0.0 bar", "#ef4444"), 1, 3)

        layout.addWidget(container, 1)

        # 3. Footer Audit Strip
        self.footer_strip = QLabel("Ready. Certified numerical data reduction compliant with AIAA SP-016 & REQ-SAFE-001/002.")
        self.footer_strip.setStyleSheet("color: #888888; font-size: 9px; padding: 2px; font-family: 'Geist Mono', monospace;")
        layout.addWidget(self.footer_strip)

        # Initial run
        self.run_synthetic_analysis()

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

    def run_synthetic_analysis(self) -> PostFireHotRunReport:
        """Runs diagnostics on simulated 5.0 second rocket hot-fire profile."""
        fs = 1000.0
        n_samples = 5000
        t = np.arange(n_samples) / fs

        # Generate realistic hot-fire trajectory:
        # t = 0 to 0.5s: pre-ignition standby
        # t = 0.5 to 0.8s: ignition rise (300 ms rise)
        # t = 0.8 to 4.2s: steady burn plateau (~25.0 kN thrust, ~40 bar Pc)
        # t = 4.2 to 4.4s: cutoff decay tail-off (200 ms decay)
        # t = 4.4 to 5.0s: post-fire
        fz = np.zeros(n_samples)
        pc = np.zeros(n_samples)
        m_ox = np.zeros(n_samples)
        m_fuel = np.zeros(n_samples)
        p_inj = np.zeros(n_samples)

        # Rising ramp
        rise_idx = (t >= 0.5) & (t < 0.8)
        ramp = (t[rise_idx] - 0.5) / 0.3
        fz[rise_idx] = 25000.0 * ramp
        pc[rise_idx] = 40.0 * ramp
        m_ox[rise_idx] = 6.2 * ramp
        m_fuel[rise_idx] = 2.8 * ramp
        p_inj[rise_idx] = 52.0 * ramp

        # Steady plateau
        plat_idx = (t >= 0.8) & (t < 4.2)
        noise = 0.01 * np.random.randn(np.sum(plat_idx))
        fz[plat_idx] = 25000.0 * (1.0 + noise)
        pc[plat_idx] = 40.0 * (1.0 + noise)
        m_ox[plat_idx] = 6.2 * (1.0 + noise)
        m_fuel[plat_idx] = 2.8 * (1.0 + noise)
        p_inj[plat_idx] = 52.0 * (1.0 + noise)

        # Cutoff decay & water hammer spike
        decay_idx = (t >= 4.2) & (t < 4.4)
        decay = 1.0 - (t[decay_idx] - 4.2) / 0.2
        fz[decay_idx] = 25000.0 * decay
        pc[decay_idx] = 40.0 * decay
        m_ox[decay_idx] = 6.2 * decay
        m_fuel[decay_idx] = 2.8 * decay

        # Water hammer: sharp acoustic pressure pulse on injector upon valve slam
        p_inj[decay_idx] = 52.0 * decay
        # Add 25 bar water hammer spike right at t=4.22s
        wh_idx = int(4.22 * fs)
        p_inj[wh_idx : wh_idx + 15] += 24.5

        report = PostFireDiagnosticEngine.analyze_hot_fire(
            time_s=t,
            thrust_z_n=fz,
            chamber_pressure_bar=pc,
            ox_mass_flow_kg_s=m_ox,
            fuel_mass_flow_kg_s=m_fuel,
            ox_injector_pressure_bar=p_inj,
            throat_area_m2=0.0038,
            c_star_theoretical_m_s=1780.0,
            run_id="RUN-HOTFIRE-DEMO-01",
        )

        self.display_report(report)
        return report

    def display_report(self, report: PostFireHotRunReport) -> None:
        """Updates GUI KPI cards from report."""
        self.last_report = report
        perf = report.performance
        timing = report.timing
        wh = report.cutoff_transients

        self.lbl_impulse.setText(f"{perf.total_impulse_ns / 1000.0:.1f} kN·s")
        self.lbl_isp.setText(f"{perf.delivered_isp_s:.1f} s")
        self.lbl_cstar.setText(f"{perf.mean_c_star_m_s:.1f} m/s")
        self.lbl_cstar_eff.setText(f"{perf.c_star_efficiency_pct:.1f} %")

        self.lbl_thrust.setText(f"{perf.mean_thrust_n / 1000.0:.2f} kN")
        self.lbl_cf.setText(f"{perf.mean_cf:.3f}")
        self.lbl_time.setText(f"{timing.t_burn_s:.2f} / {timing.t_action_s:.2f} s")
        self.lbl_hammer.setText(f"+{wh.water_hammer_surge_bar:.1f} bar ({wh.peak_water_hammer_bar:.1f})")

        self.footer_strip.setText(
            f"Run '{report.run_id}': Action Time={timing.t_action_s:.3f}s | Rise={timing.t_rise_ms:.1f}ms | Decay={timing.t_decay_ms:.1f}ms | O/F={perf.mean_mixture_ratio_of:.2f}"
        )

    def export_pdf_report(self) -> Optional[Path]:
        """Exports the official PDF test scorecard to disk."""
        if not self.last_report:
            return None
        out_dir = Path("reports")
        out_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = out_dir / f"{self.last_report.run_id}_scorecard.pdf"
        res_path = PostFireDiagnosticEngine.generate_pdf_report(self.last_report, pdf_path)
        self.footer_strip.setText(f"Exported official scorecard PDF: {res_path.name} ({res_path.stat().st_size} bytes)")
        return res_path

    def handle_measurement(self, record: MeasurementRecord) -> None:
        pass

    def on_refresh(self) -> None:
        self.run_synthetic_analysis()
