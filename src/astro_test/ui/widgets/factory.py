"""Factory pattern for instantiating the 12 widgets from WidgetConfig (Stage 8).

Governing Specification: ASTRO-MASTER-PY-DAQ-002, Section 12.
"""

from typing import Type
from astro_test.contracts.workspace import WidgetCatalogType, WidgetConfig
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


WIDGET_REGISTRY: dict[WidgetCatalogType, Type[BaseWorkspaceWidget]] = {
    WidgetCatalogType.TIME_RECORDER: TimeRecorderWidget,
    WidgetCatalogType.XY_PLOT: XYPlotWidget,
    WidgetCatalogType.DIGITAL_METER: DigitalMeterWidget,
    WidgetCatalogType.BAR_THERMOMETER: BarThermometerWidget,
    WidgetCatalogType.FFT_SPECTRUM: FFTSpectrumWidget,
    WidgetCatalogType.TABULAR_GRID: TabularGridWidget,
    WidgetCatalogType.EVENT_TIMELINE: EventTimelineWidget,
    WidgetCatalogType.CHANNEL_HEALTH_MATRIX: ChannelHealthMatrixWidget,
    WidgetCatalogType.RUN_SUMMARY: RunSummaryWidget,
    WidgetCatalogType.CALIBRATION_INSPECTOR: CalibrationInspectorWidget,
    WidgetCatalogType.SCOPE_TRIGGER_VIEW: ScopeTriggerViewWidget,
    WidgetCatalogType.DIAGNOSTICS_LOG: DiagnosticsLogWidget,
    WidgetCatalogType.ROCKET_OVERVIEW: RocketOverviewWidget,
    WidgetCatalogType.SPECTROGRAM_WATERFALL: SpectrogramWaterfallWidget,
    WidgetCatalogType.READINESS_INSPECTOR: ReadinessInspectorWidget,
    WidgetCatalogType.POST_FIRE_SUMMARY: PostFireSummaryWidget,
    WidgetCatalogType.HYDROSTATIC_INSPECTOR: HydrostaticInspectorWidget,
    WidgetCatalogType.VALVE_INSPECTOR: ValveInspectorWidget,
    WidgetCatalogType.MODAL_GVT_INSPECTOR: ModalGVTInspectorWidget,
}


class WidgetFactory:
    """Instantiates workspace widgets from declarative WidgetConfig models."""

    @classmethod
    def create_widget(
        cls,
        config: WidgetConfig,
        coordinator=None,
        parent=None,
    ) -> BaseWorkspaceWidget:
        """Instantiates and returns the specialized widget class corresponding to config.widget_type."""
        widget_class = WIDGET_REGISTRY.get(config.widget_type)
        if not widget_class:
            raise ValueError(f"Unknown widget catalog type: '{config.widget_type}'")
        return widget_class(config=config, coordinator=coordinator, parent=parent)
