"""Data contracts for versioned JSON workspaces and the 12-widget catalogue.

Governing Specification: ASTRO-MASTER-PY-DAQ-002 (Master Specification v2.0, Section 12).
Requirements:
- REQ-UI-001: Versioned JSON workspaces, 12-widget catalog, channel binding by ID,
  decoupled UI rendering, and layout persistence.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field


class WidgetCatalogType(str, Enum):
    """The 12 formal engineering widgets in the ASTRO-TEST catalog."""
    TIME_RECORDER = "TIME_RECORDER"                  # 1. Multi-channel strip chart / scope
    XY_PLOT = "XY_PLOT"                              # 2. 2D cross-channel parametric scatter / trajectory
    DIGITAL_METER = "DIGITAL_METER"                  # 3. Big numerical readout with min/max & quality chips
    BAR_THERMOMETER = "BAR_THERMOMETER"              # 4. Vertical/horizontal bar gauge with visual limit zones
    FFT_SPECTRUM = "FFT_SPECTRUM"                    # 5. Live/cached FFT & Welch PSD spectrum with peak markers
    TABULAR_GRID = "TABULAR_GRID"                    # 6. Real-time multi-channel tabular matrix
    EVENT_TIMELINE = "EVENT_TIMELINE"                # 7. Chronological alarm & event stream with ack controls
    CHANNEL_HEALTH_MATRIX = "CHANNEL_HEALTH_MATRIX"  # 8. Channel rate, drop count & quality status diagnostic grid
    RUN_SUMMARY = "RUN_SUMMARY"                      # 9. Test run KPI summary, sample counts, and manifest hash
    CALIBRATION_INSPECTOR = "CALIBRATION_INSPECTOR"  # 10. Polynomial curve viewer & calibration cert inspector
    SCOPE_TRIGGER_VIEW = "SCOPE_TRIGGER_VIEW"        # 11. Pre/post trigger buffer inspector with crosshairs
    DIAGNOSTICS_LOG = "DIAGNOSTICS_LOG"              # 12. Durable audit log and operational event viewer
    ROCKET_OVERVIEW = "ROCKET_OVERVIEW"              # 13. Synoptic Rocket Test Stand Overview & Health Dashboard
    SPECTROGRAM_WATERFALL = "SPECTROGRAM_WATERFALL"  # 14. Real-time Acoustic & Vibration Spectral Waterfall
    READINESS_INSPECTOR = "READINESS_INSPECTOR"      # 15. Pre-fire terminal countdown advisory readiness inspector
    POST_FIRE_SUMMARY = "POST_FIRE_SUMMARY"          # 16. Automated post-fire hot-run performance & cutoff diagnostics
    HYDROSTATIC_INSPECTOR = "HYDROSTATIC_INSPECTOR"  # 17. Automated hydrostatic proof & burst testing inspector
    VALVE_INSPECTOR = "VALVE_INSPECTOR"              # 18. Passive valve response signature & timing metrology inspector
    MODAL_GVT_INSPECTOR = "MODAL_GVT_INSPECTOR"      # 19. Ground vibration testing (GVT) & structural modal damping inspector


class WidgetPosition(BaseModel):
    """Grid or dock positioning coordinates for a widget."""
    model_config = ConfigDict(frozen=True)

    dock_area: str = Field(default="MAIN", description="Dock zone: 'MAIN', 'TOP', 'BOTTOM', 'LEFT', 'RIGHT', 'FLOAT'")
    row: int = Field(default=0, ge=0, description="Grid row index")
    col: int = Field(default=0, ge=0, description="Grid column index")
    row_span: int = Field(default=1, ge=1, description="Grid row span")
    col_span: int = Field(default=1, ge=1, description="Grid column span")
    width: Optional[int] = Field(default=None, ge=50, description="Pixel width if floating/fixed")
    height: Optional[int] = Field(default=None, ge=50, description="Pixel height if floating/fixed")


class WidgetConfig(BaseModel):
    """Configuration specification for an instantiated widget in a workspace."""
    model_config = ConfigDict(frozen=True)

    widget_id: str = Field(default_factory=lambda: str(uuid.uuid4()), description="Unique widget instance UUID")
    widget_type: WidgetCatalogType = Field(..., description="Target widget catalog type")
    title: str = Field(..., description="User-facing title for the widget window/dock")
    channel_ids: list[str] = Field(default_factory=list, description="Bound stable channel IDs (never display names)")
    parameters: dict[str, Any] = Field(default_factory=dict, description="Custom parameters (e.g. time_window, limits, scale)")
    position: WidgetPosition = Field(default_factory=WidgetPosition, description="Layout positioning")


class WorkspaceConfig(BaseModel):
    """
    Versioned JSON workspace definition (REQ-UI-001).
    Fully serializable, recoverable across application restarts, and portable across workstations.
    """
    model_config = ConfigDict(frozen=True)

    workspace_id: str = Field(default_factory=lambda: f"WS-{uuid.uuid4().hex[:8].upper()}", description="Unique workspace ID")
    name: str = Field(..., description="Workspace display name")
    description: str = Field(default="", description="Workspace purpose and notes")
    schema_version: str = Field(default="1.0.0", description="Workspace schema version")
    author: str = Field(default="Test Engineer", description="Workspace author / operator")
    created_at_utc: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at_utc: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    widgets: list[WidgetConfig] = Field(default_factory=list, description="List of configured widgets")
    layout_state: Optional[str] = Field(default=None, description="Serialized Qt window geometry/dock state string")


def get_default_workspaces() -> list[WorkspaceConfig]:
    """Provides standard certified default workspaces for initial launch and preset selection."""
    now = datetime.now(timezone.utc).isoformat()

    # 1. Default Operational Workspace: Scope + Meters + Timeline + Summary
    ws_default = WorkspaceConfig(
        workspace_id="WS-DEFAULT-OPERATION",
        name="01. Default Operational Dashboard",
        description="Standard 4-channel live strip chart, digital meters, event timeline, and run summary.",
        created_at_utc=now,
        updated_at_utc=now,
        widgets=[
            WidgetConfig(
                widget_id="W-TIME-01",
                widget_type=WidgetCatalogType.TIME_RECORDER,
                title="Live Strip Chart Recorder",
                channel_ids=["CH-001", "CH-002", "CH-003", "CH-004"],
                parameters={"time_window_sec": 10.0, "show_legend": True, "downsample": True},
                position=WidgetPosition(dock_area="MAIN", row=0, col=0, row_span=2, col_span=2),
            ),
            WidgetConfig(
                widget_id="W-METER-01",
                widget_type=WidgetCatalogType.DIGITAL_METER,
                title="Primary Chamber Pressure",
                channel_ids=["CH-001"],
                parameters={"min_limit": 0.0, "max_limit": 6000.0, "alarm_high": 5500.0},
                position=WidgetPosition(dock_area="RIGHT", row=0, col=2, row_span=1, col_span=1),
            ),
            WidgetConfig(
                widget_id="W-BAR-01",
                widget_type=WidgetCatalogType.BAR_THERMOMETER,
                title="Turbopump Temp Gauge",
                channel_ids=["CH-002"],
                parameters={"min_val": 200.0, "max_val": 450.0, "warn_val": 350.0, "crit_val": 400.0},
                position=WidgetPosition(dock_area="RIGHT", row=1, col=2, row_span=1, col_span=1),
            ),
            WidgetConfig(
                widget_id="W-EVENTS-01",
                widget_type=WidgetCatalogType.EVENT_TIMELINE,
                title="Advisory Event & Alarm Log",
                channel_ids=[],
                parameters={"max_rows": 50},
                position=WidgetPosition(dock_area="BOTTOM", row=2, col=0, row_span=1, col_span=2),
            ),
            WidgetConfig(
                widget_id="W-SUMMARY-01",
                widget_type=WidgetCatalogType.RUN_SUMMARY,
                title="Run KPI Summary",
                channel_ids=[],
                parameters={},
                position=WidgetPosition(dock_area="BOTTOM", row=2, col=2, row_span=1, col_span=1),
            ),
        ],
    )

    # 2. Spectral & Dynamics Workspace: FFT + Scope + Health Matrix
    ws_spectral = WorkspaceConfig(
        workspace_id="WS-SPECTRAL-DYNAMICS",
        name="02. Spectral & Dynamics Monitoring",
        description="High-speed dynamic pressure, FFT spectral estimation, and channel health diagnostics.",
        created_at_utc=now,
        updated_at_utc=now,
        widgets=[
            WidgetConfig(
                widget_id="W-FFT-01",
                widget_type=WidgetCatalogType.FFT_SPECTRUM,
                title="Dynamic Vibration Power Spectral Density",
                channel_ids=["CH-004"],
                parameters={"window": "hann", "log_scale": True, "nperseg": 256},
                position=WidgetPosition(dock_area="MAIN", row=0, col=0, row_span=1, col_span=2),
            ),
            WidgetConfig(
                widget_id="W-XY-01",
                widget_type=WidgetCatalogType.XY_PLOT,
                title="Cross-Channel Phase Trajectory (CH-001 vs CH-003)",
                channel_ids=["CH-001", "CH-003"],
                parameters={"max_points": 500},
                position=WidgetPosition(dock_area="MAIN", row=1, col=0, row_span=1, col_span=1),
            ),
            WidgetConfig(
                widget_id="W-HEALTH-01",
                widget_type=WidgetCatalogType.CHANNEL_HEALTH_MATRIX,
                title="Channel Ingestion Health Matrix",
                channel_ids=["CH-001", "CH-002", "CH-003", "CH-004"],
                parameters={},
                position=WidgetPosition(dock_area="RIGHT", row=0, col=2, row_span=2, col_span=1),
            ),
        ],
    )

    # 3. Metrology & Trigger Workspace: Tabular + Scope Trigger + Calibration + Diagnostics
    ws_metrology = WorkspaceConfig(
        workspace_id="WS-METROLOGY-CALIBRATION",
        name="03. Metrology, Triggers & Calibration",
        description="Tabular telemetry stream, deterministic trigger capture inspection, and calibration certificate records.",
        created_at_utc=now,
        updated_at_utc=now,
        widgets=[
            WidgetConfig(
                widget_id="W-TRIGGER-01",
                widget_type=WidgetCatalogType.SCOPE_TRIGGER_VIEW,
                title="Deterministic Scope Trigger Buffer",
                channel_ids=["CH-001"],
                parameters={},
                position=WidgetPosition(dock_area="MAIN", row=0, col=0, row_span=1, col_span=2),
            ),
            WidgetConfig(
                widget_id="W-TABLE-01",
                widget_type=WidgetCatalogType.TABULAR_GRID,
                title="Live Multi-Channel Telemetry Grid",
                channel_ids=["CH-001", "CH-002", "CH-003", "CH-004"],
                parameters={"max_rows": 20},
                position=WidgetPosition(dock_area="BOTTOM", row=1, col=0, row_span=1, col_span=2),
            ),
            WidgetConfig(
                widget_id="W-CALIB-01",
                widget_type=WidgetCatalogType.CALIBRATION_INSPECTOR,
                title="Transducer Calibration Inspector",
                channel_ids=["CH-001"],
                parameters={},
                position=WidgetPosition(dock_area="RIGHT", row=0, col=2, row_span=1, col_span=1),
            ),
            WidgetConfig(
                widget_id="W-DIAG-01",
                widget_type=WidgetCatalogType.DIAGNOSTICS_LOG,
                title="Durable Operational Audit Log",
                channel_ids=[],
                parameters={"max_entries": 100},
                position=WidgetPosition(dock_area="RIGHT", row=1, col=2, row_span=1, col_span=1),
            ),
        ],
    )

    return [ws_default, ws_spectral, ws_metrology]
