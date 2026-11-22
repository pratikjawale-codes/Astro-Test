"""Widget Catalogue for ASTRA-TEST Workspaces."""

from astra_test.ui.widgets.base_widget import BaseWorkspaceWidget
from astra_test.ui.widgets.time_recorder import TimeRecorderWidget
from astra_test.ui.widgets.xy_plot import XYPlotWidget
from astra_test.ui.widgets.digital_meter import DigitalMeterWidget
from astra_test.ui.widgets.bar_thermometer import BarThermometerWidget
from astra_test.ui.widgets.fft_spectrum import FFTSpectrumWidget
from astra_test.ui.widgets.tabular_grid import TabularGridWidget
from astra_test.ui.widgets.event_timeline import EventTimelineWidget
from astra_test.ui.widgets.channel_health_matrix import ChannelHealthMatrixWidget
from astra_test.ui.widgets.run_summary import RunSummaryWidget
from astra_test.ui.widgets.calibration_inspector import CalibrationInspectorWidget
from astra_test.ui.widgets.scope_trigger_view import ScopeTriggerViewWidget
from astra_test.ui.widgets.diagnostics_log import DiagnosticsLogWidget
from astra_test.ui.widgets.rocket_overview import RocketOverviewWidget
from astra_test.ui.widgets.spectrogram_waterfall import SpectrogramWaterfallWidget
from astra_test.ui.widgets.readiness_inspector import ReadinessInspectorWidget
from astra_test.ui.widgets.post_fire_summary import PostFireSummaryWidget
from astra_test.ui.widgets.hydrostatic_inspector import HydrostaticInspectorWidget
from astra_test.ui.widgets.valve_inspector import ValveInspectorWidget
from astra_test.ui.widgets.modal_gvt_inspector import ModalGVTInspectorWidget
from astra_test.ui.widgets.factory import WidgetFactory, WIDGET_REGISTRY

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
    "WidgetFactory",
    "WIDGET_REGISTRY",
]
