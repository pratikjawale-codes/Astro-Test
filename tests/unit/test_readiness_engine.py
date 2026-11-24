"""Automated Verification Suite for Pre-Fire Readiness & Chilldown Advisory Engine (Gap 9).

Governing Specifications:
- NASA-STD-5001 / AIAA S-080 (Rocket Propulsion Test Stand Instrumentation & Readiness)
- NASA SP-194 (Liquid Rocket Engine Combustion & Injector Dynamics)
- ISO 2715 / ASTM E74 (Metrology, Flow & Multi-Component Transducer Calibration)
- REQ-SAFE-001 / REQ-SAFE-002: Passive Read-Only Advisory Safety Boundary
- Physical Validity Gates: G-READY-01 to G-READY-04
"""

import pytest
from PySide6.QtWidgets import QApplication

from astro_test.analytics.readiness_engine import PreFireReadinessEngine
from astro_test.contracts.readiness import (
    CheckStatus,
    ReadinessCheckItem,
    ReadinessEvaluationConfig,
    ReadinessEvaluationReport,
    ReadinessSubsystem,
    ReadinessVerdict,
)
from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig, WidgetPosition
from astro_test.ui.widgets.readiness_inspector import ReadinessInspectorWidget


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


# -----------------------------------------------------------------------------
# 1. Configuration & Validation Tests
# -----------------------------------------------------------------------------
def test_readiness_config_validation():
    """Verifies ReadinessEvaluationConfig model validation and physical thresholds."""
    cfg = ReadinessEvaluationConfig(
        lox_max_temp_k=90.188,
        chilldown_max_slope_k_s=0.05,
        min_injector_stiffness_pct=15.0,
        min_disk_space_gb=5.0,
    )
    assert cfg.lox_max_temp_k == 90.188
    assert cfg.chilldown_max_slope_k_s == 0.05
    assert cfg.min_injector_stiffness_pct == 15.0

    # Negative temperature rejected
    with pytest.raises(ValueError):
        ReadinessEvaluationConfig(lox_max_temp_k=-10.0)

    # Sub-5% stiffness margin rejected
    with pytest.raises(ValueError):
        ReadinessEvaluationConfig(min_injector_stiffness_pct=2.0)


# -----------------------------------------------------------------------------
# 2. Nominal Terminal Countdown -> GO_FOR_HOTFIRE
# -----------------------------------------------------------------------------
def test_nominal_prefire_readiness_verdict_go():
    """
    Simulates a fully primed, verified rocket test stand:
    - LOX steady at 88.5 K (< 90.188 K), thermal slope 0.012 K/s (< 0.05 K/s)
    - Tank pressures nominal (55 bar ox, 58 bar fuel)
    - Injector stiffness nominal (20% > 15% acoustic margin)
    - Thrust stand tare nominal (max offset 0.08% < 0.5% FS)
    - 0 expired sensor calibrations, 0 dropped frames
    - Direct streaming sink armed, 85 GB disk space
    """
    engine = PreFireReadinessEngine()
    report: ReadinessEvaluationReport = engine.evaluate_readiness(
        run_id="HOTFIRE-RUN-NOMINAL-01",
        cryo_lox_temp_k=88.5,
        cryo_lox_slope_k_s=0.012,
        cryo_fuel_temp_k=295.0,
        is_fuel_cryogenic=False,
        ox_tank_pressure_bar=55.0,
        fuel_tank_pressure_bar=58.0,
        chamber_pressure_target_bar=40.0,
        injector_delta_p_ox_bar=8.0,
        injector_delta_p_fuel_bar=8.5,
        thrust_stand_tare_offsets_pct=[0.05, -0.04, 0.08, 0.02, -0.03, 0.01],
        thrust_stand_excitation_v=10.01,
        thrust_stand_cal_valid=True,
        sensor_calibration_expired=[],
        ingestion_dropped_samples=0,
        direct_sink_armed=True,
        available_disk_space_gb=85.0,
        prefire_acoustic_psd_db=-28.5,
    )

    assert report.verdict == ReadinessVerdict.GO_FOR_HOTFIRE
    assert report.failed_checks == 0
    assert len(report.hold_reasons) == 0
    assert report.passed_checks >= 10
    assert all(report.gate_checks.values())
    assert "ADVISORY" in report.advisory_notice


# -----------------------------------------------------------------------------
# 3. Cryogenic Chilldown Hold Rejection
# -----------------------------------------------------------------------------
def test_cryogenic_warm_feedline_hold():
    """Verifies that warm LOX feedline (98.2 K > 90.188 K) forces NO_GO_HOLD with vapor risk rationale."""
    engine = PreFireReadinessEngine()
    report = engine.evaluate_readiness(
        run_id="HOTFIRE-RUN-WARM-01",
        cryo_lox_temp_k=98.2,  # Warm LOX!
        cryo_lox_slope_k_s=0.02,
        ox_tank_pressure_bar=55.0,
        fuel_tank_pressure_bar=58.0,
        chamber_pressure_target_bar=40.0,
        injector_delta_p_ox_bar=8.0,
        injector_delta_p_fuel_bar=8.5,
    )

    assert report.verdict == ReadinessVerdict.NO_GO_HOLD
    assert report.failed_checks >= 1
    assert any("cavitation risk" in h.lower() or "warm" in h.lower() for h in report.hold_reasons)


def test_cryogenic_unsteady_thermal_slope_hold():
    """Verifies that high thermal slope (|dT/dt| = 0.15 K/s > 0.05 K/s) forces NO_GO_HOLD."""
    engine = PreFireReadinessEngine()
    report = engine.evaluate_readiness(
        run_id="HOTFIRE-RUN-TRANSIENT-01",
        cryo_lox_temp_k=89.0,
        cryo_lox_slope_k_s=0.15,  # Unsteady chilldown transient!
        ox_tank_pressure_bar=55.0,
        fuel_tank_pressure_bar=58.0,
        chamber_pressure_target_bar=40.0,
        injector_delta_p_ox_bar=8.0,
        injector_delta_p_fuel_bar=8.5,
    )

    assert report.verdict == ReadinessVerdict.NO_GO_HOLD
    assert any("chilldown transient" in h.lower() for h in report.hold_reasons)


# -----------------------------------------------------------------------------
# 4. Injector Acoustic Stiffness & Tank Pressure Holds
# -----------------------------------------------------------------------------
def test_injector_acoustic_stiffness_chug_hold():
    """
    Verifies that low injector pressure drop (dP/Pc = 3.0 / 40.0 = 7.5% < 15.0%)
    forces NO_GO_HOLD due to low-frequency chugging instability risk.
    """
    engine = PreFireReadinessEngine()
    report = engine.evaluate_readiness(
        run_id="HOTFIRE-RUN-CHUG-RISK",
        ox_tank_pressure_bar=55.0,
        fuel_tank_pressure_bar=58.0,
        chamber_pressure_target_bar=40.0,
        injector_delta_p_ox_bar=3.0,  # 7.5% stiff (< 15% minimum!)
        injector_delta_p_fuel_bar=8.5,
    )

    assert report.verdict == ReadinessVerdict.NO_GO_HOLD
    assert any("chug" in h.lower() for h in report.hold_reasons)


def test_tank_pressure_out_of_bounds_hold():
    """Verifies that under-pressurized oxidizer tank (22 bar < 30 bar) forces NO_GO_HOLD."""
    engine = PreFireReadinessEngine()
    report = engine.evaluate_readiness(
        run_id="HOTFIRE-RUN-LOW-TANK-P",
        ox_tank_pressure_bar=22.0,  # Under-pressure!
        fuel_tank_pressure_bar=58.0,
        chamber_pressure_target_bar=40.0,
        injector_delta_p_ox_bar=8.0,
        injector_delta_p_fuel_bar=8.5,
    )

    assert report.verdict == ReadinessVerdict.NO_GO_HOLD
    assert any("oxidizer tank pressure" in h.lower() for h in report.hold_reasons)


# -----------------------------------------------------------------------------
# 5. Metrological Integrity & Continuity Holds
# -----------------------------------------------------------------------------
def test_sensor_calibration_expiration_and_dropped_samples_holds():
    """Verifies that expired calibration certificates (SEN-04) and dropped frames force NO_GO_HOLD."""
    engine = PreFireReadinessEngine()
    report = engine.evaluate_readiness(
        run_id="HOTFIRE-RUN-CAL-EXPIRED",
        sensor_calibration_expired=["PT-OX-INJ-01", "LC-AXIAL-01"],
        ingestion_dropped_samples=25,
    )

    assert report.verdict == ReadinessVerdict.NO_GO_HOLD
    assert report.failed_checks >= 2
    assert any("expired" in h.lower() for h in report.hold_reasons)
    assert any("dropped" in h.lower() for h in report.hold_reasons)


# -----------------------------------------------------------------------------
# 6. Thrust Stand Tare & Storage Holds
# -----------------------------------------------------------------------------
def test_thrust_stand_tare_and_storage_holds():
    """Verifies that un-zeroed load cells (>0.5% FS) and disarmed streaming sink trigger NO_GO_HOLD."""
    engine = PreFireReadinessEngine()
    report = engine.evaluate_readiness(
        run_id="HOTFIRE-RUN-TARE-FAIL",
        thrust_stand_tare_offsets_pct=[0.05, 1.25, -0.02, 0.01, 0.03, -0.02],  # 1.25% FS tare error!
        thrust_stand_excitation_v=9.1,  # Excitation out of 10.0 +/- 0.2 V!
        direct_sink_armed=False,  # Sink disarmed!
        available_disk_space_gb=1.5,  # Disk space < 5.0 GB!
    )

    assert report.verdict == ReadinessVerdict.NO_GO_HOLD
    assert any("tare" in h.lower() for h in report.hold_reasons)
    assert any("excitation" in h.lower() for h in report.hold_reasons)
    assert any("sink" in h.lower() for h in report.hold_reasons)
    assert any("disk" in h.lower() for h in report.hold_reasons)


# -----------------------------------------------------------------------------
# 7. ReadinessInspectorWidget Qt Lifecycle & GUI Interaction
# -----------------------------------------------------------------------------
def test_readiness_inspector_widget_qt_lifecycle(qapp: QApplication):
    """
    Tests PySide6 ReadinessInspectorWidget initialization, nominal evaluation rendering,
    hold injection rendering, and table population.
    """
    cfg = WidgetConfig(
        widget_id="W-READINESS-01",
        widget_type=WidgetCatalogType.READINESS_INSPECTOR,
        title="Pre-Fire Readiness Inspector",
        channel_ids=["PT-OX", "PT-FUEL"],
        position=WidgetPosition(dock_area="MAIN", row=0, col=0),
    )

    widget = ReadinessInspectorWidget(config=cfg)
    assert widget.engine is not None
    assert widget.table is not None

    # Nominal evaluation test
    rep_nom = widget.run_nominal_evaluation()
    assert rep_nom.verdict == ReadinessVerdict.GO_FOR_HOTFIRE
    assert "GO FOR HOTFIRE" in widget.lbl_verdict.text()
    assert widget.table.rowCount() == rep_nom.total_checks

    # Injected hold evaluation test
    rep_hold = widget.run_hold_evaluation()
    assert rep_hold.verdict == ReadinessVerdict.NO_GO_HOLD
    assert "NO GO HOLD" in widget.lbl_verdict.text()
    assert len(rep_hold.hold_reasons) >= 5
    assert "ACTIVE CRITICAL HOLDS:" in widget.hold_box.text()

    # Manual refresh
    widget.on_refresh()
    assert widget.last_report.verdict == ReadinessVerdict.GO_FOR_HOTFIRE

    widget.close()


# -----------------------------------------------------------------------------
# 8. Strict Safety Boundary Verification (REQ-SAFE-001 / REQ-SAFE-002)
# -----------------------------------------------------------------------------
def test_safety_boundary_compliance():
    """Verifies REQ-SAFE-001 & REQ-SAFE-002: strictly advisory pre-fire assessment."""
    engine = PreFireReadinessEngine()
    prohibited = ["actuate", "command", "valve", "relay", "motor", "abort", "write_output", "fire_igniter"]
    attrs = [attr.lower() for attr in dir(engine)]
    for word in prohibited:
        assert not any(word in a for a in attrs), f"Prohibited actuation term '{word}' in PreFireReadinessEngine!"
