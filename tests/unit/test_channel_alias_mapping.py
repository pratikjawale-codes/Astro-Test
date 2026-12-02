"""Unit tests for Dynamic Channel Alias & Test Stand Mapping Profiles (Task 2).

Verifies:
1. ChannelAliasManager profile creation, persistence, listing, and header translation.
2. ChannelRouter integration: raw pins (AI_01, AI_04) auto-classified into PRESSURE, THRUST_FLOW.
3. CsvImporter integration: wide CSV unpivoting with alias_map renames hardware pins to physical channels.
4. RocketOverviewWidget live telemetry integration with dynamic pin mapping.
"""

from datetime import datetime, timezone
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication

from astro_test.analytics.channel_alias_manager import ChannelAliasManager, ChannelAliasProfile
from astro_test.analytics.channel_router import ChannelRole, ChannelRouter
from astro_test.contracts.measurement import MeasurementRecord
from astro_test.contracts.quality_status import QualityStatus
from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig
from astro_test.interchange.csv_importer import CsvImporter
from astro_test.ui.widgets.rocket_overview import RocketOverviewWidget


def test_channel_alias_manager_lifecycle(tmp_path):
    """Verify ChannelAliasManager saves, loads, lists, and resolves pin aliases."""
    manager = ChannelAliasManager(profiles_dir=tmp_path / "profiles")

    # 1. Verify seed profile created
    profiles = manager.list_profiles()
    assert len(profiles) >= 1
    assert any(p.profile_id == "EXAMPLE_HOTFIRE_PROFILE" for p in profiles)

    # 2. Save custom profile
    custom = ChannelAliasProfile(
        profile_id="CUSTOM_STAND_ALPHA",
        stand_id="STAND-ALPHA",
        description="Alpha Test Stand NI PXI Mapping",
        aliases={
            "Slot1_Ch01": "PT_CHAMBER_MAIN",
            "Slot1_Ch02": "THRUST_AXIAL",
        },
        units_override={
            "Slot1_Ch01": "bar",
            "Slot1_Ch02": "kN",
        },
    )
    saved_path = manager.save_profile(custom)
    assert saved_path.exists()

    # 3. Load custom profile
    loaded = manager.load_profile("CUSTOM_STAND_ALPHA")
    assert loaded.stand_id == "STAND-ALPHA"
    assert loaded.aliases["Slot1_Ch01"] == "PT_CHAMBER_MAIN"

    # 4. Resolve channels
    assert manager.resolve_channel("Slot1_Ch01", loaded.aliases) == "PT_CHAMBER_MAIN"
    assert manager.resolve_channel("slot1_ch01", loaded.aliases) == "PT_CHAMBER_MAIN"  # case-insensitive
    assert manager.resolve_channel("UNKNOWN_PIN", loaded.aliases) == "UNKNOWN_PIN"

    # 5. Translate headers
    headers = ["Time", "Slot1_Ch01", "Slot1_Ch02", "Unmapped_Pin"]
    mapped, unit_map = manager.translate_headers(headers, loaded.aliases, loaded.units_override)
    assert mapped == ["Time", "PT_CHAMBER_MAIN", "THRUST_AXIAL", "Unmapped_Pin"]
    assert unit_map["PT_CHAMBER_MAIN"] == "bar"
    assert unit_map["THRUST_AXIAL"] == "kN"


def test_channel_router_with_alias_map():
    """Verify ChannelRouter uses alias map to promote generic pins to propulsion roles."""
    alias_map = {
        "AI_01": "PT_CHAMBER_101",
        "AI_04": "THRUST_AXIAL",
    }

    # Without alias: AI_01 is GENERIC
    assert ChannelRouter.classify_channel("AI_01") == ChannelRole.GENERIC

    # With alias: AI_01 is classified as PRESSURE
    assert ChannelRouter.classify_channel("AI_01", alias_map=alias_map) == ChannelRole.PRESSURE
    assert ChannelRouter.classify_channel("AI_04", alias_map=alias_map) == ChannelRole.THRUST_FLOW

    # Route channels with alias map
    specs = [
        {"channel_id": "AI_01", "unit": "bar"},
        {"channel_id": "AI_04", "unit": "kN"},
    ]
    routed = ChannelRouter.route_channels(specs, alias_map=alias_map)
    assert "PT_CHAMBER_101" in routed["all_by_id"]
    assert "THRUST_AXIAL" in routed["all_by_id"]
    assert routed["primary"][0].channel_id == "PT_CHAMBER_101"


def test_csv_importer_with_hardware_alias_map(tmp_path):
    """Verify CsvImporter ingests raw hardware pins and translates them to standard channels."""
    csv_raw_pins = (
        "Time,AI_01,AI_02,AI_04\n"
        "0.0,75.4,85.2,5200.0\n"
        "0.01,75.5,85.3,5210.0\n"
    )
    file_path = tmp_path / "raw_pin_daq_test.csv"
    file_path.write_text(csv_raw_pins)

    alias_map = {
        "AI_01": "PT_CHAMBER_101",
        "AI_02": "PT_LOX_MANIFOLD",
        "AI_04": "THRUST_AXIAL",
    }

    # 1. Preview with alias map
    preview = CsvImporter.preview(file_path, alias_map=alias_map)
    detected_ids = [c["channel_id"] for c in preview.detected_channels]
    assert "PT_CHAMBER_101" in detected_ids
    assert "PT_LOX_MANIFOLD" in detected_ids
    assert "THRUST_AXIAL" in detected_ids

    # 2. Ingestion & unpivoting with alias map
    records, configs, loss_report = CsvImporter.unpivot_wide_csv(file_path, alias_map=alias_map)
    assert len(records) == 6  # 2 rows * 3 channels
    channel_ids = {r.channel_id for r in records}
    assert channel_ids == {"PT_CHAMBER_101", "PT_LOX_MANIFOLD", "THRUST_AXIAL"}

    # Unitless raw pin headers must honestly report "unit unknown" instead of guessing role-based units
    config_dict = {c.channel_id: c.engineering_unit for c in configs}
    assert config_dict["PT_CHAMBER_101"] == "unit unknown"
    assert config_dict["PT_LOX_MANIFOLD"] == "unit unknown"
    assert config_dict["THRUST_AXIAL"] == "unit unknown"


def test_rocket_overview_synoptic_with_alias_map(qapp: QApplication):
    """Verify RocketOverviewWidget updates live propulsion HUD when raw pin measurements arrive."""
    config = WidgetConfig(
        widget_id="W-SYNOPTIC-ALIAS-01",
        widget_type=WidgetCatalogType.ROCKET_OVERVIEW,
        title="Synoptic Rocket Stand HUD",
        parameters={
            "alias_map": {
                "AI_PIN_01": "PT_CHAMBER_101",
                "AI_PIN_04": "THRUST_AXIAL",
            }
        },
    )
    widget = RocketOverviewWidget(config=config)
    now = datetime.now(timezone.utc)

    # 1. Send measurement tagged with raw pin "AI_PIN_01"
    meas_pc = MeasurementRecord(
        run_id="RUN-PIN-01",
        channel_id="AI_PIN_01",
        sequence_number=1,
        source_timestamp=now,
        receive_timestamp=now,
        raw_value=75.4,
        engineering_value=75.4,
        canonical_value=75.4,
        engineering_unit="bar",
        quality_status=QualityStatus.GOOD,
    )
    widget.handle_measurement(meas_pc)
    assert widget._state["pc"] == pytest.approx(75.4, abs=1e-2)
    assert "75.40" in widget.lbl_pc_val.text()

    # 2. Send measurement tagged with raw pin "AI_PIN_04"
    meas_fz = MeasurementRecord(
        run_id="RUN-PIN-01",
        channel_id="AI_PIN_04",
        sequence_number=2,
        source_timestamp=now,
        receive_timestamp=now,
        raw_value=5200.0,
        engineering_value=5200.0,
        canonical_value=5200.0,
        engineering_unit="kN",
        quality_status=QualityStatus.GOOD,
    )
    widget.handle_measurement(meas_fz)
    assert widget._state["fz"] > 0.0


def test_acquisition_setup_view_alias_and_warnings(tmp_path, qapp: QApplication):
    """Verify AcquisitionSetupView populates alias profiles, updates preview headers, and surfaces warnings."""
    from astro_test.ui.views.acquisition_setup_view import AcquisitionSetupView
    from astro_test.acquisition.csv_replay_source import CsvReplaySource
    from astro_test.ui.telemetry_coordinator import TelemetryCoordinator

    # Create a timeless wide CSV with hardware pins AI_01, AI_02
    csv_raw = (
        "AI_01,AI_02\n"
        "75.4,85.2\n"
        "75.5,85.3\n"
    )
    test_csv = tmp_path / "timeless_pins.csv"
    test_csv.write_text(csv_raw)

    view = AcquisitionSetupView()
    assert hasattr(view, "combo_alias_profile")
    assert view.combo_alias_profile.count() >= 2  # None + at least EXAMPLE_HOTFIRE_PROFILE

    # Find the illustrative example profile index
    example_idx = -1
    for idx in range(view.combo_alias_profile.count()):
        if "EXAMPLE_HOTFIRE" in view.combo_alias_profile.itemText(idx):
            example_idx = idx
            break
    assert example_idx != -1

    # Set file and select profile
    view.csv_path_input.setText(str(test_csv))
    view.combo_alias_profile.setCurrentIndex(example_idx)
    view._on_inspect_csv()

    # Verify preview headers were mapped
    headers = [view.csv_preview_table.horizontalHeaderItem(i).text() for i in range(view.csv_preview_table.columnCount())]
    assert "PT_CHAMBER_101" in headers
    assert "PT_LOX_MANIFOLD" in headers

    # Verify synthetic timestamp warning is displayed
    assert not view.lbl_csv_warnings.isHidden()
    assert "Synthetic Clock Active" in view.lbl_csv_warnings.text()

    # Verify activation attaches column_mapping to CsvReplaySource
    db_file = tmp_path / "acq_test.db"
    coordinator = TelemetryCoordinator(db_path=db_file)
    view.set_coordinator(coordinator)

    view._on_activate_csv_source()
    assert isinstance(coordinator.source, CsvReplaySource)
    assert coordinator.source.column_mapping.get("AI_01") == "PT_CHAMBER_101"
    coordinator.close()

