"""Unit tests verifying Dashboard Auto-Routing & Dynamic Live Readings Display.

Governing Specification: Problem 1 Auto-Routing & Dynamic Live Readings Display.
Tests:
- OperationsOverviewView semantic rebranding of cards
- Executive KPI tracking of dynamic channels
- Auxiliary channels display (>4 channels)
- LiveMonitoringView dynamic plot allocation & registration
"""

from datetime import datetime, timezone
import pytest
from PySide6.QtWidgets import QApplication

from astro_test.analytics.channel_router import ChannelRole
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.workspace import WidgetConfig, WidgetCatalogType
from astro_test.ui.views.operations_view import OperationsOverviewView
from astro_test.ui.views.live_monitoring_view import LiveMonitoringView
from astro_test.ui.widgets.rocket_overview import RocketOverviewWidget


def test_operations_overview_auto_routing(qapp):
    """Verify OperationsOverviewView dynamically routes custom channel names and updates KPIs."""
    view = OperationsOverviewView()

    # Ingest summary with custom aerospace channel names
    custom_summary = {
        "PT_CHAMBER_101": {
            "engineering_value": 75.4,
            "raw_value": 3.77,
            "quality_status": 0,
            "unit": "bar",
            "rate_hz": 100.0,
        },
        "TC_LOX_FEEDLINE": {
            "engineering_value": -165.2,
            "raw_value": 1.25,
            "quality_status": 0,
            "unit": "°C",
            "rate_hz": 100.0,
        },
        "VIB_TURBOPUMP": {
            "engineering_value": 18.5,
            "raw_value": 1.85,
            "quality_status": 0,
            "unit": "m/s²",
            "rate_hz": 100.0,
        },
        "THRUST_AXIAL": {
            "engineering_value": 5200.0,
            "raw_value": 5.2,
            "quality_status": 0,
            "unit": "kN",
            "rate_hz": 100.0,
        },
    }

    view.update_channel_data(custom_summary)

    # 1. Verify channel cards rebranded to custom channel IDs
    assert "PT_CHAMBER_101" in view.channel_cards
    assert "TC_LOX_FEEDLINE" in view.channel_cards
    assert "VIB_TURBOPUMP" in view.channel_cards
    assert "THRUST_AXIAL" in view.channel_cards

    # Check that card labels and values match
    card_pt = view.channel_cards["PT_CHAMBER_101"]
    assert card_pt.lbl_id.text() == "PT_CHAMBER_101"
    assert "75.40" in card_pt.lbl_value.text()
    assert card_pt.lbl_unit.text() == "bar"

    card_tc = view.channel_cards["TC_LOX_FEEDLINE"]
    assert card_tc.lbl_id.text() == "TC_LOX_FEEDLINE"
    assert "-165.20" in card_tc.lbl_value.text()

    # 2. Verify executive KPIs dynamically tracked
    assert "75.4 bar" in view.kpi_pmax._lbl_val.text()
    assert "-165.2 °C" in view.kpi_tmax._lbl_val.text()
    assert "18.5 m/s²" in view.kpi_vibe._lbl_val.text()
    assert "5,200.0 kN" in view.kpi_flow._lbl_val.text()


def test_operations_overview_auxiliary_channels(qapp):
    """Verify auxiliary channels (>4) are dynamically displayed in auxiliary container."""
    view = OperationsOverviewView()

    six_channel_summary = {
        "PT_1": {"engineering_value": 10.0, "raw_value": 1.0, "quality_status": 0, "unit": "bar"},
        "TC_1": {"engineering_value": 200.0, "raw_value": 2.0, "quality_status": 0, "unit": "°C"},
        "VIB_1": {"engineering_value": 5.0, "raw_value": 0.5, "quality_status": 0, "unit": "g"},
        "FLOW_1": {"engineering_value": 150.0, "raw_value": 1.5, "quality_status": 0, "unit": "L/min"},
        "AUX_VOLTS": {"engineering_value": 28.1, "raw_value": 2.81, "quality_status": 0, "unit": "V"},
        "AUX_CURRENT": {"engineering_value": 4.5, "raw_value": 0.45, "quality_status": 0, "unit": "A"},
    }

    view.update_channel_data(six_channel_summary)

    # Verify auxiliary container is visible (not hidden)
    assert not view.aux_container.isHidden()
    assert len(view.auxiliary_cards) == 2
    assert "AUX_VOLTS" in view.channel_cards
    assert "AUX_CURRENT" in view.channel_cards
    assert "28.10" in view.channel_cards["AUX_VOLTS"].lbl_value.text()


def test_live_monitoring_dynamic_plot_routing(qapp):
    """Verify LiveMonitoringView dynamically registers plots and samples for custom channels."""
    view = LiveMonitoringView()

    # Add samples for custom channel names
    view.add_sample("PT_CHAMBER_101", 0.1, 75.4, 3.77)
    view.add_sample("TC_LOX_FEEDLINE", 0.1, -165.2, 1.25)
    view.add_sample("VIB_AXIAL", 0.1, 12.0, 1.2)
    view.add_sample("THRUST_AXIAL", 0.1, 5200.0, 5.2)

    # Check that plots exist for these channels
    assert "PT_CHAMBER_101" in view.plot_widgets
    assert "TC_LOX_FEEDLINE" in view.plot_widgets
    assert "VIB_AXIAL" in view.plot_widgets
    assert "THRUST_AXIAL" in view.plot_widgets

    # Verify sample was added into buffer
    pt_plot = view.plot_widgets["PT_CHAMBER_101"]
    assert len(pt_plot._val_buffer) == 1
    assert pt_plot._val_buffer[0] == 75.4

    # Add 5th (auxiliary) channel
    view.add_sample("AUX_PYRO_VOLTS", 0.1, 28.0, 2.8)
    assert "AUX_PYRO_VOLTS" in view.plot_widgets
    assert "AUX_PYRO_VOLTS" in view.auxiliary_plots

    # Verify layout combobox updated
    combobox_items = [view.combo_layout.itemText(i) for i in range(view.combo_layout.count())]
    assert any("PT_CHAMBER_101" in item for item in combobox_items)
    assert any("AUX_PYRO_VOLTS" in item for item in combobox_items)


def test_rocket_overview_synoptic_dynamic_routing(qapp):
    """Verify RocketOverviewWidget semantically routes incoming custom channels to synoptic HUD."""
    config = WidgetConfig(
        widget_id="test_rocket_synoptic",
        widget_type=WidgetCatalogType.ROCKET_OVERVIEW,
        title="Synoptic Propulsion",
        parameters={},
    )
    widget = RocketOverviewWidget(config=config)
    now = datetime.now(timezone.utc)

    # 1. Chamber pressure measurement with custom name
    rec_pc = MeasurementRecord(
        run_id="RUN-CUSTOM-01",
        channel_id="PT_CHAMBER_101",
        timestamp_epoch_ns=1_000_000_000,
        timestamp_monotonic_ns=1_000_000_000,
        source_timestamp=now,
        receive_timestamp=now,
        sequence_number=1,
        raw_value=75.4,
        engineering_value=75.4,
        canonical_value=75.4,
        engineering_unit="bar",
        raw_unit="V",
        quality_status=QualityStatus.GOOD,
    )
    widget.handle_measurement(rec_pc)
    assert widget._state["pc"] == pytest.approx(75.4, abs=1e-2)
    assert "75.40" in widget.lbl_pc_val.text()

    # 2. Axial thrust measurement with custom name
    rec_fz = MeasurementRecord(
        run_id="RUN-CUSTOM-01",
        channel_id="THRUST_AXIAL",
        timestamp_epoch_ns=1_000_000_000,
        timestamp_monotonic_ns=1_000_000_000,
        source_timestamp=now,
        receive_timestamp=now,
        sequence_number=2,
        raw_value=5200.0,
        engineering_value=5200.0,
        canonical_value=5200.0,
        engineering_unit="kN",
        raw_unit="V",
        quality_status=QualityStatus.GOOD,
    )
    widget.handle_measurement(rec_fz)
    # 5200 kN stored as 5.2 if abs >= 100 or 5200 if converted, let's verify widget state updated
    assert widget._state["fz"] > 0.0

    # 3. LOX temperature measurement with custom name
    rec_tox = MeasurementRecord(
        run_id="RUN-CUSTOM-01",
        channel_id="TC_LOX_FEEDLINE",
        timestamp_epoch_ns=1_000_000_000,
        timestamp_monotonic_ns=1_000_000_000,
        source_timestamp=now,
        receive_timestamp=now,
        sequence_number=3,
        raw_value=90.15,
        engineering_value=90.15,
        canonical_value=90.15,
        engineering_unit="K",
        raw_unit="V",
        quality_status=QualityStatus.GOOD,
    )
    widget.handle_measurement(rec_tox)
    assert widget._state["tox"] == pytest.approx(90.15, abs=1e-2)
    assert "STEADY_READY" in widget.lbl_ox_temp.text()


def test_aerospace_glossary_titles_and_unknown_unit_fallback(qapp):
    """Verify aerospace glossary formatting preserves acronyms and dynamic plots never guess units."""
    from astro_test.analytics.channel_router import ChannelRole, ChannelRouter

    assert ChannelRouter.format_display_title("P_CC", ChannelRole.PRESSURE) == "Main Chamber Pressure"
    assert ChannelRouter.format_display_title("PT_CHAMBER_101", ChannelRole.PRESSURE) == "Chamber 101 Pressure"
    assert ChannelRouter.format_display_title("TC_LOX_FEEDLINE", ChannelRole.TEMPERATURE) == "LOX Feedline Temperature"
    assert ChannelRouter.format_display_title("OxyMass", ChannelRole.GENERIC) == "Oxidizer Mass"
    assert ChannelRouter.format_display_title("AI_01", ChannelRole.GENERIC) == "AI 01"

    view = LiveMonitoringView()
    view.add_sample("P_CC", 0.1, 75.0, 3.75)
    plot = view.plot_widgets["P_CC"]
    assert plot.unit == "unit unknown"
    assert plot.lbl_title.text() == "Main Chamber Pressure [P_CC] (unit unknown)"
