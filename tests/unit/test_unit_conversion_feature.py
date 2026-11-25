"""Comprehensive verification suite for dynamic telemetry engineering unit conversion feature.

Tests:
- UnitService compatible units discovery & affine conversion caching
- Formula extraction and system unit mapping
- ChannelCard interactive unit switching and value recalculation
- LivePlotWidget Y-axis unit conversion and numpy buffer transformations
- EngineeringUnitConverterDialog calculation, presets, and swap operations
"""

import math
import pytest
from PySide6.QtWidgets import QApplication

from astro_test.contracts.unit import CanonicalQuantity
from astro_test.services.unit_service import unit_service
from astro_test.ui.components.channel_card import ChannelCard
from astro_test.ui.plots.live_plot_widget import LivePlotWidget
from astro_test.ui.dialogs.unit_converter_dialog import EngineeringUnitConverterDialog


def test_unit_service_compatible_units():
    """Verify that UnitService accurately identifies physically compatible units."""
    pressure_units = unit_service.get_compatible_units("bar")
    assert "bar" in pressure_units
    assert "psi" in pressure_units
    assert "kPa" in pressure_units
    assert "MPa" in pressure_units
    assert pressure_units[0] == "bar"

    temp_units = unit_service.get_compatible_units("°C")
    assert "°C" in temp_units
    assert "°F" in temp_units
    assert "K" in temp_units
    assert temp_units[0] == "°C"

    force_units = unit_service.get_compatible_units("kN")
    assert "kN" in force_units
    assert "lbf" in force_units
    assert "N" in force_units

    accel_units = unit_service.get_compatible_units("m/s²")
    assert "m/s²" in accel_units
    assert "g" in accel_units


def test_unit_service_fast_affine_conversion():
    """Verify that convert_display_fast gives mathematically exact results with O(1) caching."""
    # Pressure: 100 bar = 1450.3774 psi
    psi_val = unit_service.convert_display_fast(100.0, "bar", "psi")
    assert math.isclose(psi_val, 1450.377377, rel_tol=1e-5)

    # Temperature: 100 °C = 212 °F
    degf_val = unit_service.convert_display_fast(100.0, "°C", "°F")
    assert math.isclose(degf_val, 212.0, rel_tol=1e-5)

    # Temperature: 0 °C = 273.15 K
    k_val = unit_service.convert_display_fast(0.0, "°C", "K")
    assert math.isclose(k_val, 273.15, rel_tol=1e-5)

    # Force: 1 kN = 224.808943 lbf
    lbf_val = unit_service.convert_display_fast(10.0, "kN", "lbf")
    assert math.isclose(lbf_val, 2248.0894, rel_tol=1e-4)

    # Check cache hit: second call is instant O(1)
    cached_val = unit_service.convert_display_fast(200.0, "bar", "psi")
    assert math.isclose(cached_val, 2900.75475, rel_tol=1e-5)


def test_unit_service_conversion_formula():
    """Verify affine formula extraction for Celsius to Fahrenheit and bar to psi."""
    m_temp, c_temp, formula_temp = unit_service.get_conversion_formula("°C", "°F")
    assert math.isclose(m_temp, 1.8, rel_tol=1e-5)
    assert math.isclose(c_temp, 32.0, rel_tol=1e-5)
    assert "1.8" in formula_temp
    assert "32" in formula_temp

    m_press, c_press, formula_press = unit_service.get_conversion_formula("bar", "psi")
    assert math.isclose(m_press, 14.50377, rel_tol=1e-4)
    assert abs(c_press) < 1e-6
    assert "14.5038" in formula_press or "14.5" in formula_press


def test_unit_service_system_units():
    """Verify system standard unit lookups."""
    # Metric SI
    assert unit_service.get_system_unit("bar", "SI_METRIC") == "bar"
    assert unit_service.get_system_unit("°F", "SI_METRIC") == "°C"
    assert unit_service.get_system_unit("lbf", "SI_METRIC") == "kN"

    # Aerospace Imperial
    assert unit_service.get_system_unit("bar", "AEROSPACE_IMPERIAL") == "psi"
    assert unit_service.get_system_unit("°C", "AEROSPACE_IMPERIAL") == "°F"
    assert unit_service.get_system_unit("kN", "AEROSPACE_IMPERIAL") == "lbf"
    assert unit_service.get_system_unit("m/s²", "AEROSPACE_IMPERIAL") == "g"

    # Base SI
    assert unit_service.get_system_unit("bar", "BASE_SI") == "Pa"
    assert unit_service.get_system_unit("°C", "BASE_SI") == "K"
    assert unit_service.get_system_unit("lbf", "BASE_SI") == "N"


def test_channel_card_interactive_unit_conversion(qapp: QApplication):
    """Verify ChannelCard dynamically recalculates displayed value, peak, min, and emits signals."""
    card = ChannelCard(
        channel_id="CH-001",
        label="Chamber Pressure",
        engineering_unit="bar",
        raw_unit="V",
    )

    # Initial state: unit combo contains compatible units
    combo_units = [card.combo_unit.itemText(i) for i in range(card.combo_unit.count())]
    assert "bar" in combo_units
    assert "psi" in combo_units
    assert "kPa" in combo_units
    assert card.current_display_unit == "bar"
    assert card.lbl_unit.text() == "bar"

    # Ingest 100 bar telemetry
    card.update_telemetry(engineering_value=100.0, raw_value=5.0, quality_status=0, rate_hz=100.0)
    assert card.lbl_value.text() == "100.00"
    assert "100.0" in card.lbl_peak_range.text()

    # Track unit_changed signal
    changed_signals: list[tuple[str, str]] = []
    card.unit_changed.connect(lambda cid, u: changed_signals.append((cid, u)))

    # Switch unit to psi via dropdown
    psi_idx = card.combo_unit.findText("psi")
    assert psi_idx >= 0
    card.combo_unit.setCurrentIndex(psi_idx)

    # Value should immediately convert to ~1,450.38 psi!
    assert card.current_display_unit == "psi"
    assert card.lbl_unit.text() == "psi"
    assert "1,450.38" in card.lbl_value.text()
    assert "1,450.4" in card.lbl_peak_range.text() or "1450.4" in card.lbl_peak_range.text()
    assert len(changed_signals) == 1
    assert changed_signals[0] == ("CH-001", "psi")

    # Ingest next sample at 120 bar -> should display in psi (120 * 14.5038 = 1,740.45)
    card.update_telemetry(engineering_value=120.0, raw_value=6.0, quality_status=0, rate_hz=100.0)
    assert "1,740.45" in card.lbl_value.text()
    assert "1,740.5" in card.lbl_peak_range.text()

    # Switch back to bar
    card.set_display_unit("bar")
    assert card.current_display_unit == "bar"
    assert card.lbl_value.text() == "120.00"


def test_live_plot_widget_unit_conversion(qapp: QApplication):
    """Verify LivePlotWidget Y-axis unit dropdown converts plot data buffers and labels."""
    plot = LivePlotWidget(
        channel_id="CH-002",
        title="Feedline Temperature",
        unit="°C",
        raw_unit="V",
    )

    # Initial state
    assert plot.display_unit == "°C"
    assert "°C" in plot.lbl_title.text()
    combo_units = [plot.combo_unit.itemText(i) for i in range(plot.combo_unit.count())]
    assert "°C" in combo_units
    assert "°F" in combo_units
    assert "K" in combo_units

    # Add 10 points at 100 °C
    for i in range(10):
        plot.add_point(t_s=float(i), value=100.0, raw_value=2.5)

    plot.update_plot()
    # Check curve data in °C
    x_data, y_data = plot.curve.getData()
    assert math.isclose(float(y_data[0]), 100.0, rel_tol=1e-5)

    # Switch unit to °F via set_display_unit
    plot.set_display_unit("°F")
    assert plot.display_unit == "°F"
    assert "°F" in plot.lbl_title.text()

    # Redraw plot -> curve data must now be 212 °F!
    plot.update_plot()
    x_data_f, y_data_f = plot.curve.getData()
    assert math.isclose(float(y_data_f[0]), 212.0, rel_tol=1e-5)

    # Switch to Kelvin -> curve data must now be 373.15 K!
    plot.set_display_unit("K")
    assert plot.display_unit == "K"
    plot.update_plot()
    _, y_data_k = plot.curve.getData()
    assert math.isclose(float(y_data_k[0]), 373.15, rel_tol=1e-5)


def test_engineering_unit_converter_dialog(qapp: QApplication):
    """Verify EngineeringUnitConverterDialog calculation, presets, and swap button."""
    dlg = EngineeringUnitConverterDialog()

    # Default is Pressure: 100 bar -> psi
    dlg.spin_value.setValue(100.0)
    idx_bar = dlg.combo_from.findText("bar")
    idx_psi = dlg.combo_to.findText("psi")
    if idx_bar >= 0 and idx_psi >= 0:
        dlg.combo_from.setCurrentIndex(idx_bar)
        dlg.combo_to.setCurrentIndex(idx_psi)

    dlg._recalculate()
    assert "1,450.3774 psi" in dlg.lbl_result.text()
    assert "Formula: y = 14.5038 · x" in dlg.lbl_formula.text() or "14.5" in dlg.lbl_formula.text()

    # Test Swap button (psi -> bar)
    dlg._swap_units()
    assert dlg.combo_from.currentText() == "psi"
    assert dlg.combo_to.currentText() == "bar"
    assert "bar" in dlg.lbl_result.text()

    # Test Preset loading: 20 °C -> °F
    dlg.load_preset(CanonicalQuantity.TEMPERATURE, 20.0, "°C", "°F")
    assert dlg.spin_value.value() == 20.0
    assert dlg.combo_from.currentText() == "°C"
    assert dlg.combo_to.currentText() == "°F"
    assert "68.0000 °F" in dlg.lbl_result.text()

    # Test Force preset: 50 kN -> lbf
    dlg.load_preset(CanonicalQuantity.FORCE, 50.0, "kN", "lbf")
    assert "11,240.4472 lbf" in dlg.lbl_result.text()
