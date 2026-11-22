"""Comprehensive Verification Suite for Modular Workspace & 12-Widget System.

Governing Specification: ASTRA-MASTER-PY-DAQ-002, Section 12.
Requirements:
- REQ-UI-001: Versioned JSON workspaces, 12-widget catalog, channel ID binding,
  decoupled UI rendering, and layout persistence.
"""

from datetime import datetime, timezone
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication

from astra_test.contracts.measurement import MeasurementRecord, SequenceOrigin
from astra_test.contracts.quality_status import QualityStatus
from astra_test.contracts.workspace import (
    WidgetCatalogType,
    WidgetConfig,
    WidgetPosition,
    WorkspaceConfig,
    get_default_workspaces,
)
from astra_test.ui.widgets import (
    BaseWorkspaceWidget,
    BarThermometerWidget,
    CalibrationInspectorWidget,
    ChannelHealthMatrixWidget,
    DiagnosticsLogWidget,
    DigitalMeterWidget,
    EventTimelineWidget,
    FFTSpectrumWidget,
    RunSummaryWidget,
    ScopeTriggerViewWidget,
    TabularGridWidget,
    TimeRecorderWidget,
    WidgetFactory,
    XYPlotWidget,
    WIDGET_REGISTRY,
)
from astra_test.ui.workspace.workspace_manager import WorkspaceManager
from astra_test.ui.workspace.workspace_view import WorkspaceView, AddWidgetDialog


# -----------------------------------------------------------------------------
# 1. Workspace Data Contract & Serialization Tests
# -----------------------------------------------------------------------------
def test_workspace_contract_serialization_roundtrip():
    """Verifies WorkspaceConfig and WidgetConfig Pydantic serialization roundtrip."""
    widget_cfg = WidgetConfig(
        widget_id="W-TEST-01",
        widget_type=WidgetCatalogType.TIME_RECORDER,
        title="Pressure Strip Chart",
        channel_ids=["CH-001", "CH-002"],
        parameters={"time_window_sec": 30.0, "downsample": True},
        position=WidgetPosition(dock_area="MAIN", row=0, col=0, row_span=1, col_span=2),
    )

    ws = WorkspaceConfig(
        workspace_id="WS-TEST-ROUNDTRIP",
        name="Test Propulsion Workspace",
        description="Propulsion test stand multi-channel layout",
        author="Lead Architect",
        widgets=[widget_cfg],
    )

    json_str = ws.model_dump_json(indent=2)
    deserialized = WorkspaceConfig.model_validate_json(json_str)

    assert deserialized.workspace_id == "WS-TEST-ROUNDTRIP"
    assert deserialized.name == "Test Propulsion Workspace"
    assert deserialized.schema_version == "1.0.0"
    assert len(deserialized.widgets) == 1

    w0 = deserialized.widgets[0]
    assert w0.widget_id == "W-TEST-01"
    assert w0.widget_type == WidgetCatalogType.TIME_RECORDER
    assert w0.channel_ids == ["CH-001", "CH-002"]
    assert w0.parameters["time_window_sec"] == 30.0
    assert w0.position.col_span == 2


def test_default_workspaces_completeness():
    """Verifies standard default workspaces are valid and cover key widget types."""
    defaults = get_default_workspaces()
    assert len(defaults) >= 3

    ws_types = {w.widget_type for ws in defaults for w in ws.widgets}
    # Check that major catalog types are represented in defaults
    assert WidgetCatalogType.TIME_RECORDER in ws_types
    assert WidgetCatalogType.DIGITAL_METER in ws_types
    assert WidgetCatalogType.BAR_THERMOMETER in ws_types
    assert WidgetCatalogType.FFT_SPECTRUM in ws_types
    assert WidgetCatalogType.TABULAR_GRID in ws_types
    assert WidgetCatalogType.EVENT_TIMELINE in ws_types
    assert WidgetCatalogType.CHANNEL_HEALTH_MATRIX in ws_types
    assert WidgetCatalogType.RUN_SUMMARY in ws_types
    assert WidgetCatalogType.CALIBRATION_INSPECTOR in ws_types
    assert WidgetCatalogType.SCOPE_TRIGGER_VIEW in ws_types
    assert WidgetCatalogType.DIAGNOSTICS_LOG in ws_types


# -----------------------------------------------------------------------------
# 2. WorkspaceManager Disk Operations & Presets
# -----------------------------------------------------------------------------
def test_workspace_manager_lifecycle(tmp_path: Path):
    """Verifies WorkspaceManager save, load, export, import, and delete lifecycle."""
    mgr = WorkspaceManager(storage_dir=tmp_path)

    # 1. Initial state: seeded defaults
    workspaces = mgr.list_workspaces()
    assert len(workspaces) >= 3
    initial_ids = {ws.workspace_id for ws in workspaces}

    # 2. Create and save new workspace
    new_ws = WorkspaceConfig(
        workspace_id="WS-CUSTOM-100",
        name="Custom Rocket Workspace",
        description="Custom thermal layout",
        widgets=[
            WidgetConfig(
                widget_type=WidgetCatalogType.DIGITAL_METER,
                title="Combustion Temp",
                channel_ids=["CH-001"],
            )
        ],
    )
    saved_file = mgr.save_workspace(new_ws)
    assert saved_file.exists()
    assert mgr.get_workspace("WS-CUSTOM-100") is not None

    # 3. Export workspace JSON
    export_file = tmp_path / "exports" / "custom_ws_export.json"
    mgr.export_workspace_json("WS-CUSTOM-100", export_file)
    assert export_file.exists()

    # 4. Delete workspace
    deleted = mgr.delete_workspace("WS-CUSTOM-100")
    assert deleted is True
    assert mgr.get_workspace("WS-CUSTOM-100") is None

    # 5. Import workspace from exported JSON
    imported = mgr.import_workspace_json(export_file)
    assert imported.workspace_id == "WS-CUSTOM-100"
    assert mgr.get_workspace("WS-CUSTOM-100") is not None


# -----------------------------------------------------------------------------
# 3. 12-Widget Catalogue Factory Instantiation Tests
# -----------------------------------------------------------------------------
def test_widget_factory_all_12_widgets(qapp: QApplication):
    """
    T-UI-001: Verifies that WidgetFactory instantiates all 12 widgets from the catalogue.
    """
    assert len(WidgetCatalogType) == 12
    assert len(WIDGET_REGISTRY) == 12

    for w_type in WidgetCatalogType:
        cfg = WidgetConfig(
            widget_id=f"W-{w_type.value}",
            widget_type=w_type,
            title=f"Test {w_type.value}",
            channel_ids=["CH-001", "CH-002"],
        )
        widget_inst = WidgetFactory.create_widget(cfg)
        assert isinstance(widget_inst, BaseWorkspaceWidget)
        assert widget_inst.widget_type == w_type
        assert widget_inst.widget_id == f"W-{w_type.value}"
        assert widget_inst.lbl_title.text() == f"Test {w_type.value}"
        widget_inst.close()


def test_widget_factory_invalid_type_raises():
    """Verifies that attempting to instantiate an unrecognised widget type raises ValueError."""
    # Create invalid config via raw mock
    from unittest.mock import MagicMock
    mock_cfg = MagicMock()
    mock_cfg.widget_type = "NON_EXISTENT_WIDGET"
    with pytest.raises(ValueError, match="Unknown widget catalog type"):
        WidgetFactory.create_widget(mock_cfg)


# -----------------------------------------------------------------------------
# 4. Telemetry Dispatch to Individual Widgets
# -----------------------------------------------------------------------------
@pytest.fixture
def sample_measurement() -> MeasurementRecord:
    now = datetime.now(timezone.utc)
    return MeasurementRecord(
        run_id="RUN-WS-01",
        channel_id="CH-001",
        sensor_id="PT-01",
        sequence_number=100,
        source_timestamp=now,
        receive_timestamp=now,
        raw_value=4.5,
        raw_unit="V",
        engineering_value=4500.0,
        engineering_unit="kPa",
        quality_status=QualityStatus.GOOD,
        calibration_version="1.0.0",
        acquisition_source="SIMULATOR",
        sequence_origin=SequenceOrigin.DEVICE,
    )


def test_digital_meter_telemetry_handling(qapp: QApplication, sample_measurement: MeasurementRecord):
    """Verifies DigitalMeterWidget updates value, units, and min/max on incoming telemetry."""
    cfg = WidgetConfig(
        widget_type=WidgetCatalogType.DIGITAL_METER,
        title="PT-01 Readout",
        channel_ids=["CH-001"],
        parameters={"alarm_high": 5000.0},
    )
    meter = DigitalMeterWidget(config=cfg)
    meter.handle_measurement(sample_measurement)

    assert "4500.00" in meter.lbl_value.text()
    assert "kPa" in meter.lbl_unit.text()
    assert "4500.0" in meter.lbl_min.text()
    assert "4500.0" in meter.lbl_max.text()
    assert meter.lbl_quality.text() == "VALID"
    meter.close()


def test_bar_thermometer_telemetry_handling(qapp: QApplication, sample_measurement: MeasurementRecord):
    """Verifies BarThermometerWidget updates progress level and text readout."""
    cfg = WidgetConfig(
        widget_type=WidgetCatalogType.BAR_THERMOMETER,
        title="PT-01 Bar",
        channel_ids=["CH-001"],
        parameters={"min_val": 0.0, "max_val": 5000.0, "warn_val": 4000.0, "crit_val": 4800.0},
    )
    bar = BarThermometerWidget(config=cfg)
    bar.handle_measurement(sample_measurement)

    assert "4500.00 kPa" in bar.lbl_readout.text()
    assert "90.0%" in bar.lbl_pct.text()
    assert bar.bar.value() == 900  # 90% of 1000 range
    bar.close()


def test_tabular_grid_telemetry_handling(qapp: QApplication, sample_measurement: MeasurementRecord):
    """Verifies TabularGridWidget queues incoming measurements and renders them in table."""
    cfg = WidgetConfig(
        widget_type=WidgetCatalogType.TABULAR_GRID,
        title="Telemetry Grid",
        channel_ids=["CH-001"],
        parameters={"max_rows": 10},
    )
    grid = TabularGridWidget(config=cfg)
    grid.handle_measurement(sample_measurement)
    grid._flush_table()

    assert grid.table.rowCount() == 1
    assert grid.table.item(0, 1).text() == "CH-001"
    assert grid.table.item(0, 2).text() == "100"
    assert "4500.00" in grid.table.item(0, 3).text()
    assert grid.table.item(0, 6).text() == "GOOD"
    grid.close()


def test_channel_health_matrix_telemetry_handling(qapp: QApplication, sample_measurement: MeasurementRecord):
    """Verifies ChannelHealthMatrixWidget counts samples and defects."""
    cfg = WidgetConfig(
        widget_type=WidgetCatalogType.CHANNEL_HEALTH_MATRIX,
        title="Health Grid",
        channel_ids=["CH-001"],
    )
    matrix = ChannelHealthMatrixWidget(config=cfg)
    matrix.handle_measurement(sample_measurement)
    matrix._render_matrix()

    assert matrix.table.rowCount() == 1
    assert matrix.table.item(0, 0).text() == "CH-001"
    assert matrix.table.item(0, 3).text() == "1"  # 1 sample
    assert matrix.table.item(0, 5).text() == "HEALTHY"
    matrix.close()


# -----------------------------------------------------------------------------
# 5. Interactive WorkspaceView & AddWidgetDialog Tests
# -----------------------------------------------------------------------------
def test_workspace_view_interactive_controls(qapp: QApplication, tmp_path: Path):
    """Verifies WorkspaceView layout generation, widget addition, and removal."""
    mgr = WorkspaceManager(storage_dir=tmp_path)
    view = WorkspaceView(workspace_manager=mgr)

    # 1. Active workspace should be loaded
    active_ws = mgr.get_active_workspace()
    assert active_ws is not None
    assert len(view._active_widgets) == len(active_ws.widgets)

    # 2. Add custom widget programmatically
    new_cfg = WidgetConfig(
        widget_id="W-DYNAMIC-01",
        widget_type=WidgetCatalogType.DIGITAL_METER,
        title="Dynamic Chamber Pressure",
        channel_ids=["CH-001"],
    )
    widget_inst = WidgetFactory.create_widget(new_cfg, parent=view.canvas)
    widget_inst.close_requested.connect(view._on_widget_close_requested)
    view._active_widgets[new_cfg.widget_id] = widget_inst
    view.grid_layout.addWidget(widget_inst, 4, 0)

    assert "W-DYNAMIC-01" in view._active_widgets

    # 3. Close requested removes widget
    view._on_widget_close_requested("W-DYNAMIC-01")
    assert "W-DYNAMIC-01" not in view._active_widgets

    view.close()


def test_add_widget_dialog_selection(qapp: QApplication):
    """Verifies AddWidgetDialog config generation for all 12 widgets."""
    dialog = AddWidgetDialog(available_channels=["CH-001", "CH-002", "CH-003"])
    assert dialog.cb_type.count() == 12

    # Select FFT Spectrum
    idx = dialog.cb_type.findData(WidgetCatalogType.FFT_SPECTRUM)
    dialog.cb_type.setCurrentIndex(idx)
    dialog.txt_title.setText("Acoustic PSD")

    cfg = dialog.get_widget_config()
    assert cfg.widget_type == WidgetCatalogType.FFT_SPECTRUM
    assert cfg.title == "Acoustic PSD"
    assert "CH-001" in cfg.channel_ids
    dialog.close()
