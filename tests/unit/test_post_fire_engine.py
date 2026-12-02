"""Automated Verification Suite for Post-Fire Hot-Run Performance & Cutoff Diagnostics (Gap 10).

Governing Specifications:
- CPIA / AIAA SP-016 / NASA SP-8000 (Rocket Performance Analysis & Data Reduction)
- Sutton & Biblarz, 'Rocket Propulsion Elements', 9th Ed., Chapters 2, 3, 8 & 9
- ISO 21018 / MIL-STD-1576 (Transient Fluid Dynamics & Water Hammer Safety)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
- Physical Validity Gates: G-POST-01 to G-POST-04
"""

from pathlib import Path
import tempfile
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from astro_test.analytics.post_fire_engine import PostFireDiagnosticEngine
from astro_test.contracts.post_fire import PostFireHotRunReport
from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig, WidgetPosition
from astro_test.ui.widgets.post_fire_summary import PostFireSummaryWidget


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def temp_report_dir():
    with tempfile.TemporaryDirectory() as td:
        yield Path(td)


# -----------------------------------------------------------------------------
# 1. Post-Fire Performance Integration & Trajectory Delineation
# -----------------------------------------------------------------------------
def test_post_fire_hot_run_data_reduction():
    """
    Synthesizes a realistic 5.0 second liquid rocket engine static firing:
    - 300 ms ignition rise
    - 3.4 s steady-state plateau at 25 kN thrust, 40 bar Pc, 6.2 kg/s LOX, 2.8 kg/s Fuel
    - 200 ms shutdown decay tail-off
    - Cutoff water hammer pressure pulse on oxidizer injector (+24.5 bar)
    """
    fs = 1000.0
    n_samples = 5000
    t = np.arange(n_samples) / fs

    fz = np.zeros(n_samples)
    pc = np.zeros(n_samples)
    m_ox = np.zeros(n_samples)
    m_fuel = np.zeros(n_samples)
    p_inj = np.zeros(n_samples)
    fx = np.zeros(n_samples)
    fy = np.zeros(n_samples)

    # Ignition rise (t = 0.5 to 0.8s)
    rise_mask = (t >= 0.5) & (t < 0.8)
    ramp = (t[rise_mask] - 0.5) / 0.3
    fz[rise_mask] = 25000.0 * ramp
    pc[rise_mask] = 40.0 * ramp
    m_ox[rise_mask] = 6.2 * ramp
    m_fuel[rise_mask] = 2.8 * ramp
    p_inj[rise_mask] = 52.0 * ramp

    # Steady plateau (t = 0.8 to 4.2s)
    plat_mask = (t >= 0.8) & (t < 4.2)
    fz[plat_mask] = 25000.0
    pc[plat_mask] = 40.0
    m_ox[plat_mask] = 6.2
    m_fuel[plat_mask] = 2.8
    p_inj[plat_mask] = 52.0
    fx[plat_mask] = 300.0  # 300 N side load
    fy[plat_mask] = 400.0  # 400 N side load -> 500 N resultant

    # Cutoff decay (t = 4.2 to 4.4s)
    decay_mask = (t >= 4.2) & (t < 4.4)
    decay = 1.0 - (t[decay_mask] - 4.2) / 0.2
    fz[decay_mask] = 25000.0 * decay
    pc[decay_mask] = 40.0 * decay
    m_ox[decay_mask] = 6.2 * decay
    m_fuel[decay_mask] = 2.8 * decay
    p_inj[decay_mask] = 52.0 * decay

    # Water hammer acoustic surge on injector at t = 4.22s (valve slam transient)
    wh_idx = int(4.22 * fs)
    p_inj[wh_idx : wh_idx + 10] += 29.7  # 46.8 + 29.7 = 76.5 bar (24.5 bar surge above 52.0 bar steady)

    report = PostFireDiagnosticEngine.analyze_hot_fire(
        time_s=t,
        thrust_z_n=fz,
        chamber_pressure_bar=pc,
        ox_mass_flow_kg_s=m_ox,
        fuel_mass_flow_kg_s=m_fuel,
        ox_injector_pressure_bar=p_inj,
        force_x_n=fx,
        force_y_n=fy,
        throat_area_m2=0.0038,
        c_star_theoretical_m_s=1780.0,
        proof_pressure_bar=120.0,
        run_id="HOTFIRE-RUN-VERIFY-01",
    )

    timing = report.timing
    perf = report.performance
    wh = report.cutoff_transients

    # 1. Timing Verifications
    assert np.isclose(timing.t_rise_ms, 240.0, atol=20.0)  # ~240 ms rise (10% to 90%)
    assert np.isclose(timing.t_burn_s, 3.4, atol=0.1)      # ~3.4 s plateau
    assert np.isclose(timing.t_action_s, 3.7, atol=0.2)    # ~3.7 s total action

    # 2. Performance Integrals Verifications
    expected_impulse = 25000.0 * 3.65  # ~91,250 N*s
    assert np.isclose(perf.total_impulse_ns, expected_impulse, rtol=0.05)
    # Action-time average thrust: I_tot / t_action (~23,680 N accounting for rise and decay ramps)
    assert np.isclose(perf.mean_thrust_n, 23680.0, rtol=0.05)
    assert np.isclose(perf.mean_mixture_ratio_of, 6.2 / 2.8, rtol=0.01)  # O/F = 2.214

    # Delivered Isp: I_tot / (m_prop * 9.80665)
    expected_m_prop = (6.2 + 2.8) * 3.65  # ~32.85 kg
    expected_isp = expected_impulse / (expected_m_prop * 9.80665)  # ~283 s
    assert np.isclose(perf.delivered_isp_s, expected_isp, rtol=0.05)

    # c* and c* efficiency
    assert perf.mean_c_star_m_s > 1500.0
    assert 85.0 <= perf.c_star_efficiency_pct <= 102.0

    # Thrust coefficient C_F = F / (P_c * A_t)
    # F ~ 23680 N, Pc = 40e5 Pa, At = 0.0038 m^2 -> Pc * At = 15,200 N -> CF ~ 1.56
    assert np.isclose(perf.mean_cf, 1.56, atol=0.1)

    # Thrust vector misalignment: sqrt(300^2 + 400^2) = 500 N plateau resultant (~493 N across 90% boundary)
    assert np.isclose(perf.mean_side_force_n, 493.0, atol=5.0)
    assert np.isclose(perf.mean_misalignment_deg, 1.19, atol=0.1)

    # 3. Cutoff Water Hammer Surge
    assert np.isclose(wh.peak_water_hammer_bar, 76.5, atol=1.0)
    assert np.isclose(wh.water_hammer_surge_bar, 24.5, atol=1.0)
    assert wh.proof_pressure_margin_pct > 30.0  # Safe margin against 120 bar proof

    # 4. Exit Gates
    assert all(report.gate_checks.values())


# -----------------------------------------------------------------------------
# 2. Publication-Quality PDF Report Generation
# -----------------------------------------------------------------------------
def test_post_fire_pdf_scorecard_generation(temp_report_dir: Path):
    """
    Verifies that PostFireDiagnosticEngine generates a valid, publication-ready
    PDF scorecard containing executive tables, timing milestones, and gate audits.
    """
    t = np.linspace(0, 4.0, 400)
    fz = 15000.0 * (t >= 0.5) * (t <= 3.5)
    pc = 35.0 * (t >= 0.5) * (t <= 3.5)
    m_ox = 4.0 * (t >= 0.5) * (t <= 3.5)
    m_fuel = 2.0 * (t >= 0.5) * (t <= 3.5)

    report = PostFireDiagnosticEngine.analyze_hot_fire(
        time_s=t,
        thrust_z_n=fz,
        chamber_pressure_bar=pc,
        ox_mass_flow_kg_s=m_ox,
        fuel_mass_flow_kg_s=m_fuel,
        run_id="HOTFIRE-PDF-TEST-01",
    )

    pdf_out = temp_report_dir / "official_scorecard.pdf"
    res_path = PostFireDiagnosticEngine.generate_pdf_report(report, pdf_out)

    assert res_path.exists()
    assert res_path.stat().st_size > 2000

    # Verify PDF magic bytes
    with open(res_path, "rb") as f:
        header = f.read(5)
        assert header == b"%PDF-"


# -----------------------------------------------------------------------------
# 3. PostFireSummaryWidget Qt Lifecycle & GUI Interaction
# -----------------------------------------------------------------------------
def test_post_fire_summary_widget_qt_lifecycle(qapp: QApplication):
    """
    Tests PySide6 PostFireSummaryWidget initialization, automated reduction execution,
    KPI card updates, and PDF export trigger.
    """
    cfg = WidgetConfig(
        widget_id="W-POSTFIRE-01",
        widget_type=WidgetCatalogType.POST_FIRE_SUMMARY,
        title="Hot-Fire Diagnostic Summary",
        channel_ids=["LC-THRUST-Z", "PT-CHAMBER"],
        position=WidgetPosition(dock_area="MAIN", row=0, col=0),
    )

    widget = PostFireSummaryWidget(config=cfg)
    assert widget.last_report is not None
    assert "kN·s" in widget.lbl_impulse.text()
    assert "s" in widget.lbl_isp.text()
    assert "m/s" in widget.lbl_cstar.text()

    # Re-run analysis
    rep = widget.run_synthetic_analysis()
    assert rep.performance.total_impulse_ns > 0.0

    # Test PDF export
    exported_pdf = widget.export_pdf_report()
    assert exported_pdf is not None
    assert exported_pdf.exists()

    # Refresh
    widget.on_refresh()
    assert widget.last_report is not None

    widget.close()


# -----------------------------------------------------------------------------
# 4. Strict Safety Boundary Verification (REQ-SAFE-001 / REQ-SAFE-002)
# -----------------------------------------------------------------------------
def test_safety_boundary_compliance():
    """Verifies REQ-SAFE-001 & REQ-SAFE-002: strictly advisory post-fire diagnostics."""
    engine = PostFireDiagnosticEngine
    prohibited = ["actuate", "command", "valve", "relay", "motor", "abort", "write_output", "fire_igniter"]
    attrs = [attr.lower() for attr in dir(engine)]
    for word in prohibited:
        assert not any(word in a for a in attrs), f"Prohibited actuation term '{word}' in PostFireDiagnosticEngine!"


def test_everest_ffsc_channels_and_metrics():
    """Verify EVEREST FFSC 800 kN channel preset and O/F, throttle %, c*, and chilldown metrics."""
    from astro_test.contracts.channel import get_everest_ffsc_channels
    from astro_test.analytics.post_fire_engine import compute_everest_ffsc_metrics

    chans = get_everest_ffsc_channels()
    assert "PT_CHAMBER_MAIN" in chans
    assert "PT_OXPB" in chans
    assert "PT_FPB" in chans
    assert chans["PT_CHAMBER_MAIN"].expected_rate_hz == 10000.0

    t = np.array([0.0, 10.0, 20.0], dtype=np.float64)
    temps = np.array([290.0, 190.0, 90.0], dtype=np.float64)
    metrics = compute_everest_ffsc_metrics(
        pc_bar=180.0,
        mdot_ox_kg_s=180.0,
        mdot_fuel_kg_s=50.0,
        thrust_kn=800.0,
        throat_area_m2=0.045,
        lox_temps_k=temps,
        time_s=t,
    )
    assert metrics["o_f_ratio"] == pytest.approx(3.6)
    assert metrics["throttle_pct"] == pytest.approx(100.0)
    assert metrics["c_star_m_s"] == pytest.approx(180.0 * 100_000.0 * 0.045 / 230.0)
    assert metrics["chilldown_slope_k_s"] == pytest.approx(-10.0)
