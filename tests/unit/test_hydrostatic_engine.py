"""Unit Test Suite for GAP-11: Pressure Vessel Hydrostatic Proof & Burst Testing Engine.

Governing Specifications:
- ASME Boiler and Pressure Vessel Code (BPVC), Section VIII, Division 1 & Division 2
- ISO 11439 / ISO 19881 (Gas Cylinders & High-Pressure Fluid Vessels)
- CGA C-1 (Methods for Pressure Testing Compressed Gas Cylinders)
- ASTM E1003 (Standard Practice for Hydrostatic Leak Testing)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

from pathlib import Path
import pytest
import numpy as np
from PySide6.QtWidgets import QApplication

from astro_test.analytics.hydrostatic_engine import HydrostaticDiagnosticEngine
from astro_test.contracts.hydrostatic import (
    HydrostaticInspectionReport,
    HydrostaticTestConfig,
    HydrostaticTestType,
    HydrostaticTestVerdict,
)
from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig
from astro_test.ui.widgets.hydrostatic_inspector import HydrostaticInspectorWidget


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def temp_cert_dir(tmp_path: Path) -> Path:
    d = tmp_path / "hydro_certs"
    d.mkdir(parents=True, exist_ok=True)
    return d


# -----------------------------------------------------------------------------
# 1. Nominal Hydrostatic Proof Test Verification (ASME Sec VIII Div 1/2)
# -----------------------------------------------------------------------------
def test_hydrostatic_proof_test_nominal():
    """
    Verifies nominal proof test: 0 -> 300 bar ramp (5 bar/s), 300s dwell hold
    with 0.02 bar/min decay (< allowed 0.05 bar/min).
    """
    fs = 10.0
    n_samples = 4000
    t = np.arange(n_samples) / fs
    p = np.zeros(n_samples)
    v = np.zeros(n_samples)

    # 1. Ramp up: 0 to 60s -> 5 bar/s to 300 bar
    ramp_mask = (t >= 0.0) & (t < 60.0)
    p[ramp_mask] = 5.0 * t[ramp_mask]
    v[ramp_mask] = 0.0035 * p[ramp_mask]

    # 2. Holding dwell: 60 to 360s (300s duration) with 0.10 bar drop (0.02 bar/min)
    dwell_mask = (t >= 60.0) & (t < 360.0)
    t_dw = t[dwell_mask] - 60.0
    p[dwell_mask] = 300.0 - (0.10 * (t_dw / 300.0))
    v[dwell_mask] = 0.0035 * p[dwell_mask]

    # 3. Depressurization
    vent_mask = (t >= 360.0)
    decay = np.maximum(0.0, 1.0 - (t[vent_mask] - 360.0) / 40.0)
    p[vent_mask] = 299.9 * decay
    v[vent_mask] = (0.0035 * 300.0 * decay) + 0.02 * (1.0 - decay)

    config = HydrostaticTestConfig(
        test_id="HYD-TEST-NOMINAL-01",
        vessel_serial="SN-TEST-COPV-01",
        vessel_type="Type IV Composite",
        test_type=HydrostaticTestType.PROOF_PRESSURE,
        medium="WATER",
        mawp_bar=200.0,
        proof_factor=1.5,
        target_proof_pressure_bar=300.0,
        required_dwell_time_s=300.0,
        max_ramp_rate_bar_s=6.0,
        max_allowable_leak_rate_bar_min=0.05,
        vessel_internal_volume_liters=20.0,
    )

    report = HydrostaticDiagnosticEngine.analyze_proof_test(
        time_s=t,
        pressure_bar=p,
        config=config,
        volume_injected_liters=v,
    )

    # Assertions
    assert report.verdict == HydrostaticTestVerdict.PROOF_PASSED
    assert np.isclose(report.max_ramp_rate_recorded_bar_s, 5.0, atol=0.1)

    dw = report.dwell_metrics
    assert dw is not None
    assert dw.holding_dwell_met is True
    assert dw.is_leak_acceptable is True
    assert np.isclose(dw.dwell_duration_s, 300.0, atol=1.0)
    assert np.isclose(dw.pressure_decay_bar, 0.10, atol=0.01)
    assert np.isclose(dw.leak_rate_bar_min, 0.02, atol=0.005)

    pl = report.plastic_metrics
    assert pl is not None
    assert pl.is_yield_acceptable is True
    assert pl.permanent_expansion_pct < 5.0  # Well below 10% CGA C-1 limit
    assert pl.yield_onset_detected is False

    assert all(report.gate_checks.values())


# -----------------------------------------------------------------------------
# 2. Hydrostatic Proof Test Failure: Excessive Leak Decay
# -----------------------------------------------------------------------------
def test_hydrostatic_proof_test_excessive_leak():
    """
    Verifies that pressure decay exceeding specification (e.g. 0.30 bar/min > 0.05 bar/min)
    results in formal PROOF_FAILED_LEAK verdict.
    """
    fs = 10.0
    n_samples = 4000
    t = np.arange(n_samples) / fs
    p = np.zeros(n_samples)

    # Ramp up
    ramp_mask = (t >= 0.0) & (t < 60.0)
    p[ramp_mask] = 5.0 * t[ramp_mask]

    # Holding dwell with severe leak: 1.5 bar drop over 300s -> 0.30 bar/min
    dwell_mask = (t >= 60.0) & (t < 360.0)
    t_dw = t[dwell_mask] - 60.0
    p[dwell_mask] = 300.0 - (1.50 * (t_dw / 300.0))

    vent_mask = (t >= 360.0)
    decay = np.maximum(0.0, 1.0 - (t[vent_mask] - 360.0) / 40.0)
    p[vent_mask] = 298.5 * decay

    config = HydrostaticTestConfig(
        test_id="HYD-TEST-LEAK-01",
        vessel_serial="SN-FAULTY-SEAL-01",
        vessel_type="Metallic Titanium Tank",
        test_type=HydrostaticTestType.PROOF_PRESSURE,
        medium="WATER",
        mawp_bar=200.0,
        proof_factor=1.5,
        target_proof_pressure_bar=300.0,
        required_dwell_time_s=300.0,
        max_ramp_rate_bar_s=6.0,
        max_allowable_leak_rate_bar_min=0.05,
    )

    report = HydrostaticDiagnosticEngine.analyze_proof_test(
        time_s=t,
        pressure_bar=p,
        config=config,
    )

    assert report.verdict == HydrostaticTestVerdict.PROOF_FAILED_LEAK
    assert report.dwell_metrics.is_leak_acceptable is False
    assert np.isclose(report.dwell_metrics.leak_rate_bar_min, 0.30, atol=0.02)
    assert report.gate_checks["G-HYD-04"] is False


# -----------------------------------------------------------------------------
# 3. Volumetric Expansion & Plastic Yielding Detection (CGA C-1)
# -----------------------------------------------------------------------------
def test_hydrostatic_plastic_yield_detection():
    """
    Verifies detection of plastic yield onset when dP/dV non-linearity occurs
    and permanent expansion exceeds allowable limits.
    """
    fs = 10.0
    n_samples = 4000
    t = np.arange(n_samples) / fs
    p = np.zeros(n_samples)
    v = np.zeros(n_samples)

    ramp_mask = (t >= 0.0) & (t < 60.0)
    p[ramp_mask] = 5.0 * t[ramp_mask]
    # Linear elastic expansion up to 200 bar, then plastic stretching
    v[ramp_mask] = np.where(
        p[ramp_mask] <= 200.0,
        0.0035 * p[ramp_mask],
        0.70 + 0.015 * (p[ramp_mask] - 200.0),  # Rapid plastic expansion
    )

    dwell_mask = (t >= 60.0) & (t < 360.0)
    p[dwell_mask] = 300.0
    v[dwell_mask] = 0.70 + 0.015 * 100.0  # 2.20 L

    # Depressurization with large permanent deformation: 0.8 L retained (> 10%)
    vent_mask = (t >= 360.0)
    decay = np.maximum(0.0, 1.0 - (t[vent_mask] - 360.0) / 40.0)
    p[vent_mask] = 300.0 * decay
    v[vent_mask] = (2.20 - 0.80) * decay + 0.80

    config = HydrostaticTestConfig(
        test_id="HYD-TEST-YIELD-01",
        vessel_serial="SN-OVERSTRESSED-01",
        vessel_type="Al-Li Liner",
        test_type=HydrostaticTestType.PROOF_PRESSURE,
        medium="WATER",
        mawp_bar=200.0,
        proof_factor=1.5,
        target_proof_pressure_bar=300.0,
        required_dwell_time_s=300.0,
    )

    report = HydrostaticDiagnosticEngine.analyze_proof_test(
        time_s=t,
        pressure_bar=p,
        config=config,
        volume_injected_liters=v,
    )

    pl = report.plastic_metrics
    assert pl is not None
    assert pl.yield_onset_detected is True
    assert pl.yield_pressure_bar is not None
    assert 180.0 <= pl.yield_pressure_bar <= 220.0
    # Permanent expansion ratio: 0.8 / 2.20 = ~36.4% (> 10% limit)
    assert pl.permanent_expansion_pct > 10.0
    assert pl.is_yield_acceptable is False
    assert report.verdict == HydrostaticTestVerdict.PROOF_FAILED_PLASTIC_YIELD


# -----------------------------------------------------------------------------
# 4. Destructive Burst Rupture Dynamics & Energy Release
# -----------------------------------------------------------------------------
def test_hydrostatic_burst_test_analysis():
    """
    Verifies burst test peak pressure latching, burst factor to MAWP,
    time to burst, rupture depressurization rate, and stored energy.
    """
    fs = 20.0
    n_samples = 2000
    t = np.arange(n_samples) / fs
    p = np.zeros(n_samples)

    # Monotonic ramp to 642.5 bar at t = 80s (3.21x MAWP)
    ramp_mask = (t <= 80.0)
    p[ramp_mask] = (642.5 / 80.0) * t[ramp_mask]

    # Rupture collapse at t = 80.05s
    collapse_mask = (t > 80.0)
    p[collapse_mask] = 0.0

    config = HydrostaticTestConfig(
        test_id="BRST-QUAL-001",
        vessel_serial="SN-BURST-LOT1",
        vessel_type="Type IV Composite",
        test_type=HydrostaticTestType.BURST_PRESSURE,
        medium="WATER",
        mawp_bar=200.0,
        proof_factor=1.5,
        target_proof_pressure_bar=300.0,
        design_burst_pressure_bar=600.0,  # 3.0x MAWP requirement
        vessel_internal_volume_liters=25.0,
    )

    report = HydrostaticDiagnosticEngine.analyze_burst_test(
        time_s=t,
        pressure_bar=p,
        config=config,
    )

    assert report.verdict == HydrostaticTestVerdict.BURST_RECORDED_PASSED
    bm = report.burst_metrics
    assert bm is not None
    assert np.isclose(bm.peak_burst_pressure_bar, 642.5, atol=0.1)
    assert np.isclose(bm.burst_ratio_to_mawp, 642.5 / 200.0, atol=0.01)
    assert bm.burst_ratio_to_design > 1.0  # 642.5 / 600 = 1.07x
    assert bm.is_burst_compliant is True
    assert bm.stored_energy_joules > 0.0
    assert bm.tnt_equivalent_grams > 0.0
    assert bm.rupture_depressurization_rate_bar_s < -500.0
    assert all(report.gate_checks.values())


# -----------------------------------------------------------------------------
# 5. Publication-Ready PDF Inspection Certificate Compilation
# -----------------------------------------------------------------------------
def test_hydrostatic_pdf_certificate_generation(temp_cert_dir: Path):
    """
    Verifies ReportLab PDF generation of official inspection certificates
    for both proof and burst test runs.
    """
    fs = 10.0
    t = np.arange(400) / fs
    p = np.full(400, 300.0)
    v = np.full(400, 1.05)

    config = HydrostaticTestConfig(
        test_id="HYD-CERT-TEST-01",
        vessel_serial="SN-CERT-COPV-01",
        vessel_type="Type IV Composite Tank",
        test_type=HydrostaticTestType.PROOF_PRESSURE,
        medium="WATER",
        mawp_bar=200.0,
        proof_factor=1.5,
        target_proof_pressure_bar=300.0,
        required_dwell_time_s=30.0,
    )

    pdf_out = temp_cert_dir / "official_hydro_cert.pdf"
    report = HydrostaticDiagnosticEngine.analyze_proof_test(
        time_s=t,
        pressure_bar=p,
        config=config,
        volume_injected_liters=v,
        output_pdf_path=pdf_out,
    )

    assert pdf_out.exists()
    assert pdf_out.stat().st_size > 2000
    assert report.pdf_path == str(pdf_out)


# -----------------------------------------------------------------------------
# 6. Workspace Widget UI Integration & Rendering
# -----------------------------------------------------------------------------
def test_hydrostatic_inspector_widget_lifecycle(qapp: QApplication):
    """
    Verifies HydrostaticInspectorWidget initialization, UI cards, mode switching,
    and synthetic analysis execution.
    """
    cfg = WidgetConfig(
        widget_id="W-HYDRO-INSPECT-01",
        widget_type=WidgetCatalogType.HYDROSTATIC_INSPECTOR,
        title="Hydrostatic Test Stand Metrology",
        channel_ids=["CH-PT-HYDRO-01", "CH-FM-VOL-01"],
    )

    widget = HydrostaticInspectorWidget(config=cfg)

    # Initial proof analysis
    assert widget.last_report is not None
    assert widget.last_report.verdict == HydrostaticTestVerdict.PROOF_PASSED
    assert "bar" in widget.lbl_pressure.text()
    assert "bar/min" in widget.lbl_leak.text()
    assert "PASSED" in widget.lbl_verdict.text()

    # Switch to burst mode
    widget.mode_combo.setCurrentIndex(1)
    assert widget.last_report.verdict == HydrostaticTestVerdict.BURST_RECORDED_PASSED
    assert "642.5" in widget.lbl_pressure.text()
    assert "Rupture" in widget.lbl_yield.text()

    # Export PDF method
    pdf_path = widget.export_pdf_certificate()
    assert pdf_path is not None
    assert Path(pdf_path).exists()

    widget.close()


# -----------------------------------------------------------------------------
# 7. Safety Boundary Compliance (REQ-SAFE-001, REQ-SAFE-002)
# -----------------------------------------------------------------------------
def test_hydrostatic_safety_boundary_compliance():
    """
    Verifies that neither the engine nor widget contains actuation or pump control methods.
    """
    forbidden_methods = [
        "actuate",
        "command",
        "open_valve",
        "close_valve",
        "pump_start",
        "pump_stop",
        "set_pressure",
        "trip",
        "abort",
    ]

    for m in forbidden_methods:
        assert not hasattr(HydrostaticDiagnosticEngine, m), f"Engine contains forbidden method '{m}'"
        assert not hasattr(HydrostaticInspectorWidget, m), f"Widget contains forbidden method '{m}'"
