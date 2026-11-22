"""Unit Test Suite for GAP-12: Passive Valve Response Signature & Timing Metrology Engine.

Governing Specifications:
- ISA-75.01 / ISA-RP75.23 (Control Valve Response & Cavitation Metrology)
- ASME OM-2017 / ASME QME-1 (Qualification of Active Mechanical Equipment)
- ISO 5599 / NFPA T3.5.28 (Fluid Power Solenoid Dynamic Timing Standards)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Metrology & Advisory Visualization
"""

import math
from pathlib import Path
import pytest
import numpy as np
from PySide6.QtWidgets import QApplication

from astra_test.analytics.valve_engine import ValveDiagnosticEngine
from astra_test.contracts.valve import (
    CurrentCuspFeatures,
    SeatBounceMetrics,
    ValveActuationDirection,
    ValveDiagnosticReport,
    ValveHealthStatus,
    ValveMetrologyConfig,
    ValveTimingMetrics,
    ValveType,
)
from astra_test.contracts.workspace import WidgetCatalogType, WidgetConfig
from astra_test.ui.widgets.valve_inspector import ValveInspectorWidget


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def temp_valve_dir(tmp_path: Path) -> Path:
    d = tmp_path / "valve_reports"
    d.mkdir(parents=True, exist_ok=True)
    return d


# -----------------------------------------------------------------------------
# 1. Nominal Solenoid Valve Dynamic Timing & Cusp Extraction (ISA-75.01)
# -----------------------------------------------------------------------------
def test_valve_nominal_solenoid_timing():
    """
    Verifies nominal 24V solenoid opening transient:
    t_cmd = 20.0 ms, t_start = 26.0 ms (6 ms dead time), t_end = 45.0 ms (19 ms travel),
    Total response time = 25.0 ms.
    """
    fs = 10000.0  # 10 kHz
    n_samples = 1000
    t = np.arange(n_samples) / fs

    t_cmd = 0.020
    t_start = 0.026
    t_end = 0.045

    v_cmd = np.where(t >= t_cmd, 24.0, 0.0)
    i_sol = np.zeros(n_samples)

    for i, ti in enumerate(t):
        if ti < t_cmd:
            i_sol[i] = 0.0
        elif ti < t_start:
            dt = ti - t_cmd
            i_sol[i] = 0.65 * (1.0 - np.exp(-dt / 0.003))
        elif ti < t_end:
            frac = (ti - t_start) / (t_end - t_start)
            i_sol[i] = 0.65 - 0.17 * frac
        else:
            dt_s = ti - t_end
            i_sol[i] = 0.48 + 0.72 * (1.0 - np.exp(-dt_s / 0.010))

    config = ValveMetrologyConfig(
        valve_id="V-MOV-01",
        valve_type=ValveType.DIRECT_SOLENOID,
        direction=ValveActuationDirection.OPENING,
        nominal_voltage_v=24.0,
        nominal_response_time_ms=25.0,
        max_allowable_time_ms=35.0,
    )

    report = ValveDiagnosticEngine.analyze_valve_transient(
        time_s=t,
        command_voltage_v=v_cmd,
        solenoid_current_a=i_sol,
        config=config,
    )

    # Assertions
    assert report.health == ValveHealthStatus.HEALTHY_NOMINAL
    assert np.isclose(report.timing.t_cmd_s, 0.020, atol=0.001)
    assert np.isclose(report.timing.dead_time_ms, 6.0, atol=1.0)
    assert np.isclose(report.timing.travel_time_ms, 19.0, atol=1.5)
    assert np.isclose(report.timing.total_response_time_ms, 25.0, atol=1.5)
    assert abs(report.timing_drift_pct) <= 5.0

    cf = report.cusp_features
    assert cf is not None
    assert cf.has_cusp is True
    assert cf.cusp_depth_a is not None
    assert cf.cusp_depth_a > 0.05
    assert np.isclose(cf.holding_current_a, 1.2, atol=0.1)

    assert all(report.gate_checks.values())


# -----------------------------------------------------------------------------
# 2. Advisory Timing Drift Detection (ISA-RP75.23)
# -----------------------------------------------------------------------------
def test_valve_advisory_timing_drift():
    """
    Verifies that electromechanical timing drift (+14% above factory nominal)
    triggers ADVISORY_DRIFT health classification.
    """
    fs = 10000.0
    n_samples = 1000
    t = np.arange(n_samples) / fs

    t_cmd = 0.020
    # Drifted: dead time = 7.5 ms, travel = 21.0 ms -> total = 28.5 ms (14% above 25 ms)
    t_start = 0.0275
    t_end = 0.0485

    v_cmd = np.where(t >= t_cmd, 24.0, 0.0)
    i_sol = np.zeros(n_samples)

    for i, ti in enumerate(t):
        if ti < t_cmd:
            i_sol[i] = 0.0
        elif ti < t_start:
            dt = ti - t_cmd
            i_sol[i] = 0.65 * (1.0 - np.exp(-dt / 0.003))
        elif ti < t_end:
            frac = (ti - t_start) / (t_end - t_start)
            i_sol[i] = 0.65 - 0.17 * frac
        else:
            dt_s = ti - t_end
            i_sol[i] = 0.48 + 0.72 * (1.0 - np.exp(-dt_s / 0.010))

    config = ValveMetrologyConfig(
        valve_id="V-MFV-01",
        nominal_response_time_ms=25.0,
        max_allowable_time_ms=35.0,
    )

    report = ValveDiagnosticEngine.analyze_valve_transient(
        time_s=t,
        command_voltage_v=v_cmd,
        solenoid_current_a=i_sol,
        config=config,
    )

    assert report.health == ValveHealthStatus.ADVISORY_DRIFT
    assert report.timing_drift_pct > 10.0


# -----------------------------------------------------------------------------
# 3. Severe Degradation Warning (Exceeds Maximum Allowable Stroke Time)
# -----------------------------------------------------------------------------
def test_valve_warning_severe_degradation():
    """
    Verifies that response time exceeding max_allowable_time_ms triggers
    WARNING_DEGRADED.
    """
    fs = 10000.0
    n_samples = 1000
    t = np.arange(n_samples) / fs

    t_cmd = 0.020
    # Degraded: stroke takes 38 ms (exceeds 35 ms limit)
    t_start = 0.030
    t_end = 0.058

    v_cmd = np.where(t >= t_cmd, 24.0, 0.0)
    i_sol = np.zeros(n_samples)
    for i, ti in enumerate(t):
        if ti < t_cmd:
            i_sol[i] = 0.0
        elif ti < t_start:
            dt = ti - t_cmd
            i_sol[i] = 0.65 * (1.0 - np.exp(-dt / 0.003))
        elif ti < t_end:
            frac = (ti - t_start) / (t_end - t_start)
            i_sol[i] = 0.65 - 0.17 * frac
        else:
            dt_s = ti - t_end
            i_sol[i] = 0.48 + 0.72 * (1.0 - np.exp(-dt_s / 0.010))

    config = ValveMetrologyConfig(
        valve_id="V-MOV-DEGRADED",
        nominal_response_time_ms=25.0,
        max_allowable_time_ms=35.0,
    )

    report = ValveDiagnosticEngine.analyze_valve_transient(
        time_s=t,
        command_voltage_v=v_cmd,
        solenoid_current_a=i_sol,
        config=config,
    )

    assert report.health == ValveHealthStatus.WARNING_DEGRADED
    assert report.timing.total_response_time_ms > 35.0


# -----------------------------------------------------------------------------
# 4. LVDT Displacement & Mechanical Seat Bounce Analysis
# -----------------------------------------------------------------------------
def test_valve_lvdt_seat_bounce_metrology():
    """
    Verifies stem displacement stroke analysis, peak velocity calculation,
    and seat bounce oscillation evaluation.
    """
    fs = 10000.0
    n_samples = 1000
    t = np.arange(n_samples) / fs

    t_cmd = 0.020
    t_start = 0.026
    t_end = 0.045
    stroke_mm = 12.0

    v_cmd = np.where(t >= t_cmd, 24.0, 0.0)
    x_lvdt = np.zeros(n_samples)

    for i, ti in enumerate(t):
        if ti < t_start:
            x_lvdt[i] = 0.0
        elif ti < t_end:
            dt_m = (ti - t_start) / (t_end - t_start)
            x_lvdt[i] = stroke_mm * (0.5 - 0.5 * math.cos(dt_m * math.pi))
        else:
            dt_s = ti - t_end
            # 4% seat bounce decaying rapidly
            bounce = 0.04 * stroke_mm * np.exp(-dt_s / 0.005) * np.sin(2.0 * math.pi * 300.0 * dt_s)
            x_lvdt[i] = stroke_mm + bounce

    config = ValveMetrologyConfig(
        valve_id="V-LVDT-01",
        nominal_response_time_ms=25.0,
        max_allowable_time_ms=35.0,
        rated_stroke_mm=12.0,
        max_allowable_bounce_pct=10.0,
    )

    report = ValveDiagnosticEngine.analyze_valve_transient(
        time_s=t,
        command_voltage_v=v_cmd,
        displacement_mm=x_lvdt,
        config=config,
    )

    assert report.timing.peak_velocity_m_s is not None
    assert report.timing.peak_velocity_m_s > 0.5  # Realistic peak velocity

    bm = report.bounce
    assert bm.bounce_detected is True
    assert bm.is_bounce_acceptable is True
    assert bm.peak_bounce_pct < 6.0  # ~4%
    assert bm.bounce_settling_time_ms < 15.0


# -----------------------------------------------------------------------------
# 5. Publication-Ready PDF Signature Sheet Generation
# -----------------------------------------------------------------------------
def test_valve_pdf_signature_sheet_generation(temp_valve_dir: Path):
    """
    Verifies ReportLab PDF compilation of official Valve Response Signature Diagnostic Sheet.
    """
    fs = 5000.0
    t = np.arange(500) / fs
    v_cmd = np.full(500, 24.0)
    i_sol = np.full(500, 1.2)

    config = ValveMetrologyConfig(
        valve_id="V-CERT-01",
        nominal_response_time_ms=25.0,
        max_allowable_time_ms=35.0,
        rated_stroke_mm=10.0,
    )

    pdf_out = temp_valve_dir / "official_valve_signature.pdf"
    report = ValveDiagnosticEngine.analyze_valve_transient(
        time_s=t,
        command_voltage_v=v_cmd,
        solenoid_current_a=i_sol,
        config=config,
        output_pdf_path=pdf_out,
    )

    assert pdf_out.exists()
    assert pdf_out.stat().st_size > 2000
    assert report.pdf_path == str(pdf_out)


# -----------------------------------------------------------------------------
# 6. Workspace Widget UI Integration & Rendering
# -----------------------------------------------------------------------------
def test_valve_inspector_widget_lifecycle(qapp: QApplication):
    """
    Verifies ValveInspectorWidget initialization, UI cards, valve combo selection,
    and synthetic profiling analysis.
    """
    cfg = WidgetConfig(
        widget_id="W-VALVE-INSPECT-01",
        widget_type=WidgetCatalogType.VALVE_INSPECTOR,
        title="Valve Response Inspector",
        channel_ids=["CH-V-CMD-01", "CH-I-SOL-01"],
    )

    widget = ValveInspectorWidget(config=cfg)

    # Initial nominal MOV analysis
    assert widget.last_report is not None
    assert widget.last_report.health == ValveHealthStatus.HEALTHY_NOMINAL
    assert "ms" in widget.lbl_total.text()
    assert "ms" in widget.lbl_dead.text()
    assert "HEALTHY" in widget.lbl_health.text()

    # Switch to drifted MFV
    widget.valve_combo.setCurrentIndex(1)
    assert widget.last_report.config.valve_id == "V-MFV-01"

    # Export PDF method
    pdf_path = widget.export_pdf_report()
    assert pdf_path is not None
    assert Path(pdf_path).exists()

    widget.close()


# -----------------------------------------------------------------------------
# 7. Safety Boundary Compliance (REQ-SAFE-001, REQ-SAFE-002)
# -----------------------------------------------------------------------------
def test_valve_safety_boundary_compliance():
    """
    Verifies that neither ValveDiagnosticEngine nor ValveInspectorWidget contains
    actuation, relay, pulse, or commanding methods.
    """
    forbidden_methods = [
        "actuate",
        "command",
        "open_valve",
        "close_valve",
        "pulse_solenoid",
        "drive_coil",
        "set_voltage",
        "trip",
        "abort",
    ]

    for m in forbidden_methods:
        assert not hasattr(ValveDiagnosticEngine, m), f"Engine contains forbidden method '{m}'"
        assert not hasattr(ValveInspectorWidget, m), f"Widget contains forbidden method '{m}'"
