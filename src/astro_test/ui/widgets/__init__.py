"""Widget Catalogue for ASTRO-TEST Workspaces."""

from astro_test.ui.widgets.base_widget import BaseWorkspaceWidget
from astro_test.ui.widgets.time_recorder import TimeRecorderWidget
from astro_test.ui.widgets.xy_plot import XYPlotWidget
from astro_test.ui.widgets.digital_meter import DigitalMeterWidget
from astro_test.ui.widgets.bar_thermometer import BarThermometerWidget
from astro_test.ui.widgets.fft_spectrum import FFTSpectrumWidget
from astro_test.ui.widgets.tabular_grid import TabularGridWidget
from astro_test.ui.widgets.event_timeline import EventTimelineWidget
from astro_test.ui.widgets.channel_health_matrix import ChannelHealthMatrixWidget
from astro_test.ui.widgets.run_summary import RunSummaryWidget
from astro_test.ui.widgets.calibration_inspector import CalibrationInspectorWidget
from astro_test.ui.widgets.scope_trigger_view import ScopeTriggerViewWidget
from astro_test.ui.widgets.diagnostics_log import DiagnosticsLogWidget
from astro_test.ui.widgets.rocket_overview import RocketOverviewWidget
from astro_test.ui.widgets.spectrogram_waterfall import SpectrogramWaterfallWidget
from astro_test.ui.widgets.readiness_inspector import ReadinessInspectorWidget
from astro_test.ui.widgets.post_fire_summary import PostFireSummaryWidget
from astro_test.ui.widgets.hydrostatic_inspector import HydrostaticInspectorWidget
from astro_test.ui.widgets.valve_inspector import ValveInspectorWidget
from astro_test.ui.widgets.modal_gvt_inspector import ModalGVTInspectorWidget
from astro_test.ui.widgets.mission_playback_hud import MissionPlaybackDialog, MissionPlaybackHUDWidget
from astro_test.ui.widgets.factory import WidgetFactory, WIDGET_REGISTRY

__all__ = [
    "BaseWorkspaceWidget",
    "TimeRecorderWidget",
    "XYPlotWidget",
    "DigitalMeterWidget",
    "BarThermometerWidget",
    "FFTSpectrumWidget",
    "TabularGridWidget",
    "EventTimelineWidget",
    "ChannelHealthMatrixWidget",
    "RunSummaryWidget",
    "CalibrationInspectorWidget",
    "ScopeTriggerViewWidget",
    "DiagnosticsLogWidget",
    "RocketOverviewWidget",
    "SpectrogramWaterfallWidget",
    "ReadinessInspectorWidget",
    "PostFireSummaryWidget",
    "HydrostaticInspectorWidget",
    "ValveInspectorWidget",
    "ModalGVTInspectorWidget",
    "MissionPlaybackHUDWidget",
    "MissionPlaybackDialog",
    "WidgetFactory",
    "WIDGET_REGISTRY",
]
