"""Unit and UI integration tests for RocketOverviewWidget (GAP-06).

Verifies:
- Widget factory instantiation and catalog type binding.
- Real-time propulsion parameter calculation (Pc, Fz, O/F, c*, eta_c*, Delta-P, stiffness).
- Acoustic stiffness safety margin monitoring (>=15% margin vs <15% degraded alert).
- Thrust vector misalignment angle computation.
- Cryogenic chilldown phase indication.
- REQ-SAFE-001 & REQ-SAFE-002: Zero command authority, strictly advisory monitoring.
"""

from datetime import datetime, timezone
import pytest
from PySide6.QtWidgets import QApplication

from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig
from astro_test.ui.widgets.factory import WidgetFactory
from astro_test.ui.widgets.rocket_overview import RocketOverviewWidget


def make_meas(cid: str, val: float, seq: int = 1) -> MeasurementRecord:
    """Helper to construct a valid MeasurementRecord."""
    now = datetime.now(timezone.utc)
    return MeasurementRecord(
        run_id="RUN-TEST-ROCKET-01",
        channel_id=cid,
        sequence_number=seq,
        source_timestamp=now,
        receive_timestamp=now,
        raw_value=val,
        engineering_value=val,
        engineering_unit="Pa" if "001" in cid else "raw",
        quality_status=QualityStatus.GOOD,
    )


@pytest.fixture
def rocket_widget_config() -> WidgetConfig:
    """Fixture providing a standard RocketOverviewWidget configuration."""
    return WidgetConfig(
        widget_id="W-ROCKET-01",
        widget_type=WidgetCatalogType.ROCKET_OVERVIEW,
        title="Liquid Engine Static Hot-Fire Synoptic Overview",
        channel_ids=["CH-001", "CH-002", "CH-003", "CH-004", "CH-FX", "CH-FY", "CH-TOX", "CH-TF", "CH-MDOT-OX", "CH-MDOT-F"],
        parameters={
            "throat_area_m2": 0.005,
            "target_of_ratio": 2.40,
            "cstar_theoretical": 1780.0,
            "pc_channel_id": "CH-001",
            "pox_channel_id": "CH-002",
            "pf_channel_id": "CH-003",
            "thrust_z_channel_id": "CH-004",
        },
    )


def test_widget_factory_creation(qapp: QApplication, rocket_widget_config: WidgetConfig):
    """Verifies that WidgetFactory correctly instantiates RocketOverviewWidget."""
    widget = WidgetFactory.create_widget(rocket_widget_config)
    assert isinstance(widget, RocketOverviewWidget)
    assert widget.widget_type == WidgetCatalogType.ROCKET_OVERVIEW
    assert "STANDBY / ARMED" in widget.lbl_system_status.text()
    widget.close()


def test_nominal_hotfire_propulsion_telemetry(qapp: QApplication, rocket_widget_config: WidgetConfig):
    """
    Simulates a nominal LOX/RP-1 mainstage burn:
    - Pc = 50 bar (5,000,000 Pa)
    - P_ox = 60 bar -> Delta_P_ox = 10 bar (Stiffness: 20% >= 15% SAFE)
    - P_f = 62 bar -> Delta_P_f = 12 bar (Stiffness: 24% >= 15% SAFE)
    - mdot_ox = 9.6 kg/s, mdot_f = 4.0 kg/s -> O/F = 2.40 (Dev: 0.0%)
    - Fz = 25 kN (25,000 N), Fx = 0.5 kN, Fy = 0.0 kN -> theta ~ 1.15 deg
    - c* = (50e5 * 0.005) / 13.6 = 1838.2 m/s -> eta_c* = 103.3%
    """
    widget: RocketOverviewWidget = WidgetFactory.create_widget(rocket_widget_config)

    # Dispatch measurements
    measurements = [
        make_meas("CH-001", 50.0e5, 1),
        make_meas("CH-002", 60.0e5, 2),
        make_meas("CH-003", 62.0e5, 3),
        make_meas("CH-004", 25000.0, 4),
        make_meas("CH-FX", 500.0, 5),
        make_meas("CH-FY", 0.0, 6),
        make_meas("CH-MDOT-OX", 9.6, 7),
        make_meas("CH-MDOT-F", 4.0, 8),
        make_meas("CH-TOX", 90.0, 9),
        make_meas("CH-TF", 290.0, 10),
    ]

    for m in measurements:
        widget.handle_measurement(m)

    # 1. Chamber Pressure
    assert "50.00 bar" in widget.lbl_pc_val.text()
    assert widget.bar_pc.value() == 50

    # 2. Thrust & Alignment
    assert "25.00 kN" in widget.lbl_thrust_val.text()
    assert "1.15°" in widget.lbl_thrust_align.text()
    assert "0.50 kN" in widget.lbl_thrust_align.text()

    # 3. Mixture Ratio
    assert "2.40" in widget.lbl_of_val.text()
    assert "Dev: +0.0%" in widget.lbl_of_dev.text()

    # 4. Combustion Performance
    assert "1838.2 m/s" in widget.lbl_cstar_val.text()
    assert "103.3%" in widget.lbl_eta_val.text()

    # 5. Feedline Delta-P and Stiffness Margin
    assert "ΔP_inj: 10.00 bar" in widget.lbl_ox_p.text()
    assert "20.0%" in widget.lbl_ox_stiffness.text()
    assert "SAFE (>=15%)" in widget.lbl_ox_stiffness.text()

    assert "ΔP_inj: 12.00 bar" in widget.lbl_f_p.text()
    assert "24.0%" in widget.lbl_f_stiffness.text()
    assert "SAFE (>=15%)" in widget.lbl_f_stiffness.text()

    # 6. Global Operational Status
    assert "MAINSTAGE HOT-FIRE: NOMINAL" in widget.lbl_system_status.text()

    widget.close()


def test_acoustic_stiffness_degradation_alert(qapp: QApplication, rocket_widget_config: WidgetConfig):
    """
    Verifies that injector Delta-P drop below 15% acoustic margin triggers visual warning:
    - Pc = 50 bar
    - P_ox = 54 bar -> Delta_P_ox = 4 bar (Stiffness: 8.0% < 15% DEGRADED)
    """
    widget: RocketOverviewWidget = WidgetFactory.create_widget(rocket_widget_config)

    # Send Pc = 50 bar, P_ox = 54 bar
    widget.handle_measurement(make_meas("CH-001", 50.0e5, 1))
    widget.handle_measurement(make_meas("CH-002", 54.0e5, 2))
    widget.handle_measurement(make_meas("CH-003", 62.0e5, 3))
    widget.handle_measurement(make_meas("CH-MDOT-OX", 9.6, 4))
    widget.handle_measurement(make_meas("CH-MDOT-F", 4.0, 5))

    assert "ΔP_inj: 4.00 bar" in widget.lbl_ox_p.text()
    assert "8.0%" in widget.lbl_ox_stiffness.text()
    assert "DEGRADED (<15%)" in widget.lbl_ox_stiffness.text()
    assert "OFF-NOMINAL ALERT" in widget.lbl_system_status.text()

    widget.close()


def test_cryogenic_chilldown_indication(qapp: QApplication, rocket_widget_config: WidgetConfig):
    """Verifies pre-ignition chilldown verification status when T_ox <= 95 K before Pc rise."""
    widget: RocketOverviewWidget = WidgetFactory.create_widget(rocket_widget_config)

    # Pc is 0, T_ox drops to 90.0 K (LOX liquid condition)
    widget.handle_measurement(make_meas("CH-TOX", 90.0, 1))

    assert "STEADY_READY" in widget.lbl_ox_temp.text()
    assert "CHILLDOWN VERIFIED (READY)" in widget.lbl_system_status.text()

    widget.close()


def test_refresh_and_reset(qapp: QApplication, rocket_widget_config: WidgetConfig):
    """Verifies on_refresh resets telemetry state to baseline standby values."""
    widget: RocketOverviewWidget = WidgetFactory.create_widget(rocket_widget_config)

    widget.handle_measurement(make_meas("CH-001", 50.0e5, 1))
    assert "50.00 bar" in widget.lbl_pc_val.text()

    # Trigger refresh
    widget.on_refresh()

    assert "0.00 bar" in widget.lbl_pc_val.text()
    assert "STANDBY / ARMED" in widget.lbl_system_status.text()

    widget.close()


def test_safety_non_controlling_boundary(qapp: QApplication, rocket_widget_config: WidgetConfig):
    """
    REQ-SAFE-001 & REQ-SAFE-002: Verify the widget contains zero command,
    actuator, valve, or abort control buttons.
    """
    from PySide6.QtWidgets import QPushButton
    widget: RocketOverviewWidget = WidgetFactory.create_widget(rocket_widget_config)

    buttons = widget.findChildren(QPushButton)
    # Only standard base toolbar buttons (refresh, close) allowed
    for btn in buttons:
        btn_text = btn.text().upper()
        assert "FIRE" not in btn_text
        assert "ABORT" not in btn_text
        assert "IGNITE" not in btn_text
        assert "VALVE" not in btn_text
        assert "SHUTDOWN" not in btn_text

    widget.close()
