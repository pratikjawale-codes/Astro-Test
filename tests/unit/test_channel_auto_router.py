"""Unit tests for ChannelRouter semantic routing, classification, and KPI mapping.

Governing Specification: Problem 1 Auto-Routing & Dynamic Live Readings Display.
"""

import pytest

from astra_test.analytics.channel_router import ChannelRole, ChannelRouter


def test_channel_semantic_classification():
    """Verify physical role classification from names and units."""
    assert ChannelRouter.classify_channel("PT_CHAMBER_101", "bar") == ChannelRole.PRESSURE
    assert ChannelRouter.classify_channel("manifold_press", "psi") == ChannelRole.PRESSURE
    assert ChannelRouter.classify_channel("CH-001", "kPa") == ChannelRole.PRESSURE

    assert ChannelRouter.classify_channel("TC_LOX_FEEDLINE", "°C") == ChannelRole.TEMPERATURE
    assert ChannelRouter.classify_channel("nozzle_skin_temp", "K") == ChannelRole.TEMPERATURE
    assert ChannelRouter.classify_channel("CH-002", "°C") == ChannelRole.TEMPERATURE

    assert ChannelRouter.classify_channel("VIB_TURBOPUMP_AXIAL", "g") == ChannelRole.VIBRATION
    assert ChannelRouter.classify_channel("accel_y", "m/s2") == ChannelRole.VIBRATION
    assert ChannelRouter.classify_channel("CH-003", "m/s²") == ChannelRole.VIBRATION

    assert ChannelRouter.classify_channel("THRUST_AXIAL", "kN") == ChannelRole.THRUST_FLOW
    assert ChannelRouter.classify_channel("mass_flow_fuel", "kg/s") == ChannelRole.THRUST_FLOW
    assert ChannelRouter.classify_channel("CH-004", "L/min") == ChannelRole.THRUST_FLOW

    assert ChannelRouter.classify_channel("VALVE_STATUS", "state") == ChannelRole.GENERIC


def test_channel_auto_routing_slots():
    """Verify arbitrary custom telemetry channels route correctly into primary 4 slots."""
    channel_specs = [
        {"channel_id": "THRUST_AXIAL", "unit": "kN"},
        {"channel_id": "PT_CHAMBER_101", "unit": "bar"},
        {"channel_id": "TC_LOX_FEEDLINE", "unit": "°C"},
        {"channel_id": "VIB_PUMP", "unit": "g"},
    ]

    routed = ChannelRouter.route_channels(channel_specs)
    primary = routed["primary"]

    # Slot 0: Pressure (PT_CHAMBER_101)
    assert primary[0].channel_id == "PT_CHAMBER_101"
    assert primary[0].role == ChannelRole.PRESSURE

    # Slot 1: Temperature (TC_LOX_FEEDLINE)
    assert primary[1].channel_id == "TC_LOX_FEEDLINE"
    assert primary[1].role == ChannelRole.TEMPERATURE

    # Slot 2: Vibration (VIB_PUMP)
    assert primary[2].channel_id == "VIB_PUMP"
    assert primary[2].role == ChannelRole.VIBRATION

    # Slot 3: Thrust/Flow (THRUST_AXIAL)
    assert primary[3].channel_id == "THRUST_AXIAL"
    assert primary[3].role == ChannelRole.THRUST_FLOW

    # KPI mapping
    assert routed["kpi_mapping"]["PRESSURE"] == "PT_CHAMBER_101"
    assert routed["kpi_mapping"]["TEMPERATURE"] == "TC_LOX_FEEDLINE"
    assert routed["kpi_mapping"]["VIBRATION"] == "VIB_PUMP"
    assert routed["kpi_mapping"]["THRUST_FLOW"] == "THRUST_AXIAL"


def test_auxiliary_channels_routing():
    """Verify when >4 channels exist, extras are placed into auxiliary collection."""
    channel_specs = [
        {"channel_id": "PT_MAIN", "unit": "bar"},
        {"channel_id": "TC_MAIN", "unit": "°C"},
        {"channel_id": "VIB_MAIN", "unit": "g"},
        {"channel_id": "THRUST_MAIN", "unit": "kN"},
        {"channel_id": "VALVE_101_VOLTS", "unit": "V"},
        {"channel_id": "STRAIN_BRACKET", "unit": "ue"},
    ]

    routed = ChannelRouter.route_channels(channel_specs)
    assert len(routed["primary"]) == 4
    assert len(routed["auxiliary"]) == 2
    assert "VALVE_101_VOLTS" in routed["auxiliary"]
    assert "STRAIN_BRACKET" in routed["auxiliary"]
